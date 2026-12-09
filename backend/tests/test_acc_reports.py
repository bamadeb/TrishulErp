"""Step 2.5 of the accounting module: journals, account ledger and trial balance."""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from trishul_api.common.errors import NotFound
from trishul_api.db import set_audit_context
from trishul_api.db.models import GlAccount
from trishul_api.modules.acc.coa_service import ChartService
from trishul_api.modules.acc.fiscal_schemas import FiscalYearCreate
from trishul_api.modules.acc.fiscal_service import FiscalYearService
from trishul_api.modules.acc.posting import Line, PostingService
from trishul_api.modules.acc.report_schemas import AccountLedgerQuery, JournalQuery, TrialBalanceQuery
from trishul_api.modules.acc.report_service import ReportService

from .conftest import make_user
from .sqlite_db import insert_row, sqlite_engine
from .test_acc_chart import _seed_standard_chart

TABLES = [
    "core.company",
    "core.branch",
    "core.customer",
    "core.supplier",
    "core.employee",
    "core.principal",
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
TREAD, OTHER, BRANCH, CUSTOMER, USER = 1, 2, 10, 50, 5
ADMIN = make_user(id=USER, branch_ids=None, permissions=frozenset({"acc.report.view"}))


@pytest.fixture
def s() -> Session:
    engine = sqlite_engine(TABLES)
    insert_row(engine, "core.company", id=TREAD, code="TREAD", legal_name="Trishul Tread",
               accounting_start_date=date(2026, 4, 1))  # fmt: skip
    insert_row(engine, "core.company", id=OTHER, code="KASHI", legal_name="Kashi Sales")
    insert_row(engine, "core.branch", id=BRANCH, company_id=TREAD, code="HO", name="Head office")
    insert_row(engine, "core.customer", id=CUSTOMER, company_id=TREAD, code="C1", name="Mahanadi Coal")
    insert_row(engine, "core.app_user", id=USER, username="asha@trishul.co", cognito_sub="x")
    _seed_standard_chart(engine)
    session = Session(engine, expire_on_commit=False)
    set_audit_context(session, user_id=USER, source="Web", ip_address="127.0.0.1")
    actor = make_user(id=USER, branch_ids=None, permissions=frozenset({"acc.setup.manage", "acc.coa.manage"}))
    ChartService(session, actor).apply_template(TREAD)
    FiscalYearService(session, actor).create(FiscalYearCreate(company_id=TREAD, start_year=2026))
    posting = PostingService(session, USER)
    acc = posting.accounts(TREAD)
    debtors, sales, cash = acc.role("DEBTORS"), acc.role("SALES"), ledger(session, "1410")

    def post(day: date, source_id: int, lines: list[Line], kind: str = "Sales") -> None:
        posting.post(company_id=TREAD, journal_date=day, journal_type=kind, source_type="TEST",  # type: ignore[arg-type]
                     source_id=source_id, branch_id=BRANCH, narration=f"Test {source_id}", lines=lines)  # fmt: skip

    post(date(2026, 4, 10), 1, [Line.dr(debtors, 1000, customer_id=CUSTOMER), Line.cr(sales, 1000)])
    post(date(2026, 5, 5), 2, [Line.dr(debtors, 500, customer_id=CUSTOMER), Line.cr(sales, 500)])
    post(date(2026, 5, 20), 3, [Line.dr(cash, 1200), Line.cr(debtors, 1200, customer_id=CUSTOMER)], "Receipt")
    posting.reverse(source_type="TEST", source_id=2, on=date(2026, 5, 25))
    session.commit()
    return session


def ledger(s: Session, code: str) -> int:
    return int(s.scalar(select(GlAccount.id).where(GlAccount.account_code == code, GlAccount.company_id == TREAD)))


def test_journals_list_newest_first_and_filter(s: Session) -> None:
    reports = ReportService(s, ADMIN)
    page = reports.journals(JournalQuery(company_id=TREAD))
    assert page.total == 4
    assert [j.narration for j in page.items][:2] == ["Reversal of JV/26-27/00002", "Test 3"]
    receipts = reports.journals(JournalQuery(company_id=TREAD, journal_type="Receipt"))
    assert [j.total for j in receipts.items] == [Decimal("1200.00")]
    may = reports.journals(JournalQuery(company_id=TREAD, date_from=date(2026, 5, 1), date_to=date(2026, 5, 31)))
    assert may.total == 3


def test_journal_detail_shows_lines_party_and_reversal(s: Session) -> None:
    reports = ReportService(s, ADMIN)
    page = reports.journals(JournalQuery(company_id=TREAD, search="JV/26-27/00002"))
    original = next(j for j in page.items if j.journal_no == "JV/26-27/00002")
    detail = reports.journal(original.id)
    assert detail.status == "Reversed" and detail.reversed_by_journal_id is not None
    assert [(x.account_code, x.debit, x.credit, x.party) for x in detail.lines] == [
        ("1310", Decimal("500.00"), Decimal("0.00"), "Mahanadi Coal"),
        ("4010", Decimal("0.00"), Decimal("500.00"), None),
    ]
    assert detail.lines[0].branch_name == "Head office"


def test_account_ledger_runs_the_balance(s: Session) -> None:
    result = ReportService(s, ADMIN).ledger(
        AccountLedgerQuery(
            company_id=TREAD, gl_account_id=ledger(s, "1310"), date_from=date(2026, 5, 1), date_to=date(2026, 5, 31)
        )
    )
    assert result.opening == Decimal("1000.00")  # April's invoice
    assert [(e.debit, e.credit, e.balance) for e in result.entries] == [
        (Decimal("500.00"), Decimal("0.00"), Decimal("1500.00")),
        (Decimal("0.00"), Decimal("1200.00"), Decimal("300.00")),
        (Decimal("0.00"), Decimal("500.00"), Decimal("-200.00")),  # the reversal
    ]
    assert (result.total_debit, result.total_credit, result.closing) == (
        Decimal("500.00"),
        Decimal("1700.00"),
        Decimal("-200.00"),
    )
    assert result.entries[1].party == "Mahanadi Coal" and not result.truncated


def test_trial_balance_balances(s: Session) -> None:
    tb = ReportService(s, ADMIN).trial_balance(
        TrialBalanceQuery(company_id=TREAD, date_from=date(2026, 5, 1), date_to=date(2026, 5, 31))
    )
    by_code = {r.account_code: r for r in tb.rows}
    assert set(by_code) == {"1310", "4010", "1410"}
    assert (by_code["1310"].opening, by_code["1310"].closing) == (Decimal("1000.00"), Decimal("-200.00"))
    assert by_code["4010"].closing == Decimal("-1000.00")  # sales: 1,000 (the 500 was reversed)
    assert by_code["1410"].closing == Decimal("1200.00")
    assert tb.balanced and tb.total_debit == tb.total_credit
    assert tb.closing_debit == tb.closing_credit == Decimal("1200.00")
    everything = ReportService(s, ADMIN).trial_balance(
        TrialBalanceQuery(company_id=TREAD, date_from=date(2026, 4, 1), date_to=date(2027, 3, 31), include_zero=True)
    )
    assert len(everything.rows) == 76 and everything.balanced


def test_other_companies_are_not_visible(s: Session) -> None:
    local = make_user(id=USER, branch_ids=frozenset({999}), permissions=frozenset({"acc.report.view"}))
    with pytest.raises(NotFound):
        ReportService(s, local).trial_balance(
            TrialBalanceQuery(company_id=TREAD, date_from=date(2026, 4, 1), date_to=date(2026, 4, 30))
        )
