"""Stock reservations, per-location availability and serial numbers."""

import datetime as dt
from decimal import Decimal
from typing import Literal

from pydantic import Field, model_validator

from trishul_api.common.schemas import ApiModel, InputModel, PageQuery, UtcDateTime
from trishul_api.db.models import SerialBatchStatus, StockReservationReservedForType

ReservationShown = Literal["Active", "Expired", "Consumed", "Released"]


class ReservationCreate(InputModel):
    item_id: int
    location_id: int = Field(description="The stock location the quantity is held at.")
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=3)
    reserved_for_type: StockReservationReservedForType
    sales_order_id: int | None = None
    service_call_id: int | None = None
    service_part_request_id: int | None = Field(
        None, description="The engineer's part request this reservation answers (service calls only)."
    )
    reserved_until: UtcDateTime | None = Field(None, description="After this it no longer holds stock.")
    remarks: str | None = Field(None, max_length=300)

    @model_validator(mode="after")
    def _one_owner(self) -> "ReservationCreate":
        if self.reserved_for_type == "Sales order" and (self.sales_order_id is None or self.service_call_id):
            raise ValueError("A sales order reservation needs salesOrderId (and no serviceCallId).")
        if self.reserved_for_type == "Service call" and (self.service_call_id is None or self.sales_order_id):
            raise ValueError("A service call reservation needs serviceCallId (and no salesOrderId).")
        if self.service_part_request_id is not None and self.reserved_for_type != "Service call":
            raise ValueError("Only a service call reservation can answer a part request.")
        return self


class ReservationRelease(InputModel):
    reason: str | None = Field(None, max_length=200)


class ReservationQuery(PageQuery):
    status: ReservationShown | None = None
    item_id: int | None = None
    location_id: int | None = None
    sales_order_id: int | None = None
    service_call_id: int | None = None
    search: str | None = Field(None, max_length=60, description="Item code, order number or call number.")


class ReservationOut(ApiModel):
    id: int
    item_id: int
    item_code: str
    item_description: str
    uom_code: str
    location_id: int
    location_name: str
    branch_name: str
    quantity: Decimal
    qty_consumed: Decimal
    qty_remaining: Decimal
    reserved_for_type: StockReservationReservedForType
    sales_order_id: int | None
    order_no: str | None
    service_call_id: int | None
    call_no: str | None
    customer_name: str | None
    reserved_until: UtcDateTime | None
    status: ReservationShown = Field(description="Expired = still Active but past reservedUntil.")
    remarks: str | None
    reserved_by: str | None
    created_at: UtcDateTime
    released_at: UtcDateTime | None
    release_reason: str | None


class ReservationOwner(ApiModel):
    """An open sales order or service call stock can be reserved for."""

    reserved_for_type: StockReservationReservedForType
    id: int
    number: str
    customer_name: str | None
    status: str
    date: dt.date


class LocationAvailability(ApiModel):
    location_id: int
    location_name: str
    branch_id: int
    branch_name: str
    qty_on_hand: Decimal
    qty_blocked: Decimal = Field(description="In blocked bins or racks: on hand but not pickable.")
    qty_reserved: Decimal
    qty_free: Decimal = Field(description="On hand, outside blocked bins, less what is reserved.")


class SerialQuery(PageQuery):
    item_id: int | None = None
    location_id: int | None = None
    status: SerialBatchStatus | None = None
    search: str | None = Field(None, max_length=60, description="Serial number or item code.")


class SerialOut(ApiModel):
    id: int
    serial_no: str
    item_id: int
    item_code: str
    item_description: str
    status: SerialBatchStatus
    location_id: int | None
    location_name: str | None
    stock_lot_id: int | None
    lot_no: str | None
    grn_no: str | None
    grn_date: dt.date | None
    created_at: UtcDateTime


class SerialMovement(ApiModel):
    move_at: UtcDateTime
    movement: str
    quantity: Decimal
    location_name: str
    bin_code: str | None
    document_type: str
    document_id: int
    reference: str | None
    performed_by: str | None


class SerialDetail(SerialOut):
    movements: list[SerialMovement]
