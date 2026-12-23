"""Former employees dashboard, exit history, and rehire through the API."""

from collections.abc import Iterator
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from trishul_api.auth import get_current_user, get_db
from trishul_api.config import Settings
from trishul_api.db import set_audit_context
from trishul_api.main import create_app

from .conftest import make_user
from .sqlite_db import insert_row, sqlite_engine

TABLES = [
    "core.employee",
    "core.company",
    "core.branch",
    "core.app_user",
    "hr.department",
    "hr.designation",
    "hr.exit_reason",
    "hr.employment_history",
    "hr.employee_profile",
    "hr.rehire_request",
    "hr.rehire_approval",
    "hr.salary_structure",
    "hr.employee_document",
    "core.attachment",
    "core.lookup_value",
    "core.notification",
]
COMPANY = 1
BRANCH = 1
DEPT = 1
DESIG = 1
MANAGER = 10
ACTOR = 1
URL = "/api/v1/hr/former-employees"
REQUESTS = "/api/v1/hr/rehire-requests"


def _former(
    engine: Engine,
    *,
    code: str,
    first: str,
    last: str,
    reason: str,
    joined: date,
    left: date,
    eligible: bool,
) -> int:
    employee_id = insert_row(
        engine,
        "core.employee",
        company_id=COMPANY,
        branch_id=BRANCH,
        employee_code=code,
        first_name=first,
        last_name=last,
        mobile=None,
        department_id=DEPT,
        designation_id=DESIG,
        employee_type="Permanent",
        status="Exited",
        is_active=False,
        date_of_joining=joined,
        date_of_exit=left,
    )
    insert_row(
        engine,
        "hr.employment_history",
        employee_id=employee_id,
        event_type="Joined",
        effective_date=joined,
        remarks="Joined",
    )
    insert_row(
        engine,
        "hr.employment_history",
        employee_id=employee_id,
        event_type=reason,
        effective_date=left,
        remarks=reason,
        rehire_eligible=eligible,
    )
    return employee_id


@pytest.fixture
def db() -> Engine:
    engine = sqlite_engine(TABLES)
    insert_row(engine, "core.company", id=COMPANY, code="TRISHUL", legal_name="Trishul", trade_name="Trishul")
    insert_row(engine, "core.branch", id=BRANCH, company_id=COMPANY, code="BHD", name="Bhadrak")
    insert_row(engine, "hr.department", id=DEPT, code="SERVICE", name="Service", head_employee_id=MANAGER)
    insert_row(engine, "hr.department", id=2, code="SALES", name="Sales", head_employee_id=MANAGER)
    insert_row(engine, "hr.department", id=3, code="PARTS", name="Parts")
    insert_row(engine, "hr.department", id=4, code="ADMIN", name="Admin", head_employee_id=11)
    insert_row(engine, "hr.designation", id=DESIG, code="SE", name="Service Engineer", department_id=DEPT)
    insert_row(engine, "core.app_user", id=ACTOR, username="admin@trishul.co", cognito_sub="sub-admin", employee_id=7)
    insert_row(
        engine,
        "core.employee",
        id=7,
        company_id=COMPANY,
        branch_id=BRANCH,
        employee_code="EMPHR01",
        first_name="Kavita",
        last_name="Sen",
        mobile="9876500007",
        department_id=DEPT,
        designation_id=DESIG,
        employee_type="Permanent",
        status="Active",
        is_active=True,
    )
    insert_row(
        engine,
        "core.employee",
        id=MANAGER,
        company_id=COMPANY,
        branch_id=BRANCH,
        employee_code="TT0001",
        first_name="Meera",
        last_name="Nair",
        mobile="9876500001",
        department_id=DEPT,
        designation_id=DESIG,
        employee_type="Permanent",
        status="Active",
        is_active=True,
    )
    insert_row(
        engine,
        "core.employee",
        id=11,
        company_id=COMPANY,
        branch_id=BRANCH,
        employee_code="EMPAD01",
        first_name="Ravi",
        last_name="Das",
        mobile="9876500011",
        department_id=4,
        designation_id=DESIG,
        employee_type="Permanent",
        status="Active",
        is_active=True,
    )
    insert_row(
        engine,
        "core.employee",
        id=8,
        company_id=COMPANY,
        branch_id=BRANCH,
        employee_code="EMPHR02",
        first_name="Nisha",
        last_name="Rao",
        mobile="9876500008",
        department_id=DEPT,
        designation_id=DESIG,
        employee_type="Permanent",
        status="Active",
        is_active=True,
    )
    insert_row(engine, "core.app_user", id=10, username="hod@trishul.co", cognito_sub="sub-hod", employee_id=MANAGER)
    insert_row(engine, "core.app_user", id=11, username="otherhod@trishul.co", cognito_sub="sub-other-hod", employee_id=11)
    insert_row(engine, "core.app_user", id=2, username="otherhr@trishul.co", cognito_sub="sub-other-hr", employee_id=8)
    insert_row(engine, "hr.exit_reason", id=1, code="Resigned", name="Resigned", default_rehire_eligible=True)
    insert_row(engine, "hr.exit_reason", id=2, code="Terminated", name="Terminated", default_rehire_eligible=False)
    insert_row(engine, "hr.exit_reason", id=3, code="Retired", name="Retired", default_rehire_eligible=False)
    _former(engine, code="TT0101", first="Amit", last="Sharma", reason="Resigned", joined=date(2019, 4, 15), left=date(2024, 7, 11), eligible=True)
    _former(engine, code="TT0102", first="Priya", last="Das", reason="Resigned", joined=date(2020, 8, 3), left=date(2025, 2, 19), eligible=True)
    _former(engine, code="TT0103", first="Rahul", last="Verma", reason="Terminated", joined=date(2018, 11, 1), left=date(2023, 9, 8), eligible=False)
    _former(engine, code="TT0104", first="Sneha", last="Patel", reason="Terminated", joined=date(2021, 2, 22), left=date(2024, 11, 29), eligible=False)
    _former(engine, code="TT0105", first="Rajesh", last="Kumar", reason="Retired", joined=date(2004, 7, 1), left=date(2025, 3, 31), eligible=False)
    _former(engine, code="TT0106", first="Anjali", last="Singh", reason="Retired", joined=date(2006, 1, 16), left=date(2024, 12, 31), eligible=False)
    return engine


