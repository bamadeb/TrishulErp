"""Step 2.1 of the accounting module: the posting engine (journals, periods, numbering, reversal)."""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import Engine, select, update
from sqlalchemy.orm import Session

from trishul_api.db import set_audit_context
from trishul_api.db.models import AccountingPeriod, Company, FiscalYear, GlAccount, GlEntry, Journal
from trishul_api.modules.acc.coa_service import ChartService
from trishul_api.modules.acc.fiscal_schemas import FiscalYearCreate
from trishul_api.modules.acc.fiscal_service import FiscalYearService
from trishul_api.modules.acc.posting import Line, PostingError, PostingService

from .conftest import make_user
from .sqlite_db import insert_row, sqlite_engine
from .test_acc_chart import _seed_standard_chart

TABLES = [
    "core.company",
    "core.branch",
    "core.customer",
    "core.employee",
    "core.supplier",
    "core.number_series",
    "core.item_category",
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
]
TREAD, OTHER = 1, 2
CUSTOMER, SUPPLIER = 50, 60
USER = 5
START = date(2026, 4, 1)


@pytest.fixture
def db() -> Engine:
    engine = sqlite_engine(TABLES)
    insert_row(engine, "core.company", id=TREAD, code="TREAD", legal_name="Trishul Tread", accounting_start_date=START)
    insert_row(engine, "core.company", id=OTHER, code="KASHI", legal_name="Kashi Sales")
    insert_row(engine, "core.branch", id=10, company_id=TREAD, code="HO", name="Head office")
    insert_row(engine, "core.customer", id=CUSTOMER, company_id=TREAD, code="C1", name="Mahanadi Coal")
    insert_row(engine, "core.supplier", id=SUPPLIER, company_id=TREAD, code="S1", name="Tata Hitachi")
    insert_row(engine, "core.app_user", id=USER, username="asha@trishul.co", cognito_sub="x")
    _seed_standard_chart(engine)
    actor = make_user(id=USER, branch_ids=None, permissions=frozenset({"acc.setup.manage", "acc.coa.manage"}))
    with Session(engine) as s:
        set_audit_context(s, user_id=USER, source="Web", ip_address="127.0.0.1")
        ChartService(s, actor).apply_template(TREAD)
        ChartService(s, actor).apply_template(OTHER)
        FiscalYearService(s, actor).create(FiscalYearCreate(company_id=TREAD, start_year=2026))
    return engine


@pytest.fixture
def session(db: Engine) -> Session:
    s = Session(db, expire_on_commit=False)
    set_audit_context(s, user_id=USER, source="Web", ip_address="127.0.0.1")
    return s


def ledger(s: Session, code: str, company: int = TREAD) -> int:
    return int(s.scalar(select(GlAccount.id).where(GlAccount.company_id == company, GlAccount.account_code == code)))


def sale(s: Session, amount: str = "1180.00", on: date = date(2026, 5, 10), source_id: int = 1) -> Journal | None:
    posting = PostingService(s, USER)
    acc = posting.accounts(TREAD)
    return posting.post(
        company_id=TREAD,
        journal_date=on,
        journal_type="Sales",
        source_type="SALES_INVOICE",
        source_id=source_id,
        branch_id=10,
        narration="Invoice SI/1",
        lines=[
            Line.dr(acc.role("DEBTORS"), Decimal(amount), customer_id=CUSTOMER),
            Line.cr(acc.role("SALES"), Decimal(amount) / Decimal("1.18")),
            Line.cr(acc.tax("IGST", "Output"), Decimal(amount) - Decimal(amount) / Decimal("1.18")),
        ],
    )


def test_a_balanced_journal_is_written_and_numbered(session: Session) -> None:
    journal = sale(session)
    session.commit()
    assert journal is not None
    assert journal.journal_no == "JV/26-27/00001"
    assert (journal.total_debit, journal.total_credit, journal.status) == (Decimal("1180.00"),) * 2 + ("Posted",)
    assert journal.accounting_period_id is not None
    lines = session.scalars(select(GlEntry).where(GlEntry.journal_id == journal.id).order_by(GlEntry.line_no)).all()
    assert [(e.debit, e.credit) for e in lines] == [
        (Decimal("1180.00"), Decimal("0.00")),
        (Decimal("0.00"), Decimal("1000.00")),
        (Decimal("0.00"), Decimal("180.00")),
    ]
    assert (lines[0].party_type, lines[0].customer_id, lines[0].branch_id) == ("Customer", CUSTOMER, 10)
    assert sale(session, source_id=2).journal_no == "JV/26-27/00002"  # type: ignore[union-attr]


def test_no_posting_before_the_start_date_or_without_one(session: Session) -> None:
    assert sale(session, on=date(2026, 3, 31)) is None
    posting = PostingService(session, USER)
    assert not posting.is_posting(OTHER, date(2026, 5, 1))  # KASHI has no accounting start date
    assert session.scalar(select(Journal.id)) is None


def test_rounding_negatives_and_zero_lines(session: Session) -> None:
    posting = PostingService(session, USER)
    acc = posting.accounts(TREAD)
    journal = posting.post(
        company_id=TREAD,
        journal_date=date(2026, 5, 10),
        journal_type="Sales",
        source_type="SALES_INVOICE",
        source_id=9,
        lines=[
            Line.dr(acc.role("DEBTORS"), "100.004", customer_id=CUSTOMER),
            Line.cr(acc.role("SALES"), "100.40"),
            Line.cr(acc.role("ROUND_OFF"), "-0.40"),  # a negative credit becomes a debit
            Line.cr(acc.role("DISCOUNT"), 0),  # dropped
        ],
    )
    assert journal is not None
    entries = session.scalars(select(GlEntry).where(GlEntry.journal_id == journal.id)).all()
    assert len(entries) == 3
    assert {(e.debit, e.credit) for e in entries} == {
        (Decimal("100.00"), Decimal("0.00")),
        (Decimal("0.00"), Decimal("100.40")),
        (Decimal("0.40"), Decimal("0.00")),
    }


