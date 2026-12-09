from datetime import date
from decimal import Decimal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, UtcDateTime
from trishul_api.db.models import VoucherLineEntrySide, VoucherStatus, VoucherVoucherType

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
    account: str | None = Field(description="Paid from / received into / contra from (none on a journal).")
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
    entry_side: VoucherLineEntrySide | None = Field(description="Journal lines: Dr or Cr.")
    party: str | None = Field(description="Journal lines: the customer or supplier.")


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
    reverse_on: date | None = Field(description="Journal: reversed automatically on this date.")
    reversal_journal_id: int | None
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


# ---------------------------------------------------------------------- journal vouchers (step 4.1)
class JournalLineIn(InputModel):
    gl_account_id: int = Field(gt=0)
    debit: Decimal = Field(Decimal(0), ge=0, max_digits=18, decimal_places=2)
    credit: Decimal = Field(Decimal(0), ge=0, max_digits=18, decimal_places=2)
    customer_id: int | None = Field(None, gt=0, description="Required on a debtors ledger line.")
    supplier_id: int | None = Field(None, gt=0, description="Required on a creditors ledger line.")
    cost_centre_id: int | None = Field(None, gt=0)
    narration: str | None = Field(None, max_length=300)


class JournalVoucherCreate(InputModel):
    company_id: int = Field(gt=0)
    voucher_date: date
    branch_id: int | None = Field(None, gt=0)
    reference_no: str | None = Field(None, max_length=60)
    narration: str = Field(min_length=3, max_length=500, description="Why the entry is made.")
    reverse_on: date | None = Field(
        None, description="Month-end accrual: the entry is reversed on this date (after the voucher date)."
    )
    lines: list[JournalLineIn] = Field(min_length=2, max_length=100, description="Debits must equal credits.")


class JournalOptionLedger(ApiModel):
    id: int
    account_code: str
    account_name: str
    class_type: str
    account_type: str
    party: str | None = Field(description="Customer or Supplier: the line must name one.")
    automatic: bool = Field(description="Takes automatic postings: needs the acc.journal.auto_ledgers permission.")


class JournalOptions(ApiModel):
    approval_limit: Decimal = Field(description="Journals above this wait for a second person's approval.")
    can_use_automatic: bool = Field(description="The user may use ledgers that take automatic postings.")
    ledgers: list[JournalOptionLedger] = Field(description="Ledgers a journal line may use (no bank or cash).")
    cost_centres: list[VoucherOptionCentre]
    branches: list[VoucherOptionCentre] = Field(description="The company's branches (code, name).")


class JournalPartyQuery(ApiModel):
    company_id: int = Field(gt=0)
    party: str = Field(pattern="^(Customer|Supplier)$")
    search: str | None = Field(None, max_length=100)


class JournalParty(ApiModel):
    id: int
    name: str
    code: str | None
