"""Step 3.1 of the accounting module: payment, receipt and contra vouchers with approval."""

from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from trishul_api.auth import get_current_user, get_db
from trishul_api.config import Settings
from trishul_api.db import set_audit_context
from trishul_api.db.models import GlAccount, GlEntry, Journal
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
]
TREAD, OTHER, HO = 1, 2, 10
CLERK, MANAGER = 5, 6
URL = "/api/v1/acc"
ON = "2026-05-10"
ALL = frozenset({"acc.report.view", "acc.setup.manage", "acc.coa.manage", "acc.voucher.manage", "acc.voucher.approve"})


@pytest.fixture
def db() -> Engine:
    engine = sqlite_engine(TABLES)
    insert_row(engine, "core.company", id=TREAD, code="TREAD", legal_name="Trishul Tread",
               accounting_start_date=date(2026, 4, 1))  # fmt: skip
    insert_row(engine, "core.company", id=OTHER, code="KASHI", legal_name="Kashi Sales")
    insert_row(engine, "core.branch", id=HO, company_id=TREAD, code="HO", name="Head office")
    insert_row(engine, "core.currency", id=1, code="INR", name="Indian Rupee")
    insert_row(engine, "core.app_user", id=CLERK, username="asha@trishul.co", cognito_sub="a")
    insert_row(engine, "core.app_user", id=MANAGER, username="ravi@trishul.co", cognito_sub="r")
    insert_row(engine, "acc.cost_centre", id=70, company_id=TREAD, code="ANGUL", name="Angul site")
    _seed_standard_chart(engine)
    actor = make_user(id=CLERK, branch_ids=None, permissions=ALL)
    with Session(engine, expire_on_commit=False) as s:
        set_audit_context(s, user_id=CLERK, source="Web", ip_address="127.0.0.1")
        ChartService(s, actor).apply_template(TREAD)
        ChartService(s, actor).apply_template(OTHER)
        FiscalYearService(s, actor).create(FiscalYearCreate(company_id=TREAD, start_year=2026))
        banks = BankService(s, actor)
        banks.create(BankAccountCreate(company_id=TREAD, account_type="Current", bank_name="SBI", branch_id=HO,
                                       account_number="30012345678", ifsc="SBIN0001234"))  # fmt: skip
        banks.create(BankAccountCreate(company_id=TREAD, account_type="Cash", bank_name="Cash", branch_id=HO))
        banks.create(BankAccountCreate(company_id=OTHER, account_type="Cash", bank_name="Cash"))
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


@pytest.fixture
def client(api_client: tuple[TestClient, Any]) -> TestClient:
    return api_client[0]


def options(client: TestClient, company: int = TREAD) -> dict[str, Any]:
    opts = client.get(f"{URL}/voucher-options", params={"companyId": company}).json()
    return {
        "bank": next((a["id"] for a in opts["accounts"] if a["accountType"] == "Current"), None),
        "cash": next((a["id"] for a in opts["accounts"] if a["accountType"] == "Cash"), None),
        "ledgers": {x["accountCode"]: x["id"] for x in opts["ledgers"]},
        "raw": opts,
    }


def code_of(db: Engine, ledger_id: int) -> str:
    with Session(db) as s:
        return str(s.scalar(select(GlAccount.account_code).where(GlAccount.id == ledger_id)))


def entries(db: Engine, journal_id: int) -> dict[str, tuple[Decimal, Decimal]]:
    with Session(db) as s:
        rows = s.execute(
            select(GlAccount.account_code, GlEntry.debit, GlEntry.credit)
            .join(GlAccount, GlAccount.id == GlEntry.gl_account_id)
            .where(GlEntry.journal_id == journal_id)
        ).all()
    out: dict[str, tuple[Decimal, Decimal]] = {}
    for code, dr, cr in rows:
        d, c = out.get(code, (Decimal(0), Decimal(0)))
        out[code] = (d + dr, c + cr)
    return out


