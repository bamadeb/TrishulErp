"""Step 1.5 of the accounting module: posting set-up (roles, GST ledgers, item categories) and cost centres."""

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from trishul_api.auth import get_current_user, get_db
from trishul_api.config import Settings
from trishul_api.db import set_audit_context
from trishul_api.main import create_app
from trishul_api.modules.acc import coa_template
from trishul_api.modules.acc.setup_rules import REQUIRED_TAX, ROLE_RULES, TAX_DIRECTION_CLASSES

from .conftest import make_user
from .sqlite_db import insert_row, sqlite_engine
from .test_acc_chart import _seed_standard_chart

TABLES = [
    "core.company",
    "core.branch",
    "core.principal",
    "core.item_category",
    "core.app_user",
    "core.audit_log",
    "acc.account_class",
    "acc.account_group",
    "acc.gl_account",
    "acc.company_account",
    "acc.tax_account",
    "acc.item_category_account",
    "acc.cost_centre",
]
TREAD, OTHER = 1, 2
PARTS = 7
ACTOR_ID = 5
URL = "/api/v1/acc"


@pytest.fixture
def db() -> Engine:
    engine = sqlite_engine(TABLES)
    insert_row(engine, "core.company", id=TREAD, code="TREAD", legal_name="Trishul Tread Pvt Ltd")
    insert_row(engine, "core.company", id=OTHER, code="KASHI", legal_name="Kashi Sales")
    for branch_id, code, name, kind in (
        (10, "HO", "Head office", "Head office"),
        (11, "ANGUL", "Angul", "Branch"),
        (12, "BBSR", "Bhubaneswar WH", "Warehouse"),
    ):
        insert_row(engine, "core.branch", id=branch_id, company_id=TREAD, code=code, name=name, branch_type=kind)
    insert_row(engine, "core.principal", id=1, code="TATA_HITACHI", name="Tata Hitachi")
    insert_row(engine, "core.item_category", id=PARTS, code="PARTS", name="Spare parts", item_nature="Goods")
    insert_row(engine, "core.app_user", id=ACTOR_ID, username="asha@trishul.co", cognito_sub="x")
    _seed_standard_chart(engine)
    return engine


def sign_in(api: Any, **user: Any) -> None:
    permissions = frozenset({"acc.report.view", "acc.setup.manage", "acc.coa.manage"})
    actor = make_user(**({"id": ACTOR_ID, "permissions": permissions, "branch_ids": None} | user))
    api.dependency_overrides[get_current_user] = lambda: actor


@pytest.fixture
def api_client(settings: Settings, db: Engine) -> Iterator[tuple[TestClient, Any]]:
    app = create_app(settings, engine=db)
    api = app.state.api_v1

    def session() -> Iterator[Session]:
        with Session(db, expire_on_commit=False) as s:
            set_audit_context(s, user_id=ACTOR_ID, source="Web", ip_address="127.0.0.1")
            yield s

    api.dependency_overrides[get_db] = session
    sign_in(api)
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client, api


@pytest.fixture
def client(api_client: tuple[TestClient, Any]) -> TestClient:
    return api_client[0]


def chart(client: TestClient) -> dict[str, int]:
    client.post(f"{URL}/companies/{TREAD}/chart-from-template")
    return {x["accountCode"]: x["id"] for x in client.get(f"{URL}/ledgers", params={"companyId": TREAD}).json()}


def setup(client: TestClient) -> dict[str, Any]:
    found = client.get(f"{URL}/posting-setup", params={"companyId": TREAD})
    assert found.status_code == 200, found.text
    return found.json()


def test_template_ledgers_fit_their_roles() -> None:
    """The chart template must satisfy the same rules a person's choice is checked against."""
    classes = {
        "CAP": "Equity", "RES": "Equity", "SECLN": "Liability", "UNSLN": "Liability", "BANKOD": "Liability",
        "SCRED": "Liability", "DUTIES": "Liability", "PROV": "Liability", "CUSTADV": "Liability", "CURLIA": "Liability",
        "SUSP": "Liability", "FIXED": "Asset", "INVEST": "Asset", "STOCK": "Asset", "SDEBT": "Asset", "CASH": "Asset",
        "LOANADV": "Asset", "DEPOSIT": "Asset", "TAXCR": "Asset", "SALES": "Income", "DIRINC": "Income",
        "INDINC": "Income", "PURCH": "Expense", "DIREXP": "Expense", "INDEXP": "Expense",
    }  # fmt: skip
    by_code = {t.code: t for t in coa_template.LEDGERS}
    for t in coa_template.LEDGERS:
        if t.role:
            rule = ROLE_RULES[t.role]
            assert classes[t.group] in rule.classes, t
            assert rule.account_type in (None, t.account_type), t
    for (_component, direction), code in coa_template.TAX_LEDGERS.items():
        assert classes[by_code[code].group] in TAX_DIRECTION_CLASSES[direction], code
    assert {key for key in coa_template.TAX_LEDGERS} >= REQUIRED_TAX


def test_empty_company_lists_what_is_missing(client: TestClient) -> None:
    empty = setup(client)
    assert len(empty["roles"]) == 20 and all(r["ledger"] is None for r in empty["roles"])
    assert "Debtors ledger" in empty["missing"] and "Output IGST ledger" in empty["missing"]
    assert "Output Cess ledger" not in empty["missing"]  # Cess only when used
    debtors = next(r for r in empty["roles"] if r["role"] == "DEBTORS")
    assert (debtors["allowedClasses"], debtors["requiredType"]) == (["Asset"], "Receivable")
    assert [c["name"] for c in empty["categories"]] == ["Spare parts"]


