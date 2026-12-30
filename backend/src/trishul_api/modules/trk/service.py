from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser, RequestScope
from trishul_api.common.concurrency import check_row_version
from trishul_api.common.errors import ApiError, Conflict, NotFound
from trishul_api.common.schemas import Page, PageQuery
from trishul_api.db.models import (
    ServiceCall,
    ServiceVisit,
    TrackableActivity,
    TrkTrip,
    TrkTripDistanceAdjustment,
    TrkTripGpsDiagnostic,
    TrkTripGpsPoint,
)
from trishul_api.modules.service.access import CAN_VIEW_ALL_CALLS, CAN_VIEW_TEAM_CALLS
from trishul_api.modules.trk.constants import AUTO_CLOSED, COMPLETED, IN_PROGRESS, LATE_UPLOAD_GRACE_DAYS
from trishul_api.modules.trk.distance import (
    REVIEW_UNTRACKED_KM,
    GpsFix,
    accepted_fixes,
    gps_gaps,
    haversine_km,
    route_distance_km,
)
from trishul_api.modules.trk.handlers import RETURN, handler_for
from trishul_api.modules.trk.master_service import TripMasterService
from trishul_api.modules.trk.repository import TripRepository, untracked_km
from trishul_api.modules.trk.schemas import (
    AdjustDistanceInput,
    CallTripHistoryItem,
    ForceStopTripInput,
    GpsBatchInput,
    GpsDiagnosticBatchInput,
    GpsDiagnosticItem,
    GpsDiagnosticUploadResult,
    GpsUploadResult,
    LeadTripHistoryItem,
    MyTripListQuery,
    StartTripInput,
    StopTripInput,
    SyncSection,
    TripAdjustmentItem,
    TripHistoryItem,
    TripListItem,
    TripListQuery,
    TripOut,
    TripRoute,
    TripSyncQuery,
    TripSyncStatus,
)

# Reviewers of trips see those of the departments whose records they oversee: service calls for SVC,
# leads and deals for PRE. trk.trip.view.team / trk.trip.adjust alone do not say which.
_REVIEWS_MODULE: dict[str, tuple[str, ...]] = {
    "SVC": (CAN_VIEW_ALL_CALLS, CAN_VIEW_TEAM_CALLS),
    "PRE": ("pre.tracking.view.team", "pre.activity.view.team", "pre.lead.view.team", "pre.opportunity.view.team"),
}


def reviewed_modules(user: CurrentUser) -> frozenset[str]:
    return frozenset(module for module, codes in _REVIEWS_MODULE.items() if user.can(*codes))


def _utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _naive_utc(value: datetime) -> datetime:
    """DATETIME2 columns hold naive UTC; incoming UtcDateTime values are tz-aware. Match the DB so
    equality checks (GPS dedup) and arithmetic (duration) work."""
    return value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo is not None else value


def _to_stored_ms(value: datetime) -> datetime:
    """The time as trk.trip_gps_point.recorded_at (DATETIME2(3)) stores it: rounded to the millisecond,
    half up, as SQL Server rounds. Comparing anything finer would miss rows the database holds."""
    micro = (value.microsecond + 500) // 1000 * 1000
    if micro == 1_000_000:
        return value.replace(microsecond=0) + timedelta(seconds=1)
    return value.replace(microsecond=micro)


def _to_whole_second(value: datetime) -> datetime:
    """The time rounded to the second, half up: how DATETIME2(0) stored it before migration 0047."""
    return (value + timedelta(microseconds=500_000)).replace(microsecond=0)


def _unknown_position(latitude: object, longitude: object) -> bool:
    """The app sends 0,0 when the phone had no GPS fix (it is in the Gulf of Guinea, never a real site)."""
    if latitude is None or longitude is None:
        return True
    return float(latitude) == 0.0 and float(longitude) == 0.0  # type: ignore[arg-type]


