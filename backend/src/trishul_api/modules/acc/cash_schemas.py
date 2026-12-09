from datetime import date
from decimal import Decimal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, UtcDateTime
from trishul_api.db.models import CashReconciliationStatus

#: Notes and coins a count may list, in rupees.
DENOMINATIONS = (500, 200, 100, 50, 20, 10, 5, 2, 1)


class Denomination(InputModel):
    value: int = Field(description="Note or coin value in rupees: 500, 200, 100, 50, 20, 10, 5, 2 or 1.")
    count: int = Field(ge=0, le=100_000)


class CashCountCreate(InputModel):
    branch_id: int = Field(gt=0)
    recon_date: date
    counted_amount: Decimal = Field(ge=0, max_digits=18, decimal_places=2)
    denominations: list[Denomination] | None = Field(
        None, max_length=len(DENOMINATIONS), description="Optional note-by-note count; must add up to the amount."
    )
    reason: str | None = Field(None, max_length=300, description="Required when the count differs from the books.")


class CashRecount(InputModel):
    counted_amount: Decimal = Field(ge=0, max_digits=18, decimal_places=2)
    denominations: list[Denomination] | None = Field(None, max_length=len(DENOMINATIONS))
    reason: str | None = Field(None, max_length=300)


class CashDecision(InputModel):
    note: str | None = Field(None, max_length=300, description="Required to escalate.")


class CashCountQuery(ApiModel):
    company_id: int = Field(gt=0)
    branch_id: int | None = Field(None, gt=0)
    status: CashReconciliationStatus | None = None
    date_from: date | None = None
    date_to: date | None = None
    page: int = Field(1, ge=1)
    page_size: int = Field(50, ge=1, le=200)


class CashDayQuery(ApiModel):
    branch_id: int = Field(gt=0)
    recon_date: date


class CashCollector(ApiModel):
    employee_id: int | None = Field(description="Null: received at the branch with no collector recorded.")
    name: str
    receipts: int
    amount: Decimal


class CashDay(ApiModel):
    """What the books say for a branch's cash on a day, before or after it is counted."""

    branch_id: int
    branch_name: str
    company_id: int
    recon_date: date
    cash_account_id: int
    cash_account_name: str
    opening_amount: Decimal
    cash_in_amount: Decimal
    cash_out_amount: Decimal
    deposited_amount: Decimal = Field(description="Part of cash out: transfers (contra) to a bank or another account.")
    expected_amount: Decimal
    collectors: list[CashCollector] = Field(description="The day's cash receipts by who collected them.")
    count_id: int | None = Field(description="This day's count, if already entered.")


class CashCountItem(ApiModel):
    id: int
    branch_id: int
    branch_name: str
    recon_date: date
    expected_amount: Decimal
    counted_amount: Decimal
    difference_amount: Decimal
    status: CashReconciliationStatus
    counted_by: str | None
    approved_by: str | None


class CashCountDetail(CashCountItem):
    company_id: int
    cash_account_id: int | None
    cash_account_name: str | None
    opening_amount: Decimal | None
    cash_in_amount: Decimal | None
    cash_out_amount: Decimal | None
    deposited_amount: Decimal
    denominations: list[Denomination] | None
    reason: str | None
    decision_note: str | None
    approved_at: UtcDateTime | None
    journal_id: int | None
    journal_no: str | None
    counted_by_user_id: int | None
    collectors: list[CashCollector]
