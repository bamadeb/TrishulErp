"""Step 3.4 of the accounting module: bank reconciliation."""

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
from trishul_api.db.models import BankTxn, Cheque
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
    "acc.cheque",
    "acc.bank_statement_line",
    "acc.bank_txn",
    "acc.bank_match",
    "acc.bank_reconciliation",
]
TREAD, HO, USER = 1, 10, 5
URL = "/api/v1/acc"
PERMS = frozenset({"acc.report.view", "acc.setup.manage", "acc.coa.manage", "acc.voucher.manage", "acc.bank.reconcile"})


@pytest.fixture
def db() -> Engine:
    engine = sqlite_engine(TABLES)
    insert_row(engine, "core.company", id=TREAD, code="TREAD", legal_name="Trishul Tread",
               accounting_start_date=date(2026, 4, 1))  # fmt: skip
    insert_row(engine, "core.branch", id=HO, company_id=TREAD, code="HO", name="Head office")
    insert_row(engine, "core.currency", id=1, code="INR", name="Indian Rupee")
    insert_row(engine, "core.app_user", id=USER, username="asha@trishul.co", cognito_sub="a")
    _seed_standard_chart(engine)
    actor = make_user(id=USER, branch_ids=None, permissions=PERMS)
    with Session(engine, expire_on_commit=False) as s:
        set_audit_context(s, user_id=USER, source="Web", ip_address="127.0.0.1")
        ChartService(s, actor).apply_template(TREAD)
        FiscalYearService(s, actor).create(FiscalYearCreate(company_id=TREAD, start_year=2026))
        BankService(s, actor).create(BankAccountCreate(company_id=TREAD, account_type="Current", bank_name="SBI",
                                                       branch_id=HO, account_number="30012345678"))  # fmt: skip
    return engine


@pytest.fixture
def client(settings: Settings, db: Engine) -> Iterator[TestClient]:
    app = create_app(settings, engine=db)
    api = app.state.api_v1

    def session() -> Iterator[Session]:
        with Session(db, expire_on_commit=False) as s:
            set_audit_context(s, user_id=USER, source="Web", ip_address="127.0.0.1")
            yield s

    api.dependency_overrides[get_db] = session
    api.dependency_overrides[get_current_user] = lambda: make_user(id=USER, branch_ids=None, permissions=PERMS)
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


def setup(client: TestClient) -> dict[str, Any]:
    opts = client.get(f"{URL}/voucher-options", params={"companyId": TREAD}).json()
    return {
        "bank": next(a["id"] for a in opts["accounts"] if a["accountType"] == "Current"),
        "ledgers": {x["accountCode"]: x["id"] for x in opts["ledgers"]},
    }


def voucher(client: TestClient, o: dict[str, Any], kind: str, amount: str, on: str = "2026-05-10", **body: Any) -> Any:
    ledger = o["ledgers"]["4210" if kind == "Receipt" else "6020"]
    made = client.post(f"{URL}/vouchers", json={
        "companyId": TREAD, "voucherType": kind, "voucherDate": on, "bankAccountId": o["bank"],
        "paymentMode": "NEFT", "partyName": "Test party", "lines": [{"glAccountId": ledger, "amount": amount}],
    } | body)  # fmt: skip
    assert made.status_code == 201, made.text
    return made.json()


def line(db: Engine, account: int, on: date, debit: str = "0", credit: str = "0", balance: str | None = None,
         text: str = "", ref: str | None = None) -> int:  # fmt: skip
    return insert_row(db, "acc.bank_statement_line", bank_account_id=account, statement_date=on, description=text,
                      reference=ref, debit=Decimal(debit), credit=Decimal(credit),
                      balance=Decimal(balance) if balance is not None else None)  # fmt: skip


def summary(client: TestClient, account: int, as_of: str | None = None) -> Any:
    params = {"asOf": as_of} if as_of else {}
    return client.get(f"{URL}/bank-accounts/{account}/reconciliation", params=params).json()


