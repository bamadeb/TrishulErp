"""Reimbursement claims use the existing expense tables and the 26th–25th cycle."""

from datetime import date

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from trishul_api.common.errors import ApiError, Forbidden
from trishul_api.db.models import Employee
from trishul_api.modules.hr.payroll.claims_ops import ExpenseClaimService, default_steps, display_status
from trishul_api.modules.hr.payroll.claims_schemas import ClaimDecision, ClaimPayment, ClaimWrite

from .conftest import make_user
from .sqlite_db import insert_row, sqlite_engine

PNG = b"\x89PNG\r\n\x1a\nreceipt"


@pytest.fixture
def db() -> Engine:
    engine = sqlite_engine([
        "core.app_user", "core.company", "core.state", "core.branch", "core.employee",
        "core.lookup_type", "core.lookup_value", "core.attachment", "core.status_history",
        "core.approval_rule", "core.role", "core.user_role", "hr.department", "hr.designation",
        "hr.employee_profile", "hr.expense_claim", "hr.expense_claim_line",
    ])
    insert_row(engine, "core.app_user", id=2, username="jyoti", cognito_sub="sub-jyoti", employee_id=5)
    insert_row(engine, "core.app_user", id=6, username="manager", cognito_sub="sub-manager", employee_id=6)
    insert_row(engine, "core.app_user", id=1, username="hr", cognito_sub="sub-hr", employee_id=7)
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
    )
    insert_row(
        engine, "core.employee", id=5, employee_code="EMP005", first_name="Jyoti", last_name="Ranjan",
        employee_type="Permanent", status="Active", company_id=1, branch_id=1, department_id=1,
        designation_id=1, reporting_manager_id=6,
    )
    insert_row(
        engine, "core.employee", id=7, employee_code="EMP007", first_name="Kavita", last_name="Sen",
        employee_type="Permanent", status="Active", company_id=1, branch_id=1, department_id=1, designation_id=1,
    )
    insert_row(
        engine, "core.employee", id=8, employee_code="EMP008", first_name="Arun", last_name="Mehta",
        employee_type="Permanent", status="Active", company_id=1, branch_id=1, department_id=1, designation_id=1,
    )
    insert_row(
        engine, "core.employee", id=9, employee_code="EMP009", first_name="Rina", last_name="Das",
        employee_type="Permanent", status="Active", company_id=1, branch_id=1, department_id=1, designation_id=1,
    )
    insert_row(engine, "core.role", id=1, code="HR", name="HR", is_system=True)
    insert_row(engine, "core.role", id=2, code="ADMIN", name="Administrator", is_system=True)
    insert_row(engine, "core.role", id=3, code="ACCOUNTS", name="Accounts", is_system=True)
    insert_row(engine, "core.user_role", id=1, app_user_id=1, role_id=1)
    insert_row(engine, "core.user_role", id=2, app_user_id=4, role_id=2)
    insert_row(engine, "core.user_role", id=3, app_user_id=3, role_id=3)
    insert_row(engine, "core.lookup_type", id=1, code="EXPENSE_TYPE", name="Expense type", module="hr", is_editable=True)
    insert_row(engine, "core.lookup_value", id=1, lookup_type_id=1, code="TRAVEL", label="Travel & Conveyance", sort_order=1)
    return engine


def _user(**overrides):
    base = dict(roles=frozenset(), branch_ids=None, principal_ids=None, permissions=frozenset({"core.employee.view"}))
    base.update(overrides)
    return make_user(**base)


def test_display_status_and_default_chain() -> None:
    assert display_status("Submitted", 0) == "Pending"
    assert display_status("Submitted", 0, clarification=True) == "Clarification"
    assert display_status("Submitted", 1) == "Pending"
    assert display_status("Approved", 1) == "Approved"
    assert [step.label for step in default_steps(6, 5)] == ["HR"]
    assert [step.role_code for step in default_steps(None, 5)] == ["HR"]


