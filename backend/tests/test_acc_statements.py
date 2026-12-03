"""Step 3.3 of the accounting module: bank statement import."""

import datetime as dt
import io
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from trishul_api.auth import get_current_user, get_db
from trishul_api.config import Settings
from trishul_api.db import set_audit_context
from trishul_api.db.models import BankAccount, BankStatementLine
from trishul_api.main import create_app
from trishul_api.modules.acc.statement_reader import guess_map, to_amount, to_date
from trishul_api.modules.core.documents import storage

from .conftest import make_user
from .sqlite_db import insert_row, sqlite_engine
from .test_acc_chart import _seed_standard_chart

TABLES = [
    "core.company",
    "core.branch",
    "core.currency",
    "core.app_user",
    "core.audit_log",
    "core.attachment",
    "acc.account_class",
    "acc.account_group",
    "acc.gl_account",
    "acc.company_account",
    "acc.tax_account",
    "acc.bank_account",
    "acc.bank_statement_line",
    "acc.bank_statement_import",
    "acc.bank_txn",
    "acc.journal",
    "int.external_system",
    "int.file_import",
]
TREAD, HO, USER = 1, 10, 5
URL = "/api/v1/acc"
PERMS = frozenset({"acc.report.view", "acc.setup.manage", "acc.coa.manage", "acc.bank.reconcile"})
SBI_HEAD = ["Txn Date", "Value Date", "Description", "Ref No./Cheque No.", "Branch Code", "Debit", "Credit", "Balance"]
SBI_ROWS = [
    ["", "", "Opening Balance", "", "", "", "", "10,000.00"],
    ["01/04/2026", "01/04/2026", "NEFT MAHANADI COAL", "UTR001", "1", "", "5,000.00", "15,000.00"],
    ["02/04/2026", "02/04/2026", "CHQ PAID 100231", "100231", "1", "2,000.00", "", "13,000.00"],
    ["03/04/2026", "03/04/2026", "SMS CHARGES", "", "1", "17.70", "", "12,982.30"],
]


def csv_bytes(rows: list[list[str]]) -> bytes:
    return "\n".join(",".join(f'"{c}"' for c in r) for r in rows).encode()


def sbi_file(rows: list[list[str]] = SBI_ROWS) -> bytes:
    return csv_bytes([["State Bank of India"], ["Account Number", "30012345678"], [], SBI_HEAD, *rows])


@pytest.fixture
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Engine:
    monkeypatch.setattr(storage, "_ROOT", tmp_path)
    engine = sqlite_engine(TABLES)
    insert_row(engine, "core.company", id=TREAD, code="TREAD", legal_name="Trishul Tread")
    insert_row(engine, "core.branch", id=HO, company_id=TREAD, code="HO", name="Head office")
    insert_row(engine, "core.currency", id=1, code="INR", name="Indian Rupee")
    insert_row(engine, "core.app_user", id=USER, username="asha@trishul.co", cognito_sub="x")
    _seed_standard_chart(engine)
    gl = insert_row(engine, "acc.gl_account", company_id=TREAD, account_code="1510", account_name="SBI Current",
                    account_group_id=1, account_type="Bank")  # fmt: skip
    insert_row(engine, "acc.bank_account", id=1, company_id=TREAD, branch_id=HO, gl_account_id=gl, bank_name="SBI",
               account_number="30012345678", account_type="Current", currency_id=1)  # fmt: skip
    insert_row(engine, "acc.bank_account", id=2, company_id=TREAD, branch_id=HO, gl_account_id=gl, bank_name="Cash",
               account_type="Cash", currency_id=1)  # fmt: skip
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


def preview(client: TestClient, raw: bytes, name: str = "sbi.csv", fmt: dict[str, Any] | None = None) -> Any:
    data = {"format": json.dumps(fmt)} if fmt else {}
    return client.post(f"{URL}/bank-accounts/1/preview-statement", files={"file": (name, raw)}, data=data)


def do_import(client: TestClient, raw: bytes, fmt: dict[str, Any], name: str = "sbi.csv") -> Any:
    return client.post(f"{URL}/bank-accounts/1/import-statement", files={"file": (name, raw)},
                       data={"format": json.dumps(fmt)})  # fmt: skip


def test_reading_cells() -> None:
    assert to_amount("1,23,456.50") == to_amount(123456.5)
    assert to_amount("(500)") == -500 and to_amount("1,000.00 Dr") == -1000 and to_amount("") is None
    assert to_date("01-Apr-2026") == to_date("01/04/2026") == to_date("2026-04-01") == dt.date(2026, 4, 1)
    assert to_date("04/01/2026", "MDY") == dt.date(2026, 4, 1) and to_date("Opening") is None
    hdfc = [["Date", "Narration", "Chq./Ref.No.", "Value Dt", "Withdrawal Amt.", "Deposit Amt.", "Closing Balance"]]
    m = guess_map(hdfc)
    assert m is not None and (m.date, m.debit, m.credit, m.balance, m.value_date) == (
        "Date",
        "Withdrawal Amt.",
        "Deposit Amt.",
        "Closing Balance",
        "Value Dt",
    )
    axis = guess_map([["Tran Date", "PARTICULARS", "Amount", "Dr/Cr", "BAL"]])
    assert axis is not None and (axis.amount_mode, axis.drcr) == ("Amount and Dr/Cr", "Dr/Cr")


