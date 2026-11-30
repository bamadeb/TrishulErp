"""Stock planning: movement classes (fast / slow / non-moving) and items to reorder."""

import datetime as dt
from decimal import Decimal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, PageQuery, RowVersion, UtcDateTime


class MovementClassOut(ApiModel):
    id: int
    code: str
    name: str
    criteria: str | None
    min_issues_per_year: int | None
    item_count: int
    row_version: RowVersion


class MovementClassUpdate(InputModel):
    min_issues_per_year: int = Field(ge=0, le=100000, description="Issues or sales in 12 months to be in this class.")
    criteria: str | None = Field(None, max_length=300)


class ClassificationCreate(InputModel):
    lookback_days: int = Field(365, ge=30, le=730, description="Sales and issues counted over this many days.")


class ClassificationResult(ApiModel):
    classified_at: UtcDateTime
    items: int
    by_class: dict[str, int] = Field(description="Items per class code.")


class MovementAnalysisQuery(PageQuery):
    class_code: str | None = Field(None, max_length=5)
    category_id: int | None = None


class MovementAnalysisRow(ApiModel):
    item_id: int
    item_code: str
    item_description: str
    category_name: str | None
    uom_code: str
    class_code: str | None
    class_name: str | None
    issue_count: int = Field(description="Sales and issues in the last 12 months (documents).")
    qty_out: Decimal
    last_out_at: UtcDateTime | None
    qty_on_hand: Decimal
    stock_value: Decimal


class ReorderQuery(PageQuery):
    branch_id: int | None = Field(None, description="Count only stock and orders of this branch.")
    category_id: int | None = None


class ReorderRow(ApiModel):
    item_id: int
    item_code: str
    item_description: str
    uom_code: str
    principal_id: int | None
    reorder_level: Decimal
    reorder_qty: Decimal | None
    lead_time_days: int | None
    qty_on_hand: Decimal
    qty_reserved: Decimal
    qty_available: Decimal
    qty_on_order: Decimal = Field(description="Ordered from suppliers, not yet received.")
    suggested_qty: Decimal
    last_supplier_id: int | None
    last_supplier_name: str | None
    last_cost: Decimal | None


class ReorderLineIn(InputModel):
    item_id: int
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=3)
    unit_price: Decimal | None = Field(
        None, ge=0, max_digits=18, decimal_places=4, description="Default: last purchase cost, else standard cost."
    )


class ReorderOrderCreate(InputModel):
    supplier_id: int
    delivery_location_id: int
    expected_date: dt.date | None = None
    remarks: str | None = Field(None, max_length=500)
    lines: list[ReorderLineIn] = Field(min_length=1, max_length=200)


class ReorderOrderOut(ApiModel):
    purchase_order_id: int
    po_no: str
    line_count: int
