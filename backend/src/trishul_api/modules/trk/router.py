from typing import Annotated

from fastapi import APIRouter, Depends, Header, Path, Query, Response

from trishul_api.auth import SIGNED_IN_USERS, CurrentUserDep, DbSession, ScopeDep, require_permission
from trishul_api.common.concurrency import if_match_row_version
from trishul_api.common.errors import CONCURRENCY_RESPONSES, NOT_FOUND_RESPONSE
from trishul_api.common.schemas import Page, PageQuery
from trishul_api.modules.trk.constants import IN_PROGRESS
from trishul_api.modules.trk.manual_travel import ManualTravelService
from trishul_api.modules.trk.master_service import TripMasterService
from trishul_api.modules.trk.schemas import (
    AdjustDistanceInput,
    ForceStopTripInput,
    GpsBatchInput,
    GpsDiagnosticBatchInput,
    GpsDiagnosticItem,
    GpsDiagnosticUploadResult,
    GpsUploadResult,
    ManualTravelInput,
    ManualTravelOut,
    ManualTravelUpdate,
    ModuleCodeItem,
    MyTripListQuery,
    StartTripInput,
    StopTripInput,
    TrackingConfigOut,
    TrackingConfigParameter,
    TrackingConfigUpdate,
    TripAdjustmentItem,
    TripListItem,
    TripListQuery,
    TripMasterData,
    TripOut,
    TripRoute,
    TripStatusItem,
    TripSyncQuery,
    TripSyncStatus,
    TripTypeItem,
    VehicleTypeItem,
)
from trishul_api.modules.trk.service import TripService
from trishul_api.modules.trk.tracking_config import TrackingConfigService

router = APIRouter(prefix="/trk", tags=["tracking"])

TripId = Annotated[int, Path(alias="tripId", gt=0)]


def get_trip_service(db: DbSession) -> TripService:
    return TripService(db)


TripServiceDep = Annotated[TripService, Depends(get_trip_service)]


def get_trip_master_service(db: DbSession) -> TripMasterService:
    return TripMasterService(db)


TripMasterDep = Annotated[TripMasterService, Depends(get_trip_master_service)]
IncludeInactive = Annotated[
    bool,
    Query(alias="includeInactive", description="Also list deactivated values (reviewers and administrators only)."),
]

# Master data for dropdowns and filters. Every signed-in user needs it (the mobile app before starting
# a trip, the review screens for their filters), so there is no permission beyond signing in.
_MASTER = {"openapi_extra": SIGNED_IN_USERS}


@router.get("/master-data", summary="All trip-tracking master lists", **_MASTER)
def get_trip_master_data(
    user: CurrentUserDep, service: TripMasterDep, include_inactive: IncludeInactive = False
) -> TripMasterData:
    return service.all(user, include_inactive)


@router.get("/module-codes", summary="Modules whose activities can have trips (SVC, PRE, ...)", **_MASTER)
def list_trip_module_codes(
    user: CurrentUserDep, service: TripMasterDep, include_inactive: IncludeInactive = False
) -> list[ModuleCodeItem]:
    return service.module_codes(user, include_inactive)


@router.get("/trip-types", summary="Trip types (To site, Return, ...)", **_MASTER)
def list_trip_types(
    user: CurrentUserDep, service: TripMasterDep, include_inactive: IncludeInactive = False
) -> list[TripTypeItem]:
    return service.trip_types(user, include_inactive)


@router.get("/vehicle-types", summary="Vehicle types for a trip", **_MASTER)
def list_trip_vehicle_types(
    user: CurrentUserDep, service: TripMasterDep, include_inactive: IncludeInactive = False
) -> list[VehicleTypeItem]:
    return service.vehicle_types(user, include_inactive)


@router.get("/trip-statuses", summary="Trip statuses (set by the application)", **_MASTER)
def list_trip_statuses(
    user: CurrentUserDep, service: TripMasterDep, include_inactive: IncludeInactive = False
) -> list[TripStatusItem]:
    return service.trip_statuses(user, include_inactive)


@router.post(
    "/trips",
    summary="Start a trip for a service call or pre-sales activity",
    status_code=201,
    dependencies=[Depends(require_permission("trk.trip.manage"))],
)
def create_trip(data: StartTripInput, user: CurrentUserDep, service: TripServiceDep, response: Response) -> TripOut:
    trip = service.start(user, data)
    # A retried start (same clientUuid) returns the existing trip, so it is not a fresh 201.
    response.status_code = 200 if trip.status != IN_PROGRESS or trip.end_at else 201
    return trip


@router.post(
    "/trips/{tripId}/gps-points",
    summary="Upload a batch of GPS points for a trip (offline-tolerant, deduplicated)",
    responses=NOT_FOUND_RESPONSE,
    dependencies=[Depends(require_permission("trk.trip.manage"))],
)
def upload_trip_gps_points(
    trip_id: TripId, data: GpsBatchInput, user: CurrentUserDep, service: TripServiceDep
) -> GpsUploadResult:
    return service.upload_gps(user, trip_id, data)