def open_entries(client: TestClient, account: int) -> list[Any]:
    items: list[Any] = client.get(f"{URL}/reconciliation-entries", params={"bankAccountId": account}).json()["items"]
    return items


def test_auto_match_voucher_from_line_close_and_reopen(client: TestClient, db: Engine) -> None:
    o = setup(client)
    bank = o["bank"]
    voucher(client, o, "Receipt", "5000", referenceNo="UTR778899")
    voucher(client, o, "Payment", "2000")
    paid = voucher(client, o, "Payment", "3000", paymentMode="Cheque", referenceNo="100231")
    line(db, bank, date(2026, 5, 11), credit="5000", balance="5000", text="NEFT UTR778899 MAHANADI")
    line(db, bank, date(2026, 5, 12), debit="2000", balance="3000", text="NEFT TO ODISHA RENTALS")
    charges = line(db, bank, date(2026, 5, 20), debit="17.70", balance="2982.30", text="SMS CHARGES")

    done = client.post(f"{URL}/bank-accounts/{bank}/auto-match", json={}).json()
    assert (done["byReference"], done["byAmount"], done["pairs"]) == (1, 1, 0)
    assert (done["unmatchedLines"], done["unmatchedEntries"]) == (1, 1)

    s = summary(client, bank)
    assert s["asOfDate"] == "2026-05-20"
    assert Decimal(s["bookBalance"]) == 0 and Decimal(s["unclearedPayments"]) == 3000
    assert Decimal(s["bankDebitsNotInBooks"]) == Decimal("17.70")
    assert Decimal(s["statementBalance"]) == Decimal("2982.30") and Decimal(s["difference"]) == 0
    assert not s["canClose"] and "1 statement line(s)" in " ".join(s["closeBlockers"])

    # the bank charge goes in the books as a voucher made from the statement line
    wrong = client.post(f"{URL}/vouchers", json={
        "companyId": TREAD, "voucherType": "Payment", "voucherDate": "2026-05-20", "bankAccountId": bank,
        "lines": [{"glAccountId": o["ledgers"]["6020"], "amount": "15"}], "statementLineId": charges,
    })  # fmt: skip
    assert wrong.status_code == 400 and "statementLineId" in wrong.json()["errors"]
    voucher(client, o, "Payment", "17.70", on="2026-05-20", statementLineId=charges)
    s = summary(client, bank)
    assert s["canClose"] and s["unmatchedLines"] == 0 and Decimal(s["difference"]) == 0

    closed = client.post(f"{URL}/bank-accounts/{bank}/close-reconciliation", json={"asOfDate": "2026-05-20"})
    assert closed.status_code == 200, closed.text
    record = closed.json()
    assert (record["status"], record["canReopen"]) == ("Closed", True)
    assert Decimal(record["statementBalance"]) == Decimal("2982.30")
    assert Decimal(record["unclearedPayments"]) == 3000
    again = client.post(f"{URL}/bank-accounts/{bank}/close-reconciliation", json={"asOfDate": "2026-05-20"})
    assert again.status_code == 400 and "Already reconciled" in again.json()["detail"]

    matched = client.get(f"{URL}/reconciliation-lines", params={"bankAccountId": bank, "status": "Matched"}).json()
    assert matched["total"] == 3 and {x["matchType"] for x in matched["items"]} == {"Auto", "Voucher"}
    first = matched["items"][0]["matchId"]
    assert client.post(f"{URL}/bank-matches/{first}/undo").status_code == 409  # inside the closed period

    # the cheque reaches the bank later: matched on its number and marked cleared
    line(db, bank, date(2026, 5, 25), debit="3000", balance="-17.70", text="CHQ PAID 100231")
    assert client.post(f"{URL}/bank-accounts/{bank}/auto-match", json={}).json()["byReference"] == 1
    with Session(db) as s2:
        cheque = s2.scalar(select(Cheque).where(Cheque.cheque_no == "100231"))
        assert cheque is not None and (cheque.status, cheque.clearing_date) == ("Cleared", date(2026, 5, 25))
    late = client.get(f"{URL}/reconciliation-lines", params={"bankAccountId": bank, "dateFrom": "2026-05-25",
                                                             "status": "Matched"}).json()["items"][0]  # fmt: skip
    detail = client.get(f"{URL}/bank-matches/{late['matchId']}").json()
    assert detail["entries"][0]["reference"] == "100231" and detail["entries"][0]["documentNo"] == paid["voucherNo"]
    assert client.post(f"{URL}/bank-matches/{late['matchId']}/undo").status_code == 200
    with Session(db) as s2:
        cheque = s2.scalar(select(Cheque).where(Cheque.cheque_no == "100231"))
        assert cheque is not None and (cheque.status, cheque.clearing_date) == ("Issued", None)

    history = client.get(f"{URL}/bank-reconciliations", params={"bankAccountId": bank}).json()
    assert history["total"] == 1
    reopened = client.post(f"{URL}/bank-reconciliations/{record['id']}/reopen", json={"reason": "Wrong match"})
    assert reopened.status_code == 200 and reopened.json()["status"] == "Reopened"
    assert summary(client, bank)["lastReconciledDate"] is None
    assert client.post(f"{URL}/bank-matches/{first}/undo").status_code == 200


