"""Cheque / PDC register (step 3.2).

Received cheques
  PDC  --bank (on/after its date: makes an Advance receipt)-->  Deposited
  In hand (a cheque receipt or receipt voucher)  --deposit-->  Deposited  --clear-->  Cleared
  In hand / Deposited  --bounce-->  Bounced: the receipt's allocations are undone, its journal reversed and it is
                                    marked Bounced (a voucher is cancelled)
Issued cheques
  PDC  --bank (on/after its date: makes a supplier payment)-->  Issued
  Issued (a cheque supplier payment or payment voucher)  --clear-->  Cleared
  Issued  --bounce (bounced or stopped)-->  Bounced: the payment's allocations are undone, journal reversed, cancelled
A PDC not yet banked can be cancelled. Bank charges on a bounce post Dr Bank charges / Cr the cheque's bank account
(only for a company that posts on that date). Receipts and payments themselves post when they are made, so deposit
and clear do not touch the ledger; bank reconciliation (step 3.4) matches them to the statement.
"""

from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import ApiError, Conflict, NotFound
from trishul_api.common.schemas import Page
from trishul_api.db.models import (
    AppUser,
    BankAccount,
    Branch,
    Cheque,
    Customer,
    Employee,
    Receipt,
    Supplier,
    SupplierPayment,
    Voucher,
)
from trishul_api.modules.acc.cheque_register import CUSTOMER_RECEIPT, SUPPLIER_PAYMENT, VOUCHER
from trishul_api.modules.acc.cheque_schemas import (
    ChequeAction,
    ChequeBank,
    ChequeBounce,
    ChequeCancel,
    ChequeClear,
    ChequeDeposit,
    ChequeDetail,
    ChequeListItem,
    ChequeParty,
    ChequePartyQuery,
    ChequeQuery,
    PdcCreate,
)
from trishul_api.modules.acc.common import CHEQUE_MANAGE, now, require_company, visible_company_ids
from trishul_api.modules.acc.posting import Line, PostingService, money
from trishul_api.modules.acc.voucher_service import VoucherService, account_label
from trishul_api.modules.pur.account_schemas import PaymentCreate
from trishul_api.modules.pur.account_service import AccountService
from trishul_api.modules.sal.account_schemas import ReceiptCreate
from trishul_api.modules.sal.account_service import SalesAccountService

CHARGES = "CHEQUE_CHARGES"


def _bad(field: str, message: str) -> ApiError:
    return ApiError(message, errors={field: [message]})