class TripService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._repo = TripRepository(db)
        self._master = TripMasterService(db)

    def _require_engineer(self, user: CurrentUser) -> int:
        if user.employee_id is None:
            raise NotFound("Your account is not linked to an employee, so it cannot own trips.")
        return user.employee_id

    def start(self, user: CurrentUser, data: StartTripInput) -> TripOut:
        employee_id = self._require_engineer(user)

        existing = self._repo.trip_by_client_uuid(data.client_uuid)
        if existing is not None:  # idempotent: a retried start returns the same trip
            return self._to_out(existing)

        active = self._repo.active_trip_for_employee(employee_id)
        if active is not None and not self._is_earlier_offline_trip(data, active):
            raise Conflict("You already have a trip in progress. Stop it before starting another.")

        # Master values are checked after the idempotent replay above, so a retry still returns the
        # trip even if its vehicle type has since been deactivated.
        trip_type = self._master.resolve_start(data.module, data.trip_type, data.vehicle_type)

        now = _naive_utc(data.started_at) if data.started_at else _utcnow()
        activity = handler_for(data.module).resolve(
            self._db,
            employee_id,
            data.reference_id,
            user.id,
            data.start_latitude,
            data.start_longitude,
            now,
            data.client_uuid,
            trip_type,
        )
        device_pk = self._repo.device_id_for(user.id, data.device_id) if data.device_id else None
        trip = TrkTrip(
            trackable_activity_id=activity.id,
            employee_id=employee_id,
            user_device_id=device_pk,
            client_uuid=data.client_uuid,
            trip_type=trip_type,
            start_at=now,
            start_latitude=data.start_latitude,
            start_longitude=data.start_longitude,
            vehicle_type=data.vehicle_type,
            status=IN_PROGRESS,
            created_by_user_id=user.id,
        )
        self._repo.add(trip)
        self._db.commit()
        return self._to_out(trip, activity)

    def upload_gps(self, user: CurrentUser, trip_id: int, batch: GpsBatchInput) -> GpsUploadResult:
        trip = self._own_trip(user, trip_id)
        self._require_open_for_upload(trip, "GPS points")
        # A point's identity is its capture time as the column stores it (milliseconds), so the dedup
        # below compares exactly what the unique index (trip_id, recorded_at) compares.
        times = [_to_stored_ms(_naive_utc(p.recorded_at)) for p in batch.points]
        seen = self._repo.existing_gps_times(trip_id, times)
        # Points stored before recorded_at kept milliseconds (DATETIME2(0) until migration 0047) hold the
        # phone's time rounded to the second (15:01:56.902 -> 15:01:57). A resent point matches such a row,
        # once, so an offline trip synced again after the change is not stored twice.
        whole_seconds = {_to_whole_second(t) for t in times}
        legacy = self._repo.existing_gps_times(trip_id, sorted(whole_seconds - set(times)))
        claimed: set[datetime] = set()
        accepted = duplicates = 0
        for point, recorded_at in zip(batch.points, times, strict=True):
            if recorded_at in seen:  # dedup across retries and within the batch
                duplicates += 1
                continue
            second = _to_whole_second(recorded_at)
            if second in legacy and second not in claimed:
                claimed.add(second)
                duplicates += 1
                continue
            seen.add(recorded_at)
            self._repo.add(
                TrkTripGpsPoint(
                    trip_id=trip_id,
                    recorded_at=recorded_at,
                    latitude=point.latitude,
                    longitude=point.longitude,
                    accuracy_m=point.accuracy_m,
                    speed_kmph=point.speed_kmph,
                    battery_pct=point.battery_pct,
                    is_mock_location=point.is_mock_location,
                )
            )
            accepted += 1
        if accepted and (
            _unknown_position(trip.start_latitude, trip.start_longitude)
            or (trip.status != IN_PROGRESS and _unknown_position(trip.end_latitude, trip.end_longitude))
        ):
            self._fill_unknown_positions(trip)
        if accepted and trip.status != IN_PROGRESS:
            # Points that arrive after the stop (device was offline) change the route: recompute.
            self._refresh_gps_distance(trip, user.id)
        self._db.commit()
        return GpsUploadResult(accepted=accepted, duplicates_ignored=duplicates, trip_status=trip.status)

    def upload_gps_diagnostics(
        self, user: CurrentUser, trip_id: int, batch: GpsDiagnosticBatchInput
    ) -> GpsDiagnosticUploadResult:
        trip = self._own_trip(user, trip_id)
        self._require_open_for_upload(trip, "GPS diagnostic events")
        self._master.require_known_diagnostic_event_types([e.event_type for e in batch.events])
        seen = self._repo.existing_diagnostic_ids(trip_id, [e.event_id for e in batch.events])
        accepted = duplicates = 0
        for event in batch.events:
            if event.event_id in seen:  # dedup across retries and within the batch
                duplicates += 1
                continue
            seen.add(event.event_id)
            self._repo.add(
                TrkTripGpsDiagnostic(
                    trip_id=trip_id,
                    **event.model_dump(exclude={"recorded_at"}),
                    recorded_at=_naive_utc(event.recorded_at),
                )
            )
            accepted += 1
        self._db.commit()
        return GpsDiagnosticUploadResult(accepted=accepted, duplicates_ignored=duplicates)

    def gps_diagnostics(self, user: CurrentUser, trip_id: int, query: PageQuery) -> Page[GpsDiagnosticItem]:
        """Diagnostic events of a trip: the engineer's own, or any trip in a reviewer's branches."""
        self._viewable_trip(user, trip_id)
        return self._repo.diagnostics_for_trip(trip_id, query)

    def route(self, user: CurrentUser, trip_id: int) -> TripRoute:
        """GPS trail and trail quality of a trip: the engineer's own, or any trip in a reviewer's branches."""
        self._viewable_trip(user, trip_id)
        points, quality = self._repo.route_points(trip_id)
        return TripRoute(trip_id=trip_id, points=points, quality=quality)

    def sync_status(self, user: CurrentUser, trip_id: int, query: TripSyncQuery) -> TripSyncStatus:
        """Compare what the device says it recorded with what the server persisted, so the app knows
        whether it is safe to delete its local copy. Counts unique stored rows, not requests."""
        trip = self._viewable_trip(user, trip_id)
        gps = self._sync_section(self._repo.gps_point_stats(trip_id), query.expected_gps_records)
        diagnostics = self._sync_section(self._repo.diagnostic_stats(trip_id), query.expected_diagnostic_records)
        checked = [s.sync_complete for s in (gps, diagnostics) if s.sync_complete is not None]
        return TripSyncStatus(
            trip_id=trip.id,
            trip_status=trip.status,
            gps_sync=gps,
            diagnostics_sync=diagnostics,
            overall_sync_complete=trip.status != IN_PROGRESS and bool(checked) and all(checked),
        )

    @staticmethod
    def _sync_section(stats: tuple[int, datetime | None, datetime | None], expected: int | None) -> SyncSection:
        stored, first, last = stats
        return SyncSection(
            stored_records=stored,
            first_recorded_at=first,
            last_recorded_at=last,
            expected_records=expected,
            pending_records=max(expected - stored, 0) if expected is not None else None,
            sync_complete=stored >= expected if expected is not None else None,
        )

    def stop(self, user: CurrentUser, trip_id: int, data: StopTripInput) -> TripOut:
        trip = self._own_trip(user, trip_id)
        if trip.status == COMPLETED:  # idempotent: stopping a stopped trip is a no-op
            return self._to_out(trip)
        if trip.status != IN_PROGRESS:
            raise ApiError(f"This trip is {trip.status.lower()} and cannot be stopped.")

        now = _naive_utc(data.ended_at) if data.ended_at else _utcnow()
        if now < trip.start_at:
            raise ApiError("The trip end time is before its start time.")
        distance = self._gps_distance(trip_id)
        trip.end_at = now
        trip.end_latitude = Decimal(str(data.end_latitude))
        trip.end_longitude = Decimal(str(data.end_longitude))
        if _unknown_position(trip.end_latitude, trip.end_longitude) or _unknown_position(
            trip.start_latitude, trip.start_longitude
        ):
            # The phone had no fix to send (0,0): use the trail's first/last recorded point instead.
            self._fill_unknown_positions(trip)
        trip.duration_minutes = int((now - trip.start_at).total_seconds() // 60)
        trip.gps_distance_km = Decimal(str(distance)) if distance is not None else None
        trip.remarks = (data.remarks or "").strip() or None
        trip.status = COMPLETED
        trip.updated_at = now
        trip.updated_by_user_id = user.id

        activity = self._repo.get_activity(trip.trackable_activity_id)
        if activity is not None:
            handler_for(activity.module_code).on_stop(
                self._db, activity, user.id, data.end_latitude, data.end_longitude, now, trip.trip_type
            )
        self._db.commit()
        return self._to_out(trip, activity)

    def get(self, user: CurrentUser, trip_id: int) -> TripOut:
        return self._to_out(self._own_trip(user, trip_id))

    def review(self, user: CurrentUser, scope: RequestScope, query: TripListQuery) -> Page[TripListItem]:
        self._master.require_known_statuses(query.status)
        return self._repo.list(scope, query, reviewed_modules(user))

    def my_trips(self, user: CurrentUser, query: MyTripListQuery) -> Page[TripListItem]:
        """The caller's own trips, whichever branch they were made in; never anyone else's."""
        employee_id = self._require_engineer(user)
        self._master.require_known_statuses(query.status)
        own = TripListQuery(**query.model_dump(), employee_id=employee_id)
        return self._repo.list(RequestScope(branch_id=None, principal_id=None), own)

    def adjust_distance(
        self, user: CurrentUser, trip_id: int, expected_row_version: bytes, data: AdjustDistanceInput
    ) -> TripOut:
        """A Team Lead overrides the distance where GPS is unreliable. The GPS value is preserved;
        the manual value becomes effective and every change is appended to the audit trail."""
        trip = self._reviewed_trip(user, trip_id)
        if trip.employee_id == user.employee_id:
            raise ApiError("You can't adjust the distance of your own trip. Ask another reviewer.")
        if trip.status == IN_PROGRESS:
            raise ApiError("This trip is still in progress; adjust its distance once it is completed.")
        check_row_version(trip.row_version, expected_row_version)

        now = _utcnow()
        # The value being replaced, for the audit trail: a prior manual value, else Maps, else GPS.
        previous = trip.adjusted_distance_km if trip.is_distance_adjusted else trip.map_distance_km
        if previous is None:
            previous = trip.gps_distance_km
        self._repo.add(
            TrkTripDistanceAdjustment(
                trip_id=trip.id,
                previous_distance_km=previous,
                new_distance_km=data.new_distance_km,
                gps_distance_km_at_adjustment=trip.gps_distance_km,
                reason=data.reason,
                adjusted_by_user_id=user.id,
                adjusted_at=now,
            )
        )
        trip.adjusted_distance_km = data.new_distance_km
        trip.is_distance_adjusted = True
        trip.updated_at = now
        trip.updated_by_user_id = user.id
        self._db.commit()
        return self._to_out(trip)

    def force_stop(
        self, user: CurrentUser, trip_id: int, expected_row_version: bytes, data: ForceStopTripInput
    ) -> TripOut:
        """A Team Lead closes a trip the engineer forgot to stop, so the engineer can start the next one."""
        trip = self._reviewed_trip(user, trip_id)
        check_row_version(trip.row_version, expected_row_version)
        if trip.status != IN_PROGRESS:
            raise ApiError(f"This trip is already {trip.status.lower()}.")
        self.close_without_arrival(trip, user.id, f"Stopped by team lead: {data.reason.strip()}")
        self._db.commit()
        return self._to_out(trip)

    def auto_close_stale(self, user_id: int, older_than_hours: int, now: datetime | None = None) -> list[int]:
        """Close every trip still running this many hours after it started (the TrishulJobs service)."""
        now = now or _utcnow()
        closed: list[int] = []
        for trip in self._repo.running_trips_started_before(now - timedelta(hours=older_than_hours)):
            self.close_without_arrival(trip, user_id, f"Auto closed: still running after {older_than_hours} hours")
            closed.append(trip.id)
        self._db.commit()
        return closed

    def close_without_arrival(self, trip: TrkTrip, user_id: int, remarks: str) -> None:
        """End a running trip at its last GPS point (else where it started), as Auto closed. Arrival is not
        assumed: a service visit still on the way goes back to planned, and the call status is left alone -
        unless the trip's last good GPS point is at the customer's site (within ARRIVAL_RADIUS_M). Then the
        engineer did reach the machine and only End Trip was missed: the visit is on site, as after a normal
        stop, so the service report can be written."""
        self._repo.flush()
        fixes = [f for f in self._repo.gps_fixes(trip.id) if not _unknown_position(f.latitude, f.longitude)]
        last = fixes[-1] if fixes else None
        now = _utcnow()
        trip.end_at = max(last.recorded_at, trip.start_at) if last is not None else trip.start_at
        trip.end_latitude = Decimal(str(last.latitude)) if last is not None else trip.start_latitude
        trip.end_longitude = Decimal(str(last.longitude)) if last is not None else trip.start_longitude
        trip.duration_minutes = int((trip.end_at - trip.start_at).total_seconds() // 60)
        distance = self._gps_distance(trip.id)
        trip.gps_distance_km = Decimal(str(distance)) if distance is not None else None
        trip.remarks = remarks[:500]
        trip.status = AUTO_CLOSED
        trip.updated_at = now
        trip.updated_by_user_id = user_id
        activity = self._repo.get_activity(trip.trackable_activity_id)
        if activity is not None and activity.module_code == "SVC" and activity.source_table == "service_visit":
            visit = self._db.get(ServiceVisit, activity.source_id)
            if visit is not None and visit.status == "On the way":
                arrived = _arrival_fix(trip, activity, fixes)
                if arrived is not None:
                    lat, lon = arrived
                    handler_for(activity.module_code).on_stop(
                        self._db, activity, user_id, lat, lon, trip.end_at, trip.trip_type
                    )
                    trip.remarks = f"{remarks} (reached the site by GPS)"[:500]
                else:
                    visit.status = "Planned"
                    visit.updated_at = now
                    visit.updated_by_user_id = user_id

    def adjustments(self, user: CurrentUser, trip_id: int) -> list[TripAdjustmentItem]:
        self._viewable_trip(user, trip_id)
        return self._repo.adjustments_for_trip(trip_id)

    def trips_for_service_call(self, user: CurrentUser, call_id: int) -> list[CallTripHistoryItem]:
        """Only for a call the user may open: the same rule as the call itself."""
        from trishul_api.modules.service.reports.service import can_read  # imports trk: a cycle at the top

        call = self._db.get(ServiceCall, call_id)
        if call is None or not can_read(self._db, user, call):
            raise NotFound("Service call not found.")
        return [self._with_gps_gaps(item) for item in self._repo.trips_for_service_call(call_id)]

    def trips_for_lead(self, user: CurrentUser, lead_id: int) -> list[LeadTripHistoryItem]:
        """Trips made for a lead. The caller has already checked the user may see the lead. Reviewers (those who may
        open any trip of their branches) get every salesperson's trips; anyone else only their own."""
        reviewer = user.can("trk.trip.view.team", "trk.trip.adjust")
        own = None if reviewer else (user.employee_id if user.employee_id is not None else -1)
        return [self._with_gps_gaps(item) for item in self._repo.trips_for_lead(lead_id, own)]

    def trips_for_opportunity(self, user: CurrentUser, opportunity_id: int) -> list[LeadTripHistoryItem]:
        """Trips made for a deal. The caller has already checked the user may see it; same rule as leads."""
        reviewer = user.can("trk.trip.view.team", "trk.trip.adjust")
        own = None if reviewer else (user.employee_id if user.employee_id is not None else -1)
        return [self._with_gps_gaps(item) for item in self._repo.trips_for_opportunity(opportunity_id, own)]

    def _with_gps_gaps[T: TripHistoryItem](self, item: T) -> T:
        """Add how much of the trip had no GPS, and whether its kilometres need a Team Lead's check."""
        if not item.is_gps_tracked:
            return item
        untracked = untracked_km(gps_gaps(self._repo.gps_fixes(item.id)))
        return item.model_copy(
            update={
                "untracked_km": untracked,
                "needs_review": item.status == COMPLETED
                and not item.is_distance_adjusted
                and untracked >= REVIEW_UNTRACKED_KM,
            }
        )

    # ------------------------------------------------------------------ helpers

    def _in_user_branch(self, user: CurrentUser, employee_id: int) -> bool:
        if user.branch_ids is None:  # no branch restriction (e.g. Admin)
            return True
        branch_id = self._repo.employee_branch_id(employee_id)
        return branch_id is not None and branch_id in user.branch_ids

    def _viewable_trip(self, user: CurrentUser, trip_id: int) -> TrkTrip:
        """Your own trip, or for a reviewer one of their branches and department (_reviewed_trip)."""
        if not user.can("trk.trip.view.team", "trk.trip.adjust"):
            return self._own_trip(user, trip_id)
        trip = self._repo.get_trip(trip_id)
        if (
            trip is not None
            and trip.is_active
            and user.employee_id is not None
            and trip.employee_id == user.employee_id
        ):
            return trip
        return self._reviewed_trip(user, trip_id)

    def _reviewed_trip(self, user: CurrentUser, trip_id: int) -> TrkTrip:
        """A trip made by someone of the reviewer's branches, for a department they oversee."""
        trip = self._repo.get_trip(trip_id)
        if trip is None or not trip.is_active or not self._in_user_branch(user, trip.employee_id):
            raise NotFound("Trip not found.")
        activity = self._repo.get_activity(trip.trackable_activity_id)
        if activity is None or activity.module_code not in reviewed_modules(user):
            raise NotFound("Trip not found.")
        return trip

    def _own_trip(self, user: CurrentUser, trip_id: int) -> TrkTrip:
        employee_id = self._require_engineer(user)
        trip = self._repo.get_trip(trip_id)
        if trip is None or not trip.is_active or trip.employee_id != employee_id:
            raise NotFound("Trip not found.")
        return trip

    @staticmethod
    def _is_earlier_offline_trip(data: StartTripInput, active: TrkTrip) -> bool:
        """A trip the phone recorded without internet is created on the server only once it is back online,
        possibly while a newer trip is already running. It began before that trip, so it is not a second trip
        at the same time; the phone syncs its points and stop right after. A start without a time, or one
        that is not earlier than the running trip, is a real second trip."""
        return data.started_at is not None and _naive_utc(data.started_at) < active.start_at

    def _fill_unknown_positions(self, trip: TrkTrip) -> None:
        """Replace a start or end place the phone could not fix (sent as 0,0) with the first or last GPS
        point of the trip's trail. A stopped trip's end only; a running trip has no end yet."""
        self._repo.flush()  # include the points added in this request
        trail = [f for f in self._repo.gps_fixes(trip.id) if not _unknown_position(f.latitude, f.longitude)]
        # Prefer good fixes: with weak GPS the first/last raw point can be a cell-tower fix far from the real place.
        fixes = accepted_fixes(trail) or trail
        if not fixes:
            return
        if _unknown_position(trip.start_latitude, trip.start_longitude):
            trip.start_latitude = Decimal(str(fixes[0].latitude))
            trip.start_longitude = Decimal(str(fixes[0].longitude))
        if trip.end_at is not None and _unknown_position(trip.end_latitude, trip.end_longitude):
            trip.end_latitude = Decimal(str(fixes[-1].latitude))
            trip.end_longitude = Decimal(str(fixes[-1].longitude))

    @staticmethod
    def _require_open_for_upload(trip: TrkTrip, what: str) -> None:
        """Data may be added while the trip runs and for a grace period after it ends, because a
        device that was offline uploads late."""
        if trip.status == IN_PROGRESS:
            return
        if trip.end_at is None or _utcnow() - trip.end_at > timedelta(days=LATE_UPLOAD_GRACE_DAYS):
            raise ApiError(f"This trip ended more than {LATE_UPLOAD_GRACE_DAYS} days ago; {what} cannot be added.")

    def _refresh_gps_distance(self, trip: TrkTrip, user_id: int) -> None:
        """Recompute the GPS distance of a stopped trip. Only the GPS value moves: a Team Lead's manual
        adjustment is a separate column and stays effective."""
        self._repo.flush()  # the recompute must see the points added in this request
        distance = self._gps_distance(trip.id)
        trip.gps_distance_km = Decimal(str(distance)) if distance is not None else None
        trip.updated_at = _utcnow()
        trip.updated_by_user_id = user_id

    def _gps_distance(self, trip_id: int) -> float | None:
        return route_distance_km(self._repo.gps_fixes(trip_id))

    def _to_out(self, trip: TrkTrip, activity: TrackableActivity | None = None) -> TripOut:
        activity = activity or self._repo.get_activity(trip.trackable_activity_id)
        assert activity is not None  # a trip always has its activity (FK)
        return TripOut(
            id=trip.id,
            trackable_activity_id=trip.trackable_activity_id,
            employee_id=trip.employee_id,
            module=activity.module_code,
            reference_id=activity.source_id,
            trip_type=trip.trip_type,
            status=trip.status,
            start_at=trip.start_at,
            start_latitude=float(trip.start_latitude),
            start_longitude=float(trip.start_longitude),
            end_at=trip.end_at,
            end_latitude=float(trip.end_latitude) if trip.end_latitude is not None else None,
            end_longitude=float(trip.end_longitude) if trip.end_longitude is not None else None,
            gps_distance_km=float(trip.gps_distance_km) if trip.gps_distance_km is not None else None,
            adjusted_distance_km=float(trip.adjusted_distance_km) if trip.adjusted_distance_km is not None else None,
            is_distance_adjusted=trip.is_distance_adjusted,
            effective_distance_km=self._effective_distance(trip),
            duration_minutes=trip.duration_minutes,
            remarks=trip.remarks,
            row_version=trip.row_version,
        )

    @staticmethod
    def _effective_distance(trip: TrkTrip) -> float | None:
        """Distance used for reporting: manual adjustment wins, else Maps, else GPS (matches the SQL
        COALESCE). None-checks, not truthiness, so a valid 0 km adjustment still wins."""
        for value in (trip.adjusted_distance_km, trip.map_distance_km, trip.gps_distance_km):
            if value is not None:
                return float(value)
        return None


# A trip closed without the phone counts as arrived when its last good GPS point is this close to the site.
ARRIVAL_RADIUS_M = 300
# Points less accurate than this, or from a fake-location app, don't prove arrival.
ARRIVAL_MAX_ACCURACY_M = 150


def _arrival_fix(trip: TrkTrip, activity: TrackableActivity, fixes: list[GpsFix]) -> tuple[float, float] | None:
    """The last trustworthy GPS point of a to-site trip if it is at the activity's site; else None (no site
    coordinates, a return trip, no good point, or not near enough)."""
    if trip.trip_type == RETURN or activity.target_latitude is None or activity.target_longitude is None:
        return None
    good = [
        f
        for f in fixes
        if not f.is_mock_location and (f.accuracy_m is None or float(f.accuracy_m) <= ARRIVAL_MAX_ACCURACY_M)
    ]
    if not good:
        return None
    last = good[-1]
    site = (float(activity.target_latitude), float(activity.target_longitude))
    point = (float(last.latitude), float(last.longitude))
    return point if haversine_km(point, site) * 1000 <= ARRIVAL_RADIUS_M else None
