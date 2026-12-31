from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query, Response

from trishul_api.auth import CurrentUserDep, DbSession, ScopeDep, require_permission
from trishul_api.common.concurrency import if_match_row_version
from trishul_api.common.errors import CONCURRENCY_RESPONSES, NOT_FOUND_RESPONSE, problem_response
from trishul_api.common.schemas import Page
from trishul_api.modules.service.scheduling.generator import today_in_india
from trishul_api.modules.service.scheduling.reports import ScheduleReports
from trishul_api.modules.service.scheduling.repository import CAN_MANAGE_SCHEDULE, ScheduleRepository
from trishul_api.modules.service.scheduling.schemas import (
    AssignIn,
    PlannedServiceCallDraft,
    PlannedServiceCounts,
    PlannedServiceFilter,
    PlannedServiceHistory,
    PlannedServiceItem,
    PlannedServiceQuery,
    RescheduleIn,
    ScheduleCalendar,
    ScheduleCalendarQuery,
    ScheduleEngineer,
    ScheduleExportQuery,
    SchedulePlan,
    ScheduleReport,
    ScheduleReportQuery,
    ScheduleScopeIn,
    ScheduleSettings,
    ScheduleSettingsIn,
    SkipIn,
)
from trishul_api.modules.service.scheduling.service import ScheduleService

router = APIRouter(prefix="/svc/planned-services", tags=["service-schedule"])

CAN_VIEW = Depends(require_permission("svc.schedule.view", CAN_MANAGE_SCHEDULE))
CAN_MANAGE = Depends(require_permission(CAN_MANAGE_SCHEDULE))

ServiceId = Annotated[int, Path(alias="serviceId", gt=0)]
RowVersionDep = Annotated[bytes, Depends(if_match_row_version)]
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_XLSX_RESPONSE: dict[int | str, dict[str, Any]] = {200: {"content": {XLSX: {}}}}
_CHANGE_RESPONSES = {**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES}


def get_schedule_service(db: DbSession, actor: CurrentUserDep, scope: ScopeDep) -> ScheduleService:
    return ScheduleService(db, actor, scope)


def get_schedule_repository(db: DbSession) -> ScheduleRepository:
    return ScheduleRepository(db, today_in_india())


ServiceDep = Annotated[ScheduleService, Depends(get_schedule_service)]
RepoDep = Annotated[ScheduleRepository, Depends(get_schedule_repository)]


def get_schedule_reports(actor: CurrentUserDep, scope: ScopeDep, repo: RepoDep) -> ScheduleReports:
    return ScheduleReports(repo, actor, scope, today_in_india())


ReportsDep = Annotated[ScheduleReports, Depends(get_schedule_reports)]


@router.get(
    "",
    summary="Planned services in the user's branches, soonest first (engineers: their own)",
    dependencies=[CAN_VIEW],
)
def list_planned_services(
    query: Annotated[PlannedServiceQuery, Query()], actor: CurrentUserDep, scope: ScopeDep, repo: RepoDep
) -> Page[PlannedServiceItem]:
    return repo.search(actor, scope, query)


@router.get("/counts", summary="Planned services per status, with the list's filters", dependencies=[CAN_VIEW])
def get_planned_service_counts(
    query: Annotated[PlannedServiceFilter, Query()], actor: CurrentUserDep, scope: ScopeDep, repo: RepoDep
) -> PlannedServiceCounts:
    return repo.counts(actor, scope, query)


@router.get(
    "/report",
    summary="Scheduled, completed, pending and overdue per branch, engineer, source and month (default: this month)",
    dependencies=[CAN_VIEW],
)
def get_schedule_report(query: Annotated[ScheduleReportQuery, Query()], reports: ReportsDep) -> ScheduleReport:
    return reports.report(query)


@router.get("/calendar", summary="A month's planned services per day and status", dependencies=[CAN_VIEW])
def get_schedule_calendar(query: Annotated[ScheduleCalendarQuery, Query()], reports: ReportsDep) -> ScheduleCalendar:
    return reports.calendar(query)


