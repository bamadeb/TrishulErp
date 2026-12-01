"""Step 1.3 of the accounting module: chart of accounts (groups, ledgers, the standard template)."""

import importlib.util
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from trishul_api.auth import get_current_user, get_db
from trishul_api.config import Settings
from trishul_api.db import set_audit_context
from trishul_api.db.models import ACCOUNT_ROLES
from trishul_api.main import create_app
from trishul_api.modules.acc import coa_template

from .conftest import make_user
from .sqlite_db import insert_row, sqlite_engine

MIGRATION = Path(__file__).parents[1] / "migrations" / "versions" / "20261201_0059_acc_foundations.py"
TABLES = [
    "core.company",
    "core.branch",
    "core.currency",
    "core.employee",
    "core.app_user",
    "core.audit_log",
    "acc.account_class",
    "acc.account_group",
    "acc.gl_account",
    "acc.company_account",
    "acc.tax_account",
    "acc.bank_account",
]
TREAD, OTHER = 1, 2
ACTOR_ID = 5
URL = "/api/v1/acc"
EVERYTHING = frozenset({"acc.report.view", "acc.coa.manage"})


def _seed_standard_chart(engine: Engine) -> None:
    spec = importlib.util.spec_from_file_location("acc_foundations", MIGRATION)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    class_ids = {}
    for i, (code, name, class_type) in enumerate(module._CLASSES, start=1):
        insert_row(engine, "acc.account_class", id=i, code=code, name=name, class_type=class_type)
        class_ids[code] = i
    group_ids: dict[str, int] = {}
    for i, (code, name, class_code, parent, sort) in enumerate(module._GROUPS, start=1):
        insert_row(
            engine,
            "acc.account_group",
            id=i,
            code=code,
            name=name,
            account_class_id=class_ids[class_code],
            parent_group_id=group_ids.get(parent) if parent else None,
            sort_order=sort,
        )
        group_ids[code] = i


@pytest.fixture
def db() -> Engine:
    engine = sqlite_engine(TABLES)
    insert_row(engine, "core.company", id=TREAD, code="TREAD", legal_name="Trishul Tread Pvt Ltd")
    insert_row(engine, "core.company", id=OTHER, code="KASHI", legal_name="Kashi Sales")
    insert_row(engine, "core.branch", id=10, company_id=TREAD, code="HO", name="Head office")
    insert_row(engine, "core.currency", id=1, code="INR", name="Indian Rupee")
    insert_row(engine, "core.app_user", id=ACTOR_ID, username="asha@trishul.co", cognito_sub="x")
    _seed_standard_chart(engine)
    return engine


def sign_in(api: Any, **user: Any) -> None:
    actor = make_user(**({"id": ACTOR_ID, "permissions": EVERYTHING, "branch_ids": None} | user))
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


def groups(client: TestClient, company: int = TREAD) -> dict[str, dict[str, Any]]:
    return {g["code"]: g for g in client.get(f"{URL}/account-groups", params={"companyId": company}).json()}


def ledgers(client: TestClient, company: int = TREAD, **params: Any) -> dict[str, dict[str, Any]]:
    found = client.get(f"{URL}/ledgers", params={"companyId": company} | params)
    assert found.status_code == 200, found.text
    return {x["accountCode"]: x for x in found.json()}


def test_template_is_consistent() -> None:
    codes = [t.code for t in coa_template.LEDGERS]
    assert len(codes) == len(set(codes))
    roles = [t.role for t in coa_template.LEDGERS if t.role]
    assert sorted(roles) == sorted(ACCOUNT_ROLES), "every posting role gets exactly one template ledger"
    assert set(coa_template.TAX_LEDGERS.values()) <= set(codes)


def test_template_creates_the_chart_and_fills_roles_once(client: TestClient) -> None:
    first = client.post(f"{URL}/companies/{TREAD}/chart-from-template")
    assert first.status_code == 200, first.text
    assert first.json() == {
        "ledgersCreated": len(coa_template.LEDGERS),
        "ledgersExisting": 0,
        "rolesFilled": len(ACCOUNT_ROLES),
        "taxLedgersFilled": len(coa_template.TAX_LEDGERS),
    }
    chart = ledgers(client)
    assert chart["1310"]["accountName"] == "Trade Debtors"
    assert chart["1310"]["isControlAccount"] and not chart["1310"]["allowManualEntry"]
    assert chart["1310"]["roles"] == ["Debtors"]
    assert chart["2230"]["roles"] == ["Output IGST"]
    assert chart["2510"]["roles"] == ["GRNI"]
    assert chart["1310"]["groupName"] == "Sundry Debtors" and chart["1310"]["classType"] == "Asset"
    assert groups(client)["SDEBT"]["ledgerCount"] == 1

    again = client.post(f"{URL}/companies/{TREAD}/chart-from-template").json()
    assert again["ledgersCreated"] == 0 and again["rolesFilled"] == 0 and again["taxLedgersFilled"] == 0
    # Another company's chart is separate.
    assert ledgers(client, OTHER) == {}


