"""Step 3.5 of the accounting module: the daily branch cash count against the books."""

from collections.abc import Iterator
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from trishul_api.auth import get_current_user, get_db
from trishul_api.config import Settings
from trishul_api.db import set_audit_context
from trishul_api.db.models import GlAccount, GlEntry
from trishul_api.main import create_app
from trishul_api.modules.acc.bank_schemas import BankAccountCreate
from trishul_api.modules.acc.bank_service import BankService
from trishul_api.modules.acc.coa_service import ChartService
from trishul_api.modules.acc.fiscal_schemas import FiscalYearCreate
from trishul_api.modules.acc.fiscal_service import FiscalYearService

from .conftest import make_user
from .sqlite_db import insert_row, sqlite_engine
from .test_acc_chart import _seed_standard_chart

TABLES = [
    "core.company",
    "core.branch",
    "core.currency",
    "core.employee",
    "core.customer",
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
    "acc.bank_account",
    "acc.cost_centre",
    "acc.voucher",
    "acc.voucher_line",
    "acc.cash_reconciliation",
    "sal.receipt",
]
TREAD, HO, SITE = 1, 10, 11
CLERK, MANAGER = 5, 6
URL = "/api/v1/acc"
ON = "2026-05-10"
NEXT = "2026-05-11"
ALL = frozenset({"acc.report.view", "acc.setup.manage", "acc.voucher.manage", "acc.cash.reconcile"})


@pytest.fixture
def db() -> Engine:
    engine = sqlite_engine(TABLES)
    insert_row(engine, "core.company", id=TREAD, code="TREAD", legal_name="Trishul Tread",
               accounting_start_date=date(2026, 4, 1))  # fmt: skip
    insert_row(engine, "core.branch", id=HO, company_id=TREAD, code="HO", name="Head office")
    insert_row(engine, "core.branch", id=SITE, company_id=TREAD, code="ANG", name="Angul")
    insert_row(engine, "core.currency", id=1, code="INR", name="Indian Rupee")
    insert_row(engine, "core.app_user", id=CLERK, username="asha@trishul.co", cognito_sub="a")
    insert_row(engine, "core.app_user", id=MANAGER, username="ravi@trishul.co", cognito_sub="r")
    insert_row(engine, "core.employee", id=50, employee_code="E50", first_name="Sanjay", last_name="Das")
    insert_row(engine, "core.customer", id=80, company_id=TREAD, code="C80", name="Mahanadi Mines")
    _seed_standard_chart(engine)
    actor = make_user(id=CLERK, branch_ids=None, permissions=ALL)
    with Session(engine, expire_on_commit=False) as s:
        set_audit_context(s, user_id=CLERK, source="Web", ip_address="127.0.0.1")
        ChartService(s, actor).apply_template(TREAD)
        FiscalYearService(s, actor).create(FiscalYearCreate(company_id=TREAD, start_year=2026))
        banks = BankService(s, actor)
        banks.create(BankAccountCreate(company_id=TREAD, account_type="Current", bank_name="SBI", branch_id=HO,
                                       account_number="30012345678", ifsc="SBIN0001234"))  # fmt: skip
        banks.create(BankAccountCreate(company_id=TREAD, account_type="Cash", bank_name="Cash", branch_id=HO))
    return engine


def sign_in(api: Any, user_id: int = CLERK, permissions: frozenset[str] = ALL) -> None:
    actor = make_user(id=user_id, permissions=permissions, branch_ids=None)
    api.dependency_overrides[get_current_user] = lambda: actor


@pytest.fixture
def api_client(settings: Settings, db: Engine) -> Iterator[tuple[TestClient, Any]]:
    app = create_app(settings, engine=db)
    api = app.state.api_v1

    def session() -> Iterator[Session]:
        with Session(db, expire_on_commit=False) as s:
            set_audit_context(s, user_id=CLERK, source="Web", ip_address="127.0.0.1")
            yield s

    api.dependency_overrides[get_db] = session
    sign_in(api)
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client, api


def _accounts(client: TestClient) -> tuple[int, int, dict[str, int]]:
    opts = client.get(f"{URL}/voucher-options", params={"companyId": TREAD}).json()
    bank = next(a["id"] for a in opts["accounts"] if a["accountType"] == "Current")
    cash = next(a["id"] for a in opts["accounts"] if a["accountType"] == "Cash")
    return bank, cash, {x["accountCode"]: x["id"] for x in opts["ledgers"]}


