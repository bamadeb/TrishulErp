"""Step 2.3 of the accounting module: the value of stock movements posted to the ledger (perpetual)."""

from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from trishul_api.db import set_audit_context
from trishul_api.db.models import GlAccount, GlEntry, Journal
from trishul_api.modules.acc.coa_service import ChartService
from trishul_api.modules.acc.fiscal_schemas import FiscalYearCreate
from trishul_api.modules.acc.fiscal_service import FiscalYearService
from trishul_api.modules.acc.stock_posting import post_stock, reverse_stock

from .conftest import make_user
from .sqlite_db import insert_row, sqlite_engine
from .test_acc_chart import _seed_standard_chart

TABLES = [
    "core.company",
    "core.branch",
    "core.location",
    "core.item",
    "core.item_category",
    "core.employee",
    "core.number_series",
    "core.app_user",
    "core.audit_log",
    "inv.movement_type",
    "inv.stock_move",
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
]
TREAD, OTHER, BRANCH, LOCATION, USER = 1, 2, 10, 100, 5
PARTS, OIL = 7, 8
PART, LUBE = 70, 80
DAY = date(2026, 6, 15)
MOVES = ("GRN", "SALE", "ADJUST_IN", "ADJUST_OUT", "ISSUE_SERVICE", "ISSUE_INTERNAL", "TRANSFER_OUT", "TRANSFER_IN",
         "PURCHASE_RETURN")  # fmt: skip


@pytest.fixture
def s() -> Session:
    engine = sqlite_engine(TABLES)
    insert_row(engine, "core.company", id=TREAD, code="TREAD", legal_name="Trishul Tread",
               accounting_start_date=date(2026, 4, 1))  # fmt: skip
    insert_row(engine, "core.company", id=OTHER, code="KASHI", legal_name="Kashi Sales")
    insert_row(engine, "core.branch", id=BRANCH, company_id=TREAD, code="HO", name="Head office")
    insert_row(engine, "core.location", id=LOCATION, branch_id=BRANCH, code="WH", name="Main store")
    insert_row(engine, "core.item_category", id=PARTS, code="PARTS", name="Spare parts")
    insert_row(engine, "core.item_category", id=OIL, code="OIL", name="Lubricants")
    insert_row(engine, "core.item", id=PART, category_id=PARTS, item_type="Stock", item_code="P1", principal_id=1)
    insert_row(engine, "core.item", id=LUBE, category_id=OIL, item_type="Stock", item_code="L1", principal_id=2)
    for i, code in enumerate(MOVES, start=1):
        out = "OUT" in code or "ISSUE" in code or code in ("SALE", "PURCHASE_RETURN")
        insert_row(engine, "inv.movement_type", id=i, code=code, name=code, direction="Out" if out else "In")
    insert_row(engine, "core.app_user", id=USER, username="asha@trishul.co", cognito_sub="x")
    _seed_standard_chart(engine)
    session = Session(engine, expire_on_commit=False)
    set_audit_context(session, user_id=USER, source="Web", ip_address="127.0.0.1")
    actor = make_user(id=USER, branch_ids=None, permissions=frozenset({"acc.setup.manage", "acc.coa.manage"}))
    ChartService(session, actor).apply_template(TREAD)
    FiscalYearService(session, actor).create(FiscalYearCreate(company_id=TREAD, start_year=2026))
    return session


def move(s: Session, doc: str, doc_id: int, code: str, item: int, value: str, company: int = TREAD) -> None:
    qty = Decimal(1) if Decimal(value) > 0 else Decimal(-1)
    insert_row(s.get_bind(), "inv.stock_move", company_id=company, move_at=datetime(2026, 6, 15, 10),  # type: ignore[arg-type]
               movement_type_id=MOVES.index(code) + 1, item_id=item, location_id=LOCATION, quantity=qty,
               value=Decimal(value), source_document_type=doc, source_document_id=doc_id)  # fmt: skip


def post(s: Session, doc: str, doc_id: int, company: int = TREAD) -> Journal | None:
    return post_stock(s, company_id=company, document_type=doc, document_id=doc_id, journal_date=DAY,
                      reference=f"{doc}/{doc_id}", user_id=USER)  # fmt: skip


def posted(s: Session, journal: Journal) -> dict[str, Decimal]:
    """Ledger code -> net debit (credit negative)."""
    out: dict[str, Decimal] = {}
    for code, debit, credit in s.execute(
        select(GlAccount.account_code, GlEntry.debit, GlEntry.credit)
        .join(GlAccount, GlAccount.id == GlEntry.gl_account_id)
        .where(GlEntry.journal_id == journal.id)
    ):
        out[code] = out.get(code, Decimal(0)) + debit - credit
    return out