def test_preview_guesses_then_import_saves_the_map(client: TestClient, db: Engine) -> None:
    shown = preview(client, sbi_file()).json()
    assert shown["formatSource"] == "Guessed"
    fmt = shown["format"]
    assert (fmt["headerRow"], fmt["date"], fmt["debit"], fmt["credit"]) == (4, "Txn Date", "Debit", "Credit")
    assert (shown["linesFound"], shown["skippedCount"], shown["balanceBreaks"]) == (3, 1, 0)
    assert (shown["periodFrom"], shown["periodTo"]) == ("2026-04-01", "2026-04-03")
    assert float(shown["totalDebit"]) == 2017.70 and float(shown["totalCredit"]) == 5000
    with Session(db) as s:
        assert s.scalar(select(BankStatementLine.id)) is None  # a preview stores nothing

    done = do_import(client, sbi_file(), fmt)
    assert done.status_code == 200, done.text
    item = done.json()
    assert (item["linesAdded"], item["duplicates"], item["unreadable"], item["status"]) == (3, 0, 1, "Imported")
    assert (float(item["openingBalance"]), float(item["closingBalance"])) == (10000, 12982.30)
    with Session(db) as s:
        account = s.get(BankAccount, 1)
        assert account is not None and json.loads(account.statement_format or "{}")["date"] == "Txn Date"
    assert preview(client, sbi_file()).json()["formatSource"] == "Saved"

    lines = client.get(f"{URL}/statement-lines", params={"bankAccountId": 1}).json()
    assert [x["reference"] for x in lines["items"]] == ["UTR001", "100231", None]
    assert (lines["total"], float(lines["totalDebit"])) == (3, 2017.70)


def test_overlapping_statement_adds_only_new_lines(client: TestClient) -> None:
    fmt = preview(client, sbi_file()).json()["format"]
    do_import(client, sbi_file(), fmt)
    later = [*SBI_ROWS[2:], ["05/04/2026", "05/04/2026", "NEFT TATA HITACHI", "UTR9", "1", "", "1,000.00", "13,982.30"]]
    item = do_import(client, sbi_file(later), fmt).json()
    assert (item["linesAdded"], item["duplicates"], item["notes"]) == (1, 2, None)
    gap = [["10/04/2026", "10/04/2026", "NEFT X", "U1", "1", "", "100.00", "20,100.00"]]
    noted = do_import(client, sbi_file(gap), fmt).json()
    assert "a period may be missing" in noted["notes"]
    listed = client.get(f"{URL}/statement-imports", params={"companyId": TREAD}).json()
    assert listed["total"] == 3


def test_newest_first_xlsx_and_signed_amounts(client: TestClient) -> None:
    book = Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.append(["Transaction Date", "Narration", "Amount", "Balance"])
    sheet.append([dt.datetime(2026, 4, 3), "ATM", -500, 1500])
    sheet.append([dt.datetime(2026, 4, 1), "Salary", 2000, 2000])
    raw = io.BytesIO()
    book.save(raw)
    shown = preview(client, raw.getvalue(), "icici.xlsx").json()
    assert shown["format"]["amountMode"] == "Signed amount"
    assert [(x["statementDate"], float(x["debit"]), float(x["credit"])) for x in shown["lines"]] == [
        ("2026-04-01", 0, 2000),
        ("2026-04-03", 500, 0),
    ]
    assert shown["balanceBreaks"] == 0


def test_bad_files_and_remove(client: TestClient) -> None:
    assert preview(client, b"", "x.csv").status_code == 400
    assert preview(client, b"abc", "x.pdf").status_code == 400
    unknown = preview(client, csv_bytes([["foo", "bar"], ["1", "2"]])).json()
    assert unknown["formatSource"] == "None" and unknown["format"] is None
    fmt = preview(client, sbi_file()).json()["format"]
    wrong = do_import(client, sbi_file(), fmt | {"debit": "Nope"})
    assert wrong.status_code == 400
    cash = client.post(f"{URL}/bank-accounts/2/import-statement", files={"file": ("a.csv", sbi_file())},
                       data={"format": json.dumps(fmt)})  # fmt: skip
    assert cash.status_code == 400
    item = do_import(client, sbi_file(), fmt).json()
    removed = client.post(f"{URL}/statement-imports/{item['id']}/remove").json()
    assert removed["status"] == "Removed"
    assert client.get(f"{URL}/statement-lines", params={"bankAccountId": 1}).json()["total"] == 0
    assert client.post(f"{URL}/statement-imports/{item['id']}/remove").status_code == 409
    again = do_import(client, sbi_file(), fmt).json()  # can be imported again after removal
    assert again["linesAdded"] == 3
