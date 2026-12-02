from datetime import date
from decimal import Decimal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, UtcDateTime
from trishul_api.db.models import AccountClassClassType, JournalJournalType, JournalStatus


class JournalQuery(ApiModel):
    company_id: int = Field(gt=0)
    date_from: date | None = None
    date_to: date | None = None
    journal_type: JournalJournalType | None = None
    search: str | None = Field(None, max_length=100, description="Journal number or narration.")
    page: int = Field(1, ge=1)
    page_size: int = Field(50, ge=1, le=200)


class JournalListItem(ApiModel):
    id: int
    journal_no: str
    journal_date: date
    journal_type: JournalJournalType
    source_document_type: str | None
    source_document_id: int | None
    narration: str | None
    total: Decimal
    status: JournalStatus
    reversed_journal_id: int | None = Field(description="Set on a reversal: the journal it reverses.")
    branch_name: str | None


class JournalLineOut(ApiModel):
    line_no: int
    gl_account_id: int
    account_code: str
    account_name: str
    debit: Decimal
    credit: Decimal
    party: str | None = Field(description="Customer, supplier or employee on the line.")
    branch_name: str | None
    brand_name: str | None
    narration: str | None


class JournalDetail(JournalListItem):
    posted_by: str | None
    posted_at: UtcDateTime | None
    reversed_by_journal_id: int | None = Field(description="Set on a reversed journal: the reversal.")
    lines: list[JournalLineOut]


class AccountLedgerQuery(ApiModel):
    company_id: int = Field(gt=0)
    gl_account_id: int = Field(gt=0)
    date_from: date
    date_to: date
    customer_id: int | None = Field(None, gt=0)
    supplier_id: int | None = Field(None, gt=0)
    branch_id: int | None = Field(None, gt=0)


class LedgerEntryOut(ApiModel):
    entry_date: date
    journal_id: int
    journal_no: str
    journal_type: JournalJournalType
    source_document_type: str | None
    source_document_id: int | None
    narration: str | None
    party: str | None
    debit: Decimal
    credit: Decimal
    balance: Decimal = Field(description="Running balance after this entry; debit positive.")


class AccountLedger(ApiModel):
    gl_account_id: int
    account_code: str
    account_name: str
    class_type: AccountClassClassType
    date_from: date
    date_to: date
    opening: Decimal = Field(description="Balance before date_from; debit positive.")
    total_debit: Decimal
    total_credit: Decimal
    closing: Decimal
    entries: list[LedgerEntryOut]
    truncated: bool = Field(description="More than 2,000 entries: narrow the dates to see them all.")


class TrialBalanceQuery(ApiModel):
    company_id: int = Field(gt=0)
    date_from: date
    date_to: date
    branch_id: int | None = Field(None, gt=0)
    include_zero: bool = Field(False, description="Also list ledgers with no balance and no entries.")


class TrialBalanceRow(ApiModel):
    gl_account_id: int
    account_code: str
    account_name: str
    group_id: int
    group_name: str
    class_type: AccountClassClassType
    opening: Decimal = Field(description="Debit positive.")
    debit: Decimal
    credit: Decimal
    closing: Decimal = Field(description="Debit positive.")


class TrialBalance(ApiModel):
    company_id: int
    date_from: date
    date_to: date
    rows: list[TrialBalanceRow]
    total_debit: Decimal = Field(description="Sum of the period's debits.")
    total_credit: Decimal
    closing_debit: Decimal = Field(description="Sum of debit closing balances.")
    closing_credit: Decimal
    balanced: bool
