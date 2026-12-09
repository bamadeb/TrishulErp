import datetime as dt
from decimal import Decimal
from uuid import UUID

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, PageQuery, RowVersion, UtcDateTime
from trishul_api.db.models.generated.pre import LeadStatus

PHONE_PATTERN = r"^\+?[0-9]{8,14}$"


class LeadQuery(PageQuery):
    status: list[LeadStatus] = Field(default_factory=list)
    source_id: int | None = None
    branch_id: int | None = None
    assigned_to_employee_id: int | None = None
    unassigned: bool = False
    follow_up_due: bool = Field(False, description="Only leads with a follow-up due today or earlier.")


class LeadCreate(InputModel):
    branch_id: int | None = Field(None, description="Default: the branch the user works in.")
    principal_id: int | None = Field(None, description="Brand; needed before the lead can be qualified.")
    lead_source_id: int
    campaign_id: int | None = None
    referred_by_customer_id: int | None = None
    referred_by_employee_id: int | None = None
    prospect_name: str = Field(min_length=1, max_length=120)
    company_name: str | None = Field(None, max_length=200)
    phone: str = Field(pattern=PHONE_PATTERN)
    alternate_phone: str | None = Field(None, pattern=PHONE_PATTERN)
    email: str | None = Field(None, max_length=120, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    district_id: int | None = None
    pincode_id: int | None = None
    interested_model_id: int | None = None
    quantity: int | None = Field(None, ge=1, le=999)
    application_lookup_id: int | None = None
    expected_purchase_month: dt.date | None = None
    assigned_to_employee_id: int | None = Field(None, description="Default: the person who captured it.")
    captured_latitude: Decimal | None = Field(None, ge=-90, le=90)
    captured_longitude: Decimal | None = Field(None, ge=-180, le=180)
    client_uuid: UUID | None = Field(None, description="Set by the mobile app; sending it again returns the same lead.")
    allow_duplicate: bool = Field(False, description="Save even if an open lead has the same phone number.")
    source_activity_id: int | None = Field(
        None,
        description="The salesperson's own visit (sales activity) this lead came out of. It is linked to the new lead, "
        "so the trips made for that visit show in the lead's trip history. Only used when creating.",
    )


class LeadUpdate(LeadCreate):
    """The same fields as creating; client_uuid and allow_duplicate are ignored."""


class LeadNote(InputModel):
    note: str | None = Field(None, max_length=300)


class LeadAssign(InputModel):
    employee_id: int


class LeadLose(InputModel):
    reason_lookup_id: int
    note: str | None = Field(None, max_length=300)


class LeadQualify(InputModel):
    principal_id: int | None = Field(None, description="Brand, if not set on the lead yet.")
    note: str | None = Field(None, max_length=300)


class LeadListItem(ApiModel):
    id: int
    lead_no: str
    prospect_name: str
    company_name: str | None
    phone: str
    status: LeadStatus
    source_name: str
    branch_name: str
    assigned_to_name: str | None
    interested_model_name: str | None
    expected_purchase_month: dt.date | None
    next_follow_up_at: UtcDateTime | None
    stars: int | None
    ongoing_trip_by: str | None = Field(
        None, description="The salesperson who is on a trip for this lead now (started, not yet stopped)."
    )
    trip_count: int = Field(0, description="Trips made for the lead and its deals that the user may see.")
    trip_km: float = Field(0, description="Kilometres of those trips (adjusted, else Maps, else GPS distance).")
    last_trip_at: UtcDateTime | None = Field(None, description="When the latest of those trips started.")
    created_at: UtcDateTime
    row_version: RowVersion


class LeadHistoryItem(ApiModel):
    from_status: str | None
    to_status: str
    changed_at: UtcDateTime
    changed_by: str | None
    remarks: str | None


class LeadDetail(ApiModel):
    id: int
    lead_no: str
    branch_id: int
    branch_name: str
    principal_id: int | None
    principal_name: str | None
    lead_source_id: int
    source_name: str
    campaign_id: int | None
    campaign_name: str | None
    referred_by_customer_id: int | None
    referred_by_employee_id: int | None
    prospect_name: str
    company_name: str | None
    phone: str
    alternate_phone: str | None
    email: str | None
    district_id: int | None
    district_name: str | None
    pincode_id: int | None
    interested_model_id: int | None
    interested_model_name: str | None
    quantity: int | None
    application_lookup_id: int | None
    expected_purchase_month: dt.date | None
    assigned_to_employee_id: int | None
    assigned_to_name: str | None
    status: LeadStatus
    lost_reason_lookup_id: int | None
    lost_reason: str | None
    converted_customer_id: int | None
    captured_latitude: Decimal | None
    captured_longitude: Decimal | None
    created_at: UtcDateTime
    activity_count: int
    trip_count: int = Field(0, description="Trips made for the lead and its deals that the user may see.")
    trip_km: float = Field(0, description="Kilometres of those trips (adjusted, else Maps, else GPS distance).")
    last_trip_at: UtcDateTime | None = None
    last_trip_by: str | None = Field(None, description="The salesperson of the latest trip.")
    ongoing_trip_by: str | None = Field(None, description="The salesperson on a trip for this lead now.")
    history: list[LeadHistoryItem]
    row_version: RowVersion


class DuplicateMatch(ApiModel):
    kind: str = Field(description="Lead, Customer or Contact.")
    id: int
    name: str
    phone: str | None
    detail: str | None


class DuplicateQuery(ApiModel):
    phone: str | None = None
    gstin: str | None = None
    exclude_lead_id: int | None = None