@pytest.fixture
def settings() -> Settings:
    return Settings(environment="test", auth_mode="dev", dev_username="tester", _env_file=None)


@pytest.fixture
def client(settings: Settings, db: Engine) -> Iterator[TestClient]:
    app = create_app(settings, engine=db)
    api = app.state.api_v1
    actor = make_user(
        id=ACTOR,
        permissions=frozenset({"core.employee.view", "core.employee.manage"}),
        branch_ids=None,
        principal_ids=None,
    )
    api.dependency_overrides[get_current_user] = lambda: actor

    def session() -> Iterator[Session]:
        with Session(db, expire_on_commit=False) as opened:
            set_audit_context(opened, user_id=ACTOR, source="Web", ip_address="127.0.0.1")
            yield opened

    api.dependency_overrides[get_db] = session
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


def _login(client: TestClient, **overrides: object) -> None:
    api = client.app.state.api_v1
    actor = make_user(**overrides)
    api.dependency_overrides[get_current_user] = lambda: actor


def _as_hr(client: TestClient) -> None:
    _login(
        client,
        id=ACTOR,
        employee_id=7,
        permissions=frozenset({"core.employee.view", "core.employee.manage"}),
        branch_ids=None,
        principal_ids=None,
    )


def _as_hod(client: TestClient) -> None:
    _login(
        client,
        id=10,
        employee_id=MANAGER,
        permissions=frozenset({"hr.team.approvals.view"}),
        branch_ids=None,
        principal_ids=None,
    )


def _as_other_hod(client: TestClient) -> None:
    _login(
        client,
        id=11,
        employee_id=11,
        permissions=frozenset({"hr.team.approvals.view"}),
        branch_ids=None,
        principal_ids=None,
    )


def _as_other_hr(client: TestClient) -> None:
    _login(
        client,
        id=2,
        employee_id=8,
        permissions=frozenset({"core.employee.view", "core.employee.manage"}),
        branch_ids=None,
        principal_ids=None,
    )


