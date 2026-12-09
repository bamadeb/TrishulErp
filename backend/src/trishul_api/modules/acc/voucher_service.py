"""Payment, receipt and contra vouchers (step 3.1).

  Payment   Dr each line's ledger (taxable), Dr input CGST / SGST / IGST  /  Cr the bank or cash account
            (total less TDS), Cr TDS payable
  Receipt   Dr the bank or cash account (total)  /  Cr each line's ledger, Cr output GST
  Contra    Dr the account the money goes to  /  Cr the account it leaves
  Journal   (step 4.1) the lines as entered, debits = credits; no bank or cash ledger (use a payment, receipt or
            contra); a debtors / creditors line names its customer / supplier; ledgers that take automatic postings
            need acc.journal.auto_ledgers. With reverse_on (a month-end accrual) the mirror entry is posted dated
            that day when the journal posts; cancelling reverses both.

Lines may use any active ledger of the company that allows manual entries, except debtor / creditor control
ledgers (customer and supplier money goes through receipts and supplier payments) and bank / cash ledgers (use a
contra). A voucher above the approval limit waits as Pending approval until someone else with acc.voucher.approve
approves it (it posts then) or rejects it; at or under the limit it posts at once. A posted voucher is cancelled
with a reversal. Vouchers are only for companies that post (accounting start date).
"""

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session, aliased

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import ApiError, Conflict, Forbidden, NotFound
from trishul_api.common.schemas import Page
from trishul_api.db.models import (
    AccountClass,
    AccountGroup,
    AppUser,
    BankAccount,
    Branch,
    Cheque,
    CostCentre,
    Customer,
    Employee,
    FiscalYear,
    GlAccount,
    Supplier,
    Voucher,
    VoucherLine,
)
from trishul_api.modules.acc.bank_match import check_line_for_voucher, match_journal_to_line
from trishul_api.modules.acc.cheque_register import VOUCHER as CHEQUE_VOUCHER
from trishul_api.modules.acc.cheque_register import register_cheque
from trishul_api.modules.acc.common import (
    JOURNAL_AUTO_LEDGERS,
    VOUCHER_APPROVE,
    now,
    require_company,
    visible_company_ids,
)
from trishul_api.modules.acc.posting import ZERO, Line, PostingError, PostingService, money, year_document_no
from trishul_api.modules.acc.voucher_schemas import (
    JournalOptionLedger,
    JournalOptions,
    JournalParty,
    JournalPartyQuery,
    JournalVoucherCreate,
    VoucherCancel,
    VoucherCreate,
    VoucherDecision,
    VoucherDetail,
    VoucherLineOut,
    VoucherListItem,
    VoucherOptionAccount,
    VoucherOptionCentre,
    VoucherOptionLedger,
    VoucherOptions,
    VoucherQuery,
)

APPROVAL_LIMIT = Decimal("50000.00")
APPROVE = VOUCHER_APPROVE
SOURCE = "VOUCHER"
REVERSAL_SOURCE = "VOUCHER_REVERSAL"
_SERIES = {
    "Payment": ("PAYMENT_VOUCHER", "PV"),
    "Receipt": ("RECEIPT_VOUCHER", "RV"),
    "Contra": ("CONTRA_VOUCHER", "CV"),
    "Journal": ("JOURNAL_VOUCHER", "MJ"),
}
_PARTY = {"Receivable": "Customer", "Payable": "Supplier"}
_NOT_ON_LINES = {"Receivable", "Payable", "Bank", "Cash"}


def account_label(a: BankAccount) -> str:
    if a.account_type == "Cash":
        return a.account_name or "Cash"
    tail = f" ••••{a.account_number[-4:]}" if a.account_number else ""
    return f"{a.bank_name} {a.account_type}{tail}"


def _person() -> Any:
    return func.coalesce(Employee.first_name + " " + func.coalesce(Employee.last_name, ""), AppUser.username)