def ledger(s: Session, code: str) -> int:
    return int(s.scalar(select(GlAccount.id).where(GlAccount.account_code == code, GlAccount.company_id == TREAD)))


def test_grn_debits_stock_and_credits_grni(s: Session) -> None:
    move(s, "GRN", 1, "GRN", PART, "1500.00")
    move(s, "GRN", 1, "GRN", LUBE, "500.00")
    journal = post(s, "GRN", 1)
    assert journal is not None and journal.journal_type == "Stock" and journal.source_document_type == "STOCK:GRN"
    assert posted(s, journal) == {"1210": Decimal("2000.00"), "2510": Decimal("-2000.00")}
    entries = s.scalars(select(GlEntry).where(GlEntry.journal_id == journal.id)).all()
    assert {e.principal_id for e in entries} == {1, 2} and {e.branch_id for e in entries} == {BRANCH}
    assert post(s, "GRN", 1) is None  # once only


def test_delivery_moves_cost_to_cogs_with_category_ledgers(s: Session) -> None:
    insert_row(s.get_bind(), "acc.item_category_account", company_id=TREAD, item_category_id=OIL,  # type: ignore[arg-type]
               stock_gl_account_id=ledger(s, "1220"))  # fmt: skip
    move(s, "DELIVERY_NOTE", 5, "SALE", PART, "-800.00")
    move(s, "DELIVERY_NOTE", 5, "SALE", LUBE, "-200.00")
    journal = post(s, "DELIVERY_NOTE", 5)
    assert journal is not None
    assert posted(s, journal) == {
        "5110": Decimal("1000.00"),  # Cost of goods sold
        "1210": Decimal("-800.00"),  # Stock-in-Hand (parts)
        "1220": Decimal("-200.00"),  # the lubricant category's own stock ledger
    }


def test_adjustments_issues_and_what_is_not_posted(s: Session) -> None:
    move(s, "STOCK_ADJUSTMENT", 3, "ADJUST_IN", PART, "120.00")
    move(s, "STOCK_ADJUSTMENT", 3, "ADJUST_OUT", LUBE, "-50.00")
    adjustment = post(s, "STOCK_ADJUSTMENT", 3)
    assert adjustment is not None
    assert posted(s, adjustment) == {"1210": Decimal("70.00"), "5130": Decimal("-70.00")}

    move(s, "STOCK_ISSUE", 4, "ISSUE_SERVICE", PART, "-300.00")
    service = post(s, "STOCK_ISSUE", 4)
    assert service is not None and posted(s, service) == {"5110": Decimal("300.00"), "1210": Decimal("-300.00")}
    move(s, "STOCK_ISSUE", 6, "ISSUE_INTERNAL", PART, "-40.00")
    internal = post(s, "STOCK_ISSUE", 6)
    assert internal is not None and posted(s, internal) == {"5130": Decimal("40.00"), "1210": Decimal("-40.00")}

    move(s, "STOCK_TRANSFER", 7, "TRANSFER_OUT", PART, "-100.00")
    move(s, "STOCK_TRANSFER", 7, "TRANSFER_IN", PART, "100.00")
    assert post(s, "STOCK_TRANSFER", 7) is None  # stays in the company
    move(s, "SUPPLIER_CREDIT_NOTE", 8, "PURCHASE_RETURN", PART, "-100.00")
    assert post(s, "SUPPLIER_CREDIT_NOTE", 8) is None  # posted with the credit note (step 2.4)


def test_cancel_reverses_and_nothing_for_a_company_not_posting(s: Session) -> None:
    move(s, "DELIVERY_NOTE", 9, "SALE", PART, "-800.00")
    original = post(s, "DELIVERY_NOTE", 9)
    assert original is not None
    reverse_stock(s, company_id=TREAD, document_type="DELIVERY_NOTE", document_id=9, on=date(2026, 6, 20), user_id=USER)
    assert original.status == "Reversed"
    net = sum((e.debit - e.credit for e in s.scalars(select(GlEntry)).all()), Decimal(0))
    stock = sum(
        (e.debit - e.credit for e in s.scalars(select(GlEntry).where(GlEntry.gl_account_id == ledger(s, "1210")))),
        Decimal(0),
    )
    assert net == 0 and stock == 0

    move(s, "GRN", 11, "GRN", PART, "100.00", company=OTHER)
    assert post(s, "GRN", 11, company=OTHER) is None  # KASHI has no accounting start date
    reverse_stock(s, company_id=OTHER, document_type="GRN", document_id=11, on=DAY, user_id=USER)  # no error
