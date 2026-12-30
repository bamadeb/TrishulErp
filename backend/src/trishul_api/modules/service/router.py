from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Path, Query, UploadFile

from trishul_api.auth import CurrentUser, CurrentUserDep, DbSession, ScopeDep, require_permission
from trishul_api.common.concurrency import if_match_row_version
from trishul_api.common.errors import (
    CONCURRENCY_RESPONSES,
    NOT_FOUND_RESPONSE,
    ApiError,
    Forbidden,
    NotFound,
    problem_response,
)
from trishul_api.common.schemas import Page
from trishul_api.common.uploads import check_workbook_archive, read_upload
from trishul_api.modules.core.customers.sites import CustomerSiteOut
from trishul_api.modules.service.access import CAN_SET_CALL_SITE, CAN_VIEW_CALLS, CAN_VIEW_OWN_CALLS, call_visibility
from trishul_api.modules.service.imports.log_repository import ImportLogRepository
from trishul_api.modules.service.imports.schemas import (
    BydImportLogDetail,
    BydImportLogItem,
    BydImportLogQuery,
    BydImportPreview,
    BydImportResult,
)
from trishul_api.modules.service.imports.service import BydImportService
from trishul_api.modules.service.repository import ServiceCallRepository
from trishul_api.modules.service.schemas import (
    AssignedServiceCallListItem,
    AssignedServiceCallQuery,
    CallStatusLogItem,
    EngineerOption,
    EngineerOptionQuery,
    EngineerWorkload,
    EngineerWorkloadQuery,
    MachineOptionQuery,
    MachineUnitOption,
    ServiceCallCreate,
    ServiceCallDetail,
    ServiceCallListItem,
    ServiceCallQuery,
    ServiceCallSiteResult,
    ServiceCallSiteSet,
    ServiceCallStatusChange,
    ServiceCallTriageUpdate,
    ServiceSettings,
    ServiceSettingsUpdate,
    UnassignedCallItem,
    UnassignedCallQuery,
)
from trishul_api.modules.service.service import ServiceCallService
from trishul_api.modules.service.settings import max_pending_calls, set_max_pending_calls
from trishul_api.modules.service.workload import engineer_workload, open_calls_of
from trishul_api.modules.trk.manual_travel import ManualTravelService
from trishul_api.modules.trk.schemas import CallTripHistoryItem, ManualTravelOut
from trishul_api.modules.trk.service import TripService

router = APIRouter(prefix="/svc", tags=["service"])

# CAN_VIEW_CALLS (all calls / the team's / the engineer's own) lives in access.py. The register, a call's
# detail, history and status change are open to all three; which calls each sees is decided in the service
# (access.call_visibility). The status change itself is checked per status (access.allowed_statuses).
CAN_OPEN_CALL = Depends(require_permission(*CAN_VIEW_CALLS))
# The call register roles, the engineer looking at their own call, and team leads reviewing trips.
CAN_VIEW_CALL_TRIPS = (*CAN_VIEW_CALLS, "trk.trip.view.team")
CAN_CREATE = Depends(require_permission("svc.call.create"))
CAN_ASSIGN = Depends(require_permission("svc.call.assign"))
CAN_IMPORT = Depends(require_permission("svc.call.import"))
CAN_VIEW_IMPORTS = Depends(require_permission("svc.call.import.view", "svc.call.import"))

CallId = Annotated[int, Path(alias="callId", gt=0)]

# BYD exports are small (tens of KB); cap the upload well above that but still safely.
_MAX_UPLOAD_BYTES = 10 * 1024 * 1024


def get_service_call_repository(db: DbSession) -> ServiceCallRepository:
    return ServiceCallRepository(db)


ServiceCallRepo = Annotated[ServiceCallRepository, Depends(get_service_call_repository)]

UploadBranchId = Annotated[int | None, Form(alias="branchId")]
UploadPrincipalId = Annotated[int | None, Form(alias="principalId")]


