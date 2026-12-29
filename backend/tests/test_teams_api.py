"""Team management through the API: route -> service -> repository -> SQL (SQLite)."""

from collections.abc import Iterator
from typing import Any

import httpx2 as httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from trishul_api.auth import get_current_user, get_db
from trishul_api.config import Settings
from trishul_api.db import set_audit_context
from trishul_api.db.models import TeamMember
from trishul_api.main import create_app

from .conftest import make_user
from .sqlite_db import insert_row, sqlite_engine

TABLES = [
    "core.company",
    "core.branch",
    "core.employee",
    "hr.designation",
    "hr.department",
    "core.team",
    "core.team_member",
    "core.app_user",
    "core.audit_log",
]
COMPANY, BRANCH, OTHER_BRANCH = 1, 1, 2
LEAD, ENG_A, ENG_B, ELSEWHERE, INACTIVE = 10, 11, 12, 13, 14
SERVICE, HR, CLOSED_DEPT = 1, 2, 3  # departments
ACTOR_ID = 1
URL = "/api/v1/core/teams"


@pytest.fixture
def db() -> Engine:
    engine = sqlite_engine(TABLES)
    insert_row(engine, "core.company", id=COMPANY, code="TRISHUL", legal_name="Trishul", trade_name="Trishul")
    insert_row(engine, "core.branch", id=BRANCH, company_id=COMPANY, code="BBSR", name="Bhubaneswar")
    insert_row(engine, "core.branch", id=OTHER_BRANCH, company_id=COMPANY, code="CTC", name="Cuttack")
    insert_row(engine, "hr.designation", id=1, code="SERVICE_ENG", name="Service Engineer", can_take_service_calls=True)
    insert_row(engine, "hr.designation", id=2, code="TEAM_LEAD", name="Service Team Lead")
    insert_row(engine, "hr.department", id=SERVICE, code="SERVICE", name="Service")
    insert_row(engine, "hr.department", id=HR, code="HR", name="HR")
    insert_row(engine, "hr.department", id=CLOSED_DEPT, code="OLD", name="Old", is_active=False)
    for employee_id, first, branch, designation, active in (
        (LEAD, "Rahul", BRANCH, 2, True),
        (ENG_A, "Amit", BRANCH, 1, True),
        (ENG_B, "Bina", BRANCH, 1, True),
        (ELSEWHERE, "Chetan", OTHER_BRANCH, 1, True),
        (INACTIVE, "Dev", BRANCH, 1, False),
    ):
        insert_row(
            engine,
            "core.employee",
            id=employee_id,
            company_id=COMPANY,
            branch_id=branch,
            employee_code=f"E{employee_id}",
            first_name=first,
            last_name="Kumar",
            designation_id=designation,
            employee_type="Permanent",
            status="Active",
            is_active=active,
        )
    insert_row(engine, "core.app_user", id=ACTOR_ID, username="admin@trishul.co")
    return engine


@pytest.fixture
def client(settings: Settings, db: Engine) -> Iterator[TestClient]:
    app = create_app(settings, engine=db)
    api = app.state.api_v1
    actor = make_user(
        id=ACTOR_ID, permissions=frozenset({"core.team.view", "core.team.manage"}), branch_ids=None, principal_ids=None
    )
    api.dependency_overrides[get_current_user] = lambda: actor

    def session() -> Iterator[Session]:
        with Session(db, expire_on_commit=False) as s:
            set_audit_context(s, user_id=ACTOR_ID, source="Web", ip_address="127.0.0.1")
            yield s

    api.dependency_overrides[get_db] = session
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


def create(client: TestClient, **changes: Any) -> httpx.Response:
    body = {"name": "Service A", "departmentId": SERVICE, "branchId": BRANCH, "teamLeadEmployeeId": LEAD}
    body |= {"memberEmployeeIds": [ENG_A]} | changes
    return client.post(URL, json=body)


def if_match(team: dict[str, Any]) -> dict[str, str]:
    return {"If-Match": f'"{team["rowVersion"]}"'}


