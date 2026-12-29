"""Data freshness (menu: Pending follow-up): which data is not getting updated, since when, who touched it last and who
is responsible for it.

Two parts, each present only for users whose permissions cover it (as on the home dashboard):

  * Stale records  service calls, leads, deals and follow-ups that break a freshness rule (CHECKS below). Each row
                   gives the record's last change (updated_at / updated_by_user_id), how long it has been idle and
                   the responsible person (assigned engineer, lead owner, salesperson). The same visibility rules as
                   the call register and the lead / deal lists apply, plus the selected branch and brand.
  * Feeds          sources that should report regularly: the jobs service (alert checks, nightly pipeline
                   snapshot), biometric devices and the GPS of trips in progress.

Read-only: nothing is stored. Thresholds are fixed here for now; they say in words what they are (FreshnessCheck.rule).
"""

import datetime as dt
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import ColumnElement, and_, exists, func, or_, select
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser, RequestScope
from trishul_api.config import Settings
from trishul_api.db.models import (
    AlertRule,
    AppUser,
    BiometricDevice,
    Branch,
    CallStatusLog,
    Customer,
    Employee,
    Lead,
    Opportunity,
    PipelineSnapshot,
    SalesActivity,
    ServiceCall,
    SopStage,
    TrackableActivity,
    TrkTrip,
    TrkTripGpsPoint,
)
from trishul_api.modules.presales.common import (
    ACTIVITY_VIEW_ASSIGNED,
    ACTIVITY_VIEW_TEAM,
    LEAD_VIEW,
    LEAD_VIEW_TEAM,
    OPP_VIEW,
    OPP_VIEW_TEAM,
    visible_activities,
    visible_leads,
    visible_opportunities,
)
from trishul_api.modules.rpt.freshness_schemas import (
    DataFreshness,
    FeedHealth,
    FeedStatus,
    FreshnessCheck,
    FreshnessModule,
    StaleRecord,
)
from trishul_api.modules.service.access import CAN_VIEW_CALLS, FINISHED_STATUSES, call_visibility
from trishul_api.modules.service.repository import ServiceCallRepository, visible_calls
from trishul_api.modules.trk.constants import IN_PROGRESS

# ------------------------------------------------------------------ thresholds

UNASSIGNED_HOURS = 4
NO_PROGRESS_HOURS = 48
AWAITING_PARTS_DAYS = 7
LEAD_NOT_CONTACTED_DAYS = 2
LEAD_IDLE_DAYS = 14
DEAL_IDLE_DAYS = 14
FOLLOW_UP_GRACE_HOURS = 24
BIOMETRIC_LATE_HOURS, BIOMETRIC_SILENT_HOURS = 24, 72
GPS_LATE_MINUTES, GPS_SILENT_MINUTES = 30, 120
SNAPSHOT_LATE_DAYS = 2  # the snapshot runs nightly; two days without one means it missed a night

MAX_RECORDS = 500
_ROW_LIMIT = 5000  # per query: enough for a branch's open work, and a bound on what one request can load

OPEN_LEAD_STATUSES = ("New", "Contacted", "Qualified")
FEED_VIEW_JOBS = ("core.alert.rule.view", "core.alert.rule.manage")
# Role codes that hold an alert-rule permission but cannot act on a stopped jobs service. As with their hidden
# Alert rules menu, someone who also holds another role still sees these feeds.
JOBS_FEED_HIDDEN_ROLES = frozenset({"TEAM_LEAD"})
FEED_VIEW_BIOMETRIC = ("hr.biometric.view", "hr.biometric.manage")
# trk.trip.manage is every field user's own-trip permission, so it does not open other people's GPS.
FEED_VIEW_TRIPS = ("trk.trip.view.team", "trk.trip.adjust")


@dataclass(frozen=True)
class _Check:
    code: str
    module: FreshnessModule
    label: str
    rule: str