def _read_upload(file: UploadFile) -> bytes:
    content = read_upload(
        file, _MAX_UPLOAD_BYTES, "That file is too large. BYD exports are only a few hundred kilobytes."
    )
    check_workbook_archive(content)
    return content


def _effective_branch_id(actor: CurrentUser, scope: ScopeDep, branch_id: int | None) -> int:
    chosen = branch_id if branch_id is not None else scope.branch_id
    if chosen is None:
        raise ApiError("Choose the branch these calls belong to before importing.")
    if not actor.can_use_branch(chosen):
        raise ApiError("You do not have access to that branch.", errors={"branchId": ["Not one of your branches."]})
    return chosen


@router.get(
    "/service-calls",
    summary="Call register for the selected branch and brand (all calls, the team's, or the engineer's own)",
    dependencies=[Depends(require_permission(*CAN_VIEW_CALLS))],
)
def list_service_calls(
    query: Annotated[ServiceCallQuery, Query()],
    actor: CurrentUserDep,
    scope: ScopeDep,
    repo: ServiceCallRepo,
) -> Page[ServiceCallListItem]:
    return repo.list(scope, query, call_visibility(actor, repo.team_members))


@router.post(
    "/service-calls",
    summary="Log a new service call (office)",
    status_code=201,
    dependencies=[CAN_CREATE],
    responses={400: problem_response("Some of the selected values don't exist.")},
)
def create_service_call(
    data: ServiceCallCreate,
    actor: CurrentUserDep,
    scope: ScopeDep,
    db: DbSession,
) -> ServiceCallListItem:
    return ServiceCallService(db, actor).create(scope, data)


@router.patch(
    "/service-calls/{callId}",
    summary="Assign an engineer and/or set priority (team lead triage)",
    dependencies=[CAN_ASSIGN],
    responses={**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES},
)
def update_service_call_triage(
    call_id: CallId,
    data: ServiceCallTriageUpdate,
    actor: CurrentUserDep,
    db: DbSession,
    row_version: Annotated[bytes, Depends(if_match_row_version)],
) -> ServiceCallListItem:
    return ServiceCallService(db, actor).update_triage(call_id, row_version, data)


@router.get(
    "/service-calls/machine-options",
    summary="Machines to pick when logging a call (search by serial or model)",
    dependencies=[Depends(require_permission(*CAN_VIEW_CALLS, "svc.call.create", "svc.call.assign"))],
)
def list_machine_options(
    query: Annotated[MachineOptionQuery, Query()],
    scope: ScopeDep,
    repo: ServiceCallRepo,
) -> list[MachineUnitOption]:
    return repo.machine_options(scope, query)


@router.get(
    "/service-calls/engineer-options",
    summary="Engineers a team lead can assign a call to",
    dependencies=[CAN_ASSIGN],
)
def list_engineer_options(
    query: Annotated[EngineerOptionQuery, Query()],
    actor: CurrentUserDep,
    scope: ScopeDep,
    repo: ServiceCallRepo,
    db: DbSession,
) -> list[EngineerOption]:
    engineers = repo.engineer_options(scope, query, call_visibility(actor, repo.team_members))
    pending = open_calls_of(db, [e.id for e in engineers]) if engineers else {}
    for engineer in engineers:
        engineer.open_calls = pending.get(engineer.id, 0)
    return engineers


@router.get(
    "/service-calls/unassigned",
    summary="Calls waiting for an engineer, most urgent first, with their warranty / ASC cover",
    dependencies=[CAN_ASSIGN],
)
def list_unassigned_service_calls(
    query: Annotated[UnassignedCallQuery, Query()],
    actor: CurrentUserDep,
    scope: ScopeDep,
    repo: ServiceCallRepo,
) -> Page[UnassignedCallItem]:
    return repo.list_unassigned(scope, query, call_visibility(actor, repo.team_members))