def test_refusals(session: Session) -> None:
    posting = PostingService(session, USER)
    acc = posting.accounts(TREAD)

    def post(lines: list[Line], on: date = date(2026, 5, 10)) -> Journal | None:
        return posting.post(
            company_id=TREAD, journal_date=on, journal_type="Manual", source_type="TEST", source_id=1, lines=lines
        )

    with pytest.raises(PostingError, match="does not balance"):
        post([Line.dr(acc.role("BANK_CHARGES"), 10), Line.cr(acc.role("ROUND_OFF"), 9)])
    with pytest.raises(PostingError, match="needs the customer"):
        post([Line.dr(acc.role("DEBTORS"), 10), Line.cr(acc.role("SALES"), 10)])
    with pytest.raises(PostingError, match="needs the supplier"):
        post([Line.dr(acc.role("PURCHASES"), 10), Line.cr(acc.role("CREDITORS"), 10)])
    with pytest.raises(PostingError, match="does not belong"):
        post([Line.dr(ledger(session, "6020", OTHER), 10), Line.cr(acc.role("ROUND_OFF"), 10)])
    with pytest.raises(PostingError, match="No financial year"):
        post([Line.dr(acc.role("BANK_CHARGES"), 10), Line.cr(acc.role("ROUND_OFF"), 10)], on=date(2027, 4, 2))

    session.execute(
        update(AccountingPeriod).where(AccountingPeriod.period_month == date(2026, 5, 1)).values(is_locked=True)
    )
    with pytest.raises(PostingError, match="May 2026 is locked"):
        post([Line.dr(acc.role("BANK_CHARGES"), 10), Line.cr(acc.role("ROUND_OFF"), 10)])
    session.execute(update(FiscalYear).values(is_closed=True))
    with pytest.raises(PostingError, match="is closed"):
        post([Line.dr(acc.role("BANK_CHARGES"), 10), Line.cr(acc.role("ROUND_OFF"), 10)], on=date(2026, 6, 1))

    inactive = ledger(session, "6900")
    session.execute(update(GlAccount).where(GlAccount.id == inactive).values(is_active=False))
    session.execute(update(FiscalYear).values(is_closed=False))
    with pytest.raises(PostingError, match="inactive"):
        post([Line.dr(inactive, 10), Line.cr(acc.role("ROUND_OFF"), 10)], on=date(2026, 6, 1))


def test_missing_set_up_says_where_to_fix_it(session: Session) -> None:
    session.execute(update(Company).where(Company.id == OTHER).values(accounting_start_date=START))
    acc = PostingService(session, USER).accounts(OTHER)
    assert acc.role("SALES")  # template filled it
    from trishul_api.db.models import CompanyAccount

    session.execute(update(CompanyAccount).where(CompanyAccount.company_id == OTHER).values(is_active=False))
    with pytest.raises(PostingError, match=r"Sales ledger is not set.*Posting set-up"):
        PostingService(session, USER).accounts(OTHER).role("SALES")


def test_reverse_mirrors_and_marks_the_original(session: Session) -> None:
    original = sale(session)
    assert original is not None
    reversals = PostingService(session, USER).reverse(source_type="SALES_INVOICE", source_id=1, on=date(2026, 5, 20))
    assert len(reversals) == 1
    reversal = reversals[0]
    assert (original.status, reversal.reversed_journal_id, reversal.journal_date) == (
        "Reversed",
        original.id,
        date(2026, 5, 20),
    )
    before = session.scalars(select(GlEntry).where(GlEntry.journal_id == original.id).order_by(GlEntry.line_no)).all()
    after = session.scalars(select(GlEntry).where(GlEntry.journal_id == reversal.id).order_by(GlEntry.line_no)).all()
    assert [(e.gl_account_id, e.debit, e.credit, e.customer_id) for e in after] == [
        (e.gl_account_id, e.credit, e.debit, e.customer_id) for e in before
    ]
    # Reversing again does nothing; the ledger nets to zero for the document.
    assert PostingService(session, USER).reverse(source_type="SALES_INVOICE", source_id=1, on=date(2026, 5, 21)) == []
    net = sum((e.debit - e.credit for e in session.scalars(select(GlEntry)).all()), Decimal(0))
    assert net == Decimal(0)


def test_category_ledger_falls_back_to_the_default(session: Session) -> None:
    insert_row(session.get_bind(), "core.item_category", id=7, code="PARTS", name="Spare parts")  # type: ignore[arg-type]
    acc = PostingService(session, USER).accounts(TREAD)
    assert acc.for_category(7, "sales", "SALES") == acc.role("SALES")
    insert_row(
        session.get_bind(),  # type: ignore[arg-type]
        "acc.item_category_account",
        company_id=TREAD,
        item_category_id=7,
        sales_gl_account_id=ledger(session, "4030"),
    )
    fresh = PostingService(session, USER).accounts(TREAD)
    assert fresh.for_category(7, "sales", "SALES") == ledger(session, "4030")
    assert fresh.for_category(7, "cogs", "COGS") == fresh.role("COGS")
    assert fresh.for_category(None, "sales", "SALES") == fresh.role("SALES")