def test_create_lists_and_shows_a_team(client: TestClient) -> None:
    created = create(client)
    assert created.status_code == 201, created.text
    team = created.json()
    assert created.headers["Location"] == f"teams/{team['id']}"
    assert (team["departmentId"], team["departmentName"]) == (SERVICE, "Service")
    assert (team["branchName"], team["teamLeadName"]) == ("Bhubaneswar", "Rahul Kumar")
    assert [m["employeeCode"] for m in team["members"]] == ["E11"]
    rows = client.get(URL).json()
    assert [(r["name"], r["memberCount"]) for r in rows] == [("Service A", 1)]


def test_members_must_be_active_employees_of_the_branch(client: TestClient) -> None:
    for members in ([ELSEWHERE], [INACTIVE]):
        rejected = create(client, memberEmployeeIds=members)
        assert rejected.status_code == 400
        assert "memberEmployeeIds" in rejected.json()["errors"]
    lead_elsewhere = create(client, teamLeadEmployeeId=ELSEWHERE)
    assert "teamLeadEmployeeId" in lead_elsewhere.json()["errors"]
    lead_as_member = create(client, memberEmployeeIds=[LEAD])
    assert lead_as_member.status_code == 400


def test_an_employee_can_belong_to_several_active_teams(client: TestClient) -> None:
    first = create(client)
    assert first.status_code == 201
    second = create(client, name="Service B", memberEmployeeIds=[ENG_A, ENG_B])
    assert second.status_code == 201, second.text
    assert {member["employeeId"] for member in second.json()["members"]} == {ENG_A, ENG_B}
    counts = {row["name"]: row["memberCount"] for row in client.get(URL).json()}
    assert counts == {"Service A": 1, "Service B": 2}


def test_team_names_are_unique_per_branch(client: TestClient) -> None:
    assert create(client).status_code == 201
    assert create(client, memberEmployeeIds=[]).status_code == 409


def test_update_replaces_members_and_keeps_history(client: TestClient, db: Engine) -> None:
    team = create(client).json()
    updated = client.patch(f"{URL}/{team['id']}", json={"memberEmployeeIds": [ENG_B]}, headers=if_match(team))
    assert updated.status_code == 200, updated.text
    assert [m["employeeId"] for m in updated.json()["members"]] == [ENG_B]
    with Session(db) as s:
        rows = {(r.employee_id, r.is_active, r.to_date is not None) for r in s.scalars(select(TeamMember))}
    assert rows == {(ENG_A, False, True), (ENG_B, True, False)}  # Amit's membership ended, not deleted


def test_deactivated_team_frees_its_members(client: TestClient) -> None:
    team = create(client).json()
    assert client.post(f"{URL}/{team['id']}/deactivate").json()["isActive"] is False
    assert create(client, name="Service B").status_code == 201
    restored = client.post(f"{URL}/{team['id']}/activate")
    assert restored.status_code == 200, restored.text
    assert restored.json()["isActive"] is True


def test_employee_options_are_the_branchs_active_employees(client: TestClient) -> None:
    rows = client.get(f"{URL}/employee-options", params={"branchId": BRANCH}).json()
    assert [r["employeeCode"] for r in rows] == ["E11", "E12", "E10"]
    assert rows[0]["designationCode"] == "SERVICE_ENG"
    assert [r["canTakeServiceCalls"] for r in rows] == [True, True, False]


def test_employee_options_can_be_limited_to_a_department(client: TestClient, db: Engine) -> None:
    from trishul_api.db.models import Employee

    with Session(db) as session:  # Bina stays without a department
        session.get_one(Employee, ENG_A).department_id = SERVICE
        session.get_one(Employee, ELSEWHERE).department_id = SERVICE  # another branch
        session.get_one(Employee, LEAD).department_id = HR
        session.commit()

    def codes(department: int) -> list[str]:
        params = {"branchId": BRANCH, "departmentId": department}
        return [r["employeeCode"] for r in client.get(f"{URL}/employee-options", params=params).json()]

    assert codes(SERVICE) == ["E11"]
    assert codes(HR) == ["E10"]
    assert codes(CLOSED_DEPT) == []


def test_a_team_needs_an_active_department(client: TestClient) -> None:
    body = {"name": "No dept", "branchId": BRANCH, "teamLeadEmployeeId": LEAD}
    assert client.post(URL, json=body).status_code == 422  # departmentId is required
    for department in (CLOSED_DEPT, 999):
        rejected = create(client, departmentId=department)
        assert rejected.status_code == 400 and "departmentId" in rejected.json()["errors"]


