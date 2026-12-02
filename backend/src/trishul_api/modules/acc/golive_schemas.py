from datetime import date
from typing import Literal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel

CheckStatus = Literal["ok", "warning", "missing"]


class ReadinessQuery(ApiModel):
    start_date: date | None = Field(None, description="The start date being considered (default: today).")


class ReadinessCheck(ApiModel):
    code: str
    label: str
    status: CheckStatus = Field(description="missing blocks going live; warning does not.")
    detail: str
    fix_route: str | None = Field(description="Web screen where it is set up.")


class AccountingStatus(ApiModel):
    company_id: int
    company_code: str
    accounting_start_date: date | None = Field(description="Posting from this date; empty = not switched on.")
    journal_count: int = Field(description="Journals posted so far; once there are any, the date is fixed.")
    start_date_checked: date
    checks: list[ReadinessCheck]
    can_start: bool = Field(description="No check is missing.")


class AccountingStart(InputModel):
    start_date: date = Field(description="Documents dated on or after this post to the ledger; today or later.")