def test_add_and_edit_a_ledger(client: TestClient) -> None:
    indexp = groups(client)["INDEXP"]["id"]
    created = client.post(
        f"{URL}/ledgers",
        json={
            "companyId": TREAD,
            "accountCode": "6310",
            "accountName": "Security Charges",
            "accountGroupId": indexp,
            "accountType": "Expense",
        },
    )
    assert created.status_code == 201, created.text
    ledger = created.json()
    assert (ledger["accountCode"], ledger["classType"], ledger["allowManualEntry"]) == ("6310", "Expense", True)

    dup = client.post(
        f"{URL}/ledgers",
        json={
            "companyId": TREAD,
            "accountCode": "6310",
            "accountName": "Again",
            "accountGroupId": indexp,
            "accountType": "Expense",
        },
    )
    assert dup.status_code == 409

    changed = client.patch(
        f"{URL}/ledgers/{ledger['id']}",
        json={"accountName": "Security & Housekeeping"},
        headers={"If-Match": f'"{ledger["rowVersion"]}"'},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["accountName"] == "Security & Housekeeping"
    # A stale If-Match is refused by the ORM's row_version check on SQL Server (SQLite has no rowversion).


def test_ledger_type_must_suit_its_group(client: TestClient) -> None:
    sales = groups(client)["SALES"]["id"]
    wrong = client.post(
        f"{URL}/ledgers",
        json={
            "companyId": TREAD,
            "accountCode": "X1",
            "accountName": "Bank in sales",
            "accountGroupId": sales,
            "accountType": "Bank",
        },
    )
    assert wrong.status_code == 400
    assert "accountType" in wrong.json()["errors"]


def test_company_groups_sit_under_standard_ones(client: TestClient) -> None:
    std = groups(client)
    made = client.post(
        f"{URL}/account-groups",
        json={"companyId": TREAD, "code": "brcash", "name": "Branch Cash", "parentGroupId": std["CASH"]["id"]},
    )
    assert made.status_code == 201, made.text
    group = made.json()
    assert (group["code"], group["classType"], group["companyId"]) == ("BRCASH", "Asset", TREAD)
    assert "BRCASH" not in groups(client, OTHER)
    assert (
        client.patch(
            f"{URL}/account-groups/{group['id']}",
            json={"name": "Branch Cash Boxes"},
            headers={"If-Match": f'"{group["rowVersion"]}"'},
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"{URL}/account-groups/{std['CASH']['id']}",
            json={"name": "Cash"},
            headers={"If-Match": f'"{std["CASH"]["rowVersion"]}"'},
        ).status_code
        == 409
    )
    clash = client.post(
        f"{URL}/account-groups",
        json={"companyId": TREAD, "code": "CASH", "name": "Cash again", "parentGroupId": std["CASH"]["id"]},
    )
    assert clash.status_code == 409


def test_a_ledger_in_use_cannot_be_deactivated(client: TestClient) -> None:
    client.post(f"{URL}/companies/{TREAD}/chart-from-template")
    chart = ledgers(client)
    blocked = client.post(f"{URL}/ledgers/{chart['1310']['id']}/deactivate")
    assert blocked.status_code == 409
    assert "Debtors" in blocked.json()["detail"]

    off = client.post(f"{URL}/ledgers/{chart['6900']['id']}/deactivate")
    assert off.status_code == 200 and off.json()["isActive"] is False
    assert "6900" not in ledgers(client)
    assert "6900" in ledgers(client, status="inactive")
    assert client.post(f"{URL}/ledgers/{chart['6900']['id']}/activate").json()["isActive"] is True


def test_viewers_cannot_change_the_chart(api_client: tuple[TestClient, Any]) -> None:
    client, api = api_client
    sign_in(api, permissions=frozenset({"acc.report.view"}))
    assert client.get(f"{URL}/ledgers", params={"companyId": TREAD}).status_code == 200
    assert client.post(f"{URL}/companies/{TREAD}/chart-from-template").status_code == 403
    sign_in(api, branch_ids=frozenset({10}))
    assert client.get(f"{URL}/ledgers", params={"companyId": OTHER}).status_code == 404
