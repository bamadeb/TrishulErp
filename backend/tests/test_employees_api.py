"""Employee management through the API: route -> service -> repository -> SQL (SQLite)."""

import base64
from collections.abc import Iterator
from typing import Any

import httpx2 as httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from trishul_api.auth import get_current_user, get_db
from trishul_api.config import Settings
from trishul_api.db import set_audit_context
from trishul_api.main import create_app

from .conftest import make_user
from .sqlite_db import insert_row, sqlite_engine

TABLES = [
    "core.employee",
    "core.employee_code_sequence",
    "core.company",
    "core.branch",
    "hr.department",
    "hr.designation",
    "hr.employee_profile",
    "hr.employment_history",
    "hr.leave_policy",
    "core.app_user",
    "core.audit_log",
    "core.attachment",
]
COMPANY = 1
PUNE, MUMBAI = 1, 2
DEPT, DESIG = 1, 1
RAHUL = 10  # an existing active employee
ACTOR_ID = 1
URL = "/api/v1/core/employees"
_next_identity = 0


def _aadhaar(slot: int) -> str:
    return f"{20_000_000_000 + slot:012d}"


@pytest.fixture
def db() -> Engine:
    engine = sqlite_engine(TABLES)
    insert_row(engine, "core.company", id=COMPANY, code="TRISHUL", legal_name="Trishul Pvt Ltd", trade_name="Trishul", employee_code_prefix="TT")
    insert_row(engine, "core.branch", id=PUNE, company_id=COMPANY, code="PUN", name="Pune")
    insert_row(engine, "core.branch", id=MUMBAI, company_id=COMPANY, code="MUM", name="Mumbai")
    insert_row(engine, "hr.department", id=DEPT, code="SVC", name="Service")
    insert_row(engine, "hr.designation", id=DESIG, code="TL", name="Team Lead", department_id=DEPT)
    insert_row(engine, "hr.designation", id=2, code="SE", name="Service Engineer", department_id=DEPT)
    insert_row(engine, "core.app_user", id=ACTOR_ID, username="admin@trishul.co", cognito_sub="sub-admin")
    insert_row(
        engine,
        "core.employee",
        id=RAHUL,
        company_id=COMPANY,
        branch_id=PUNE,
        employee_code="E010",
        first_name="Rahul",
        last_name="Patil",
        mobile="9822000010",
        department_id=DEPT,
        designation_id=DESIG,
        employee_type="Permanent",
        status="Active",
    )
    return engine


@pytest.fixture
def settings() -> Settings:
    return Settings(
        environment="test",
        auth_mode="dev",
        dev_username="tester",
        identity_data_key=SecretStr(base64.b64encode(b"identity-test-key-32-bytes!!!!!!").decode()),
        _env_file=None,
    )


