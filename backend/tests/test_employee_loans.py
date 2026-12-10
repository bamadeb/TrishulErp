"""Employee loans follow the reporting manager, then the management committee. Finance disburses."""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from trishul_api.common.errors import ApiError, Forbidden
from trishul_api.db.models import Employee, EmployeeLoan, LoanApplication
from trishul_api.modules.hr.payroll.loan_ops import LoanService
from trishul_api.modules.hr.payroll.loan_schemas import (
    LoanCommitteeDecision,
    LoanDecision,
    LoanDisbursement,
    LoanWrite,
)

from .conftest import make_user
from .sqlite_db import insert_row, sqlite_engine


@pytest.fixture
def db() -> Engine:
    engine = sqlite_engine([
        "core.app_user", "core.company", "core.state", "core.branch", "core.employee",
        "core.role", "core.user_role", "core.attachment", "core.status_history", "core.notification",
        "hr.department", "hr.designation", "hr.employee_loan", "hr.loan_application",
    ])
    insert_row(engine, "core.app_user", id=2, username="jyoti", cognito_sub="sub-jyoti", employee_id=5)
    insert_row(engine, "core.app_user", id=6, username="manager", cognito_sub="sub-manager", employee_id=6)
    insert_row(engine, "core.app_user", id=4, username="admin", cognito_sub="sub-admin", employee_id=8)
    insert_row(engine, "core.app_user", id=3, username="finance", cognito_sub="sub-finance", employee_id=9)
    insert_row(engine, "core.state", id=1, gst_state_code="21", name="Odisha")
    insert_row(engine, "core.company", id=1, code="TRI", legal_name="Trishul", fiscal_year_start_month=4)
    insert_row(engine, "core.branch", id=1, company_id=1, code="HO", name="Head office", branch_type="Head office", state_id=1)
    insert_row(engine, "hr.department", id=1, code="OPS", name="Operations")
    insert_row(engine, "hr.designation", id=1, code="EXE", name="Executive")
    insert_row(
        engine, "core.employee", id=6, employee_code="EMP006", first_name="Manoj", last_name="Das",
        employee_type="Permanent", status="Active", company_id=1, branch_id=1, department_id=1, designation_id=1,
        date_of_joining=date(2020, 1, 1),
    )
    insert_row(
        engine, "core.employee", id=5, employee_code="EMP005", first_name="Jyoti", last_name="Ranjan",
        employee_type="Permanent", status="Active", company_id=1, branch_id=1, department_id=1,
        designation_id=1, reporting_manager_id=6, date_of_joining=date(2020, 1, 1),
    )
    insert_row(
        engine, "core.employee", id=8, employee_code="EMP008", first_name="Arun", last_name="Mehta",
        employee_type="Permanent", status="Active", company_id=1, branch_id=1, department_id=1, designation_id=1,
    )
    insert_row(
        engine, "core.employee", id=9, employee_code="EMP009", first_name="Rina", last_name="Das",
        employee_type="Permanent", status="Active", company_id=1, branch_id=1, department_id=1, designation_id=1,
    )
    insert_row(engine, "core.role", id=2, code="ADMIN", name="Administrator", is_system=True)
    insert_row(engine, "core.role", id=3, code="ACCOUNTS", name="Accounts", is_system=True)
    insert_row(engine, "core.user_role", id=2, app_user_id=4, role_id=2)
    insert_row(engine, "core.user_role", id=3, app_user_id=3, role_id=3)
    return engine


def _user(**overrides):
    base = dict(roles=frozenset(), branch_ids=None, principal_ids=None, permissions=frozenset())
    base.update(overrides)
    return make_user(**base)


def _loan(**overrides) -> LoanWrite:
    data = dict(
        request_type="Loan",
        purpose="Child education",
        amount=Decimal("30000"),
        request_date=date(2026, 12, 1),
        needed_on=date(2026, 12, 20),
        installments=6,
        remarks="School fees",
    )
    data.update(overrides)
    return LoanWrite(**data)


