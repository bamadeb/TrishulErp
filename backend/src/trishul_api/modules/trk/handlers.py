"""Per-module side effects of starting and stopping a trip.

The trk engine owns the trip and GPS trail; each module keeps its own status machine. A handler maps
a module's business record to a trk.trackable_activity and advances that module when a trip starts or
stops. Add a module by registering a handler here — the engine and the endpoints do not change.
"""

from datetime import datetime
from typing import Protocol
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trishul_api.common.errors import ApiError, NotFound
from trishul_api.db.models import (
    CallStatusLog,
    CustomerSite,
    MachineUnit,
    SalesActivity,
    ServiceCall,
    ServiceCallCurrentStatus,
    ServiceVisit,
    TrackableActivity,
)
from trishul_api.modules.presales.common import activity_target
from trishul_api.modules.service.assignment import assignees
from trishul_api.modules.service.contracts.visit_days import count_visit_day
from trishul_api.modules.trk.schemas import ModuleCode

_WORK_UNDER_WAY = ("Trip started", "Reached site", "In progress")
TO_SITE = "To site"
# The way back from a call: it belongs to the engineer's last visit and moves neither the visit nor the call.
RETURN = "Return"


class ActivityHandler(Protocol):
    module_code: ModuleCode

    def resolve(
        self,
        session: Session,
        employee_id: int,
        reference_id: int,
        user_id: int,
        lat: float,
        lon: float,
        now: datetime,
        client_uuid: UUID | None = None,
        trip_type: str = TO_SITE,
    ) -> TrackableActivity:
        """Return (creating if needed) the trackable activity for this trip, and advance the module
        to 'trip started'. Raise NotFound if the activity is not the employee's to travel to."""
        ...

    def on_stop(
        self,
        session: Session,
        activity: TrackableActivity,
        user_id: int,
        lat: float,
        lon: float,
        now: datetime,
        trip_type: str = TO_SITE,
    ) -> None:
        """Record arrival in the module when the trip stops."""
        ...


def _get_or_create_activity(
    session: Session,
    *,
    module_code: ModuleCode,
    source_table: str,
    source_id: int,
    employee_id: int,
    customer_id: int | None,
    title: str | None,
    activity_kind: str,
    target_lat: float | None = None,
    target_lon: float | None = None,
    client_uuid: UUID | None = None,
    user_id: int,
) -> TrackableActivity:
    activity = session.scalars(
        select(TrackableActivity).where(
            TrackableActivity.module_code == module_code,
            TrackableActivity.source_table == source_table,
            TrackableActivity.source_id == source_id,
        )
    ).first()
    if activity is None:
        activity = TrackableActivity(
            module_code=module_code,
            activity_kind=activity_kind,
            source_schema=module_code.lower() if module_code != "SVC" else "svc",
            source_table=source_table,
            source_id=source_id,
            employee_id=employee_id,
            customer_id=customer_id,
            title=title,
            target_latitude=target_lat,
            target_longitude=target_lon,
            client_uuid=client_uuid,
            created_by_user_id=user_id,
        )
        session.add(activity)
        session.flush()
    elif activity.target_latitude is None and target_lat is not None:
        # The destination was unknown when the activity was first registered (no site yet); fill it in.
        activity.target_latitude = target_lat
        activity.target_longitude = target_lon
    return activity


