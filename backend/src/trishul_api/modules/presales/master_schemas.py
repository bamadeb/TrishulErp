import datetime as dt
from decimal import Decimal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, RowVersion
from trishul_api.db.models.generated.pre import CampaignCampaignType, LeadSourceSourceType


class LeadSourceIn(InputModel):
    code: str = Field(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9_]+$")
    name: str = Field(min_length=1, max_length=80)
    source_type: LeadSourceSourceType
    is_active: bool = True


class LeadSourceOut(ApiModel):
    id: int
    code: str
    name: str
    source_type: LeadSourceSourceType
    is_active: bool
    row_version: RowVersion


class CampaignIn(InputModel):
    name: str = Field(min_length=1, max_length=120)
    campaign_type: CampaignCampaignType
    branch_id: int | None = None
    start_date: dt.date | None = None
    end_date: dt.date | None = None
    budget: Decimal | None = Field(None, ge=0, max_digits=18, decimal_places=2)
    notes: str | None = Field(None, max_length=500)
    is_active: bool = True


class CampaignOut(ApiModel):
    id: int
    name: str
    campaign_type: CampaignCampaignType
    branch_id: int | None
    start_date: dt.date | None
    end_date: dt.date | None
    budget: Decimal | None
    notes: str | None
    is_active: bool
    row_version: RowVersion


class CompetitorIn(InputModel):
    name: str = Field(min_length=1, max_length=80)
    notes: str | None = Field(None, max_length=300)
    is_active: bool = True


class CompetitorOut(ApiModel):
    id: int
    name: str
    notes: str | None
    is_active: bool
    row_version: RowVersion


class PresalesOption(ApiModel):
    id: int
    name: str


class SourceOption(PresalesOption):
    source_type: str


class ModelOption(PresalesOption):
    principal_id: int | None


class LookupOption(ApiModel):
    id: int
    code: str
    label: str


class PresalesFormOptions(ApiModel):
    sources: list[SourceOption]
    campaigns: list[PresalesOption]
    competitors: list[PresalesOption]
    branches: list[PresalesOption]
    brands: list[PresalesOption]
    models: list[ModelOption]
    districts: list[PresalesOption]
    employees: list[PresalesOption]
    owners: list[PresalesOption]
    regions: list[PresalesOption]
    stages: list[PresalesOption]
    lost_reasons: list[LookupOption]
    applications: list[LookupOption]
    outcomes: list[LookupOption]
