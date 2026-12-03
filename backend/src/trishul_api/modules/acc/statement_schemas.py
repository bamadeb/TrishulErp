from datetime import date
from decimal import Decimal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, UtcDateTime
from trishul_api.db.models import BankStatementImportStatus
from trishul_api.modules.acc.statement_reader import AmountMode, DateOrder

_COL = Field(None, max_length=100)


class StatementFormat(InputModel):
    """Which header in the file holds what. Columns are named by their header text in the header row."""

    header_row: int = Field(ge=1, le=200, description="1-based row of the header.")
    date: str = Field(min_length=1, max_length=100, description="Transaction (posting) date column.")
    value_date: str | None = _COL
    description: str | None = _COL
    reference: str | None = Field(None, max_length=100, description="Cheque / UTR / reference column.")
    amount_mode: AmountMode = "Debit and credit"
    debit: str | None = Field(None, max_length=100, description="Withdrawals (Debit and credit mode).")
    credit: str | None = Field(None, max_length=100, description="Deposits (Debit and credit mode).")
    amount: str | None = Field(None, max_length=100, description="Signed amount, or amount with a Dr/Cr column.")
    drcr: str | None = Field(None, max_length=100, description="The Dr/Cr column (Amount and Dr/Cr mode).")
    balance: str | None = Field(None, max_length=100, description="Running balance, used to check the file.")
    date_order: DateOrder = Field("DMY", description="For dates written as text: 31/03/2026 = DMY.")


class StatementLineOut(ApiModel):
    id: int | None = Field(description="Empty in a preview.")
    line_no: int | None
    statement_date: date
    value_date: date | None
    description: str | None
    reference: str | None
    debit: Decimal = Field(description="Withdrawal.")
    credit: Decimal = Field(description="Deposit.")
    balance: Decimal | None


class StatementPreview(ApiModel):
    file_name: str
    headers: list[str] = Field(description="Cells of the header row.")
    format: StatementFormat | None = Field(description="The map used: the account's saved one, or a guess.")
    format_source: str = Field(description="Saved, Guessed, Given or None (no header found).")
    raw_rows: list[list[str | None]] = Field(description="The first rows under the header, as in the file.")
    lines: list[StatementLineOut] = Field(description="The first lines read with the map.")
    lines_found: int
    skipped: list[str] = Field(description="Rows not read (no date, no amount ...), first 20.")
    skipped_count: int
    period_from: date | None
    period_to: date | None
    total_debit: Decimal
    total_credit: Decimal
    balance_breaks: int = Field(description="Rows whose running balance does not follow the row before.")


class StatementImportItem(ApiModel):
    id: int
    bank_account_id: int
    account: str
    file_name: str
    uploaded_by: str | None
    uploaded_at: UtcDateTime | None
    period_from: date | None
    period_to: date | None
    opening_balance: Decimal | None
    closing_balance: Decimal | None
    rows_read: int
    lines_added: int
    duplicates: int
    unreadable: int
    balance_breaks: int
    notes: str | None
    status: BankStatementImportStatus


class StatementImportQuery(ApiModel):
    company_id: int = Field(gt=0)
    bank_account_id: int | None = Field(None, gt=0)
    include_removed: bool = False
    page: int = Field(1, ge=1)
    page_size: int = Field(50, ge=1, le=200)


class StatementLineQuery(ApiModel):
    bank_account_id: int = Field(gt=0)
    import_id: int | None = Field(None, gt=0, description="Lines of one import.")
    date_from: date | None = None
    date_to: date | None = None
    search: str | None = Field(None, max_length=100, description="Narration or reference.")
    page: int = Field(1, ge=1)
    page_size: int = Field(100, ge=1, le=500)


class StatementLinePage(ApiModel):
    items: list[StatementLineOut]
    total: int
    page: int
    page_size: int
    total_debit: Decimal = Field(description="Of every line that matches, not just this page.")
    total_credit: Decimal
