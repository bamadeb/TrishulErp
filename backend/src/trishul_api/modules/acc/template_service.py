"""Quick entries (step 4.3): saved payment / receipt / contra / journal templates.

A template only fills in the voucher or journal form; the voucher is then saved through VoucherService with its
usual checks (approval above the limit, bank / cash rules, posting dates). Line amounts may be left empty to be typed
each time. On a journal template the customer / supplier of a debtors / creditors line is optional (picked when
used), and a journal template whose lines all have amounts must balance. Templates are per company, visible to
every voucher user; entering, changing and removing them needs acc.voucher.manage (the route checks it).

A template keeps working when a ledger, account or cost centre it names is later deactivated: the detail flags the
line (problem) and the form makes the user pick again.
"""

from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.concurrency import check_row_version
from trishul_api.common.errors import ApiError, Conflict, NotFound
from trishul_api.db.models import (
    BankAccount,
    Branch,
    CostCentre,
    Customer,
    GlAccount,
    Supplier,
    Voucher,
    VoucherLine,
    VoucherTemplate,
    VoucherTemplateLine,
)
from trishul_api.modules.acc.common import JOURNAL_AUTO_LEDGERS, now, require_company, visible_company_ids
from trishul_api.modules.acc.posting import ZERO, money
from trishul_api.modules.acc.template_schemas import (
    VoucherTemplateCreate,
    VoucherTemplateDetail,
    VoucherTemplateFromVoucher,
    VoucherTemplateItem,
    VoucherTemplateLineIn,
    VoucherTemplateLineOut,
    VoucherTemplateUpdate,
)
from trishul_api.modules.acc.voucher_service import account_label

_PARTY = {"Receivable": "Customer", "Payable": "Supplier"}
_NOT_ON_VOUCHER_LINES = {"Receivable", "Payable", "Bank", "Cash"}