def _cash_day(client: TestClient, cash_in: str = "1000", deposit: str = "300", on: str = ON) -> None:
    """Cash in through a receipt voucher, some of it taken to the bank (contra)."""
    bank, cash, ledgers = _accounts(client)
    made = client.post(f"{URL}/vouchers", json={
        "companyId": TREAD, "voucherType": "Receipt", "voucherDate": on, "bankAccountId": cash,
        "lines": [{"glAccountId": ledgers["4210"], "amount": cash_in}],
    })  # fmt: skip
    assert made.status_code == 201, made.text
    if deposit:
        sent = client.post(f"{URL}/vouchers", json={
            "companyId": TREAD, "voucherType": "Contra", "voucherDate": on, "bankAccountId": cash,
            "toBankAccountId": bank, "amount": deposit,
        })  # fmt: skip
        assert sent.status_code == 201, sent.text


def _receipt(db: Engine, rid: int, amount: str, collector: int | None) -> None:
    insert_row(db, "sal.receipt", id=rid, receipt_no=f"RC{rid}", branch_id=HO, customer_id=80,
               receipt_date=date(2026, 5, 10),
               receipt_type="Advance", payment_mode="Cash", amount=Decimal(amount), tds_deducted=Decimal(0),
               status="Posted", collected_by_employee_id=collector)  # fmt: skip


def _lines(db: Engine, journal_id: int) -> dict[str, tuple[Decimal, Decimal]]:
    with Session(db) as s:
        rows = s.execute(
            select(GlAccount.account_code, GlEntry.debit, GlEntry.credit)
            .join(GlAccount, GlAccount.id == GlEntry.gl_account_id)
            .where(GlEntry.journal_id == journal_id)
        ).all()
    return {code: (dr, cr) for code, dr, cr in rows}


def _count(client: TestClient, counted: str, on: str = ON, **extra: Any) -> Any:
    return client.post(f"{URL}/cash-counts", json={"branchId": HO, "reconDate": on, "countedAmount": counted} | extra)


def test_the_day_shows_the_books_and_collectors(api_client: tuple[TestClient, Any], db: Engine) -> None:
    client, _ = api_client
    _cash_day(client)
    _receipt(db, 1, "400", 50)
    _receipt(db, 2, "150", 50)
    _receipt(db, 3, "90", None)
    day = client.get(f"{URL}/cash-day", params={"branchId": HO, "reconDate": ON}).json()
    figures = [Decimal(day[k]) for k in ("openingAmount", "cashInAmount", "cashOutAmount", "depositedAmount")]
    assert figures == [Decimal(0), Decimal(1000), Decimal(300), Decimal(300)]
    assert Decimal(day["expectedAmount"]) == Decimal(700) and day["countId"] is None
    assert [(c["name"], c["receipts"], Decimal(c["amount"])) for c in day["collectors"]] == [
        ("Sanjay Das", 2, Decimal(550)),
        ("At the branch", 1, Decimal(90)),
    ]


def test_a_matching_count_is_done(api_client: tuple[TestClient, Any]) -> None:
    client, _ = api_client
    _cash_day(client)
    notes = [{"value": 500, "count": 1}, {"value": 100, "count": 2}]
    made = _count(client, "700", denominations=notes)
    assert made.status_code == 201, made.text
    body = made.json()
    assert body["status"] == "Matched" and Decimal(body["differenceAmount"]) == 0 and body["journalId"] is None
    assert body["denominations"] == notes and body["countedBy"] == "asha@trishul.co"
    assert client.get(f"{URL}/cash-day", params={"branchId": HO, "reconDate": ON}).json()["countId"] == body["id"]

    again = _count(client, "700")
    assert again.status_code == 409 and "already has a cash count" in again.json()["detail"]
    assert client.post(f"{URL}/cash-counts/{body['id']}/recount", json={"countedAmount": "700"}).status_code == 409


