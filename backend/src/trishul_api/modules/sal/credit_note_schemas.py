"""Customer credit notes: sales returns (goods back into stock) and price adjustments / discounts."""

import datetime as dt
from decimal import Decimal
from typing import Literal

from pydantic import Field, model_validator

from trishul_api.common.schemas import ApiModel, InputModel, UtcDateTime
from trishul_api.modules.sal.account_schemas import SalesAccountQuery
from trishul_api.modules.sal.lines import QTY

CustomerCreditNoteType = Literal["Sales return", "Price adjustment", "Discount"]


class CustomerCreditNoteLineIn(InputModel):
    sales_invoice_line_id: int
    quantity: Decimal = QTY
    unit_price: Decimal | None = Field(
        None,
        ge=0,
        max_digits=18,
        decimal_places=4,
        description="Credit per unit before GST. Default: the invoice's price after discount (a return); "
        "required for a price adjustment or discount.",
    )
    location_id: int | None = Field(None, description="Sales return: where the goods go back into stock.")
    bin_id: int | None = Field(None, description="Sales return: rack they are put into.")
    serial_ids: list[int] | None = Field(
        None, max_length=500, description="Sales return of a serialized item: the units coming back."
    )


class CustomerCreditNoteCreate(InputModel):
    sales_invoice_id: int = Field(description="The invoice credited (GST: a credit note refers to its invoice).")
    note_type: CustomerCreditNoteType
    note_date: dt.date | None = Field(None, description="Default today.")
    reason_id: int | None = Field(None, description="From the return reasons list.")
    remarks: str | None = Field(None, max_length=300)
    lines: list[CustomerCreditNoteLineIn] = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def _one_line_per_invoice_line(self) -> "CustomerCreditNoteCreate":
        ids = [line.sales_invoice_line_id for line in self.lines]
        if len(ids) != len(set(ids)):
            raise ValueError("Each invoice line can appear only once on a credit note.")
        return self


class CustomerCreditNoteQuery(SalesAccountQuery):
    sales_invoice_id: int | None = None
    note_type: CustomerCreditNoteType | None = None


class CustomerCreditNoteListItem(ApiModel):
    id: int
    credit_note_no: str
    note_date: dt.date
    note_type: str
    customer_id: int
    customer_name: str
    sales_invoice_id: int | None
    invoice_no: str | None
    branch_name: str | None
    taxable_value: Decimal
    tax_amount: Decimal
    total: Decimal
    status: str
    created_at: UtcDateTime


class CustomerCreditNoteLineOut(ApiModel):
    id: int
    sales_invoice_line_id: int | None
    item_id: int | None
    item_code: str | None
    description: str
    quantity: Decimal
    unit_price: Decimal
    gst_pct: Decimal | None
    tax_amount: Decimal
    line_total: Decimal
    location_name: str | None = Field(description="Sales return: where the goods went back into stock.")
    bin_code: str | None
    serials: list[str] = Field(default_factory=list, description="Serial numbers that came back.")


class CustomerCreditNoteDetail(CustomerCreditNoteListItem):
    reason: str | None
    remarks: str | None
    created_by: str | None
    adjusted: Decimal = Field(description="Set against the invoice.")
    lines: list[CustomerCreditNoteLineOut]


class ReturnableSerial(ApiModel):
    id: int
    serial_no: str


class ReturnableLine(ApiModel):
    """An invoice line with what can still be credited: returned (goods) or credited (value)."""

    sales_invoice_line_id: int
    item_id: int | None
    item_code: str | None
    description: str
    is_stock: bool = Field(description="A stock item: a sales return puts it back into stock.")
    is_serialized: bool
    quantity: Decimal = Field(description="Invoiced.")
    qty_returnable: Decimal = Field(description="Invoiced less already returned.")
    unit_price: Decimal = Field(description="After discount, before GST.")
    gst_pct: Decimal
    value_creditable: Decimal = Field(description="Taxable value not yet credited.")
    serials: list[ReturnableSerial] = Field(description="Serial numbers sold on this line and not yet returned.")


class ReturnableInvoice(ApiModel):
    sales_invoice_id: int
    invoice_no: str
    invoice_date: dt.date
    customer_id: int
    customer_name: str
    branch_id: int
    location_id: int | None = Field(description="Where the invoice took stock from (a direct invoice).")
    lines: list[ReturnableLine]