def test_six_former_employees_and_kpi_counts(client: TestClient) -> None:
    page = client.get(URL, params={"pageSize": 10}).json()
    assert page["total"] == 6
    assert {row["employeeCode"] for row in page["items"]} == {
        "TT0101",
        "TT0102",
        "TT0103",
        "TT0104",
        "TT0105",
        "TT0106",
    }
    assert page["counts"] == {"total": 6, "resigned": 2, "terminated": 2, "retired": 2}
    amit = next(row for row in page["items"] if row["employeeCode"] == "TT0101")
    assert amit["exitReason"] == "Resigned"
    assert amit["rehireEligible"] is True
    assert amit["rehireStatus"] == "Inactive"
    assert amit["status"] == "Inactive"
    assert amit["rehireRequestId"] is None
    rahul = next(row for row in page["items"] if row["employeeCode"] == "TT0103")
    assert rahul["rehireEligible"] is False


def test_search_filters_sorting_and_pagination(client: TestClient) -> None:
    searched = client.get(URL, params={"search": "Priya"}).json()
    assert searched["total"] == 1
    assert searched["items"][0]["employeeCode"] == "TT0102"
    resigned = client.get(URL, params={"exitReason": "Resigned"}).json()
    assert resigned["total"] == 2
    year = client.get(URL, params={"exitYear": 2024}).json()
    assert {row["employeeCode"] for row in year["items"]} == {"TT0101", "TT0104", "TT0106"}
    department = client.get(URL, params={"departmentId": 1, "exitReason": "Retired"}).json()
    assert department["total"] == 2
    sorted_page = client.get(URL, params={"sort": "-employeeCode", "page": 1, "pageSize": 2}).json()
    assert [row["employeeCode"] for row in sorted_page["items"]] == ["TT0106", "TT0105"]
    assert sorted_page["total"] == 6


def test_exit_detail_and_history(client: TestClient) -> None:
    listed = client.get(URL, params={"search": "TT0101"}).json()["items"][0]
    detail = client.get(f"{URL}/{listed['id']}").json()
    assert detail["fullName"] == "Amit Sharma"
    assert detail["exitReason"] == "Resigned"
    assert [event["eventType"] for event in detail["history"]] == ["Joined", "Resigned"]
    history = client.get(f"{URL}/{listed['id']}/exit-history").json()
    assert history[-1]["eventType"] == "Resigned"


