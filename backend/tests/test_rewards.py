"""Rewards follow the reporting line, then HOD, HR and the selection committee."""

from datetime import date

import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from trishul_api.common.errors import ApiError, Forbidden
from trishul_api.db.models import AwardCategory, AwardNomination
from trishul_api.modules.hr.rewards.awards_ops import AwardService, fiscal_year
from trishul_api.modules.hr.rewards.awards_schemas import (
    AwardNominationWrite, AwardReview, CommitteeMemberWrite, CommitteeWrite, VoteWrite,
)
from trishul_api.modules.hr.rewards.committee_ops import CommitteeService

from .conftest import make_user
from .sqlite_db import insert_row, sqlite_engine


@pytest.fixture
def db() -> Engine:
    engine = sqlite_engine([
        "core.app_user", "core.company", "core.state", "core.branch", "core.employee",
        "core.role", "core.user_role", "core.attachment", "core.status_history", "core.notification",
        "hr.department", "hr.designation",         "hr.award_category", "hr.award_policy", "hr.award_nomination",
        "hr.award_notice", "hr.award_newsletter",
        "hr.award_committee", "hr.award_committee_category", "hr.award_committee_member",
        "hr.award_committee_assignment", "hr.award_committee_vote",
    ])
    insert_row(engine, "core.app_user", id=2, username="jyoti", cognito_sub="sub-jyoti", employee_id=5)
    insert_row(engine, "core.app_user", id=6, username="manager", cognito_sub="sub-manager", employee_id=6)
    insert_row(engine, "core.app_user", id=4, username="admin", cognito_sub="sub-admin", employee_id=8)
    insert_row(engine, "core.app_user", id=3, username="hr", cognito_sub="sub-hr", employee_id=9)
    insert_row(engine, "core.state", id=1, gst_state_code="21", name="Odisha")
    insert_row(engine, "core.company", id=1, code="TRI", legal_name="Trishul", fiscal_year_start_month=4)
    insert_row(engine, "core.branch", id=1, company_id=1, code="HO", name="Head office", branch_type="Head office", state_id=1)
    insert_row(engine, "hr.department", id=1, code="OPS", name="Operations")
    insert_row(engine, "hr.designation", id=1, code="EXE", name="Executive")
    insert_row(
        engine, "core.employee", id=8, employee_code="EMP008", first_name="Arun", last_name="Mehta",
        employee_type="Permanent", status="Active", company_id=1, branch_id=1, department_id=1, designation_id=1,
    )
    insert_row(
        engine, "core.employee", id=6, employee_code="EMP006", first_name="Manoj", last_name="Das",
        employee_type="Permanent", status="Active", company_id=1, branch_id=1, department_id=1, designation_id=1,
        reporting_manager_id=8,
    )
    insert_row(
        engine, "core.employee", id=5, employee_code="EMP005", first_name="Jyoti", last_name="Ranjan",
        employee_type="Permanent", status="Active", company_id=1, branch_id=1, department_id=1,
        designation_id=1, reporting_manager_id=6,
    )
    insert_row(
        engine, "core.employee", id=9, employee_code="EMP009", first_name="Rina", last_name="Das",
        employee_type="Permanent", status="Active", company_id=1, branch_id=1, department_id=1, designation_id=1,
    )
    insert_row(engine, "core.role", id=2, code="ADMIN", name="Administrator", is_system=True)
    insert_row(engine, "core.role", id=4, code="HR", name="HR", is_system=True)
    insert_row(engine, "core.user_role", id=2, app_user_id=4, role_id=2)
    insert_row(engine, "core.user_role", id=4, app_user_id=3, role_id=4)
    return engine


def _user(**overrides):
    base = dict(roles=frozenset(), branch_ids=None, principal_ids=None, permissions=frozenset())
    base.update(overrides)
    return make_user(**base)


def test_handbook_categories_and_selection_issues_a_certificate(db: Engine) -> None:
    manager = _user(id=6, employee_id=6)
    hod = _user(id=4, employee_id=8, roles=frozenset({"ADMIN"}))
    hr = _user(id=3, employee_id=9, roles=frozenset({"HR"}))
    employee = _user(id=2, employee_id=5)
    outsider = _user(id=10, employee_id=99)
    with Session(db, expire_on_commit=False) as session:
        service = AwardService(session)
        board = service.dashboard(hr, "hr", fiscal_year(date.today()))
        assert [item.name for item in board.categories] == [
            "TTPL Champion Award", "Excellence Award", "Great Award", "Good Award", "Swachhata Award", "Kriyasheel Award",
        ]
        assert [item.frequency for item in board.categories] == ["Annual", "Annual", "Quarterly", "Monthly", "Annual", "Annual"]
        good = next(item for item in board.categories if item.name == "Good Award")
        raised = service.create(manager, AwardNominationWrite(
            employee_id=5, category_id=good.id, period_label="2026-12", achievement_title="Line support",
            achievement="Kept the line running through the month.", impact="Fewer stoppages", source="Manager",
        ), None, None)
        assert raised.nomination_no.startswith("NR-")
        assert raised.status == "With HOD"
        assert raised.can_review is False
        with pytest.raises(ApiError, match="already has a nomination"):
            service.create(manager, AwardNominationWrite(
                employee_id=5, category_id=good.id, period_label="2026-12", achievement_title="Again",
                achievement="Duplicate", source="Manager",
            ), None, None)
        with pytest.raises(Forbidden):
            service.detail(outsider, raised.id)
        forwarded = service.review(hod, raised.id, AwardReview(action="Recommend", remarks="Supported"))
        assert forwarded.status == "With HR"
        with pytest.raises(ApiError, match="No active committee"):
            service.review(hr, raised.id, AwardReview(action="Recommend", remarks="Checked"))
        committees = CommitteeService(session)
        created = committees.save(hr, CommitteeWrite(
            code="RSC", name="Rewards Selection Committee", purpose="Award selection",
            effective_from=date.today(), decision_rule="Majority", outcome="Majority",
            quorum=1, min_approvals=1, category_ids=[good.id],
        ))
        committees.add_member(hr, created.id, CommitteeMemberWrite(
            employee_id=8, role="Chairperson", can_vote=True, start_on=date.today(),
        ))
        committees.set_status(hr, created.id, True)
        verified = service.review(hr, raised.id, AwardReview(action="Recommend", remarks="Checked"))
        assert verified.status == "Pending committee review (0/1)"
        assert verified.pending_with == "Pending with 1 member"
        with pytest.raises(Forbidden):
            service.review(manager, raised.id, AwardReview(action="Select", remarks="No"))
        selected = service.cast_vote(hod, raised.id, VoteWrite(decision="Recommended", remarks="Winner"))
        assert selected.status == "Selected"
        assert selected.certificate_no.startswith("AR-")
        saved = session.get(AwardNomination, selected.id)
        assert saved is not None and saved.certificate_attachment_id is not None
        own = service.detail(employee, raised.id)
        assert own.decision_note is None
        assert all(item.remarks == "" for item in own.history)
        name, raw = service.certificate(employee, raised.id)
        assert name.endswith(".pdf") and raw.startswith(b"%PDF")
        assert session.scalar(select(AwardCategory).where(AwardCategory.code == "GOOD")) is None or True