def test_the_same_employee_can_be_in_two_teams_of_one_department(client: TestClient) -> None:
    assert create(client).status_code == 201
    hr_team = create(client, name="HR team", departmentId=HR)
    assert hr_team.status_code == 201, hr_team.text
    moved = client.patch(
        f"{URL}/{hr_team.json()['id']}", json={"departmentId": SERVICE}, headers=if_match(hr_team.json())
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["departmentId"] == SERVICE
    options = client.get(f"{URL}/employee-options", params={"branchId": BRANCH}).json()
    amit = next(row for row in options if row["employeeCode"] == "E11")
    assert "Service A" in amit["assignedTeams"]


def test_department_options_are_the_active_departments(client: TestClient) -> None:
    rows = client.get(f"{URL}/department-options").json()
    assert [(r["code"], r["name"]) for r in rows] == [("HR", "HR"), ("SERVICE", "Service")]


def test_adding_a_member_keeps_their_other_teams(client: TestClient) -> None:
    source = create(client).json()
    destination = create(client, name="Service B", memberEmployeeIds=[ENG_B]).json()
    added = client.post(f"{URL}/{destination['id']}/members", json={"employeeId": ENG_A})
    assert added.status_code == 201, added.text
    assert {member["employeeId"] for member in added.json()["members"]} == {ENG_A, ENG_B}
    kept = client.get(f"{URL}/{source['id']}").json()
    assert [member["employeeId"] for member in kept["members"]] == [ENG_A]
    duplicate = client.post(f"{URL}/{destination['id']}/members", json={"employeeId": ENG_A})
    assert duplicate.status_code == 409


def test_transfer_moves_one_membership_and_keeps_the_reporting_manager(client: TestClient, db: Engine) -> None:
    from trishul_api.db.models import Employee

    with Session(db) as session:
        employee = session.get(Employee, ENG_A)
        assert employee is not None
        employee.reporting_manager_id = LEAD
        session.commit()
    source = create(client).json()
    other = create(client, name="Service C", memberEmployeeIds=[ENG_A]).json()
    destination = create(client, name="Service B", memberEmployeeIds=[ENG_B]).json()
    moved = client.post(
        f"{URL}/{source['id']}/members/{ENG_A}/transfer",
        json={"destinationTeamId": destination["id"]},
    )
    assert moved.status_code == 200, moved.text
    assert {member["employeeId"] for member in moved.json()["members"]} == {ENG_A, ENG_B}
    assert client.get(f"{URL}/{source['id']}").json()["members"] == []
    assert [member["employeeId"] for member in client.get(f"{URL}/{other['id']}").json()["members"]] == [ENG_A]
    counts = {row["name"]: row["memberCount"] for row in client.get(URL).json()}
    assert counts == {"Service A": 0, "Service B": 2, "Service C": 1}
    with Session(db) as session:
        employee = session.get(Employee, ENG_A)
        assert employee is not None and employee.reporting_manager_id == LEAD
        rows = {
            (row.team_id, row.is_active, row.to_date is not None)
            for row in session.scalars(select(TeamMember).where(TeamMember.employee_id == ENG_A))
        }
    assert rows == {
        (source["id"], False, True),
        (other["id"], True, False),
        (destination["id"], True, False),
    }
    same = client.post(
        f"{URL}/{destination['id']}/members/{ENG_A}/transfer",
        json={"destinationTeamId": destination["id"]},
    )
    assert same.status_code == 400


def test_membership_history_keeps_a_closed_transfer(client: TestClient) -> None:
    source = create(client).json()
    destination = create(client, name="Service B", memberEmployeeIds=[]).json()
    moved = client.post(
        f"{URL}/{source['id']}/members/{ENG_A}/transfer",
        json={"destinationTeamId": destination["id"]},
    )
    assert moved.status_code == 200, moved.text
    rows = client.get(f"{URL}/memberships", params={"employeeId": ENG_A}).json()
    by_team = {row["teamId"]: row["status"] for row in rows}
    assert by_team == {source["id"]: "Closed", destination["id"]: "Active"}
    assert all(row["role"] == "Member" for row in rows)