def test_rehire_eligibility_request_and_approval(client: TestClient, db: Engine) -> None:
    listed = {row["employeeCode"]: row for row in client.get(URL).json()["items"]}
    blocked = client.post(
        f"{URL}/{listed['TT0103']['id']}/rehire",
        json={
            "proposedJoiningDate": "2026-04-01",
            "departmentId": 1,
            "designationId": 1,
            "reportingManagerId": MANAGER,
            "annualCtc": "480000",
            "monthlyGross": "40000",
        },
    )
    assert blocked.status_code == 400
    created = client.post(
        f"{URL}/{listed['TT0101']['id']}/rehire",
        json={
            "proposedJoiningDate": "2026-04-01",
            "departmentId": 2,
            "designationId": 1,
            "reportingManagerId": MANAGER,
            "annualCtc": "480000",
            "monthlyGross": "40000",
        },
    )
    assert created.status_code == 201
    request_id = created.json()["id"]
    in_progress = client.get(URL, params={"search": "TT0101"}).json()
    assert in_progress["total"] == 1
    amit = in_progress["items"][0]
    assert amit["exitReason"] == "Resigned"
    assert amit["lastWorkingDate"] == "2024-07-11"
    assert amit["rehireEligible"] is True
    assert amit["rehireStatus"] == "Rehire In Progress"
    assert amit["status"] == "Rehire In Progress"
    assert amit["rehireRequestId"] == request_id
    duplicate = client.post(
        f"{URL}/{listed['TT0101']['id']}/rehire",
        json={
            "proposedJoiningDate": "2026-04-01",
            "departmentId": 2,
            "designationId": 1,
            "reportingManagerId": MANAGER,
            "annualCtc": "480000",
            "monthlyGross": "40000",
        },
    )
    assert duplicate.status_code == 400
    pending = client.get(REQUESTS, params={"status": "Pending"}).json()
    assert pending["total"] == 1
    assert pending["items"][0]["employeeCode"] == "TT0101"
    assert pending["items"][0]["stage"] == "HodApproval"
    assert pending["items"][0]["hodName"] == "Meera Nair"
    assert pending["items"][0]["pendingWith"] == "Meera Nair (HOD)"
    assert pending["items"][0]["pendingWithRole"] == "HOD"
    blocked = client.post(f"{REQUESTS}/{request_id}/approve", json={"remarks": "HR cannot take HOD stage"})
    assert blocked.status_code == 403
    _as_hod(client)
    hod_queue = client.get(REQUESTS, params={"status": "Pending"}).json()
    assert hod_queue["total"] == 1
    assert hod_queue["items"][0]["canDecide"] is True
    hod_approved = client.post(f"{REQUESTS}/{request_id}/approve", json={"remarks": "HOD approved"})
    assert hod_approved.status_code == 200
    assert hod_approved.json()["status"] == "Pending"
    assert hod_approved.json()["stage"] == "HrApproval"
    assert hod_approved.json()["pendingWith"] == "Kavita Sen (HR)"
    assert hod_approved.json()["pendingWithRole"] == "HR"
    _as_hr(client)
    still_former = client.get(URL, params={"search": "TT0101"}).json()
    assert still_former["total"] == 1
    assert still_former["items"][0]["rehireStatus"] == "Rehire In Progress"
    assert still_former["items"][0]["exitReason"] == "Resigned"
    history_before = client.get(f"{URL}/{listed['TT0101']['id']}/exit-history").json()
    assert [event["eventType"] for event in history_before] == ["Joined", "Resigned"]
    approved = client.post(f"{REQUESTS}/{request_id}/approve", json={"remarks": "HR approved"})
    assert approved.status_code == 200
    assert approved.json()["status"] == "Approved"
    assert approved.json()["stage"] == "Completed"
    assert approved.json()["activated"] is True
    assert approved.json()["pendingWith"] == "Activated"
    remaining = client.get(URL).json()
    assert remaining["counts"]["total"] == 5
    assert remaining["counts"]["resigned"] == 1
    history = client.get(f"{URL}/{listed['TT0101']['id']}/exit-history").json()
    assert [event["eventType"] for event in history] == ["Joined", "Resigned", "Joined"]
    employed = client.get(
        "/api/v1/core/employees",
        params={"lifecycle": "employed", "status": "all", "search": "TT0101"},
    ).json()
    assert employed["total"] == 1
    assert employed["items"][0]["employeeCode"] == "TT0101"
    assert employed["items"][0]["status"] == "Active"
    directory = client.get(
        "/api/v1/core/employees",
        params={"lifecycle": "all", "status": "all", "search": "TT0101"},
    ).json()
    assert directory["total"] == 1
    department = client.get(
        "/api/v1/core/employees",
        params={"lifecycle": "all", "status": "all", "departmentId": 2, "search": "TT0101"},
    ).json()
    assert department["total"] == 1
    with Session(db) as session:
        from trishul_api.db.models import Employee

        employee = session.get(Employee, listed["TT0101"]["id"])
        assert employee is not None
        assert employee.status == "Active"
        assert employee.is_active is True
        assert employee.date_of_joining == date(2026, 4, 1)
        assert employee.department_id == 2
        assert employee.date_of_exit is None


def test_reject_keeps_employee_former(client: TestClient) -> None:
    listed = client.get(URL, params={"search": "TT0102"}).json()["items"][0]
    created = client.post(
        f"{URL}/{listed['id']}/rehire",
        json={
            "proposedJoiningDate": "2026-05-01",
            "departmentId": 1,
            "designationId": 1,
            "annualCtc": "360000",
            "monthlyGross": "30000",
        },
    )
    _as_hod(client)
    rejected = client.post(f"{REQUESTS}/{created.json()['id']}/reject", json={"remarks": "Not now"})
    assert rejected.json()["status"] == "Rejected"
    assert rejected.json()["pendingWith"] == "Rejected by – Meera Nair"
    _as_hr(client)
    assert client.get(URL, params={"search": "TT0102"}).json()["total"] == 1


