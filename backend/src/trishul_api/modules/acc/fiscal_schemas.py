from datetime import date

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, UtcDateTime


class AccCompany(ApiModel):
    """A company the user may do accounting for."""

    id: int
    code: str
    legal_name: str
    trade_name: str | None
    pan: str | None
    state_id: int | None = Field(description="Registered office state (Organization Management).")
    fiscal_year_start_month: int = Field(description="1-12; 4 = April.")
    accounting_start_date: date | None = Field(
        description="Documents dated on or after this post to the ledger; empty = not posting yet."
    )


class FiscalYearQuery(ApiModel):
    company_id: int | None = Field(None, gt=0, description="Empty = every company the user may see.")


class FiscalYearListItem(ApiModel):
    id: int
    company_id: int
    company_code: str
    code: str = Field(description="e.g. FY2026-27")
    start_date: date
    end_date: date
    is_closed: bool
    locked_months: int = Field(description="Months locked against back-dated postings.")
    month_count: int


class AccountingPeriodOut(ApiModel):
    id: int
    period_month: date = Field(description="First day of the month.")
    is_locked: bool
    locked_by: str | None = Field(description="Who locked it (name, or username).")
    locked_at: UtcDateTime | None


class FiscalYearDetail(FiscalYearListItem):
    periods: list[AccountingPeriodOut]


class FiscalYearCreate(InputModel):
    company_id: int = Field(gt=0)
    start_year: int = Field(
        ge=2000,
        le=2100,
        description="Calendar year the financial year starts in: 2026 = FY2026-27 (from the company's start month).",
    )
