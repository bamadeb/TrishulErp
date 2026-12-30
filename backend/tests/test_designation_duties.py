"""Duties per job title: written in Organization Management, shown on the employee page."""

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from trishul_api.auth import get_current_user, get_db
from trishul_api.config import Settings
from trishul_api.main import create_app
from trishul_api.modules.hr.organization.service import OrganizationService

from .conftest import make_user
from .sqlite_db import insert_row, sqlite_engine

TABLES = ["core.employee", "hr.department", "hr.designation", "hr.designation_duty", "core.app_user", "core.audit_log"]
TEAM_LEAD, ENGINEER = 1, 2
TITLES = "/api/v1/hr/designations"
HR = {"hr.management.view", "hr.organization.manage"}
DUTIES = ["Assign the calls of the branch", "Check the service reports"]

SignIn = Callable[..., TestClient]


@pytest.fixture
def db() -> Engine:
    engine = sqlite_engine(TABLES)
    insert_row(engine, "core.app_user", id=1, username="hr@trishul.co", cognito_sub="sub-hr")
    insert_row(engine, "hr.designation", id=TEAM_LEAD, code="TL", name="Team Lead", grade="G4")
    insert_row(engine, "hr.designation", id=ENGINEER, code="SE", name="Service Engineer", grade="G3")
    return engine


@pytest.fixture
def sign_in(settings: Settings, db: Engine, monkeypatch: pytest.MonkeyPatch) -> Iterator[SignIn]:
    # Payroll adds a salary template for each job title; it has its own tests and tables.
    monkeypatch.setattr(OrganizationService, "_ensure_salary_template", lambda *_: None)
    app = create_app(settings, engine=db)
    api = app.state.api_v1

    def session() -> Iterator[Session]:
        with Session(db, expire_on_commit=False) as s:
            yield s

    api.dependency_overrides[get_db] = session
    with TestClient(app, raise_server_exceptions=False) as client:

        def _sign_in(*permissions: str) -> TestClient:
            user = make_user(id=1, permissions=frozenset(permissions), branch_ids=None, principal_ids=None)
            api.dependency_overrides[get_current_user] = lambda: user
            return client

        yield _sign_in


def shown(client: TestClient, title: int) -> Any:
    return client.get(f"/api/v1/core/designations/{title}/duties")


def change(client: TestClient, title: int, **body: Any) -> Any:
    row = client.get(f"{TITLES}/{title}").json()
    return client.patch(f"{TITLES}/{title}", json=body, headers={"If-Match": f'"{row["rowVersion"]}"'})


def test_duties_are_saved_in_order_for_that_title_only(sign_in: SignIn) -> None:
    client = sign_in(*HR, "core.employee.view")
    saved = change(client, TEAM_LEAD, duties=[f"  {DUTIES[0]} ", DUTIES[1]])
    assert saved.status_code == 200, saved.text
    assert saved.json()["duties"] == DUTIES
    assert client.get(f"{TITLES}/{TEAM_LEAD}").json()["duties"] == DUTIES
    assert shown(client, TEAM_LEAD).json() == DUTIES
    assert shown(client, ENGINEER).json() == []


def test_duties_can_be_reordered_and_cleared(sign_in: SignIn) -> None:
    client = sign_in(*HR)
    change(client, TEAM_LEAD, duties=DUTIES)
    assert change(client, TEAM_LEAD, duties=DUTIES[::-1]).json()["duties"] == DUTIES[::-1]
    assert change(client, TEAM_LEAD, duties=[]).json()["duties"] == []


def test_other_changes_keep_the_duties(sign_in: SignIn) -> None:
    client = sign_in(*HR)
    change(client, TEAM_LEAD, duties=DUTIES)
    assert change(client, TEAM_LEAD, isActive=False).json()["duties"] == DUTIES
    assert change(client, TEAM_LEAD, name="Lead", duties=None).json()["duties"] == DUTIES


def test_a_new_title_can_have_duties(sign_in: SignIn) -> None:
    client = sign_in(*HR)
    created = client.post(TITLES, json={"code": "HELP", "name": "Helper", "grade": "G1", "duties": DUTIES})
    assert created.status_code == 201, created.text
    assert created.json()["duties"] == DUTIES
    plain = client.post(TITLES, json={"code": "PLAIN", "name": "Plain", "grade": "G1"})
    assert plain.json()["duties"] == []


@pytest.mark.parametrize("duties", [["  "], ["x" * 501], ["Same work"] * 31])
def test_duties_that_do_not_fit_are_refused(sign_in: SignIn, duties: list[str]) -> None:
    client = sign_in(*HR)
    assert change(client, TEAM_LEAD, duties=duties).status_code == 422


def test_a_refused_save_changes_nothing(sign_in: SignIn, db: Engine) -> None:
    client = sign_in(*HR)
    change(client, TEAM_LEAD, duties=DUTIES)
    with db.begin() as connection:
        connection.execute(text("UPDATE hr.designation SET row_version = x'01' WHERE id = 1"))
    stale = client.patch(f"{TITLES}/{TEAM_LEAD}", json={"duties": []}, headers={"If-Match": '"AAAAAAAAAAA="'})
    assert stale.status_code in (409, 412)
    assert client.get(f"{TITLES}/{TEAM_LEAD}").json()["duties"] == DUTIES


def test_who_may_write_and_see_duties(sign_in: SignIn) -> None:
    viewer = sign_in("hr.management.view", "hr.organization.view", "core.employee.view")
    assert change(viewer, TEAM_LEAD, duties=DUTIES).status_code == 403
    assert shown(viewer, TEAM_LEAD).status_code == 200
    assert shown(viewer, 99).status_code == 404
    assert shown(sign_in("svc.call.view"), TEAM_LEAD).status_code == 403