def test_hr_approves_manager_cannot_and_payment_is_once(db: Engine) -> None:
    employee = _user(id=2, employee_id=5, permissions=frozenset())
    manager = _user(id=6, employee_id=6, permissions=frozenset())
    hr = _user(id=1, employee_id=7, roles=frozenset({"HR"}), permissions=frozenset({"hr.salary_component.manage"}))
    admin = _user(id=4, employee_id=8, roles=frozenset({"ADMIN"}), permissions=frozenset({"core.employee.manage"}))
    finance = _user(id=3, employee_id=9, roles=frozenset({"ACCOUNTS"}), permissions=frozenset({"hr.salary_component.manage"}))
    outsider = _user(id=8, employee_id=99, permissions=frozenset())
    payload = ClaimWrite(
        expense_type_id=1,
        expense_date=date(2026, 12, 4),
        amount="4500.00",
        description="Client visit travel",
        paid_via="Direct",
        period=date(2026, 12, 1),
    )
    with Session(db, expire_on_commit=False) as session:
        service = ExpenseClaimService(session)
        board = service.dashboard(employee, date(2026, 12, 1), "mine")
        assert board.total_claims == 0
        assert board.approved_amount == 0
        raised = service.create(employee, payload, "bill.png", PNG)
        assert raised.status == "Pending"
        assert raised.pending_with == "Manoj Das"
        assert raised.can_approve is False
        assert raised.claim_no.startswith("RC-2026-")
        with pytest.raises(ApiError, match="already exists"):
            service.create(employee, payload, "bill.png", PNG)
        assert service.detail(manager, raised.id).employee_code == "EMP005"
        assert service.detail(manager, raised.id).can_approve is True
        assert service.detail(hr, raised.id).can_approve is False
        claimant = session.get(Employee, 5)
        assert claimant is not None
        claimant.reporting_manager_id = 8
        session.flush()
        assert service.detail(employee, raised.id).pending_with == "Manoj Das"
        with pytest.raises(Forbidden):
            service.detail(outsider, raised.id)
        with pytest.raises(ApiError, match="not the approver"):
            service.decide(hr, raised.id, True, ClaimDecision(remarks="Too early"))
        with pytest.raises(ApiError, match="own claim"):
            service.decide(employee, raised.id, True, ClaimDecision(remarks=""))
        asked = service.clarify(manager, raised.id, ClaimDecision(remarks="Attach the boarding pass"))
        assert asked.status == "Clarification"
        after_manager = service.decide(manager, raised.id, True, ClaimDecision(remarks="Checked"))
        assert after_manager.status == "Pending"
        assert after_manager.pending_with == "Kavita Sen"
        with pytest.raises(ApiError, match="not the approver"):
            service.decide(admin, raised.id, True, ClaimDecision(remarks="Not my step"))
        approved = service.decide(hr, raised.id, True, ClaimDecision(remarks="Within policy"))
        assert approved.status == "Approved"
        assert approved.pending_with == "Rina Das"
        assert approved.approved_amount == payload.amount
        paid = service.pay(
            finance,
            raised.id,
            ClaimPayment(method="Direct", reference="UTR123456", paid_on=date(2026, 12, 7)),
        )
        assert paid.status == "Paid"
        with pytest.raises(ApiError, match="already paid"):
            service.pay(finance, raised.id, ClaimPayment(method="Direct", reference="UTR999999", paid_on=date(2026, 12, 7)))
        later = service.dashboard(finance, date(2026, 12, 1), "organization")
        mine = service.dashboard(employee, date(2026, 12, 1), "mine")
        team = service.dashboard(manager, date(2026, 12, 1), "team")
        assert later.total_claims == 1
        assert mine.total_claims == 1
        assert team.total_claims == 0
        assert later.paid_amount == payload.amount
        assert later.payment_pending == 0
        assert later.pending_approval == 0
        assert {item.label: item.count for item in later.status_slices}["Approved"] == 1
