# ruff: noqa: E501
"""Pre-sales reports: funnel, pipeline, win and loss, targets, activities and the tracking views.

Everything is read from the records the other screens keep (leads, deals, activities, check-ins, trips, orders);
nothing is stored for the reports except the daily pipeline snapshot used for the trend line. A report shows what
the user may see: a salesperson their own work, a manager the branches and brands they work in.
"""

from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, case, exists, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from trishul_api.auth import CurrentUser
from trishul_api.common.concurrency import check_row_version
from trishul_api.common.errors import ApiError, Forbidden, NotFound
from trishul_api.db.models import (
    Competitor,
    Customer,
    Employee,
    Lead,
    LeadSource,
    LocationCheck,
    LookupValue,
    MachineModel,
    Opportunity,
    PipelineSnapshot,
    Principal,
    SalesActivity,
    SalesOrder,
    SalesTarget,
    SopStage,
    TrackableActivity,
    TrkTrip,
    TrkTripGpsPoint,
)
from trishul_api.modules.presales.common import (
    TARGET_MANAGE,
    TRACKING_VIEW_TEAM,
    err,
    now,
    require,
    sales_team_employee_ids,
    visible_activities,
    visible_leads,
    visible_opportunities,
)
from trishul_api.modules.presales.report_schemas import (
    ActivityRow,
    FunnelReport,
    FunnelStep,
    MonthQuery,
    Overview,
    PeriodQuery,
    PipelineReport,
    PipelineStageRow,
    PipelineTrendPoint,
    ReasonRow,
    SourceRow,
    TargetIn,
    TargetOut,
    TeamTodayRow,
    Tile,
    TravelRow,
    VisitCheckReport,
    VisitCheckRow,
    WinLossReport,
)
from trishul_api.modules.trk.constants import IN_PROGRESS

ZERO = Decimal(0)
LATE_CHECK_IN = timedelta(minutes=30)
TREND_DAYS = 30
FIELD_TYPES = ("Visit", "Demo", "Meeting")
_EFFECTIVE_KM = func.coalesce(TrkTrip.adjusted_distance_km, TrkTrip.map_distance_km, TrkTrip.gps_distance_km)


def _name(first: Any, last: Any) -> Any:
    return func.trim(first + " " + func.coalesce(last, ""))


def _pct(part: Decimal | int, whole: Decimal | int) -> Decimal | None:
    if not whole:
        return None
    return (Decimal(part) * 100 / Decimal(whole)).quantize(Decimal("0.1"))


def _bounds(query: PeriodQuery) -> tuple[date, date, datetime, datetime]:
    today = date.today()
    start = query.from_date or today.replace(day=1)
    end = query.to_date or today
    if end < start:
        raise err("toDate", "The end date is before the start date.")
    return start, end, datetime.combine(start, time.min), datetime.combine(end + timedelta(days=1), time.min)


def _month(day: date | None) -> date:
    return (day or date.today()).replace(day=1)


def _next_month(first: date) -> date:
    return (first.replace(day=28) + timedelta(days=4)).replace(day=1)


