import datetime as dt
from decimal import Decimal
from typing import Literal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, RowVersion

OpportunityStatus = Literal["Open", "On hold", "Won", "Lost"]
Band = Literal["Excellent", "Good", "Average", "Needs improvement"]
RuleGroup = Literal["ACTIVITY", "QUALITY", "RESULTS"]


class SalesPerformanceQuery(ApiModel):
    from_date: dt.date | None = Field(None, description="Default: the first of this month.")
    to_date: dt.date | None = Field(None, description="Default: today.")
    team_id: int | None = Field(None, description="A sales team: the department the salespeople belong to.")
    manager_id: int | None = Field(None, description="A sales manager: the people reporting to them.")
    employee_id: int | None = Field(None, description="Team viewers only; everyone else sees their own.")
    lead_source_id: int | None = None
    opportunity_status: OpportunityStatus | None = Field(None, description="Narrows the deals (the results) only.")


class PerformanceRuleOut(ApiModel):
    id: int
    group: RuleGroup
    code: str
    name: str
    description: str | None
    unit: str = Field(description="count (a month), pct or stars.")
    weight: Decimal = Field(description="Points the measure is worth; the active measures should total 100.")
    target_value: Decimal = Field(description="The value that earns all the points; less earns a share of them.")
    is_active: bool
    row_version: RowVersion


class PerformanceRuleIn(InputModel):
    weight: Decimal = Field(ge=0, le=100, max_digits=5, decimal_places=2, description="Points the measure is worth.")
    target_value: Decimal = Field(gt=0, le=1_000_000, max_digits=12, decimal_places=2)
    is_active: bool = True


class MetricScore(ApiModel):
    code: str
    name: str
    group: RuleGroup
    unit: str
    value: Decimal | None = Field(description="Empty when the records say too little yet (left out).")
    target_value: Decimal
    weight: Decimal = Field(description="Points the measure is worth, out of 100.")
    points: Decimal | None = Field(description="Weight x achievement; empty when the measure is left out.")
    achievement_pct: Decimal | None = Field(description="Actual as a share of the target, at most 100.")
    note: str | None = Field(description="Why a measure is left out.")


class GroupScore(ApiModel):
    group: RuleGroup
    name: str
    points: Decimal
    out_of: Decimal


class PerformanceScore(ApiModel):
    score: Decimal | None = Field(description="0 to 100, or empty when there is nothing to rate.")
    band: Band | None = Field(description="Excellent 85+, Good 70+, Average 50+, else Needs improvement.")
    label: str
    scaled: bool = Field(description="True when some measures are left out and the score is scaled over the others.")
    groups: list[GroupScore]
    metrics: list[MetricScore]


class LeadFigures(ApiModel):
    leads_generated: int
    leads_qualified: int
    leads_converted: int
    activities: int
    activities_completed: int
    calls: int
    meetings: int
    emails: int
    other_interactions: int
    average_lead_rating: Decimal | None


class DealFigures(ApiModel):
    opportunities_created: int
    in_progress: int
    under_negotiation: int
    won: int
    lost: int
    potential_value: Decimal
    pipeline_value: Decimal
    won_value: Decimal
    lost_value: Decimal
    conversion_pct: Decimal | None = Field(description="Deals won out of all the deals in view.")
    win_rate_pct: Decimal | None = Field(description="Deals won out of the deals closed.")
    average_deal_rating: Decimal | None


class MemberMix(ApiModel):
    excellent: int
    good: int
    average: int
    needs_improvement: int
    unrated: int


class PerformanceCard(ApiModel):
    kind: Literal["Person", "Team", "Manager", "All"]
    id: int
    name: str
    parent: str | None = Field(description="A person's team and manager.")
    people: int
    performance: PerformanceScore
    lead_figures: LeadFigures
    deal_figures: DealFigures
    members: MemberMix | None = Field(description="How the people of a team or manager are rated.")


class SalesPerformanceOption(ApiModel):
    id: int
    name: str


class SalesPerformanceOptions(ApiModel):
    teams: list[SalesPerformanceOption]
    managers: list[SalesPerformanceOption]
    people: list[SalesPerformanceOption]


class SalesPerformanceDashboard(ApiModel):
    from_date: dt.date
    to_date: dt.date
    months: Decimal
    everyone: PerformanceCard
    people: list[PerformanceCard]
    teams: list[PerformanceCard]
    managers: list[PerformanceCard]
    options: SalesPerformanceOptions
