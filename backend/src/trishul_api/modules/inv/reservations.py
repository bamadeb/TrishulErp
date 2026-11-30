"""Stock reservations: quantity of an item held at a location for one sales order or one service call.

A reservation does not move stock. It makes that quantity unavailable to everyone else: the ledger refuses a
sale, issue or transfer out that would leave less on hand than other owners have reserved. The owner's own
delivery or issue uses its reservation up (qty_consumed); once fully used it is Consumed.

    Active    holds stock until reserved_until (if set); after that it no longer holds anything ("Expired" on
              screen) but stays Active until released, so it can be seen and cleaned up
    Consumed  delivered or issued in full
    Released  given back by a user, or because the order was closed / cancelled

Quantities are per location: the rack the stock sits in does not matter.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.orm import Session

from trishul_api.db.models import StockReservation

ZERO = Decimal(0)
#: Movements that may not take stock another owner has reserved. Physical corrections (adjustments, counts,
#: bin moves within a location) still go through: the stock is simply not there.
CHECKED_MOVEMENTS = frozenset({"SALE", "ISSUE_SERVICE", "ISSUE_INTERNAL", "TRANSFER_OUT", "PURCHASE_RETURN"})


@dataclass(frozen=True)
class Owner:
    """Who a reservation is for; exactly one of the two is set."""

    sales_order_id: int | None = None
    service_call_id: int | None = None

    def condition(self) -> ColumnElement[bool]:
        if self.sales_order_id is not None:
            return StockReservation.sales_order_id == self.sales_order_id
        return StockReservation.service_call_id == self.service_call_id


def remaining() -> Any:
    return StockReservation.quantity - StockReservation.qty_consumed


def holding(at: datetime) -> ColumnElement[bool]:
    """Reservations that hold stock right now: Active and not past reserved_until."""
    return and_(
        StockReservation.status == "Active",
        or_(StockReservation.reserved_until.is_(None), StockReservation.reserved_until > at),
    )


def reserved_qty(db: Session, item_id: int, location_id: int, at: datetime, *, exclude: Owner | None = None) -> Decimal:
    """Quantity held at the location by reservations (other than exclude's)."""
    statement = select(func.coalesce(func.sum(remaining()), 0)).where(
        StockReservation.item_id == item_id, StockReservation.location_id == location_id, holding(at)
    )
    if exclude is not None:
        statement = statement.where(~exclude.condition())
    return Decimal(db.scalar(statement) or 0)


def consume(
    db: Session, owner: Owner, item_id: int, location_id: int, quantity: Decimal, user_id: int, at: datetime
) -> Decimal:
    """Uses the owner's active reservations at the location, oldest first; returns the quantity used."""
    rows = db.scalars(
        select(StockReservation)
        .where(
            owner.condition(),
            StockReservation.item_id == item_id,
            StockReservation.location_id == location_id,
            StockReservation.status == "Active",
        )
        .order_by(StockReservation.id)
        .with_hint(StockReservation, "WITH (UPDLOCK, ROWLOCK)", "mssql")
    ).all()
    left = quantity
    for row in rows:
        if left <= 0:
            break
        portion = min(left, row.quantity - row.qty_consumed)
        row.qty_consumed = row.qty_consumed + portion
        if row.qty_consumed >= row.quantity:
            row.status = "Consumed"
        row.updated_at = at
        row.updated_by_user_id = user_id
        left -= portion
    return quantity - left


def release_for(db: Session, owner: Owner, user_id: int, at: datetime, reason: str) -> int:
    """Releases every active reservation of the owner (its order was closed or cancelled)."""
    rows = db.scalars(select(StockReservation).where(owner.condition(), StockReservation.status == "Active")).all()
    for row in rows:
        release(row, user_id, at, reason)
    return len(rows)


def release(row: StockReservation, user_id: int, at: datetime, reason: str | None) -> None:
    row.status = "Released"
    row.released_at = at
    row.released_by_user_id = user_id
    row.release_reason = reason
    row.updated_at = at
    row.updated_by_user_id = user_id
