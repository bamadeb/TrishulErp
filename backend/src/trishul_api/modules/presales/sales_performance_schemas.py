import datetime as dt
from decimal import Decimal
from typing import Literal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, RowVersion

OpportunityStatus = Literal["Open", "On hold", "Won", "Lost"]
Indicator = Literal["Green", "Yellow", "Red"]
RuleSection = Literal["LEAD", "DEAL", "OVERALL"]


class SalesPerformanceQuery(ApiModel):
    from_date: dt.date | None = Field(None, description="Default: the first of this month.")
    to_date: dt.date | None = Field(None, description="Default: today.")
    team_id: int | None = Field(None, description="A sales team: the department the salespeople belong to.")
    manager_id: int | None = Field(None, description="A sales manager: the people reporting to them.")
    employee_id: int | None = Field(None, description="Team viewers only; everyone else sees their own.")
    lead_source_id: int | None = None
    opportunity_status: OpportunityStatus | None = Field(None, description="Narrows the deal section only.")


class PerformanceRuleOut(ApiModel):
    id: int
    section: RuleSection
    code: str
    name: str
    description: str | None
    unit: str = Field(description="count, pct, stars or weight.")
    weight: Decimal
    floor_value: Decimal | None = Field(description="The value that scores 1 star (or worse).")
    target_value: Decimal | None = Field(description="The value that scores 5 stars (or better).")
    is_active: bool
    row_version: RowVersion


class PerformanceRuleIn(InputModel):
    weight: Decimal = Field(ge=0, le=100, max_digits=5, decimal_places=2, description="Relative within its section.")
    floor_value: Decimal | None = Field(None, ge=0, le=1_000_000, max_digits=12, decimal_places=2)
    target_value: Decimal | None = Field(None, ge=0, le=1_000_000, max_digits=12, decimal_places=2)
    is_active: bool = True


class MetricScore(ApiModel):
    code: str
    name: str
    unit: str
    value: Decimal | None = Field(description="Empty when the records say nothing yet (the measure is then left out).")
    score: Decimal | None = Field(description="1 to 5, worked out from the rule.")
    weight: Decimal
    floor_value: Decimal
    target_value: Decimal


class SectionScore(ApiModel):
    score: Decimal | None
    rating: int | None = Field(description="1 to 5, or empty when there is nothing to rate.")
    indicator: Indicator | None = Field(description="Green 4-5, Yellow 3, Red 1-2.")
    label: str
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
    green: int
    yellow: int
    red: int
    unrated: int


class PerformanceCard(ApiModel):
    kind: Literal["Person", "Team", "Manager", "All"]
    id: int
    name: str
    parent: str | None = Field(description="A person's team and manager.")
    people: int
    lead: SectionScore
    lead_figures: LeadFigures
    deal: SectionScore
    deal_figures: DealFigures
    overall: SectionScore
    members: MemberMix | None = Field(description="How the people of a team or manager rate overall.")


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
