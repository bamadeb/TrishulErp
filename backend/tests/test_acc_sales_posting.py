"""Step 2.2 of the accounting module: what sales invoices, receipts and advances post to the ledger."""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from trishul_api.db import set_audit_context
from trishul_api.db.models import CreditNote, CustomerAllocation, GlAccount, GlEntry, Journal, Receipt, SalesInvoice
from trishul_api.modules.acc.coa_service import ChartService
from trishul_api.modules.acc.fiscal_schemas import FiscalYearCreate
from trishul_api.modules.acc.fiscal_service import FiscalYearService
from trishul_api.modules.acc.posting import PostingError
from trishul_api.modules.acc.sales_posting import (
    post_allocation,
    post_customer_credit_note,
    post_receipt,
    post_sales_invoice,
    reverse_allocation,
    reverse_sales_invoice,
)

from .conftest import make_user
from .sqlite_db import insert_row, sqlite_engine
from .test_acc_chart import _seed_standard_chart

TABLES = [
    "core.company",
    "core.branch",
    "core.customer",
    "core.employee",
    "core.item",
    "core.item_category",
    "core.number_series",
    "core.app_user",
    "core.audit_log",
    "core.currency",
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
    "sal.sales_invoice",
    "sal.sales_invoice_line",
    "sal.receipt",
    "sal.customer_allocation",
    "acc.opening_balance",
    "sal.credit_note",
    "sal.credit_note_line",
]
TREAD, BRANCH, CUSTOMER, USER = 1, 10, 50, 5
PARTS, SERVICE_CAT = 7, 8
PART_ITEM, SERVICE_ITEM = 70, 80
DAY = date(2026, 5, 10)


@pytest.fixture
def s() -> Session:
    engine: Engine = sqlite_engine(TABLES)
    insert_row(engine, "core.company", id=TREAD, code="TREAD", legal_name="Trishul Tread",
               accounting_start_date=date(2026, 4, 1))  # fmt: skip
    insert_row(engine, "core.branch", id=BRANCH, company_id=TREAD, code="HO", name="Head office")
    insert_row(engine, "core.customer", id=CUSTOMER, company_id=TREAD, code="C1", name="Mahanadi Coal")
    insert_row(engine, "core.currency", id=1, code="INR", name="Indian Rupee")
    insert_row(engine, "core.item_category", id=PARTS, code="PARTS", name="Spare parts")
    insert_row(engine, "core.item_category", id=SERVICE_CAT, code="SVC", name="Services")
    insert_row(engine, "core.item", id=PART_ITEM, category_id=PARTS, item_type="Stock", item_code="P1")
    insert_row(engine, "core.item", id=SERVICE_ITEM, category_id=SERVICE_CAT, item_type="Service", item_code="S1")
    insert_row(engine, "core.app_user", id=USER, username="asha@trishul.co", cognito_sub="x")
    _seed_standard_chart(engine)
    session = Session(engine, expire_on_commit=False)
    set_audit_context(session, user_id=USER, source="Web", ip_address="127.0.0.1")
    actor = make_user(id=USER, branch_ids=None, permissions=frozenset({"acc.setup.manage", "acc.coa.manage"}))
    ChartService(session, actor).apply_template(TREAD)
    FiscalYearService(session, actor).create(FiscalYearCreate(company_id=TREAD, start_year=2026))
    return session


def ledger(s: Session, code: str) -> int:
    return int(s.scalar(select(GlAccount.id).where(GlAccount.account_code == code)))


def entries(s: Session, journal: Journal) -> dict[str, tuple[Decimal, Decimal]]:
    rows = s.execute(
        select(GlAccount.account_code, GlEntry.debit, GlEntry.credit)
        .join(GlAccount, GlAccount.id == GlEntry.gl_account_id)
        .where(GlEntry.journal_id == journal.id)
    ).all()
    out: dict[str, tuple[Decimal, Decimal]] = {}
    for code, debit, credit in rows:
        d, c = out.get(code, (Decimal(0), Decimal(0)))
        out[code] = (d + debit, c + credit)
    return out


def invoice(s: Session, **over: object) -> SalesInvoice:
    values = {"id": 1, "invoice_no": "HO/SI/1", "company_id": TREAD, "branch_id": BRANCH, "customer_id": CUSTOMER,
              "principal_id": 1, "place_of_supply_state_id": 1, "invoice_type": "Tax invoice", "source_type": "Direct",
              "invoice_date": DAY, "taxable_value": Decimal("1500.00"), "cgst": Decimal("135.00"),
              "sgst": Decimal("135.00"), "igst": Decimal(0), "cess": Decimal(0), "other_charges": Decimal("100.00"),
              "round_off": Decimal("0.00"), "total": Decimal("1870.00"), "status": "Posted"} | over  # fmt: skip
    insert_row(s.get_bind(), "sal.sales_invoice", **values)  # type: ignore[arg-type]
    for line_no, item, taxable in ((10, PART_ITEM, "1000.00"), (20, SERVICE_ITEM, "500.00")):
        insert_row(s.get_bind(), "sal.sales_invoice_line", sales_invoice_id=values["id"], line_no=line_no,  # type: ignore[arg-type]
                   item_id=item, description="x", quantity=1, unit_price=Decimal(taxable),
                   taxable_value=Decimal(taxable), line_total=Decimal(taxable))  # fmt: skip
    found = s.get(SalesInvoice, values["id"])
    assert found is not None
    return found