@router.post(
    "/trips/{tripId}/gps-diagnostics",
    summary="Upload a batch of GPS diagnostic events (offline-tolerant, deduplicated by eventId)",
    description="Explains gaps in the GPS trail. Accepted while the trip runs and for a grace period after it "
    "is stopped, because a device that was offline uploads late.",
    responses=NOT_FOUND_RESPONSE,
    dependencies=[Depends(require_permission("trk.trip.manage"))],
)
def upload_trip_gps_diagnostics(
    trip_id: TripId, data: GpsDiagnosticBatchInput, user: CurrentUserDep, service: TripServiceDep
) -> GpsDiagnosticUploadResult:
    return service.upload_gps_diagnostics(user, trip_id, data)


@router.get(
    "/trips/{tripId}/gps-diagnostics",
    summary="GPS diagnostic events of a trip (engineers: own trips only)",
    responses=NOT_FOUND_RESPONSE,
    dependencies=[Depends(require_permission("trk.trip.view.team", "trk.trip.adjust", "trk.trip.manage"))],
)
def list_trip_gps_diagnostics(
    trip_id: TripId, query: Annotated[PageQuery, Query()], user: CurrentUserDep, service: TripServiceDep
) -> Page[GpsDiagnosticItem]:
    return service.gps_diagnostics(user, trip_id, query)


@router.get(
    "/trips/{tripId}/route",
    summary="GPS trail of a trip for drawing a map, with GPS quality figures (engineers: own trips only)",
    responses=NOT_FOUND_RESPONSE,
    dependencies=[Depends(require_permission("trk.trip.view.team", "trk.trip.adjust", "trk.trip.manage"))],
)
def get_trip_route(trip_id: TripId, user: CurrentUserDep, service: TripServiceDep) -> TripRoute:
    return service.route(user, trip_id)


@router.get(
    "/trips/{tripId}/sync/status",
    summary="Has the server stored everything the device recorded for this trip?",
    description="Read-only. The device sends how many GPS points and diagnostic events it recorded; the "
    "server compares that with the unique records it persisted. Call it after the final upload, after a "
    "restart that recovers an interrupted sync, and before deleting local data.",
    responses=NOT_FOUND_RESPONSE,
    dependencies=[Depends(require_permission("trk.trip.view.team", "trk.trip.adjust", "trk.trip.manage"))],
)
def get_trip_sync_status(
    trip_id: TripId, query: Annotated[TripSyncQuery, Query()], user: CurrentUserDep, service: TripServiceDep
) -> TripSyncStatus:
    return service.sync_status(user, trip_id, query)


@router.post(
    "/trips/{tripId}/stop",
    summary="Stop a trip on arrival and record the end point",
    responses=NOT_FOUND_RESPONSE,
    dependencies=[Depends(require_permission("trk.trip.manage"))],
)
def stop_trip(trip_id: TripId, data: StopTripInput, user: CurrentUserDep, service: TripServiceDep) -> TripOut:
    return service.stop(user, trip_id, data)


# Declared before /trips/{tripId}, which would otherwise capture "mine".
@router.get(
    "/trips/mine",
    summary="My own trips (the engineer's trip history)",
    dependencies=[Depends(require_permission("trk.trip.manage"))],
)
def list_my_trips(
    query: Annotated[MyTripListQuery, Query()], user: CurrentUserDep, service: TripServiceDep
) -> Page[TripListItem]:
    return service.my_trips(user, query)


@router.get(
    "/trips/{tripId}",
    summary="One trip (to resume an interrupted trip)",
    responses=NOT_FOUND_RESPONSE,
    dependencies=[Depends(require_permission("trk.trip.manage"))],
)
def get_trip(trip_id: TripId, user: CurrentUserDep, service: TripServiceDep) -> TripOut:
    return service.get(user, trip_id)


@router.get(
    "/trips",
    summary="Review trips of the team / branch",
    dependencies=[Depends(require_permission("trk.trip.view.team"))],
)
def list_trips(
    query: Annotated[TripListQuery, Query()], user: CurrentUserDep, scope: ScopeDep, service: TripServiceDep
) -> Page[TripListItem]:
    return service.review(user, scope, query)


@router.post(
    "/trips/{tripId}/adjust-distance",
    summary="Manually adjust a trip's distance (Team Lead), keeping the GPS value for audit",
    responses={**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES},
    dependencies=[Depends(require_permission("trk.trip.adjust"))],
)
def adjust_trip_distance(
    trip_id: TripId,
    data: AdjustDistanceInput,
    user: CurrentUserDep,
    service: TripServiceDep,
    if_match: Annotated[bytes, Depends(if_match_row_version)],
) -> TripOut:
    return service.adjust_distance(user, trip_id, if_match, data)


@router.post(
    "/trips/{tripId}/force-stop",
    summary="Close a trip the engineer left running (Team Lead); no arrival is recorded",
    responses={**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES},
    dependencies=[Depends(require_permission("trk.trip.adjust"))],
)
def force_stop_trip(
    trip_id: TripId,
    data: ForceStopTripInput,
    user: CurrentUserDep,
    service: TripServiceDep,
    if_match: Annotated[bytes, Depends(if_match_row_version)],
) -> TripOut:
    return service.force_stop(user, trip_id, if_match, data)