def test_rehire_requires_department_hod(client: TestClient) -> None:
    listed = client.get(URL, params={"search": "TT0102"}).json()["items"][0]
    blocked = client.post(
        f"{URL}/{listed['id']}/rehire",
        json={
            "proposedJoiningDate": "2026-05-01",
            "departmentId": 3,
            "designationId": 1,
            "annualCtc": "360000",
            "monthlyGross": "30000",
        },
    )
    assert blocked.status_code == 400
    hod = client.get(f"{URL}/departments/1/hod").json()
    assert hod["hodName"] == "Meera Nair"


def test_hod_routing_permissions_and_hr_queue(client: TestClient, db: Engine) -> None:
    listed = client.get(URL, params={"search": "TT0102"}).json()["items"][0]
    created = client.post(
        f"{URL}/{listed['id']}/rehire",
        json={
            "proposedJoiningDate": "2026-05-01",
            "departmentId": 2,
            "designationId": 1,
            "annualCtc": "360000",
            "monthlyGross": "30000",
        },
    )
    assert created.status_code == 201
    request_id = created.json()["id"]
    assert created.json()["hodName"] == "Meera Nair"
    assert created.json()["pendingWith"] == "Meera Nair (HOD)"
    from sqlalchemy import select

    from trishul_api.db.models import Notification
    from trishul_api.modules.hr.former_employees.service import FormerEmployeeService

    hr = make_user(
        id=ACTOR,
        employee_id=7,
        permissions=frozenset({"core.employee.view", "core.employee.manage"}),
        branch_ids=None,
        principal_ids=None,
    )
    hod = make_user(
        id=10,
        employee_id=MANAGER,
        permissions=frozenset({"hr.team.approvals.view"}),
        branch_ids=None,
        principal_ids=None,
    )
    other = make_user(
        id=11,
        employee_id=11,
        permissions=frozenset({"hr.team.approvals.view"}),
        branch_ids=None,
        principal_ids=None,
    )
    with Session(db) as session:
        service = FormerEmployeeService(session)
        hod_items = service.team_queue(hod)
        assert len(hod_items) == 1
        assert hod_items[0].employee_code == "TT0102"
        assert hod_items[0].department == "Sales"
        assert hod_items[0].can_decide is True
        assert service.team_queue(other) == []
        assert service.team_queue(hr) == []
    _as_other_hod(client)
    denied = client.post(f"{REQUESTS}/{request_id}/approve", json={"remarks": "Wrong HOD"})
    assert denied.status_code == 403
    other_list = client.get(REQUESTS, params={"status": "Pending"}).json()
    assert other_list["total"] == 0
    _as_hod(client)
    approved = client.post(f"{REQUESTS}/{request_id}/approve", json={"remarks": "Sales HOD approved"})
    assert approved.status_code == 200
    assert approved.json()["stage"] == "HrApproval"
    assert approved.json()["pendingWith"] == "Kavita Sen (HR)"
    with Session(db) as session:
        service = FormerEmployeeService(session)
        assert service.team_queue(hod) == []
        hr_items = service.team_queue(hr)
        assert len(hr_items) == 1
        assert hr_items[0].stage == "HrApproval"
        assert hr_items[0].can_decide is True
        recipients = set(session.scalars(select(Notification.recipient_user_id)).all())
        assert 10 in recipients
        assert 1 in recipients
    _as_hr(client)
    final = client.post(f"{REQUESTS}/{request_id}/approve", json={"remarks": "HR final"})
    assert final.status_code == 200
    assert final.json()["status"] == "Approved"
    assert final.json()["activated"] is True
    assert final.json()["pendingWith"] == "Activated"
    with Session(db) as session:
        assert FormerEmployeeService(session).team_queue(hr) == []
        from trishul_api.db.models import Employee

        employee = session.get(Employee, listed["id"])
        assert employee is not None
        assert employee.status == "Active"


