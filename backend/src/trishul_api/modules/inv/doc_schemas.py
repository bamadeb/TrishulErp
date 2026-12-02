"""Stock documents: goods receipt (GRN), opening stock, transfers and adjustments. Each is posted to the
stock ledger when it is saved."""

import datetime as dt
from decimal import Decimal
from typing import Literal

from pydantic import Field, model_validator

from trishul_api.common.schemas import ApiModel, InputModel, PageQuery, UtcDateTime
from trishul_api.db.models import StockLotSourceType

_QTY = Field(gt=0, max_digits=18, decimal_places=3)
_COST = Field(ge=0, max_digits=18, decimal_places=4)


class DocumentQuery(PageQuery):
    branch_id: int | None = Field(None, description="Documents of this branch (from or to, for transfers).")
    location_id: int | None = None
    from_date: dt.date | None = None
    to_date: dt.date | None = None


class BatchMoved(ApiModel):
    """Quantity of one GRN batch a document line moved; the GRN date is the batch's original receipt."""

    line_id: int
    stock_lot_id: int
    lot_no: str
    grn_no: str
    grn_date: dt.date
    bin_code: str | None
    quantity: Decimal
    unit_cost: Decimal
    value: Decimal


# ---------------------------------------------------------------- opening stock


class OpeningLineIn(InputModel):
    item_id: int
    quantity: Decimal = _QTY
    unit_cost: Decimal = _COST
    bin_id: int | None = None
    grn_no: str = Field(min_length=1, max_length=30, description="The original GRN number (old system or paper).")
    grn_date: dt.date = Field(description="The original GRN date: the stock's age counts from it.")
    supplier_id: int | None = None
    remarks: str | None = Field(None, max_length=200)
    serial_numbers: list[str] | None = Field(
        None, max_length=500, description="Serialized items: one serial number per unit received."
    )
    batch_no: str | None = Field(None, max_length=40, description="Required for batch-tracked items.")
    mfg_date: dt.date | None = None
    expiry_date: dt.date | None = None


class OpeningStockCreate(InputModel):
    location_id: int
    lines: list[OpeningLineIn] = Field(min_length=1, max_length=500)


# ---------------------------------------------------------------- transfers


class TransferLineIn(InputModel):
    item_id: int
    quantity: Decimal = _QTY
    from_bin_id: int | None = Field(None, description="Rack to take from; leave out for any rack (oldest first).")
    to_bin_id: int | None = Field(None, description="Rack to put into at the destination.")
    stock_lot_id: int | None = Field(None, description="Move only this GRN batch; default oldest GRN date first.")
    serial_ids: list[int] | None = Field(
        None, max_length=500, description="Serialized items: the units leaving; empty = the oldest in stock."
    )


class TransferCreate(InputModel):
    from_location_id: int
    to_location_id: int = Field(description="May be the same location, to move stock between racks.")
    transfer_date: dt.date | None = Field(None, description="Default today.")
    remarks: str | None = Field(None, max_length=300)
    vehicle_no: str | None = Field(None, max_length=20, description="Printed on the delivery challan.")
    transporter_name: str | None = Field(None, max_length=100, description="Printed on the delivery challan.")
    lines: list[TransferLineIn] = Field(min_length=1, max_length=200)


class TransferQuery(DocumentQuery):
    status: Literal["Dispatched", "Received", "Cancelled"] | None = Field(
        None, description="Dispatched = in transit to another branch, not yet received."
    )


class TransferReceiveLine(InputModel):
    line_id: int
    qty_received: Decimal = Field(ge=0, max_digits=18, decimal_places=3, description="At most what was sent.")
    to_bin_id: int | None = Field(None, description="Rack it is put into; default the one chosen when sent.")
    remarks: str | None = Field(None, max_length=200, description="Required when less arrived than was sent.")
    serial_ids: list[int] | None = Field(
        None,
        max_length=500,
        description="Serialized items arriving short: the units that arrived (the others are recorded Missing).",
    )


class TransferReceive(InputModel):
    remarks: str | None = Field(None, max_length=300)
    lines: list[TransferReceiveLine] = Field(min_length=1, max_length=200, description="Every line of the transfer.")


class TransferCancel(InputModel):
    reason: str = Field(min_length=1, max_length=300)


class TransferSerial(ApiModel):
    id: int
    serial_no: str


class TransferListItem(ApiModel):
    id: int
    transfer_no: str
    transfer_date: dt.date
    from_location_id: int
    from_location_name: str
    from_branch_name: str
    to_location_id: int
    to_location_name: str
    to_branch_name: str
    delivery_challan_no: str | None = Field(description="Set when stock leaves for another branch.")
    line_count: int
    total_qty: Decimal
    status: str = Field(description="Dispatched (in transit to another branch), Received or Cancelled.")
    created_at: UtcDateTime


class TransferLineOut(ApiModel):
    id: int
    item_id: int
    item_code: str
    item_description: str
    uom_code: str
    quantity: Decimal = Field(description="Sent.")
    qty_received: Decimal | None = Field(description="Empty while in transit; less than sent = a shortage.")
    from_bin_code: str | None
    to_bin_id: int | None
    to_bin_code: str | None
    value: Decimal | None
    hsn_code: str | None
    is_serialized: bool
    receipt_remarks: str | None
    serials: list[TransferSerial] = Field(default=[], description="Serial numbers sent on this line.")


