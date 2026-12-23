"""Team Management. Scope is resolved on the server for every call."""

from typing import Annotated

from datetime import date

from fastapi import APIRouter, Depends, Path, Query

from trishul_api.auth import CurrentUserDep, DbSession, require_permission
from trishul_api.common.errors import NOT_FOUND_RESPONSE
from trishul_api.modules.hr.team.schemas import (
    RecruitmentApprovalDetail,
    RecruitmentDecisionIn,
    RecruitmentDecisionOut,
    ReopeningDecisionOut,
    TeamDirectory,
    TeamEmployeeDetail,
    TeamOverview,
    TeamPending,
)
from trishul_api.modules.hr.team.service import TeamService

router = APIRouter(prefix="/hr/team", tags=["team"])


def _service(db: DbSession) -> TeamService:
    return TeamService(db)


CAN_DASHBOARD = [Depends(require_permission("hr.team.dashboard.view"))]
CAN_DIRECTORY = [Depends(require_permission(
    "hr.team.directory.view", "hr.team.hierarchy.view", "hr.team.attendance.view", "hr.team.employee.view",
))]
CAN_PENDING = [Depends(require_permission("hr.team.approvals.view", "hr.team.leave.view"))]


@router.get("/overview", summary="Team strength and today's attendance for the signed-in scope", dependencies=CAN_DASHBOARD)
def team_overview(actor: CurrentUserDep, db: DbSession) -> TeamOverview:
    return _service(db).overview(actor)


@router.get("/directory", summary="Employees inside the signed-in team scope", dependencies=CAN_DIRECTORY)
def team_directory(
    actor: CurrentUserDep,
    db: DbSession,
    search: Annotated[str | None, Query()] = None,
    department_id: Annotated[int | None, Query(alias="departmentId")] = None,
    branch_id: Annotated[int | None, Query(alias="branchId")] = None,
    designation_id: Annotated[int | None, Query(alias="designationId")] = None,
    manager_id: Annotated[int | None, Query(alias="managerId")] = None,
    team_id: Annotated[int | None, Query(alias="teamId")] = None,
    status: Annotated[str | None, Query()] = None,
    page: Annotated[int, Query()] = 1,
    page_size: Annotated[int, Query(alias="pageSize")] = 20,
) -> TeamDirectory:
    return _service(db).directory(
        actor,
        search=search,
        department_id=department_id,
        branch_id=branch_id,
        designation_id=designation_id,
        manager_id=manager_id,
        team_id=team_id,
        status=status,
        page=page,
        page_size=page_size,
    )


@router.get("/employees/{employeeId}", summary="One employee and the reporting chain inside the signed-in scope", dependencies=CAN_DIRECTORY, responses=NOT_FOUND_RESPONSE)
def team_employee(employee_id: Annotated[int, Path(alias="employeeId")], actor: CurrentUserDep, db: DbSession) -> TeamEmployeeDetail:
    return _service(db).employee(actor, employee_id)


@router.get("/pending", summary="Pending leave, regularization, selection and rehire approvals in the signed-in scope", dependencies=CAN_PENDING)
def team_pending(
    actor: CurrentUserDep,
    db: DbSession,
    search: Annotated[str | None, Query()] = None,
    department_id: Annotated[int | None, Query(alias="departmentId")] = None,
    status: Annotated[str | None, Query()] = None,
    date_from: Annotated[date | None, Query(alias="dateFrom")] = None,
    date_to: Annotated[date | None, Query(alias="dateTo")] = None,
    page: Annotated[int, Query()] = 1,
    page_size: Annotated[int, Query(alias="pageSize")] = 10,
) -> TeamPending:
    return _service(db).pending(
        actor,
        search=search,
        department_id=department_id,
        status=status,
        date_from=date_from,
        date_to=date_to,
        page=page,
        page_size=page_size,
    )


@router.get("/pending/recruitment/{selectionId}", summary="One selection waiting for the department head", dependencies=CAN_PENDING, responses=NOT_FOUND_RESPONSE)
def team_recruitment_approval(selection_id: Annotated[int, Path(alias="selectionId")], actor: CurrentUserDep, db: DbSession) -> RecruitmentApprovalDetail:
    return _service(db).recruitment_detail(actor, selection_id)


@router.post("/pending/recruitment/{selectionId}/decision", summary="Department head decides a selection", dependencies=CAN_PENDING, responses=NOT_FOUND_RESPONSE)
def team_recruitment_decision(
    selection_id: Annotated[int, Path(alias="selectionId")],
    body: RecruitmentDecisionIn,
    actor: CurrentUserDep,
    db: DbSession,
) -> RecruitmentDecisionOut:
    return _service(db).decide_recruitment(actor, selection_id, body.action, body.remarks)


@router.post("/pending/reopening/{applicationId}/decision", summary="HR approves or rejects a candidate reopening request", dependencies=CAN_PENDING, responses=NOT_FOUND_RESPONSE)
def team_reopening_decision(
    application_id: Annotated[int, Path(alias="applicationId")],
    body: RecruitmentDecisionIn,
    actor: CurrentUserDep,
    db: DbSession,
) -> ReopeningDecisionOut:
    return _service(db).decide_reopen(actor, application_id, body.action, body.remarks)
