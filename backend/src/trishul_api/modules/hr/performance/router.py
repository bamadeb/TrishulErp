"""Performance appraisal routes. Permission checks also run inside the service."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Query, UploadFile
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
    designation_id: Annotated[int | None, Query(alias="designationId")] = None,
    export_format: Annotated[str | None, Query(alias="format")] = None,
) -> dict[str, Any]:
    return {
        "cycleId": cycle_id,
        "departmentId": department_id,
        "designationId": designation_id,
        "stage": stage,
        "search": search,
        "page": page,
        "pageSize": page_size,
        "mine": mine,
        "goalStatus": goal_status,
        "format": export_format,
    }


Filters = Annotated[dict[str, Any], Depends(_filters)]


@router.get("/dashboard")
def performance_dashboard(actor: CurrentUserDep, service: Service, filters: Filters) -> dict[str, Any]:
    return service.dashboard(actor, filters)


@router.get("/quarters")
def performance_quarters(
    actor: CurrentUserDep,
    service: Service,
    financial_year: Annotated[str | None, Query(alias="financialYear")] = None,
) -> dict[str, Any]:
    return service.quarters(actor, financial_year)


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


@router.get("/employees/{member_id}/masters")
def performance_employee_masters(actor: CurrentUserDep, service: Service, member_id: int) -> dict[str, Any]:
    return service.employee_masters(actor, member_id)


@router.get("/masters")
def performance_masters(
    actor: CurrentUserDep,
    service: Service,
    employee_id: Annotated[int | None, Query(alias="employeeId")] = None,
    member_id: Annotated[int | None, Query(alias="memberId")] = None,
    department_id: Annotated[int | None, Query(alias="departmentId")] = None,
    designation_id: Annotated[int | None, Query(alias="designationId")] = None,
    appraisal_type: Annotated[str | None, Query(alias="appraisalType")] = None,
    cycle_id: Annotated[int | None, Query(alias="cycleId")] = None,
) -> dict[str, Any]:
    return service.masters(
        actor,
        {
            "employeeId": employee_id,
            "memberId": member_id,
            "departmentId": department_id,
            "designationId": designation_id,
            "appraisalType": appraisal_type,
            "cycleId": cycle_id,
        },
    )


@router.get("/goals/board")
def performance_goal_board(actor: CurrentUserDep, service: Service, filters: Filters) -> dict[str, Any]:
    return service.goal_board(actor, filters)


@router.get("/approval-tracker")
def performance_approval_tracker(
    actor: CurrentUserDep,
    service: Service,
    cycle_id: Annotated[int | None, Query(alias="cycleId")] = None,
    department_id: Annotated[int | None, Query(alias="departmentId")] = None,
    stage: Annotated[str | None, Query()] = None,
    pending_with: Annotated[str | None, Query(alias="pendingWith")] = None,
    status: Annotated[str | None, Query()] = None,
    search: Annotated[str | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=100)] = 10,
) -> dict[str, Any]:
    return service.approval_tracker(
        actor,
        {
            "cycleId": cycle_id,
            "departmentId": department_id,
            "stage": stage,
            "pendingWith": pending_with,
            "status": status,
            "search": search,
            "page": page,
            "pageSize": page_size,
        },
    )


@router.get("/mine")
def performance_mine_goals(actor: CurrentUserDep, service: Service) -> dict[str, Any]:
    return service.mine_goals(actor)


@router.get("/mine/cycles")
def performance_mine_cycles(actor: CurrentUserDep, service: Service) -> dict[str, Any]:
    return service.mine_cycles(actor)


@router.get("/mine/self")
def performance_mine_self(
    actor: CurrentUserDep,
    service: Service,
    cycle_id: Annotated[int | None, Query(alias="cycleId")] = None,
) -> dict[str, Any]:
    return service.mine_self(actor, cycle_id)


@router.post("/mine/self")
def performance_save_mine_self(actor: CurrentUserDep, service: Service, body: dict[str, Any]) -> dict[str, Any]:
    return service.save_mine_self(actor, body)


@router.get("/mine/history")
def performance_mine_history(actor: CurrentUserDep, service: Service) -> dict[str, Any]:
    return service.mine_history(actor)


@router.post("/mine/kpis/{kpi_id}/evidence")
async def performance_upload_mine_evidence(
    actor: CurrentUserDep,
    service: Service,
    kpi_id: int,
    file: Annotated[UploadFile, File()],
) -> dict[str, Any]:
    raw = await file.read()
    return service.upload_mine_evidence(actor, kpi_id, file.filename or "evidence", raw)


@router.get("/mine/kpis/{kpi_id}/evidence")
def performance_download_mine_evidence(actor: CurrentUserDep, service: Service, kpi_id: int) -> Response:
    raw, name = service.download_mine_evidence(actor, kpi_id)
    return Response(raw, media_type="application/octet-stream", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/employees/{member_id}/kpis/{kpi_id}/evidence")
def performance_download_review_evidence(
    actor: CurrentUserDep, service: Service, member_id: int, kpi_id: int
) -> Response:
    raw, name = service.download_review_evidence(actor, member_id, kpi_id)
    return Response(raw, media_type="application/octet-stream", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/kpis")
def performance_kpis(actor: CurrentUserDep, service: Service, filters: Filters) -> dict[str, Any]:
    return service.kpi_board(actor, filters)


@router.get("/scorecards")
def performance_scorecards(actor: CurrentUserDep, service: Service, filters: Filters) -> dict[str, Any]:
    return service.scorecards(actor, filters)


@router.post("/scorecards")
def performance_save_scorecard(actor: CurrentUserDep, service: Service, body: dict[str, Any]) -> dict[str, Any]:
    return service.save_scorecard(actor, body)


@router.post("/scorecards/perspectives")
def performance_add_perspective(actor: CurrentUserDep, service: Service, body: dict[str, Any]) -> dict[str, Any]:
    return service.add_perspective(actor, body)


@router.post("/scorecards/perspectives/reorder")
def performance_reorder_perspectives(actor: CurrentUserDep, service: Service, body: dict[str, Any]) -> dict[str, Any]:
    return service.reorder_perspectives(actor, body)


@router.post("/scorecards/perspectives/{perspective_id}")
def performance_save_perspective(actor: CurrentUserDep, service: Service, perspective_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.save_perspective(actor, perspective_id, body)


@router.post("/scorecards/perspectives/{perspective_id}/deactivate")
def performance_deactivate_perspective(actor: CurrentUserDep, service: Service, perspective_id: int) -> dict[str, Any]:
    return service.deactivate_perspective(actor, perspective_id)


@router.post("/scorecards/perspectives/{perspective_id}/activate")
def performance_activate_perspective(actor: CurrentUserDep, service: Service, perspective_id: int) -> dict[str, Any]:
    return service.activate_perspective(actor, perspective_id)


@router.post("/scorecards/perspectives/{perspective_id}/delete")
def performance_delete_perspective(actor: CurrentUserDep, service: Service, perspective_id: int) -> dict[str, Any]:
    return service.delete_perspective(actor, perspective_id)


@router.get("/employees/{member_id}/scorecard")
def performance_employee_scorecard(actor: CurrentUserDep, service: Service, member_id: int) -> dict[str, Any]:
    return service.employee_scorecard(actor, member_id)


@router.post("/employees/{member_id}/kpis")
def performance_save_kpis(actor: CurrentUserDep, service: Service, member_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.save_kpi_achievements(actor, member_id, body)


@router.post("/goals")
def performance_goal(actor: CurrentUserDep, service: Service, body: dict[str, Any]) -> dict[str, Any]:
    return service.save_goal_library(actor, body)


@router.post("/employees/{member_id}/goal")
def performance_save_assigned_goal(actor: CurrentUserDep, service: Service, member_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.save_assigned_goal(actor, member_id, body)


@router.post("/employees/{member_id}/goals/publish")
def performance_publish_goals(actor: CurrentUserDep, service: Service, member_id: int) -> dict[str, Any]:
    return service.publish_goals(actor, member_id)


@router.post("/goals/publish")
def performance_publish_goals_bulk(actor: CurrentUserDep, service: Service, body: dict[str, Any]) -> dict[str, Any]:
    return service.publish_goals_bulk(actor, body)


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
    export_format = str(filters.get("format") or "csv").lower()
    if export_format == "xlsx":
        return Response(
            _excel(report),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": "attachment; filename=performance-report.xlsx"},
        )
    if export_format == "pdf":
        return Response(
            _pdf(report),
            media_type="application/pdf",
            headers={"Content-Disposition": "attachment; filename=performance-report.pdf"},
        )
    lines = ["section,label,value,average"]
    for key, rows in report.items():
        for row in rows:
            lines.append(f"{key},{row.get('label')},{row.get('value')},{row.get('averageScore') or ''}")
    return Response("\n".join(lines), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=performance-report.csv"})


def _excel(report: dict[str, Any]) -> bytes:
    from io import BytesIO

    from openpyxl import Workbook

    book = Workbook()
    first = True
    for key, rows in report.items():
        sheet = book.active if first else book.create_sheet()
        first = False
        sheet.title = key[:31]
        sheet.append(["Label", "Value", "Average", "Department", "Designation", "Rating", "Stage"])
        for row in rows:
            sheet.append([
                row.get("label"),
                row.get("value"),
                row.get("averageScore"),
                row.get("departmentName"),
                row.get("designationName"),
                row.get("rating"),
                row.get("stage"),
            ])
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def _pdf(report: dict[str, Any]) -> bytes:
    from trishul_api.modules.hr.performance.letter import appraisal_pdf

    lines = ["Performance report"]
    for key, rows in report.items():
        lines.append(key)
        for row in rows:
            lines.append(f"{row.get('label')}: {row.get('value')} {row.get('averageScore') or ''}".strip())
    return appraisal_pdf(lines)


@router.get("/kras")
def performance_kras(
    actor: CurrentUserDep,
    service: Service,
    filters: Filters,
    status: Annotated[str | None, Query()] = None,
) -> dict[str, Any]:
    return service.kras(actor, {**filters, "status": status})


@router.get("/kras/mine")
def performance_kras_mine(actor: CurrentUserDep, service: Service) -> dict[str, Any]:
    return service.assigned_kras(actor)


@router.get("/kras/assigned/{employee_id}")
def performance_kras_assigned(actor: CurrentUserDep, service: Service, employee_id: int) -> dict[str, Any]:
    return service.assigned_kras(actor, employee_id)


@router.get("/kras/{kra_id}")
def performance_kra_detail(actor: CurrentUserDep, service: Service, kra_id: int) -> dict[str, Any]:
    return service.kra_detail(actor, kra_id)


@router.post("/kras")
def performance_save_kra(actor: CurrentUserDep, service: Service, body: dict[str, Any]) -> dict[str, Any]:
    return service.save_kra(actor, body)


@router.post("/kras/{kra_id}/status")
def performance_kra_status(actor: CurrentUserDep, service: Service, kra_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.set_kra_status(actor, kra_id, body.get("isActive") is not False)


@router.get("/kpas")
def performance_kpas(
    actor: CurrentUserDep,
    service: Service,
    filters: Filters,
    status: Annotated[str | None, Query()] = None,
    kra_id: Annotated[int | None, Query(alias="kraId")] = None,
) -> dict[str, Any]:
    return service.kpas(actor, {**filters, "status": status, "kraId": kra_id})


@router.get("/kpas/{kpa_id}")
def performance_kpa_detail(actor: CurrentUserDep, service: Service, kpa_id: int) -> dict[str, Any]:
    return service.kpa_detail(actor, kpa_id)


@router.post("/kpas")
def performance_save_kpa(actor: CurrentUserDep, service: Service, body: dict[str, Any]) -> dict[str, Any]:
    return service.save_kpa(actor, body)


@router.post("/kpas/{kpa_id}/status")
def performance_kpa_status(actor: CurrentUserDep, service: Service, kpa_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.set_kpa_status(actor, kpa_id, body.get("isActive") is not False)


@router.get("/goal-templates")
def performance_goal_templates(
    actor: CurrentUserDep,
    service: Service,
    filters: Filters,
    status: Annotated[str | None, Query()] = None,
    financial_year: Annotated[str | None, Query(alias="financialYear")] = None,
    appraisal_type: Annotated[str | None, Query(alias="appraisalType")] = None,
) -> dict[str, Any]:
    return service.goal_templates(actor, {**filters, "status": status, "financialYear": financial_year, "appraisalType": appraisal_type})


@router.get("/goal-templates/allocation")
def performance_goal_template_allocation(
    actor: CurrentUserDep,
    service: Service,
    department_id: Annotated[int | None, Query(alias="departmentId")] = None,
    designation_id: Annotated[int | None, Query(alias="designationId")] = None,
) -> dict[str, Any]:
    return service.goal_template_allocation(actor, department_id, designation_id)


@router.get("/goal-templates/{template_id}")
def performance_goal_template_detail(actor: CurrentUserDep, service: Service, template_id: int) -> dict[str, Any]:
    return service.goal_template_detail(actor, template_id)


@router.post("/goal-templates")
def performance_save_goal_template(actor: CurrentUserDep, service: Service, body: dict[str, Any]) -> dict[str, Any]:
    return service.save_goal_template(actor, body)


@router.post("/goal-templates/{template_id}/status")
def performance_goal_template_status(actor: CurrentUserDep, service: Service, template_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.set_goal_template_status(actor, template_id, str(body.get("status") or ""))


@router.post("/goal-templates/{template_id}/duplicate")
def performance_duplicate_goal_template(actor: CurrentUserDep, service: Service, template_id: int) -> dict[str, Any]:
    return service.duplicate_goal_template(actor, template_id)


@router.post("/goal-templates/{template_id}/delete")
def performance_delete_goal_template(actor: CurrentUserDep, service: Service, template_id: int) -> dict[str, Any]:
    return service.delete_goal_template(actor, template_id)


@router.post("/goal-templates/{template_id}/assign")
def performance_assign_goal_template(actor: CurrentUserDep, service: Service, template_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.assign_goal_template(actor, template_id, body)


@router.get("/employees/{member_id}/goal-template")
def performance_applicable_goal_template(actor: CurrentUserDep, service: Service, member_id: int) -> dict[str, Any]:
    return service.applicable_goal_template(actor, member_id)


@router.post("/employees/{member_id}/goal-template")
def performance_apply_goal_template(actor: CurrentUserDep, service: Service, member_id: int, body: dict[str, Any]) -> dict[str, Any]:
    return service.apply_goal_template(actor, member_id, body)


@router.get("/kpis/hierarchy")
def performance_kpi_hierarchy(actor: CurrentUserDep, service: Service) -> dict[str, Any]:
    return service.kpi_hierarchy(actor)


@router.get("/settings")
def performance_settings(
    actor: CurrentUserDep,
    service: Service,
    include_inactive_parents: Annotated[bool, Query(alias="includeInactiveParents")] = False,
) -> dict[str, Any]:
    return service.settings(actor, include_inactive_parents)


@router.post("/settings")
def performance_save_settings(actor: CurrentUserDep, service: Service, body: dict[str, Any]) -> dict[str, Any]:
    return service.save_settings(actor, body)