def payment(client: TestClient, o: dict[str, Any], **body: Any) -> Any:
    base = {
        "companyId": TREAD,
        "voucherType": "Payment",
        "voucherDate": ON,
        "bankAccountId": o["bank"],
        "partyName": "Odisha Rentals",
        "paymentMode": "NEFT",
        "lines": [{"glAccountId": o["ledgers"]["6020"], "amount": "10000.00", "gstPct": "18", "costCentreId": 70}],
        "tdsAmount": "1000.00",
    }
    return client.post(f"{URL}/vouchers", json=base | body)


def test_options_leave_out_control_bank_and_automatic_ledgers(client: TestClient) -> None:
    o = options(client)
    assert {"6020", "4210", "1630"} <= set(o["ledgers"])
    assert not {"1310", "2110", "1410", "4010", "5110"} & set(o["ledgers"])
    assert Decimal(o["raw"]["approvalLimit"]) == Decimal("50000")
    assert [c["code"] for c in o["raw"]["costCentres"]] == ["ANGUL"]


def test_payment_with_gst_and_tds_posts_at_once(client: TestClient, db: Engine) -> None:
    o = options(client)
    made = payment(client, o)
    assert made.status_code == 201, made.text
    v = made.json()
    assert (v["voucherNo"], v["status"], Decimal(v["amount"])) == ("PV/26-27/00001", "Posted", Decimal("11800.00"))
    assert [(Decimal(x["cgst"]), Decimal(x["sgst"]), x["costCentre"]) for x in v["lines"]] == [
        (Decimal("900.00"), Decimal("900.00"), "Angul site")
    ]
    bank_code = code_of(db, client.get(f"{URL}/bank-accounts/{o['bank']}").json()["glAccountId"])
    assert entries(db, v["journalId"]) == {
        "6020": (Decimal("10000.00"), Decimal(0)),
        "1810": (Decimal("900.00"), Decimal(0)),
        "1820": (Decimal("900.00"), Decimal(0)),
        bank_code: (Decimal(0), Decimal("10800.00")),
        "2280": (Decimal(0), Decimal("1000.00")),
    }
    with Session(db) as s:
        journal = s.get(Journal, v["journalId"])
        assert journal is not None and (journal.journal_type, journal.source_document_type) == ("Payment", "VOUCHER")
        centre = s.scalar(select(GlEntry.cost_centre_id).where(GlEntry.journal_id == journal.id, GlEntry.debit > 9000))
        assert centre == 70


def test_receipt_with_igst_and_contra(client: TestClient, db: Engine) -> None:
    o = options(client)
    receipt = client.post(f"{URL}/vouchers", json={
        "companyId": TREAD, "voucherType": "Receipt", "voucherDate": ON, "bankAccountId": o["bank"],
        "isInterState": True, "lines": [{"glAccountId": o["ledgers"]["4210"], "amount": "500.00", "gstPct": "18"}],
    }).json()  # fmt: skip
    assert (receipt["voucherNo"], Decimal(receipt["amount"])) == ("RV/26-27/00001", Decimal("590.00"))
    got = entries(db, receipt["journalId"])
    assert got["4210"] == (Decimal(0), Decimal("500.00")) and got["2230"] == (Decimal(0), Decimal("90.00"))

    contra = client.post(f"{URL}/vouchers", json={
        "companyId": TREAD, "voucherType": "Contra", "voucherDate": ON, "bankAccountId": o["bank"],
        "toBankAccountId": o["cash"], "amount": "2000",
    }).json()  # fmt: skip
    assert (contra["voucherNo"], contra["status"]) == ("CV/26-27/00001", "Posted")
    assert sorted(entries(db, contra["journalId"]).values()) == [
        (Decimal(0), Decimal("2000.00")),
        (Decimal("2000.00"), Decimal(0)),
    ]