def receipt(s: Session, **over: object) -> Receipt:
    values = {"id": 1, "receipt_no": "HO/RC/1", "branch_id": BRANCH, "customer_id": CUSTOMER, "receipt_date": DAY,
              "receipt_type": "Against invoice", "payment_mode": "NEFT", "amount": Decimal("1870.00"),
              "status": "Posted"} | over  # fmt: skip
    insert_row(s.get_bind(), "sal.receipt", **values)  # type: ignore[arg-type]
    found = s.get(Receipt, values["id"])
    assert found is not None
    return found


def bank(s: Session, kind: str = "Current", branch: int | None = None) -> int:
    """A bank or cash account; a bank one gets its own Bank ledger (1510), as the set-up screen makes it."""
    if kind == "Cash":
        gl = ledger(s, "1410")
    else:
        gl = s.scalar(select(GlAccount.id).where(GlAccount.account_code == "1510")) or insert_row(
            s.get_bind(),  # type: ignore[arg-type]
            "acc.gl_account",
            company_id=TREAD,
            account_code="1510",
            account_name="SBI Current",
            account_group_id=int(s.scalar(select(GlAccount.account_group_id).where(GlAccount.account_code == "1410"))),
            account_type="Bank",
        )
    return insert_row(
        s.get_bind(),  # type: ignore[arg-type]
        "acc.bank_account",
        company_id=TREAD,
        gl_account_id=gl,
        bank_name="SBI" if kind != "Cash" else "Cash",
        account_type=kind,
        currency_id=1,
        branch_id=branch,
    )


def test_invoice_posts_debtors_sales_service_charges_and_gst(s: Session) -> None:
    journal = post_sales_invoice(s, invoice(s), USER)
    assert journal is not None
    assert entries(s, journal) == {
        "1310": (Decimal("1870.00"), Decimal(0)),  # Trade Debtors
        "4010": (Decimal(0), Decimal("1000.00")),  # Sales (part)
        "4110": (Decimal(0), Decimal("500.00")),  # Service income (service item)
        "4130": (Decimal(0), Decimal("100.00")),  # Other charges recovered
        "2210": (Decimal(0), Decimal("135.00")),  # Output CGST
        "2220": (Decimal(0), Decimal("135.00")),  # Output SGST
    }
    assert s.get(SalesInvoice, 1).journal_id == journal.id  # type: ignore[union-attr]
    debtors = s.scalar(select(GlEntry).where(GlEntry.journal_id == journal.id, GlEntry.debit > 0))
    assert debtors is not None and (debtors.customer_id, debtors.branch_id) == (CUSTOMER, BRANCH)


def test_category_sales_ledger_and_round_off(s: Session) -> None:
    insert_row(s.get_bind(), "acc.item_category_account", company_id=TREAD, item_category_id=PARTS,  # type: ignore[arg-type]
               sales_gl_account_id=ledger(s, "4030"))  # fmt: skip
    journal = post_sales_invoice(s, invoice(s, round_off=Decimal("-0.40"), total=Decimal("1869.60")), USER)
    assert journal is not None
    posted = entries(s, journal)
    assert posted["4030"] == (Decimal(0), Decimal("1000.00"))  # Sales - Spare Parts
    assert posted["4230"] == (Decimal("0.40"), Decimal(0))  # Round off, as a debit
    assert posted["1310"] == (Decimal("1869.60"), Decimal(0))


def test_invoice_before_the_start_date_posts_nothing(s: Session) -> None:
    assert post_sales_invoice(s, invoice(s, invoice_date=date(2026, 3, 31)), USER) is None
    assert s.scalar(select(Journal.id)) is None


def test_cancel_reverses_the_invoice(s: Session) -> None:
    inv = invoice(s)
    post_sales_invoice(s, inv, USER)
    reverse_sales_invoice(s, inv, [], date(2026, 5, 20), USER)
    net = sum((e.debit - e.credit for e in s.scalars(select(GlEntry)).all()), Decimal(0))
    debtors = sum(
        (e.debit - e.credit for e in s.scalars(select(GlEntry).where(GlEntry.gl_account_id == ledger(s, "1310")))),
        Decimal(0),
    )
    assert net == 0 and debtors == 0
    statuses = s.scalars(select(Journal.status).order_by(Journal.id)).all()
    assert statuses == ["Reversed", "Posted"]