class VoucherService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    # ------------------------------------------------------------------ options
    def options(self, company_id: int) -> VoucherOptions:
        require_company(self._db, self._actor, company_id)
        accounts = self._db.scalars(
            select(BankAccount)
            .where(BankAccount.company_id == company_id, BankAccount.is_active)
            .order_by(BankAccount.bank_name, BankAccount.id)
        ).all()
        ledgers = (
            self._db.execute(
                select(GlAccount.id, GlAccount.account_code, GlAccount.account_name, AccountClass.class_type)
                .join(AccountGroup, AccountGroup.id == GlAccount.account_group_id)
                .join(AccountClass, AccountClass.id == AccountGroup.account_class_id)
                .where(
                    GlAccount.company_id == company_id,
                    GlAccount.is_active,
                    GlAccount.allow_manual_entry,
                    GlAccount.account_type.not_in(_NOT_ON_LINES),
                )
                .order_by(GlAccount.account_code)
            )
            .mappings()
            .all()
        )
        centres = (
            self._db.execute(
                select(CostCentre.id, CostCentre.code, CostCentre.name)
                .where(CostCentre.company_id == company_id, CostCentre.is_active)
                .order_by(CostCentre.code)
            )
            .mappings()
            .all()
        )
        return VoucherOptions(
            approval_limit=APPROVAL_LIMIT,
            accounts=[
                VoucherOptionAccount(
                    id=a.id, label=account_label(a), account_type=a.account_type, branch_id=a.branch_id
                )
                for a in accounts
            ],
            ledgers=[VoucherOptionLedger.model_validate(r) for r in ledgers],
            cost_centres=[VoucherOptionCentre.model_validate(r) for r in centres],
        )

    # ------------------------------------------------------------------ create
    def create(self, data: VoucherCreate) -> VoucherDetail:
        company = require_company(self._db, self._actor, data.company_id)
        if data.voucher_type == "Journal":
            raise ApiError("Enter a journal voucher with its debit and credit lines (New journal).")
        if not PostingService(self._db, self._actor.id).is_posting(company.id, data.voucher_date):
            raise ApiError(
                f"{company.code} does not post to the ledger on {data.voucher_date:%d %b %Y}: "
                "vouchers start from its accounting start date (Accounts > Go live)."
            )
        account = self._account(company.id, data.bank_account_id, "bankAccountId")
        if (data.payment_mode or "").lower() == "cheque" and not (data.reference_no or "").strip():
            raise ApiError("Give the cheque number as the reference.", errors={"referenceNo": ["Required."]})
        to_account = None
        lines: list[VoucherLine] = []
        if data.voucher_type == "Contra":
            if data.lines:
                raise ApiError("A contra moves money between two accounts; it has no ledger lines.")
            if data.to_bank_account_id is None or data.amount is None:
                raise ApiError(
                    "A contra needs the account the money goes to and the amount.",
                    errors={"toBankAccountId": ["Required."]},
                )
            to_account = self._account(company.id, data.to_bank_account_id, "toBankAccountId")
            if to_account.id == account.id:
                raise ApiError("Pick two different accounts.", errors={"toBankAccountId": ["Same account."]})
            if data.tds_amount:
                raise ApiError("TDS is only on payments.", errors={"tdsAmount": ["Not on a contra."]})
            total = money(data.amount)
        else:
            if not data.lines:
                raise ApiError("Add at least one line.", errors={"lines": ["Required."]})
            if data.voucher_type == "Receipt" and data.tds_amount:
                raise ApiError("TDS is only on payments.", errors={"tdsAmount": ["Not on a receipt."]})
            total = ZERO
            for index, line in enumerate(data.lines):
                self._line_ledger(company.id, line.gl_account_id, f"lines[{index}].glAccountId")
                if line.cost_centre_id is not None:
                    self._cost_centre(company.id, line.cost_centre_id, f"lines[{index}].costCentreId")
                taxable = money(line.amount)
                tax = money(taxable * line.gst_pct / 100)
                cgst = sgst = igst = ZERO
                if data.is_inter_state:
                    igst = tax
                else:
                    cgst = money(tax / 2)
                    sgst = tax - cgst
                total += taxable + tax
                lines.append(
                    VoucherLine(
                        line_no=index + 1,
                        gl_account_id=line.gl_account_id,
                        amount=taxable,
                        gst_pct=line.gst_pct,
                        cgst=cgst,
                        sgst=sgst,
                        igst=igst,
                        cost_centre_id=line.cost_centre_id,
                        narration=line.narration,
                        created_by_user_id=self._actor.id,
                    )
                )
            if money(data.tds_amount) >= total:
                raise ApiError("TDS must be less than the voucher total.", errors={"tdsAmount": ["Too high."]})
        line_account = None
        if data.statement_line_id is not None:
            moved = total if data.voucher_type != "Payment" else total - money(data.tds_amount)
            expected = {account.id: moved if data.voucher_type == "Receipt" else -moved}
            if to_account is not None:
                expected[to_account.id] = moved
            line_account = check_line_for_voucher(self._db, data.statement_line_id, expected)
        year = self._year(company.id, data.voucher_date)
        document_type, letters = _SERIES[data.voucher_type]
        voucher = Voucher(
            company_id=company.id,
            branch_id=data.branch_id or account.branch_id,
            voucher_type=data.voucher_type,
            voucher_no=year_document_no(self._db, company.id, year, document_type, letters, self._actor.id),
            voucher_date=data.voucher_date,
            bank_account_id=account.id,
            to_bank_account_id=to_account.id if to_account else None,
            payment_mode=data.payment_mode,
            reference_no=data.reference_no,
            party_name=data.party_name,
            is_inter_state=data.is_inter_state,
            amount=total,
            tds_amount=money(data.tds_amount),
            narration=data.narration,
            status="Pending approval" if total > APPROVAL_LIMIT else "Posted",
            created_at=now(),
            created_by_user_id=self._actor.id,
        )
        self._db.add(voucher)
        self._db.flush()
        for row in lines:
            row.voucher_id = voucher.id
            self._db.add(row)
        self._db.flush()
        if voucher.status == "Posted":
            self._post(voucher)
            if data.statement_line_id is not None and line_account is not None and voucher.journal_id:
                match_journal_to_line(
                    self._db, data.statement_line_id, voucher.journal_id, line_account, self._actor.id
                )
        self._db.commit()
        return self.get(voucher.id)

    # ------------------------------------------------------------------ journal vouchers
    def journal_options(self, company_id: int) -> JournalOptions:
        require_company(self._db, self._actor, company_id)
        rows = (
            self._db.execute(
                select(
                    GlAccount.id,
                    GlAccount.account_code,
                    GlAccount.account_name,
                    GlAccount.account_type,
                    GlAccount.allow_manual_entry,
                    AccountClass.class_type,
                )
                .join(AccountGroup, AccountGroup.id == GlAccount.account_group_id)
                .join(AccountClass, AccountClass.id == AccountGroup.account_class_id)
                .where(
                    GlAccount.company_id == company_id,
                    GlAccount.is_active,
                    GlAccount.account_type.not_in(("Bank", "Cash")),
                )
                .order_by(GlAccount.account_code)
            )
            .mappings()
            .all()
        )
        centres = self.options(company_id).cost_centres
        branches = self._db.execute(
            select(Branch.id, Branch.code, Branch.name)
            .where(Branch.company_id == company_id, Branch.is_active)
            .order_by(Branch.name)
        ).mappings()
        return JournalOptions(
            approval_limit=APPROVAL_LIMIT,
            can_use_automatic=self._actor.can(JOURNAL_AUTO_LEDGERS),
            ledgers=[
                JournalOptionLedger(
                    id=r["id"],
                    account_code=r["account_code"],
                    account_name=r["account_name"],
                    class_type=r["class_type"],
                    account_type=r["account_type"],
                    party=_PARTY.get(r["account_type"]),
                    automatic=not r["allow_manual_entry"] and r["account_type"] not in _PARTY,
                )
                for r in rows
            ],
            cost_centres=centres,
            branches=[VoucherOptionCentre.model_validate(b) for b in branches],
        )

    def journal_parties(self, query: JournalPartyQuery) -> list[JournalParty]:
        require_company(self._db, self._actor, query.company_id)
        model: Any = Customer if query.party == "Customer" else Supplier
        # Customers and suppliers are not tied to one company in Sales / Purchases, so none is filtered out here.
        statement = select(model.id, model.name, model.code).where(model.is_active)
        if query.search:
            like = f"%{query.search.strip()}%"
            statement = statement.where(or_(model.name.like(like), model.code.like(like)))
        rows = self._db.execute(statement.order_by(model.name).limit(30)).mappings().all()
        return [JournalParty.model_validate(r) for r in rows]

    def create_journal(self, data: JournalVoucherCreate) -> VoucherDetail:
        company = require_company(self._db, self._actor, data.company_id)
        posting = PostingService(self._db, self._actor.id)
        if not posting.is_posting(company.id, data.voucher_date):
            raise ApiError(
                f"{company.code} does not post to the ledger on {data.voucher_date:%d %b %Y}: "
                "journals start from its accounting start date (Accounts > Go live)."
            )
        if data.branch_id is not None:
            branch = self._db.get(Branch, data.branch_id)
            if branch is None or branch.company_id != company.id:
                raise ApiError("Pick a branch of this company.", errors={"branchId": ["Not found."]})
        if data.reverse_on is not None:
            if data.reverse_on <= data.voucher_date:
                raise ApiError(
                    "The reversal date must be after the journal date.", errors={"reverseOn": ["Too early."]}
                )
            self._year(company.id, data.reverse_on)
        lines: list[VoucherLine] = []
        debit = credit = ZERO
        for index, line in enumerate(data.lines):
            field = f"lines[{index}]"
            dr, cr = money(line.debit), money(line.credit)
            if (dr > 0) == (cr > 0):
                raise ApiError(
                    "Each line has either a debit or a credit amount.", errors={f"{field}.debit": ["One of the two."]}
                )
            self._journal_ledger(company.id, line, field)
            if line.cost_centre_id is not None:
                self._cost_centre(company.id, line.cost_centre_id, f"{field}.costCentreId")
            debit += dr
            credit += cr
            lines.append(
                VoucherLine(
                    line_no=index + 1,
                    gl_account_id=line.gl_account_id,
                    amount=dr or cr,
                    entry_side="Dr" if dr else "Cr",
                    customer_id=line.customer_id,
                    supplier_id=line.supplier_id,
                    cost_centre_id=line.cost_centre_id,
                    narration=line.narration,
                    created_by_user_id=self._actor.id,
                )
            )
        if debit != credit:
            raise ApiError(
                f"Debits ({debit}) and credits ({credit}) must be equal; the difference is {abs(debit - credit)}.",
                errors={"lines": ["Does not balance."]},
            )
        year = self._year(company.id, data.voucher_date)
        document_type, letters = _SERIES["Journal"]
        voucher = Voucher(
            company_id=company.id,
            branch_id=data.branch_id,
            voucher_type="Journal",
            voucher_no=year_document_no(self._db, company.id, year, document_type, letters, self._actor.id),
            voucher_date=data.voucher_date,
            bank_account_id=None,
            reference_no=data.reference_no,
            amount=debit,
            narration=data.narration,
            reverse_on=data.reverse_on,
            status="Pending approval" if debit > APPROVAL_LIMIT else "Posted",
            created_at=now(),
            created_by_user_id=self._actor.id,
        )
        self._db.add(voucher)
        self._db.flush()
        for row in lines:
            row.voucher_id = voucher.id
            self._db.add(row)
        self._db.flush()
        if voucher.status == "Posted":
            self._post(voucher)
        self._db.commit()
        return self.get(voucher.id)

    def _journal_ledger(self, company_id: int, line: Any, field: str) -> None:
        ledger = self._db.get(GlAccount, line.gl_account_id)
        if ledger is None or ledger.company_id != company_id or not ledger.is_active:
            raise ApiError("Pick an active ledger of this company.", errors={f"{field}.glAccountId": ["Not found."]})
        if ledger.account_type in ("Bank", "Cash"):
            raise ApiError(
                f"{ledger.account_name} is a bank / cash ledger: use a payment, receipt or contra voucher.",
                errors={f"{field}.glAccountId": ["Not on a journal."]},
            )
        party = _PARTY.get(ledger.account_type)
        if party is None:
            if line.customer_id or line.supplier_id:
                raise ApiError(
                    f"A customer or supplier goes only on a debtors / creditors line, not {ledger.account_name}.",
                    errors={f"{field}.customerId": ["Not on this ledger."]},
                )
            if not ledger.allow_manual_entry and not self._actor.can(JOURNAL_AUTO_LEDGERS):
                raise ApiError(
                    f"{ledger.account_name} takes automatic postings; using it on a journal needs the "
                    "'automatic ledgers' permission.",
                    errors={f"{field}.glAccountId": ["Not allowed."]},
                )
            return
        if party == "Customer":
            if line.supplier_id or not line.customer_id:
                raise ApiError(
                    f"{ledger.account_name} is kept per customer: pick the customer.",
                    errors={f"{field}.customerId": ["Required."]},
                )
            found = self._db.get(Customer, line.customer_id)
            if found is None or not found.is_active:
                raise ApiError("Pick an active customer.", errors={f"{field}.customerId": ["Not found."]})
        else:
            if line.customer_id or not line.supplier_id:
                raise ApiError(
                    f"{ledger.account_name} is kept per supplier: pick the supplier.",
                    errors={f"{field}.supplierId": ["Required."]},
                )
            supplier = self._db.get(Supplier, line.supplier_id)
            if supplier is None or not supplier.is_active:
                raise ApiError("Pick an active supplier.", errors={f"{field}.supplierId": ["Not found."]})

    # ------------------------------------------------------------------ decisions
    def approve(self, voucher_id: int, data: VoucherDecision) -> VoucherDetail:
        voucher = self._pending_for_decision(voucher_id)
        voucher.status = "Posted"
        voucher.approved_by_user_id, voucher.approved_at = self._actor.id, now()
        voucher.decision_remarks = data.remarks
        self._post(voucher)
        self._touch(voucher)
        self._db.commit()
        return self.get(voucher.id)

    def reject(self, voucher_id: int, data: VoucherDecision) -> VoucherDetail:
        if not (data.remarks or "").strip():
            raise ApiError("Say why the voucher is rejected.", errors={"remarks": ["Required."]})
        voucher = self._pending_for_decision(voucher_id)
        voucher.status = "Rejected"
        voucher.approved_by_user_id, voucher.approved_at = self._actor.id, now()
        voucher.decision_remarks = data.remarks
        self._touch(voucher)
        self._db.commit()
        return self.get(voucher.id)

    def cancel(self, voucher_id: int, data: VoucherCancel) -> VoucherDetail:
        voucher = self._require(voucher_id)
        cheque = self._db.get(Cheque, voucher.cheque_id) if voucher.cheque_id else None
        if cheque is not None and cheque.status == "Cleared":
            raise Conflict(
                f"Cheque {cheque.cheque_no} on this voucher has cleared; enter a new voucher to undo it instead."
            )
        self.withdraw(voucher, date.today(), f"Voucher {voucher.voucher_no} cancelled: {data.reason}")
        voucher.cancel_reason = data.reason
        if cheque is not None and cheque.status in ("In hand", "Deposited", "Issued"):
            cheque.status = "Cancelled"
            cheque.remarks = f"Voucher cancelled: {data.reason}"[:300]
            cheque.updated_at, cheque.updated_by_user_id = now(), self._actor.id
        self._db.commit()
        return self.get(voucher.id)

    def withdraw(self, voucher: Voucher, on: date, narration: str) -> None:
        """Cancel without committing: a posted voucher's journal is reversed (dated `on`). Used by cancel and by a
        bounced cheque (the cheque register commits)."""
        if voucher.status not in ("Posted", "Pending approval"):
            raise Conflict(f"Voucher {voucher.voucher_no} is {voucher.status.lower()}.")
        if voucher.status == "Posted" and voucher.journal_id is not None:
            posting = PostingService(self._db, self._actor.id)
            posting.reverse(source_type=SOURCE, source_id=voucher.id, on=on, narration=narration)
            if voucher.reversal_journal_id is not None:
                # The planned reversal is undone too (dated its own date if that is later), so nothing is left.
                posting.reverse(source_type=REVERSAL_SOURCE, source_id=voucher.id, on=on, narration=narration)
        voucher.status = "Cancelled"
        voucher.cancelled_by_user_id, voucher.cancelled_at = self._actor.id, now()
        voucher.cancel_reason = narration[:300]
        self._touch(voucher)

    # ------------------------------------------------------------------ read
    def search(self, query: VoucherQuery) -> Page[VoucherListItem]:
        require_company(self._db, self._actor, query.company_id)
        statement = self._select().where(Voucher.company_id == query.company_id)
        if query.voucher_type:
            statement = statement.where(Voucher.voucher_type == query.voucher_type)
        if query.status:
            statement = statement.where(Voucher.status == query.status)
        if query.date_from:
            statement = statement.where(Voucher.voucher_date >= query.date_from)
        if query.date_to:
            statement = statement.where(Voucher.voucher_date <= query.date_to)
        if query.search:
            like = f"%{query.search.strip()}%"
            statement = statement.where(
                or_(
                    Voucher.voucher_no.like(like),
                    Voucher.party_name.like(like),
                    Voucher.reference_no.like(like),
                    Voucher.narration.like(like),
                )
            )
        total = self._db.scalar(select(func.count()).select_from(statement.order_by(None).subquery())) or 0
        rows = (
            self._db.execute(
                statement.order_by(Voucher.voucher_date.desc(), Voucher.id.desc())
                .offset((query.page - 1) * query.page_size)
                .limit(query.page_size)
            )
            .mappings()
            .all()
        )
        return Page(items=[self._list_item(r) for r in rows], total=total, page=query.page, page_size=query.page_size)

    def get(self, voucher_id: int) -> VoucherDetail:
        voucher = self._require(voucher_id)
        row = self._db.execute(self._select().where(Voucher.id == voucher.id)).mappings().one()
        approver = self._name(voucher.approved_by_user_id)
        lines = (
            self._db.execute(
                select(
                    VoucherLine.line_no,
                    VoucherLine.gl_account_id,
                    GlAccount.account_code,
                    GlAccount.account_name,
                    VoucherLine.amount,
                    VoucherLine.gst_pct,
                    VoucherLine.cgst,
                    VoucherLine.sgst,
                    VoucherLine.igst,
                    CostCentre.name.label("cost_centre"),
                    VoucherLine.narration,
                    VoucherLine.entry_side,
                    func.coalesce(Customer.name, Supplier.name).label("party"),
                )
                .join(GlAccount, GlAccount.id == VoucherLine.gl_account_id)
                .outerjoin(CostCentre, CostCentre.id == VoucherLine.cost_centre_id)
                .outerjoin(Customer, Customer.id == VoucherLine.customer_id)
                .outerjoin(Supplier, Supplier.id == VoucherLine.supplier_id)
                .where(VoucherLine.voucher_id == voucher.id)
                .order_by(VoucherLine.line_no)
            )
            .mappings()
            .all()
        )
        branch = self._db.scalar(select(Branch.name).where(Branch.id == voucher.branch_id))
        return VoucherDetail(
            **self._list_item(row).model_dump(),
            company_id=voucher.company_id,
            branch_name=branch,
            payment_mode=voucher.payment_mode,
            reference_no=voucher.reference_no,
            is_inter_state=voucher.is_inter_state,
            narration=voucher.narration,
            entered_at=voucher.created_at,
            approved_by=approver,
            approved_at=voucher.approved_at,
            decision_remarks=voucher.decision_remarks,
            cancelled_at=voucher.cancelled_at,
            cancel_reason=voucher.cancel_reason,
            reverse_on=voucher.reverse_on,
            reversal_journal_id=voucher.reversal_journal_id,
            can_approve=voucher.status == "Pending approval"
            and self._actor.can(APPROVE)
            and voucher.created_by_user_id != self._actor.id,
            lines=[VoucherLineOut.model_validate(r) for r in lines],
        )

    # ------------------------------------------------------------------ posting
    def _post(self, voucher: Voucher) -> None:
        posting = PostingService(self._db, self._actor.id)
        if voucher.voucher_type == "Journal":
            self._post_journal(posting, voucher)
            return
        account = self._db.get(BankAccount, voucher.bank_account_id)
        assert account is not None
        branch = voucher.branch_id
        narration = " - ".join(x for x in (voucher.party_name, voucher.narration) if x) or None
        if voucher.voucher_type == "Contra":
            to_account = self._db.get(BankAccount, voucher.to_bank_account_id)
            assert to_account is not None
            lines = [
                Line.dr(to_account.gl_account_id, voucher.amount, branch_id=to_account.branch_id or branch),
                Line.cr(account.gl_account_id, voucher.amount, branch_id=account.branch_id or branch),
            ]
        else:
            acc = posting.accounts(voucher.company_id)
            rows = self._db.scalars(select(VoucherLine).where(VoucherLine.voucher_id == voucher.id)).all()
            ledgers: dict[tuple[int, int | None], Decimal] = defaultdict(lambda: ZERO)
            taxes = {"CGST": ZERO, "SGST": ZERO, "IGST": ZERO}
            for row in rows:
                ledgers[(row.gl_account_id, row.cost_centre_id)] += money(row.amount)
                taxes["CGST"] += money(row.cgst)
                taxes["SGST"] += money(row.sgst)
                taxes["IGST"] += money(row.igst)
            paying = voucher.voucher_type == "Payment"
            side = Line.dr if paying else Line.cr
            other = Line.cr if paying else Line.dr
            direction = "Input" if paying else "Output"
            lines = [
                side(ledger, amount, branch_id=branch, cost_centre_id=centre)
                for (ledger, centre), amount in ledgers.items()
            ]
            for component, amount in taxes.items():
                if amount:
                    lines.append(side(acc.tax(component, direction), amount, branch_id=branch))  # type: ignore[arg-type]
            tds = money(voucher.tds_amount or ZERO)
            lines.append(other(account.gl_account_id, money(voucher.amount) - tds, branch_id=branch))
            if tds:
                lines.append(Line.cr(acc.role("TDS_PAYABLE"), tds, branch_id=branch))
        journal = posting.post(
            company_id=voucher.company_id,
            journal_date=voucher.voucher_date,
            journal_type=voucher.voucher_type,
            source_type=SOURCE,
            source_id=voucher.id,
            branch_id=branch,
            narration=f"{voucher.voucher_type} voucher {voucher.voucher_no}" + (f": {narration}" if narration else ""),
            lines=lines,
        )
        if journal is None:
            raise PostingError(f"Voucher {voucher.voucher_no} could not be posted (the company is not posting).")
        voucher.journal_id = journal.id
        if (voucher.payment_mode or "").lower() == "cheque" and voucher.voucher_type != "Contra":
            voucher.cheque_id = register_cheque(
                self._db, company_id=voucher.company_id, branch_id=voucher.branch_id,
                direction="Issued" if voucher.voucher_type == "Payment" else "Received", cheque_no=voucher.reference_no,
                cheque_date=voucher.voucher_date, amount=money(voucher.amount) - money(voucher.tds_amount or ZERO),
                bank_name=None, bank_account_id=voucher.bank_account_id, party_name=voucher.party_name,
                source_type=CHEQUE_VOUCHER, source_id=voucher.id, user_id=self._actor.id,
            ).id  # fmt: skip

    def _post_journal(self, posting: PostingService, voucher: Voucher) -> None:
        rows = self._db.scalars(
            select(VoucherLine).where(VoucherLine.voucher_id == voucher.id).order_by(VoucherLine.line_no)
        ).all()

        def lines(flip: bool) -> list[Line]:
            out = []
            for row in rows:
                debit = (row.entry_side == "Dr") != flip
                out.append(
                    (Line.dr if debit else Line.cr)(
                        row.gl_account_id,
                        row.amount,
                        customer_id=row.customer_id,
                        supplier_id=row.supplier_id,
                        cost_centre_id=row.cost_centre_id,
                        branch_id=voucher.branch_id,
                        narration=row.narration,
                    )
                )
            return out

        title = f"Journal {voucher.voucher_no}: {voucher.narration}" if voucher.narration else voucher.voucher_no
        journal = posting.post(
            company_id=voucher.company_id,
            journal_date=voucher.voucher_date,
            journal_type="Manual",
            source_type=SOURCE,
            source_id=voucher.id,
            branch_id=voucher.branch_id,
            narration=title,
            lines=lines(flip=False),
        )
        if journal is None:
            raise PostingError(f"Journal {voucher.voucher_no} could not be posted (the company is not posting).")
        voucher.journal_id = journal.id
        if voucher.reverse_on is not None:
            reversal = posting.post(
                company_id=voucher.company_id,
                journal_date=voucher.reverse_on,
                journal_type="Manual",
                source_type=REVERSAL_SOURCE,
                source_id=voucher.id,
                branch_id=voucher.branch_id,
                narration=f"Planned reversal of journal {voucher.voucher_no} ({journal.journal_no})",
                lines=lines(flip=True),
            )
            voucher.reversal_journal_id = reversal.id if reversal is not None else None

    # ------------------------------------------------------------------ helpers
    def _require(self, voucher_id: int) -> Voucher:
        voucher = self._db.get(Voucher, voucher_id)
        if voucher is None or voucher.company_id not in visible_company_ids(self._db, self._actor):
            raise NotFound("Voucher not found.")
        return voucher

    def _pending_for_decision(self, voucher_id: int) -> Voucher:
        voucher = self._require(voucher_id)
        if voucher.status != "Pending approval":
            raise Conflict(f"Voucher {voucher.voucher_no} is {voucher.status.lower()}.")
        if not self._actor.can(APPROVE):
            raise Forbidden("Approving vouchers needs the approve permission.")
        if voucher.created_by_user_id == self._actor.id:
            raise Forbidden("A voucher is approved by someone other than the person who entered it.")
        return voucher

    def _account(self, company_id: int, account_id: int, field: str) -> BankAccount:
        account = self._db.get(BankAccount, account_id)
        if account is None or account.company_id != company_id or not account.is_active:
            raise ApiError("Pick an active bank or cash account of this company.", errors={field: ["Not found."]})
        return account

    def _line_ledger(self, company_id: int, ledger_id: int, field: str) -> None:
        ledger = self._db.get(GlAccount, ledger_id)
        if ledger is None or ledger.company_id != company_id or not ledger.is_active:
            raise ApiError("Pick an active ledger of this company.", errors={field: ["Not found."]})
        if ledger.account_type in ("Receivable", "Payable"):
            raise ApiError(
                f"{ledger.account_name} is kept per customer / supplier: use a receipt or supplier payment.",
                errors={field: ["Not allowed on a voucher."]},
            )
        if ledger.account_type in ("Bank", "Cash"):
            raise ApiError(
                f"{ledger.account_name} is a bank / cash ledger: use a contra.", errors={field: ["Use a contra."]}
            )
        if not ledger.allow_manual_entry:
            raise ApiError(f"{ledger.account_name} takes automatic postings only.", errors={field: ["Not allowed."]})

    def _cost_centre(self, company_id: int, centre_id: int, field: str) -> None:
        centre = self._db.get(CostCentre, centre_id)
        if centre is None or centre.company_id != company_id or not centre.is_active:
            raise ApiError("Pick an active cost centre of this company.", errors={field: ["Not found."]})

    def _year(self, company_id: int, on: date) -> FiscalYear:
        year = self._db.scalar(
            select(FiscalYear).where(
                FiscalYear.company_id == company_id,
                FiscalYear.is_active,
                FiscalYear.start_date <= on,
                FiscalYear.end_date >= on,
            )
        )
        if year is None:
            raise ApiError(f"No financial year covers {on:%d %b %Y}. Add it in Accounts > Financial years.")
        return year

    def _touch(self, voucher: Voucher) -> None:
        voucher.updated_at, voucher.updated_by_user_id = now(), self._actor.id

    def _name(self, user_id: int | None) -> str | None:
        if user_id is None:
            return None
        name = self._db.scalar(
            select(_person())
            .select_from(AppUser)
            .outerjoin(Employee, Employee.id == AppUser.employee_id)
            .where(AppUser.id == user_id)
        )
        return (name or "").strip() or None

    def _select(self) -> Select:  # type: ignore[type-arg]
        source, target = aliased(BankAccount, name="source"), aliased(BankAccount, name="target")
        return (
            select(Voucher, source, target, func.trim(_person()).label("entered_by"))
            .outerjoin(source, source.id == Voucher.bank_account_id)
            .outerjoin(target, target.id == Voucher.to_bank_account_id)
            .outerjoin(AppUser, AppUser.id == Voucher.created_by_user_id)
            .outerjoin(Employee, Employee.id == AppUser.employee_id)
        )

    @staticmethod
    def _list_item(row: Any) -> VoucherListItem:
        v: Voucher = row["Voucher"]
        return VoucherListItem(
            id=v.id,
            voucher_no=v.voucher_no,
            voucher_type=v.voucher_type,
            voucher_date=v.voucher_date,
            account=account_label(row["source"]) if row["source"] is not None else None,
            to_account=account_label(row["target"]) if row["target"] is not None else None,
            party_name=v.party_name,
            amount=v.amount,
            tds_amount=v.tds_amount,
            status=v.status,
            entered_by=row["entered_by"],
            journal_id=v.journal_id,
        )