def test_hr_final_approval_is_limited_to_assigned_approver(client: TestClient, db: Engine) -> None:
    listed = client.get(URL, params={"search": "TT0102"}).json()["items"][0]
    created = client.post(
        f"{URL}/{listed['id']}/rehire",
        json={
            "proposedJoiningDate": "2026-05-01",
            "departmentId": 1,
            "designationId": 1,
            "annualCtc": "360000",
            "monthlyGross": "30000",
        },
    )
    assert created.status_code == 201
    request_id = created.json()["id"]
    assert created.json()["hrApproverUserId"] == ACTOR
    _as_hod(client)
    hod_approved = client.post(f"{REQUESTS}/{request_id}/approve", json={"remarks": "HOD approved"})
    assert hod_approved.status_code == 200
    assert hod_approved.json()["stage"] == "HrApproval"
    hod_hr_stage = client.post(f"{REQUESTS}/{request_id}/approve", json={"remarks": "HOD cannot finalize"})
    assert hod_hr_stage.status_code == 403
    _as_other_hr(client)
    other_list = client.get(REQUESTS, params={"status": "Pending"}).json()
    assert other_list["total"] == 1
    assert other_list["items"][0]["canDecide"] is False
    assert other_list["items"][0]["hrApproverUserId"] == ACTOR
    denied = client.post(f"{REQUESTS}/{request_id}/approve", json={"remarks": "Other HR"})
    assert denied.status_code == 403
    assert "assigned HR approver" in denied.json()["detail"]
    denied_reject = client.post(f"{REQUESTS}/{request_id}/reject", json={"remarks": "Other HR reject"})
    assert denied_reject.status_code == 403
    from trishul_api.modules.hr.former_employees.service import FormerEmployeeService

    other_hr = make_user(
        id=2,
        employee_id=8,
        permissions=frozenset({"core.employee.view", "core.employee.manage"}),
        branch_ids=None,
        principal_ids=None,
    )
    assigned_hr = make_user(
        id=ACTOR,
        employee_id=7,
        permissions=frozenset({"core.employee.view", "core.employee.manage"}),
        branch_ids=None,
        principal_ids=None,
    )
    with Session(db) as session:
        service = FormerEmployeeService(session)
        assert service.team_queue(other_hr) == []
        assigned_items = service.team_queue(assigned_hr)
        assert len(assigned_items) == 1
        assert assigned_items[0].can_decide is True
    _as_hr(client)
    assigned_list = client.get(REQUESTS, params={"status": "Pending"}).json()
    assert assigned_list["items"][0]["canDecide"] is True
    detail = client.get(f"{REQUESTS}/{request_id}").json()
    assert [step["stage"] for step in detail["approvalHistory"]] == ["HodApproval", "HrApproval"]
    assert detail["approvalHistory"][1]["approverUserId"] == ACTOR
    approved = client.post(f"{REQUESTS}/{request_id}/approve", json={"remarks": "Assigned HR approved"})
    assert approved.status_code == 200
    assert approved.json()["status"] == "Approved"
    again = client.post(f"{REQUESTS}/{request_id}/approve", json={"remarks": "Approve twice"})
    assert again.status_code == 400
    with Session(db) as session:
        from trishul_api.db.models import Employee

        employee = session.get(Employee, listed["id"])
        assert employee is not None
        assert employee.status == "Active"