def test_receipt_into_bank_credits_the_customer(s: Session) -> None:
    rec = receipt(s, bank_account_id=bank(s))
    journal = post_receipt(s, rec, USER)
    assert journal is not None
    assert entries(s, journal) == {"1510": (Decimal("1870.00"), Decimal(0)), "1310": (Decimal(0), Decimal("1870.00"))}
    assert rec.journal_id == journal.id


def test_cash_receipt_uses_the_branch_cash_account(s: Session) -> None:
    cash = bank(s, "Cash", branch=BRANCH)
    rec = receipt(s, payment_mode="Cash")
    journal = post_receipt(s, rec, USER)
    assert journal is not None and rec.bank_account_id == cash
    assert "1410" in entries(s, journal)


def test_receipt_needs_an_account(s: Session) -> None:
    with pytest.raises(PostingError, match="bank or cash account"):
        post_receipt(s, receipt(s), USER)
    with pytest.raises(PostingError, match="branch has no cash account"):
        post_receipt(s, receipt(s, id=2, receipt_no="HO/RC/2", payment_mode="Cash"), USER)
    with pytest.raises(PostingError, match="goes into a bank account"):
        post_receipt(s, receipt(s, id=3, receipt_no="HO/RC/3", bank_account_id=bank(s, "Cash")), USER)


def test_order_advance_waits_in_customer_advance_until_used(s: Session) -> None:
    advance = receipt(s, receipt_type="Order advance", amount=Decimal("500.00"), bank_account_id=bank(s))
    journal = post_receipt(s, advance, USER)
    assert journal is not None
    assert entries(s, journal)["2410"] == (Decimal(0), Decimal("500.00"))  # Advances from Customers
    inv = invoice(s)
    post_sales_invoice(s, inv, USER)
    allocation_id = insert_row(
        s.get_bind(),  # type: ignore[arg-type]
        "sal.customer_allocation",
        sales_invoice_id=inv.id,
        receipt_id=advance.id,
        amount=Decimal("500.00"),
        allocated_on=date(2026, 5, 12),
    )
    allocation = s.get(CustomerAllocation, allocation_id)
    assert allocation is not None
    used = post_allocation(s, allocation, USER)
    assert used is not None
    assert entries(s, used) == {"2410": (Decimal("500.00"), Decimal(0)), "1310": (Decimal(0), Decimal("500.00"))}
    reverse_allocation(s, allocation_id, date(2026, 5, 13), USER)
    assert s.get(Journal, used.id).status == "Reversed"  # type: ignore[union-attr]


def test_ordinary_receipt_allocation_posts_nothing(s: Session) -> None:
    rec = receipt(s, bank_account_id=bank(s))
    post_receipt(s, rec, USER)
    inv = invoice(s)
    allocation_id = insert_row(
        s.get_bind(),  # type: ignore[arg-type]
        "sal.customer_allocation",
        sales_invoice_id=inv.id,
        receipt_id=rec.id,
        amount=Decimal("100.00"),
        allocated_on=DAY,
    )
    allocation = s.get(CustomerAllocation, allocation_id)
    assert allocation is not None
    assert post_allocation(s, allocation, USER) is None


def test_credit_note_takes_revenue_and_gst_back_off_the_customer(s: Session) -> None:
    inv = invoice(s)
    post_sales_invoice(s, inv, USER)
    insert_row(s.get_bind(), "sal.credit_note", id=1, credit_note_no="HO/CN/1", principal_id=1,  # type: ignore[arg-type]
               customer_id=CUSTOMER, sales_invoice_id=inv.id, note_date=date(2026, 5, 20), note_type="Sales return",
               taxable_value=Decimal("1000.00"), tax_amount=Decimal("180.00"), total=Decimal("1180.00"),
               status="Posted")  # fmt: skip
    insert_row(s.get_bind(), "sal.credit_note_line", credit_note_id=1, item_id=PART_ITEM, quantity=1,  # type: ignore[arg-type]
               unit_price=Decimal("1000"), tax_amount=Decimal("180.00"), line_total=Decimal("1180.00"))  # fmt: skip
    note = s.get(CreditNote, 1)
    assert note is not None
    journal = post_customer_credit_note(s, note, USER)
    assert journal is not None
    assert entries(s, journal) == {
        "4010": (Decimal("1000.00"), Decimal(0)),  # Sales reversed
        "2210": (Decimal("90.00"), Decimal(0)),  # output CGST reversed (intra-state invoice)
        "2220": (Decimal("90.00"), Decimal(0)),
        "1310": (Decimal(0), Decimal("1180.00")),  # Trade Debtors
    }
    assert note.journal_id == journal.id
