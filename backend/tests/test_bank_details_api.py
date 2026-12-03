"""Bank detail workflow through the API."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from trishul_api.auth import get_current_user, get_db
from trishul_api.config import Settings
from trishul_api.db import set_audit_context
from trishul_api.main import create_app

from .conftest import make_user
from .sqlite_db import insert_row, sqlite_engine

TABLES = [
    "core.app_user",
    "core.employee",
    "core.attachment",
    "core.notification",
    "core.status_history",
    "core.audit_log",
    "hr.department",
    "hr.designation",
    "hr.employee_profile",
]
URL = "/api/v1/hr/bank-details"


@pytest.fixture
def db() -> Engine:
    engine = sqlite_engine(TABLES)
    insert_row(engine, "core.app_user", id=1, username="hr@trishul.co", cognito_sub="sub-hr", employee_id=5)
    insert_row(engine, "hr.department", id=1, code="SVC", name="Service")
    insert_row(engine, "hr.designation", id=1, code="EXE", name="Executive", department_id=1)
    insert_row(
        engine,
        "core.employee",
        id=5,
        employee_code="EMP0005",
        first_name="Padmalochan",
        last_name="Pradhan",
        employee_type="Permanent",
        status="Active",
        company_id=1,
        branch_id=1,
        department_id=1,
        designation_id=1,
    )
    return engine


def _client(settings: Settings, db: Engine, employee_id: int | None, permissions: frozenset[str]) -> Iterator[TestClient]:
    app = create_app(settings, engine=db)
    api = app.state.api_v1
    api.dependency_overrides[get_current_user] = lambda: make_user(
        id=1, employee_id=employee_id, permissions=permissions, branch_ids=None, principal_ids=None
    )

    def session() -> Iterator[Session]:
        with Session(db, expire_on_commit=False) as current:
            set_audit_context(current, user_id=1, source="Web", ip_address="127.0.0.1")
            yield current

    api.dependency_overrides[get_db] = session
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


def _body() -> dict[str, object]:
    return {
        "accountHolderName": "Padmalochan Pradhan",
        "bankName": "State Bank of India",
        "bankBranch": "Bhubaneswar",
        "accountNumber": "12345678901",
        "confirmAccountNumber": "12345678901",
        "ifsc": "SBIN0001234",
        "accountType": "Savings",
        "confirmed": True,
    }


def test_employee_saves_submits_and_hr_approves_without_exposing_the_account(settings: Settings, db: Engine) -> None:
    employee = _client(settings, db, 5, frozenset())
    mine = next(employee)
    assert mine.get(f"{URL}/me").json()["status"] == "Pending Initiation"
    saved = mine.put(f"{URL}/me", json=_body())
    assert saved.status_code == 200, saved.text
    proof = mine.post(
        f"{URL}/me/proof",
        files={"file": ("cheque.png", b"\x89PNG\r\n\x1a\n" + b"0" * 20, "image/png")},
    )
    assert proof.status_code == 200, proof.text
    submitted = mine.post(
        f"{URL}/me/submit", headers={"If-Match": f'"{proof.json()["rowVersion"]}"'}, json=_body()
    )
    assert submitted.status_code == 200, submitted.text
    assert submitted.json()["status"] == "To Be Reviewed"
    assert submitted.json()["accountNumber"] == "12345678901"
    mine.app.state.api_v1.dependency_overrides[get_current_user] = lambda: make_user(
        id=2, employee_id=9, permissions=frozenset({"core.employee.manage"}), branch_ids=None, principal_ids=None
    )
    listed = mine.get(URL)
    assert listed.status_code == 200, listed.text
    assert listed.json()["items"][0]["accountNumberMasked"] == "******8901"
    assert "12345678901" not in listed.text
    approved = mine.post(f"{URL}/5/decide", json={"action": "approve", "remarks": "Checked"})
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "Approved"
    assert approved.json()["payrollEligible"] is True
    assert "12345678901" not in approved.text
    with Session(db) as session:
        history = session.execute(text("select to_status from core.status_history order by id")).scalars().all()
    assert "Approved" in history
    employee.close()


def test_return_requires_remarks_and_allows_resubmit(settings: Settings, db: Engine) -> None:
    employee = _client(settings, db, 5, frozenset())
    mine = next(employee)
    saved = mine.put(f"{URL}/me", json=_body())
    proof = mine.post(
        f"{URL}/me/proof",
        files={"file": ("cheque.png", b"\x89PNG\r\n\x1a\n" + b"0" * 20, "image/png")},
    )
    mine.post(f"{URL}/me/submit", headers={"If-Match": f'"{proof.json()["rowVersion"]}"'}, json=_body())
    mine.app.state.api_v1.dependency_overrides[get_current_user] = lambda: make_user(
        id=2, employee_id=9, permissions=frozenset({"hr.salary_component.manage"}), branch_ids=None, principal_ids=None
    )
    missing = mine.post(f"{URL}/5/decide", json={"action": "return"})
    assert missing.status_code == 400
    returned = mine.post(f"{URL}/5/decide", json={"action": "return", "remarks": "Branch name is incomplete"})
    assert returned.status_code == 200, returned.text
    assert returned.json()["status"] == "Returned for Correction"
    mine.app.state.api_v1.dependency_overrides[get_current_user] = lambda: make_user(
        id=1, employee_id=5, permissions=frozenset(), branch_ids=None, principal_ids=None
    )
    current = mine.get(f"{URL}/me").json()
    assert current["canEdit"] is True
    assert current["remarks"] == "Branch name is incomplete"
    employee.close()


def test_dummy_bank_details_are_blocked_from_payment() -> None:
    from trishul_api.common.errors import ApiError
    from trishul_api.modules.hr.payroll.bank_service import (
        TEST_DATA_REMARK,
        assert_bank_transfer_allowed,
        payroll_bank_ready,
    )

    assert payroll_bank_ready("Approved", TEST_DATA_REMARK, "dev") is True
    assert payroll_bank_ready("Approved", TEST_DATA_REMARK, "prod") is False
    assert payroll_bank_ready("Approved", None, "prod") is True
    with pytest.raises(ApiError, match="TEST DATA"):
        assert_bank_transfer_allowed(TEST_DATA_REMARK)
    assert_bank_transfer_allowed("Branch name is incomplete") is None
