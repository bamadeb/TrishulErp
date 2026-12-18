"""Performance appraisal routes. Permission checks also run inside the service."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response

from trishul_api.auth import CurrentUserDep, DbSession, require_permission
from trishul_api.modules.hr.performance.service import PERFORMANCE_PERMISSIONS, PerformanceService

router = APIRouter(
    prefix="/hr/performance",
    tags=["performance"],
    dependencies=[Depends(require_permission(*PERFORMANCE_PERMISSIONS))],
)


def get_service(db: DbSession) -> PerformanceService:
    return PerformanceService(db)


Service = Annotated[PerformanceService, Depends(get_service)]


def _filters(
    cycle_id: Annotated[int | None, Query(alias="cycleId")] = None,
    department_id: Annotated[int | None, Query(alias="departmentId")] = None,
    stage: Annotated[str | None, Query()] = None,
    search: Annotated[str | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=100)] = 25,
    mine: Annotated[str | None, Query()] = None,
    goal_status: Annotated[str | None, Query(alias="goalStatus")] = None,
) -> dict[str, Any]:
    return {
        "cycleId": cycle_id,
        "departmentId": department_id,
        "stage": stage,
        "search": search,
        "page": page,
        "pageSize": page_size,
        "mine": mine,
        "goalStatus": goal_status,
    }


Filters = Annotated[dict[str, Any], Depends(_filters)]


@router.get("/dashboard")
def performance_dashboard(actor: CurrentUserDep, service: Service, filters: Filters) -> dict[str, Any]:
    return service.dashboard(actor, filters)


@router.get("/cycles")
def performance_cycles(actor: CurrentUserDep, service: Service) -> dict[str, Any]:
    return service.cycles(actor)


@router.post("/cycles")
def performance_save_cycle(actor: CurrentUserDep, service: Service, body: dict[str, Any]) -> dict[str, Any]:
    return service.save_cycle(actor, body)


@router.post("/cycles/eligibility")
def performance_cycle_eligibility(actor: CurrentUserDep, service: Service, body: dict[str, Any]) -> dict[str, Any]:
    return service.eligibility(actor, body)


@router.get("/cycles/{cycle_id}")
def performance_cycle_detail(actor: CurrentUserDep, service: Service, cycle_id: int) -> dict[str, Any]:
    return service.cycle_detail(actor, cycle_id)


@router.post("/cycles/{cycle_id}/publish")
def performance_publish(actor: CurrentUserDep, service: Service, cycle_id: int) -> dict[str, Any]:
    return service.publish_cycle(actor, cycle_id)


@router.post("/cycles/{cycle_id}/close")
def performance_close(actor: CurrentUserDep, service: Service, cycle_id: int) -> dict[str, Any]:
    return service.close_cycle(actor, cycle_id)


@router.get("/employees")
def performance_employees(actor: CurrentUserDep, service: Service, filters: Filters) -> dict[str, Any]:
    return service.employees(actor, filters)


@router.get("/employees/{member_id}")
def performance_detail(actor: CurrentUserDep, service: Service, member_id: int) -> dict[str, Any]:
    return service.detail(actor, member_id)


@router.get("/goals/board")
def performance_goal_board(actor: CurrentUserDep, service: Service, filters: Filters) -> dict[str, Any]:
    return service.goal_board(actor, filters)


@router.post("/goals")
def performance_goal(actor: CurrentUserDep, service: Service, body: dict[str, Any]) -> dict[str, Any]:
    return service.save_goal_library(actor, body)


@router.post("/employees/{member_id}/goal")
def performance_save_assigned_goal(actor: CurrentUserDep, service: Service, member_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.save_assigned_goal(actor, member_id, body)


@router.post("/employees/{member_id}/goals")
def performance_assign_goals(actor: CurrentUserDep, service: Service, member_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.save_goals(actor, member_id, body)


@router.post("/employees/{member_id}/confirm")
def performance_confirm(actor: CurrentUserDep, service: Service, member_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.confirm_goals(actor, member_id, body)


@router.post("/employees/{member_id}/self")
def performance_self(actor: CurrentUserDep, service: Service, member_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.save_self(actor, member_id, body)


@router.post("/employees/{member_id}/manager")
def performance_manager(actor: CurrentUserDep, service: Service, member_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.save_manager(actor, member_id, body)


@router.post("/employees/{member_id}/hod")
def performance_hod(actor: CurrentUserDep, service: Service, member_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.save_hod(actor, member_id, body)


@router.post("/employees/{member_id}/calibrate")
def performance_calibrate(actor: CurrentUserDep, service: Service, member_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.calibrate(actor, member_id, body)


@router.post("/employees/{member_id}/approve")
def performance_approve(actor: CurrentUserDep, service: Service, member_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.approve(actor, member_id, body)


@router.post("/approve-bulk")
def performance_approve_bulk(actor: CurrentUserDep, service: Service, body: dict[str, Any]) -> dict[str, Any]:
    return service.approve_bulk(actor, body)


@router.post("/employees/{member_id}/letter")
def performance_letter(actor: CurrentUserDep, service: Service, member_id: int) -> dict[str, Any]:
    return service.publish_letter(actor, member_id)


@router.get("/employees/{member_id}/letter.pdf")
def performance_letter_pdf(actor: CurrentUserDep, service: Service, member_id: int) -> Response:
    return Response(service.letter_pdf(actor, member_id), media_type="application/pdf")


@router.post("/employees/{member_id}/development")
def performance_development(actor: CurrentUserDep, service: Service, member_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.save_development(actor, member_id, body)


@router.post("/employees/{member_id}/send-back")
def performance_send_back(actor: CurrentUserDep, service: Service, member_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.send_back(actor, member_id, body)


@router.get("/reports")
def performance_reports(actor: CurrentUserDep, service: Service, filters: Filters) -> dict[str, Any]:
    return service.reports(actor, filters)


@router.get("/reports/export")
def performance_export(actor: CurrentUserDep, service: Service, filters: Filters) -> Response:
    report = service.reports(actor, filters)
    lines = ["section,label,value"]
    for key, rows in report.items():
        for row in rows:
            lines.append(f"{key},{row.get('label')},{row.get('value')}")
    return Response("\n".join(lines), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=performance-report.csv"})


@router.get("/settings")
def performance_settings(actor: CurrentUserDep, service: Service) -> dict[str, Any]:
    return service.settings(actor)


@router.post("/settings")
def performance_save_settings(actor: CurrentUserDep, service: Service, body: dict[str, Any]) -> dict[str, Any]:
    return service.save_settings(actor, body)