@router.get(
    "/trips/{tripId}/adjustments",
    summary="Audit trail of a trip's manual distance adjustments (engineers: own trips only)",
    responses=NOT_FOUND_RESPONSE,
    dependencies=[Depends(require_permission("trk.trip.view.team", "trk.trip.adjust", "trk.trip.manage"))],
)
def list_trip_adjustments(trip_id: TripId, user: CurrentUserDep, service: TripServiceDep) -> list[TripAdjustmentItem]:
    return service.adjustments(user, trip_id)


# ---- manual travel (Bus / Train / Other): kilometres entered by hand, no Start/Stop trip


def get_manual_travel_service(db: DbSession) -> ManualTravelService:
    return ManualTravelService(db)


ManualTravelDep = Annotated[ManualTravelService, Depends(get_manual_travel_service)]
TravelId = Annotated[int, Path(alias="travelId", gt=0)]


@router.post(
    "/manual-travel",
    summary="Record travel by a vehicle without GPS tracking (Bus, Train, Other)",
    description="The engineer must be on the service call. Attach tickets afterwards with POST /documents.",
    status_code=201,
    dependencies=[Depends(require_permission("trk.trip.manage"))],
)
def create_manual_travel(data: ManualTravelInput, user: CurrentUserDep, service: ManualTravelDep) -> ManualTravelOut:
    return service.create(user, data)


@router.get(
    "/manual-travel/{travelId}",
    summary="One manual travel entry",
    responses=NOT_FOUND_RESPONSE,
    dependencies=[Depends(require_permission("trk.trip.view.team", "trk.trip.adjust", "trk.trip.manage"))],
)
def get_manual_travel(travel_id: TravelId, user: CurrentUserDep, service: ManualTravelDep) -> ManualTravelOut:
    return service.get(user, travel_id)


@router.put(
    "/manual-travel/{travelId}",
    summary="Correct a manual travel entry (the engineer who recorded it)",
    responses={**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES},
    dependencies=[Depends(require_permission("trk.trip.manage"))],
)
def update_manual_travel(
    travel_id: TravelId,
    data: ManualTravelUpdate,
    user: CurrentUserDep,
    service: ManualTravelDep,
    if_match: Annotated[bytes, Depends(if_match_row_version)],
) -> ManualTravelOut:
    return service.update(user, travel_id, if_match, data)


@router.delete(
    "/manual-travel/{travelId}",
    summary="Remove a manual travel entry and its documents (the engineer who recorded it)",
    status_code=204,
    responses={**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES},
    dependencies=[Depends(require_permission("trk.trip.manage"))],
)
def delete_manual_travel(
    travel_id: TravelId,
    user: CurrentUserDep,
    service: ManualTravelDep,
    if_match: Annotated[bytes, Depends(if_match_row_version)],
) -> Response:
    service.delete(user, travel_id, if_match)
    return Response(status_code=204)


# ---- tracking configuration the mobile app fetches instead of hard-coding


def get_tracking_config_service(db: DbSession) -> TrackingConfigService:
    return TrackingConfigService(db)


TrackingConfigDep = Annotated[TrackingConfigService, Depends(get_tracking_config_service)]
ConfigCode = Annotated[str, Path(alias="code", min_length=1, max_length=60)]


@router.get(
    "/tracking-config",
    summary="Tracking configuration for the mobile app",
    description="Any signed-in user. Send the last `version` (or the ETag) as If-None-Match to get 304 when "
    "nothing changed. A null value means the parameter is not calibrated yet.",
    response_model=TrackingConfigOut,
    responses={304: {"description": "Configuration unchanged since the version sent in If-None-Match."}},
    **_MASTER,
)
def get_tracking_config(
    service: TrackingConfigDep,
    response: Response,
    if_none_match: Annotated[str | None, Header(include_in_schema=False)] = None,
) -> TrackingConfigOut | Response:
    config = service.current()
    etag = f'"{config.version}"'
    if if_none_match is not None and if_none_match.strip().removeprefix("W/") in (etag, config.version):
        return Response(status_code=304, headers={"ETag": etag})
    response.headers["ETag"] = etag
    response.headers["Cache-Control"] = "no-cache"
    return config


@router.get(
    "/tracking-config/parameters",
    summary="Every tracking parameter with its unit, limits and calibration state",
    dependencies=[Depends(require_permission("trk.config.manage"))],
)
def list_tracking_config_parameters(service: TrackingConfigDep) -> list[TrackingConfigParameter]:
    return service.parameters()


@router.put(
    "/tracking-config/parameters/{code}",
    summary="Change one tracking parameter",
    responses={**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES},
    dependencies=[Depends(require_permission("trk.config.manage"))],
)
def update_tracking_config_parameter(
    code: ConfigCode,
    data: TrackingConfigUpdate,
    user: CurrentUserDep,
    service: TrackingConfigDep,
    if_match: Annotated[bytes, Depends(if_match_row_version)],
) -> TrackingConfigParameter:
    return service.update(user, code, if_match, data)
