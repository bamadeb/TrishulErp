from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, UtcDateTime
from trishul_api.db.models import BankMatchType, BankReconciliationStatus

MatchState = Literal["Unmatched", "Matched", "All"]


class RecoSummary(ApiModel):
    """Bank reconciliation statement of one account at a date."""

    bank_account_id: int
    account: str
    company_id: int
    as_of_date: date
    accounting_start_date: date | None = Field(description="Statement lines before it are not reconciled.")
    last_reconciled_date: date | None
    reconciled_balance: Decimal | None
    book_balance: Decimal = Field(description="Balance of the bank ledger at the date (+ = money in the bank).")
    uncleared_deposits: Decimal = Field(description="Received in the books, not yet credited by the bank.")
    uncleared_payments: Decimal = Field(description="Paid in the books, not yet debited by the bank.")
    bank_credits_not_in_books: Decimal
    bank_debits_not_in_books: Decimal
    adjusted_balance: Decimal = Field(
        description="Book balance - uncleared deposits + uncleared payments + bank credits - bank debits not in books."
    )
    statement_balance: Decimal | None = Field(description="Bank balance at the date; null if the statement has none.")
    statement_balance_date: date | None = Field(description="Date of the statement line the balance comes from.")
    difference: Decimal | None = Field(description="Statement balance - adjusted balance; 0 when reconciled.")
    last_statement_date: date | None
    unmatched_lines: int = Field(description="Statement lines (from the start date) not yet matched, all dates.")
    unmatched_entries: int = Field(description="Ledger entries not yet matched, all dates.")
    open_lines_to_date: int = Field(description="Statement lines up to the date not matched by then.")
    can_close: bool
    close_blockers: list[str]


class RecoQuery(ApiModel):
    bank_account_id: int = Field(gt=0)
    status: MatchState = "Unmatched"
    date_from: date | None = None
    date_to: date | None = None
    search: str | None = Field(None, max_length=100)
    page: int = Field(1, ge=1)
    page_size: int = Field(200, ge=1, le=1000)


class RecoLine(ApiModel):
    """A bank statement line with its match."""

    id: int
    statement_date: date
    value_date: date | None
    description: str | None
    reference: str | None
    debit: Decimal = Field(description="Withdrawal.")
    credit: Decimal = Field(description="Deposit.")
    balance: Decimal | None
    match_id: int | None
    match_type: BankMatchType | None
    settled_date: date | None


class RecoEntry(ApiModel):
    """A ledger entry on the bank's ledger with its match. Debit = money in, credit = money out."""

    id: int
    entry_date: date
    journal_id: int
    journal_no: str
    journal_type: str
    source_type: str | None
    source_id: int | None
    document_no: str | None
    party: str | None
    reference: str | None
    narration: str | None
    debit: Decimal
    credit: Decimal
    is_reversal: bool
    match_id: int | None
    match_type: BankMatchType | None
    settled_date: date | None


class RecoLinePage(ApiModel):
    items: list[RecoLine]
    total: int
    page: int
    page_size: int
    total_debit: Decimal
    total_credit: Decimal


class RecoEntryPage(ApiModel):
    items: list[RecoEntry]
    total: int
    page: int
    page_size: int
    total_debit: Decimal
    total_credit: Decimal


class BankMatchCreate(InputModel):
    bank_account_id: int = Field(gt=0)
    statement_line_ids: list[int] = Field(default_factory=list, max_length=200)
    gl_entry_ids: list[int] = Field(default_factory=list, max_length=200)
    note: str | None = Field(None, max_length=300)


class BankMatchDetail(ApiModel):
    id: int
    bank_account_id: int
    match_type: BankMatchType
    settled_date: date
    amount: Decimal = Field(description="Net amount (+ in / - out).")
    note: str | None
    matched_by: str | None
    matched_at: UtcDateTime
    lines: list[RecoLine]
    entries: list[RecoEntry]


class AutoMatchRequest(InputModel):
    up_to: date | None = Field(None, description="Only statement lines up to this date; default all.")


class AutoMatchResult(ApiModel):
    by_reference: int = Field(description="Matched on amount and cheque / UTR reference.")
    by_amount: int = Field(description="Matched on amount and a close date, the only candidate on both sides.")
    pairs: int = Field(description="Ledger entries paired with their reversal.")
    unmatched_lines: int
    unmatched_entries: int


class RecoClose(InputModel):
    as_of_date: date
    notes: str | None = Field(None, max_length=500)


class RecoReopen(InputModel):
    reason: str = Field(min_length=3, max_length=300)


class BankReconciliationQuery(ApiModel):
    bank_account_id: int = Field(gt=0)
    page: int = Field(1, ge=1)
    page_size: int = Field(50, ge=1, le=200)


class BankReconciliationItem(ApiModel):
    id: int
    bank_account_id: int
    as_of_date: date
    previous_date: date | None
    statement_balance: Decimal
    book_balance: Decimal
    uncleared_deposits: Decimal
    uncleared_payments: Decimal
    status: BankReconciliationStatus
    notes: str | None
    closed_by: str | None
    closed_at: UtcDateTime
    reopened_by: str | None
    reopened_at: UtcDateTime | None
    reopen_reason: str | None
    can_reopen: bool