class ServiceActivityHandler:
    module_code: ModuleCode = "SVC"

    def resolve(
        self,
        session: Session,
        employee_id: int,
        reference_id: int,
        user_id: int,
        lat: float,
        lon: float,
        now: datetime,
        client_uuid: UUID | None = None,
        trip_type: str = TO_SITE,
    ) -> TrackableActivity:
        call = session.get(ServiceCall, reference_id)
        if trip_type == RETURN:
            return self._return_activity(session, call, employee_id, user_id, client_uuid)
        if call is None or not call.is_active or employee_id not in assignees(session, call):
            raise NotFound("Service call not found, or not assigned to you.")
        if call.current_status in ("Closed", "Cancelled", "Completed"):
            raise ApiError(f"This call is {call.current_status.lower()}; you cannot start a trip for it.")

        visit = session.scalars(
            select(ServiceVisit)
            .where(
                ServiceVisit.service_call_id == call.id,
                ServiceVisit.engineer_employee_id == employee_id,
                ServiceVisit.is_active,
                ServiceVisit.status.in_(("Planned", "On the way")),
            )
            .order_by(ServiceVisit.id.desc())
        ).first()
        if visit is None:
            next_no = (
                session.scalar(select(func.max(ServiceVisit.visit_no)).where(ServiceVisit.service_call_id == call.id))
                or 0
            ) + 1
            visit = ServiceVisit(
                service_call_id=call.id,
                visit_no=next_no,
                visit_purpose="Periodic service" if call.planned_service_id is not None else "Inspection",
                engineer_employee_id=employee_id,
                status="On the way",
                client_uuid=client_uuid,
                site_latitude=lat,
                site_longitude=lon,
                created_by_user_id=user_id,
            )
            session.add(visit)
            session.flush()
        else:
            visit.status = "On the way"
            visit.site_latitude = lat
            visit.site_longitude = lon
            _touch(visit, user_id, now)

        target_lat, target_lon = self._site_target(session, call)
        activity = _get_or_create_activity(
            session,
            module_code="SVC",
            source_table="service_visit",
            source_id=visit.id,
            employee_id=employee_id,
            customer_id=call.customer_id,
            title=call.call_no,
            activity_kind="Service visit",
            target_lat=target_lat,
            target_lon=target_lon,
            client_uuid=client_uuid,
            user_id=user_id,
        )
        # Another engineer on the call may have got there first: their progress isn't undone.
        if call.current_status not in _WORK_UNDER_WAY:
            _advance_call(session, call, "Trip started", user_id, lat, lon, now, client_uuid)
        return activity

    def on_stop(
        self,
        session: Session,
        activity: TrackableActivity,
        user_id: int,
        lat: float,
        lon: float,
        now: datetime,
        trip_type: str = TO_SITE,
    ) -> None:
        if trip_type == RETURN:  # back from the site: no arrival, no ASC visit day, no call status change
            return
        visit = session.get(ServiceVisit, activity.source_id)
        if visit is not None:
            visit.status = "On site"
            if visit.service_started_at is None:
                visit.service_started_at = now
            _touch(visit, user_id, now)
            count_visit_day(session, visit, user_id)  # one ASC visit per call per day on site
            call = session.get(ServiceCall, visit.service_call_id)
            if call is not None and call.current_status == "Trip started":
                _advance_call(session, call, "Reached site", user_id, lat, lon, now)

    def _return_activity(
        self,
        session: Session,
        call: ServiceCall | None,
        employee_id: int,
        user_id: int,
        client_uuid: UUID | None,
    ) -> TrackableActivity:
        """A return trip hangs off the engineer's latest visit to the call. It needs one: there is no way back
        from a site the engineer never went to. Allowed whatever the call's status, since the engineer may
        travel back after finishing it."""
        if call is None or not call.is_active:
            raise NotFound("Service call not found.")
        visit = session.scalars(
            select(ServiceVisit)
            .where(
                ServiceVisit.service_call_id == call.id,
                ServiceVisit.engineer_employee_id == employee_id,
                ServiceVisit.is_active,
                ServiceVisit.status.in_(("On the way", "On site", "Completed")),
            )
            .order_by(ServiceVisit.id.desc())
        ).first()
        if visit is None:
            raise ApiError("You have not travelled to this call yet, so there is no return trip to start.")
        return _get_or_create_activity(
            session,
            module_code="SVC",
            source_table="service_visit",
            source_id=visit.id,
            employee_id=employee_id,
            customer_id=call.customer_id,
            title=call.call_no,
            activity_kind="Service visit",
            client_uuid=client_uuid,
            user_id=user_id,
        )

    @staticmethod
    def _site_target(session: Session, call: ServiceCall) -> tuple[float | None, float | None]:
        """Where the engineer is going: the call's site, else the machine's current site, else the
        customer's default site (any site with coordinates)."""
        site_ids = [call.customer_site_id]
        if call.machine_unit_id is not None:
            machine = session.get(MachineUnit, call.machine_unit_id)
            site_ids.append(machine.customer_site_id if machine is not None else None)
        return _site_coordinates(session, site_ids, call.customer_id)