def test_hr_reject_requires_remarks_and_keeps_employee_former(client: TestClient, db: Engine) -> None:
    listed = client.get(URL, params={"search": "TT0102"}).json()["items"][0]
    created = client.post(
        f"{URL}/{listed['id']}/rehire",
        json={
            "proposedJoiningDate": "2026-05-01",
            "departmentId": 1,
            "designationId": 1,
            "annualCtc": "360000",
            "monthlyGross": "30000",
        },
    )
    assert created.status_code == 201
    request_id = created.json()["id"]
    _as_hod(client)
    hod_approved = client.post(
        f"{REQUESTS}/{request_id}/approve",
        json={"remarks": "Approved for rejoining."},
    )
    assert hod_approved.status_code == 200
    _as_other_hr(client)
    denied = client.post(f"{REQUESTS}/{request_id}/reject", json={"remarks": "Other HR cannot reject"})
    assert denied.status_code == 403
    _as_hr(client)
    empty = client.post(f"{REQUESTS}/{request_id}/reject", json={"remarks": "   "})
    assert empty.status_code == 400
    assert empty.json()["detail"] == "Rejection remarks are mandatory. Please provide a reason."
    rejected = client.post(
        f"{REQUESTS}/{request_id}/reject",
        json={"remarks": "Salary proposal does not meet the approved department budget."},
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "Rejected"
    assert rejected.json()["stage"] == "Completed"
    pending = client.get(REQUESTS, params={"status": "Pending"}).json()
    assert pending["total"] == 0
    detail = client.get(f"{REQUESTS}/{request_id}").json()
    history = detail["approvalHistory"]
    assert [step["stage"] for step in history] == ["HodApproval", "HrApproval"]
    assert history[0]["status"] == "Approved"
    assert history[0]["remarks"] == "Approved for rejoining."
    assert history[1]["status"] == "Rejected"
    assert history[1]["remarks"] == "Salary proposal does not meet the approved department budget."
    assert history[1]["approverUserId"] == ACTOR
    assert history[1]["decidedAt"]
    former = client.get(URL, params={"search": "TT0102"}).json()
    assert former["total"] == 1
    assert former["items"][0]["rehireEligible"] is True
    assert former["items"][0]["status"] == "Inactive"
    history_events = client.get(f"{URL}/{listed['id']}/exit-history").json()
    assert [event["eventType"] for event in history_events] == ["Joined", "Resigned"]
    with Session(db) as session:
        from trishul_api.db.models import Employee
        from trishul_api.db.models.former_employees import RehireApproval
        from trishul_api.modules.hr.former_employees.service import FormerEmployeeService

        employee = session.get(Employee, listed["id"])
        assert employee is not None
        assert employee.status == "Exited"
        assert employee.is_active is False
        approval = session.scalar(
            select(RehireApproval).where(
                RehireApproval.rehire_request_id == request_id,
                RehireApproval.stage == "HrApproval",
            )
        )
        assert approval is not None
        assert approval.status == "Rejected"
        assert approval.remarks == "Salary proposal does not meet the approved department budget."
        assert approval.decided_by_user_id == ACTOR
        assert approval.decided_at is not None
        hr = make_user(
            id=ACTOR,
            employee_id=7,
            permissions=frozenset({"core.employee.view", "core.employee.manage"}),
            branch_ids=None,
            principal_ids=None,
        )
        assert FormerEmployeeService(session).team_queue(hr) == []
    again = client.post(
        f"{URL}/{listed['id']}/rehire",
        json={
            "proposedJoiningDate": "2026-06-01",
            "departmentId": 1,
            "designationId": 1,
            "annualCtc": "360000",
            "monthlyGross": "30000",
        },
    )
    assert again.status_code == 201


def test_rehire_restores_confirmation_for_a_previously_confirmed_employee(client: TestClient, db: Engine) -> None:
    listed = client.get(URL, params={"search": "TT0102"}).json()["items"][0]
    insert_row(
        db,
        "hr.employment_history",
        employee_id=listed["id"],
        event_type="Confirmed",
        effective_date=date(2021, 2, 3),
        remarks="Confirmed",
    )
    created = client.post(
        f"{URL}/{listed['id']}/rehire",
        json={
            "proposedJoiningDate": "2026-05-01",
            "departmentId": 2,
            "designationId": 1,
            "reportingManagerId": MANAGER,
            "annualCtc": "360000",
            "monthlyGross": "30000",
        },
    )
    assert created.status_code == 201
    request_id = created.json()["id"]
    _as_hod(client)
    assert client.post(f"{REQUESTS}/{request_id}/approve", json={"remarks": "HOD approved"}).status_code == 200
    _as_hr(client)
    approved = client.post(f"{REQUESTS}/{request_id}/approve", json={"remarks": "HR approved"})
    assert approved.status_code == 200
    assert approved.json()["activated"] is True
    confirmed = client.get(
        "/api/v1/core/employees",
        params={"lifecycle": "active", "status": "all", "search": "TT0102"},
    ).json()
    assert confirmed["total"] == 1
    history = client.get(f"/api/v1/core/employees/{listed['id']}/employment-history").json()
    assert [event["eventType"] for event in history] == ["Confirmed", "Joined", "Resigned", "Confirmed", "Joined"]
    former = client.get(URL, params={"search": "TT0102"}).json()
    assert former["total"] == 0
