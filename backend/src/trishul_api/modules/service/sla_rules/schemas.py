from decimal import Decimal
from typing import Literal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, RowVersion

Priority = Literal["Critical", "High", "Normal", "Low"]


class SlaRuleQuery(ApiModel):
    status: Literal["active", "inactive", "all"] = "active"


class SlaRuleItem(ApiModel):
    """An SLA rule. A blank brand, call type or priority matches any call; the rule naming the most
    fields that fit a call wins, ties going to the oldest rule (lowest id)."""

    id: int
    principal_id: int | None
    brand_name: str | None
    call_type_lookup_id: int | None
    call_type_name: str | None
    priority: Priority | None
    resolution_hours: Decimal
    alert_before_minutes: int | None
    specificity: int = Field(description="How many of brand, call type and priority the rule names (0-3).")
    is_active: bool
    row_version: RowVersion


class SlaRuleCreate(InputModel):
    principal_id: int | None = Field(None, gt=0, description="Brand; blank = all brands.")
    call_type_lookup_id: int | None = Field(None, gt=0, description="Call type (CALL_TYPE); blank = all.")
    priority: Priority | None = Field(None, description="Blank = all priorities.")
    resolution_hours: Decimal = Field(
        gt=0, le=9999, max_digits=5, decimal_places=1, description="Close within this many hours of receipt."
    )
    alert_before_minutes: int | None = Field(
        None, ge=0, le=99999, description="'Due soon' alert this long before the due time; blank = 60."
    )


class SlaRuleUpdate(SlaRuleCreate):
    """The whole rule is sent back on a change."""


class SlaOption(ApiModel):
    id: int
    name: str


class SlaRuleFormOptions(ApiModel):
    brands: list[SlaOption]
    call_types: list[SlaOption]


class SlaRulePreviewQuery(ApiModel):
    principal_id: int | None = Field(None, gt=0)
    call_type_lookup_id: int | None = Field(None, gt=0)
    priority: Priority | None = None


class SlaRulePreview(ApiModel):
    """Which rule a call with these values would get (rule_id None: no rule fits, the call gets no due time)."""

    rule_id: int | None
    resolution_hours: Decimal | None
    warn_before_minutes: int | None