class PreSalesActivityHandler:
    module_code: ModuleCode = "PRE"

    def resolve(
        self,
        session: Session,
        employee_id: int,
        reference_id: int,
        user_id: int,
        lat: float,
        lon: float,
        now: datetime,
        client_uuid: UUID | None = None,
        trip_type: str = TO_SITE,
    ) -> TrackableActivity:
        sa = session.get(SalesActivity, reference_id)
        if sa is None or not sa.is_active or sa.employee_id != employee_id:
            raise NotFound("Sales activity not found, or not assigned to you.")
        if sa.ended_at is not None:
            raise ApiError("This activity is already completed; you cannot start a trip for it.")
        if sa.started_at is None:
            sa.started_at = now
            _touch(sa, user_id, now)
        target_lat, target_lon = _site_coordinates(session, [], sa.customer_id)
        if target_lat is None:  # a lead not yet a customer: where it was captured
            target = activity_target(session, sa)
            target_lat, target_lon = target if target is not None else (None, None)
        return _get_or_create_activity(
            session,
            module_code="PRE",
            source_table="sales_activity",
            source_id=sa.id,
            employee_id=employee_id,
            customer_id=sa.customer_id,
            title=f"{sa.activity_type}",
            activity_kind="Sales activity",
            target_lat=target_lat,
            target_lon=target_lon,
            client_uuid=client_uuid,
            user_id=user_id,
        )

    def on_stop(
        self,
        session: Session,
        activity: TrackableActivity,
        user_id: int,
        lat: float,
        lon: float,
        now: datetime,
        trip_type: str = TO_SITE,
    ) -> None:
        sa = session.get(SalesActivity, activity.source_id)
        # Arrival only; the salesperson records the outcome and completes the activity separately.
        if sa is not None and sa.started_at is None:
            sa.started_at = now
            _touch(sa, user_id, now)


_HANDLERS: dict[ModuleCode, ActivityHandler] = {
    "SVC": ServiceActivityHandler(),
    "PRE": PreSalesActivityHandler(),
}


def handler_for(module_code: ModuleCode) -> ActivityHandler:
    handler = _HANDLERS.get(module_code)
    if handler is None:  # pragma: no cover - the schema Literal already constrains module
        raise ApiError(f"Unsupported module '{module_code}'.")
    return handler


def _advance_call(
    session: Session,
    call: ServiceCall,
    to_status: ServiceCallCurrentStatus,
    user_id: int,
    lat: float,
    lon: float,
    now: datetime,
    client_uuid: UUID | None = None,
) -> None:
    from_status = call.current_status
    call.current_status = to_status
    _touch(call, user_id, now)
    session.add(
        CallStatusLog(
            service_call_id=call.id,
            from_status=from_status,
            to_status=to_status,
            changed_at=now,
            changed_by_user_id=user_id,
            latitude=lat,
            longitude=lon,
            client_uuid=client_uuid,
        )
    )


def _site_coordinates(
    session: Session, site_ids: list[int | None], customer_id: int | None
) -> tuple[float | None, float | None]:
    """Coordinates of the first of `site_ids` that has them, else of the customer's default site (or
    any active site with coordinates)."""
    for site_id in site_ids:
        site = session.get(CustomerSite, site_id) if site_id is not None else None
        if site is not None and site.latitude is not None and site.longitude is not None:
            return float(site.latitude), float(site.longitude)
    if customer_id is not None:
        site = session.scalars(
            select(CustomerSite)
            .where(
                CustomerSite.customer_id == customer_id,
                CustomerSite.is_active,
                CustomerSite.latitude.is_not(None),
                CustomerSite.longitude.is_not(None),
            )
            .order_by(CustomerSite.is_default.desc(), CustomerSite.id)
        ).first()
        if site is not None:
            return float(site.latitude), float(site.longitude)
    return None, None


def _touch(row: object, user_id: int, now: datetime) -> None:
    row.updated_at = now  # type: ignore[attr-defined]
    row.updated_by_user_id = user_id  # type: ignore[attr-defined]