class TransferDetail(TransferListItem):
    remarks: str | None
    vehicle_no: str | None
    transporter_name: str | None
    created_by: str | None
    dispatched_at: UtcDateTime | None
    received_at: UtcDateTime | None
    received_by: str | None
    receipt_remarks: str | None
    cancelled_at: UtcDateTime | None
    cancelled_by: str | None
    cancel_reason: str | None
    can_receive: bool = Field(description="In transit, and the user may receive at the destination.")
    can_cancel: bool = Field(description="In transit, and the user may manage transfers at the source.")
    total_value: Decimal
    lines: list[TransferLineOut]
    batches: list[BatchMoved] = Field(description="GRN batches moved; each keeps its original GRN date.")


class ChallanParty(ApiModel):
    company_name: str
    branch_name: str
    location_name: str
    address: str | None
    pincode: str | None
    state_name: str | None
    state_code: str | None
    gstin: str | None
    phone: str | None


class ChallanLine(ApiModel):
    line_no: int
    item_code: str
    description: str
    hsn_code: str | None
    uom_code: str
    quantity: Decimal
    unit_value: Decimal | None
    taxable_value: Decimal | None


class DeliveryChallan(ApiModel):
    """A delivery challan for stock moved between branches (no sale: goods sent for stock transfer)."""

    transfer_id: int
    transfer_no: str
    delivery_challan_no: str
    challan_date: dt.date
    reason: str
    consignor: ChallanParty
    consignee: ChallanParty
    vehicle_no: str | None
    transporter_name: str | None
    remarks: str | None
    lines: list[ChallanLine]
    total_qty: Decimal
    total_value: Decimal


# ---------------------------------------------------------------- adjustments


class AdjustmentLineIn(InputModel):
    item_id: int
    qty_change: Decimal = Field(max_digits=18, decimal_places=3, description="+ adds stock, - removes it.")
    bin_id: int | None = Field(None, description="Rack; for a decrease, leave out to take from any rack.")
    stock_lot_id: int | None = Field(
        None,
        description="Batch to change. A decrease without one takes the oldest; an increase without one is a new batch.",
    )
    unit_cost: Decimal | None = Field(
        None, ge=0, max_digits=18, decimal_places=4, description="For a new batch; default the item's standard cost."
    )
    remarks: str | None = Field(None, max_length=200)
    serial_numbers: list[str] | None = Field(
        None, max_length=500, description="Serialized items: one serial number per unit added (an increase)."
    )
    serial_ids: list[int] | None = Field(
        None,
        max_length=500,
        description="Serialized items: the units removed (a decrease); empty = the oldest in stock.",
    )
    batch_no: str | None = Field(
        None, max_length=40, description="A new batch of a batch-tracked item: the manufacturer's batch number."
    )
    expiry_date: dt.date | None = Field(None, description="A new batch: its expiry date.")

    @model_validator(mode="after")
    def _not_zero(self) -> "AdjustmentLineIn":
        if self.qty_change == 0:
            raise ValueError("qtyChange must not be zero")
        return self


class AdjustmentCreate(InputModel):
    location_id: int
    reason_id: int = Field(description="From GET /inv/adjustment-reasons.")
    adjustment_date: dt.date | None = Field(None, description="Default today.")
    remarks: str | None = Field(None, max_length=300)
    lines: list[AdjustmentLineIn] = Field(min_length=1, max_length=200)


class AdjustmentListItem(ApiModel):
    id: int
    adjustment_no: str
    adjustment_date: dt.date
    location_id: int
    location_name: str
    branch_name: str
    reason: str
    line_count: int
    qty_in: Decimal
    qty_out: Decimal
    status: str
    requested_by: str | None = Field(description="Who made the adjustment.")
    posted_by: str | None
    posted_at: UtcDateTime | None


class AdjustmentQuery(DocumentQuery):
    status: Literal["Pending approval", "Posted", "Rejected"] | None = None


class AdjustmentDecision(InputModel):
    remarks: str | None = Field(None, max_length=300, description="Required to reject.")


class AdjustmentSettings(ApiModel):
    approval_limit: Decimal = Field(
        description="Rupees: an adjustment worth no more than this posts without approval; 0 = all wait."
    )


class AdjustmentSettingsUpdate(InputModel):
    approval_limit: Decimal = Field(
        ge=0,
        max_digits=18,
        decimal_places=2,
        description="Rupees: an adjustment worth no more than this posts without approval; 0 = all wait.",
    )


class AdjustmentLineOut(ApiModel):
    id: int
    item_id: int
    item_code: str
    item_description: str
    uom_code: str
    qty_change: Decimal
    bin_code: str | None
    unit_cost: Decimal | None
    remarks: str | None


class AdjustmentDetail(AdjustmentListItem):
    remarks: str | None
    value_change: Decimal
    estimated_value: Decimal | None = Field(
        description="While waiting for approval: what the lines are expected to be worth (removals as minus)."
    )
    decided_by: str | None
    decided_at: UtcDateTime | None
    decision_remarks: str | None
    lines: list[AdjustmentLineOut]
    batches: list[BatchMoved]


# ---------------------------------------------------------------- batches


class LotQuery(PageQuery):
    item_id: int | None = None
    source_type: StockLotSourceType | None = None
    branch_id: int | None = Field(None, description="Batches received at this branch.")
    in_stock: bool = Field(False, description="Only batches with stock left.")


class LotListItem(ApiModel):
    """A GRN batch: what was received, when (the age start) and how much of it is left."""

    id: int
    lot_no: str
    source_type: StockLotSourceType
    item_id: int
    item_code: str
    item_description: str
    uom_code: str
    grn_id: int | None
    grn_no: str
    grn_date: dt.date
    age_days: int
    supplier_name: str | None
    received_location_name: str
    received_branch_name: str
    unit_cost: Decimal
    qty_received: Decimal
    qty_on_hand: Decimal
    value_on_hand: Decimal
    remarks: str | None
    batch_no: str | None = None
    expiry_date: dt.date | None = None
    created_at: UtcDateTime