@router.get(
    "/service-calls/engineer-workload",
    summary="Each engineer's availability and calls on a date, best choice first",
    dependencies=[CAN_ASSIGN],
    responses=NOT_FOUND_RESPONSE,
)
def list_engineer_workload(
    query: Annotated[EngineerWorkloadQuery, Query()],
    actor: CurrentUserDep,
    scope: ScopeDep,
    db: DbSession,
    repo: ServiceCallRepo,
) -> list[EngineerWorkload]:
    return engineer_workload(db, scope, query, call_visibility(actor, repo.team_members))


@router.get(
    "/service-calls/assigned-to-me",
    summary="Service calls assigned to the signed-in engineer",
    dependencies=[Depends(require_permission(CAN_VIEW_OWN_CALLS))],
)
def list_assigned_service_calls(
    query: Annotated[AssignedServiceCallQuery, Query()],
    user: CurrentUserDep,
    scope: ScopeDep,
    repo: ServiceCallRepo,
) -> Page[AssignedServiceCallListItem]:
    # Only an engineer (an app_user linked to an employee) has assigned calls; an office account
    # holding the permission but with no employee record gets an empty-by-definition list, so 403.
    if user.employee_id is None:
        raise Forbidden("Your account is not linked to a service engineer, so it has no assigned calls.")
    return repo.list_assigned(user.employee_id, scope, query)


@router.get(
    "/service-calls/{callId}/trips",
    summary="Trip history for a service call (all visits), with GPS and adjusted distance",
    responses=NOT_FOUND_RESPONSE,
    dependencies=[Depends(require_permission(*CAN_VIEW_CALL_TRIPS))],
)
def list_service_call_trips(
    call_id: CallId,
    user: CurrentUserDep,
    db: DbSession,
) -> list[CallTripHistoryItem]:
    return TripService(db).trips_for_service_call(user, call_id)


@router.get(
    "/service-calls/{callId}/manual-travel",
    summary="Manual travel entries (Bus, Train, Other) of a service call; reviewers see everyone's, others their own",
    responses=NOT_FOUND_RESPONSE,
    dependencies=[Depends(require_permission(*CAN_VIEW_CALL_TRIPS))],
)
def list_service_call_manual_travel(
    call_id: CallId,
    user: CurrentUserDep,
    db: DbSession,
) -> list[ManualTravelOut]:
    return ManualTravelService(db).for_call(user, call_id)


@router.post(
    "/service-calls/import/preview",
    summary="Dry run of a BYD service-call import (nothing is written)",
    dependencies=[CAN_IMPORT],
    responses={400: problem_response("The file is not a recognizable BYD export.")},
)
def preview_service_call_import(
    actor: CurrentUserDep,
    scope: ScopeDep,
    db: DbSession,
    file: Annotated[UploadFile, File(description="The BYD .xlsx export")],
    branch_id: UploadBranchId = None,
    principal_id: UploadPrincipalId = None,
) -> BydImportPreview:
    content = _read_upload(file)
    branch = _effective_branch_id(actor, scope, branch_id)
    return BydImportService(db, actor).preview(content, file.filename or "upload.xlsx", branch, principal_id)


@router.post(
    "/service-calls/import",
    summary="Import a BYD export, upserting calls on the C4C Ticket ID",
    status_code=201,
    dependencies=[CAN_IMPORT],
    responses={400: problem_response("The file is not a recognizable BYD export.")},
)
def apply_service_call_import(
    actor: CurrentUserDep,
    scope: ScopeDep,
    db: DbSession,
    file: Annotated[UploadFile, File(description="The BYD .xlsx export")],
    branch_id: UploadBranchId = None,
    principal_id: UploadPrincipalId = None,
) -> BydImportResult:
    content = _read_upload(file)
    branch = _effective_branch_id(actor, scope, branch_id)
    return BydImportService(db, actor).apply(content, file.filename or "upload.xlsx", branch, principal_id)


