"""Step 2.6 of the accounting module: the readiness checklist and switching a company's accounting on."""

from datetime import date, timedelta

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from trishul_api.common.errors import ApiError, Conflict
from trishul_api.db import set_audit_context
from trishul_api.db.models import AccountingPeriod, Company
from trishul_api.modules.acc.coa_service import ChartService
from trishul_api.modules.acc.fiscal_schemas import FiscalYearCreate
from trishul_api.modules.acc.fiscal_service import FiscalYearService
from trishul_api.modules.acc.golive_schemas import AccountingStart
from trishul_api.modules.acc.golive_service import GoLiveService
from trishul_api.modules.acc.posting import Line, PostingService

from .conftest import make_user
from .sqlite_db import insert_row, sqlite_engine
from .test_acc_chart import _seed_standard_chart

TABLES = [
    "core.company",
    "core.state",
    "core.branch",
    "core.employee",
    "core.item_category",
    "core.number_series",
    "core.currency",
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
    "acc.gstin_registration",
    "acc.bank_account",
    "acc.opening_balance",
]
TREAD, BRANCH, USER = 1, 10, 5
TODAY = date.today()
ACTOR = make_user(id=USER, branch_ids=None, permissions=frozenset({"acc.setup.manage", "acc.coa.manage"}))


@pytest.fixture
def s() -> Session:
    engine = sqlite_engine(TABLES)
    insert_row(engine, "core.state", id=21, gst_state_code="21", name="Odisha")
    insert_row(engine, "core.company", id=TREAD, code="TREAD", legal_name="Trishul Tread", fiscal_year_start_month=4)
    insert_row(engine, "core.branch", id=BRANCH, company_id=TREAD, code="HO", name="Head office", state_id=21)
    insert_row(engine, "core.currency", id=1, code="INR", name="Indian Rupee")
    insert_row(engine, "core.app_user", id=USER, username="asha@trishul.co", cognito_sub="x")
    _seed_standard_chart(engine)
    session = Session(engine, expire_on_commit=False)
    set_audit_context(session, user_id=USER, source="Web", ip_address="127.0.0.1")
    return session


def statuses(s: Session, on: date | None = None) -> dict[str, str]:
    return {c.code: c.status for c in GoLiveService(s, ACTOR).status(TREAD, on).checks}


def make_ready(s: Session) -> None:
    s.execute(update(Company).where(Company.id == TREAD).values(pan="AAACT1234F", state_id=21))
    ChartService(s, ACTOR).apply_template(TREAD)
    start_year = TODAY.year if TODAY.month >= 4 else TODAY.year - 1
    FiscalYearService(s, ACTOR).create(FiscalYearCreate(company_id=TREAD, start_year=start_year))
    gstin = insert_row(s.get_bind(), "acc.gstin_registration", company_id=TREAD, gstin="21AAACT1234F1Z5",  # type: ignore[arg-type]
                       state_id=21, legal_name="Trishul Tread")  # fmt: skip
    s.execute(update(Company).where(Company.id == TREAD).values(state_id=21))
    from trishul_api.db.models import Branch

    s.execute(update(Branch).where(Branch.id == BRANCH).values(gstin_registration_id=gstin))
    s.commit()


def test_a_new_company_shows_what_is_missing(s: Session) -> None:
    status = GoLiveService(s, ACTOR).status(TREAD, None)
    assert not status.can_start and status.accounting_start_date is None
    got = {c.code: c.status for c in status.checks}
    assert got["pan"] == got["state"] == got["year"] == got["posting"] == got["gstin"] == "missing"
    assert got["bank"] == got["cash"] == got["opening"] == "warning"
    posting = next(c for c in status.checks if c.code == "posting")
    assert posting.fix_route == "/accounts/setup/posting" and "Debtors" in posting.detail


def test_a_bad_pan_blocks(s: Session) -> None:
    make_ready(s)
    s.execute(update(Company).where(Company.id == TREAD).values(pan="AAAC1234XY"))
    assert statuses(s)["pan"] == "missing"


def test_ready_company_starts_today_but_not_in_the_past(s: Session) -> None:
    make_ready(s)
    status = GoLiveService(s, ACTOR).status(TREAD, TODAY)
    assert status.can_start, [(c.code, c.detail) for c in status.checks if c.status == "missing"]
    assert statuses(s)["branch_gstin"] == "ok"
    with pytest.raises(ApiError, match="can't be in the past"):
        GoLiveService(s, ACTOR).start(TREAD, AccountingStart(start_date=TODAY - timedelta(days=1)))
    started = GoLiveService(s, ACTOR).start(TREAD, AccountingStart(start_date=TODAY))
    assert started.accounting_start_date == TODAY
    assert PostingService(s, USER).is_posting(TREAD, TODAY)


def test_missing_items_refuse_the_start(s: Session) -> None:
    with pytest.raises(ApiError, match="Missing: PAN, State"):
        GoLiveService(s, ACTOR).start(TREAD, AccountingStart(start_date=TODAY))


def test_a_locked_start_month_blocks(s: Session) -> None:
    make_ready(s)
    s.execute(
        update(AccountingPeriod)
        .where(AccountingPeriod.period_month == date(TODAY.year, TODAY.month, 1))
        .values(is_locked=True)
    )
    assert statuses(s, TODAY)["year"] == "missing"


def test_the_date_is_fixed_once_something_posted(s: Session) -> None:
    make_ready(s)
    golive = GoLiveService(s, ACTOR)
    golive.start(TREAD, AccountingStart(start_date=TODAY))
    golive.stop(TREAD)  # nothing posted yet: allowed
    assert s.scalar(select(Company.accounting_start_date).where(Company.id == TREAD)) is None
    golive.start(TREAD, AccountingStart(start_date=TODAY))
    posting = PostingService(s, USER)
    acc = posting.accounts(TREAD)
    posting.post(company_id=TREAD, journal_date=TODAY, journal_type="Manual", source_type="TEST", source_id=1,
                 lines=[Line.dr(acc.role("BANK_CHARGES"), 10), Line.cr(acc.role("ROUND_OFF"), 10)])  # fmt: skip
    s.commit()
    assert golive.status(TREAD, None).journal_count == 1
    with pytest.raises(Conflict, match="can't be cleared"):
        golive.stop(TREAD)
    with pytest.raises(Conflict, match="can't be moved"):
        golive.start(TREAD, AccountingStart(start_date=TODAY + timedelta(days=1)))