SVC_UNASSIGNED = _Check(
    "SVC_UNASSIGNED",
    "Service",
    "Call not assigned",
    f"Open call with no engineer {UNASSIGNED_HOURS} hours after logging",
)
SVC_NO_PROGRESS = _Check(
    "SVC_NO_PROGRESS",
    "Service",
    "Call not progressing",
    f"Open call with no status change or edit for {NO_PROGRESS_HOURS} hours",
)
SVC_AWAITING_PARTS = _Check(
    "SVC_AWAITING_PARTS",
    "Service",
    "Waiting for parts",
    f"Call in 'Awaiting parts' for more than {AWAITING_PARTS_DAYS} days",
)
PRE_LEAD_NOT_CONTACTED = _Check(
    "PRE_LEAD_NOT_CONTACTED",
    "Pre-sales",
    "Lead not contacted",
    f"New lead with no activity {LEAD_NOT_CONTACTED_DAYS} days after it was captured",
)
PRE_LEAD_IDLE = _Check(
    "PRE_LEAD_IDLE", "Pre-sales", "Lead idle", f"Open lead with no activity or edit for {LEAD_IDLE_DAYS} days"
)
PRE_FOLLOW_UP_OVERDUE = _Check(
    "PRE_FOLLOW_UP_OVERDUE",
    "Pre-sales",
    "Follow-up missed",
    f"Follow-up date passed by more than {FOLLOW_UP_GRACE_HOURS} hours with no later activity",
)
PRE_DEAL_IDLE = _Check(
    "PRE_DEAL_IDLE",
    "Pre-sales",
    "Deal idle",
    f"Open deal with no activity, stage move or edit for {DEAL_IDLE_DAYS} days",
)
PRE_DEAL_STAGE_LATE = _Check(
    "PRE_DEAL_STAGE_LATE",
    "Pre-sales",
    "Deal stuck in stage",
    "Open deal longer in its stage than the stage's target days",
)
PRE_DEAL_CLOSE_PASSED = _Check(
    "PRE_DEAL_CLOSE_PASSED", "Pre-sales", "Close date passed", "Open deal whose expected close date has passed"
)
SERVICE_CHECKS = (SVC_UNASSIGNED, SVC_NO_PROGRESS, SVC_AWAITING_PARTS)
LEAD_CHECKS = (PRE_LEAD_NOT_CONTACTED, PRE_LEAD_IDLE)
ACTIVITY_CHECKS = (PRE_FOLLOW_UP_OVERDUE,)
DEAL_CHECKS = (PRE_DEAL_IDLE, PRE_DEAL_STAGE_LATE, PRE_DEAL_CLOSE_PASSED)


def _latest(*values: dt.datetime | None) -> dt.datetime | None:
    present = [v for v in values if v is not None]
    return max(present) if present else None


