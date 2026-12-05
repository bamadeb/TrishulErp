import datetime as dt
from decimal import Decimal
from typing import Literal

from pydantic import Field

from trishul_api.common.schemas import ApiModel

ResultFilter = Literal["Won", "Lost", "Pending"]
DrillKind = Literal["tasks", "leads", "opportunities", "quotations", "orders"]


class PerformanceQuery(ApiModel):
    from_date: dt.date | None = Field(None, description="Default: the first of this month.")
    to_date: dt.date | None = Field(None, description="Default: today.")
    branch_id: int | None = None
    region_id: int | None = None
    employee_id: int | None = Field(None, description="Team viewers only; everyone else sees their own.")
    lead_source_id: int | None = None
    activity_type: str | None = None
    task_type_id: int | None = None
    lead_stars: int | None = Field(None, ge=1, le=5)
    opportunity_stars: int | None = Field(None, ge=1, le=5)
    stage_id: int | None = None
    result: ResultFilter | None = None


class DrillQuery(PerformanceQuery):
    kind: DrillKind
    status: str | None = Field(
        None,
        description="Only records in this status: for tasks Completed, Pending, In Progress, Overdue or Open "
        "(pending and in progress); for leads Qualified also covers converted ones.",
    )
    page_size: int = Field(200, ge=1, le=500)


class PerformanceRow(ApiModel):
    employee_id: int
    employee_name: str
    # Sales input: the effort
    tasks_created: int
    tasks_completed: int
    tasks_pending: int
    tasks_overdue: int
    task_completion_pct: Decimal | None = Field(description="Tasks completed out of the tasks created.")
    lead_generation_tasks: int
    opportunity_development_tasks: int
    calls: int
    meetings: int
    follow_ups: int
    # Sales output: the results
    leads_generated: int
    leads_qualified: int
    opportunities_generated: int
    opportunities_progressed: int
    quotations_submitted: int
    orders_won: int
    opportunities_lost: int
    estimated_value: Decimal
    actual_sales_value: Decimal
    # Quality
    average_lead_rating: Decimal | None
    average_opportunity_rating: Decimal | None
    activity_rating: int | None
    # How the effort turns into results
    tasks_per_opportunity: Decimal | None
    lead_to_opportunity_pct: Decimal | None
    opportunity_to_order_pct: Decimal | None
    weakest_stage: str | None


class Insight(ApiModel):
    kind: Literal[
        "Best lead quality", "Best opportunity quality", "Needs improvement", "Effort without results", "Note"
    ]
    text: str
    employee_id: int | None = None


class PerformanceDashboard(ApiModel):
    from_date: dt.date
    to_date: dt.date
    rows: list[PerformanceRow]
    team: PerformanceRow
    insights: list[Insight]


class StarRow(ApiModel):
    stars: str = Field(description="1 to 5, or Unrated.")
    leads: int
    qualified: int
    converted: int
    won: int
    converted_pct: Decimal | None
    won_pct: Decimal | None


class DealStarRow(ApiModel):
    stars: str
    deals: int
    open: int
    won: int
    lost: int
    win_rate_pct: Decimal | None
    won_value: Decimal


class YieldRow(ApiModel):
    name: str
    category: str | None
    tasks: int
    completed: int
    leads_touched: int
    leads_qualified: int
    leads_converted: int
    yield_pct: Decimal | None


class RatingAnalysis(ApiModel):
    from_date: dt.date
    to_date: dt.date
    leads_by_rating: list[StarRow]
    deals_by_rating: list[DealStarRow]
    task_yield: list[YieldRow]
    activity_yield: list[YieldRow]
    high_rated_win_rate_pct: Decimal | None
    low_rated_win_rate_pct: Decimal | None
    answer: str


class DrillRow(ApiModel):
    id: int
    reference: str
    title: str
    subtitle: str | None
    status: str
    stars: int | None
    value: Decimal | None
    when: dt.datetime | None
    owner: str | None
    link: str


class DrillResult(ApiModel):
    kind: DrillKind
    total: int
    rows: list[DrillRow]