class ReportService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    # ------------------------------------------------------------------ helpers

    def _team(self) -> bool:
        return self._actor.can(TRACKING_VIEW_TEAM)

    def _employee_filter(self, employee_id: int | None, *, team: bool) -> int | None:
        """A user who may not see the team gets their own figures, whatever was asked."""
        if not team:
            return self._actor.employee_id if self._actor.employee_id is not None else -1
        return employee_id

    def _deal_conditions(self, query: PeriodQuery) -> list[Any]:
        conditions = list(visible_opportunities(self._actor))
        if query.branch_id is not None:
            conditions.append(Opportunity.branch_id == query.branch_id)
        if query.principal_id is not None:
            conditions.append(Opportunity.principal_id == query.principal_id)
        if query.employee_id is not None and self._actor.can("pre.opportunity.view.team"):
            conditions.append(Opportunity.salesperson_employee_id == query.employee_id)
        return conditions

    # ------------------------------------------------------------------ funnel

    def funnel(self, query: PeriodQuery) -> FunnelReport:
        start, end, lo, hi = _bounds(query)
        lead_conditions = [*visible_leads(self._actor), Lead.created_at >= lo, Lead.created_at < hi]
        if query.branch_id is not None:
            lead_conditions.append(Lead.branch_id == query.branch_id)
        if query.principal_id is not None:
            lead_conditions.append(Lead.principal_id == query.principal_id)
        counts = dict(
            self._db.execute(select(Lead.status, func.count()).where(*lead_conditions).group_by(Lead.status)).all()
        )
        total = sum(counts.values())
        contacted = total - counts.get("New", 0)
        qualified = counts.get("Qualified", 0) + counts.get("Converted", 0)

        deals = self._deal_conditions(query)
        created = (
            self._db.scalar(
                select(func.count())
                .select_from(Opportunity)
                .where(*deals, Opportunity.created_at >= lo, Opportunity.created_at < hi)
            )
            or 0
        )
        closed = dict(
            self._db.execute(
                select(Opportunity.status, func.count())
                .where(*deals, Opportunity.closed_at >= lo, Opportunity.closed_at < hi)
                .group_by(Opportunity.status)
            ).all()
        )
        won, lost = closed.get("Won", 0), closed.get("Lost", 0)

        won_deal = func.count(func.distinct(case((Opportunity.status == "Won", Opportunity.id))))
        source_rows = self._db.execute(
            select(
                LeadSource.name,
                func.count(func.distinct(Lead.id)),
                func.count(func.distinct(case((Lead.status == "Converted", Lead.id)))),
                won_deal,
                func.count(func.distinct(case((Lead.status == "Lost", Lead.id)))),
            )
            .select_from(Lead)
            .join(LeadSource, LeadSource.id == Lead.lead_source_id)
            .outerjoin(Opportunity, Opportunity.lead_id == Lead.id)
            .where(*lead_conditions)
            .group_by(LeadSource.name)
            .order_by(func.count(func.distinct(Lead.id)).desc())
        ).all()
        return FunnelReport(
            from_date=start,
            to_date=end,
            steps=[
                FunnelStep(label="Leads captured", count=total),
                FunnelStep(label="Contacted", count=contacted),
                FunnelStep(label="Qualified", count=qualified),
                FunnelStep(label="Deals created", count=created),
                FunnelStep(label="Deals won", count=won),
                FunnelStep(label="Deals lost", count=lost),
            ],
            lead_to_deal_pct=_pct(created, total),
            deal_to_won_pct=_pct(won, created),
            by_source=[SourceRow(source_name=n, leads=a, converted=b, won=c, lost=d) for n, a, b, c, d in source_rows],
        )

    # ------------------------------------------------------------------ pipeline

    def pipeline(self, query: PeriodQuery) -> PipelineReport:
        conditions = self._deal_conditions(query)
        rows = self._db.execute(
            select(
                Opportunity.status,
                Opportunity.estimated_value,
                Opportunity.probability_pct,
                Opportunity.stage_entered_at,
                SopStage.sequence,
                SopStage.name,
                SopStage.expected_days,
            )
            .outerjoin(SopStage, SopStage.id == Opportunity.current_sop_stage_id)
            .where(*conditions, Opportunity.status.in_(("Open", "On hold")))
        ).all()
        stamp = now()
        stages: dict[int, dict[str, Any]] = {}
        on_hold = 0
        for status, value, probability, entered, sequence, name, allowed in rows:
            if status == "On hold":
                on_hold += 1
                continue
            bucket = stages.setdefault(
                sequence or 0,
                {"name": name or "No stage", "deals": 0, "value": ZERO, "weighted": ZERO, "age": [], "late": 0},
            )
            amount = value or ZERO
            bucket["deals"] += 1
            bucket["value"] += amount
            bucket["weighted"] += amount * (probability or ZERO) / 100
            if entered is not None:
                days = max((stamp - entered).days, 0)
                bucket["age"].append(days)
                if allowed is not None and days > allowed:
                    bucket["late"] += 1
        stage_rows = [
            PipelineStageRow(
                sequence=seq,
                stage_name=b["name"],
                deals=b["deals"],
                value=b["value"],
                weighted_value=b["weighted"].quantize(Decimal("0.01")),
                average_days=(Decimal(sum(b["age"])) / len(b["age"])).quantize(Decimal("0.1")) if b["age"] else None,
                late=b["late"],
            )
            for seq, b in sorted(stages.items())
        ]
        return PipelineReport(
            total_deals=sum(r.deals for r in stage_rows),
            total_value=sum((r.value for r in stage_rows), ZERO),
            total_weighted=sum((r.weighted_value for r in stage_rows), ZERO),
            late_deals=sum(r.late for r in stage_rows),
            on_hold=on_hold,
            stages=stage_rows,
            trend=self._trend(query),
        )

    def _trend(self, query: PeriodQuery) -> list[PipelineTrendPoint]:
        since = date.today() - timedelta(days=TREND_DAYS)
        statement = (
            select(
                PipelineSnapshot.snapshot_date,
                func.sum(PipelineSnapshot.opportunity_count),
                func.sum(PipelineSnapshot.pipeline_value),
                func.sum(func.coalesce(PipelineSnapshot.weighted_value, 0)),
            )
            .where(PipelineSnapshot.snapshot_date >= since)
            .group_by(PipelineSnapshot.snapshot_date)
            .order_by(PipelineSnapshot.snapshot_date)
        )
        if self._actor.branch_ids is not None:
            statement = statement.where(PipelineSnapshot.branch_id.in_(self._actor.branch_ids))
        if self._actor.principal_ids is not None:
            statement = statement.where(PipelineSnapshot.principal_id.in_(self._actor.principal_ids))
        if not self._actor.can("pre.opportunity.view.team"):
            statement = statement.where(PipelineSnapshot.salesperson_employee_id == (self._actor.employee_id or -1))
        elif query.employee_id is not None:
            statement = statement.where(PipelineSnapshot.salesperson_employee_id == query.employee_id)
        if query.branch_id is not None:
            statement = statement.where(PipelineSnapshot.branch_id == query.branch_id)
        if query.principal_id is not None:
            statement = statement.where(PipelineSnapshot.principal_id == query.principal_id)
        return [
            PipelineTrendPoint(
                snapshot_date=d, deals=int(n or 0), value=Decimal(v or 0), weighted_value=Decimal(w or 0)
            )
            for d, n, v, w in self._db.execute(statement)
        ]

    # ------------------------------------------------------------------ win and loss

    def win_loss(self, query: PeriodQuery) -> WinLossReport:
        start, end, lo, hi = _bounds(query)
        value = func.coalesce(SalesOrder.total, Opportunity.estimated_value, 0)
        base = (
            select(Opportunity.id, Opportunity.status, value.label("value"), Opportunity.created_at, Opportunity.closed_at,
                   Opportunity.lost_reason_lookup_id, Opportunity.lost_to_competitor_id)
            .outerjoin(SalesOrder, SalesOrder.id == Opportunity.won_sales_order_id)
            .where(*self._deal_conditions(query), Opportunity.closed_at >= lo, Opportunity.closed_at < hi,
                   Opportunity.status.in_(("Won", "Lost")))
        )  # fmt: skip
        rows = self._db.execute(base).all()
        won = [r for r in rows if r.status == "Won"]
        lost = [r for r in rows if r.status == "Lost"]
        reasons = dict(self._db.execute(select(LookupValue.id, LookupValue.label)).all())
        competitors = dict(self._db.execute(select(Competitor.id, Competitor.name)).all())

        def group(items: list[Any], key: Any, names: dict[int, str], blank: str) -> list[ReasonRow]:
            acc: dict[str, list[Decimal]] = defaultdict(list)
            for r in items:
                acc[names.get(getattr(r, key), blank) if getattr(r, key) else blank].append(Decimal(r.value or 0))
            return sorted(
                (ReasonRow(name=n, deals=len(v), value=sum(v, ZERO)) for n, v in acc.items()),
                key=lambda x: (-x.deals, x.name),
            )

        days = [(r.closed_at - r.created_at).days for r in won if r.closed_at and r.created_at]
        return WinLossReport(
            from_date=start,
            to_date=end,
            won_deals=len(won),
            won_value=sum((Decimal(r.value or 0) for r in won), ZERO),
            lost_deals=len(lost),
            lost_value=sum((Decimal(r.value or 0) for r in lost), ZERO),
            win_rate_pct=_pct(len(won), len(won) + len(lost)),
            average_days_to_win=(Decimal(sum(days)) / len(days)).quantize(Decimal("0.1")) if days else None,
            lost_reasons=group(lost, "lost_reason_lookup_id", reasons, "No reason given"),
            lost_to=group(lost, "lost_to_competitor_id", competitors, "Nobody / not known"),
        )

    # ------------------------------------------------------------------ targets

    def targets(self, query: MonthQuery) -> list[TargetOut]:
        month = _month(query.month)
        owner = aliased(Employee)
        statement = (
            select(SalesTarget, _name(owner.first_name, owner.last_name), Principal.name, MachineModel.model_name)
            .join(owner, owner.id == SalesTarget.employee_id)
            .join(Principal, Principal.id == SalesTarget.principal_id)
            .outerjoin(MachineModel, MachineModel.id == SalesTarget.machine_model_id)
            .where(SalesTarget.is_active, SalesTarget.period_month == month)
            .order_by(owner.first_name, Principal.name)
        )
        if self._actor.branch_ids is not None:
            statement = statement.where(SalesTarget.branch_id.in_(self._actor.branch_ids))
        if self._actor.principal_ids is not None:
            statement = statement.where(SalesTarget.principal_id.in_(self._actor.principal_ids))
        if not self._actor.can(TARGET_MANAGE, TRACKING_VIEW_TEAM):
            statement = statement.where(SalesTarget.employee_id == (self._actor.employee_id or -1))
        elif query.employee_id is not None:
            statement = statement.where(SalesTarget.employee_id == query.employee_id)
        if query.principal_id is not None:
            statement = statement.where(SalesTarget.principal_id == query.principal_id)
        out: list[TargetOut] = []
        for target, employee, brand, model in self._db.execute(statement):
            units, amount = self._achieved(target, month)
            out.append(
                TargetOut(
                    id=target.id, employee_id=target.employee_id, employee_name=employee, principal_id=target.principal_id,
                    principal_name=brand, machine_model_id=target.machine_model_id, machine_model_name=model,
                    period_month=target.period_month, target_units=target.target_units, target_value=target.target_value,
                    actual_units=units, actual_value=amount,
                    units_pct=_pct(units, target.target_units or 0), value_pct=_pct(amount, target.target_value or 0),
                    row_version=target.row_version,
                )
            )  # fmt: skip
        return out

    def _achieved(self, target: SalesTarget, month: date) -> tuple[int, Decimal]:
        """What the salesperson won in the month for this brand (and model): units and rupees."""
        value = func.coalesce(SalesOrder.total, Opportunity.estimated_value, 0)
        statement = (
            select(func.coalesce(func.sum(Opportunity.quantity), 0), func.coalesce(func.sum(value), 0))
            .select_from(Opportunity)
            .outerjoin(SalesOrder, SalesOrder.id == Opportunity.won_sales_order_id)
            .where(
                Opportunity.is_active,
                Opportunity.status == "Won",
                Opportunity.salesperson_employee_id == target.employee_id,
                Opportunity.principal_id == target.principal_id,
                Opportunity.closed_at >= datetime.combine(month, time.min),
                Opportunity.closed_at < datetime.combine(_next_month(month), time.min),
            )
        )
        if target.machine_model_id is not None:
            statement = statement.where(Opportunity.machine_model_id == target.machine_model_id)
        units, amount = self._db.execute(statement).one()
        return int(units or 0), Decimal(amount or 0)

    def set_target(self, data: TargetIn) -> TargetOut:
        require(self._actor, TARGET_MANAGE, "Setting targets needs the target permission.")
        employee = self._db.get(Employee, data.employee_id)
        if employee is None or not employee.is_active:
            raise err("employeeId", "That employee is not active.")
        branch_id = data.branch_id or employee.branch_id
        if branch_id is None or not self._actor.can_use_branch(branch_id):
            raise err("branchId", "You can't set targets for that branch.")
        if self._db.get(Principal, data.principal_id) is None or not self._actor.can_see_principal(data.principal_id):
            raise err("principalId", "You can't use that brand.")
        if data.machine_model_id is not None:
            model = self._db.get(MachineModel, data.machine_model_id)
            if model is None or model.principal_id != data.principal_id:
                raise err("machineModelId", "Choose a model of that brand.")
        month = _month(data.period_month)
        existing = self._db.scalar(
            select(SalesTarget).where(
                SalesTarget.employee_id == data.employee_id,
                SalesTarget.principal_id == data.principal_id,
                SalesTarget.period_month == month,
                SalesTarget.machine_model_id.is_(None)
                if data.machine_model_id is None
                else SalesTarget.machine_model_id == data.machine_model_id,
            )
        )
        if existing is None:
            existing = SalesTarget(
                employee_id=data.employee_id, principal_id=data.principal_id, branch_id=branch_id,
                period_month=month, machine_model_id=data.machine_model_id, created_by_user_id=self._actor.id,
            )  # fmt: skip
            self._db.add(existing)
        else:
            existing.updated_at, existing.updated_by_user_id = now(), self._actor.id
        existing.target_units, existing.target_value, existing.is_active = data.target_units, data.target_value, True
        self._save("The target could not be saved.")
        return next(t for t in self.targets(MonthQuery(month=month)) if t.id == existing.id)

    def delete_target(self, target_id: int, expected: bytes) -> None:
        require(self._actor, TARGET_MANAGE, "Removing a target needs the target permission.")
        target = self._db.get(SalesTarget, target_id)
        if target is None or not target.is_active:
            raise NotFound("No such target.")
        if target.branch_id is not None and not self._actor.can_use_branch(target.branch_id):
            raise Forbidden("That target belongs to a branch you can't use.")
        check_row_version(target.row_version, expected)
        target.is_active = False
        target.updated_at, target.updated_by_user_id = now(), self._actor.id
        self._save("The target could not be removed.")

    # ------------------------------------------------------------------ activities

    def activities(self, query: PeriodQuery) -> list[ActivityRow]:
        _, _, lo, hi = _bounds(query)
        team = self._actor.can("pre.activity.view.team")
        wanted = self._employee_filter(query.employee_id, team=team)
        when = func.coalesce(SalesActivity.planned_at, SalesActivity.created_at)
        statement = select(SalesActivity).where(*visible_activities(self._actor), when >= lo, when < hi)
        if wanted is not None:
            statement = statement.where(SalesActivity.employee_id == wanted)
        rows: dict[int, dict[str, Any]] = {}

        def row(employee_id: int) -> dict[str, Any]:
            return rows.setdefault(
                employee_id,
                {
                    "Call": 0,
                    "Visit": 0,
                    "Demo": 0,
                    "Meeting": 0,
                    "msg": 0,
                    "done": 0,
                    "open": 0,
                    "overdue": 0,
                    "leads": 0,
                    "deals": 0,
                    "won": 0,
                },
            )

        for activity in self._db.scalars(statement):
            r = row(activity.employee_id)
            if activity.activity_type in ("Call", "Visit", "Demo", "Meeting"):
                r[activity.activity_type] += 1
            else:
                r["msg"] += 1
            if activity.ended_at is not None:
                r["done"] += 1
            else:
                r["open"] += 1
        later = aliased(SalesActivity)
        overdue = self._db.execute(
            select(SalesActivity.employee_id, func.count())
            .where(
                *visible_activities(self._actor),
                SalesActivity.ended_at.is_not(None),
                SalesActivity.next_follow_up_at < now(),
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
            .group_by(SalesActivity.employee_id)
        )
        for employee_id, n in overdue:
            if wanted is None or employee_id == wanted:
                row(employee_id)["overdue"] = n
        lead_statement = (
            select(Lead.assigned_to_employee_id, func.count())
            .where(
                *visible_leads(self._actor),
                Lead.created_at >= lo,
                Lead.created_at < hi,
                Lead.assigned_to_employee_id.is_not(None),
            )
            .group_by(Lead.assigned_to_employee_id)
        )
        for employee_id, n in self._db.execute(lead_statement):
            if wanted is None or employee_id == wanted:
                row(employee_id)["leads"] = n
        for employee_id, created, won in self._db.execute(
            select(
                Opportunity.salesperson_employee_id,
                func.sum(case((and_(Opportunity.created_at >= lo, Opportunity.created_at < hi), 1), else_=0)),
                func.sum(
                    case(
                        (and_(Opportunity.status == "Won", Opportunity.closed_at >= lo, Opportunity.closed_at < hi), 1),
                        else_=0,
                    )
                ),
            )
            .where(*visible_opportunities(self._actor))
            .group_by(Opportunity.salesperson_employee_id)
        ):
            if wanted is None or employee_id == wanted:
                r = row(employee_id)
                r["deals"], r["won"] = int(created or 0), int(won or 0)
        # Only the sales team is listed: a manager or admin who logs activities is not a salesperson.
        team_ids = set(self._db.scalars(sales_team_employee_ids()))
        rows = {eid: r for eid, r in rows.items() if eid in team_ids}
        names = dict(
            self._db.execute(
                select(Employee.id, _name(Employee.first_name, Employee.last_name)).where(Employee.id.in_(rows or [0]))
            ).all()
        )
        return sorted(
            (
                ActivityRow(
                    employee_id=eid, employee_name=names.get(eid, "?"), calls=r["Call"], visits=r["Visit"], demos=r["Demo"],
                    meetings=r["Meeting"], messages=r["msg"], completed=r["done"], still_planned=r["open"],
                    follow_ups_overdue=r["overdue"], leads_captured=r["leads"], deals_created=r["deals"], deals_won=r["won"],
                )
                for eid, r in rows.items()
            ),
            key=lambda x: x.employee_name,
        )  # fmt: skip

    # ------------------------------------------------------------------ tracking

    def visit_checks(self, query: PeriodQuery) -> VisitCheckReport:
        """Planned visits against what the phone proved: checked in, where, when, with a real location."""
        _, _, lo, hi = _bounds(query)
        wanted = self._employee_filter(query.employee_id, team=self._team())
        first_check = (
            select(func.min(LocationCheck.id))
            .where(LocationCheck.sales_activity_id == SalesActivity.id, LocationCheck.check_type == "Check in")
            .correlate(SalesActivity)
            .scalar_subquery()
        )
        owner = aliased(Employee)
        statement = (
            select(
                SalesActivity,
                _name(owner.first_name, owner.last_name),
                Lead.prospect_name,
                Customer.name,
                LocationCheck,
            )
            .join(owner, owner.id == SalesActivity.employee_id)
            .outerjoin(Lead, Lead.id == SalesActivity.lead_id)
            .outerjoin(Customer, Customer.id == SalesActivity.customer_id)
            .outerjoin(LocationCheck, LocationCheck.id == first_check)
            .where(
                *visible_activities(self._actor),
                SalesActivity.activity_type.in_(FIELD_TYPES),
                SalesActivity.employee_id.in_(sales_team_employee_ids()),
                func.coalesce(SalesActivity.planned_at, SalesActivity.created_at) >= lo,
                func.coalesce(SalesActivity.planned_at, SalesActivity.created_at) < hi,
            )
            .order_by(func.coalesce(SalesActivity.planned_at, SalesActivity.created_at).desc())
            .limit(1000)
        )
        if wanted is not None:
            statement = statement.where(SalesActivity.employee_id == wanted)
        stamp = now()
        rows: list[VisitCheckRow] = []
        for activity, employee, prospect, customer, check in self._db.execute(statement):
            flags: list[str] = []
            if check is None:
                if activity.ended_at is not None:
                    flags.append("noCheckIn")
                elif (
                    activity.started_at is None
                    and activity.planned_at
                    and activity.planned_at < stamp - timedelta(days=1)
                ):
                    flags.append("missed")
            else:
                if check.is_within_geofence is False:
                    flags.append("outsideGeofence")
                if check.is_within_geofence is None:
                    flags.append("noTarget")
                if check.is_mock_location:
                    flags.append("mockLocation")
                if activity.planned_at and check.captured_at > activity.planned_at + LATE_CHECK_IN:
                    flags.append("late")
            rows.append(
                VisitCheckRow(
                    activity_id=activity.id, employee_id=activity.employee_id, employee_name=employee,
                    activity_type=activity.activity_type, subject=prospect or customer or "—",
                    planned_at=activity.planned_at, started_at=activity.started_at, ended_at=activity.ended_at,
                    checked_in_at=check.captured_at if check else None,
                    distance_from_target_m=check.distance_from_target_m if check else None,
                    is_within_geofence=check.is_within_geofence if check else None,
                    is_mock_location=bool(check and check.is_mock_location), flags=flags,
                )
            )  # fmt: skip
        return VisitCheckReport(
            rows=rows,
            visits=len(rows),
            verified=sum(1 for r in rows if r.checked_in_at is not None and not r.flags),
            flagged=sum(1 for r in rows if r.flags),
        )

    def travel(self, query: PeriodQuery) -> list[TravelRow]:
        """Kilometres and time on trips made for sales activities."""
        _, _, lo, hi = _bounds(query)
        wanted = self._employee_filter(query.employee_id, team=self._team())
        statement = (
            select(
                TrkTrip.employee_id,
                _name(Employee.first_name, Employee.last_name),
                func.count(),
                func.coalesce(func.sum(_EFFECTIVE_KM), 0),
                func.coalesce(func.sum(TrkTrip.duration_minutes), 0),
            )
            .join(TrackableActivity, TrackableActivity.id == TrkTrip.trackable_activity_id)
            .join(Employee, Employee.id == TrkTrip.employee_id)
            .where(
                TrackableActivity.module_code == "PRE",
                TrkTrip.start_at >= lo,
                TrkTrip.start_at < hi,
                TrkTrip.is_active,
                TrkTrip.employee_id.in_(sales_team_employee_ids()),
            )
            .group_by(TrkTrip.employee_id, Employee.first_name, Employee.last_name)
            .order_by(Employee.first_name)
        )
        if self._actor.branch_ids is not None:
            statement = statement.where(Employee.branch_id.in_(self._actor.branch_ids))
        if wanted is not None:
            statement = statement.where(TrkTrip.employee_id == wanted)
        return [
            TravelRow(
                employee_id=e,
                employee_name=n,
                trips=t,
                distance_km=Decimal(km or 0).quantize(Decimal("0.1")),
                minutes=int(m or 0),
            )
            for e, n, t, km, m in self._db.execute(statement)
        ]

    def team_today(self) -> list[TeamTodayRow]:
        """Where each salesperson is now: on a trip, at a customer, idle; and how today's visits are going."""
        require(self._actor, TRACKING_VIEW_TEAM, "Seeing where the team is needs the tracking permission.")
        today = datetime.combine(date.today(), time.min)
        tomorrow = today + timedelta(days=1)
        people = self._db.execute(
            select(Employee.id, _name(Employee.first_name, Employee.last_name))
            .where(
                Employee.is_active,
                Employee.id.in_(sales_team_employee_ids()),
                or_(
                    Employee.id.in_(
                        select(SalesActivity.employee_id).where(
                            SalesActivity.is_active,
                            SalesActivity.planned_at >= today,
                            SalesActivity.planned_at < tomorrow,
                        )
                    ),
                    Employee.id.in_(
                        select(TrkTrip.employee_id).where(TrkTrip.start_at >= today, TrkTrip.start_at < tomorrow)
                    ),
                    Employee.id.in_(select(LocationCheck.employee_id).where(LocationCheck.captured_at >= today)),
                ),
                *([Employee.branch_id.in_(self._actor.branch_ids)] if self._actor.branch_ids is not None else []),
            )
            .order_by(Employee.first_name)
        ).all()
        out: list[TeamTodayRow] = []
        for employee_id, name in people:
            planned = self._db.scalar(
                select(func.count()).select_from(SalesActivity).where(
                    SalesActivity.employee_id == employee_id, SalesActivity.is_active,
                    SalesActivity.planned_at >= today, SalesActivity.planned_at < tomorrow,
                )
            ) or 0  # fmt: skip
            done = self._db.scalar(
                select(func.count()).select_from(SalesActivity).where(
                    SalesActivity.employee_id == employee_id, SalesActivity.is_active,
                    SalesActivity.ended_at >= today, SalesActivity.ended_at < tomorrow,
                )
            ) or 0  # fmt: skip
            last_check = self._db.scalars(
                select(LocationCheck).where(LocationCheck.employee_id == employee_id, LocationCheck.captured_at >= today)
                .order_by(LocationCheck.captured_at.desc(), LocationCheck.id.desc()).limit(1)
            ).first()  # fmt: skip
            trip = self._db.scalars(
                select(TrkTrip).where(TrkTrip.employee_id == employee_id, TrkTrip.start_at >= today, TrkTrip.is_active)
                .order_by(TrkTrip.start_at.desc()).limit(1)
            ).first()  # fmt: skip
            point = (
                self._db.scalars(
                    select(TrkTripGpsPoint)
                    .where(TrkTripGpsPoint.trip_id == trip.id)
                    .order_by(TrkTripGpsPoint.recorded_at.desc())
                    .limit(1)
                ).first()
                if trip
                else None
            )
            if trip is not None and trip.status == IN_PROGRESS:
                state = "On a trip"
            elif last_check is not None and last_check.check_type == "Check in":
                state = "At the customer"
            elif planned or done or trip is not None or last_check is not None:
                state = "Idle"
            else:
                state = "Not started"
            seen = [(p.recorded_at, p.latitude, p.longitude, p.battery_pct) for p in [point] if p] + [
                (c.captured_at, c.latitude, c.longitude, None) for c in [last_check] if c
            ]
            latest = max(seen, key=lambda s: s[0], default=None)
            out.append(
                TeamTodayRow(
                    employee_id=employee_id, employee_name=name, state=state, planned_today=planned, done_today=done,
                    last_seen_at=latest[0] if latest else None, last_latitude=latest[1] if latest else None,
                    last_longitude=latest[2] if latest else None, battery_pct=latest[3] if latest else None,
                )
            )  # fmt: skip
        return out

    # ------------------------------------------------------------------ overview

    def overview(self) -> Overview:
        month = _month(None)
        period = PeriodQuery(from_date=month)
        funnel = self.funnel(period)
        pipeline = self.pipeline(PeriodQuery())
        win = self.win_loss(period)
        targets = self.targets(MonthQuery(month=month))
        goal = sum((t.target_value or ZERO for t in targets), ZERO)
        got = sum((t.actual_value for t in targets if t.target_value), ZERO)
        overdue = sum(r.follow_ups_overdue for r in self.activities(PeriodQuery(from_date=month - timedelta(days=365))))
        tiles = [
            Tile(
                label="Leads this month", value=str(funnel.steps[0].count), detail=f"{funnel.steps[2].count} qualified"
            ),
            Tile(label="Open deals", value=str(pipeline.total_deals), detail=f"worth Rs {pipeline.total_value:,.0f}"),
            Tile(
                label="Late deals",
                value=str(pipeline.late_deals),
                detail="over their stage allowance",
                tone="bad" if pipeline.late_deals else "good",
            ),
            Tile(
                label="Won this month",
                value=str(win.won_deals),
                detail=f"Rs {win.won_value:,.0f}",
                tone="good" if win.won_deals else "neutral",
            ),
            Tile(
                label="Target reached",
                value=f"{_pct(got, goal)}%" if goal else "—",
                detail=f"Rs {got:,.0f} of Rs {goal:,.0f}" if goal else "No value targets set",
            ),
            Tile(
                label="Follow-ups overdue",
                value=str(overdue),
                detail="nobody has followed up yet",
                tone="bad" if overdue else "good",
            ),
        ]
        return Overview(month=month, tiles=tiles)

    def _save(self, message: str) -> None:
        try:
            self._db.flush()
            self._db.commit()
        except IntegrityError as error:
            self._db.rollback()
            raise ApiError(message) from error
