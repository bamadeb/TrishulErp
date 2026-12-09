"""Quick entries (step 4.3): saved voucher / journal templates."""

from decimal import Decimal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, RowVersion
from trishul_api.db.models import VoucherLineEntrySide, VoucherVoucherType


class VoucherTemplateLineIn(InputModel):
    gl_account_id: int = Field(gt=0)
    entry_side: VoucherLineEntrySide | None = Field(None, description="Journal lines: Dr or Cr.")
    amount: Decimal | None = Field(
        None, gt=0, max_digits=18, decimal_places=2, description="Empty: typed each time the template is used."
    )
    gst_pct: Decimal = Field(Decimal(0), ge=0, le=100, max_digits=5, decimal_places=2)
    cost_centre_id: int | None = Field(None, gt=0)
    customer_id: int | None = Field(None, gt=0, description="Journal debtors line (optional: picked when used).")
    supplier_id: int | None = Field(None, gt=0, description="Journal creditors line (optional: picked when used).")
    narration: str | None = Field(None, max_length=300)


class VoucherTemplateUpdate(InputModel):
    name: str = Field(min_length=2, max_length=100)
    voucher_type: VoucherVoucherType
    bank_account_id: int | None = Field(None, gt=0, description="Payment / receipt / contra: the usual account.")
    to_bank_account_id: int | None = Field(None, gt=0, description="Contra: the account the money goes to.")
    branch_id: int | None = Field(None, gt=0)
    payment_mode: str | None = Field(None, max_length=20)
    party_name: str | None = Field(None, max_length=150)
    is_inter_state: bool = False
    amount: Decimal | None = Field(None, gt=0, max_digits=18, decimal_places=2, description="Contra: fixed amount.")
    tds_pct: Decimal = Field(
        Decimal(0), ge=0, lt=100, max_digits=5, decimal_places=2, description="Payment: TDS as % of the taxable total."
    )
    reverse_next_month: bool = Field(False, description="Journal: reverse on the 1st of the next month.")
    narration: str | None = Field(None, max_length=500, description="May use {month} and {date}.")
    lines: list[VoucherTemplateLineIn] = Field(default_factory=list, max_length=100)


class VoucherTemplateCreate(VoucherTemplateUpdate):
    company_id: int = Field(gt=0)


class VoucherTemplateFromVoucher(InputModel):
    name: str = Field(min_length=2, max_length=100)


class VoucherTemplateLineOut(ApiModel):
    line_no: int
    gl_account_id: int
    account_code: str
    account_name: str
    entry_side: VoucherLineEntrySide | None
    amount: Decimal | None
    gst_pct: Decimal
    cost_centre_id: int | None
    customer_id: int | None
    supplier_id: int | None
    party: str | None = Field(description="The customer or supplier name.")
    narration: str | None
    problem: str | None = Field(description="Why this line cannot be used as saved (e.g. the ledger is inactive).")


class VoucherTemplateItem(ApiModel):
    id: int
    name: str
    voucher_type: VoucherVoucherType
    account: str | None = Field(description="The usual bank or cash account.")
    line_count: int
    fixed_amount: Decimal | None = Field(description="Total of the fixed line amounts (contra: its amount).")
    narration: str | None
    problems: int = Field(description="Lines or accounts that are no longer usable.")
    row_version: RowVersion


class VoucherTemplateDetail(ApiModel):
    id: int
    company_id: int
    name: str
    voucher_type: VoucherVoucherType
    bank_account_id: int | None
    to_bank_account_id: int | None
    branch_id: int | None
    payment_mode: str | None
    party_name: str | None
    is_inter_state: bool
    amount: Decimal | None
    tds_pct: Decimal
    reverse_next_month: bool
    narration: str | None
    problems: list[str] = Field(description="Header problems (inactive account or branch).")
    lines: list[VoucherTemplateLineOut]
    row_version: RowVersion
