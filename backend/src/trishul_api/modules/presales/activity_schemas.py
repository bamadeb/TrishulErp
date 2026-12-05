import datetime as dt
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import Field, model_validator

from trishul_api.common.schemas import ApiModel, InputModel, PageQuery, RowVersion, UtcDateTime
from trishul_api.db.models.generated.pre import LocationCheckCheckType, SalesActivityActivityType

TaskPriority = Literal["Low", "Normal", "High"]
TaskStatus = Literal["Pending", "In Progress", "Completed", "Overdue"]


class ActivityQuery(PageQuery):
    employee_id: int | None = Field(None, description="Team viewers only; everyone else sees their own.")
    activity_type: list[SalesActivityActivityType] = Field(default_factory=list)
    lead_id: int | None = None
    customer_id: int | None = None
    opportunity_id: int | None = None
    from_date: dt.date | None = None
    to_date: dt.date | None = None
    open_only: bool = False
    status: list[TaskStatus] = Field(default_factory=list)
    category_id: int | None = None
    task_type_id: int | None = None
    priority: TaskPriority | None = None


class FollowUpQuery(PageQuery):
    up_to: dt.date | None = Field(None, description="Default today.")
    employee_id: int | None = None


class ActivityCreate(InputModel):
    activity_type: SalesActivityActivityType
    lead_id: int | None = None
    opportunity_id: int | None = None
    customer_id: int | None = None
    employee_id: int | None = Field(None, description="Default: the signed-in salesperson.")
    planned_at: dt.datetime | None = None
    notes: str | None = Field(None, max_length=1000)
    next_follow_up_at: dt.datetime | None = None
    client_uuid: UUID | None = Field(
        None, description="Set by the mobile app; sending it again returns the same activity."
    )
    task_type_id: int | None = Field(None, description="What kind of task this is (Pre-sales lists > Task types).")
    priority: TaskPriority = "Normal"
    title: str | None = Field(None, max_length=200, description="A short name, for work that is not a call or visit.")

    @model_validator(mode="after")
    def _has_subject(self) -> "ActivityCreate":
        internal = self.task_type_id is not None or self.title
        if self.lead_id is None and self.opportunity_id is None and self.customer_id is None and not internal:
            raise ValueError("Link the activity to a lead, an opportunity or a customer, or say what the task is.")
        return self


class ActivityUpdate(InputModel):
    activity_type: SalesActivityActivityType
    planned_at: dt.datetime | None = None
    notes: str | None = Field(None, max_length=1000)
    next_follow_up_at: dt.datetime | None = None
    task_type_id: int | None = None
    priority: TaskPriority = "Normal"
    title: str | None = Field(None, max_length=200)


class ActivityComplete(InputModel):
    outcome_lookup_id: int | None = None
    notes: str | None = Field(None, max_length=1000)
    next_follow_up_at: dt.datetime | None = None


class CheckIn(InputModel):
    latitude: Decimal = Field(ge=-90, le=90)
    longitude: Decimal = Field(ge=-180, le=180)
    accuracy_m: Decimal | None = Field(None, ge=0, le=99999)
    is_mock_location: bool = Field(
        False, description="The phone reports a mock (fake) location: flagged, never blocked."
    )
    captured_at: dt.datetime | None = Field(None, description="When the phone took the fix; default now.")
    photo_attachment_id: int | None = None


class ActivityListItem(ApiModel):
    id: int
    employee_id: int
    employee_name: str
    activity_type: SalesActivityActivityType
    lead_id: int | None
    lead_name: str | None
    customer_id: int | None
    customer_name: str | None
    opportunity_id: int | None
    planned_at: UtcDateTime | None
    started_at: UtcDateTime | None
    ended_at: UtcDateTime | None
    outcome: str | None
    notes: str | None
    next_follow_up_at: UtcDateTime | None
    title: str | None
    priority: TaskPriority
    status: TaskStatus
    task_type_id: int | None
    task_type_name: str | None
    category_id: int | None
    category_name: str | None
    row_version: RowVersion


class LocationCheckOut(ApiModel):
    id: int
    check_type: LocationCheckCheckType
    captured_at: UtcDateTime
    latitude: Decimal
    longitude: Decimal
    accuracy_m: Decimal | None
    distance_from_target_m: int | None
    is_within_geofence: bool | None
    is_mock_location: bool


class CheckResult(ApiModel):
    check: LocationCheckOut
    flags: list[str] = Field(
        description="mockLocation, outsideGeofence, noTarget: for the manager's attention; never blocks."
    )
    activity: ActivityListItem
