"""Reserve stock for a sales order or service call, release it, and see what is free where.

Rules (see reservations.py for how the ledger uses them):
  * only stock that is on hand, outside blocked bins and not already reserved can be reserved;
  * a sales order reservation is for an item on the order, at most what is still to be delivered on it;
  * a service call reservation is for an open call and an item of its brand (or a common item); it may answer
    one of the engineer's part requests, which then shows Reserved;
  * a reservation is used up by the order's deliveries and the call's stock issues, or released by hand, or
    released when the order is closed or cancelled.

Serial numbers: the register of serialized units (where each one is, its batch and status) and its history.
"""

from decimal import Decimal
from typing import Any

from sqlalchemy import Date, Select, case, cast, func, literal, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import ApiError, Conflict, NotFound
from trishul_api.common.paging import order_by_sort, paginate
from trishul_api.common.schemas import Page
from trishul_api.db.models import (
    AppUser,
    Bin,
    Branch,
    Customer,
    Item,
    Location,
    LotBalance,
    MovementType,
    SalesOrder,
    SalesOrderLine,
    SerialBatch,
    ServiceCall,
    ServicePartRequest,
    StockLot,
    StockMove,
    StockReservation,
    Uom,
)
from trishul_api.modules.inv import reservations
from trishul_api.modules.inv.common import ZERO, now, stock_item, stock_location, visible_location
from trishul_api.modules.inv.ledger import not_blocked
from trishul_api.modules.inv.reservation_schemas import (
    LocationAvailability,
    ReservationCreate,
    ReservationOut,
    ReservationOwner,
    ReservationQuery,
    ReservationRelease,
    SerialDetail,
    SerialMovement,
    SerialOut,
    SerialQuery,
)
from trishul_api.modules.inv.reservations import Owner
from trishul_api.modules.service.access import FINISHED_STATUSES

#: Orders stock may still be reserved for.
OPEN_ORDERS = ("Draft", "Pending approval", "Approved", "Part delivered")
#: Part requests a reservation may answer (not yet supplied, rejected or cancelled).
RESERVABLE_REQUESTS = ("Requested", "Under review", "Quoted", "Customer approved", "Approved")


def _err(field: str, message: str) -> ApiError:
    return ApiError(message, errors={field: [message]})