@router.get(
    "/export",
    summary="The planned services and their summary as an Excel workbook, with the list's filters",
    dependencies=[CAN_VIEW],
    response_class=Response,
    responses=_XLSX_RESPONSE,
)
def get_schedule_export(query: Annotated[ScheduleExportQuery, Query()], reports: ReportsDep) -> Response:
    return Response(
        content=reports.workbook(query),
        media_type=XLSX,
        headers={
            "Content-Disposition": 'attachment; filename="planned-services.xlsx"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/engineers", summary="Engineers a planned service can go to", dependencies=[CAN_MANAGE])
def list_schedule_engineers(actor: CurrentUserDep, repo: RepoDep) -> list[ScheduleEngineer]:
    return repo.engineers(actor)


@router.get("/settings", summary="Is the schedule kept up to date automatically?", dependencies=[CAN_VIEW])
def get_schedule_settings(service: ServiceDep) -> ScheduleSettings:
    return service.settings()


@router.put(
    "/settings",
    summary="Switch automatic updates on or off",
    dependencies=[CAN_MANAGE],
    responses=CONCURRENCY_RESPONSES,
)
def update_schedule_settings(data: ScheduleSettingsIn, service: ServiceDep) -> ScheduleSettings:
    return service.switch_automatic(data.automatic)


@router.get(
    "/preview",
    summary="What creating the schedule from the warranties and ASCs would do; saves nothing",
    dependencies=[CAN_MANAGE],
)
def get_schedule_preview(query: Annotated[ScheduleScopeIn, Query()], service: ServiceDep) -> SchedulePlan:
    return service.preview(query.branch_id)


@router.post(
    "/generate",
    summary="Create or update the schedule from the warranties and ASCs; running it twice changes nothing",
    status_code=201,
    dependencies=[CAN_MANAGE],
    responses={409: problem_response("Someone else changed the schedule at the same moment; preview again.")},
)
def create_schedule(data: ScheduleScopeIn, service: ServiceDep) -> SchedulePlan:
    return service.generate(data.branch_id)


@router.get(
    "/{serviceId}/history",
    summary="What happened to a planned service, newest first",
    dependencies=[CAN_VIEW],
    responses=NOT_FOUND_RESPONSE,
)
def list_planned_service_history(service_id: ServiceId, service: ServiceDep) -> list[PlannedServiceHistory]:
    return service.history(service_id)


@router.get(
    "/{serviceId}/call",
    summary="A new call for this service, filled in; saves nothing (log it with POST /svc/service-calls)",
    dependencies=[CAN_MANAGE, Depends(require_permission("svc.call.create"))],
    responses={**NOT_FOUND_RESPONSE, 409: problem_response("A call was already raised for it.")},
)
def get_planned_service_call_draft(service_id: ServiceId, service: ServiceDep) -> PlannedServiceCallDraft:
    return service.call_draft(service_id)


@router.post(
    "/{serviceId}/reschedule",
    summary="Move a planned service to another date",
    dependencies=[CAN_MANAGE],
    responses=_CHANGE_RESPONSES,
)
def reschedule_planned_service(
    service_id: ServiceId, data: RescheduleIn, service: ServiceDep, row_version: RowVersionDep
) -> PlannedServiceItem:
    return service.reschedule(service_id, row_version, data)


@router.post(
    "/{serviceId}/assign",
    summary="Give a planned service to an engineer, or to nobody",
    dependencies=[CAN_MANAGE],
    responses=_CHANGE_RESPONSES,
)
def assign_planned_service(
    service_id: ServiceId, data: AssignIn, service: ServiceDep, row_version: RowVersionDep
) -> PlannedServiceItem:
    return service.assign(service_id, row_version, data)


@router.post(
    "/{serviceId}/skip",
    summary="Skip a planned service: it won't be done",
    dependencies=[CAN_MANAGE],
    responses=_CHANGE_RESPONSES,
)
def skip_planned_service(
    service_id: ServiceId, data: SkipIn, service: ServiceDep, row_version: RowVersionDep
) -> PlannedServiceItem:
    return service.skip(service_id, row_version, data)


@router.post(
    "/{serviceId}/undo-skip",
    summary="Put a skipped service back on the schedule",
    dependencies=[CAN_MANAGE],
    responses=_CHANGE_RESPONSES,
)
def undo_skip_planned_service(
    service_id: ServiceId, service: ServiceDep, row_version: RowVersionDep
) -> PlannedServiceItem:
    return service.undo_skip(service_id, row_version)