def test_a_short_count_needs_a_reason_and_someone_else_to_approve(
    api_client: tuple[TestClient, Any], db: Engine
) -> None:
    client, api = api_client
    _cash_day(client)
    no_reason = _count(client, "650")
    assert no_reason.status_code == 400 and "Give a reason" in no_reason.json()["detail"]
    made = _count(client, "650", reason="₹50 paid for tea, bill not entered")
    assert made.status_code == 201, made.text
    count = made.json()
    assert (count["status"], Decimal(count["differenceAmount"])) == ("Mismatch", Decimal(-50))

    own = client.post(f"{URL}/cash-counts/{count['id']}/approve", json={})
    assert own.status_code == 403
    sign_in(api, MANAGER)
    approved = client.post(f"{URL}/cash-counts/{count['id']}/approve", json={"note": "OK, enter bills daily"})
    assert approved.status_code == 200, approved.text
    body = approved.json()
    assert (body["status"], body["approvedBy"]) == ("Approved", "ravi@trishul.co")
    assert body["decisionNote"] == "OK, enter bills daily"
    got = _lines(db, body["journalId"])
    assert got["6910"] == (Decimal("50.00"), Decimal(0))
    assert sorted(v for k, v in got.items() if k != "6910") == [(Decimal(0), Decimal("50.00"))]  # cash ledger

    # The next day starts from what was counted.
    nxt = client.get(f"{URL}/cash-day", params={"branchId": HO, "reconDate": NEXT}).json()
    assert Decimal(nxt["openingAmount"]) == Decimal(650)
    assert client.post(f"{URL}/cash-counts/{count['id']}/approve", json={}).status_code == 409


def test_excess_can_be_escalated_then_approved(api_client: tuple[TestClient, Any], db: Engine) -> None:
    client, api = api_client
    _cash_day(client, deposit="")
    count = _count(client, "1020", reason="Customer overpaid").json()
    sign_in(api, MANAGER)
    assert client.post(f"{URL}/cash-counts/{count['id']}/escalate", json={}).status_code == 400
    up = client.post(f"{URL}/cash-counts/{count['id']}/escalate", json={"note": "Find the customer"})
    assert up.status_code == 200 and up.json()["status"] == "Escalated"
    assert client.post(f"{URL}/cash-counts/{count['id']}/escalate", json={"note": "x"}).status_code == 409
    done = client.post(f"{URL}/cash-counts/{count['id']}/approve", json={"note": "Refund next visit"}).json()
    assert done["status"] == "Approved"
    got = _lines(db, done["journalId"])
    assert got["6910"] == (Decimal(0), Decimal("20.00"))

    listed = client.get(f"{URL}/cash-counts", params={"companyId": TREAD, "status": "Approved"}).json()
    assert listed["total"] == 1 and listed["items"][0]["branchName"] == "Head office"
    assert client.get(f"{URL}/cash-counts", params={"companyId": TREAD, "status": "Mismatch"}).json()["total"] == 0


def test_books_changed_since_the_count_means_recount(api_client: tuple[TestClient, Any]) -> None:
    client, api = api_client
    _cash_day(client, deposit="")
    count = _count(client, "900", reason="Short").json()
    _cash_day(client, cash_in="100", deposit="")  # a late receipt for the same day
    sign_in(api, MANAGER)
    stale = client.post(f"{URL}/cash-counts/{count['id']}/approve", json={})
    assert stale.status_code == 409 and "Recount it first" in stale.json()["detail"]
    redo = client.post(f"{URL}/cash-counts/{count['id']}/recount", json={"countedAmount": "1100"})
    assert redo.status_code == 200 and redo.json()["status"] == "Matched"
    assert Decimal(redo.json()["expectedAmount"]) == Decimal(1100)
    assert redo.json()["countedBy"] == "ravi@trishul.co"


def test_bad_counts_are_refused(api_client: tuple[TestClient, Any]) -> None:
    client, api = api_client
    _cash_day(client)
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    assert _count(client, "700", on=tomorrow).status_code == 400
    early = _count(client, "0", on="2026-03-31")
    assert early.status_code == 400 and "not switched on" in early.json()["detail"]
    nocash = client.post(f"{URL}/cash-counts", json={"branchId": SITE, "reconDate": ON, "countedAmount": "0"})
    assert nocash.status_code == 400 and "no cash account" in nocash.json()["detail"]
    wrong = _count(client, "700", denominations=[{"value": 500, "count": 1}])
    assert wrong.status_code == 400 and "add up" in wrong.json()["detail"]
    odd = _count(client, "700", denominations=[{"value": 700, "count": 1}])
    assert odd.status_code == 400 and "not a note or coin" in odd.json()["detail"]
    sign_in(api, permissions=frozenset({"acc.report.view"}))
    assert _count(client, "700").status_code == 403
    assert client.get(f"{URL}/cash-counts", params={"companyId": TREAD}).status_code == 200
