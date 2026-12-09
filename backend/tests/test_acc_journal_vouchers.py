"""Step 4.1 of the accounting module: journal vouchers (manual journals) with approval and planned reversal."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from trishul_api.db import set_audit_context
from trishul_api.db.models import GlAccount, GlEntry, Journal
from trishul_api.modules.acc.bank_schemas import BankAccountCreate
from trishul_api.modules.acc.bank_service import BankService
from trishul_api.modules.acc.coa_service import ChartService
from trishul_api.modules.acc.fiscal_schemas import FiscalYearCreate
from trishul_api.modules.acc.fiscal_service import FiscalYearService

from .conftest import make_user
from .sqlite_db import insert_row, sqlite_engine
from .test_acc_chart import _seed_standard_chart
from .test_acc_vouchers import ALL, CLERK, HO, MANAGER, OTHER, TABLES, TREAD, URL, api_client, client, entries, sign_in

__all__ = ["api_client", "client"]  # fixtures used here

CUSTOMER, SUPPLIER = 80, 90
AUTO = ALL | {"acc.journal.auto_ledgers"}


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
    insert_row(engine, "core.customer", id=CUSTOMER, company_id=TREAD, code="C80", name="Mahanadi Mines")
    insert_row(engine, "core.supplier", id=SUPPLIER, company_id=TREAD, code="S90", name="Tata Hitachi")
    insert_row(engine, "acc.cost_centre", id=70, company_id=TREAD, code="ANGUL", name="Angul site")
    _seed_standard_chart(engine)
    actor = make_user(id=CLERK, branch_ids=None, permissions=ALL)
    with Session(engine, expire_on_commit=False) as s:
        set_audit_context(s, user_id=CLERK, source="Web", ip_address="127.0.0.1")
        ChartService(s, actor).apply_template(TREAD)
        FiscalYearService(s, actor).create(FiscalYearCreate(company_id=TREAD, start_year=2026))
        BankService(s, actor).create(BankAccountCreate(company_id=TREAD, account_type="Cash", bank_name="Cash"))
    return engine


def ledgers(client: TestClient) -> dict[str, dict[str, Any]]:
    opts = client.get(f"{URL}/journal-voucher-options", params={"companyId": TREAD}).json()
    return {x["accountCode"]: x for x in opts["ledgers"]} | {"_": opts}


def journal(client: TestClient, lines: list[tuple[str, str, str]], **body: Any) -> Any:
    """lines: (ledger code, 'Dr' / 'Cr', amount) plus optional extra fields via body['extra'][index]."""
    led = ledgers(client)
    extra = body.pop("extra", {})
    rows = [
        {"glAccountId": led[code]["id"], ("debit" if side == "Dr" else "credit"): amount} | extra.get(i, {})
        for i, (code, side, amount) in enumerate(lines)
    ]
    base = {"companyId": TREAD, "voucherDate": "2026-05-31", "narration": "May rent provision", "lines": rows}
    return client.post(f"{URL}/journal-vouchers", json=base | body)


def test_options_flag_parties_and_automatic_ledgers(client: TestClient) -> None:
    led = ledgers(client)
    assert "1410" not in led  # cash ledger
    assert (led["1310"]["party"], led["1310"]["automatic"]) == ("Customer", False)
    assert (led["2110"]["party"], led["2110"]["automatic"]) == ("Supplier", False)
    assert led["5110"]["automatic"] is True and led["6020"]["automatic"] is False
    assert led["_"]["canUseAutomatic"] is False and Decimal(led["_"]["approvalLimit"]) == Decimal("50000")
    found = client.get(
        f"{URL}/journal-voucher-parties", params={"companyId": TREAD, "party": "Supplier", "search": "hitachi"}
    ).json()
    assert [p["id"] for p in found] == [SUPPLIER]


def test_journal_posts_lines_as_entered(client: TestClient, db: Engine) -> None:
    v = journal(client, [("6020", "Dr", "12000"), ("2310", "Cr", "12000")], extra={0: {"costCentreId": 70}})
    assert v.status_code == 201, v.text
    body = v.json()
    assert body["voucherNo"].startswith("MJ/") and body["voucherType"] == "Journal" and body["account"] is None
    assert body["status"] == "Posted" and [x["entrySide"] for x in body["lines"]] == ["Dr", "Cr"]
    assert entries(db, body["journalId"]) == {
        "6020": (Decimal("12000.00"), Decimal(0)),
        "2310": (Decimal(0), Decimal("12000.00")),
    }
    with Session(db) as s:
        j = s.get(Journal, body["journalId"])
        assert j is not None and j.journal_type == "Manual" and j.source_document_type == "VOUCHER"
    listed = client.get(f"{URL}/vouchers", params={"companyId": TREAD, "voucherType": "Journal"}).json()
    assert listed["total"] == 1 and listed["items"][0]["account"] is None


def test_bad_journals_are_refused(client: TestClient, db: Engine) -> None:
    with Session(db) as s:
        cash = s.scalar(select(GlAccount.id).where(GlAccount.company_id == TREAD, GlAccount.account_code == "1410"))

    def status(lines: list[tuple[str, str, str]], **body: Any) -> int:
        return int(journal(client, lines, **body).status_code)

    assert status([("6020", "Dr", "100"), ("2310", "Cr", "90")]) == 400  # does not balance
    assert status([("6020", "Dr", "100")]) == 422  # one line
    as_payment = client.post(
        f"{URL}/vouchers",
        json={"companyId": TREAD, "voucherType": "Journal", "voucherDate": "2026-05-31", "bankAccountId": 1},
    )
    assert as_payment.status_code == 400
    cash_line = journal(client, [("6020", "Dr", "100"), ("2310", "Cr", "100")], extra={1: {"glAccountId": cash}})
    assert cash_line.status_code == 400 and "contra" in cash_line.json()["detail"]
    assert status([("6020", "Dr", "100"), ("2310", "Cr", "100")], reverseOn="2026-05-31") == 400
    both = journal(client, [("6020", "Dr", "100"), ("2310", "Cr", "100")], extra={0: {"credit": "100"}}).status_code
    assert both == 400
    assert status([("6020", "Dr", "100"), ("2310", "Cr", "100")], voucherDate="2026-03-31") == 400  # before start


def test_party_lines(client: TestClient, db: Engine) -> None:
    assert journal(client, [("6150", "Dr", "5000"), ("1310", "Cr", "5000")]).status_code == 400  # no customer
    wrong = journal(client, [("6150", "Dr", "5000"), ("1310", "Cr", "5000")], extra={1: {"supplierId": SUPPLIER}})
    assert wrong.status_code == 400
    on_expense = journal(client, [("6150", "Dr", "5000"), ("2310", "Cr", "5000")], extra={0: {"customerId": CUSTOMER}})
    assert on_expense.status_code == 400
    ok = journal(
        client,
        [("6150", "Dr", "5000"), ("1310", "Cr", "5000")],
        narration="Write off Mahanadi Mines old balance",
        extra={1: {"customerId": CUSTOMER}},
    )
    assert ok.status_code == 201, ok.text
    assert ok.json()["lines"][1]["party"] == "Mahanadi Mines"
    with Session(db) as s:
        row = s.execute(
            select(GlEntry.customer_id, GlEntry.party_type)
            .join(GlAccount, GlAccount.id == GlEntry.gl_account_id)
            .where(GlEntry.journal_id == ok.json()["journalId"], GlAccount.account_code == "1310")
        ).one()
    assert tuple(row) == (CUSTOMER, "Customer")
    contra = journal(
        client, [("2110", "Dr", "800"), ("1310", "Cr", "800")],
        narration="Set off", extra={0: {"supplierId": SUPPLIER}, 1: {"customerId": CUSTOMER}},
    )  # fmt: skip
    assert contra.status_code == 201, contra.text


def test_automatic_ledgers_need_the_permission(api_client: tuple[TestClient, Any]) -> None:
    client, api = api_client
    lines = [("5110", "Dr", "300"), ("1210", "Cr", "300")]
    refused = journal(client, lines)
    assert refused.status_code == 400 and "automatic" in refused.json()["detail"].lower()
    sign_in(api, CLERK, AUTO)
    assert journal(client, lines, narration="Stock correction").status_code == 201


def test_large_journal_waits_for_someone_else(api_client: tuple[TestClient, Any], db: Engine) -> None:
    client, api = api_client
    big = journal(client, [("1630", "Dr", "60000"), ("2310", "Cr", "60000")]).json()
    assert (big["status"], big["journalId"], big["canApprove"]) == ("Pending approval", None, False)
    assert client.post(f"{URL}/vouchers/{big['id']}/approve", json={}).status_code == 403  # own journal
    sign_in(api, MANAGER)
    done = client.post(f"{URL}/vouchers/{big['id']}/approve", json={"remarks": "ok"}).json()
    assert done["status"] == "Posted"
    assert entries(db, done["journalId"])["1630"] == (Decimal("60000.00"), Decimal(0))


def test_planned_reversal_and_cancel(client: TestClient, db: Engine) -> None:
    v = journal(client, [("6030", "Dr", "4500"), ("2310", "Cr", "4500")], reverseOn="2026-06-01").json()
    assert v["reverseOn"] == "2026-06-01" and v["reversalJournalId"] is not None
    with Session(db) as s:
        rev = s.get(Journal, v["reversalJournalId"])
        assert rev is not None and rev.journal_date == date(2026, 6, 1)
    assert entries(db, v["reversalJournalId"])["6030"] == (Decimal(0), Decimal("4500.00"))

    cancelled = client.post(f"{URL}/vouchers/{v['id']}/cancel", json={"reason": "bill came in May"}).json()
    assert cancelled["status"] == "Cancelled"
    with Session(db) as s:
        journals = s.scalars(
            select(Journal).where(
                Journal.source_document_type.in_(("VOUCHER", "VOUCHER_REVERSAL")),
                Journal.source_document_id == v["id"],
            )
        ).all()
        assert len(journals) == 4
        by_date = sorted((j.journal_date, j.reversed_journal_id is not None) for j in journals)
        # posted 31 May + planned reversal 1 Jun; cancel: today's reversal of the first, 1 Jun (or later) of the second
        assert by_date[0] == (date(2026, 5, 31), False)
        totals: dict[str, Decimal] = {}
        for code, dr, cr in s.execute(
            select(GlAccount.account_code, GlEntry.debit, GlEntry.credit)
            .join(GlAccount, GlAccount.id == GlEntry.gl_account_id)
            .where(GlEntry.journal_id.in_([j.id for j in journals]))
        ).all():
            totals[code] = totals.get(code, Decimal(0)) + dr - cr
    assert set(totals) == {"6030", "2310"} and all(x == 0 for x in totals.values())
    assert client.post(f"{URL}/vouchers/{v['id']}/cancel", json={"reason": "again"}).status_code == 409
