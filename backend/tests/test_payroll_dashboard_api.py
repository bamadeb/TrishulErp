"""Payroll dashboard counts come from saved rows (SQLite)."""

from collections.abc import Iterator
from datetime import date, datetime, timedelta
from decimal import Decimal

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

TABLES = [
    "core.app_user",
    "core.employee",
    "core.system_setting",
    "hr.department",
    "hr.designation",
    "hr.employee_profile",
    "hr.salary_component",
    "hr.salary_structure",
    "hr.salary_structure_line",
    "hr.salary_template",
    "hr.salary_template_assignment",
    "hr.salary_template_designation",
    "hr.salary_template_grade",
    "hr.payroll_run",
    "hr.payslip",
]
URL = "/api/v1/hr/payroll-dashboard"
VIEW = frozenset({"core.employee.view", "hr.salary_component.manage"})


@pytest.fixture
def db() -> Engine:
    engine = sqlite_engine(TABLES)
    insert_row(engine, "core.app_user", id=1, username="hr@trishul.co", cognito_sub="sub-hr")
    insert_row(engine, "hr.department", id=1, code="SVC", name="Service")
    insert_row(engine, "hr.designation", id=1, code="STL", name="Service Team Lead", department_id=1)
    insert_row(
        engine,
        "core.employee",
        id=5,
        employee_code="TT000005",
        first_name="Padma",
        last_name="Lochan",
        employee_type="Permanent",
        status="Active",
        company_id=1,
        branch_id=1,
        department_id=1,
        designation_id=1,
    )
    insert_row(
        engine,
        "core.employee",
        id=6,
        employee_code="TT000006",
        first_name="Chinmay",
        last_name="Behera",
        employee_type="Permanent",
        status="Active",
        company_id=1,
        branch_id=1,
        department_id=1,
        designation_id=1,
    )
    pending = insert_row(
        engine,
        "hr.salary_structure",
        employee_id=5,
        effective_from=date(2026, 12, 1),
        annual_ctc=Decimal("120000.00"),
        monthly_gross=Decimal("10000.00"),
        approval_status="Pending Approval",
        submitted_at=datetime(2026, 12, 1, 6, 30),
    )
    approved = insert_row(
        engine,
        "hr.salary_structure",
        employee_id=6,
        effective_from=date(2026, 4, 1),
        annual_ctc=Decimal("240000.00"),
        monthly_gross=Decimal("20000.00"),
        approval_status="Approved",
    )
    deduction = insert_row(
        engine,
        "hr.salary_component",
        code="PF",
        name="Provident Fund",
        component_type="Employee Deduction",
        calculation_type="Fixed Amount",
    )
    employer = insert_row(
        engine,
        "hr.salary_component",
        code="PF_ER",
        name="PF Employer",
        component_type="Employer Contribution",
        calculation_type="Fixed Amount",
    )
    insert_row(
        engine,
        "hr.salary_structure_line",
        salary_structure_id=approved,
        salary_component_id=deduction,
        monthly_amount=Decimal("1000.00"),
    )
    insert_row(
        engine,
        "hr.salary_structure_line",
        salary_structure_id=approved,
        salary_component_id=employer,
        monthly_amount=Decimal("800.00"),
    )
    insert_row(
        engine,
        "hr.salary_template",
        code="PD-STL",
        name="Service Team Lead",
        template_type="Designation",
        effective_from=date(2026, 4, 1),
        approval_status="Approved",
    )
    current = date.today().replace(day=1)
    previous = (current - timedelta(days=1)).replace(day=1)
    insert_row(
        engine,
        "hr.payroll_run",
        company_id=1,
        period_month=previous,
        run_date=previous,
        status="Processed",
        total_gross=Decimal("18000.00"),
        total_deductions=Decimal("900.00"),
        total_net=Decimal("17100.00"),
    )
    assert pending
    return engine


def _client(settings: Settings, db: Engine, permissions: frozenset[str]) -> Iterator[TestClient]:
    app = create_app(settings, engine=db)
    api = app.state.api_v1
    api.dependency_overrides[get_current_user] = lambda: make_user(
        id=1, employee_id=7, permissions=permissions, branch_ids=None, principal_ids=None
    )

    def session() -> Iterator[Session]:
        with Session(db, expire_on_commit=False) as current:
            set_audit_context(current, user_id=1, source="Web", ip_address="127.0.0.1")
            yield current

    api.dependency_overrides[get_db] = session
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


@pytest.fixture
def client(settings: Settings, db: Engine) -> Iterator[TestClient]:
    yield from _client(settings, db, VIEW)


def test_dashboard_uses_saved_structures_and_blocks_payroll_until_attendance_is_locked(client: TestClient) -> None:
    response = client.get(URL)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["employees"] == 2
    assert body["pendingSalaryApprovals"] == 1
    assert body["approvedStructures"] == 1
    assert body["payrollsInProgress"] == 1
    assert body["pendingPayments"] == 0
    assert body["attendanceLocked"] is False
    assert body["fullAccess"] is True
    assert body["accessLabel"] == "Full Access"
    summary = body["summary"]
    assert summary["figuresFrom"] == "approved-structures"
    assert summary["payrollStatus"] == "Not processed"
    assert summary["monthlyGross"] == "20000.00"
    assert summary["employeeDeductions"] == "1000.00"
    assert summary["employerContributions"] == "800.00"
    assert summary["estimatedNetPay"] == "19000.00"
    assert summary["annualCtc"] == "240000.00"
    assert summary["includedInGross"] == 1
    states = {step["key"]: step["state"] for step in body["workflow"]}
    assert states["templates"] == "completed"
    assert states["assign"] == "completed"
    assert states["approve-salary"] == "pending"
    assert states["attendance"] == "pending"
    assert states["process"] == "blocked"
    assert states["payment"] == "blocked"
    kinds = {task["kind"] for task in body["tasks"]}
    assert "salary-approval" in kinds
    assert "payroll-approval" in kinds
    assert "bank-verification" in kinds
    assert "payroll-processing" not in kinds
    salary = next(task for task in body["tasks"] if task["kind"] == "salary-approval")
    assert salary["employeeName"] == "Padma Lochan"
    assert salary["canDecide"] is True
    assert salary["monthlyGross"] == "10000.00"
    assert "bankAccount" not in salary
    bank = [task for task in body["tasks"] if task["kind"] == "bank-verification"]
    assert len(bank) == 2
    assert "account" not in bank[0]["details"].lower() or "not saved" in bank[0]["details"].lower()


def test_pending_salary_filter_returns_only_the_queue(client: TestClient) -> None:
    response = client.get("/api/v1/hr/salary-structures", params={"approval": "pending", "pageSize": 20})
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert len(items) == 1
    assert items[0]["employeeCode"] == "TT000005"
    assert items[0]["approvalStatus"] == "Pending Approval"


def test_dashboard_requires_a_payroll_permission(settings: Settings, db: Engine) -> None:
    guest = _client(settings, db, frozenset())
    client = next(guest)
    response = client.get(URL)
    assert response.status_code == 403, response.text
    guest.close()