class ChequeService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    # ------------------------------------------------------------------ PDC
    def create_pdc(self, data: PdcCreate) -> ChequeDetail:
        company = require_company(self._db, self._actor, data.company_id)
        branch = self._db.get(Branch, data.branch_id)
        if branch is None or branch.company_id != company.id or not branch.is_active:
            raise _bad("branchId", "Pick an active branch of this company.")
        if not self._actor.can_use_branch(branch.id):
            raise _bad("branchId", "You do not work in this branch.")
        if data.cheque_date <= date.today():
            raise _bad(
                "chequeDate", "A post-dated cheque is dated after today; enter today's cheque as a receipt or payment."
            )
        received = data.direction == "Received"
        if received:
            customer = self._db.get(Customer, data.customer_id) if data.customer_id else None
            if customer is None or not customer.is_active:  # customers are shared across companies, as in Sales
                raise _bad("customerId", "Pick an active customer.")
            if data.supplier_id:
                raise _bad("supplierId", "A received cheque is from a customer.")
        else:
            supplier = self._db.get(Supplier, data.supplier_id) if data.supplier_id else None
            if supplier is None or not supplier.is_active:  # as in Purchases: any active supplier
                raise _bad("supplierId", "Pick an active supplier.")
            if data.customer_id:
                raise _bad("customerId", "An issued cheque is to a supplier.")
            if data.bank_account_id is None:
                raise _bad("bankAccountId", "Say which of our bank accounts the cheque is drawn on.")
        if data.bank_account_id is not None:
            self._bank(company.id, data.bank_account_id, "bankAccountId")
        cheque = Cheque(
            company_id=company.id,
            branch_id=branch.id,
            direction=data.direction,
            cheque_no=data.cheque_no.strip(),
            cheque_date=data.cheque_date,
            amount=money(data.amount),
            bank_name=data.bank_name,
            bank_account_id=data.bank_account_id,
            customer_id=data.customer_id if received else None,
            supplier_id=None if received else data.supplier_id,
            status="PDC",
            remarks=data.remarks,
            created_at=now(),
            created_by_user_id=self._actor.id,
        )
        self._db.add(cheque)
        self._db.commit()
        return self.get(cheque.id)

    def bank(self, cheque_id: int, data: ChequeBank) -> ChequeDetail:
        """A post-dated cheque whose date has come becomes a receipt (Advance, to allocate in Sales) or a payment."""
        cheque = self._require(cheque_id)
        self._need(cheque, "bank")
        if data.on < cheque.cheque_date:
            raise _bad("on", f"The cheque is dated {cheque.cheque_date:%d %b %Y}; it can't be banked before that.")
        if data.on > date.today():
            raise _bad("on", "The date can't be in the future.")
        account_id = data.bank_account_id or cheque.bank_account_id
        if account_id is None:
            raise _bad("bankAccountId", "Say which of our bank accounts it goes through.")
        self._bank(cheque.company_id, account_id, "bankAccountId")
        assert cheque.branch_id is not None
        cheque.bank_account_id = account_id
        self._touch(cheque)
        if cheque.direction == "Received":
            assert cheque.customer_id is not None
            cheque.status, cheque.deposit_date = "Deposited", data.on
            SalesAccountService(self._db, self._actor).create_receipt(
                ReceiptCreate(
                    customer_id=cheque.customer_id, branch_id=cheque.branch_id, receipt_date=data.on,
                    receipt_type="Advance", payment_mode="Cheque", amount=cheque.amount,
                    reference_no=cheque.cheque_no, bank_name=cheque.bank_name, cheque_date=cheque.cheque_date,
                    bank_account_id=account_id, remarks=f"Post-dated cheque {cheque.cheque_no} banked",
                ),
                cheque_id=cheque.id,
            )  # fmt: skip
        else:
            assert cheque.supplier_id is not None
            cheque.status = "Issued"
            AccountService(self._db, self._actor).create_payment(
                PaymentCreate(
                    supplier_id=cheque.supplier_id, branch_id=cheque.branch_id, payment_date=data.on,
                    payment_mode="Cheque", amount=cheque.amount, reference_no=cheque.cheque_no,
                    bank_name=cheque.bank_name, cheque_date=cheque.cheque_date, bank_account_id=account_id,
                    remarks=f"Post-dated cheque {cheque.cheque_no} due",
                ),
                cheque_id=cheque.id,
            )  # fmt: skip
        return self.get(cheque.id)

    def cancel(self, cheque_id: int, data: ChequeCancel) -> ChequeDetail:
        cheque = self._require(cheque_id)
        self._need(cheque, "cancel")
        cheque.status = "Cancelled"
        cheque.remarks = f"Cancelled: {data.reason}"[:300]
        self._touch(cheque)
        self._db.commit()
        return self.get(cheque.id)

    # ------------------------------------------------------------------ life of a cheque
    def deposit(self, cheque_id: int, data: ChequeDeposit) -> ChequeDetail:
        cheque = self._require(cheque_id)
        self._need(cheque, "deposit")
        self._check_date(data.deposit_date, cheque, "depositDate")
        if cheque.bank_account_id is None:
            if data.bank_account_id is None:
                raise _bad("bankAccountId", "Say which of our bank accounts it is deposited in.")
            cheque.bank_account_id = self._bank(cheque.company_id, data.bank_account_id, "bankAccountId").id
        elif data.bank_account_id not in (None, cheque.bank_account_id):
            raise _bad("bankAccountId", "The receipt already went into another account; deposit it there.")
        cheque.status, cheque.deposit_date = "Deposited", data.deposit_date
        self._touch(cheque)
        self._db.commit()
        return self.get(cheque.id)

    def clear(self, cheque_id: int, data: ChequeClear) -> ChequeDetail:
        cheque = self._require(cheque_id)
        self._need(cheque, "clear")
        self._check_date(data.clearing_date, cheque, "clearingDate")
        if cheque.deposit_date and data.clearing_date < cheque.deposit_date:
            raise _bad("clearingDate", "It can't clear before it was deposited.")
        if cheque.direction == "Received" and cheque.deposit_date is None:
            cheque.deposit_date = data.clearing_date
        cheque.status, cheque.clearing_date = "Cleared", data.clearing_date
        self._touch(cheque)
        self._db.commit()
        return self.get(cheque.id)

    def bounce(self, cheque_id: int, data: ChequeBounce) -> ChequeDetail:
        cheque = self._require(cheque_id)
        self._need(cheque, "bounce")
        on = data.bounce_date
        self._check_date(on, cheque, "bounceDate")
        if cheque.deposit_date and on < cheque.deposit_date:
            raise _bad("bounceDate", "It can't bounce before it was deposited.")
        reason = data.reason.strip()
        kind, source_id = cheque.source_document_type, cheque.source_document_id
        if kind == CUSTOMER_RECEIPT and source_id:
            SalesAccountService(self._db, self._actor).bounce_receipt(source_id, on, reason)
        elif kind == SUPPLIER_PAYMENT and source_id:
            AccountService(self._db, self._actor).bounce_payment(source_id, on, reason)
        elif kind == VOUCHER and source_id:
            voucher = self._db.get(Voucher, source_id)
            assert voucher is not None
            VoucherService(self._db, self._actor).withdraw(voucher, on, f"Cheque {cheque.cheque_no} bounced: {reason}")
        charges = money(data.bank_charges)
        if charges:
            cheque.bank_charges = charges
            cheque.charges_journal_id = self._post_charges(cheque, on, charges)
        cheque.status, cheque.bounce_date, cheque.bounce_reason = "Bounced", on, reason
        self._touch(cheque)
        self._db.commit()
        return self.get(cheque.id)

    def _post_charges(self, cheque: Cheque, on: date, charges: Decimal) -> int | None:
        if cheque.bank_account_id is None:
            raise _bad("bankCharges", "The cheque has no bank account to charge.")
        posting = PostingService(self._db, self._actor.id)
        if not posting.is_posting(cheque.company_id, on):
            return None
        bank = self._db.get(BankAccount, cheque.bank_account_id)
        assert bank is not None
        journal = posting.post(
            company_id=cheque.company_id,
            journal_date=on,
            journal_type="Payment",
            source_type=CHARGES,
            source_id=cheque.id,
            branch_id=cheque.branch_id,
            narration=f"Bank charges on bounced cheque {cheque.cheque_no}",
            lines=[
                Line.dr(posting.accounts(cheque.company_id).role("BANK_CHARGES"), charges, branch_id=cheque.branch_id),
                Line.cr(bank.gl_account_id, charges, branch_id=cheque.branch_id),
            ],
        )
        return journal.id if journal else None

    # ------------------------------------------------------------------ read
    def search(self, query: ChequeQuery) -> Page[ChequeListItem]:
        require_company(self._db, self._actor, query.company_id)
        statement = self._select().where(Cheque.company_id == query.company_id)
        if query.direction:
            statement = statement.where(Cheque.direction == query.direction)
        if query.status:
            statement = statement.where(Cheque.status == query.status)
        if query.due_only:
            statement = statement.where(Cheque.status == "PDC", Cheque.cheque_date <= date.today())
        if query.date_from:
            statement = statement.where(Cheque.cheque_date >= query.date_from)
        if query.date_to:
            statement = statement.where(Cheque.cheque_date <= query.date_to)
        if query.search:
            like = f"%{query.search.strip()}%"
            statement = statement.where(
                or_(
                    Cheque.cheque_no.like(like),
                    Cheque.bank_name.like(like),
                    Cheque.party_name.like(like),
                    Customer.name.like(like),
                    Supplier.name.like(like),
                    Receipt.receipt_no.like(like),
                    SupplierPayment.payment_no.like(like),
                    Voucher.voucher_no.like(like),
                )
            )
        # Count on the id alone: the joined rows repeat column names, which SQL Server rejects in a subquery.
        total = self._db.scalar(statement.with_only_columns(func.count(Cheque.id)).order_by(None)) or 0
        rows = (
            self._db.execute(
                statement.order_by(Cheque.cheque_date.desc(), Cheque.id.desc())
                .offset((query.page - 1) * query.page_size)
                .limit(query.page_size)
            )
            .mappings()
            .all()
        )
        return Page(items=[self._item(r) for r in rows], total=total, page=query.page, page_size=query.page_size)

    def get(self, cheque_id: int) -> ChequeDetail:
        cheque = self._require(cheque_id)
        row = self._db.execute(self._select().where(Cheque.id == cheque.id)).mappings().one()
        entered_by = self._db.scalar(
            select(func.coalesce(Employee.first_name + " " + func.coalesce(Employee.last_name, ""), AppUser.username))
            .select_from(AppUser)
            .outerjoin(Employee, Employee.id == AppUser.employee_id)
            .where(AppUser.id == cheque.created_by_user_id)
        )
        return ChequeDetail(
            **self._item(row).model_dump(),
            company_id=cheque.company_id,
            branch_id=cheque.branch_id,
            customer_id=cheque.customer_id,
            supplier_id=cheque.supplier_id,
            bank_account_id=cheque.bank_account_id,
            bounce_reason=cheque.bounce_reason,
            bank_charges=cheque.bank_charges or Decimal(0),
            charges_journal_id=cheque.charges_journal_id,
            remarks=cheque.remarks,
            entered_by=(entered_by or "").strip() or None,
            entered_at=cheque.created_at,
            actions=self._actions(cheque),
        )

    def parties(self, query: ChequePartyQuery) -> list[ChequeParty]:
        require_company(self._db, self._actor, query.company_id)
        model: Any = Customer if query.direction == "Received" else Supplier
        # Customers and suppliers are not tied to one company in Sales / Purchases, so none is filtered out here.
        statement = select(model.id, model.name, model.code).where(model.is_active)
        if query.search:
            like = f"%{query.search.strip()}%"
            statement = statement.where(or_(model.name.like(like), model.code.like(like)))
        rows = self._db.execute(statement.order_by(model.name).limit(30)).mappings().all()
        return [ChequeParty.model_validate(r) for r in rows]

    # ------------------------------------------------------------------ helpers
    def _actions(self, cheque: Cheque) -> list[ChequeAction]:
        if not self._actor.can(CHEQUE_MANAGE):
            return []
        received = cheque.direction == "Received"
        status = cheque.status
        if status == "PDC":
            return ["bank", "cancel"] if cheque.cheque_date <= date.today() else ["cancel"]
        if received and status == "In hand":
            return ["deposit", "clear", "bounce"]
        if received and status == "Deposited":
            return ["clear", "bounce"]
        if not received and status == "Issued":
            return ["clear", "bounce"]
        return []

    def _need(self, cheque: Cheque, action: ChequeAction) -> None:
        if action not in self._actions(cheque):
            if action == "bank" and cheque.status == "PDC":
                raise Conflict(
                    f"Cheque {cheque.cheque_no} is dated {cheque.cheque_date:%d %b %Y}; bank it on or after that."
                )
            raise Conflict(f"Cheque {cheque.cheque_no} is {cheque.status.lower()}; it can't be {_PAST[action]} now.")

    def _check_date(self, on: date, cheque: Cheque, field: str) -> None:
        if on > date.today():
            raise _bad(field, "The date can't be in the future.")
        if on < cheque.cheque_date:
            raise _bad(field, f"The cheque is dated {cheque.cheque_date:%d %b %Y}.")

    def _bank(self, company_id: int, account_id: int, field: str) -> BankAccount:
        account = self._db.get(BankAccount, account_id)
        if account is None or account.company_id != company_id or not account.is_active:
            raise _bad(field, "Pick an active bank account of this company.")
        if account.account_type == "Cash":
            raise _bad(field, "Cheques go through a bank account, not cash.")
        return account

    def _require(self, cheque_id: int) -> Cheque:
        cheque = self._db.get(Cheque, cheque_id)
        if cheque is None or cheque.company_id not in visible_company_ids(self._db, self._actor):
            raise NotFound("Cheque not found.")
        return cheque

    def _touch(self, cheque: Cheque) -> None:
        cheque.updated_at, cheque.updated_by_user_id = now(), self._actor.id

    def _select(self) -> Select:  # type: ignore[type-arg]
        return (
            select(
                Cheque,
                BankAccount,
                Branch.name.label("cheque_branch"),
                func.coalesce(Customer.name, Supplier.name, Cheque.party_name).label("party"),
                func.coalesce(Receipt.receipt_no, SupplierPayment.payment_no, Voucher.voucher_no).label("source_no"),
            )
            .outerjoin(BankAccount, BankAccount.id == Cheque.bank_account_id)
            .outerjoin(Branch, Branch.id == Cheque.branch_id)
            .outerjoin(Customer, Customer.id == Cheque.customer_id)
            .outerjoin(Supplier, Supplier.id == Cheque.supplier_id)
            .outerjoin(
                Receipt,
                and_(Cheque.source_document_type == CUSTOMER_RECEIPT, Receipt.id == Cheque.source_document_id),
            )
            .outerjoin(
                SupplierPayment,
                and_(Cheque.source_document_type == SUPPLIER_PAYMENT, SupplierPayment.id == Cheque.source_document_id),
            )
            .outerjoin(Voucher, and_(Cheque.source_document_type == VOUCHER, Voucher.id == Cheque.source_document_id))
        )

    @staticmethod
    def _item(row: Any) -> ChequeListItem:
        c: Cheque = row["Cheque"]
        account: BankAccount | None = row["BankAccount"]
        return ChequeListItem(
            id=c.id,
            cheque_no=c.cheque_no,
            cheque_date=c.cheque_date,
            amount=c.amount,
            direction=c.direction,
            status=c.status,
            party=row["party"],
            bank_name=c.bank_name,
            account=account_label(account) if account is not None else None,
            branch_name=row["cheque_branch"],
            source_document_type=c.source_document_type,
            source_document_id=c.source_document_id,
            source_no=row["source_no"],
            deposit_date=c.deposit_date,
            clearing_date=c.clearing_date,
            bounce_date=c.bounce_date,
            is_due=c.status == "PDC" and c.cheque_date <= date.today(),
        )


_PAST: dict[str, str] = {
    "deposit": "deposited",
    "clear": "cleared",
    "bounce": "bounced",
    "bank": "banked",
    "cancel": "cancelled",
}