class ReservationService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    # ================================================================ reservations

    def create(self, data: ReservationCreate) -> ReservationOut:
        item = stock_item(self._db, self._actor, data.item_id)
        location = stock_location(self._db, self._actor, data.location_id)
        at = now()
        if data.reserved_until is not None and data.reserved_until.replace(tzinfo=None) <= at:
            raise _err("reservedUntil", "Choose a time in the future, or leave it empty.")
        part_request: ServicePartRequest | None = None
        if data.sales_order_id is not None:
            owner = Owner(sales_order_id=data.sales_order_id)
            self._check_order(data.sales_order_id, item, data.quantity, at)
        else:
            assert data.service_call_id is not None
            owner = Owner(service_call_id=data.service_call_id)
            call = self._db.get(ServiceCall, data.service_call_id)
            if call is None:
                raise _err("serviceCallId", "Choose a service call from the list.")
            if call.current_status in FINISHED_STATUSES:
                raise _err("serviceCallId", f"Call {call.call_no} is {call.current_status.lower()}.")
            if item.principal_id is not None and item.principal_id != call.principal_id:
                raise _err("itemId", f"{item.item_code} is of another brand than call {call.call_no}'s machine.")
            if data.service_part_request_id is not None:
                part_request = self._db.get(ServicePartRequest, data.service_part_request_id)
                if part_request is None or part_request.service_call_id != call.id:
                    raise _err("servicePartRequestId", "That part request is not on this call.")
                if part_request.item_id != item.id:
                    raise _err("servicePartRequestId", "That part request is for another item.")
                if part_request.status not in RESERVABLE_REQUESTS:
                    raise _err("servicePartRequestId", f"That part request is {part_request.status.lower()}.")

        free = self._free(item.id, location.id, at)
        if data.quantity > free:
            raise _err(
                "quantity",
                f"Only {_qty(free)} of {item.item_code} is free to reserve at {location.name}.",
            )
        row = StockReservation(
            item_id=item.id,
            location_id=location.id,
            quantity=data.quantity,
            qty_consumed=ZERO,
            reserved_for_type=data.reserved_for_type,
            sales_order_id=owner.sales_order_id,
            service_call_id=owner.service_call_id,
            reserved_by_user_id=self._actor.id,
            reserved_until=data.reserved_until.replace(tzinfo=None) if data.reserved_until else None,
            status="Active",
            remarks=data.remarks,
            created_at=at,
            created_by_user_id=self._actor.id,
        )
        self._db.add(row)
        self._db.flush()
        if part_request is not None:
            part_request.stock_reservation_id = row.id
            part_request.status = "Reserved"
            part_request.fulfilment_source = "Stock"
            part_request.updated_at = at
            part_request.updated_by_user_id = self._actor.id
        self._commit()
        return self.get(row.id)

    def release(self, reservation_id: int, data: ReservationRelease) -> ReservationOut:
        row = self._visible(reservation_id)
        if row.status != "Active":
            raise Conflict(f"This reservation is already {row.status.lower()}.")
        at = now()
        reservations.release(row, self._actor.id, at, data.reason)
        for request in self._db.scalars(
            select(ServicePartRequest).where(
                ServicePartRequest.stock_reservation_id == row.id, ServicePartRequest.status == "Reserved"
            )
        ):
            request.status = "Approved"
            request.updated_at = at
            request.updated_by_user_id = self._actor.id
        self._commit()
        return self.get(row.id)

    def search(self, query: ReservationQuery) -> Page[ReservationOut]:
        at = now()
        statement = self._select(at)
        if query.status == "Active":
            statement = statement.where(reservations.holding(at))
        elif query.status == "Expired":
            statement = statement.where(StockReservation.status == "Active", StockReservation.reserved_until <= at)
        elif query.status is not None:
            statement = statement.where(StockReservation.status == query.status)
        if query.item_id is not None:
            statement = statement.where(StockReservation.item_id == query.item_id)
        if query.location_id is not None:
            statement = statement.where(StockReservation.location_id == query.location_id)
        if query.sales_order_id is not None:
            statement = statement.where(StockReservation.sales_order_id == query.sales_order_id)
        if query.service_call_id is not None:
            statement = statement.where(StockReservation.service_call_id == query.service_call_id)
        if query.search:
            term = query.search.strip()
            statement = statement.where(
                or_(
                    Item.item_code.contains(term, autoescape=True),
                    Item.description.contains(term, autoescape=True),
                    SalesOrder.order_no.contains(term, autoescape=True),
                    ServiceCall.call_no.contains(term, autoescape=True),
                )
            )
        statement = order_by_sort(
            statement,
            query.sort,
            {
                "createdAt": StockReservation.id,
                "itemCode": Item.item_code,
                "reservedUntil": StockReservation.reserved_until,
            },
            default="-createdAt",
            tiebreaker=StockReservation.id.desc(),
        )
        return paginate(self._db, statement, query, ReservationOut)

    def get(self, reservation_id: int) -> ReservationOut:
        row = self._db.execute(self._select(now()).where(StockReservation.id == reservation_id)).mappings().first()
        if row is None:
            raise NotFound("Reservation not found.")
        return ReservationOut.model_validate(row)

    def owners(self, search: str | None) -> list[ReservationOwner]:
        """Open sales orders and service calls whose number matches, for the reservation form."""
        term = (search or "").strip()
        orders = (
            select(
                literal("Sales order").label("reserved_for_type"),
                SalesOrder.id,
                SalesOrder.order_no.label("number"),
                Customer.name.label("customer_name"),
                SalesOrder.status,
                SalesOrder.order_date.label("date"),
            )
            .join(Customer, Customer.id == SalesOrder.customer_id)
            .where(SalesOrder.status.in_(OPEN_ORDERS))
            .order_by(SalesOrder.id.desc())
            .limit(15)
        )
        calls = (
            select(
                literal("Service call").label("reserved_for_type"),
                ServiceCall.id,
                ServiceCall.call_no.label("number"),
                Customer.name.label("customer_name"),
                ServiceCall.current_status.label("status"),
                cast(ServiceCall.created_at, Date).label("date"),
            )
            .join(Customer, Customer.id == ServiceCall.customer_id)
            .where(ServiceCall.current_status.not_in(sorted(FINISHED_STATUSES)))
            .order_by(ServiceCall.id.desc())
            .limit(15)
        )
        if term:
            orders = orders.where(
                or_(SalesOrder.order_no.contains(term, autoescape=True), Customer.name.contains(term, autoescape=True))
            )
            calls = calls.where(
                or_(ServiceCall.call_no.contains(term, autoescape=True), Customer.name.contains(term, autoescape=True))
            )
        if self._actor.branch_ids is not None:
            orders = orders.where(SalesOrder.branch_id.in_(self._actor.branch_ids))
            calls = calls.where(ServiceCall.branch_id.in_(self._actor.branch_ids))
        rows = [*self._db.execute(orders).mappings(), *self._db.execute(calls).mappings()]
        return [ReservationOwner.model_validate(row) for row in rows]

    def availability(self, item_id: int) -> list[LocationAvailability]:
        """On hand, blocked, reserved and free quantity of an item at every location the user works in."""
        item = self._db.get(Item, item_id)
        if item is None or (item.principal_id is not None and not self._actor.can_see_principal(item.principal_id)):
            raise NotFound("Item not found.")
        at = now()
        # The blocked quantity is worked out per row first: SQL Server can't sum over a subquery (not_blocked()).
        per_row = (
            select(
                LotBalance.location_id.label("location_id"),
                LotBalance.qty_on_hand.label("qty"),
                case((not_blocked(), 0), else_=LotBalance.qty_on_hand).label("blocked_qty"),
            )
            .where(LotBalance.item_id == item_id, LotBalance.qty_on_hand > 0)
            .subquery()
        )
        stock = (
            select(
                per_row.c.location_id,
                func.sum(per_row.c.qty).label("on_hand"),
                func.sum(per_row.c.blocked_qty).label("blocked"),
            )
            .group_by(per_row.c.location_id)
            .subquery()
        )
        held = (
            select(
                StockReservation.location_id,
                func.sum(reservations.remaining()).label("reserved"),
            )
            .where(StockReservation.item_id == item_id, reservations.holding(at))
            .group_by(StockReservation.location_id)
            .subquery()
        )
        rows = self._db.execute(
            select(
                Location.id.label("location_id"),
                Location.name.label("location_name"),
                Branch.id.label("branch_id"),
                Branch.name.label("branch_name"),
                func.coalesce(stock.c.on_hand, 0).label("on_hand"),
                func.coalesce(stock.c.blocked, 0).label("blocked"),
                func.coalesce(held.c.reserved, 0).label("reserved"),
            )
            .join(Branch, Branch.id == Location.branch_id)
            .outerjoin(stock, stock.c.location_id == Location.id)
            .outerjoin(held, held.c.location_id == Location.id)
            .where(
                visible_location(self._actor),
                or_(stock.c.on_hand.is_not(None), held.c.reserved.is_not(None)),
            )
            .order_by(Branch.name, Location.name)
        ).all()
        return [
            LocationAvailability(
                location_id=r.location_id,
                location_name=r.location_name,
                branch_id=r.branch_id,
                branch_name=r.branch_name,
                qty_on_hand=Decimal(r.on_hand),
                qty_blocked=Decimal(r.blocked),
                qty_reserved=Decimal(r.reserved),
                qty_free=max(Decimal(r.on_hand) - Decimal(r.blocked) - Decimal(r.reserved), ZERO),
            )
            for r in rows
        ]

    # ================================================================ serial numbers

    def serials(self, query: SerialQuery) -> Page[SerialOut]:
        statement = self._serial_select()
        if query.item_id is not None:
            statement = statement.where(SerialBatch.item_id == query.item_id)
        if query.location_id is not None:
            statement = statement.where(SerialBatch.current_location_id == query.location_id)
        if query.status is not None:
            statement = statement.where(SerialBatch.status == query.status)
        if query.search:
            term = query.search.strip()
            statement = statement.where(
                or_(
                    SerialBatch.serial_or_batch_no.contains(term, autoescape=True),
                    Item.item_code.contains(term, autoescape=True),
                )
            )
        statement = order_by_sort(
            statement,
            query.sort,
            {"serialNo": SerialBatch.serial_or_batch_no, "itemCode": Item.item_code, "createdAt": SerialBatch.id},
            default="-createdAt",
            tiebreaker=SerialBatch.id.desc(),
        )
        return paginate(self._db, statement, query, SerialOut)

    def serial(self, serial_id: int) -> SerialDetail:
        row = self._db.execute(self._serial_select().where(SerialBatch.id == serial_id)).mappings().first()
        if row is None:
            raise NotFound("Serial number not found.")
        movements = [
            SerialMovement.model_validate(m)
            for m in self._db.execute(
                select(
                    StockMove.move_at,
                    MovementType.name.label("movement"),
                    StockMove.quantity,
                    Location.name.label("location_name"),
                    Bin.code.label("bin_code"),
                    StockMove.source_document_type.label("document_type"),
                    StockMove.source_document_id.label("document_id"),
                    StockMove.reference,
                    AppUser.username.label("performed_by"),
                )
                .join(MovementType, MovementType.id == StockMove.movement_type_id)
                .join(Location, Location.id == StockMove.location_id)
                .outerjoin(Bin, Bin.id == StockMove.bin_id)
                .outerjoin(AppUser, AppUser.id == StockMove.performed_by_user_id)
                .where(StockMove.serial_batch_id == serial_id)
                .order_by(StockMove.id)
            ).mappings()
        ]
        return SerialDetail.model_validate({**row, "movements": movements})

    def _serial_select(self) -> Select[Any]:
        statement = (
            select(
                SerialBatch.id,
                SerialBatch.serial_or_batch_no.label("serial_no"),
                SerialBatch.item_id,
                Item.item_code,
                Item.description.label("item_description"),
                SerialBatch.status,
                SerialBatch.current_location_id.label("location_id"),
                Location.name.label("location_name"),
                SerialBatch.stock_lot_id,
                StockLot.lot_no,
                StockLot.grn_no,
                StockLot.grn_date,
                SerialBatch.created_at,
            )
            .join(Item, Item.id == SerialBatch.item_id)
            .outerjoin(Location, Location.id == SerialBatch.current_location_id)
            .outerjoin(StockLot, StockLot.id == SerialBatch.stock_lot_id)
            .where(SerialBatch.tracking_type == "Serial")
        )
        if self._actor.principal_ids is not None:
            statement = statement.where(
                or_(Item.principal_id.is_(None), Item.principal_id.in_(self._actor.principal_ids))
            )
        return statement

    # ================================================================ helpers

    def _check_order(self, order_id: int, item: Item, quantity: Decimal, at: Any) -> None:
        order = self._db.get(SalesOrder, order_id)
        if order is None or not self._actor.can_use_branch(order.branch_id):
            raise _err("salesOrderId", "Choose a sales order from the list.")
        if order.status not in OPEN_ORDERS:
            raise _err("salesOrderId", f"Order {order.order_no} is {order.status.lower()}.")
        lines = self._db.execute(
            select(SalesOrderLine.quantity, SalesOrderLine.qty_delivered).where(
                SalesOrderLine.sales_order_id == order.id, SalesOrderLine.item_id == item.id
            )
        ).all()
        if not lines:
            raise _err("itemId", f"{item.item_code} is not on order {order.order_no}.")
        ordered = sum((q - d for q, d in lines), ZERO)
        already = Decimal(
            self._db.scalar(
                select(func.coalesce(func.sum(reservations.remaining()), 0)).where(
                    StockReservation.sales_order_id == order.id,
                    StockReservation.item_id == item.id,
                    StockReservation.status == "Active",
                )
            )
            or 0
        )
        left = ordered - already
        if quantity > left:
            raise _err(
                "quantity",
                f"Order {order.order_no} has {_qty(max(left, ZERO))} of {item.item_code} left to reserve.",
            )

    def _free(self, item_id: int, location_id: int, at: Any) -> Decimal:
        on_hand = Decimal(
            self._db.scalar(
                select(func.coalesce(func.sum(LotBalance.qty_on_hand), 0)).where(
                    LotBalance.item_id == item_id, LotBalance.location_id == location_id, not_blocked()
                )
            )
            or 0
        )
        return max(on_hand - reservations.reserved_qty(self._db, item_id, location_id, at), ZERO)

    def _visible(self, reservation_id: int) -> StockReservation:
        row = self._db.get(StockReservation, reservation_id)
        if row is None:
            raise NotFound("Reservation not found.")
        location = self._db.get(Location, row.location_id)
        if location is None or not self._actor.can_use_branch(location.branch_id):
            raise NotFound("Reservation not found.")
        return row

    def _select(self, at: Any) -> Select[Any]:
        status = case(
            (
                (StockReservation.status == "Active")
                & StockReservation.reserved_until.is_not(None)
                & (StockReservation.reserved_until <= at),
                "Expired",
            ),
            else_=StockReservation.status,
        )
        customer_of_order = select(Customer.name).where(Customer.id == SalesOrder.customer_id).scalar_subquery()
        customer_of_call = select(Customer.name).where(Customer.id == ServiceCall.customer_id).scalar_subquery()
        return (
            select(
                StockReservation.id,
                StockReservation.item_id,
                Item.item_code,
                Item.description.label("item_description"),
                Uom.code.label("uom_code"),
                StockReservation.location_id,
                Location.name.label("location_name"),
                Branch.name.label("branch_name"),
                StockReservation.quantity,
                StockReservation.qty_consumed,
                (StockReservation.quantity - StockReservation.qty_consumed).label("qty_remaining"),
                StockReservation.reserved_for_type,
                StockReservation.sales_order_id,
                SalesOrder.order_no,
                StockReservation.service_call_id,
                ServiceCall.call_no,
                func.coalesce(customer_of_order, customer_of_call).label("customer_name"),
                StockReservation.reserved_until,
                status.label("status"),
                StockReservation.remarks,
                AppUser.username.label("reserved_by"),
                StockReservation.created_at,
                StockReservation.released_at,
                StockReservation.release_reason,
            )
            .join(Item, Item.id == StockReservation.item_id)
            .join(Uom, Uom.id == Item.uom_id)
            .join(Location, Location.id == StockReservation.location_id)
            .join(Branch, Branch.id == Location.branch_id)
            .outerjoin(SalesOrder, SalesOrder.id == StockReservation.sales_order_id)
            .outerjoin(ServiceCall, ServiceCall.id == StockReservation.service_call_id)
            .outerjoin(AppUser, AppUser.id == StockReservation.reserved_by_user_id)
            .where(visible_location(self._actor))
        )

    def _commit(self) -> None:
        try:
            self._db.flush()
            self._db.commit()
        except IntegrityError as error:
            self._db.rollback()
            raise Conflict("Stock changed while this was being saved. Check the quantities and try again.") from error


def _qty(value: Decimal) -> str:
    text = format(value.quantize(Decimal("0.001")), "f")
    return text.rstrip("0").rstrip(".") if "." in text else text