def test_manager_recommends_committee_approves_and_finance_disburses_once(db: Engine) -> None:
    employee = _user(id=2, employee_id=5)
    manager = _user(id=6, employee_id=6)
    admin = _user(id=4, employee_id=8, roles=frozenset({"ADMIN"}))
    finance = _user(id=3, employee_id=9, roles=frozenset({"ACCOUNTS"}))
    outsider = _user(id=10, employee_id=99)
    with Session(db, expire_on_commit=False) as session:
        service = LoanService(session)
        assert service.dashboard(manager, "team").total == 0
        raised = service.create(employee, _loan(), None, None)
        assert raised.application_no.startswith("LA-2026-")
        assert raised.status == "Pending with manager"
        assert raised.manager == "Manoj Das"
        assert service.detail(manager, raised.id).can_recommend is True
        assert all(item.result == "Passed" for item in raised.checks)
        assert raised.schedule[0].amount == Decimal("5000.00")
        with pytest.raises(ApiError, match="own request"):
            service.recommend(employee, raised.id, LoanDecision(recommendation="Recommended", comments=""))
        with pytest.raises(Forbidden):
            service.detail(outsider, raised.id)
        claimant = session.get(Employee, 5)
        assert claimant is not None
        claimant.reporting_manager_id = 8
        session.flush()
        forwarded = service.recommend(manager, raised.id, LoanDecision(recommendation="Recommended", comments="Eligible"))
        assert forwarded.status == "Forwarded to committee"
        with pytest.raises(Forbidden, match="committee"):
            service.committee(manager, raised.id, LoanCommitteeDecision(approved=True, remarks="Not my step"))
        approved = service.committee(admin, raised.id, LoanCommitteeDecision(approved=True, remarks="Approved by the committee"))
        assert approved.status == "Approved"
        assert approved.can_disburse is False
        paid = service.disburse(finance, raised.id, LoanDisbursement(reference="UTR123456", paid_on=date(2026, 12, 21)))
        assert paid.status == "Disbursed"
        assert paid.schedule[0].month == "Jan 2027"
        with pytest.raises(ApiError, match="already disbursed"):
            service.disburse(finance, raised.id, LoanDisbursement(reference="UTR999", paid_on=date(2026, 12, 22)))
        assert session.scalar(select(EmployeeLoan).where(EmployeeLoan.employee_id == 5)) is not None
        with pytest.raises(ApiError, match="still open"):
            service.create(employee, _loan(request_date=date(2026, 12, 22), needed_on=date(2027, 1, 5)), None, None)


def test_loan_limits_and_salary_advance_are_separate(db: Engine) -> None:
    employee = _user(id=2, employee_id=5)
    with Session(db, expire_on_commit=False) as session:
        service = LoanService(session)
        with pytest.raises(ApiError, match="30000"):
            service.create(employee, _loan(amount=Decimal("30001")), None, None)
        with pytest.raises(ApiError, match="six"):
            service.create(employee, _loan(installments=7), None, None)
        with pytest.raises(ApiError, match="seven days"):
            service.create(employee, _loan(needed_on=date(2026, 12, 3)), None, None)
        person = session.get(Employee, 5)
        assert person is not None
        person.employee_type = "Contract"
        session.flush()
        with pytest.raises(ApiError, match="permanent"):
            service.create(employee, _loan(), None, None)
        person.employee_type = "Permanent"
        session.flush()
        advance = service.create(
            employee,
            _loan(request_type="Salary advance", purpose="Personal", amount=Decimal("40000"), installments=None),
            None,
            None,
        )
        assert advance.application_no.startswith("SA-2026-")
        assert any(item.result == "Requires verification" for item in advance.checks)
        saved = session.get(LoanApplication, advance.id)
        assert saved is not None
        assert saved.manager_employee_id == 6


def test_policy_reads_the_employee_record(db: Engine) -> None:
    employee = _user(id=2, employee_id=5)
    with Session(db, expire_on_commit=False) as session:
        service = LoanService(session)
        policy = service.policy(employee)
        assert policy.eligible is True
        assert policy.maximum_amount == Decimal("30000")
        assert policy.max_installments == 6
        assert policy.illustrative_emi == Decimal("5000.00")
        assert policy.effective_on is None
        assert all(item.result == "Eligible" for item in policy.checks)
        person = session.get(Employee, 5)
        assert person is not None
        person.employee_type = "Contract"
        person.status = "Notice"
        session.flush()
        blocked = service.policy(employee)
        assert blocked.eligible is False
        by_label = {item.label: item.result for item in blocked.checks}
        assert by_label["Employment type"] == "Not eligible"
        assert by_label["Payroll status"] == "Not eligible"
        assert "Contract" in next(item.detail for item in blocked.checks if item.label == "Employment type")
