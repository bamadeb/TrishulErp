import datetime as dt
from decimal import Decimal
from typing import Literal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, UtcDateTime
from trishul_api.db.models.generated.sal import ExchangeMachineStatus


class ConvertToOrder(InputModel):
    quotation_id: int = Field(description="The accepted quotation of this deal the order is made from.")
    customer_po_no: str | None = Field(None, max_length=40)
    customer_po_date: dt.date | None = None
    expected_delivery_date: dt.date | None = None
    is_prepaid: bool = False
    override: bool = Field(
        False, description="Win the deal although its SOP is not complete (needs the override permission)."
    )
    remarks: str | None = Field(None, max_length=300, description="Why the SOP is skipped (needed with override).")


class ReopenDeal(InputModel):
    note: str = Field(min_length=3, max_length=300, description="Why the deal is open again.")


class ExchangeIn(InputModel):
    make: str = Field(min_length=1, max_length=60)
    model: str | None = Field(None, max_length=60)
    serial_number: str | None = Field(None, max_length=40)
    year_of_manufacture: int | None = Field(None, ge=1950, le=2100)
    hmr: Decimal | None = Field(None, ge=0, max_digits=10, decimal_places=1)
    evaluated_value: Decimal | None = Field(None, ge=0, max_digits=18, decimal_places=2)
    agreed_value: Decimal | None = Field(None, ge=0, max_digits=18, decimal_places=2)
    status: ExchangeMachineStatus = "Evaluated"


class ExchangeOut(ApiModel):
    id: int
    make: str
    model: str | None
    serial_number: str | None
    year_of_manufacture: int | None
    hmr: Decimal | None
    evaluated_value: Decimal | None
    agreed_value: Decimal | None
    status: ExchangeMachineStatus


class InstallationCall(InputModel):
    call_type: Literal["INSTALLATION", "PDI"] = "INSTALLATION"
    caller_name: str | None = Field(None, max_length=100, description="Default: the deal's contact.")
    caller_phone: str | None = Field(None, pattern=r"^\+?[0-9]{8,14}$", description="Default: the deal's contact.")
    notes: str | None = Field(None, max_length=1500)
    priority: Literal["Low", "Normal", "High", "Critical"] = "Normal"


class DealOrder(ApiModel):
    order_id: int
    order_no: str
    order_date: dt.date
    status: str
    total: Decimal
    advance_received: Decimal
    credit_check_status: str
    expected_delivery_date: dt.date | None
    customer_po_no: str | None
    finance_mode: str
    finance_application_no: str | None
    service_call_id: int | None
    service_call_no: str | None
    exchange: ExchangeOut | None
    won_at: UtcDateTime | None