def test_bad_vouchers_are_refused(client: TestClient, db: Engine) -> None:
    o = options(client)
    assert payment(client, o, lines=[{"glAccountId": o["ledgers"]["6020"], "amount": "100"}],
                   tdsAmount="200").status_code == 400  # fmt: skip
    with Session(db) as s:
        debtors = s.scalar(select(GlAccount.id).where(GlAccount.company_id == TREAD, GlAccount.account_code == "1310"))
        cash_ledger = s.scalar(
            select(GlAccount.id).where(GlAccount.company_id == TREAD, GlAccount.account_code == "1410")
        )
    for ledger in (debtors, cash_ledger):
        bad = payment(client, o, lines=[{"glAccountId": ledger, "amount": "100"}], tdsAmount="0")
        assert bad.status_code == 400 and "lines[0].glAccountId" in bad.json()["errors"]
    assert payment(client, o, voucherDate="2026-03-31").status_code == 400  # before the start date
    assert payment(client, o, lines=[]).status_code == 400
    contra = {"companyId": TREAD, "voucherType": "Contra", "voucherDate": ON, "amount": 5}
    same = client.post(f"{URL}/vouchers", json=contra | {"bankAccountId": o["bank"], "toBankAccountId": o["bank"]})
    assert same.status_code == 400
    kashi = options(client, OTHER)["raw"]["accounts"][0]["id"]
    assert payment(client, o, companyId=OTHER, bankAccountId=kashi).status_code == 400  # KASHI does not post


def test_large_voucher_waits_for_someone_else(api_client: tuple[TestClient, Any], db: Engine) -> None:
    client, api = api_client
    o = options(client)
    big = payment(client, o, lines=[{"glAccountId": o["ledgers"]["1630"], "amount": "60000"}], tdsAmount="0").json()
    assert (big["status"], big["journalId"], big["canApprove"]) == ("Pending approval", None, False)
    assert client.post(f"{URL}/vouchers/{big['id']}/approve", json={}).status_code == 403  # own voucher
    sign_in(api, MANAGER, frozenset({"acc.report.view"}))
    assert client.post(f"{URL}/vouchers/{big['id']}/approve", json={}).status_code == 403  # no permission
    sign_in(api, MANAGER)
    assert client.get(f"{URL}/vouchers/{big['id']}").json()["canApprove"] is True
    assert client.post(f"{URL}/vouchers/{big['id']}/reject", json={}).status_code == 400  # remarks needed
    done = client.post(f"{URL}/vouchers/{big['id']}/approve", json={"remarks": "ok"}).json()
    assert done["status"] == "Posted" and done["decisionRemarks"] == "ok"
    assert done["journalId"] is not None and entries(db, done["journalId"])["1630"] == (Decimal("60000.00"), 0)

    other = payment(client, o, lines=[{"glAccountId": o["ledgers"]["1630"], "amount": "70000"}], tdsAmount="0").json()
    sign_in(api, CLERK)
    rejected = client.post(f"{URL}/vouchers/{other['id']}/reject", json={"remarks": "duplicate bill"}).json()
    assert (rejected["status"], rejected["decisionRemarks"]) == ("Rejected", "duplicate bill")
    assert client.post(f"{URL}/vouchers/{other['id']}/approve", json={}).status_code == 409


def test_cancel_reverses_and_list_filters(client: TestClient, db: Engine) -> None:
    o = options(client)
    v = payment(client, o).json()
    cancelled = client.post(f"{URL}/vouchers/{v['id']}/cancel", json={"reason": "wrong bank"}).json()
    assert (cancelled["status"], cancelled["cancelReason"]) == ("Cancelled", "wrong bank")
    with Session(db) as s:
        journals = s.scalars(
            select(Journal).where(Journal.source_document_type == "VOUCHER", Journal.source_document_id == v["id"])
        ).all()
        assert sorted(j.status for j in journals) == ["Posted", "Reversed"]
        net = s.scalar(select(GlEntry.debit).where(GlEntry.journal_id.in_([j.id for j in journals])).limit(1))
        assert net is not None
    assert client.post(f"{URL}/vouchers/{v['id']}/cancel", json={"reason": "again"}).status_code == 409

    payment(client, o, partyName="Mahanadi Diesel")
    listed = client.get(f"{URL}/vouchers", params={"companyId": TREAD, "status": "Posted"}).json()
    assert listed["total"] == 1 and listed["items"][0]["partyName"] == "Mahanadi Diesel"
    found = client.get(f"{URL}/vouchers", params={"companyId": TREAD, "search": "rentals"}).json()
    assert [x["status"] for x in found["items"]] == ["Cancelled"]
    assert client.get(f"{URL}/vouchers/99999").status_code == 404