@pytest.fixture
def client(settings: Settings, db: Engine) -> Iterator[TestClient]:
    app = create_app(settings, engine=db)
    api = app.state.api_v1
    actor = make_user(
        id=ACTOR_ID,
        permissions=frozenset({"core.employee.view", "core.employee.manage"}),
        branch_ids=None,
        principal_ids=None,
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
    global _next_identity
    slot = _next_identity
    _next_identity += 1
    body = {
        "employeeCode": "E100",
        "firstName": "Nikhil",
        "lastName": "Rao",
        "mobile": "9876500100",
        "email": f"nikhil{slot}@trishul.co",
        "companyId": COMPANY,
        "branchId": PUNE,
        "departmentId": DEPT,
        "designationId": DESIG,
        "employeeType": "Permanent",
        "status": "Active",
        "mobilePlatform": "Android",
        "gender": "Male",
        "dateOfBirth": "1990-06-07",
        "dateOfJoining": "2024-04-01",
        "personalEmail": "nikhil.home@example.com",
        "currentAddress": "Plot 12, Bhubaneswar",
        "permanentAddress": "Plot 12, Bhubaneswar",
        "emergencyContactName": "Rakesh",
        "emergencyContactPhone": "9876500199",
        "aadhaarNumber": _aadhaar(slot),
        "panNumber": f"ABCDE{slot % 10000:04d}F",
    } | changes
    return client.post(URL, json=body)


def if_match(employee: dict[str, Any]) -> dict[str, str]:
    return {"If-Match": f'"{employee["rowVersion"]}"'}


def test_create_resolves_names_and_defaults(client: TestClient) -> None:
    response = create(client)
    assert response.status_code == 201, response.text
    employee = response.json()
    assert response.headers["location"] == f"employees/{employee['id']}"
    assert (employee["employeeCode"], employee["fullName"]) == ("TT0001", "Nikhil Rao")
    assert (employee["branchName"], employee["department"], employee["designation"]) == ("Pune", "Service", "Team Lead")
    assert employee["companyName"] == "Trishul"
    assert employee["status"] == "Active"
    assert employee["isActive"] is True
    assert employee["hasLogin"] is False and employee["userId"] is None
    assert employee["gender"] == "Male"
    assert employee["dateOfBirth"] == "1990-06-07"
    assert employee["dateOfJoining"] == "2024-04-01"
    assert employee["personalEmail"] == "nikhil.home@example.com"
    assert employee["currentAddress"] == "Plot 12, Bhubaneswar"
    assert employee["permanentAddress"] == "Plot 12, Bhubaneswar"
    assert employee["emergencyContactName"] == "Rakesh"
    assert employee["emergencyContactPhone"] == "9876500199"
    assert employee["photo"] is None
    assert employee["aadhaarMasked"] == f"XXXX-XXXX-{employee['aadhaarNumber'][-4:]}"
    assert employee["panNumber"] == "ABCDE0000F"
    assert employee["panMasked"] == "ABCXX0000F"


_PNG = (
    "data:image/png;base64,"
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def test_photo_is_stored_and_returned(client: TestClient) -> None:
    created = create(client, employeeCode="E103", mobile="9876500103", photo=_PNG)
    assert created.status_code == 201, created.text
    assert created.json()["photo"] == _PNG
    again = client.get(f"{URL}/{created.json()['id']}")
    assert again.json()["photo"] == _PNG


def test_duplicate_code_and_mobile_are_rejected(client: TestClient) -> None:
    first = create(client)
    assert first.status_code == 201
    assert first.json()["employeeCode"] == "TT0001"
    # The typed code is ignored. A second save takes the next company number.
    second = create(client, employeeCode="E010", mobile="9876500999")
    assert second.status_code == 201, second.text
    assert second.json()["employeeCode"] == "TT0002"
    dup_mobile = create(client, employeeCode="E200", mobile="9822000010")  # RAHUL's mobile
    assert dup_mobile.status_code == 409
    dup_prefixed = create(client, mobile="+919822000010")
    assert dup_prefixed.status_code == 409
    assert dup_prefixed.json()["errors"]["mobile"] == [
        "This mobile number is already registered with another employee."
    ]


def test_unknown_references_are_rejected_with_field_errors(client: TestClient) -> None:
    assert create(client, branchId=99).status_code == 400
    assert "branchId" in create(client, branchId=99).json()["errors"]
    assert "departmentId" in create(client, departmentId=99).json()["errors"]
    assert "companyId" in create(client, companyId=99).json()["errors"]


def test_invalid_identity_is_rejected(client: TestClient) -> None:
    assert create(client, aadhaarNumber="").status_code == 422
    assert create(client, aadhaarNumber="23456789012").status_code == 422
    assert create(client, aadhaarNumber="2345678901234").status_code == 400
    assert create(client, panNumber="").status_code == 422
    assert create(client, panNumber="badpan").status_code == 422


def test_twelve_digit_aadhaar_and_date_of_birth_are_accepted(client: TestClient) -> None:
    response = create(client, aadhaarNumber="2345 6789 0123")
    assert response.status_code == 201, response.text
    assert response.json()["aadhaarNumber"] == "234567890123"
    assert create(client, dateOfBirth=None, mobile="9876500111").status_code == 422
    assert create(client, dateOfJoining=None, mobile="9876500112").status_code == 422
    assert create(client, designationId=None, mobile="9876500113").status_code == 422
    assert create(client, employeeType=None, mobile="9876500114").status_code == 422
    assert create(client, status=None, mobile="9876500115").status_code == 422
    assert create(client, mobilePlatform=None, mobile="9876500116").status_code == 422
    assert create(client, gender=None, mobile="9876500117").status_code == 422


def test_duplicate_aadhaar_and_pan_are_rejected(client: TestClient) -> None:
    first = create(client)
    assert first.status_code == 201, first.text
    duplicate_aadhaar = create(client, mobile="9876500888", aadhaarNumber=first.json()["aadhaarNumber"])
    assert duplicate_aadhaar.status_code == 409
    assert duplicate_aadhaar.json()["errors"]["aadhaarNumber"] == [
        "This Aadhaar number is already registered with another employee."
    ]
    duplicate_pan = create(client, mobile="9876500887", panNumber=first.json()["panNumber"])
    assert duplicate_pan.status_code == 409
    assert duplicate_pan.json()["errors"]["panNumber"] == [
        "This PAN number is already registered with another employee."
    ]


def test_duplicate_email_mobile_and_identity_are_rejected(client: TestClient) -> None:
    first = create(client)
    assert first.status_code == 201, first.text
    body = first.json()
    dup_mobile = create(client, mobile=body["mobile"], email="other.mobile@trishul.co")
    assert dup_mobile.status_code == 409
    assert dup_mobile.json()["errors"]["mobile"] == [
        "This mobile number is already registered with another employee."
    ]
    dup_email = create(client, mobile="9876500771", email=body["email"].upper())
    assert dup_email.status_code == 409
    assert dup_email.json()["errors"]["email"] == [
        "This work email is already registered with another employee."
    ]
    dup_pan = create(client, mobile="9876500772", email="other.pan@trishul.co", panNumber=body["panNumber"].lower())
    assert dup_pan.status_code == 409
    own = client.patch(
        f"{URL}/{body['id']}",
        json={
            "mobile": body["mobile"],
            "email": body["email"],
            "aadhaarNumber": body["aadhaarNumber"],
            "panNumber": body["panNumber"],
        },
        headers=if_match(body),
    )
    assert own.status_code == 200, own.text
    second = create(client, mobile="9876500773", email="second.unique@trishul.co")
    assert second.status_code == 201, second.text
    taken = client.patch(
        f"{URL}/{second.json()['id']}",
        json={"mobile": body["mobile"], "email": body["email"]},
        headers=if_match(second.json()),
    )
    assert taken.status_code == 409
    check = client.post(
        f"{URL}/uniqueness",
        json={
            "mobile": body["mobile"],
            "email": body["email"].upper(),
            "aadhaarNumber": body["aadhaarNumber"],
            "panNumber": body["panNumber"].lower(),
        },
    )
    assert check.status_code == 200, check.text
    assert check.json() == {
        "mobileTaken": True,
        "emailTaken": True,
        "aadhaarTaken": True,
        "panTaken": True,
    }
    own_check = client.post(
        f"{URL}/uniqueness",
        json={
            "mobile": body["mobile"],
            "email": body["email"],
            "aadhaarNumber": body["aadhaarNumber"],
            "panNumber": body["panNumber"],
            "employeeId": body["id"],
        },
    )
    assert own_check.status_code == 200, own_check.text
    assert own_check.json() == {
        "mobileTaken": False,
        "emailTaken": False,
        "aadhaarTaken": False,
        "panTaken": False,
    }


def test_update_keeps_identity_when_omitted(client: TestClient) -> None:
    created = create(client)
    employee = created.json()
    changed = client.patch(
        f"{URL}/{employee['id']}",
        json={"firstName": "Nikhil Edited"},
        headers=if_match(employee),
    )
    assert changed.status_code == 200, changed.text
    body = changed.json()
    assert body["firstName"] == "Nikhil Edited"
    assert body["aadhaarNumber"] == employee["aadhaarNumber"]
    assert body["panNumber"] == employee["panNumber"]
    cleared = client.patch(
        f"{URL}/{employee['id']}",
        json={"mobile": None, "email": None},
        headers=if_match(body),
    )
    assert cleared.status_code == 400
    assert "mobile" in cleared.json()["errors"]
    assert "email" in cleared.json()["errors"]
    cleared_joining = client.patch(
        f"{URL}/{employee['id']}",
        json={"dateOfJoining": None},
        headers=if_match(body),
    )
    assert cleared_joining.status_code == 400
    assert "dateOfJoining" in cleared_joining.json()["errors"]
    cleared_designation = client.patch(
        f"{URL}/{employee['id']}",
        json={"designationId": None},
        headers=if_match(body),
    )
    assert cleared_designation.status_code == 400
    assert "designationId" in cleared_designation.json()["errors"]
    for field, key in (("employeeType", "employeeType"), ("status", "status"), ("mobilePlatform", "mobilePlatform"), ("gender", "gender")):
        cleared_field = client.patch(
            f"{URL}/{employee['id']}",
            json={field: None},
            headers=if_match(body),
        )
        assert cleared_field.status_code == 400
        assert key in cleared_field.json()["errors"]


def test_invalid_input_is_rejected(client: TestClient) -> None:
    assert create(client, mobile="12345").status_code == 422
    assert create(client, mobile=None).status_code == 422
    assert create(client, email=None).status_code == 422
    assert create(client, email="").status_code == 422
    assert create(client, employeeType="Ghost").status_code == 422
    assert create(client, firstName="").status_code == 422
    assert create(client, isActive=True).status_code == 422  # unknown field


def test_list_filters_by_status_branch_and_search(client: TestClient) -> None:
    create(client)  # TT0001 in Pune
    create(client, employeeCode="E101", mobile="9876500101", firstName="Asha", branchId=MUMBAI)
    everyone = client.get(URL).json()
    assert everyone["total"] == 3  # RAHUL + two created
    pune = client.get(URL, params={"branchId": PUNE}).json()["items"]
    assert {e["employeeCode"] for e in pune} == {"E010", "TT0001"}
    found = client.get(URL, params={"search": "asha"}).json()["items"]
    assert [e["firstName"] for e in found] == ["Asha"]
    assert client.get(URL, params={"status": "inactive"}).json()["total"] == 0
    leads = client.get(URL, params={"designationId": DESIG, "departmentId": DEPT}).json()["items"]
    assert {e["employeeCode"] for e in leads} == {"E010", "TT0001", "TT0002"}
    everyone_all = client.get(URL, params={"status": "all"}).json()
    assert everyone_all["counts"]["allEmployees"] == everyone_all["total"] == 3
    assert everyone_all["counts"]["active"] == 3
    assert everyone_all["counts"]["confirmed"] == 0
    assert everyone_all["counts"]["probation"] == 3
    assert everyone_all["counts"]["notice"] == 0
    on_probation = client.get(URL, params={"lifecycle": "probation"}).json()
    assert {e["employeeCode"] for e in on_probation["items"]} == {"E010", "TT0001", "TT0002"}
    exited = create(client, employeeCode="E102", mobile="9876500102", firstName="Nila", status="Exited")
    assert exited.status_code == 201
    notice = client.get(URL, params={"lifecycle": "exited", "status": "all"}).json()
    assert [e["firstName"] for e in notice["items"]] == ["Nila"]
    assert notice["counts"]["exited"] == 1
    assert notice["counts"]["allEmployees"] == 4
    rahul = next(e for e in everyone["items"] if e["employeeCode"] == "E010")
    assert rahul["companyName"] == "Trishul"
    assert rahul["dateOfJoining"] is None
    assert rahul["confirmationDate"] is None
    assert rahul["gender"] is None


def test_employment_history_is_empty_until_events_exist(client: TestClient) -> None:
    assert client.get(f"{URL}/{RAHUL}/employment-history").json() == []
    assert client.get(f"{URL}/999/employment-history").status_code == 404


def test_confirm_records_one_event_and_the_list_date(client: TestClient) -> None:
    recorded = client.post(f"{URL}/{RAHUL}/confirm", json={"effectiveDate": "2026-11-16", "remarks": "Confirmed"})
    assert recorded.status_code == 201, recorded.text
    body = recorded.json()
    assert body["eventType"] == "Confirmed"
    assert body["effectiveDate"] == "2026-11-16"
    history = client.get(f"{URL}/{RAHUL}/employment-history").json()
    assert history[0]["eventType"] == "Confirmed"
    listed = client.get(f"{URL}/{RAHUL}").json()
    assert listed["confirmationDate"] == "2026-11-16"
    assert client.get(URL).json()["counts"]["probation"] == 0
    assert client.get(URL).json()["counts"]["confirmed"] == 1
    confirmed = client.get(URL, params={"lifecycle": "active"}).json()
    assert confirmed["total"] == 1
    assert confirmed["items"][0]["employeeCode"] == "E010"
    assert client.get(URL, params={"lifecycle": "probation"}).json()["total"] == 0
    again = client.post(f"{URL}/{RAHUL}/confirm", json={"effectiveDate": "2026-01-01"})
    assert again.status_code == 409
    assert client.post(f"{URL}/999/confirm", json={"effectiveDate": "2026-11-16"}).status_code == 404


def test_get_one_and_unknown_is_404(client: TestClient) -> None:
    assert client.get(f"{URL}/{RAHUL}").json()["employeeCode"] == "E010"
    assert client.get(f"{URL}/999").status_code == 404


def test_update_changes_fields_with_a_row_version_check(client: TestClient) -> None:
    employee = client.get(f"{URL}/{RAHUL}").json()
    url = f"{URL}/{RAHUL}"
    change = {"branchId": MUMBAI, "designationId": 2}

    assert client.patch(url, json=change).status_code == 428  # If-Match missing
    assert client.patch(url, json=change, headers={"If-Match": '"AAAAAAAAAAA="'}).status_code == 409

    updated = client.patch(url, json=change, headers=if_match(employee))
    assert updated.status_code == 200, updated.text
    body = updated.json()
    assert body["branchName"] == "Mumbai"
    assert body["designation"] == "Service Engineer"
    assert body["employeeCode"] == "E010"  # not sent, unchanged
    history = client.get(f"{URL}/{RAHUL}/employment-history").json()
    assert history[0]["eventType"] == "Promoted"
    assert history[0]["remarks"] == "Grade none to none."


def test_update_rejects_duplicate_code_and_self_manager(client: TestClient) -> None:
    created = create(client).json()
    url = f"{URL}/{created['id']}"
    assert client.patch(url, json={"employeeCode": "E010"}, headers=if_match(created)).status_code == 400
    self_manager = client.patch(url, json={"reportingManagerId": created["id"]}, headers=if_match(created))
    assert self_manager.status_code == 400
    assert "reportingManagerId" in self_manager.json()["errors"]


def test_deactivate_and_activate(client: TestClient) -> None:
    deactivated = client.post(f"{URL}/{RAHUL}/deactivate").json()
    assert deactivated["isActive"] is False
    assert RAHUL not in [e["id"] for e in client.get(URL).json()["items"]]  # default filter is active
    activated = client.post(f"{URL}/{RAHUL}/activate").json()
    assert activated["isActive"] is True


def test_deactivate_is_blocked_while_an_active_login_exists(client: TestClient, db: Engine) -> None:
    insert_row(db, "core.app_user", id=2, username="rahul@trishul.co", cognito_sub="sub-rahul", employee_id=RAHUL)
    detail = client.get(f"{URL}/{RAHUL}").json()
    assert detail["hasLogin"] is True and detail["userId"] == 2
    blocked = client.post(f"{URL}/{RAHUL}/deactivate")
    assert blocked.status_code == 400
    assert "Deactivate the user first" in blocked.json()["detail"]


def test_form_option_lists(client: TestClient) -> None:
    assert [c["name"] for c in client.get("/api/v1/core/companies").json()] == ["Trishul"]
    assert [d["code"] for d in client.get("/api/v1/core/departments").json()] == ["SVC"]
    designations = client.get("/api/v1/core/designations").json()
    assert designations[0]["departmentId"] == DEPT


def test_preview_does_not_reserve_the_sequence(client: TestClient) -> None:
    url = f"/api/v1/core/companies/{COMPANY}/employee-code-preview"
    assert client.get(url).json()["employeeCode"] == "TT0001"
    assert client.get(url).json()["employeeCode"] == "TT0001"
    created = create(client, mobile="9876500104")
    assert created.status_code == 201, created.text
    assert created.json()["employeeCode"] == "TT0001"
    assert client.get(url).json()["employeeCode"] == "TT0002"


def test_failed_create_does_not_consume_a_code(client: TestClient) -> None:
    assert create(client, branchId=99).status_code == 400
    assert client.get(f"/api/v1/core/companies/{COMPANY}/employee-code-preview").json()["employeeCode"] == "TT0001"
    created = create(client, mobile="9876500105")
    assert created.json()["employeeCode"] == "TT0001"


def test_another_company_starts_its_own_sequence(client: TestClient, db: Engine) -> None:
    insert_row(db, "core.company", id=2, code="OTHER", legal_name="Another", employee_code_prefix="XX", is_active=True)
    insert_row(db, "core.branch", id=3, company_id=2, code="OTH", name="Other")
    create(client, mobile="9876500106")
    other = create(client, companyId=2, branchId=3, mobile="9876500107")
    assert other.status_code == 201, other.text
    assert other.json()["employeeCode"] == "XX0001"
    assert client.get(f"{URL}/{RAHUL}").json()["employeeCode"] == "E010"


def test_missing_prefix_and_exhaustion(client: TestClient, db: Engine) -> None:
    insert_row(db, "core.company", id=3, code="BARE", legal_name="Bare", is_active=True)
    insert_row(db, "core.branch", id=4, company_id=3, code="BARE", name="Bare")
    missing = create(client, companyId=3, branchId=4, mobile="9876500108")
    assert missing.status_code == 400
    assert "prefix" in missing.json()["detail"].lower()
    with Session(db) as session:
        session.execute(
            text(
                "INSERT INTO core.employee_code_sequence (company_id, employee_code_prefix, last_sequence_number) VALUES (1, 'TT', 9999)"
            )
        )
        session.commit()
    exhausted = create(client, mobile="9876500109")
    assert exhausted.status_code == 400
    assert "exhausted" in exhausted.json()["detail"].lower()
    assert client.get(f"/api/v1/core/companies/{COMPANY}/employee-code-preview").status_code == 400


def test_concurrent_creates_get_distinct_codes() -> None:
    import tempfile
    from concurrent.futures import ThreadPoolExecutor
    from pathlib import Path

    from sqlalchemy import create_engine, event
    from sqlalchemy.pool import NullPool

    from trishul_api.db.models import Base
    from trishul_api.modules.core.employees.codes import allocate_employee_code

    from .sqlite_db import insert_row

    folder = Path(tempfile.mkdtemp())
    core_file = (folder / "core.db").as_posix()
    engine = create_engine(
        f"sqlite:///{(folder / 'main.db').as_posix()}",
        poolclass=NullPool,
        connect_args={"check_same_thread": False, "timeout": 5},
    )

    @event.listens_for(engine, "connect")
    def _attach(dbapi_connection: object, _record: object) -> None:
        dbapi_connection.execute("PRAGMA busy_timeout=5000")  # type: ignore[attr-defined]
        dbapi_connection.execute(f"ATTACH DATABASE '{core_file}' AS core")  # type: ignore[attr-defined]

    Base.metadata.create_all(
        engine,
        tables=[Base.metadata.tables["core.company"], Base.metadata.tables["core.employee_code_sequence"]],
    )
    insert_row(engine, "core.company", id=COMPANY, code="TRISHUL", legal_name="Trishul", employee_code_prefix="TT", is_active=True)

    def take(_: int) -> str:
        with Session(engine) as session:
            code = allocate_employee_code(session, COMPANY)
            session.commit()
            return code

    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = list(pool.map(take, (1, 2)))
    assert sorted(codes) == ["TT0001", "TT0002"]

