from decimal import Decimal
from typing import Literal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, RowVersion, UtcDateTime

RatedSubject = Literal["Lead", "Opportunity"]
CriterionSubject = Literal["Lead", "Opportunity", "Activity"]


class CriterionIn(InputModel):
    name: str = Field(min_length=1, max_length=80)
    description: str | None = Field(None, max_length=300)
    weight: Decimal = Field(
        ge=0, le=100, max_digits=5, decimal_places=2, description="Relative: the weights need not add to 100."
    )
    sort_order: int = Field(0, ge=0, le=999)
    is_active: bool = True


class CriterionCreate(CriterionIn):
    subject: Literal["Lead", "Opportunity"] = Field(description="Only criteria assessed by hand can be added.")
    code: str = Field(min_length=1, max_length=30, pattern=r"^[A-Za-z0-9_]+$")


class CriterionOut(ApiModel):
    id: int
    subject: CriterionSubject
    code: str
    name: str
    description: str | None
    weight: Decimal
    sort_order: int
    is_active: bool
    worked_out_from_data: bool = Field(
        description="The system works this score out from the records unless someone assesses it."
    )
    row_version: RowVersion


class AnswerIn(InputModel):
    criterion_id: int
    score: int | None = Field(None, ge=1, le=5, description="1 (very low) to 5 (very high); empty clears the answer.")
    remarks: str | None = Field(None, max_length=300)


class AssessmentIn(InputModel):
    answers: list[AnswerIn] = Field(min_length=1, max_length=50)


class OverrideIn(InputModel):
    stars: int = Field(ge=1, le=5)
    reason: str = Field(min_length=3, max_length=300)


class CriterionScore(ApiModel):
    criterion_id: int
    code: str
    name: str
    description: str | None
    weight: Decimal
    data_score: int | None = Field(description="What the records say (empty: they say nothing).")
    manual_score: int | None
    manual_remarks: str | None
    used_score: int | None
    used_from: Literal["Manual", "Data", "None"]


class RatingHistoryItem(ApiModel):
    source: str
    old_stars: int | None
    new_stars: int | None
    new_score: Decimal | None
    reason: str | None
    changed_by: str | None
    changed_at: UtcDateTime


class RatingDetail(ApiModel):
    subject: RatedSubject
    entity_id: int
    stars: int | None
    source: Literal["Calculated", "Manual", "Unrated"]
    calculated_stars: int | None
    calculated_score: Decimal | None
    criteria_used: int
    criteria_total: int
    manual_stars: int | None
    manual_reason: str | None
    manual_at: UtcDateTime | None
    calculated_at: UtcDateTime | None
    criteria: list[CriterionScore]
    history: list[RatingHistoryItem]


class PerformanceItem(ApiModel):
    employee_id: int
    period_month: str
    stars: int | None
    score: Decimal | None
    criteria: list[CriterionScore]
