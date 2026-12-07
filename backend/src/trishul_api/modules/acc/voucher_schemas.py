from datetime import date
from decimal import Decimal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, UtcDateTime
from trishul_api.db.models import VoucherStatus, VoucherVoucherType

MONEY = Field(gt=0, max_digits=18, decimal_places=2)


class VoucherLineIn(InputModel):
    gl_account_id: int = Field(gt=0)
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=2, description="Taxable amount, before GST.")
    gst_pct: Decimal = Field(Decimal(0), ge=0, le=100, max_digits=5, decimal_places=2)
    cost_centre_id: int | None = Field(None, gt=0)
    narration: str | None = Field(None, max_length=300)


class VoucherCreate(InputModel):
    company_id: int = Field(gt=0)
    voucher_type: VoucherVoucherType
    voucher_date: date
    bank_account_id: int = Field(gt=0, description="Paid from (payment), received into (receipt), from (contra).")
    to_bank_account_id: int | None = Field(None, gt=0, description="Contra: the account the money goes to.")
    branch_id: int | None = Field(None, gt=0, description="Default: the bank or cash account's branch.")
    payment_mode: str | None = Field(None, max_length=20)
    reference_no: str | None = Field(None, max_length=60)
    party_name: str | None = Field(None, max_length=150, description="Paid to / received from.")
    is_inter_state: bool = Field(False, description="GST as IGST instead of CGST + SGST.")
    amount: Decimal | None = Field(None, gt=0, max_digits=18, decimal_places=2, description="Contra only.")
    tds_amount: Decimal = Field(Decimal(0), ge=0, max_digits=18, decimal_places=2, description="Payment only.")
    narration: str | None = Field(None, max_length=500)
    lines: list[VoucherLineIn] = Field(default_factory=list, max_length=100, description="Payment / receipt.")
    statement_line_id: int | None = Field(
        None, gt=0, description="Made from this bank statement line: matched with it when the voucher posts."
    )


class VoucherQuery(ApiModel):
    company_id: int = Field(gt=0)
    voucher_type: VoucherVoucherType | None = None
    status: VoucherStatus | None = None
    date_from: date | None = None
    date_to: date | None = None
    search: str | None = Field(None, max_length=100, description="Number, party, reference or narration.")
    page: int = Field(1, ge=1)
    page_size: int = Field(50, ge=1, le=200)


class VoucherListItem(ApiModel):
    id: int
    voucher_no: str
    voucher_type: VoucherVoucherType
    voucher_date: date
    account: str = Field(description="Paid from / received into / contra from.")
    to_account: str | None
    party_name: str | None
    amount: Decimal
    tds_amount: Decimal
    status: VoucherStatus
    entered_by: str | None
    journal_id: int | None


class VoucherLineOut(ApiModel):
    line_no: int
    gl_account_id: int
    account_code: str
    account_name: str
    amount: Decimal
    gst_pct: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    cost_centre: str | None
    narration: str | None


class VoucherDetail(VoucherListItem):
    company_id: int
    branch_name: str | None
    payment_mode: str | None
    reference_no: str | None
    is_inter_state: bool
    narration: str | None
    entered_at: UtcDateTime | None
    approved_by: str | None
    approved_at: UtcDateTime | None
    decision_remarks: str | None
    cancelled_at: UtcDateTime | None
    cancel_reason: str | None
    can_approve: bool = Field(description="Pending, and the user may approve it (not the person who entered it).")
    lines: list[VoucherLineOut]


class VoucherDecision(InputModel):
    remarks: str | None = Field(None, max_length=300, description="Required to reject.")


class VoucherCancel(InputModel):
    reason: str = Field(min_length=3, max_length=300)


class VoucherOptionAccount(ApiModel):
    id: int
    label: str
    account_type: str
    branch_id: int | None


class VoucherOptionLedger(ApiModel):
    id: int
    account_code: str
    account_name: str
    class_type: str


class VoucherOptionCentre(ApiModel):
    id: int
    code: str
    name: str


class VoucherOptions(ApiModel):
    approval_limit: Decimal = Field(description="Vouchers above this wait for a second person's approval.")
    accounts: list[VoucherOptionAccount] = Field(description="Active bank and cash accounts.")
    ledgers: list[VoucherOptionLedger] = Field(description="Ledgers a voucher line may use.")
    cost_centres: list[VoucherOptionCentre]