def _hours(now: dt.datetime, since: dt.datetime) -> int:
    return max(int((now - since).total_seconds() // 3600), 0)


@dataclass
class _Found:
    """A stale record before names are filled in."""

    check: _Check
    record_type: str
    record_id: int
    record_no: str
    subject: str
    status: str
    branch_id: int | None
    last_updated_at: dt.datetime | None
    last_updated_by_user_id: int | None
    idle_since: dt.datetime
    responsible_employee_id: int | None


def build_freshness(
    db: Session, actor: CurrentUser, scope: RequestScope, settings: Settings, now: dt.datetime
) -> DataFreshness:
    """now: the current UTC time, naive (as the database stores it)."""
    return _Freshness(db, actor, scope, settings, now).build()


class _Freshness:
    def __init__(
        self, db: Session, actor: CurrentUser, scope: RequestScope, settings: Settings, now: dt.datetime
    ) -> None:
        self._db = db
        self._actor = actor
        self._scope = scope
        self._settings = settings
        self._now = now

    def build(self) -> DataFreshness:
        found: list[_Found] = []
        checks: list[_Check] = []
        actor = self._actor
        service = actor.can(*CAN_VIEW_CALLS)
        if service:
            checks.extend(SERVICE_CHECKS)
            found.extend(self._service_calls())
        leads = actor.can(LEAD_VIEW, LEAD_VIEW_TEAM)
        activities = actor.can(ACTIVITY_VIEW_ASSIGNED, ACTIVITY_VIEW_TEAM)
        deals = actor.can(OPP_VIEW, OPP_VIEW_TEAM)
        if leads:
            checks.extend(LEAD_CHECKS)
            found.extend(self._leads())
        if activities:
            checks.extend(ACTIVITY_CHECKS)
            found.extend(self._follow_ups())
        if deals:
            checks.extend(DEAL_CHECKS)
            found.extend(self._deals())

        found.sort(key=lambda f: (f.idle_since, f.record_type, f.record_id))
        listed = found[:MAX_RECORDS]
        return DataFreshness(
            generated_at=self._now,
            service=service,
            presales=leads or activities or deals,
            checks=[
                FreshnessCheck(
                    code=c.code,
                    module=c.module,
                    label=c.label,
                    rule=c.rule,
                    count=sum(1 for f in found if f.check is c),
                    unowned=sum(1 for f in found if f.check is c and f.responsible_employee_id is None),
                )
                for c in checks
            ],
            records=self._named(listed),
            records_truncated=len(found) > len(listed),
            feeds=self._feeds(),
        )

    # ------------------------------------------------------------------ scope

    def _in_scope(self, branch_col: Any, principal_col: Any | None) -> list[ColumnElement[bool]]:
        """The selected branch and brand, or else every branch and brand the user may use."""
        scope = self._scope
        conditions: list[ColumnElement[bool]] = []
        if scope.branch_id is not None:
            conditions.append(branch_col == scope.branch_id)
        elif scope.allowed_branch_ids is not None:
            conditions.append(branch_col.in_(scope.allowed_branch_ids))
        if principal_col is not None:
            if scope.principal_id is not None:
                conditions.append(principal_col == scope.principal_id)
            elif scope.allowed_principal_ids is not None:
                conditions.append(or_(principal_col.is_(None), principal_col.in_(scope.allowed_principal_ids)))
        return conditions

    # ------------------------------------------------------------------ service

    def _service_calls(self) -> list[_Found]:
        visibility = call_visibility(self._actor, ServiceCallRepository(self._db).team_members)
        last_status = (
            select(CallStatusLog.service_call_id, func.max(CallStatusLog.changed_at).label("changed_at"))
            .group_by(CallStatusLog.service_call_id)
            .subquery()
        )
        statement = (
            select(
                ServiceCall.id,
                ServiceCall.call_no,
                ServiceCall.branch_id,
                ServiceCall.current_status,
                ServiceCall.assigned_engineer_id,
                ServiceCall.received_at,
                ServiceCall.received_by_user_id,
                ServiceCall.updated_at,
                ServiceCall.updated_by_user_id,
                last_status.c.changed_at.label("status_at"),
                Customer.name.label("customer_name"),
            )
            .join(Customer, Customer.id == ServiceCall.customer_id)
            .outerjoin(last_status, last_status.c.service_call_id == ServiceCall.id)
            .where(
                ServiceCall.is_active,
                ServiceCall.current_status.not_in(FINISHED_STATUSES),
                visible_calls(visibility),
                *self._in_scope(ServiceCall.branch_id, ServiceCall.principal_id),
            )
            .order_by(ServiceCall.received_at)
            .limit(_ROW_LIMIT)
        )
        out: list[_Found] = []
        for row in self._db.execute(statement):
            status_since = _latest(row.status_at, row.received_at) or row.received_at
            touched = _latest(status_since, row.updated_at) or status_since
            if row.assigned_engineer_id is None:
                check, since, limit = SVC_UNASSIGNED, row.received_at, dt.timedelta(hours=UNASSIGNED_HOURS)
            elif row.current_status == "Awaiting parts":
                check, since, limit = SVC_AWAITING_PARTS, status_since, dt.timedelta(days=AWAITING_PARTS_DAYS)
            else:
                check, since, limit = SVC_NO_PROGRESS, touched, dt.timedelta(hours=NO_PROGRESS_HOURS)
            if self._now - since <= limit:
                continue
            out.append(
                _Found(
                    check=check,
                    record_type="Service call",
                    record_id=row.id,
                    record_no=row.call_no,
                    subject=row.customer_name,
                    status=row.current_status,
                    branch_id=row.branch_id,
                    last_updated_at=row.updated_at or row.received_at,
                    last_updated_by_user_id=row.updated_by_user_id or row.received_by_user_id,
                    idle_since=since,
                    responsible_employee_id=row.assigned_engineer_id,
                )
            )
        return out

    # ------------------------------------------------------------------ pre-sales

    def _last_activity(self, key: Any) -> Any:
        """When each lead / deal last had an activity (planned, done or logged)."""
        moment = func.coalesce(SalesActivity.ended_at, SalesActivity.started_at, SalesActivity.created_at)
        return (
            select(key.label("owner_id"), func.max(moment).label("at"))
            .where(SalesActivity.is_active, key.is_not(None))
            .group_by(key)
            .subquery()
        )

    def _leads(self) -> list[_Found]:
        last = self._last_activity(SalesActivity.lead_id)
        statement = (
            select(
                Lead.id,
                Lead.lead_no,
                Lead.prospect_name,
                Lead.company_name,
                Lead.status,
                Lead.branch_id,
                Lead.assigned_to_employee_id,
                Lead.created_at,
                Lead.created_by_user_id,
                Lead.updated_at,
                Lead.updated_by_user_id,
                last.c.at.label("activity_at"),
            )
            .outerjoin(last, last.c.owner_id == Lead.id)
            .where(
                *visible_leads(self._actor),
                Lead.status.in_(OPEN_LEAD_STATUSES),
                *self._in_scope(Lead.branch_id, Lead.principal_id),
            )
            .order_by(Lead.created_at)
            .limit(_ROW_LIMIT)
        )
        out: list[_Found] = []
        for row in self._db.execute(statement):
            if row.status == "New" and row.activity_at is None:
                check, since, limit = PRE_LEAD_NOT_CONTACTED, row.created_at, dt.timedelta(days=LEAD_NOT_CONTACTED_DAYS)
            else:
                since = _latest(row.created_at, row.updated_at, row.activity_at) or row.created_at
                check, limit = PRE_LEAD_IDLE, dt.timedelta(days=LEAD_IDLE_DAYS)
            if self._now - since <= limit:
                continue
            subject = row.prospect_name + (f" ({row.company_name})" if row.company_name else "")
            out.append(
                _Found(
                    check=check,
                    record_type="Lead",
                    record_id=row.id,
                    record_no=row.lead_no,
                    subject=subject,
                    status=row.status,
                    branch_id=row.branch_id,
                    last_updated_at=row.updated_at or row.created_at,
                    last_updated_by_user_id=row.updated_by_user_id or row.created_by_user_id,
                    idle_since=since,
                    responsible_employee_id=row.assigned_to_employee_id,
                )
            )
        return out

    def _deals(self) -> list[_Found]:
        last = self._last_activity(SalesActivity.opportunity_id)
        statement = (
            select(
                Opportunity.id,
                Opportunity.opportunity_no,
                Opportunity.status,
                Opportunity.branch_id,
                Opportunity.salesperson_employee_id,
                Opportunity.created_at,
                Opportunity.created_by_user_id,
                Opportunity.updated_at,
                Opportunity.updated_by_user_id,
                Opportunity.stage_entered_at,
                Opportunity.expected_close_date,
                SopStage.name.label("stage_name"),
                SopStage.expected_days,
                Customer.name.label("customer_name"),
                last.c.at.label("activity_at"),
            )
            .join(Customer, Customer.id == Opportunity.customer_id)
            .outerjoin(SopStage, SopStage.id == Opportunity.current_sop_stage_id)
            .outerjoin(last, last.c.owner_id == Opportunity.id)
            .where(
                *visible_opportunities(self._actor),
                Opportunity.status == "Open",
                *self._in_scope(Opportunity.branch_id, Opportunity.principal_id),
            )
            .order_by(Opportunity.created_at)
            .limit(_ROW_LIMIT)
        )
        today = self._now.date()
        out: list[_Found] = []
        for row in self._db.execute(statement):
            status = f"Open · {row.stage_name}" if row.stage_name else "Open"

            def found(check: _Check, since: dt.datetime, row: Any = row, status: str = status) -> _Found:
                return _Found(
                    check=check,
                    record_type="Deal",
                    record_id=row.id,
                    record_no=row.opportunity_no,
                    subject=row.customer_name,
                    status=status,
                    branch_id=row.branch_id,
                    last_updated_at=row.updated_at or row.created_at,
                    last_updated_by_user_id=row.updated_by_user_id or row.created_by_user_id,
                    idle_since=since,
                    responsible_employee_id=row.salesperson_employee_id,
                )

            touched = _latest(row.created_at, row.updated_at, row.stage_entered_at, row.activity_at) or row.created_at
            if self._now - touched > dt.timedelta(days=DEAL_IDLE_DAYS):
                out.append(found(PRE_DEAL_IDLE, touched))
            if (
                row.stage_entered_at is not None
                and row.expected_days is not None
                and self._now - row.stage_entered_at > dt.timedelta(days=row.expected_days)
            ):
                out.append(found(PRE_DEAL_STAGE_LATE, row.stage_entered_at))
            if row.expected_close_date is not None and row.expected_close_date < today:
                out.append(found(PRE_DEAL_CLOSE_PASSED, dt.datetime.combine(row.expected_close_date, dt.time.min)))
        return out

    def _follow_ups(self) -> list[_Found]:
        """Done activities whose follow-up date has passed with no later activity on the same lead, deal or
        customer (the same rule as the 'Follow-up overdue' alert)."""
        later = SalesActivity.__table__.alias("later")
        limit = self._now - dt.timedelta(hours=FOLLOW_UP_GRACE_HOURS)
        statement = (
            select(
                SalesActivity.id,
                SalesActivity.activity_type,
                SalesActivity.employee_id,
                SalesActivity.lead_id,
                SalesActivity.opportunity_id,
                SalesActivity.next_follow_up_at,
                SalesActivity.created_at,
                SalesActivity.created_by_user_id,
                SalesActivity.updated_at,
                SalesActivity.updated_by_user_id,
                Employee.branch_id,
                Lead.lead_no,
                Lead.prospect_name,
                Opportunity.opportunity_no,
                Customer.name.label("customer_name"),
            )
            .join(Employee, Employee.id == SalesActivity.employee_id)
            .outerjoin(Lead, Lead.id == SalesActivity.lead_id)
            .outerjoin(Opportunity, Opportunity.id == SalesActivity.opportunity_id)
            .outerjoin(Customer, Customer.id == SalesActivity.customer_id)
            .where(
                *visible_activities(self._actor),
                SalesActivity.ended_at.is_not(None),
                SalesActivity.next_follow_up_at.is_not(None),
                SalesActivity.next_follow_up_at < limit,
                or_(Lead.id.is_(None), Lead.status.in_(OPEN_LEAD_STATUSES)),
                or_(Opportunity.id.is_(None), Opportunity.status.in_(("Open", "On hold"))),
                ~exists().where(
                    later.c.is_active,
                    later.c.id > SalesActivity.id,
                    or_(
                        and_(later.c.lead_id.is_not(None), later.c.lead_id == SalesActivity.lead_id),
                        and_(later.c.customer_id.is_not(None), later.c.customer_id == SalesActivity.customer_id),
                        and_(
                            later.c.opportunity_id.is_not(None), later.c.opportunity_id == SalesActivity.opportunity_id
                        ),
                    ),
                ),
                *self._in_scope(Employee.branch_id, None),
            )
            .order_by(SalesActivity.next_follow_up_at)
            .limit(_ROW_LIMIT)
        )
        if self._scope.principal_id is not None:
            statement = statement.where(
                or_(Lead.principal_id == self._scope.principal_id, Opportunity.principal_id == self._scope.principal_id)
            )
        out: list[_Found] = []
        for row in self._db.execute(statement):
            if row.opportunity_id is not None:
                record_type, record_id, record_no = "Deal", row.opportunity_id, row.opportunity_no
            elif row.lead_id is not None:
                record_type, record_id, record_no = "Lead", row.lead_id, row.lead_no
            else:
                record_type, record_id, record_no = "Activity", row.id, f"{row.activity_type} #{row.id}"
            out.append(
                _Found(
                    check=PRE_FOLLOW_UP_OVERDUE,
                    record_type=record_type,
                    record_id=record_id,
                    record_no=record_no,
                    subject=row.customer_name or row.prospect_name or "—",
                    status=f"Follow-up due {row.next_follow_up_at:%d %b %Y}",
                    branch_id=row.branch_id,
                    last_updated_at=row.updated_at or row.created_at,
                    last_updated_by_user_id=row.updated_by_user_id or row.created_by_user_id,
                    idle_since=row.next_follow_up_at,
                    responsible_employee_id=row.employee_id,
                )
            )
        return out

    # ------------------------------------------------------------------ names

    def _employee_names(self, ids: Iterable[int]) -> dict[int, str]:
        wanted = {i for i in ids if i is not None}
        if not wanted:
            return {}
        rows = self._db.execute(
            select(Employee.id, Employee.first_name, Employee.last_name).where(Employee.id.in_(wanted))
        )
        return {r.id: " ".join(p for p in (r.first_name, r.last_name) if p) for r in rows}

    def _user_names(self, ids: Iterable[int]) -> dict[int, str]:
        wanted = {i for i in ids if i is not None}
        if not wanted:
            return {}
        rows = self._db.execute(
            select(AppUser.id, AppUser.username, Employee.first_name, Employee.last_name)
            .outerjoin(Employee, Employee.id == AppUser.employee_id)
            .where(AppUser.id.in_(wanted))
        )
        return {r.id: " ".join(p for p in (r.first_name, r.last_name) if p) or r.username for r in rows}

    def _branch_names(self, ids: Iterable[int]) -> dict[int, str]:
        wanted = {i for i in ids if i is not None}
        if not wanted:
            return {}
        return {r.id: r.name for r in self._db.execute(select(Branch.id, Branch.name).where(Branch.id.in_(wanted)))}

    def _named(self, found: list[_Found]) -> list[StaleRecord]:
        employees = self._employee_names(f.responsible_employee_id for f in found if f.responsible_employee_id)
        users = self._user_names(f.last_updated_by_user_id for f in found if f.last_updated_by_user_id)
        branches = self._branch_names(f.branch_id for f in found if f.branch_id)
        return [
            StaleRecord(
                check=f.check.code,
                module=f.check.module,
                record_type=f.record_type,
                record_id=f.record_id,
                record_no=f.record_no,
                subject=f.subject,
                status=f.status,
                branch_name=branches.get(f.branch_id) if f.branch_id else None,
                last_updated_at=f.last_updated_at,
                last_updated_by=users.get(f.last_updated_by_user_id) if f.last_updated_by_user_id else None,
                idle_since=f.idle_since,
                idle_hours=_hours(self._now, f.idle_since),
                responsible_employee_id=f.responsible_employee_id,
                responsible_name=employees.get(f.responsible_employee_id) if f.responsible_employee_id else None,
            )
            for f in found
        ]

    # ------------------------------------------------------------------ feeds

    def _feeds(self) -> list[FeedStatus] | None:
        actor = self._actor
        feeds: list[FeedStatus] = []
        shown = False
        only_hidden_roles = bool(actor.roles) and actor.roles <= JOBS_FEED_HIDDEN_ROLES
        if actor.can(*FEED_VIEW_JOBS) and not only_hidden_roles:
            shown = True
            feeds.extend(self._jobs())
        if actor.can(*FEED_VIEW_BIOMETRIC):
            shown = True
            feeds.extend(self._biometric())
        if actor.can(*FEED_VIEW_TRIPS):
            shown = True
            feeds.extend(self._trip_gps())
        return feeds if shown else None

    def _health(self, last: dt.datetime | None, late: dt.timedelta, silent: dt.timedelta) -> FeedHealth:
        if last is None:
            return "Never"
        age = self._now - last
        if age > silent:
            return "Silent"
        if age > late:
            return "Late"
        return "OK"

    def _jobs(self) -> list[FeedStatus]:
        """The TrishulJobs service records nothing of its own, but every alert pass stamps each active rule's
        last_run_at and every night writes the pipeline snapshot: their latest times show it is running."""
        interval = dt.timedelta(seconds=self._settings.alert_job_interval_seconds)
        late = max(interval * 5, dt.timedelta(minutes=10))
        active_rules = self._db.scalar(select(func.count(AlertRule.id)).where(AlertRule.is_active)) or 0
        last_pass = self._db.scalar(select(func.max(AlertRule.last_run_at)).where(AlertRule.is_active))
        if active_rules == 0:
            alert_feed = FeedStatus(
                source="Jobs service",
                name="Alert checks",
                last_received_at=None,
                health="Unknown",
                detail="No active alert rules, so the jobs service's alert pass cannot be checked.",
                responsible="System administrator",
            )
        else:
            health = self._health(last_pass, late, dt.timedelta(hours=1))
            alert_feed = FeedStatus(
                source="Jobs service",
                name="Alert checks",
                last_received_at=last_pass,
                health=health,
                detail=(
                    f"Runs every {self._settings.alert_job_interval_seconds} seconds over {active_rules} active rules."
                    if health == "OK"
                    else "The jobs service (TrishulJobs) may have stopped: alerts are not being raised."
                ),
                responsible="System administrator",
            )
        last_snapshot = self._db.scalar(select(func.max(PipelineSnapshot.snapshot_date)))
        snapshot_at = dt.datetime.combine(last_snapshot, dt.time.min) if last_snapshot else None
        snapshot_health = self._health(
            snapshot_at, dt.timedelta(days=SNAPSHOT_LATE_DAYS), dt.timedelta(days=SNAPSHOT_LATE_DAYS + 5)
        )
        snapshot_feed = FeedStatus(
            source="Jobs service",
            name="Nightly pipeline snapshot",
            last_received_at=snapshot_at,
            health=snapshot_health,
            detail=(
                f"Latest snapshot is for {last_snapshot:%d %b %Y}."
                if last_snapshot
                else "No pipeline snapshot has been taken yet."
            ),
            responsible="System administrator",
        )
        return [alert_feed, snapshot_feed]

    def _biometric(self) -> list[FeedStatus]:
        statement = select(BiometricDevice).where(BiometricDevice.is_active).order_by(BiometricDevice.name)
        scope = self._scope
        if scope.branch_id is not None:
            statement = statement.where(
                or_(BiometricDevice.branch_id.is_(None), BiometricDevice.branch_id == scope.branch_id)
            )
        elif scope.allowed_branch_ids is not None:
            statement = statement.where(
                or_(BiometricDevice.branch_id.is_(None), BiometricDevice.branch_id.in_(scope.allowed_branch_ids))
            )
        out: list[FeedStatus] = []
        for device in self._db.scalars(statement):
            where = f" at {device.location_name}" if device.location_name else ""
            if not device.is_sync_enabled:
                health: FeedHealth = "Off"
                detail = f"Sync is switched off for this device{where}."
            else:
                health = self._health(
                    device.last_synced_at,
                    dt.timedelta(hours=BIOMETRIC_LATE_HOURS),
                    dt.timedelta(hours=BIOMETRIC_SILENT_HOURS),
                )
                detail = (
                    f"Punches synced within the last {BIOMETRIC_LATE_HOURS} hours{where}."
                    if health == "OK"
                    else f"No punches synced for over {BIOMETRIC_LATE_HOURS} hours{where}: attendance will be missing."
                    if health in ("Late", "Silent")
                    else f"This device has never synced{where}."
                )
            out.append(
                FeedStatus(
                    source="Biometric device",
                    name=f"{device.name} ({device.code})",
                    last_received_at=device.last_synced_at,
                    health=health,
                    detail=detail,
                    responsible="HR biometric administrator",
                )
            )
        return out

    def _trip_gps(self) -> list[FeedStatus]:
        """Trips in progress whose phone has stopped sending GPS points."""
        last_point = (
            select(TrkTripGpsPoint.trip_id, func.max(TrkTripGpsPoint.received_at).label("at"))
            .group_by(TrkTripGpsPoint.trip_id)
            .subquery()
        )
        statement = (
            select(
                TrkTrip.id,
                TrkTrip.start_at,
                TrkTrip.employee_id,
                TrackableActivity.title,
                TrackableActivity.activity_kind,
                Employee.first_name,
                Employee.last_name,
                last_point.c.at.label("point_at"),
            )
            .join(Employee, Employee.id == TrkTrip.employee_id)
            .join(TrackableActivity, TrackableActivity.id == TrkTrip.trackable_activity_id)
            .outerjoin(last_point, last_point.c.trip_id == TrkTrip.id)
            .where(TrkTrip.is_active, TrkTrip.status == IN_PROGRESS, *self._in_scope(Employee.branch_id, None))
            .order_by(TrkTrip.start_at)
            .limit(_ROW_LIMIT)
        )
        out: list[FeedStatus] = []
        for row in self._db.execute(statement):
            name = " ".join(p for p in (row.first_name, row.last_name) if p)
            heard = row.point_at or row.start_at
            health = self._health(
                heard, dt.timedelta(minutes=GPS_LATE_MINUTES), dt.timedelta(minutes=GPS_SILENT_MINUTES)
            )
            what = row.title or row.activity_kind or f"Trip #{row.id}"
            if health == "OK":
                detail = f"{what}: GPS reporting."
            elif row.point_at is None:
                detail = f"{what}: no GPS point received since the trip started (location off or app closed?)."
            else:
                detail = f"{what}: no GPS point for over {GPS_LATE_MINUTES} minutes (location off or app closed?)."
            out.append(
                FeedStatus(
                    source="Trip GPS",
                    name=name,
                    last_received_at=heard,
                    health=health,
                    detail=detail,
                    responsible=name,
                )
            )
        return out