class TemplateService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    # ------------------------------------------------------------------ read
    def templates(self, company_id: int) -> list[VoucherTemplateItem]:
        require_company(self._db, self._actor, company_id)
        templates = self._db.scalars(
            select(VoucherTemplate)
            .where(VoucherTemplate.company_id == company_id, VoucherTemplate.is_active)
            .order_by(VoucherTemplate.name)
        ).all()
        items = []
        for t in templates:
            detail = self._detail(t)
            fixed = [line.amount for line in detail.lines if line.amount is not None]
            if t.voucher_type == "Journal":
                fixed = [line.amount for line in detail.lines if line.amount is not None and line.entry_side == "Dr"]
            account = self._db.get(BankAccount, t.bank_account_id) if t.bank_account_id else None
            items.append(
                VoucherTemplateItem(
                    id=t.id,
                    name=t.name,
                    voucher_type=t.voucher_type,
                    account=account_label(account) if account is not None else None,
                    line_count=len(detail.lines),
                    fixed_amount=t.amount if t.voucher_type == "Contra" else (sum(fixed, ZERO) if fixed else None),
                    narration=t.narration,
                    problems=len(detail.problems) + sum(1 for line in detail.lines if line.problem),
                    row_version=t.row_version,
                )
            )
        return items

    def get(self, template_id: int) -> VoucherTemplateDetail:
        return self._detail(self._require(template_id))

    # ------------------------------------------------------------------ write
    def create(self, data: VoucherTemplateCreate) -> VoucherTemplateDetail:
        require_company(self._db, self._actor, data.company_id)
        self._check(data.company_id, data)
        self._unique_name(data.company_id, data.name, None)
        template = VoucherTemplate(company_id=data.company_id, created_at=now(), created_by_user_id=self._actor.id)
        self._apply(template, data)
        self._db.add(template)
        self._db.flush()
        self._replace_lines(template, data.lines)
        self._db.commit()
        return self.get(template.id)

    def update(self, template_id: int, row_version: bytes, data: VoucherTemplateUpdate) -> VoucherTemplateDetail:
        template = self._require(template_id)
        check_row_version(template.row_version, row_version)
        self._check(template.company_id, data)
        self._unique_name(template.company_id, data.name, template.id)
        self._apply(template, data)
        template.updated_at, template.updated_by_user_id = now(), self._actor.id
        self._replace_lines(template, data.lines)
        self._db.commit()
        return self.get(template.id)

    def delete(self, template_id: int, row_version: bytes) -> None:
        template = self._require(template_id)
        check_row_version(template.row_version, row_version)
        template.is_active = False
        template.updated_at, template.updated_by_user_id = now(), self._actor.id
        for line in self._lines(template.id):
            line.is_active = False
        self._db.commit()

    def from_voucher(self, voucher_id: int, data: VoucherTemplateFromVoucher) -> VoucherTemplateDetail:
        """Save an existing voucher as a template: same accounts, lines and amounts (changeable afterwards)."""
        voucher = self._db.get(Voucher, voucher_id)
        if voucher is None or voucher.company_id not in visible_company_ids(self._db, self._actor):
            raise NotFound("Voucher not found.")
        rows = self._db.scalars(
            select(VoucherLine)
            .where(VoucherLine.voucher_id == voucher.id, VoucherLine.is_active)
            .order_by(VoucherLine.line_no)
        ).all()
        journal = voucher.voucher_type == "Journal"
        taxable = sum((r.amount for r in rows), ZERO)
        tds_pct = ZERO
        if voucher.voucher_type == "Payment" and voucher.tds_amount and taxable:
            tds_pct = min(money(voucher.tds_amount * 100 / taxable), Decimal("99.99"))
        body = VoucherTemplateCreate(
            company_id=voucher.company_id,
            name=data.name,
            voucher_type=voucher.voucher_type,
            bank_account_id=voucher.bank_account_id,
            to_bank_account_id=voucher.to_bank_account_id,
            branch_id=voucher.branch_id,
            payment_mode=voucher.payment_mode,
            party_name=voucher.party_name,
            is_inter_state=voucher.is_inter_state,
            amount=voucher.amount if voucher.voucher_type == "Contra" else None,
            tds_pct=tds_pct,
            reverse_next_month=journal and voucher.reverse_on is not None,
            narration=voucher.narration,
            lines=[
                VoucherTemplateLineIn(
                    gl_account_id=r.gl_account_id,
                    entry_side=r.entry_side if journal else None,
                    amount=r.amount,
                    gst_pct=ZERO if journal else r.gst_pct,
                    cost_centre_id=r.cost_centre_id,
                    customer_id=r.customer_id,
                    supplier_id=r.supplier_id,
                    narration=r.narration,
                )
                for r in rows
            ],
        )
        return self.create(body)

    # ------------------------------------------------------------------ checks
    def _check(self, company_id: int, data: VoucherTemplateUpdate) -> None:
        kind = data.voucher_type
        if kind == "Journal":
            if data.bank_account_id or data.to_bank_account_id or data.amount or data.tds_pct:
                raise ApiError("A journal has no bank or cash account, contra amount or TDS.")
        else:
            if data.bank_account_id is None:
                raise ApiError("Pick the usual bank or cash account.", errors={"bankAccountId": ["Required."]})
            self._account(company_id, data.bank_account_id, "bankAccountId")
            if data.reverse_next_month:
                raise ApiError("Only a journal reverses automatically.", errors={"reverseNextMonth": ["Journal only."]})
        if kind == "Contra":
            if data.lines:
                raise ApiError("A contra moves money between two accounts; it has no ledger lines.")
            if data.to_bank_account_id is None:
                raise ApiError("Pick the account the money goes to.", errors={"toBankAccountId": ["Required."]})
            self._account(company_id, data.to_bank_account_id, "toBankAccountId")
            if data.to_bank_account_id == data.bank_account_id:
                raise ApiError("Pick two different accounts.", errors={"toBankAccountId": ["Same account."]})
            if data.tds_pct:
                raise ApiError("TDS is only on payments.", errors={"tdsPct": ["Not on a contra."]})
        elif data.to_bank_account_id is not None or data.amount is not None:
            raise ApiError("Only a contra has a second account and a single amount.")
        if kind == "Receipt" and data.tds_pct:
            raise ApiError("TDS is only on payments.", errors={"tdsPct": ["Not on a receipt."]})
        if data.branch_id is not None:
            branch = self._db.get(Branch, data.branch_id)
            if branch is None or branch.company_id != company_id or not branch.is_active:
                raise ApiError("Pick a branch of this company.", errors={"branchId": ["Not found."]})
        if kind in ("Payment", "Receipt") and not data.lines:
            raise ApiError("Add at least one line.", errors={"lines": ["Required."]})
        if kind == "Journal" and len(data.lines) < 2:
            raise ApiError("A journal has at least two lines.", errors={"lines": ["At least two."]})
        debit = credit = ZERO
        all_amounts = True
        for index, line in enumerate(data.lines):
            field = f"lines[{index}]"
            if line.cost_centre_id is not None:
                centre = self._db.get(CostCentre, line.cost_centre_id)
                if centre is None or centre.company_id != company_id or not centre.is_active:
                    raise ApiError(
                        "Pick an active cost centre of this company.", errors={f"{field}.costCentreId": ["Not found."]}
                    )
            problem = self._line_problem(company_id, kind, line)
            if problem:
                raise ApiError(problem, errors={f"{field}.glAccountId": [problem]})
            if kind == "Journal":
                if line.entry_side is None:
                    raise ApiError("Say whether each line is Dr or Cr.", errors={f"{field}.entrySide": ["Required."]})
                if line.gst_pct:
                    raise ApiError("Journal lines have no GST.", errors={f"{field}.gstPct": ["Not on a journal."]})
                if line.amount is None:
                    all_amounts = False
                elif line.entry_side == "Dr":
                    debit += money(line.amount)
                else:
                    credit += money(line.amount)
            elif line.entry_side or line.customer_id or line.supplier_id:
                raise ApiError("Dr / Cr and customers / suppliers are only on journal lines.")
        if kind == "Journal":
            sides = {line.entry_side for line in data.lines}
            if sides != {"Dr", "Cr"}:
                raise ApiError("A journal needs at least one Dr and one Cr line.", errors={"lines": ["One side only."]})
            if all_amounts and debit != credit:
                raise ApiError(
                    f"With every amount filled in, debits ({debit}) must equal credits ({credit}); "
                    "leave an amount empty to type it each time.",
                    errors={"lines": ["Does not balance."]},
                )

    def _line_problem(self, company_id: int, kind: str, line: Any) -> str | None:
        """Why the ledger / party of a line cannot be used on this kind of voucher now (None: fine)."""
        ledger = self._db.get(GlAccount, line.gl_account_id)
        if ledger is None or ledger.company_id != company_id:
            return "The ledger is not of this company."
        if not ledger.is_active:
            return f"{ledger.account_name} is inactive."
        if kind != "Journal":
            if ledger.account_type in _NOT_ON_VOUCHER_LINES:
                return f"{ledger.account_name} cannot be a {kind.lower()} line (customer / supplier or bank / cash)."
            if not ledger.allow_manual_entry:
                return f"{ledger.account_name} takes automatic postings only."
            return None
        if ledger.account_type in ("Bank", "Cash"):
            return f"{ledger.account_name} is a bank / cash ledger: use a payment, receipt or contra."
        party = _PARTY.get(ledger.account_type)
        if party is None:
            if line.customer_id or line.supplier_id:
                return f"A customer or supplier goes only on a debtors / creditors line, not {ledger.account_name}."
            if not ledger.allow_manual_entry and not self._actor.can(JOURNAL_AUTO_LEDGERS):
                return f"{ledger.account_name} takes automatic postings (needs the 'automatic ledgers' permission)."
            return None
        if party == "Customer":
            if line.supplier_id:
                return f"{ledger.account_name} is kept per customer, not supplier."
            if line.customer_id:
                customer = self._db.get(Customer, line.customer_id)
                if customer is None or not customer.is_active:
                    return "The customer is inactive."
        else:
            if line.customer_id:
                return f"{ledger.account_name} is kept per supplier, not customer."
            if line.supplier_id:
                supplier = self._db.get(Supplier, line.supplier_id)
                if supplier is None or not supplier.is_active:
                    return "The supplier is inactive."
        return None

    def _account(self, company_id: int, account_id: int, field: str) -> BankAccount:
        account = self._db.get(BankAccount, account_id)
        if account is None or account.company_id != company_id or not account.is_active:
            raise ApiError("Pick an active bank or cash account of this company.", errors={field: ["Not found."]})
        return account

    def _unique_name(self, company_id: int, name: str, own_id: int | None) -> None:
        statement = select(func.count()).where(
            VoucherTemplate.company_id == company_id,
            VoucherTemplate.is_active,
            VoucherTemplate.name == name.strip(),
        )
        if own_id is not None:
            statement = statement.where(VoucherTemplate.id != own_id)
        if self._db.scalar(statement):
            raise Conflict(f"A quick entry called '{name.strip()}' already exists.")

    # ------------------------------------------------------------------ helpers
    def _apply(self, template: VoucherTemplate, data: VoucherTemplateUpdate) -> None:
        template.name = data.name.strip()
        template.voucher_type = data.voucher_type
        template.bank_account_id = data.bank_account_id
        template.to_bank_account_id = data.to_bank_account_id
        template.branch_id = data.branch_id
        template.payment_mode = data.payment_mode
        template.party_name = (data.party_name or "").strip() or None
        template.is_inter_state = data.is_inter_state and data.voucher_type in ("Payment", "Receipt")
        template.amount = money(data.amount) if data.amount is not None else None
        template.tds_pct = data.tds_pct
        template.reverse_next_month = data.reverse_next_month
        template.narration = (data.narration or "").strip() or None

    def _replace_lines(self, template: VoucherTemplate, lines: list[VoucherTemplateLineIn]) -> None:
        for old in self._lines(template.id):
            self._db.delete(old)
        self._db.flush()
        for index, line in enumerate(lines):
            self._db.add(
                VoucherTemplateLine(
                    voucher_template_id=template.id,
                    line_no=index + 1,
                    gl_account_id=line.gl_account_id,
                    entry_side=line.entry_side,
                    amount=money(line.amount) if line.amount is not None else None,
                    gst_pct=line.gst_pct,
                    cost_centre_id=line.cost_centre_id,
                    customer_id=line.customer_id,
                    supplier_id=line.supplier_id,
                    narration=(line.narration or "").strip() or None,
                    created_by_user_id=self._actor.id,
                )
            )
        self._db.flush()

    def _lines(self, template_id: int) -> list[VoucherTemplateLine]:
        return list(
            self._db.scalars(
                select(VoucherTemplateLine)
                .where(VoucherTemplateLine.voucher_template_id == template_id)
                .order_by(VoucherTemplateLine.line_no)
            ).all()
        )

    def _require(self, template_id: int) -> VoucherTemplate:
        template = self._db.get(VoucherTemplate, template_id)
        if (
            template is None
            or not template.is_active
            or template.company_id not in visible_company_ids(self._db, self._actor)
        ):
            raise NotFound("Quick entry not found.")
        return template

    def _detail(self, t: VoucherTemplate) -> VoucherTemplateDetail:
        problems = []
        for account_id in (t.bank_account_id, t.to_bank_account_id):
            if account_id is not None:
                account = self._db.get(BankAccount, account_id)
                if account is None or not account.is_active:
                    problems.append("A bank or cash account of this quick entry is inactive: pick another.")
        if t.branch_id is not None:
            branch = self._db.get(Branch, t.branch_id)
            if branch is None or not branch.is_active:
                problems.append("The branch is inactive.")
        lines = []
        for row in self._lines(t.id):
            if not row.is_active:
                continue
            ledger = self._db.get(GlAccount, row.gl_account_id)
            party = None
            if row.customer_id:
                party = self._db.scalar(select(Customer.name).where(Customer.id == row.customer_id))
            elif row.supplier_id:
                party = self._db.scalar(select(Supplier.name).where(Supplier.id == row.supplier_id))
            problem = self._line_problem(t.company_id, t.voucher_type, row)
            centre_id = row.cost_centre_id
            if centre_id is not None:
                centre = self._db.get(CostCentre, centre_id)
                if centre is None or not centre.is_active:
                    problem = problem or "The cost centre is inactive."
            lines.append(
                VoucherTemplateLineOut(
                    line_no=row.line_no,
                    gl_account_id=row.gl_account_id,
                    account_code=ledger.account_code if ledger else "",
                    account_name=ledger.account_name if ledger else "",
                    entry_side=row.entry_side,
                    amount=row.amount,
                    gst_pct=row.gst_pct,
                    cost_centre_id=centre_id,
                    customer_id=row.customer_id,
                    supplier_id=row.supplier_id,
                    party=party,
                    narration=row.narration,
                    problem=problem,
                )
            )
        return VoucherTemplateDetail(
            id=t.id,
            company_id=t.company_id,
            name=t.name,
            voucher_type=t.voucher_type,
            bank_account_id=t.bank_account_id,
            to_bank_account_id=t.to_bank_account_id,
            branch_id=t.branch_id,
            payment_mode=t.payment_mode,
            party_name=t.party_name,
            is_inter_state=t.is_inter_state,
            amount=t.amount,
            tds_pct=t.tds_pct,
            reverse_next_month=t.reverse_next_month,
            narration=t.narration,
            problems=problems,
            lines=lines,
            row_version=t.row_version,
        )
