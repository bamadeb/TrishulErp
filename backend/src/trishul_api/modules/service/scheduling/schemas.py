import datetime as dt
from typing import Annotated, Literal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, PageQuery, RowVersion, UtcDateTime
from trishul_api.db.models import PlannedServiceAction
from trishul_api.modules.service.scheduling.rules import Source, Status

StatusFilter = Literal["open", "Upcoming", "Due", "Overdue", "Call raised", "Done", "Skipped", "Cancelled", "all"]
Reason = Annotated[str, Field(min_length=3, max_length=300, description="Why. Kept in the service's history.")]


class PlannedServiceFilter(ApiModel):
    """The schedule's filters other than status and paging; the counts use the same ones."""

    search: str | None = Field(None, max_length=100, description="Serial, model, customer, ASC no or site.")
    branch_id: int | None = None
    engineer_id: int | None = Field(None, ge=0, description="0 = services without an engineer.")
    source: Source | None = None
    due_from: dt.date | None = None
    due_to: dt.date | None = None
    machine_unit_id: int | None = None
    service_contract_id: int | None = None
    service_id: int | None = Field(None, description="Only this one (an alert links to it).")


class PlannedServiceQuery(PlannedServiceFilter, PageQuery):
    """status open = Upcoming, Due, Overdue and Call raised."""

    search: str | None = Field(None, max_length=100, description="Serial, model, customer, ASC no or site.")
    status: StatusFilter = "open"


class PlannedServiceItem(ApiModel):
    id: int
    source: Source
    status: Status = Field(description="Today's status: Due from 15 days before the date, Overdue after it.")
    due_date: dt.date | None
    original_due_date: dt.date | None = Field(description="The date first planned, when a person moved it.")
    due_hmr: int | None
    service_name: str | None = Field(description="The model's service, if it is one.")
    period_no: int | None = Field(description="Which visit of the ASC.")
    visits_included: int | None
    service_contract_id: int | None
    contract_no: str | None
    contract_start: dt.date | None
    contract_end: dt.date | None
    warranty_end: dt.date | None = Field(description="Of a warranty service: when the machine's warranty ends.")
    machine_id: int
    serial_number: str
    model_name: str
    customer_id: int | None
    customer_name: str | None
    site_name: str | None
    branch_id: int | None
    branch_name: str | None
    engineer_id: int | None
    engineer_name: str | None
    changed_by_hand: bool = Field(description="Moved or assigned by a person: automatic updates leave it alone.")
    reschedule_reason: str | None
    service_call_id: int | None
    call_no: str | None
    row_version: RowVersion


class PlannedServiceCallDraft(ApiModel):
    """A new call for a planned service, filled in for a person to check. Nothing is saved yet."""

    service: PlannedServiceItem
    customer_id: int
    customer_code: str
    customer_name: str
    caller_phone: str | None = Field(description="The customer's phone.")
    machine_unit_id: int
    customer_site_id: int | None
    branch_id: int | None
    principal_id: int
    call_type_lookup_id: int | None
    call_source_lookup_id: int | None
    complaint_description: str
    visit_date: dt.date | None = Field(description="The planned day; empty when it has passed.")
    engineer_problem: str | None = Field(
        description="Why the planned engineer can't get the call: it then waits for the Team Lead to assign it."
    )


class PlannedServiceCounts(ApiModel):
    open: int
    overdue: int
    due: int
    upcoming: int
    call_raised: int
    done: int
    skipped: int
    unassigned: int = Field(description="Open services without an engineer.")


class PlannedServiceHistory(ApiModel):
    id: int
    action: PlannedServiceAction
    from_date: dt.date | None
    to_date: dt.date | None
    reason: str | None
    created_at: UtcDateTime
    by_name: str | None = Field(description="Who did it; empty = the nightly job.")


class ScheduleEngineer(ApiModel):
    id: int
    name: str
    employee_code: str
    branch_id: int | None


class RescheduleIn(InputModel):
    due_date: dt.date
    reason: Reason


class AssignIn(InputModel):
    engineer_id: int | None = Field(gt=0, description="null = nobody.")


class SkipIn(InputModel):
    reason: Reason


class ScheduleScopeIn(InputModel):
    branch_id: int | None = Field(None, gt=0, description="Only this branch's ASCs; empty = all your branches.")


class ScheduleChange(ApiModel):
    action: Literal["Create", "Update", "Cancel"]
    machine_id: int
    serial_number: str
    customer_name: str | None
    contract_no: str | None
    period_no: int | None
    service_name: str | None = Field(description="The model's service, if it is one.")
    due_hmr: int | None
    from_date: dt.date | None
    due_date: dt.date | None
    reason: str


class ScheduleReview(ApiModel):
    """An ASC a person should look at."""

    code: Literal["OVERLAPPING_ASC", "NO_VISIT_COUNT", "VISITS_DO_NOT_FIT", "ASC_OVER"]
    message: str
    contract_id: int
    contract_no: str | None
    machine_id: int
    serial_number: str


class ScheduleMonth(ApiModel):
    month: dt.date = Field(description="First day of the month.")
    visits: int


class SchedulePlan(ApiModel):
    """What creating the schedule would do (preview), or did."""

    machines: int = Field(description="Machines looked at.")
    create: int
    change: int
    cancel: int
    without_engineer: int = Field(description="Of the new visits, how many have no engineer.")
    warranty_without_services: int = Field(
        description="Machines under warranty whose model has no service schedule: nothing is planned for them."
    )
    months: list[ScheduleMonth] = Field(description="New visits per month.")
    changes: list[ScheduleChange] = Field(description="The first 200, soonest first.")
    reviews: list[ScheduleReview]


class ScheduleReportQuery(PlannedServiceFilter):
    """Without dates: this month."""


class ScheduleFigures(ApiModel):
    """One branch, engineer, source or month. scheduled = completed + pending + overdue + skipped."""

    id: int | None
    name: str
    scheduled: int
    completed: int
    pending: int = Field(description="Still to come, or a call was raised.")
    overdue: int = Field(description="The date (or the hours) passed and no call was raised.")
    skipped: int
    call_raised: int = Field(description="Of the pending ones.")
    completed_percent: int | None = Field(description="Of the services not skipped.")


class ScheduleReport(ApiModel):
    due_from: dt.date
    due_to: dt.date
    totals: ScheduleFigures
    by_branch: list[ScheduleFigures] = Field(description="Most overdue first.")
    by_engineer: list[ScheduleFigures]
    by_source: list[ScheduleFigures]
    by_month: list[ScheduleFigures] = Field(description="In order.")
    without_date: int = Field(description="Open services due by hours only: in no period, so not counted above.")


class ScheduleCalendarQuery(PlannedServiceFilter):
    month: str = Field(pattern=r"^20\d{2}-(0[1-9]|1[0-2])$", description="yyyy-mm")


class ScheduleDay(ApiModel):
    day: dt.date
    overdue: int
    due: int
    upcoming: int
    call_raised: int
    done: int
    skipped: int


class ScheduleCalendar(ApiModel):
    month: str
    days: list[ScheduleDay] = Field(description="Only the days with services.")


class ScheduleExportQuery(PlannedServiceFilter):
    status: StatusFilter = "all"


class ScheduleSettings(ApiModel):
    automatic: bool = Field(description="The schedule follows ASC changes and is checked every night.")
    can_switch: bool = Field(description="This user may switch it (manages schedules in every branch).")


class ScheduleSettingsIn(InputModel):
    automatic: bool
