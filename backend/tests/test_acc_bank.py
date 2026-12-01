"""Step 1.6 of the accounting module: bank and cash accounts with their own ledgers."""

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

from .conftest import make_user
from .sqlite_db import insert_row, sqlite_engine
from .test_acc_chart import _seed_standard_chart

TABLES = [
    "core.company",
    "core.branch",
    "core.currency",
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
HO, ANGUL = 10, 11
ACTOR_ID = 5
URL = "/api/v1/acc"
SETUP = frozenset({"acc.report.view", "acc.setup.manage", "acc.coa.manage"})


@pytest.fixture
def db() -> Engine:
    engine = sqlite_engine(TABLES)
    insert_row(engine, "core.company", id=TREAD, code="TREAD", legal_name="Trishul Tread Pvt Ltd")
    insert_row(engine, "core.company", id=OTHER, code="KASHI", legal_name="Kashi Sales")
    insert_row(engine, "core.branch", id=HO, company_id=TREAD, code="HO", name="Head office", branch_type="Head office")
    insert_row(engine, "core.branch", id=ANGUL, company_id=TREAD, code="ANGUL", name="Angul", branch_type="Branch")
    insert_row(engine, "core.currency", id=1, code="INR", name="Indian Rupee")
    insert_row(engine, "core.app_user", id=ACTOR_ID, username="asha@trishul.co", cognito_sub="x")
    _seed_standard_chart(engine)
    return engine


def sign_in(api: Any, **user: Any) -> None:
    actor = make_user(**({"id": ACTOR_ID, "permissions": SETUP, "branch_ids": None} | user))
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


def add(client: TestClient, **body: Any) -> Any:
    base = {
        "companyId": TREAD,
        "accountType": "Current",
        "bankName": "State Bank of India",
        "accountNumber": "30012345678",
        "ifsc": "sbin0001234",
        "branchId": HO,
    }
    return client.post(f"{URL}/bank-accounts", json=base | body)


def ledgers(client: TestClient) -> dict[str, dict[str, Any]]:
    return {x["accountCode"]: x for x in client.get(f"{URL}/ledgers", params={"companyId": TREAD}).json()}


def test_a_bank_account_gets_its_own_ledger(client: TestClient) -> None:
    made = add(client)
    assert made.status_code == 201, made.text
    account = made.json()
    assert (account["ledgerCode"], account["ledgerName"]) == ("1510", "State Bank of India Current A/c ••••5678")
    assert account["accountNumberMasked"] == "••••5678" and account["accountNumber"] == "30012345678"
    assert (account["ifsc"], account["currencyCode"], account["branchName"]) == ("SBIN0001234", "INR", "Head office")
    assert ledgers(client)["1510"]["groupName"] == "Bank Accounts"

    listed = client.get(f"{URL}/bank-accounts", params={"companyId": TREAD}).json()
    assert listed[0]["accountNumber"] is None and listed[0]["accountNumberMasked"] == "••••5678"

    second = add(client, bankName="HDFC Bank", accountNumber="50100099887766", ifsc="HDFC0000123")
    assert second.json()["ledgerCode"] == "1511"
    overdraft = add(client, bankName="SBI", accountType="Cash credit", accountNumber="CC77001234", ifsc=None)
    assert overdraft.status_code == 201, overdraft.text
    assert overdraft.json()["ledgerCode"] == "2031"
    assert ledgers(client)["2031"]["classType"] == "Liability"


def test_bank_needs_a_number_and_valid_ifsc(client: TestClient) -> None:
    assert add(client, accountNumber=None).status_code == 400
    assert add(client, ifsc="SBIN1234567").status_code == 422  # fifth character must be 0


def test_cash_accounts_for_every_branch(client: TestClient) -> None:
    made = client.post(f"{URL}/companies/{TREAD}/branch-cash-accounts")
    assert made.json() == {"created": 2, "existing": 0}
    assert client.post(f"{URL}/companies/{TREAD}/branch-cash-accounts").json() == {"created": 0, "existing": 2}
    cash = {a["branchName"]: a for a in client.get(f"{URL}/bank-accounts", params={"companyId": TREAD}).json()}
    assert cash["Angul"]["ledgerName"] == "Cash - Angul" and cash["Angul"]["accountType"] == "Cash"
    assert ledgers(client)[cash["Angul"]["ledgerCode"]]["groupName"] == "Cash-in-Hand"


def test_use_an_existing_ledger_once(client: TestClient) -> None:
    client.post(f"{URL}/companies/{TREAD}/chart-from-template")
    cash_in_hand = ledgers(client)["1410"]["id"]
    made = add(client, accountType="Cash", bankName="Cash", accountNumber=None, ifsc=None, glAccountId=cash_in_hand)
    assert made.status_code == 201, made.text
    assert made.json()["ledgerCode"] == "1410"
    again = add(client, accountType="Cash", bankName="Cash", accountNumber=None, ifsc=None, glAccountId=cash_in_hand)
    assert again.status_code == 409
    wrong_type = add(client, glAccountId=ledgers(client)["6020"]["id"])
    assert wrong_type.status_code == 400


def test_edit_and_deactivate(client: TestClient) -> None:
    account = add(client).json()
    changed = client.patch(
        f"{URL}/bank-accounts/{account['id']}",
        json={"bankBranch": "Angul Main", "branchId": ANGUL},
        headers={"If-Match": f'"{account["rowVersion"]}"'},
    )
    assert changed.status_code == 200, changed.text
    assert (changed.json()["bankBranch"], changed.json()["branchName"]) == ("Angul Main", "Angul")
    off = client.post(f"{URL}/bank-accounts/{account['id']}/deactivate").json()
    assert off["isActive"] is False
    assert client.get(f"{URL}/bank-accounts", params={"companyId": TREAD}).json() == []
    # The ledger stays, and can't be deactivated while the account points at it.
    assert ledgers(client)["1510"]["isActive"] is True
    assert client.post(f"{URL}/ledgers/{account['glAccountId']}/deactivate").status_code == 409


def test_viewers_see_masked_numbers_only(api_client: tuple[TestClient, Any]) -> None:
    client, api = api_client
    account = add(client).json()
    sign_in(api, permissions=frozenset({"acc.report.view"}))
    one = client.get(f"{URL}/bank-accounts/{account['id']}").json()
    assert one["accountNumber"] is None and one["accountNumberMasked"] == "••••5678"
    assert add(client).status_code == 403
