"""Item sales and purchases (GRN) reports for the inventory reports page."""

import datetime as dt
from decimal import Decimal
from typing import Literal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, PageQuery


class PeriodQuery(PageQuery):
    from_date: dt.date | None = Field(None, description="Default: the first of this month.")
    to_date: dt.date | None = Field(None, description="Default today.")
    branch_id: int | None = None
    category_id: int | None = Field(None, description="Items of this category and its subcategories.")
    search: str | None = Field(None, max_length=100, description="Item code or description, or the party's name.")


# ---------------------------------------------------------------- item sales


class ItemSalesQuery(PeriodQuery):
    group_by: Literal["item", "customer"] = "item"


class ItemSalesAmounts(ApiModel):
    qty_sold: Decimal
    qty_returned: Decimal = Field(description="On sales-return credit notes in the period.")
    net_qty: Decimal
    sales_value: Decimal = Field(description="Invoiced, before GST, after discount.")
    credited_value: Decimal = Field(description="Credit notes in the period (returns, price adjustments, discounts).")
    net_sales: Decimal
    cost: Decimal = Field(description="Of the goods sold less returned, at the batches' cost.")
    margin: Decimal
    margin_pct: Decimal | None = Field(description="Margin over net sales; empty without sales.")


class ItemSalesRow(ItemSalesAmounts):
    key: int
    code: str
    name: str
    uom_code: str | None = Field(description="Grouped by item.")


class ItemSalesReport(ApiModel):
    from_date: dt.date
    to_date: dt.date
    group_by: str
    rows: list[ItemSalesRow]
    total: int
    page: int
    page_size: int
    totals: ItemSalesAmounts


# ---------------------------------------------------------------- purchases (GRN valuation)


class PurchasesQuery(PeriodQuery):
    group_by: Literal["item", "supplier", "grn"] = "item"
    supplier_id: int | None = None


class PurchasesAmounts(ApiModel):
    qty_accepted: Decimal
    qty_rejected: Decimal
    value: Decimal = Field(description="Accepted, at the supplier's price.")
    landed_value: Decimal = Field(description="Accepted, at the batch cost (with freight and other charges).")
    charges: Decimal = Field(description="Landed value less value: the freight and other charges.")


class PurchasesRow(PurchasesAmounts):
    key: int
    code: str
    name: str
    date: dt.date | None = Field(description="Grouped by GRN: its date.")
    context: str | None = Field(description="Grouped by GRN: the supplier; by item: its unit.")
    lines: int


class PurchasesReport(ApiModel):
    from_date: dt.date
    to_date: dt.date
    group_by: str
    rows: list[PurchasesRow]
    total: int
    page: int
    page_size: int
    totals: PurchasesAmounts
