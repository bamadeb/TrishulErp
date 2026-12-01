"""Step 1.2 of the accounting module: financial years and their monthly periods."""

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
from trishul_api.modules.acc.fiscal_service import year_code

from .conftest import make_user
from .sqlite_db import insert_row, sqlite_engine

TABLES = [
    "core.company",
    "core.branch",
    "core.employee",
    "core.app_user",
    "core.audit_log",
    "acc.fiscal_year",
    "acc.accounting_period",
]
TREAD, OTHER, NO_BRANCH = 1, 2, 3  # companies
TREAD_BRANCH, OTHER_BRANCH = 10, 20
ACTOR_ID = 5
URL = "/api/v1/acc"
EVERYTHING = frozenset({"acc.report.view", "acc.setup.manage", "acc.period.lock"})


@pytest.fixture
def db() -> Engine:
    engine = sqlite_engine(TABLES)
    insert_row(engine, "core.company", id=TREAD, code="TREAD", legal_name="Trishul Tread Pvt Ltd")
    insert_row(engine, "core.company", id=OTHER, code="KASHI", legal_name="Kashi Sales")
    insert_row(engine, "core.company", id=NO_BRANCH, code="HAM", legal_name="Hammelmann India")
    insert_row(engine, "core.branch", id=TREAD_BRANCH, company_id=TREAD, code="HO", name="Head office")
    insert_row(engine, "core.branch", id=OTHER_BRANCH, company_id=OTHER, code="KS", name="Kashi")
    insert_row(engine, "core.employee", id=1, employee_code="E1", first_name="Asha", last_name="Rao")
    insert_row(engine, "core.app_user", id=ACTOR_ID, username="asha@trishul.co", employee_id=1, cognito_sub="x")
    return engine


@pytest.fixture
def api_client(settings: Settings, db: Engine) -> Iterator[tuple[TestClient, Any]]:
    """One app for the whole test (closing a client shuts the app down and drops the in-memory database)."""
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


def sign_in(api: Any, **user: Any) -> None:
    actor = make_user(**({"id": ACTOR_ID, "permissions": EVERYTHING, "branch_ids": None} | user))
    api.dependency_overrides[get_current_user] = lambda: actor


@pytest.fixture
def client(api_client: tuple[TestClient, Any]) -> TestClient:
    return api_client[0]


def test_year_codes() -> None:
    from datetime import date

    assert year_code(date(2026, 4, 1)) == "FY2026-27"
    assert year_code(date(2026, 1, 1)) == "FY2026"
    assert year_code(date(2099, 4, 1)) == "FY2099-00"


def test_create_a_year_with_its_twelve_months(client: TestClient) -> None:
    created = client.post(f"{URL}/fiscal-years", json={"companyId": TREAD, "startYear": 2026})
    assert created.status_code == 201, created.text
    year = created.json()
    assert (year["code"], year["startDate"], year["endDate"]) == ("FY2026-27", "2026-04-01", "2027-03-31")
    months = [p["periodMonth"] for p in year["periods"]]
    assert months[0] == "2026-04-01" and months[-1] == "2027-03-01" and len(months) == 12
    assert year["lockedMonths"] == 0 and year["monthCount"] == 12

    listed = client.get(f"{URL}/fiscal-years", params={"companyId": TREAD}).json()
    assert [(y["code"], y["companyCode"], y["monthCount"]) for y in listed] == [("FY2026-27", "TREAD", 12)]


def test_years_cannot_overlap(client: TestClient) -> None:
    assert client.post(f"{URL}/fiscal-years", json={"companyId": TREAD, "startYear": 2026}).status_code == 201
    again = client.post(f"{URL}/fiscal-years", json={"companyId": TREAD, "startYear": 2026})
    assert again.status_code == 409
    assert "FY2026-27" in again.json()["detail"]
    # Another company may have the same year; the next year of the same company is fine.
    assert client.post(f"{URL}/fiscal-years", json={"companyId": OTHER, "startYear": 2026}).status_code == 201
    assert client.post(f"{URL}/fiscal-years", json={"companyId": TREAD, "startYear": 2027}).status_code == 201
    codes = [y["code"] for y in client.get(f"{URL}/fiscal-years", params={"companyId": TREAD}).json()]
    assert codes == ["FY2027-28", "FY2026-27"]


def test_lock_and_unlock_a_month_records_who(client: TestClient) -> None:
    year = client.post(f"{URL}/fiscal-years", json={"companyId": TREAD, "startYear": 2026}).json()
    april = year["periods"][0]["id"]
    locked = client.post(f"{URL}/fiscal-years/{year['id']}/periods/{april}/lock")
    assert locked.status_code == 200, locked.text
    first = locked.json()["periods"][0]
    assert first["isLocked"] and first["lockedBy"] == "Asha Rao" and first["lockedAt"]
    assert locked.json()["lockedMonths"] == 1

    unlocked = client.post(f"{URL}/fiscal-years/{year['id']}/periods/{april}/unlock").json()
    assert not unlocked["periods"][0]["isLocked"] and unlocked["periods"][0]["lockedBy"] is None
    assert unlocked["lockedMonths"] == 0


def test_month_of_another_year_is_not_found(client: TestClient) -> None:
    a = client.post(f"{URL}/fiscal-years", json={"companyId": TREAD, "startYear": 2026}).json()
    b = client.post(f"{URL}/fiscal-years", json={"companyId": TREAD, "startYear": 2027}).json()
    wrong = client.post(f"{URL}/fiscal-years/{a['id']}/periods/{b['periods'][0]['id']}/lock")
    assert wrong.status_code == 404


def test_branch_users_see_only_their_companies(api_client: tuple[TestClient, Any]) -> None:
    client, api = api_client
    tread = client.post(f"{URL}/fiscal-years", json={"companyId": TREAD, "startYear": 2026}).json()
    client.post(f"{URL}/fiscal-years", json={"companyId": OTHER, "startYear": 2026})
    assert [c["code"] for c in client.get(f"{URL}/companies").json()] == ["HAM", "KASHI", "TREAD"]

    sign_in(api, branch_ids=frozenset({TREAD_BRANCH}))
    assert [c["code"] for c in client.get(f"{URL}/companies").json()] == ["TREAD"]
    assert [y["companyCode"] for y in client.get(f"{URL}/fiscal-years").json()] == ["TREAD"]
    assert client.post(f"{URL}/fiscal-years", json={"companyId": OTHER, "startYear": 2027}).status_code == 404
    assert client.get(f"{URL}/fiscal-years/{tread['id']}").status_code == 200


def test_permissions(api_client: tuple[TestClient, Any]) -> None:
    client, api = api_client
    sign_in(api, permissions=frozenset({"acc.report.view"}))
    assert client.get(f"{URL}/fiscal-years").status_code == 200
    assert client.post(f"{URL}/fiscal-years", json={"companyId": TREAD, "startYear": 2026}).status_code == 403

    sign_in(api, permissions=frozenset({"acc.setup.manage"}))
    year = client.post(f"{URL}/fiscal-years", json={"companyId": TREAD, "startYear": 2026}).json()
    april = year["periods"][0]["id"]
    assert client.post(f"{URL}/fiscal-years/{year['id']}/periods/{april}/lock").status_code == 403

    sign_in(api, permissions=frozenset({"svc.call.view"}))
    assert client.get(f"{URL}/companies").status_code == 403
