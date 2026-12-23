"""Attendance list scope: HR sees the organization; a manager sees only their assigned team."""

from __future__ import annotations

import pytest

from trishul_api.auth.users import CurrentUser
from trishul_api.common.errors import Forbidden
from trishul_api.modules.hr.attendance.service import AttendanceService


def _actor(*, employee_id: int | None, permissions: set[str]) -> CurrentUser:
    return CurrentUser(
        id=1,
        employee_id=employee_id,
        username="tester",
        display_name="Tester",
        email=None,
        default_branch_id=None,
        roles=frozenset(),
        permissions=frozenset(permissions),
        branch_ids=None,
        principal_ids=None,
    )


class _Repo:
    def direct_report_ids(self, manager_employee_id: int) -> set[int]:
        return {21, 22} if manager_employee_id == 10 else set()


def _service() -> AttendanceService:
    service = AttendanceService.__new__(AttendanceService)
    service._repo = _Repo()  # type: ignore[assignment]
    return service


def test_hr_sees_the_organization() -> None:
    actor = _actor(employee_id=10, permissions={"core.employee.manage"})
    assert _service().visible_employee_ids(actor) is None


def test_manager_sees_self_and_direct_reports_only() -> None:
    actor = _actor(employee_id=10, permissions={"hr.team.attendance.view"})
    assert _service().visible_employee_ids(actor) == {10, 21, 22}


def test_manager_without_reports_sees_only_self() -> None:
    actor = _actor(employee_id=99, permissions={"hr.attendance.view.team"})
    assert _service().visible_employee_ids(actor) == {99}


def test_employee_cannot_open_team_lists() -> None:
    actor = _actor(employee_id=21, permissions={"ess.attendance.view", "core.employee.view"})
    with pytest.raises(Forbidden):
        _service().visible_employee_ids(actor)


def test_internal_finalization_stays_organization_wide() -> None:
    assert _service().visible_employee_ids(None) is None
