import datetime as dt
from decimal import Decimal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, UtcDateTime
from trishul_api.modules.sal.customer_schemas import SaleStockAt


class DealQuotation(ApiModel):
    id: int
    quotation_no: str
    quotation_date: dt.date
    valid_until: dt.date | None
    current_version: int
    status: str
    state: str = Field(description="The status, with a submitted quotation past its validity shown as Expired.")
    quotation_type: str
    total: Decimal
    sent_at: UtcDateTime | None
    sent_via: str | None
    sent_to: str | None
    accepted_on: dt.date | None
    acceptance_mode: str | None
    accepted_by_name: str | None
    customer_reference: str | None


class OutstandingQuotation(ApiModel):
    """A quotation sent (or ready to send) to a customer that has not answered yet."""

    id: int
    quotation_no: str
    customer_name: str
    opportunity_id: int
    opportunity_no: str
    salesperson_name: str
    total: Decimal
    status: str
    state: str
    valid_until: dt.date | None
    sent_at: UtcDateTime | None
    days_waiting: int | None = Field(
        description="Days since it was sent, or since it was made if never recorded as sent."
    )
    days_left: int | None = Field(description="Days until the quotation lapses (negative: already lapsed).")


class DealStockItem(ApiModel):
    item_id: int
    item_code: str
    description: str
    matched_by: str = Field(
        description="Model: the item is linked to the deal's machine model. Code: the model code is in the item."
    )
    uom_code: str
    gst_pct: Decimal | None
    price: Decimal | None
    price_list: str | None
    total_on_hand: Decimal
    stock: list[SaleStockAt]


class LineAvailability(ApiModel):
    machine_model_name: str | None
    quantity_needed: int
    total_on_hand: Decimal
    is_enough: bool
    items: list[DealStockItem]
    note: str | None = Field(description="Why the list is empty or approximate.")


class DealAvailability(LineAvailability):
    """The first machine's figures (as before) and, for a deal with several machines, every machine in `lines`."""

    lines: list[LineAvailability]
