"""Step 3.2 of the accounting module: the cheque / PDC register."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import Engine, select, update
from sqlalchemy.orm import Session

from trishul_api.common.errors import ApiError, Conflict
from trishul_api.db import set_audit_context
from trishul_api.db.models import (
    Cheque,
    CustomerAllocation,
    GlAccount,
    GlEntry,
    Journal,
    Receipt,
    SalesInvoice,
    SupplierPayment,
    Voucher,
)
from trishul_api.modules.acc.bank_schemas import BankAccountCreate
from trishul_api.modules.acc.bank_service import BankService
from trishul_api.modules.acc.cheque_schemas import (
    ChequeBank,
    ChequeBounce,
    ChequeCancel,
    ChequeClear,
    ChequeDeposit,
    ChequePartyQuery,
    ChequeQuery,
    PdcCreate,
)
from trishul_api.modules.acc.cheque_service import ChequeService
from trishul_api.modules.acc.coa_service import ChartService
from trishul_api.modules.acc.fiscal_schemas import FiscalYearCreate
from trishul_api.modules.acc.fiscal_service import FiscalYearService
from trishul_api.modules.acc.voucher_schemas import VoucherCancel, VoucherCreate
from trishul_api.modules.acc.voucher_service import VoucherService
from trishul_api.modules.pur.account_schemas import PaymentCreate
from trishul_api.modules.pur.account_service import AccountService
from trishul_api.modules.sal.account_schemas import ReceiptCreate
from trishul_api.modules.sal.account_service import SalesAccountService

from .conftest import make_user
from .sqlite_db import insert_row, sqlite_engine
from .test_acc_chart import _seed_standard_chart

TABLES = [
    "core.company",
    "core.branch",
    "core.customer",
    "core.supplier",
    "core.currency",
    "core.employee",
    "core.item_category",
    "core.number_series",
    "core.app_user",
    "core.audit_log",
    "acc.account_class",
    "acc.account_group",
    "acc.gl_account",
    "acc.company_account",
    "acc.tax_account",
    "acc.item_category_account",
    "acc.fiscal_year",
    "acc.accounting_period",
    "acc.journal",
    "acc.gl_entry",
    "acc.bank_account",
    "acc.cost_centre",
    "acc.voucher",
    "acc.voucher_line",
    "acc.cheque",
    "sal.sales_order",
    "sal.sales_invoice",
    "sal.receipt",
    "sal.customer_allocation",
    "acc.opening_balance",
    "pur.supplier_invoice",
    "pur.supplier_payment",
    "pur.supplier_allocation",
    "pur.debit_note",
]
TREAD, BRANCH, CUSTOMER, SUPPLIER, USER = 1, 10, 50, 60, 5
TODAY = date.today()
PERMS = frozenset(
    {
        "acc.setup.manage",
        "acc.coa.manage",
        "acc.report.view",
        "acc.voucher.manage",
        "acc.cheque.manage",
        "sal.receipt.manage",
        "pur.payment.manage",
    }
)
ACTOR = make_user(id=USER, branch_ids=None, principal_ids=None, permissions=PERMS)


@pytest.fixture
def s() -> Session:
    engine: Engine = sqlite_engine(TABLES)
    start = date(TODAY.year if TODAY.month >= 4 else TODAY.year - 1, 4, 1)
    insert_row(engine, "core.company", id=TREAD, code="TREAD", legal_name="Trishul Tread", accounting_start_date=start)
    insert_row(engine, "core.branch", id=BRANCH, company_id=TREAD, code="HO", name="Head office")
    insert_row(engine, "core.customer", id=CUSTOMER, company_id=TREAD, code="C1", name="Mahanadi Coal")
    insert_row(engine, "core.supplier", id=SUPPLIER, company_id=TREAD, code="S1", name="Tata Hitachi")
    insert_row(engine, "core.currency", id=1, code="INR", name="Indian Rupee")
    insert_row(engine, "core.app_user", id=USER, username="asha@trishul.co", cognito_sub="x")
    for doc, prefix in (("CUSTOMER_RECEIPT", "HO/RC/"), ("SUPPLIER_PAYMENT", "HO/SP/")):
        insert_row(engine, "core.number_series", company_id=TREAD, branch_id=BRANCH, document_type=doc,
                   prefix=prefix, next_number=1, padding=3)  # fmt: skip
    _seed_standard_chart(engine)
    session = Session(engine, expire_on_commit=False)
    set_audit_context(session, user_id=USER, source="Web", ip_address="127.0.0.1")
    ChartService(session, ACTOR).apply_template(TREAD)
    FiscalYearService(session, ACTOR).create(FiscalYearCreate(company_id=TREAD, start_year=start.year))
    BankService(session, ACTOR).create(
        BankAccountCreate(
            company_id=TREAD,
            account_type="Current",
            bank_name="SBI",
            branch_id=BRANCH,
            account_number="30012345678",
            ifsc="SBIN0001234",
        )
    )
    return session


def bank_id(s: Session) -> int:
    from trishul_api.db.models import BankAccount

    return int(s.scalar(select(BankAccount.id).where(BankAccount.account_type == "Current")))


def code_totals(s: Session, journal_id: int) -> dict[str, tuple[Decimal, Decimal]]:
    rows = s.execute(
        select(GlAccount.account_code, GlEntry.debit, GlEntry.credit)
        .join(GlAccount, GlAccount.id == GlEntry.gl_account_id)
        .where(GlEntry.journal_id == journal_id)
    ).all()
    return {c: (d, cr) for c, d, cr in rows}


def cheque_receipt(s: Session, amount: str = "5000", **over: object) -> Receipt:
    data = {"customer_id": CUSTOMER, "branch_id": BRANCH, "receipt_date": TODAY, "receipt_type": "Advance",
            "payment_mode": "Cheque", "amount": Decimal(amount), "reference_no": "100231", "bank_name": "HDFC",
            "cheque_date": TODAY, "bank_account_id": bank_id(s)} | over  # fmt: skip
    detail = SalesAccountService(s, ACTOR).create_receipt(ReceiptCreate.model_validate(data))
    found = s.get(Receipt, detail.id)
    assert found is not None
    return found


def journals_of(s: Session, source: str, source_id: int) -> list[str]:
    return sorted(
        s.scalars(
            select(Journal.status).where(
                Journal.source_document_type == source, Journal.source_document_id == source_id
            )
        )
    )


def test_cheque_receipt_goes_in_the_register_and_clears(s: Session) -> None:
    receipt = cheque_receipt(s)
    assert receipt.cheque_id is not None
    cheques = ChequeService(s, ACTOR)
    c = cheques.get(receipt.cheque_id)
    assert (c.status, c.direction, c.party, c.source_no, c.cheque_no) == (
        "In hand", "Received", "Mahanadi Coal", receipt.receipt_no, "100231"
    )  # fmt: skip
    assert c.actions == ["deposit", "clear", "bounce"]
    assert cheques.deposit(c.id, ChequeDeposit(deposit_date=TODAY)).status == "Deposited"
    cleared = cheques.clear(c.id, ChequeClear(clearing_date=TODAY))
    assert (cleared.status, cleared.actions) == ("Cleared", [])
    with pytest.raises(Conflict):
        cheques.bounce(c.id, ChequeBounce(bounce_date=TODAY, reason="late"))


def test_post_dated_cheque_on_a_receipt_is_refused(s: Session) -> None:
    with pytest.raises(ApiError) as e:
        cheque_receipt(s, cheque_date=TODAY + timedelta(days=5))
    assert "post-dated" in (e.value.detail or "").lower()


def test_bounce_undoes_the_receipt_and_charges_the_bank(s: Session) -> None:
    insert_row(s.get_bind(), "sal.sales_invoice", id=1, invoice_no="HO/SI/1", company_id=TREAD, branch_id=BRANCH,  # type: ignore[arg-type]
               customer_id=CUSTOMER, principal_id=1, place_of_supply_state_id=1, invoice_type="Tax invoice",
               source_type="Direct", invoice_date=TODAY, taxable_value=Decimal("5000"), total=Decimal("5000"),
               status="Posted")  # fmt: skip
    receipt = cheque_receipt(s, receipt_type="Against invoice",
                             allocations=[{"sales_invoice_id": 1, "amount": "5000"}])  # fmt: skip
    invoice = s.get(SalesInvoice, 1)
    assert invoice is not None and invoice.status == "Paid"
    cheques = ChequeService(s, ACTOR)
    assert receipt.cheque_id is not None
    bounced = cheques.bounce(receipt.cheque_id, ChequeBounce(bounce_date=TODAY, reason="Funds insufficient",
                                                             bank_charges=Decimal("250")))  # fmt: skip
    assert (bounced.status, bounced.bounce_reason, bounced.bank_charges) == (
        "Bounced", "Funds insufficient", Decimal("250.00")
    )  # fmt: skip
    s.refresh(receipt)
    s.refresh(invoice)
    assert receipt.status == "Bounced"
    assert (invoice.status, invoice.amount_received) == ("Posted", Decimal(0))
    assert not s.scalar(select(CustomerAllocation.is_active).where(CustomerAllocation.receipt_id == receipt.id))
    assert journals_of(s, "CUSTOMER_RECEIPT", receipt.id) == ["Posted", "Reversed"]
    assert bounced.charges_journal_id is not None
    charges = code_totals(s, bounced.charges_journal_id)
    assert charges.pop("6100") == (Decimal("250.00"), Decimal(0))  # Dr Bank charges
    assert list(charges.values()) == [(Decimal(0), Decimal("250.00"))]  # Cr the bank's ledger


def test_received_pdc_is_banked_into_a_receipt(s: Session) -> None:
    cheques = ChequeService(s, ACTOR)
    later = TODAY + timedelta(days=10)
    pdc = cheques.create_pdc(PdcCreate(company_id=TREAD, branch_id=BRANCH, direction="Received", customer_id=CUSTOMER,
                                       cheque_no="445566", cheque_date=later, amount=Decimal("12000"),
                                       bank_name="Axis"))  # fmt: skip
    assert (pdc.status, pdc.actions, pdc.is_due) == ("PDC", ["cancel"], False)
    assert s.scalar(select(Receipt.id)) is None
    with pytest.raises(ApiError):  # a PDC is dated after today
        cheques.create_pdc(PdcCreate(company_id=TREAD, branch_id=BRANCH, direction="Received", customer_id=CUSTOMER,
                                     cheque_no="1", cheque_date=TODAY, amount=Decimal("1")))  # fmt: skip
    with pytest.raises(Conflict):
        cheques.bank(pdc.id, ChequeBank(on=TODAY, bank_account_id=bank_id(s)))
    s.execute(update(Cheque).where(Cheque.id == pdc.id).values(cheque_date=TODAY))  # time passes
    s.commit()
    due = cheques.search(ChequeQuery(company_id=TREAD, due_only=True))
    assert [x.id for x in due.items] == [pdc.id] and due.items[0].is_due
    banked = cheques.bank(pdc.id, ChequeBank(on=TODAY, bank_account_id=bank_id(s)))
    assert (banked.status, banked.deposit_date, banked.source_document_type) == ("Deposited", TODAY, "CUSTOMER_RECEIPT")
    receipt = s.get(Receipt, banked.source_document_id)
    assert receipt is not None
    assert (receipt.receipt_type, receipt.amount, receipt.cheque_id, receipt.status) == (
        "Advance", Decimal("12000.00"), pdc.id, "Posted"
    )  # fmt: skip
    assert s.scalar(select(Cheque.id).where(Cheque.id != pdc.id)) is None  # no second cheque made
    assert journals_of(s, "CUSTOMER_RECEIPT", receipt.id) == ["Posted"]


def test_issued_cheques_payment_bounce_and_pdc_cancel(s: Session) -> None:
    detail = AccountService(s, ACTOR).create_payment(
        PaymentCreate(
            supplier_id=SUPPLIER,
            branch_id=BRANCH,
            payment_date=TODAY,
            payment_mode="Cheque",
            amount=Decimal("8000"),
            reference_no="000777",
            bank_account_id=bank_id(s),
        )
    )
    payment = s.get(SupplierPayment, detail.id)
    assert payment is not None and payment.cheque_id is not None
    cheques = ChequeService(s, ACTOR)
    c = cheques.get(payment.cheque_id)
    assert (c.status, c.direction, c.party, c.actions) == ("Issued", "Issued", "Tata Hitachi", ["clear", "bounce"])
    cheques.bounce(c.id, ChequeBounce(bounce_date=TODAY, reason="Stopped: wrong amount"))
    s.refresh(payment)
    assert payment.status == "Cancelled"
    assert journals_of(s, "SUPPLIER_PAYMENT", payment.id) == ["Posted", "Reversed"]

    with pytest.raises(ApiError):  # an issued PDC needs our bank account
        cheques.create_pdc(PdcCreate(company_id=TREAD, branch_id=BRANCH, direction="Issued", supplier_id=SUPPLIER,
                                     cheque_no="000778", cheque_date=TODAY + timedelta(days=3),
                                     amount=Decimal("100")))  # fmt: skip
    pdc = cheques.create_pdc(PdcCreate(company_id=TREAD, branch_id=BRANCH, direction="Issued", supplier_id=SUPPLIER,
                                       cheque_no="000778", cheque_date=TODAY + timedelta(days=3),
                                       amount=Decimal("100"), bank_account_id=bank_id(s)))  # fmt: skip
    assert cheques.cancel(pdc.id, ChequeCancel(reason="Bill disputed")).status == "Cancelled"
    names = [p.name for p in cheques.parties(ChequePartyQuery(company_id=TREAD, direction="Issued", search="tata"))]
    assert names == ["Tata Hitachi"]


def test_voucher_cheques(s: Session) -> None:
    vouchers = VoucherService(s, ACTOR)
    rent = s.scalar(select(GlAccount.id).where(GlAccount.account_code == "6020"))
    v = vouchers.create(VoucherCreate(company_id=TREAD, voucher_type="Payment", voucher_date=TODAY,
                                      bank_account_id=bank_id(s), payment_mode="Cheque", reference_no="000901",
                                      party_name="Odisha Rentals", tds_amount=Decimal("100"),
                                      lines=[{"gl_account_id": rent, "amount": "2000"}]))  # fmt: skip
    voucher = s.get(Voucher, v.id)
    assert voucher is not None and voucher.cheque_id is not None
    cheques = ChequeService(s, ACTOR)
    c = cheques.get(voucher.cheque_id)
    assert (c.status, c.party, c.amount, c.source_no) == ("Issued", "Odisha Rentals", Decimal("1900.00"), v.voucher_no)
    cheques.bounce(c.id, ChequeBounce(bounce_date=TODAY, reason="Signature mismatch"))
    s.refresh(voucher)
    assert voucher.status == "Cancelled"
    assert journals_of(s, "VOUCHER", voucher.id) == ["Posted", "Reversed"]

    with pytest.raises(ApiError):  # a cheque voucher needs the cheque number
        vouchers.create(VoucherCreate(company_id=TREAD, voucher_type="Payment", voucher_date=TODAY,
                                      bank_account_id=bank_id(s), payment_mode="Cheque",
                                      lines=[{"gl_account_id": rent, "amount": "10"}]))  # fmt: skip
    other = vouchers.create(VoucherCreate(company_id=TREAD, voucher_type="Payment", voucher_date=TODAY,
                                          bank_account_id=bank_id(s), payment_mode="Cheque", reference_no="000902",
                                          lines=[{"gl_account_id": rent, "amount": "10"}]))  # fmt: skip
    vouchers.cancel(other.id, VoucherCancel(reason="entered twice"))
    found = s.get(Voucher, other.id)
    assert found is not None and found.cheque_id is not None
    assert cheques.get(found.cheque_id).status == "Cancelled"
    listed = cheques.search(ChequeQuery(company_id=TREAD, search="000902"))
    assert [x.status for x in listed.items] == ["Cancelled"]
