"""One item's stock position across the user's branches: on hand, on order, in transit, demand and age.

Demand (open sales orders and part requests on open service calls) has no warehouse location, so it is
counted per branch, and "available" is the branch's stock on hand less that branch's demand.
"""

import datetime as dt
from decimal import Decimal
from typing import Literal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, UtcDateTime
from trishul_api.db.models import BranchBranchType

DemandSource = Literal["Sales order", "Part request"]


class ItemStatusLocation(ApiModel):
    """The item at one stock location."""

    location_id: int
    location_code: str
    location_name: str
    qty_on_hand: Decimal
    value: Decimal | None = Field(description="At GRN cost; empty for users who may not see costs.")
    min_qty: Decimal | None = Field(description="Minimum set on the item's home bin here, if any.")
    on_order: Decimal = Field(description="Open purchase orders to be delivered here, not yet received.")
    in_transit: Decimal = Field(description="Transfers sent to this location and not yet received.")
    oldest_grn_date: dt.date | None = Field(description="GRN date of the oldest stock still here.")
    oldest_age_days: int | None
    last_in_at: UtcDateTime | None = Field(description="Last time stock came in (GRN, transfer, adjustment).")
    last_out_at: UtcDateTime | None = Field(description="Last time stock went out (issue, transfer, adjustment).")


class ItemStatusBranch(ApiModel):
    """A branch's locations with their totals. Demand and available are per branch."""

    branch_id: int
    branch_code: str
    branch_name: str
    branch_type: BranchBranchType
    supplied_from: str | None = Field(description="Warehouse that supplies this branch, if any.")
    qty_on_hand: Decimal
    value: Decimal | None
    on_order: Decimal
    in_transit: Decimal
    demand: Decimal
    available: Decimal = Field(description="On hand less demand; negative when demand is more than stock.")
    locations: list[ItemStatusLocation]


class ItemDemandLine(ApiModel):
    """An open need for the item: a sales order line not yet delivered, or a part request not yet issued."""

    source: DemandSource
    document_id: int = Field(description="Sales order id, or the service call id for a part request.")
    document_no: str
    document_date: dt.date
    branch_id: int
    branch_name: str
    customer_name: str | None
    status: str
    quantity: Decimal = Field(description="Still needed.")


class ItemOnOrderLine(ApiModel):
    """An open purchase order line for the item."""

    purchase_order_id: int
    po_no: str
    po_date: dt.date
    expected_date: dt.date | None
    supplier_name: str
    location_id: int
    location_name: str
    status: str
    quantity: Decimal = Field(description="Ordered, not yet received.")


class ItemStatus(ApiModel):
    item_id: int
    item_code: str
    description: str
    uom_code: str
    reorder_level: Decimal | None
    reorder_qty: Decimal | None
    first_received_date: dt.date | None = Field(description="Earliest GRN date of the item at the user's locations.")
    total_age_days: int | None
    qty_on_hand: Decimal
    value: Decimal | None
    on_order: Decimal
    in_transit: Decimal
    demand: Decimal
    available: Decimal
    below_reorder: bool = Field(description="On hand is at or below the item's reorder level.")
    branches: list[ItemStatusBranch]
    demand_lines: list[ItemDemandLine]
    on_order_lines: list[ItemOnOrderLine]
