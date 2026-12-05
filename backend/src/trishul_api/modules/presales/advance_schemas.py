import datetime as dt
from decimal import Decimal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel
from trishul_api.db.models.generated.sal import ReceiptPaymentMode


class AdvanceCreate(InputModel):
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=2)
    receipt_date: dt.date | None = Field(None, description="Default today.")
    payment_mode: ReceiptPaymentMode
    reference_no: str | None = Field(None, max_length=40, description="UTR, cheque or UPI reference.")
    bank_name: str | None = Field(None, max_length=100)
    cheque_date: dt.date | None = None
    bank_account_id: int | None = Field(None, gt=0, description="Our bank or cash account the money went into.")
    remarks: str | None = Field(None, max_length=300)


class AdvanceOut(ApiModel):
    receipt_id: int
    receipt_no: str
    receipt_date: dt.date
    payment_mode: str
    reference_no: str | None
    amount: Decimal
    allocated: Decimal
    status: str = Field(description="Received, Adjusted (set against an invoice), Bounced or Cancelled.")
    sales_order_id: int | None
    order_no: str | None


class AdvanceSummary(ApiModel):
    items: list[AdvanceOut]
    total_received: Decimal = Field(description="Posted advances not bounced or cancelled.")
    deal_value: Decimal | None
    percent_of_deal: Decimal | None
