import datetime as dt
from decimal import Decimal

from pydantic import Field, model_validator

from trishul_api.common.schemas import ApiModel, InputModel, RowVersion, UtcDateTime


class PeriodQuery(ApiModel):
    from_date: dt.date | None = Field(None, description="Default: the first of this month.")
    to_date: dt.date | None = Field(None, description="Default: today.")
    branch_id: int | None = None
    principal_id: int | None = None
    employee_id: int | None = Field(None, description="Team viewers only; everyone else sees their own.")


class MonthQuery(ApiModel):
    month: dt.date | None = Field(None, description="Any day of the month; default this month.")
    employee_id: int | None = None
    principal_id: int | None = None


# ---------------------------------------------------------------- funnel


class FunnelStep(ApiModel):
    label: str
    count: int


class SourceRow(ApiModel):
    source_name: str
    leads: int
    converted: int
    won: int
    lost: int


class FunnelReport(ApiModel):
    from_date: dt.date
    to_date: dt.date
    steps: list[FunnelStep]
    lead_to_deal_pct: Decimal | None
    deal_to_won_pct: Decimal | None
    by_source: list[SourceRow]


# ---------------------------------------------------------------- pipeline


class PipelineStageRow(ApiModel):
    sequence: int
    stage_name: str
    deals: int
    value: Decimal
    weighted_value: Decimal = Field(description="Value times the chance of winning; deals without a chance count 0.")
    average_days: Decimal | None
    late: int


class PipelineTrendPoint(ApiModel):
    snapshot_date: dt.date
    deals: int
    value: Decimal
    weighted_value: Decimal


class PipelineReport(ApiModel):
    total_deals: int
    total_value: Decimal
    total_weighted: Decimal
    late_deals: int
    on_hold: int
    stages: list[PipelineStageRow]
    trend: list[PipelineTrendPoint]


# ---------------------------------------------------------------- win / loss


class ReasonRow(ApiModel):
    name: str
    deals: int
    value: Decimal


class WinLossReport(ApiModel):
    from_date: dt.date
    to_date: dt.date
    won_deals: int
    won_value: Decimal
    lost_deals: int
    lost_value: Decimal
    win_rate_pct: Decimal | None
    average_days_to_win: Decimal | None
    lost_reasons: list[ReasonRow]
    lost_to: list[ReasonRow]


# ---------------------------------------------------------------- targets


class TargetIn(InputModel):
    employee_id: int
    principal_id: int
    branch_id: int | None = Field(None, description="Default: the salesperson's branch.")
    period_month: dt.date = Field(description="Any day of the month.")
    machine_model_id: int | None = Field(None, description="Empty: all models.")
    target_units: int | None = Field(None, ge=0, le=9999)
    target_value: Decimal | None = Field(None, ge=0, max_digits=18, decimal_places=2)

    @model_validator(mode="after")
    def _something_to_aim_for(self) -> "TargetIn":
        if self.target_units is None and self.target_value is None:
            raise ValueError("Set the target units, the target value or both.")
        return self


class TargetOut(ApiModel):
    id: int
    employee_id: int
    employee_name: str
    principal_id: int
    principal_name: str
    machine_model_id: int | None
    machine_model_name: str | None
    period_month: dt.date
    target_units: int | None
    target_value: Decimal | None
    actual_units: int
    actual_value: Decimal
    units_pct: Decimal | None
    value_pct: Decimal | None
    row_version: RowVersion


# ---------------------------------------------------------------- activities


class ActivityRow(ApiModel):
    employee_id: int
    employee_name: str
    calls: int
    visits: int
    demos: int
    meetings: int
    messages: int
    completed: int
    still_planned: int
    follow_ups_overdue: int
    leads_captured: int
    deals_created: int
    deals_won: int


# ---------------------------------------------------------------- tracking


class VisitCheckRow(ApiModel):
    activity_id: int
    employee_id: int
    employee_name: str
    activity_type: str
    subject: str
    planned_at: UtcDateTime | None
    started_at: UtcDateTime | None
    ended_at: UtcDateTime | None
    checked_in_at: UtcDateTime | None
    distance_from_target_m: int | None
    is_within_geofence: bool | None
    is_mock_location: bool
    flags: list[str] = Field(
        description="noCheckIn, outsideGeofence, mockLocation, late, missed, noTarget: for the manager to look at."
    )


class VisitCheckReport(ApiModel):
    rows: list[VisitCheckRow]
    visits: int
    verified: int
    flagged: int


class TravelRow(ApiModel):
    employee_id: int
    employee_name: str
    trips: int
    distance_km: Decimal
    minutes: int


class TeamTodayRow(ApiModel):
    employee_id: int
    employee_name: str
    state: str = Field(description="On a trip, At the customer, Idle or Not started.")
    planned_today: int
    done_today: int
    last_seen_at: UtcDateTime | None
    last_latitude: Decimal | None
    last_longitude: Decimal | None
    battery_pct: Decimal | None


# ---------------------------------------------------------------- dashboard


class Tile(ApiModel):
    label: str
    value: str
    detail: str | None = None
    tone: str = Field("neutral", description="neutral, good or bad: how to colour it.")


class Overview(ApiModel):
    month: dt.date
    tiles: list[Tile]
