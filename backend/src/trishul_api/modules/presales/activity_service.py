"""Sales activities (calls, visits, demos, meetings) and the geofenced check-in / check-out of a visit.

An activity belongs to one salesperson and is planned, started (by check-in or by a trip) and completed with an
outcome. Completing a first call or visit moves a New lead to Contacted. A check-in is verified against the
visit target (the customer's site, else where the lead was captured): outside the geofence or a mock location is
recorded and flagged for the manager, never refused.
"""

from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy import Select, and_, exists, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from trishul_api.auth import CurrentUser
from trishul_api.common.concurrency import check_row_version
from trishul_api.common.errors import ApiError, Conflict, Forbidden, NotFound
from trishul_api.common.paging import SortColumns, order_by_sort, paginate
from trishul_api.common.schemas import Page
from trishul_api.db.models import (
    Customer,
    Employee,
    Lead,
    LocationCheck,
    LookupValue,
    Opportunity,
    SalesActivity,
    StatusHistory,
    TaskCategory,
    TaskType,
)
from trishul_api.modules.presales.activity_schemas import (
    ActivityComplete,
    ActivityCreate,
    ActivityListItem,
    ActivityQuery,
    ActivityUpdate,
    CheckIn,
    CheckResult,
    FollowUpQuery,
    LocationCheckOut,
)
from trishul_api.modules.presales.common import (
    ACTIVITY_MANAGE,
    ACTIVITY_VIEW_TEAM,
    CHECKIN_MANAGE,
    DEFAULT_GEOFENCE_M,
    activity_target,
    distance_m,
    err,
    lookup_id,
    now,
    require,
    task_status,
    visible_activities,
    visible_leads,
)
from trishul_api.modules.presales.rating_service import RatingService, refresh_quietly

_SORT: SortColumns = {
    "plannedAt": SalesActivity.planned_at,
    "createdAt": SalesActivity.created_at,
    "nextFollowUpAt": SalesActivity.next_follow_up_at,
}
#: Completing one of these on a New lead means the prospect has been reached.
_CONTACT_TYPES = ("Call", "Visit", "Demo", "Meeting", "WhatsApp", "Email")
MAX_FIX_AGE = timedelta(hours=24)


def _utc_naive(value: datetime) -> datetime:
    """The database holds UTC without a zone; a phone may send either form."""
    return value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo is not None else value