@router.get(
    "/service-call-imports",
    summary="Log of service-call imports in the user's branches and brands, newest first",
    dependencies=[CAN_VIEW_IMPORTS],
)
def list_service_call_imports(
    query: Annotated[BydImportLogQuery, Query()],
    actor: CurrentUserDep,
    scope: ScopeDep,
    db: DbSession,
) -> Page[BydImportLogItem]:
    return ImportLogRepository(db).list(actor, scope, query)


@router.get(
    "/service-call-imports/{importId}",
    summary="One import and what happened to each row of its file",
    dependencies=[CAN_VIEW_IMPORTS],
    responses=NOT_FOUND_RESPONSE,
)
def get_service_call_import(
    import_id: Annotated[int, Path(alias="importId", gt=0)], actor: CurrentUserDep, db: DbSession
) -> BydImportLogDetail:
    detail = ImportLogRepository(db).detail(actor, import_id)
    if detail is None:
        raise NotFound("Import not found.")
    return detail


# Declared last so the literal GET paths above (machine-options, engineer-options, assigned-to-me)
# are matched before this {callId} route.
@router.get(
    "/service-calls/{callId}",
    summary="One service call, in full",
    dependencies=[CAN_OPEN_CALL],
    responses=NOT_FOUND_RESPONSE,
)
def get_service_call(call_id: CallId, actor: CurrentUserDep, db: DbSession) -> ServiceCallDetail:
    return ServiceCallService(db, actor).detail(call_id)


@router.get(
    "/service-calls/{callId}/sites",
    summary="The call's customer's sites, to pick the one the call is for",
    dependencies=[CAN_OPEN_CALL],
    responses=NOT_FOUND_RESPONSE,
)
def list_service_call_sites(call_id: CallId, actor: CurrentUserDep, db: DbSession) -> list[CustomerSiteOut]:
    return ServiceCallService(db, actor).sites(call_id)


@router.post(
    "/service-calls/{callId}/site",
    summary="Set the call's site (pick or add one), save the phone's position as its location, move the machine there",
    dependencies=[Depends(require_permission(CAN_SET_CALL_SITE))],
    responses=NOT_FOUND_RESPONSE,
)
def set_service_call_site(
    call_id: CallId, data: ServiceCallSiteSet, actor: CurrentUserDep, db: DbSession
) -> ServiceCallSiteResult:
    return ServiceCallService(db, actor).set_site(call_id, data)


@router.get(
    "/service-calls/{callId}/status-history",
    summary="Every status change of a call, newest first",
    dependencies=[CAN_OPEN_CALL],
    responses=NOT_FOUND_RESPONSE,
)
def list_call_status_history(call_id: CallId, actor: CurrentUserDep, db: DbSession) -> list[CallStatusLogItem]:
    return ServiceCallService(db, actor).status_history(call_id)


@router.post(
    "/service-calls/{callId}/status",
    summary="Change a call's status (team lead: any call; engineer: their own)",
    dependencies=[CAN_OPEN_CALL],
    responses={**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES},
)
def change_service_call_status(
    call_id: CallId,
    data: ServiceCallStatusChange,
    actor: CurrentUserDep,
    db: DbSession,
    row_version: Annotated[bytes, Depends(if_match_row_version)],
) -> ServiceCallDetail:
    return ServiceCallService(db, actor).change_status(call_id, row_version, data)


@router.get(
    "/settings",
    summary="Service settings, such as the pending-call limit per engineer",
    dependencies=[Depends(require_permission("svc.call.assign", "svc.config.manage"))],
)
def get_service_settings(db: DbSession) -> ServiceSettings:
    return ServiceSettings(max_pending_calls=max_pending_calls(db))


@router.put(
    "/settings",
    summary="Change the service settings",
    dependencies=[Depends(require_permission("svc.config.manage"))],
)
def update_service_settings(data: ServiceSettingsUpdate, actor: CurrentUserDep, db: DbSession) -> ServiceSettings:
    return ServiceSettings(max_pending_calls=set_max_pending_calls(db, data.max_pending_calls, actor.id))