def test_manual_matches_pairs_and_checks(client: TestClient, db: Engine) -> None:
    o = setup(client)
    bank = o["bank"]
    voucher(client, o, "Receipt", "1000")
    voucher(client, o, "Receipt", "1500")
    deposit = line(db, bank, date(2026, 5, 11), credit="2500", balance="2500", text="CASH DEPOSIT")
    old = line(db, bank, date(2026, 3, 31), credit="100", text="BEFORE GO-LIVE")
    ids = [e["id"] for e in open_entries(client, bank)]
    assert len(ids) == 2

    short = client.post(f"{URL}/bank-matches", json={"bankAccountId": bank, "statementLineIds": [deposit],
                                                      "glEntryIds": ids[:1]})  # fmt: skip
    assert short.status_code == 400 and "must agree" in short.json()["detail"]
    early = client.post(f"{URL}/bank-matches", json={"bankAccountId": bank, "statementLineIds": [old],
                                                      "glEntryIds": []})  # fmt: skip
    assert early.status_code == 400
    made = client.post(f"{URL}/bank-matches", json={"bankAccountId": bank, "statementLineIds": [deposit],
                                                     "glEntryIds": ids, "note": "Two receipts, one slip"})  # fmt: skip
    assert made.status_code == 201, made.text
    match = made.json()
    assert (match["matchType"], len(match["entries"])) == ("Manual", 2)
    assert Decimal(match["amount"]) == Decimal(2500)
    twice = client.post(f"{URL}/bank-matches", json={"bankAccountId": bank, "statementLineIds": [],
                                                      "glEntryIds": ids})  # fmt: skip
    assert twice.status_code == 409
    with Session(db) as s:
        assert len(s.scalars(select(BankTxn).where(BankTxn.bank_match_id == match["id"])).all()) == 2

    # a voucher cancelled before it reached the bank: the entry and its reversal pair off
    cancelled = voucher(client, o, "Payment", "400")
    assert client.post(f"{URL}/vouchers/{cancelled['id']}/cancel", json={"reason": "Entered twice"}).status_code == 200
    done = client.post(f"{URL}/bank-accounts/{bank}/auto-match", json={}).json()
    assert (done["pairs"], done["byAmount"], done["unmatchedEntries"]) == (1, 0, 0)
    lines = client.get(f"{URL}/reconciliation-lines", params={"bankAccountId": bank, "status": "All"}).json()
    assert lines["total"] == 1  # the line before go-live is not part of the reconciliation
    s = summary(client, bank, "2026-05-11")
    assert Decimal(s["difference"]) == 0 and s["canClose"]
