"""Serial numbers of serialized items (core.item.is_serialized), in inv.serial_batch.

Every unit of a serialized item has a row: its number, the GRN batch it came in (stock_lot_id), where it is now
(current_location_id) and its status. The stock ledger keeps them in step with the quantities:

  * stock coming in as a new batch (GRN, opening stock, stock added by an adjustment) needs one number per unit;
  * stock going out takes the serial numbers named on the document, or else the oldest ones in stock in the
    batches taken (so a sale entered without serial numbers still keeps the register right);
  * every movement of a serialized item is written as one stock_move row per serial number.

Stock received before serial tracking has no numbers: it is taken without any, and the register only ever
covers the units it knows.
"""

from collections.abc import Iterable, Sequence
from datetime import datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from trishul_api.common.errors import ApiError
from trishul_api.db.models import Item, SerialBatch, SerialBatchStatus, StockLot

#: What a unit becomes when it leaves stock this way. Anything else (transfer, bin move) keeps it In stock,
#: and the put at the other end moves it.
OUT_STATUS: dict[str, SerialBatchStatus] = {
    "SALE": "Sold",
    "ISSUE_SERVICE": "Issued",
    "ISSUE_INTERNAL": "Issued",
    "ADJUST_OUT": "Scrapped",
    "PURCHASE_RETURN": "Returned",
    "TRANSFER_OUT": "In transit",  # back to In stock when put down (at once within a branch)
}
MAX_LENGTH = 60


def whole_units(item: Item, quantity: Decimal, field: str = "quantity") -> int:
    if quantity != quantity.to_integral_value():
        raise ApiError(
            f"{item.item_code} is tracked by serial number, so its quantity must be a whole number.",
            errors={field: ["Whole units only."]},
        )
    return int(quantity)


def clean_numbers(item: Item, quantity: Decimal, numbers: Sequence[str] | None, field: str) -> list[str]:
    """The serial numbers entered for new stock: one per unit, no blanks, no repeats."""
    units = whole_units(item, quantity, field)
    cleaned = [n.strip().upper() for n in (numbers or []) if n and n.strip()]
    if len(cleaned) != units:
        raise ApiError(
            f"{item.item_code} is tracked by serial number: enter {units} serial number"
            f"{'' if units == 1 else 's'} ({len(cleaned)} entered).",
            errors={field: [f"{units} needed, {len(cleaned)} entered."]},
        )
    repeated = sorted({n for n in cleaned if cleaned.count(n) > 1})
    if repeated:
        raise ApiError(f"Serial numbers entered twice: {', '.join(repeated)}.", errors={field: ["Repeated."]})
    too_long = [n for n in cleaned if len(n) > MAX_LENGTH]
    if too_long:
        raise ApiError(
            f"Serial numbers may have at most {MAX_LENGTH} characters: {too_long[0]}.", errors={field: ["Too long."]}
        )
    return cleaned


def create(
    db: Session, item: Item, lot: StockLot, location_id: int, numbers: Sequence[str], user_id: int, at: datetime
) -> list[SerialBatch]:
    """Registers new units of a batch; a number the item already has is refused."""
    known = db.scalars(
        select(SerialBatch.serial_or_batch_no).where(
            SerialBatch.item_id == item.id, SerialBatch.serial_or_batch_no.in_(list(numbers))
        )
    ).all()
    if known:
        raise ApiError(
            f"{item.item_code} already has serial number{'' if len(known) == 1 else 's'} {', '.join(sorted(known))}.",
            errors={"serialNumbers": ["Already registered."]},
        )
    rows = [
        SerialBatch(
            item_id=item.id,
            serial_or_batch_no=number,
            tracking_type="Serial",
            current_location_id=location_id,
            status="In stock",
            grn_line_id=lot.grn_line_id,
            stock_lot_id=lot.id,
            created_at=at,
            created_by_user_id=user_id,
        )
        for number in numbers
    ]
    db.add_all(rows)
    db.flush()
    return rows


def named(
    db: Session, item: Item, location_id: int, serial_ids: Sequence[int], location_label: str
) -> list[SerialBatch]:
    """The serial numbers a document names for stock leaving a location: in stock there, of this item."""
    if len(set(serial_ids)) != len(serial_ids):
        raise ApiError("A serial number is chosen twice.", errors={"serialIds": ["Repeated."]})
    rows = {s.id: s for s in db.scalars(select(SerialBatch).where(SerialBatch.id.in_(list(serial_ids))))}
    for serial_id in serial_ids:
        row = rows.get(serial_id)
        if row is None or row.item_id != item.id:
            raise ApiError(
                f"Serial number {serial_id} is not one of {item.item_code}'s.", errors={"serialIds": ["Unknown."]}
            )
        if row.status != "In stock" or row.current_location_id != location_id:
            raise ApiError(
                f"Serial number {row.serial_or_batch_no} is not in stock at {location_label} ({row.status}).",
                errors={"serialIds": ["Not in stock here."]},
            )
    return [rows[i] for i in serial_ids]


def oldest_in_lot(
    db: Session, item_id: int, location_id: int, lot_id: int, count: int, skip: Iterable[int]
) -> list[SerialBatch]:
    """Serial numbers in stock at the location in that batch, oldest first, for a take that named none."""
    statement = (
        select(SerialBatch)
        .where(
            SerialBatch.item_id == item_id,
            SerialBatch.current_location_id == location_id,
            SerialBatch.stock_lot_id == lot_id,
            SerialBatch.status == "In stock",
        )
        .order_by(SerialBatch.id)
    )
    skipped = set(skip)
    if skipped:
        statement = statement.where(SerialBatch.id.not_in(skipped))
    return list(db.scalars(statement.limit(count)))
