"""Stock reservations (/inv/reservations), availability per location and the serial number register."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from trishul_api.auth import CurrentUserDep, DbSession, require_permission
from trishul_api.common.errors import NOT_FOUND_RESPONSE
from trishul_api.common.schemas import Page
from trishul_api.modules.inv.common import ANY_INVENTORY, RESERVATION_MANAGE
from trishul_api.modules.inv.reservation_schemas import (
    LocationAvailability,
    ReservationCreate,
    ReservationOut,
    ReservationOwner,
    ReservationQuery,
    ReservationRelease,
    SerialDetail,
    SerialOut,
    SerialQuery,
)
from trishul_api.modules.inv.reservation_service import ReservationService

router = APIRouter(prefix="/inv", tags=["reservations"])

CAN_READ = Depends(require_permission(*ANY_INVENTORY))
CAN_RESERVE = Depends(require_permission(RESERVATION_MANAGE))
ReservationId = Annotated[int, Path(alias="reservationId", gt=0)]


def _service(db: DbSession, actor: CurrentUserDep) -> ReservationService:
    return ReservationService(db, actor)


Reservations = Annotated[ReservationService, Depends(_service)]


@router.get("/reservations", summary="Stock reservations, newest first", dependencies=[CAN_READ])
def list_reservations(query: Annotated[ReservationQuery, Query()], service: Reservations) -> Page[ReservationOut]:
    return service.search(query)


@router.post(
    "/reservations",
    summary="Reserve free stock at a location for a sales order or service call",
    status_code=201,
    dependencies=[CAN_RESERVE],
)
def create_reservation(data: ReservationCreate, service: Reservations) -> ReservationOut:
    return service.create(data)


@router.get(
    "/reservations/{reservationId}",
    summary="One reservation",
    dependencies=[CAN_READ],
    responses=NOT_FOUND_RESPONSE,
)
def get_reservation(reservation_id: ReservationId, service: Reservations) -> ReservationOut:
    return service.get(reservation_id)


@router.post(
    "/reservations/{reservationId}/release",
    summary="Give the rest of a reservation back to free stock",
    dependencies=[CAN_RESERVE],
    responses=NOT_FOUND_RESPONSE,
)
def release_reservation(
    reservation_id: ReservationId, data: ReservationRelease, service: Reservations
) -> ReservationOut:
    return service.release(reservation_id, data)


@router.get(
    "/reservation-owners",
    summary="Open sales orders and service calls stock can be reserved for, by number or customer",
    dependencies=[CAN_RESERVE],
)
def list_reservation_owners(
    service: Reservations, search: Annotated[str | None, Query(max_length=60)] = None
) -> list[ReservationOwner]:
    return service.owners(search)


@router.get(
    "/items/{itemId}/availability",
    summary="An item's on-hand, blocked, reserved and free quantity at each of your locations",
    dependencies=[CAN_READ],
    responses=NOT_FOUND_RESPONSE,
)
def list_item_availability(
    item_id: Annotated[int, Path(alias="itemId", gt=0)], service: Reservations
) -> list[LocationAvailability]:
    return service.availability(item_id)


@router.get("/serials", summary="Serial numbers of serialized items: where each one is", dependencies=[CAN_READ])
def list_serials(query: Annotated[SerialQuery, Query()], service: Reservations) -> Page[SerialOut]:
    return service.serials(query)


@router.get(
    "/serials/{serialId}",
    summary="One serial number with every movement it made",
    dependencies=[CAN_READ],
    responses=NOT_FOUND_RESPONSE,
)
def get_serial(serial_id: Annotated[int, Path(alias="serialId", gt=0)], service: Reservations) -> SerialDetail:
    return service.serial(serial_id)
