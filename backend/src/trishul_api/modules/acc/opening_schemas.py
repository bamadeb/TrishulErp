from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, UtcDateTime

OpeningPartyType = Literal["Customer", "Supplier"]
OpeningStatus = Literal["Draft", "Posted"]
AMOUNT = Field(Decimal(0), ge=0, max_digits=18, decimal_places=2)


class OpeningLedgerIn(InputModel):
    gl_account_id: int = Field(gt=0)
    debit: Decimal = AMOUNT
    credit: Decimal = AMOUNT
    remarks: str | None = Field(None, max_length=200)


class OpeningLedgersSave(InputModel):
    lines: list[OpeningLedgerIn] = Field(max_length=2000, description="Replaces every ledger balance of the company.")


class OpeningBillIn(InputModel):
    party_type: OpeningPartyType
    party_id: int = Field(gt=0, description="The customer or supplier.")
    branch_id: int | None = Field(None, gt=0)
    bill_no: str = Field(min_length=1, max_length=40, description="The old system's bill number.")
    bill_date: date
    due_date: date | None = None
    amount: Decimal = Field(
        max_digits=18,
        decimal_places=2,
        description="Still owed: customer bill = owed to us, supplier bill = owed by us. Negative = an advance.",
    )
    remarks: str | None = Field(None, max_length=200)


class OpeningBillsSave(InputModel):
    bills: list[OpeningBillIn] = Field(max_length=5000, description="Replaces every old bill of the company.")


class OpeningPost(InputModel):
    difference_to_ledger: bool = Field(
        False, description="Put any difference to Opening Balance Difference instead of refusing."
    )


class OpeningUndo(InputModel):
    reason: str = Field(min_length=3, max_length=300)


class OpeningLedgerRow(ApiModel):
    id: int
    gl_account_id: int
    account_code: str
    account_name: str
    class_type: str
    debit: Decimal
    credit: Decimal
    remarks: str | None


class OpeningBillRow(ApiModel):
    id: int
    party_type: OpeningPartyType
    party_id: int
    party_code: str | None
    party_name: str
    branch_id: int | None
    branch_name: str | None
    bill_no: str
    bill_date: date | None
    due_date: date | None
    amount: Decimal
    settled: Decimal = Field(description="Set against receipts / payments since go-live.")
    remarks: str | None


class OpeningAutoRow(ApiModel):
    """A figure the screen does not take as typed: Trishul documents before the start date, or stock."""

    kind: Literal["Customer", "Supplier", "Stock"]
    party_id: int | None
    name: str
    gl_account_id: int
    account_code: str
    amount: Decimal = Field(description="Customer / stock: debit; supplier: credit (negative = the other side).")
    detail: str


class OpeningTotals(ApiModel):
    ledgers_debit: Decimal
    ledgers_credit: Decimal
    debtors: Decimal = Field(description="Customer bills + Trishul customer balances before the start date.")
    creditors: Decimal = Field(description="Supplier bills + Trishul supplier balances before the start date.")
    stock: Decimal
    debit: Decimal
    credit: Decimal
    difference: Decimal = Field(description="Debit - credit; must be 0 to post (or go to Opening Balance Difference).")


class OpeningOptionLedger(ApiModel):
    id: int
    account_code: str
    account_name: str
    class_type: str
    account_type: str


class OpeningOptionBranch(ApiModel):
    id: int
    code: str
    name: str


class OpeningSummary(ApiModel):
    company_id: int
    start_date: date | None = Field(description="The accounting start date: the opening journal is dated this day.")
    status: OpeningStatus
    journal_id: int | None
    journal_no: str | None
    posted_at: UtcDateTime | None
    can_edit: bool = Field(description="Draft, and the user may change the set-up.")
    ledgers: list[OpeningLedgerRow]
    bills: list[OpeningBillRow]
    automatic: list[OpeningAutoRow]
    totals: OpeningTotals
    warnings: list[str]
    ledger_options: list[OpeningOptionLedger] = Field(description="Ledgers that take a typed balance.")
    branches: list[OpeningOptionBranch]


class OpeningFileError(ApiModel):
    row: int
    message: str


class OpeningLedgerFileRow(ApiModel):
    gl_account_id: int
    account_code: str
    account_name: str
    debit: Decimal
    credit: Decimal
    remarks: str | None


class OpeningBillFileRow(ApiModel):
    party_type: OpeningPartyType
    party_id: int
    party_code: str | None
    party_name: str
    branch_id: int | None
    bill_no: str
    bill_date: date
    due_date: date | None
    amount: Decimal
    remarks: str | None


class OpeningFile(ApiModel):
    """What a file holds, checked but not saved: the screen shows it and saves it with the save call."""

    ledgers: list[OpeningLedgerFileRow]
    bills: list[OpeningBillFileRow]
    errors: list[OpeningFileError]