class ActivityService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    # ------------------------------------------------------------------ list

    def _select(self) -> Select[Any]:
        owner = aliased(Employee)
        return (
            select(
                SalesActivity.id,
                SalesActivity.employee_id,
                func.trim(owner.first_name + " " + func.coalesce(owner.last_name, "")).label("employee_name"),
                SalesActivity.activity_type,
                SalesActivity.lead_id,
                Lead.prospect_name.label("lead_name"),
                SalesActivity.customer_id,
                Customer.name.label("customer_name"),
                SalesActivity.opportunity_id,
                SalesActivity.planned_at,
                SalesActivity.started_at,
                SalesActivity.ended_at,
                LookupValue.label.label("outcome"),
                SalesActivity.notes,
                SalesActivity.next_follow_up_at,
                SalesActivity.title,
                SalesActivity.priority,
                task_status(date.today()).label("status"),
                SalesActivity.task_type_id,
                TaskType.name.label("task_type_name"),
                TaskType.task_category_id.label("category_id"),
                TaskCategory.name.label("category_name"),
                SalesActivity.row_version,
            )
            .join(owner, owner.id == SalesActivity.employee_id)
            .outerjoin(Lead, Lead.id == SalesActivity.lead_id)
            .outerjoin(Customer, Customer.id == SalesActivity.customer_id)
            .outerjoin(LookupValue, LookupValue.id == SalesActivity.outcome_lookup_id)
            .outerjoin(TaskType, TaskType.id == SalesActivity.task_type_id)
            .outerjoin(TaskCategory, TaskCategory.id == TaskType.task_category_id)
            .where(*visible_activities(self._actor))
        )

    def search(self, query: ActivityQuery) -> Page[ActivityListItem]:
        statement = self._select()
        if query.employee_id is not None:
            if query.employee_id != self._actor.employee_id and not self._actor.can(ACTIVITY_VIEW_TEAM):
                raise Forbidden("Seeing another salesperson's activities needs the team permission.")
            statement = statement.where(SalesActivity.employee_id == query.employee_id)
        if query.activity_type:
            statement = statement.where(SalesActivity.activity_type.in_(query.activity_type))
        if query.lead_id is not None:
            statement = statement.where(SalesActivity.lead_id == query.lead_id)
        if query.customer_id is not None:
            statement = statement.where(SalesActivity.customer_id == query.customer_id)
        if query.opportunity_id is not None:
            statement = statement.where(SalesActivity.opportunity_id == query.opportunity_id)
        if query.from_date is not None:
            statement = statement.where(SalesActivity.planned_at >= datetime.combine(query.from_date, time.min))
        if query.to_date is not None:
            statement = statement.where(
                SalesActivity.planned_at < datetime.combine(query.to_date + timedelta(days=1), time.min)
            )
        if query.open_only:
            statement = statement.where(SalesActivity.ended_at.is_(None))
        if query.status:
            statement = statement.where(task_status(date.today()).in_(query.status))
        if query.category_id is not None:
            statement = statement.where(TaskType.task_category_id == query.category_id)
        if query.task_type_id is not None:
            statement = statement.where(SalesActivity.task_type_id == query.task_type_id)
        if query.priority is not None:
            statement = statement.where(SalesActivity.priority == query.priority)
        if query.search:
            term = query.search.strip()
            statement = statement.where(
                or_(
                    Customer.name.contains(term, autoescape=True),
                    Lead.prospect_name.contains(term, autoescape=True),
                    SalesActivity.notes.contains(term, autoescape=True),
                )
            )
        statement = order_by_sort(
            statement, query.sort, _SORT, default="-plannedAt", tiebreaker=SalesActivity.id.desc()
        )
        return paginate(self._db, statement, query, ActivityListItem)

    def follow_ups(self, query: FollowUpQuery) -> Page[ActivityListItem]:
        """Completed activities whose next follow-up has come due and that nothing later has followed up."""
        limit = datetime.combine(query.up_to or date.today(), time.max)
        later = aliased(SalesActivity)
        statement = self._select().where(
            SalesActivity.ended_at.is_not(None),
            SalesActivity.next_follow_up_at.is_not(None),
            SalesActivity.next_follow_up_at <= limit,
            ~exists().where(
                later.is_active,
                later.id > SalesActivity.id,
                or_(
                    and_(later.lead_id.is_not(None), later.lead_id == SalesActivity.lead_id),
                    and_(later.customer_id.is_not(None), later.customer_id == SalesActivity.customer_id),
                    and_(later.opportunity_id.is_not(None), later.opportunity_id == SalesActivity.opportunity_id),
                ),
            ),
        )
        if query.employee_id is not None:
            statement = statement.where(SalesActivity.employee_id == query.employee_id)
        statement = order_by_sort(
            statement, query.sort, _SORT, default="nextFollowUpAt", tiebreaker=SalesActivity.id.asc()
        )
        return paginate(self._db, statement, query, ActivityListItem)

    def get(self, activity_id: int) -> ActivityListItem:
        row = self._db.execute(self._select().where(SalesActivity.id == activity_id)).mappings().first()
        if row is None:
            raise NotFound("No such activity, or you may not see it.")
        return ActivityListItem.model_validate(row)

    # ------------------------------------------------------------------ create, change, complete

    def create(self, data: ActivityCreate) -> ActivityListItem:
        require(self._actor, ACTIVITY_MANAGE, "Planning an activity needs the activity permission.")
        if data.client_uuid is not None:
            existing = self._db.scalar(select(SalesActivity.id).where(SalesActivity.client_uuid == data.client_uuid))
            if existing is not None:
                return self.get(existing)
        employee_id = self._owner(data.employee_id)
        self._check_subject(data)
        self._check_follow_up(data.planned_at, data.next_follow_up_at)
        self._check_task(data.activity_type, data.task_type_id, data.title)
        activity = SalesActivity(
            employee_id=employee_id,
            client_uuid=data.client_uuid,
            lead_id=data.lead_id,
            opportunity_id=data.opportunity_id,
            customer_id=data.customer_id,
            activity_type=data.activity_type,
            planned_at=data.planned_at,
            notes=data.notes,
            next_follow_up_at=data.next_follow_up_at,
            task_type_id=data.task_type_id,
            priority=data.priority,
            title=data.title,
            created_by_user_id=self._actor.id,
        )
        self._db.add(activity)
        self._db.flush()
        self._log(activity, None, "Planned", data.title or data.notes)
        self._commit()
        return self.get(activity.id)

    def update(self, activity_id: int, expected: bytes, data: ActivityUpdate) -> ActivityListItem:
        activity = self._manageable(activity_id)
        check_row_version(activity.row_version, expected)
        if activity.ended_at is not None:
            raise Conflict("A completed activity can't be changed.")
        self._check_follow_up(data.planned_at, data.next_follow_up_at)
        self._check_task(data.activity_type, data.task_type_id, data.title)
        if data.planned_at != activity.planned_at:
            was = f"{activity.planned_at:%d %b %H:%M}" if activity.planned_at else "no time"
            now_ = f"{data.planned_at:%d %b %H:%M}" if data.planned_at else "no time"
            self._log(activity, "Planned", "Changed", f"Rescheduled from {was} to {now_}")
        activity.task_type_id, activity.priority, activity.title = data.task_type_id, data.priority, data.title
        activity.activity_type = data.activity_type
        activity.planned_at, activity.notes, activity.next_follow_up_at = (
            data.planned_at,
            data.notes,
            data.next_follow_up_at,
        )
        self._touch(activity)
        self._commit()
        return self.get(activity.id)

    def start(self, activity_id: int) -> ActivityListItem:
        activity = self._manageable(activity_id)
        if activity.ended_at is not None:
            raise Conflict("This activity is already completed.")
        if activity.started_at is None:
            activity.started_at = now()
            self._touch(activity)
            self._log(activity, "Planned", "Started", None)
            self._commit()
        return self.get(activity.id)

    def complete(self, activity_id: int, expected: bytes, data: ActivityComplete) -> ActivityListItem:
        activity = self._manageable(activity_id)
        check_row_version(activity.row_version, expected)
        if activity.ended_at is not None:
            raise Conflict("This activity is already completed.")
        activity.outcome_lookup_id = lookup_id(self._db, "ACTIVITY_OUTCOME", data.outcome_lookup_id, "outcomeLookupId")
        if data.notes is not None:
            activity.notes = data.notes
        stamp = now()
        activity.started_at = activity.started_at or stamp
        activity.ended_at = stamp
        self._check_follow_up(stamp, data.next_follow_up_at)
        activity.next_follow_up_at = data.next_follow_up_at
        self._touch(activity)
        self._reached_lead(activity)
        self._log(activity, "Started", "Completed", data.notes)
        self._commit()
        refresh_quietly(self._db, "Lead", activity.lead_id)
        refresh_quietly(self._db, "Opportunity", activity.opportunity_id)
        try:
            RatingService(self._db).performance(activity.employee_id)
        except Exception:
            self._db.rollback()
        return self.get(activity.id)

    def _reached_lead(self, activity: SalesActivity) -> None:
        """A finished call or visit on a New lead means the prospect has been contacted."""
        task_type = self._db.get(TaskType, activity.task_type_id) if activity.task_type_id else None
        contact = activity.activity_type in _CONTACT_TYPES or (task_type is not None and task_type.is_customer_contact)
        if activity.lead_id is None or not contact:
            return
        lead = self._db.get(Lead, activity.lead_id)
        if lead is not None and lead.status == "New":
            lead.status = "Contacted"
            lead.updated_at, lead.updated_by_user_id = now(), self._actor.id
            self._db.add(
                StatusHistory(
                    entity_type="pre.lead",
                    entity_id=lead.id,
                    from_status="New",
                    to_status="Contacted",
                    changed_by_user_id=self._actor.id,
                    changed_at=now(),
                    remarks=f"{activity.activity_type} completed",
                )
            )

    # ------------------------------------------------------------------ check-in / check-out

    def check_in(self, activity_id: int, data: CheckIn) -> CheckResult:
        return self._check(activity_id, "Check in", data)

    def check_out(self, activity_id: int, data: CheckIn) -> CheckResult:
        return self._check(activity_id, "Check out", data)

    def checks(self, activity_id: int) -> list[LocationCheckOut]:
        self.get(activity_id)  # visibility
        rows = self._db.scalars(
            select(LocationCheck)
            .where(LocationCheck.sales_activity_id == activity_id)
            .order_by(LocationCheck.captured_at, LocationCheck.id)
        )
        return [LocationCheckOut.model_validate(r) for r in rows]

    def _check(self, activity_id: int, check_type: str, data: CheckIn) -> CheckResult:
        require(self._actor, CHECKIN_MANAGE, "Checking in needs the check-in permission.")
        activity = self._db.get(SalesActivity, activity_id)
        if activity is None or not activity.is_active or activity.employee_id != self._actor.employee_id:
            raise NotFound("No such activity, or it is not yours.")
        if activity.ended_at is not None:
            raise Conflict("This activity is already completed.")
        stamp = now()
        captured = _utc_naive(data.captured_at) if data.captured_at else stamp
        if captured > stamp + timedelta(minutes=5):
            raise err("capturedAt", "The location time is in the future.")
        if stamp - captured > MAX_FIX_AGE:
            raise err("capturedAt", "The location is more than a day old.")
        # The same fix sent twice (a retrying phone) is one check.
        duplicate = self._db.scalars(
            select(LocationCheck).where(
                LocationCheck.sales_activity_id == activity.id,
                LocationCheck.check_type == check_type,
                LocationCheck.captured_at == captured,
            )
        ).first()
        if duplicate is not None:
            return CheckResult(
                check=LocationCheckOut.model_validate(duplicate),
                flags=self._flags(duplicate, None),
                activity=self.get(activity.id),
            )

        previous = self._db.scalars(
            select(LocationCheck)
            .where(LocationCheck.sales_activity_id == activity.id)
            .order_by(LocationCheck.captured_at.desc(), LocationCheck.id.desc())
        ).first()
        if check_type == "Check in" and previous is not None and previous.check_type == "Check in":
            raise Conflict("You are already checked in to this activity. Check out first.")
        if check_type == "Check out" and (previous is None or previous.check_type != "Check in"):
            raise Conflict("Check in before checking out.")
        target = activity_target(self._db, activity)
        here = (float(data.latitude), float(data.longitude))
        metres = distance_m(here, target) if target else None
        check = LocationCheck(
            employee_id=activity.employee_id,
            sales_activity_id=activity.id,
            check_type=check_type,
            captured_at=captured,
            latitude=data.latitude,
            longitude=data.longitude,
            accuracy_m=data.accuracy_m,
            target_latitude=target[0] if target else None,
            target_longitude=target[1] if target else None,
            distance_from_target_m=metres,
            is_within_geofence=None if metres is None else metres <= DEFAULT_GEOFENCE_M,
            is_mock_location=data.is_mock_location,
            photo_attachment_id=data.photo_attachment_id,
        )
        self._db.add(check)
        if check_type == "Check in" and activity.started_at is None:
            activity.started_at = captured
            self._touch(activity)
        self._commit()
        return CheckResult(
            check=LocationCheckOut.model_validate(check),
            flags=self._flags(check, target),
            activity=self.get(activity.id),
        )

    @staticmethod
    def _flags(check: LocationCheck, target: tuple[float, float] | None) -> list[str]:
        flags = []
        if check.is_mock_location:
            flags.append("mockLocation")
        if check.is_within_geofence is False:
            flags.append("outsideGeofence")
        if check.is_within_geofence is None:
            flags.append("noTarget")
        return flags

    # ------------------------------------------------------------------ helpers

    def _owner(self, employee_id: int | None) -> int:
        own = self._actor.employee_id
        if employee_id is None or employee_id == own:
            if own is None:
                raise Forbidden("Your account is not linked to an employee, so it can't own activities.")
            return own
        if not self._actor.can(ACTIVITY_VIEW_TEAM):
            raise Forbidden("Planning an activity for someone else needs the team permission.")
        employee = self._db.get(Employee, employee_id)
        if employee is None or not employee.is_active:
            raise err("employeeId", "That employee is not active.")
        if employee.branch_id is not None and not self._actor.can_use_branch(employee.branch_id):
            raise err("employeeId", "That employee is in a branch you can't use.")
        return employee_id

    def _check_subject(self, data: ActivityCreate) -> None:
        if (
            data.lead_id is not None
            and self._db.scalar(select(Lead.id).where(Lead.id == data.lead_id, *visible_leads(self._actor))) is None
        ):
            raise err("leadId", "No such lead, or you may not see it.")
        if data.customer_id is not None and self._db.get(Customer, data.customer_id) is None:
            raise err("customerId", "That customer does not exist.")
        if data.opportunity_id is not None and self._db.get(Opportunity, data.opportunity_id) is None:
            raise err("opportunityId", "That opportunity does not exist.")

    def _check_task(self, activity_type: str, task_type_id: int | None, title: str | None) -> None:
        if task_type_id is not None:
            task_type = self._db.get(TaskType, task_type_id)
            if task_type is None or not task_type.is_active:
                raise err("taskTypeId", "Choose an active task type.")
        if activity_type == "Task" and task_type_id is None and not title:
            raise err("title", "Say what the task is: give its type or a title.")

    def _log(self, activity: SalesActivity, previous: str | None, to: str, remarks: str | None) -> None:
        """The task's history: planned, started, changed and completed, with who and when."""
        self._db.add(
            StatusHistory(
                entity_type="pre.sales_activity", entity_id=activity.id, from_status=previous, to_status=to,
                changed_by_user_id=self._actor.id, changed_at=now(), remarks=(remarks or "")[:500] or None,
            )
        )  # fmt: skip

    @staticmethod
    def _check_follow_up(base: datetime | None, follow_up: datetime | None) -> None:
        if follow_up is not None and base is not None and follow_up < base:
            raise err("nextFollowUpAt", "The follow-up can't be before the activity.")

    def _manageable(self, activity_id: int) -> SalesActivity:
        require(self._actor, ACTIVITY_MANAGE, "Changing an activity needs the activity permission.")
        activity = self._db.scalar(
            select(SalesActivity).where(SalesActivity.id == activity_id, *visible_activities(self._actor))
        )
        if activity is None:
            raise NotFound("No such activity, or you may not see it.")
        if activity.employee_id != self._actor.employee_id and not self._actor.can(ACTIVITY_VIEW_TEAM):
            raise Forbidden("Only the salesperson (or a team viewer) can change this activity.")
        return activity

    def _touch(self, activity: SalesActivity) -> None:
        activity.updated_at = now()
        activity.updated_by_user_id = self._actor.id

    def _commit(self) -> None:
        try:
            self._db.flush()
            self._db.commit()
        except IntegrityError as error:
            self._db.rollback()
            raise ApiError("The activity could not be saved; someone else changed it. Reload and try again.") from error