def test_template_fills_everything(client: TestClient) -> None:
    ledgers = chart(client)
    filled = setup(client)
    assert filled["missing"] == []
    debtors = next(r for r in filled["roles"] if r["role"] == "DEBTORS")
    assert debtors["ledger"] == {"id": ledgers["1310"], "accountCode": "1310", "accountName": "Trade Debtors"}


def test_change_a_role_only_to_a_fitting_ledger(client: TestClient) -> None:
    ledgers = chart(client)
    moved = client.post(
        f"{URL}/companies/{TREAD}/set-posting-ledger", json={"role": "SALES", "glAccountId": ledgers["4030"]}
    )
    assert moved.status_code == 200, moved.text
    assert next(r for r in moved.json()["roles"] if r["role"] == "SALES")["ledger"]["accountCode"] == "4030"

    expense_as_sales = client.post(
        f"{URL}/companies/{TREAD}/set-posting-ledger", json={"role": "SALES", "glAccountId": ledgers["6020"]}
    )
    assert expense_as_sales.status_code == 400 and "income" in expense_as_sales.json()["detail"]
    advances_as_debtors = client.post(
        f"{URL}/companies/{TREAD}/set-posting-ledger", json={"role": "DEBTORS", "glAccountId": ledgers["1610"]}
    )
    assert advances_as_debtors.status_code == 400 and "Receivable" in advances_as_debtors.json()["detail"]


def test_gst_ledgers(client: TestClient) -> None:
    ledgers = chart(client)
    wrong_side = client.post(
        f"{URL}/companies/{TREAD}/set-tax-ledger",
        json={"taxComponent": "IGST", "direction": "Output", "glAccountId": ledgers["1830"]},
    )
    assert wrong_side.status_code == 400  # input credit (asset) can't be the output tax ledger
    cleared = client.post(
        f"{URL}/companies/{TREAD}/set-tax-ledger", json={"taxComponent": "Cess", "direction": "Output"}
    )
    assert cleared.status_code == 200
    cess = next(t for t in cleared.json()["taxLedgers"] if (t["taxComponent"], t["direction"]) == ("Cess", "Output"))
    assert cess["ledger"] is None and cleared.json()["missing"] == []
    must_keep = client.post(
        f"{URL}/companies/{TREAD}/set-tax-ledger", json={"taxComponent": "CGST", "direction": "Input"}
    )
    assert must_keep.status_code == 400


def test_item_category_ledgers(client: TestClient) -> None:
    ledgers = chart(client)
    saved = client.post(
        f"{URL}/companies/{TREAD}/set-category-ledgers",
        json={"itemCategoryId": PARTS, "salesGlAccountId": ledgers["4030"], "stockGlAccountId": ledgers["1210"]},
    )
    assert saved.status_code == 200, saved.text
    parts = saved.json()["categories"][0]
    assert (parts["sales"]["accountCode"], parts["stock"]["accountCode"], parts["cogs"]) == ("4030", "1210", None)
    bad = client.post(
        f"{URL}/companies/{TREAD}/set-category-ledgers",
        json={"itemCategoryId": PARTS, "stockGlAccountId": ledgers["1220"], "cogsGlAccountId": ledgers["4010"]},
    )
    assert bad.status_code == 400  # sales ledger as cost of goods sold


def test_cost_centres(client: TestClient) -> None:
    made = client.post(f"{URL}/companies/{TREAD}/cost-centres-from-branches")
    assert made.json() == {"created": 3, "existing": 0}
    assert client.post(f"{URL}/companies/{TREAD}/cost-centres-from-branches").json() == {"created": 0, "existing": 3}
    centres = {c["code"]: c for c in client.get(f"{URL}/cost-centres", params={"companyId": TREAD}).json()}
    assert (centres["HO"]["costCentreType"], centres["BBSR"]["costCentreType"]) == ("Admin", "Warehouse")
    assert centres["ANGUL"]["branchName"] == "Angul"

    parts = client.post(
        f"{URL}/cost-centres",
        json={
            "companyId": TREAD,
            "code": "parts-th",
            "name": "Parts · Tata Hitachi",
            "costCentreType": "Parts",
            "principalId": 1,
        },
    )
    assert parts.status_code == 201, parts.text
    assert (parts.json()["code"], parts.json()["principalName"]) == ("PARTS-TH", "Tata Hitachi")
    assert (
        client.post(
            f"{URL}/cost-centres",
            json={"companyId": TREAD, "code": "HO", "name": "Again", "costCentreType": "Admin"},
        ).status_code
        == 409
    )
    renamed = client.patch(
        f"{URL}/cost-centres/{parts.json()['id']}",
        json={"name": "Parts TH"},
        headers={"If-Match": f'"{parts.json()["rowVersion"]}"'},
    )
    assert renamed.status_code == 200 and renamed.json()["name"] == "Parts TH"
    off = client.post(f"{URL}/cost-centres/{centres['HO']['id']}/deactivate").json()
    assert off["isActive"] is False
    assert "HO" not in {c["code"] for c in client.get(f"{URL}/cost-centres", params={"companyId": TREAD}).json()}


def test_viewers_cannot_change_setup(api_client: tuple[TestClient, Any]) -> None:
    client, api = api_client
    ledgers = chart(client)
    sign_in(api, permissions=frozenset({"acc.report.view"}))
    assert setup(client)["missing"] == []
    assert (
        client.post(
            f"{URL}/companies/{TREAD}/set-posting-ledger", json={"role": "SALES", "glAccountId": ledgers["4030"]}
        ).status_code
        == 403
    )
    assert client.post(f"{URL}/companies/{TREAD}/cost-centres-from-branches").status_code == 403
