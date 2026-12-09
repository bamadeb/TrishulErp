"""Step 4.3 of the accounting module: quick entries (saved voucher / journal templates)."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, update
from sqlalchemy.orm import Session

from trishul_api.db import set_audit_context
from trishul_api.db.models import GlAccount
from trishul_api.modules.acc.bank_schemas import BankAccountCreate
from trishul_api.modules.acc.bank_service import BankService
from trishul_api.modules.acc.coa_service import ChartService
from trishul_api.modules.acc.fiscal_schemas import FiscalYearCreate
from trishul_api.modules.acc.fiscal_service import FiscalYearService

from .conftest import make_user
from .sqlite_db import insert_row, sqlite_engine
from .test_acc_chart import _seed_standard_chart
from .test_acc_vouchers import ALL, CLERK, HO, MANAGER, OTHER, TABLES, TREAD, URL, api_client, client, options, sign_in

__all__ = ["api_client", "client"]  # fixtures used here

CUSTOMER, SUPPLIER = 80, 90
T_URL = f"{URL}/voucher-templates"


def d(v: Any) -> Decimal | None:
    return None if v is None else Decimal(v)


@pytest.fixture
def db() -> Engine:
    engine = sqlite_engine([*TABLES, "acc.voucher_template", "acc.voucher_template_line"])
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
        banks = BankService(s, actor)
        banks.create(BankAccountCreate(company_id=TREAD, account_type="Current", bank_name="SBI", branch_id=HO,
                                       account_number="30012345678", ifsc="SBIN0001234"))  # fmt: skip
        banks.create(BankAccountCreate(company_id=TREAD, account_type="Cash", bank_name="Cash", branch_id=HO))
    return engine


def rent(o: dict[str, Any], **body: Any) -> dict[str, Any]:
    return {
        "companyId": TREAD,
        "name": "Angul site rent",
        "voucherType": "Payment",
        "bankAccountId": o["bank"],
        "partyName": "Odisha Rentals",
        "paymentMode": "NEFT",
        "tdsPct": "10",
        "narration": "Rent for {month}",
        "lines": [
            {"glAccountId": o["ledgers"]["6020"], "amount": "25000", "gstPct": "18", "costCentreId": 70},
            {"glAccountId": o["ledgers"]["6100"], "narration": "bank charges, typed each time"},
        ],
    } | body


def test_payment_template_saved_listed_and_read(client: TestClient) -> None:
    o = options(client)
    r = client.post(T_URL, json=rent(o))
    assert r.status_code == 201, r.text
    t = r.json()
    assert (t["voucherType"], d(t["tdsPct"]), t["narration"]) == ("Payment", 10, "Rent for {month}")
    assert [(x["accountCode"], d(x["amount"]), x["problem"]) for x in t["lines"]] == [
        ("6020", 25000, None),
        ("6100", None, None),
    ]
    listed = client.get(T_URL, params={"companyId": TREAD}).json()
    assert [(x["name"], x["lineCount"], d(x["fixedAmount"]), x["problems"]) for x in listed] == [
        ("Angul site rent", 2, 25000, 0)
    ]
    assert listed[0]["account"].startswith("SBI")
    assert client.get(f"{T_URL}/{t['id']}").json()["name"] == "Angul site rent"
    assert client.post(T_URL, json=rent(o)).status_code == 409  # same name


def test_bad_templates_are_refused(client: TestClient) -> None:
    o = options(client)
    led = o["ledgers"]
    debtors = client.get(f"{URL}/journal-voucher-options", params={"companyId": TREAD}).json()
    by = {x["accountCode"]: x["id"] for x in debtors["ledgers"]}
    bad = [
        rent(o, lines=[{"glAccountId": by["1310"], "amount": "10"}]),  # debtors on a payment
        rent(o, lines=[]),  # no lines
        rent(o, voucherType="Receipt"),  # TDS on a receipt
        rent(o, bankAccountId=None),  # no account
        rent(o, voucherType="Contra", lines=[], tdsPct="0"),  # contra without the other account
        {  # journal that does not balance with every amount filled in
            "companyId": TREAD,
            "name": "Bad accrual",
            "voucherType": "Journal",
            "narration": "x",
            "lines": [
                {"glAccountId": led["6020"], "entrySide": "Dr", "amount": "100"},
                {"glAccountId": by["2310"], "entrySide": "Cr", "amount": "90"},
            ],
        },
        {  # journal line without a side
            "companyId": TREAD,
            "name": "No side",
            "voucherType": "Journal",
            "lines": [{"glAccountId": led["6020"], "amount": "100"}, {"glAccountId": by["2310"], "entrySide": "Cr"}],
        },
    ]
    for body in bad:
        r = client.post(T_URL, json=body)
        assert r.status_code == 400, (body["name"], body.get("voucherType"), r.text)


def test_journal_and_contra_templates(client: TestClient) -> None:
    o = options(client)
    by = {
        x["accountCode"]: x["id"]
        for x in client.get(f"{URL}/journal-voucher-options", params={"companyId": TREAD}).json()["ledgers"]
    }
    journal = {
        "companyId": TREAD,
        "name": "Month-end rent accrual",
        "voucherType": "Journal",
        "reverseNextMonth": True,
        "narration": "Rent provision {month}",
        "lines": [
            {"glAccountId": by["6020"], "entrySide": "Dr"},  # amount typed each time
            {"glAccountId": by["2310"], "entrySide": "Cr"},
            {"glAccountId": by["1310"], "entrySide": "Cr", "amount": "5"},  # customer picked when used
        ],
    }
    r = client.post(T_URL, json=journal)
    assert r.status_code == 201, r.text
    assert r.json()["reverseNextMonth"] is True and r.json()["lines"][2]["customerId"] is None
    contra = {
        "companyId": TREAD,
        "name": "Cash to bank",
        "voucherType": "Contra",
        "bankAccountId": o["cash"],
        "toBankAccountId": o["bank"],
        "amount": "20000",
    }
    r = client.post(T_URL, json=contra)
    assert r.status_code == 201, r.text
    listed = {x["name"]: x for x in client.get(T_URL, params={"companyId": TREAD}).json()}
    assert d(listed["Cash to bank"]["fixedAmount"]) == 20000
    assert listed["Month-end rent accrual"]["fixedAmount"] is None  # only a Cr amount is fixed


def test_update_needs_row_version_and_delete(client: TestClient) -> None:
    o = options(client)
    t = client.post(T_URL, json=rent(o)).json()
    body = {k: v for k, v in rent(o, name="Angul rent").items() if k != "companyId"}
    assert client.put(f"{T_URL}/{t['id']}", json=body).status_code == 428
    assert client.put(f"{T_URL}/{t['id']}", json=body, headers={"If-Match": "AAAAAAAAAAA="}).status_code == 409
    r = client.put(
        f"{T_URL}/{t['id']}", json=body | {"lines": body["lines"][:1]}, headers={"If-Match": t["rowVersion"]}
    )
    assert r.status_code == 200, r.text
    changed = r.json()
    assert changed["name"] == "Angul rent" and len(changed["lines"]) == 1
    assert client.delete(f"{T_URL}/{t['id']}", headers={"If-Match": changed["rowVersion"]}).status_code == 204
    assert client.get(f"{T_URL}/{t['id']}").status_code == 404
    assert client.get(T_URL, params={"companyId": TREAD}).json() == []
    assert client.post(T_URL, json=rent(o)).status_code == 201  # the name is free again


def test_save_voucher_as_template(client: TestClient) -> None:
    o = options(client)
    paid = client.post(
        f"{URL}/vouchers",
        json={
            "companyId": TREAD,
            "voucherType": "Payment",
            "voucherDate": "2026-05-10",
            "bankAccountId": o["bank"],
            "partyName": "Odisha Rentals",
            "lines": [{"glAccountId": o["ledgers"]["6020"], "amount": "10000.00", "gstPct": "18"}],
            "tdsAmount": "1000.00",
            "narration": "May rent",
        },
    ).json()
    r = client.post(f"{URL}/vouchers/{paid['id']}/save-as-template", json={"name": "Rent"})
    assert r.status_code == 200, r.text
    t = r.json()
    line = t["lines"][0]
    assert (d(t["tdsPct"]), t["partyName"], d(line["amount"]), d(line["gstPct"])) == (10, "Odisha Rentals", 10000, 18)
    by = {
        x["accountCode"]: x["id"]
        for x in client.get(f"{URL}/journal-voucher-options", params={"companyId": TREAD}).json()["ledgers"]
    }
    j = client.post(
        f"{URL}/journal-vouchers",
        json={
            "companyId": TREAD,
            "voucherDate": "2026-05-31",
            "narration": "May accrual",
            "reverseOn": "2026-06-01",
            "lines": [
                {"glAccountId": by["6020"], "debit": "700"},
                {"glAccountId": by["2110"], "credit": "700", "supplierId": SUPPLIER},
            ],
        },
    ).json()
    r = client.post(f"{URL}/vouchers/{j['id']}/save-as-template", json={"name": "Accrual"})
    assert r.status_code == 200, r.text
    t = r.json()
    assert t["voucherType"] == "Journal" and t["reverseNextMonth"] is True
    assert [(x["entrySide"], d(x["amount"]), x["party"]) for x in t["lines"]] == [
        ("Dr", 700, None),
        ("Cr", 700, "Tata Hitachi"),
    ]
    assert client.post(f"{URL}/vouchers/999/save-as-template", json={"name": "Xy"}).status_code == 404


def test_inactive_ledger_is_flagged_and_rights(api_client: tuple[TestClient, Any], db: Engine) -> None:
    client, api = api_client
    o = options(client)
    t = client.post(T_URL, json=rent(o)).json()
    with Session(db) as s:
        s.execute(update(GlAccount).where(GlAccount.id == o["ledgers"]["6100"]).values(is_active=False))
        s.commit()
    detail = client.get(f"{T_URL}/{t['id']}").json()
    assert detail["lines"][0]["problem"] is None and "inactive" in detail["lines"][1]["problem"]
    assert client.get(T_URL, params={"companyId": TREAD}).json()[0]["problems"] == 1
    sign_in(api, permissions=frozenset({"acc.report.view"}))
    assert client.get(T_URL, params={"companyId": TREAD}).status_code == 200
    assert client.post(T_URL, json=rent(o, name="Other")).status_code == 403
    assert client.get(T_URL, params={"companyId": OTHER}).json() == []  # head office user: no templates there
