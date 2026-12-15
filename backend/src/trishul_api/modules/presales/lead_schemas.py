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
    lead_month: dt.date | None = Field(None, description="Only leads that came in during this month (any day of it).")
    expected_month: dt.date | None = Field(None, description="Only leads expected to buy in this month (any day).")


class LeadCreate(InputModel):
    branch_id: int | None = Field(None, description="Default: the branch the user works in.")
    principal_id: int | None = Field(None, description="Brand; needed before the lead can be qualified.")
    lead_source_id: int
    campaign_id: int | None = None
    customer_id: int | None = Field(
        None, description="The existing customer this enquiry is from. A repeat enquiry is not a duplicate."
    )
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
    expected_purchase_note: str | None = Field(
        None, max_length=60, description="The month as the customer put it, e.g. OCT/NOV or after Durga Puja."
    )
    lead_date: dt.date | None = Field(
        None, description="The day the enquiry came in. Default: today when capturing, unchanged when editing."
    )
    location_text: str | None = Field(None, max_length=200, description="Town or area, as written by the client.")
    requirement_note: str | None = Field(None, max_length=300, description="What the prospect asked for, in words.")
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
    customer_id: int | None = None
    customer_name: str | None = Field(None, description="Set when the enquiry is from an existing customer.")
    phone: str
    status: LeadStatus
    source_name: str
    branch_name: str
    assigned_to_name: str | None
    interested_model_name: str | None
    expected_purchase_month: dt.date | None
    expected_purchase_note: str | None
    lead_date: dt.date | None
    location_text: str | None
    requirement_note: str | None
    next_follow_up_at: UtcDateTime | None
    feedback_count: int = 0
    last_feedback_date: dt.date | None = None
    last_feedback_text: str | None = None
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
    customer_id: int | None
    customer_name: str | None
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
    expected_purchase_note: str | None
    lead_date: dt.date | None
    location_text: str | None
    requirement_note: str | None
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
    feedback: list["LeadFeedbackItem"] = Field(default_factory=list)
    row_version: RowVersion


class LeadFeedbackIn(InputModel):
    feedback_date: dt.date | None = Field(None, description="Default: today. Can't be in the future.")
    feedback_text: str = Field(min_length=1, max_length=500)


class LeadFeedbackItem(ApiModel):
    id: int
    sequence_no: int
    feedback_date: dt.date
    feedback_text: str
    created_by: str | None
    created_at: UtcDateTime
    row_version: RowVersion


class LeadCustomerOption(ApiModel):
    id: int
    code: str
    name: str
    phone: str
    email: str | None
    customer_type: str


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
