# ruff: noqa: E501
"""Sales performance: effort (input), results (output) and quality (ratings) of each salesperson, side by side.

The dashboard never judges a salesperson on the number of tasks alone: the same row shows what came of the work
(leads, qualified leads, deals, quotations, orders and rupees from the sales and accounts records) and how good it
looks (the lead, deal and activity-performance ratings). The analysis answers the questions that follow from it: who
brings the best leads, whether the high-rated deals are the ones that close, which kind of task produces leads that
turn into deals, and where each person falls behind the team.

Records are read through the same visibility rules as the other pre-sales screens: a salesperson sees their own row,
a manager with pre.performance.view the team.
"""

from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.db.models import (
    Branch,
    Customer,
    Employee,
    EntityRating,
    Lead,
    Opportunity,
    OpportunityStageLog,
    PerformanceRating,
    Quotation,
    SalesActivity,
    SalesOrder,
    TaskCategory,
    TaskType,
)
from trishul_api.modules.presales.common import (
    PERFORMANCE_VIEW,
    err,
    sales_team_employee_ids,
    visible_activities,
    visible_leads,
    visible_opportunities,
)
from trishul_api.modules.presales.performance_schemas import (
    DealStarRow,
    DrillQuery,
    DrillResult,
    DrillRow,
    Insight,
    PerformanceDashboard,
    PerformanceQuery,
    PerformanceRow,
    RatingAnalysis,
    StarRow,
    YieldRow,
)

ZERO = Decimal(0)
MIN_SAMPLE = 3
CALL_TYPES = ("Call", "WhatsApp", "Email")
MEETING_TYPES = ("Visit", "Demo", "Meeting")
FOLLOW_UP_CODES = ("LEAD_FOLLOW_UP", "QUOTATION_FOLLOW_UP")
STAGES = (
    ("Lead qualification", "A lead becomes a qualified lead"),
    ("Opportunity creation", "A qualified lead becomes a deal"),
    ("Quotation", "A deal gets a quotation"),
    ("Closing", "A deal is won rather than lost"),
)


def _pct(part: int | Decimal, whole: int | Decimal) -> Decimal | None:
    return (Decimal(part) * 100 / Decimal(whole)).quantize(Decimal("0.1")) if whole else None


def _avg(values: list[int]) -> Decimal | None:
    return (Decimal(sum(values)) / len(values)).quantize(Decimal("0.1")) if values else None


def _status_of(today: date) -> Any:
    """A task's status in Python: the same rule as the database expression (common.task_status)."""

    def status(a: SalesActivity) -> str:
        if a.ended_at:
            return "Completed"
        if a.planned_at and a.planned_at.date() < today:
            return "Overdue"
        return "In Progress" if a.started_at else "Pending"

    return status


class PerformanceService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    # ------------------------------------------------------------------ the filters

    def _team(self) -> bool:
        return self._actor.can(PERFORMANCE_VIEW)

    def _range(self, q: PerformanceQuery) -> tuple[date, date, datetime, datetime]:
        today = date.today()
        start, end = q.from_date or today.replace(day=1), q.to_date or today
        if end < start:
            raise err("toDate", "The end date is before the start date.")
        return start, end, datetime.combine(start, time.min), datetime.combine(end + timedelta(days=1), time.min)

    def _employee(self, q: PerformanceQuery) -> int | None:
        if not self._team():
            return self._actor.employee_id if self._actor.employee_id is not None else -1
        return q.employee_id

    def _leads(self, q: PerformanceQuery, lo: datetime, hi: datetime) -> list[tuple[Lead, int | None]]:
        statement = (
            select(Lead, EntityRating.stars)
            .join(Branch, Branch.id == Lead.branch_id)
            .outerjoin(EntityRating, (EntityRating.subject == "Lead") & (EntityRating.entity_id == Lead.id))
            .where(*visible_leads(self._actor), Lead.created_at >= lo, Lead.created_at < hi)
        )
        employee = self._employee(q)
        if employee is not None:
            statement = statement.where(Lead.assigned_to_employee_id == employee)
        if q.branch_id is not None:
            statement = statement.where(Lead.branch_id == q.branch_id)
        if q.region_id is not None:
            statement = statement.where(Branch.region_id == q.region_id)
        if q.lead_source_id is not None:
            statement = statement.where(Lead.lead_source_id == q.lead_source_id)
        if q.lead_stars is not None:
            statement = statement.where(EntityRating.stars == q.lead_stars)
        if q.result == "Won":
            statement = statement.where(Lead.status == "Converted")
        elif q.result == "Lost":
            statement = statement.where(Lead.status == "Lost")
        elif q.result == "Pending":
            statement = statement.where(Lead.status.in_(("New", "Contacted", "Qualified")))
        return [(lead, stars) for lead, stars in self._db.execute(statement.limit(5000))]

    def _opportunities(
        self, q: PerformanceQuery, lo: datetime, hi: datetime
    ) -> list[tuple[Opportunity, int | None, Decimal]]:
        """Deals created or closed in the range, with their rating and their worth (the order total once won)."""
        value = func.coalesce(SalesOrder.total, Opportunity.estimated_value, 0)
        statement = (
            select(Opportunity, EntityRating.stars, value)
            .join(Branch, Branch.id == Opportunity.branch_id)
            .outerjoin(SalesOrder, SalesOrder.id == Opportunity.won_sales_order_id)
            .outerjoin(Lead, Lead.id == Opportunity.lead_id)
            .outerjoin(
                EntityRating, (EntityRating.subject == "Opportunity") & (EntityRating.entity_id == Opportunity.id)
            )
            .where(
                *visible_opportunities(self._actor),
                or_(
                    (Opportunity.created_at >= lo) & (Opportunity.created_at < hi),
                    (Opportunity.closed_at >= lo) & (Opportunity.closed_at < hi),
                ),
            )
        )
        employee = self._employee(q)
        if employee is not None:
            statement = statement.where(Opportunity.salesperson_employee_id == employee)
        if q.branch_id is not None:
            statement = statement.where(Opportunity.branch_id == q.branch_id)
        if q.region_id is not None:
            statement = statement.where(Branch.region_id == q.region_id)
        if q.lead_source_id is not None:
            statement = statement.where(Lead.lead_source_id == q.lead_source_id)
        if q.opportunity_stars is not None:
            statement = statement.where(EntityRating.stars == q.opportunity_stars)
        if q.stage_id is not None:
            statement = statement.where(Opportunity.current_sop_stage_id == q.stage_id)
        if q.result in ("Won", "Lost"):
            statement = statement.where(Opportunity.status == q.result)
        elif q.result == "Pending":
            statement = statement.where(Opportunity.status.in_(("Open", "On hold")))
        return [(o, stars, Decimal(v or 0)) for o, stars, v in self._db.execute(statement.limit(5000))]

    def _tasks(
        self, q: PerformanceQuery, lo: datetime, hi: datetime
    ) -> list[tuple[SalesActivity, str | None, str | None]]:
        when = func.coalesce(SalesActivity.planned_at, SalesActivity.created_at)
        statement = (
            select(SalesActivity, TaskType.code, TaskCategory.code)
            .join(Employee, Employee.id == SalesActivity.employee_id)
            .join(Branch, Branch.id == Employee.branch_id)
            .outerjoin(TaskType, TaskType.id == SalesActivity.task_type_id)
            .outerjoin(TaskCategory, TaskCategory.id == TaskType.task_category_id)
            .outerjoin(Lead, Lead.id == SalesActivity.lead_id)
            .where(*visible_activities(self._actor), when >= lo, when < hi)
        )
        employee = self._employee(q)
        if employee is not None:
            statement = statement.where(SalesActivity.employee_id == employee)
        if q.branch_id is not None:
            statement = statement.where(Employee.branch_id == q.branch_id)
        if q.region_id is not None:
            statement = statement.where(Branch.region_id == q.region_id)
        if q.lead_source_id is not None:
            statement = statement.where(Lead.lead_source_id == q.lead_source_id)
        if q.activity_type is not None:
            statement = statement.where(SalesActivity.activity_type == q.activity_type)
        if q.task_type_id is not None:
            statement = statement.where(SalesActivity.task_type_id == q.task_type_id)
        return [(a, t, c) for a, t, c in self._db.execute(statement.limit(10000))]

    @staticmethod
    def _category(activity: SalesActivity, category: str | None) -> str:
        """Lead generation or opportunity development: the task type's category, else where the work was aimed."""
        return category or ("OPP_DEV" if activity.opportunity_id is not None else "LEAD_GEN")

    # ------------------------------------------------------------------ the dashboard

    def dashboard(self, q: PerformanceQuery) -> PerformanceDashboard:
        start, end, lo, hi = self._range(q)
        leads, deals, tasks = self._leads(q, lo, hi), self._opportunities(q, lo, hi), self._tasks(q, lo, hi)
        today = date.today()
        deal_ids = [o.id for o, _, _ in deals]
        quoted = defaultdict(set)  # deal id -> quotations sent in the range
        if deal_ids:
            for opp_id, quote_id in self._db.execute(
                select(Quotation.opportunity_id, Quotation.id).where(
                    Quotation.opportunity_id.in_(deal_ids),
                    Quotation.status != "Draft",
                    Quotation.created_at >= lo,
                    Quotation.created_at < hi,
                )
            ):
                quoted[opp_id].add(quote_id)
        progressed: set[int] = set()
        if deal_ids:
            progressed = set(
                self._db.scalars(
                    select(OpportunityStageLog.opportunity_id).where(
                        OpportunityStageLog.opportunity_id.in_(deal_ids),
                        OpportunityStageLog.from_stage_id.is_not(None),
                        OpportunityStageLog.changed_at >= lo,
                        OpportunityStageLog.changed_at < hi,
                    )
                )
            )
        # Only the sales team is measured: a manager or admin who logs tasks is not a salesperson.
        team_ids = set(self._db.scalars(sales_team_employee_ids()))
        tasks = [x for x in tasks if x[0].employee_id in team_ids]
        leads = [x for x in leads if x[0].assigned_to_employee_id is None or x[0].assigned_to_employee_id in team_ids]
        deals = [x for x in deals if x[0].salesperson_employee_id in team_ids]
        people: set[int] = {a.employee_id for a, _, _ in tasks}
        people |= {lead.assigned_to_employee_id for lead, _ in leads if lead.assigned_to_employee_id}
        people |= {o.salesperson_employee_id for o, _, _ in deals}
        names = dict(
            self._db.execute(
                select(Employee.id, func.trim(Employee.first_name + " " + func.coalesce(Employee.last_name, ""))).where(
                    Employee.id.in_(people or [0])
                )
            ).all()
        )
        month = date(end.year, end.month, 1)
        activity_stars = {
            e: s
            for e, s in self._db.execute(
                select(PerformanceRating.employee_id, PerformanceRating.stars).where(
                    PerformanceRating.period_month == month, PerformanceRating.employee_id.in_(people or [0])
                )
            )
        }

        def build(
            employee_id: int, name: str, mine_tasks: Any, mine_leads: Any, mine_deals: Any, stars: int | None
        ) -> PerformanceRow:
            created = [(a, t, c) for a, t, c in mine_tasks]
            done = [a for a, _, _ in created if a.ended_at is not None]
            status = _status_of(today)
            opp_new = [(o, s, v) for o, s, v in mine_deals if lo <= (o.created_at or lo) < hi]
            closed = [(o, s, v) for o, s, v in mine_deals if o.closed_at is not None and lo <= o.closed_at < hi]
            won = [x for x in closed if x[0].status == "Won"]
            lost = [x for x in closed if x[0].status == "Lost"]
            qualified = [lead for lead, _ in mine_leads if lead.status in ("Qualified", "Converted")]
            lead_stars = [s for _, s in mine_leads if s is not None]
            opp_stars = [s for _, s, _ in opp_new if s is not None]
            opportunities = len(opp_new)
            return PerformanceRow(
                employee_id=employee_id,
                employee_name=name,
                tasks_created=len(created),
                tasks_completed=len(done),
                tasks_pending=sum(1 for a, _, _ in created if status(a) in ("Pending", "In Progress")),
                tasks_overdue=sum(1 for a, _, _ in created if status(a) == "Overdue"),
                task_completion_pct=_pct(len(done), len(created)),
                lead_generation_tasks=sum(1 for a, _, c in created if self._category(a, c) == "LEAD_GEN"),
                opportunity_development_tasks=sum(1 for a, _, c in created if self._category(a, c) == "OPP_DEV"),
                calls=sum(1 for a, _, _ in created if a.activity_type in CALL_TYPES),
                meetings=sum(1 for a, _, _ in created if a.activity_type in MEETING_TYPES),
                follow_ups=sum(1 for a, t, _ in created if t in FOLLOW_UP_CODES or a.next_follow_up_at is not None),
                leads_generated=len(mine_leads),
                leads_qualified=len(qualified),
                opportunities_generated=opportunities,
                opportunities_progressed=len({o.id for o, _, _ in mine_deals if o.id in progressed}),
                quotations_submitted=sum(len(quoted.get(o.id, ())) for o, _, _ in mine_deals),
                orders_won=len(won),
                opportunities_lost=len(lost),
                estimated_value=sum((o.estimated_value or ZERO for o, _, _ in opp_new), ZERO),
                actual_sales_value=sum((v for _, _, v in won), ZERO),
                average_lead_rating=_avg(lead_stars),
                average_opportunity_rating=_avg(opp_stars),
                activity_rating=stars,
                tasks_per_opportunity=(Decimal(len(created)) / opportunities).quantize(Decimal("0.1"))
                if opportunities
                else None,
                lead_to_opportunity_pct=_pct(opportunities, len(mine_leads)),
                opportunity_to_order_pct=_pct(len(won), len(won) + len(lost)),
                weakest_stage=None,
            )

        rows = []
        for employee_id in sorted(people, key=lambda e: names.get(e, "")):
            rows.append(
                build(
                    employee_id, names.get(employee_id, "?"),
                    [x for x in tasks if x[0].employee_id == employee_id],
                    [x for x in leads if x[0].assigned_to_employee_id == employee_id],
                    [x for x in deals if x[0].salesperson_employee_id == employee_id],
                    activity_stars.get(employee_id),
                )
            )  # fmt: skip
        team = build(0, "Team", tasks, leads, deals, None)
        insights = self._insights(rows, team, quoted, deals, leads, lo, hi)
        weakest = {i.employee_id: i.text for i in insights if i.kind == "Needs improvement"}
        for row in rows:
            row.weakest_stage = weakest.get(row.employee_id)
        return PerformanceDashboard(from_date=start, to_date=end, rows=rows, team=team, insights=insights)

    def _stage_rates(self, row: PerformanceRow, quoted_deals: int, new_deals: int) -> dict[str, Decimal | None]:
        return {
            "Lead qualification": _pct(row.leads_qualified, row.leads_generated),
            "Opportunity creation": _pct(min(row.opportunities_generated, row.leads_qualified), row.leads_qualified),
            "Quotation": _pct(quoted_deals, new_deals),
            "Closing": _pct(row.orders_won, row.orders_won + row.opportunities_lost),
        }

    def _insights(
        self,
        rows: list[PerformanceRow],
        team: PerformanceRow,
        quoted: dict[int, set[int]],
        deals: Any,
        leads: Any,
        lo: datetime,
        hi: datetime,
    ) -> list[Insight]:
        out: list[Insight] = []
        sample_leads = {
            r.employee_id: sum(
                1 for lead, s in leads if lead.assigned_to_employee_id == r.employee_id and s is not None
            )
            for r in rows
        }
        sample_deals = {
            r.employee_id: sum(1 for o, s, _ in deals if o.salesperson_employee_id == r.employee_id and s is not None)
            for r in rows
        }
        best_leads = [
            r for r in rows if r.average_lead_rating is not None and sample_leads[r.employee_id] >= MIN_SAMPLE
        ]
        if best_leads:
            top = max(best_leads, key=lambda r: r.average_lead_rating or ZERO)
            out.append(
                Insight(
                    kind="Best lead quality",
                    employee_id=top.employee_id,
                    text=f"{top.employee_name}: {top.average_lead_rating}/5 over {sample_leads[top.employee_id]} rated leads",
                )
            )
        best_deals = [
            r for r in rows if r.average_opportunity_rating is not None and sample_deals[r.employee_id] >= MIN_SAMPLE
        ]
        if best_deals:
            top = max(best_deals, key=lambda r: r.average_opportunity_rating or ZERO)
            out.append(
                Insight(
                    kind="Best opportunity quality",
                    employee_id=top.employee_id,
                    text=f"{top.employee_name}: {top.average_opportunity_rating}/5 over {sample_deals[top.employee_id]} rated deals",
                )
            )
        new = [o for o, _, _ in deals if o.created_at is not None and lo <= o.created_at < hi]
        team_rates = self._stage_rates(team, sum(1 for o in new if quoted.get(o.id)), len(new))
        for r in rows:
            mine = [o for o in new if o.salesperson_employee_id == r.employee_id]
            rates = self._stage_rates(r, sum(1 for o in mine if quoted.get(o.id)), len(mine))
            gaps = []
            for stage, _ in STAGES:
                mine_rate, team_rate = rates[stage], team_rates[stage]
                if (
                    mine_rate is not None
                    and team_rate is not None
                    and team_rate - mine_rate >= 15
                    and self._enough(stage, r)
                ):
                    gaps.append((team_rate - mine_rate, stage, mine_rate, team_rate))
            if gaps:
                _, stage, mine_rate, team_rate = max(gaps)
                out.append(
                    Insight(
                        kind="Needs improvement",
                        employee_id=r.employee_id,
                        text=f"{r.employee_name}: {stage} {mine_rate}% (team {team_rate}%)",
                    )
                )
            if r.tasks_created >= 10 and r.opportunities_generated == 0:
                out.append(
                    Insight(
                        kind="Effort without results",
                        employee_id=r.employee_id,
                        text=f"{r.employee_name}: {r.tasks_created} tasks, no opportunity generated",
                    )
                )
        return out

    @staticmethod
    def _enough(stage: str, row: PerformanceRow) -> bool:
        base = {
            "Lead qualification": row.leads_generated,
            "Opportunity creation": row.leads_qualified,
            "Quotation": row.opportunities_generated,
            "Closing": row.orders_won + row.opportunities_lost,
        }
        return base[stage] >= MIN_SAMPLE

    # ------------------------------------------------------------------ rating analysis

    def rating_analysis(self, q: PerformanceQuery) -> RatingAnalysis:
        start, end, lo, hi = self._range(q)
        leads, deals, tasks = self._leads(q, lo, hi), self._opportunities(q, lo, hi), self._tasks(q, lo, hi)
        won_by_lead = {o.lead_id for o, _, _ in deals if o.status == "Won" and o.lead_id is not None}
        won_all = (
            set(
                self._db.scalars(
                    select(Opportunity.lead_id).where(
                        Opportunity.status == "Won", Opportunity.lead_id.in_([lead.id for lead, _ in leads] or [0])
                    )
                )
            )
            | won_by_lead
        )

        def label(stars: int | None) -> str:
            return str(stars) if stars else "Unrated"

        lead_rows = []
        for key in ("5", "4", "3", "2", "1", "Unrated"):
            group = [lead for lead, s in leads if label(s) == key]
            converted = [lead for lead in group if lead.status == "Converted"]
            won = [lead for lead in group if lead.id in won_all]
            lead_rows.append(
                StarRow(
                    stars=key,
                    leads=len(group),
                    qualified=sum(1 for lead in group if lead.status in ("Qualified", "Converted")),
                    converted=len(converted),
                    won=len(won),
                    converted_pct=_pct(len(converted), len(group)),
                    won_pct=_pct(len(won), len(group)),
                )
            )
        deal_rows = []
        for key in ("5", "4", "3", "2", "1", "Unrated"):
            group = [(o, v) for o, s, v in deals if label(s) == key]
            won = [(o, v) for o, v in group if o.status == "Won"]
            lost = [o for o, _ in group if o.status == "Lost"]
            deal_rows.append(
                DealStarRow(
                    stars=key,
                    deals=len(group),
                    open=sum(1 for o, _ in group if o.status in ("Open", "On hold")),
                    won=len(won),
                    lost=len(lost),
                    win_rate_pct=_pct(len(won), len(won) + len(lost)),
                    won_value=sum((v for _, v in won), ZERO),
                )
            )

        def rate(group: list[tuple[Opportunity, int | None, Decimal]]) -> Decimal | None:
            won = sum(1 for o, _, _ in group if o.status == "Won")
            lost = sum(1 for o, _, _ in group if o.status == "Lost")
            return _pct(won, won + lost)

        high = rate([d for d in deals if d[1] is not None and d[1] >= 4])
        low = rate([d for d in deals if d[1] is not None and d[1] <= 2])
        if high is None:
            answer = "Not enough closed, high-rated deals yet to say whether they convert."
        elif low is None:
            answer = f"High-rated deals (4-5 stars) are winning {high}% of those closed; there are no closed low-rated deals to compare."
        elif high > low:
            answer = f"Yes: high-rated deals win {high}% of those closed against {low}% for low-rated ones, so the ratings are predicting results."
        else:
            answer = f"Not yet: high-rated deals win {high}% against {low}% for low-rated ones, so the rating criteria may need adjusting."

        by_type: dict[str, dict[str, Any]] = {}
        by_task: dict[str, dict[str, Any]] = {}
        status_of = {lead.id: lead.status for lead, _ in leads}
        for activity, type_code, category in tasks:
            for table, key, category_name in (
                (by_type, activity.activity_type, None),
                (by_task, type_code or "(no task type)", self._category(activity, category)),
            ):
                row = table.setdefault(key, {"category": category_name, "tasks": 0, "done": 0, "leads": set()})
                row["tasks"] += 1
                row["done"] += 1 if activity.ended_at is not None else 0
                if activity.lead_id is not None and activity.lead_id in status_of:
                    row["leads"].add(activity.lead_id)
        names = dict(self._db.execute(select(TaskType.code, TaskType.name)).all())
        categories = dict(self._db.execute(select(TaskCategory.code, TaskCategory.name)).all())

        def yields(table: dict[str, dict[str, Any]], pretty: bool) -> list[YieldRow]:
            out = []
            for key, row in table.items():
                touched = row["leads"]
                qualified = sum(1 for i in touched if status_of[i] in ("Qualified", "Converted"))
                converted = sum(1 for i in touched if status_of[i] == "Converted")
                out.append(
                    YieldRow(
                        name=names.get(key, key) if pretty else key,
                        category=categories.get(row["category"], row["category"]) if row["category"] else None,
                        tasks=row["tasks"],
                        completed=row["done"],
                        leads_touched=len(touched),
                        leads_qualified=qualified,
                        leads_converted=converted,
                        yield_pct=_pct(converted, len(touched)),
                    )
                )
            return sorted(out, key=lambda r: (-(r.yield_pct or ZERO), -r.tasks))

        return RatingAnalysis(
            from_date=start, to_date=end, leads_by_rating=lead_rows, deals_by_rating=deal_rows,
            task_yield=yields(by_task, True), activity_yield=yields(by_type, False),
            high_rated_win_rate_pct=high, low_rated_win_rate_pct=low, answer=answer,
        )  # fmt: skip

    # ------------------------------------------------------------------ drill-down

    def drill(self, q: DrillQuery) -> DrillResult:
        """The records behind a figure: the tasks, leads, deals, quotations or orders of the same filter."""
        _, _, lo, hi = self._range(q)
        rows: list[DrillRow] = []
        today = date.today()
        owners = dict(
            self._db.execute(
                select(Employee.id, func.trim(Employee.first_name + " " + func.coalesce(Employee.last_name, "")))
            ).all()
        )
        if q.kind == "tasks":
            for a, type_code, _ in self._tasks(q, lo, hi):
                status = (
                    "Completed"
                    if a.ended_at
                    else "Overdue"
                    if a.planned_at and a.planned_at.date() < today
                    else "In Progress"
                    if a.started_at
                    else "Pending"
                )
                rows.append(
                    DrillRow(
                        id=a.id,
                        reference=f"Task {a.id}",
                        title=a.title or a.activity_type,
                        subtitle=type_code,
                        status=status,
                        stars=None,
                        value=None,
                        when=a.planned_at or a.created_at,
                        owner=owners.get(a.employee_id),
                        link="/presales/activities",
                    )
                )
        elif q.kind == "leads":
            for lead, stars in self._leads(q, lo, hi):
                rows.append(
                    DrillRow(
                        id=lead.id,
                        reference=lead.lead_no,
                        title=lead.prospect_name,
                        subtitle=lead.company_name,
                        status=lead.status,
                        stars=stars,
                        value=None,
                        when=lead.created_at,
                        owner=owners.get(lead.assigned_to_employee_id or 0),
                        link=f"/presales/leads/{lead.id}",
                    )
                )
        elif q.kind in ("opportunities", "orders"):
            names = dict(self._db.execute(select(Customer.id, Customer.name)).all())
            for o, stars, value in self._opportunities(q, lo, hi):
                if q.kind == "orders" and (o.status != "Won" or o.won_sales_order_id is None):
                    continue
                link = (
                    f"/sales/orders/{o.won_sales_order_id}" if q.kind == "orders" else f"/presales/opportunities/{o.id}"
                )
                rows.append(
                    DrillRow(
                        id=o.id,
                        reference=o.opportunity_no,
                        title=names.get(o.customer_id, "?"),
                        subtitle=None,
                        status=o.status,
                        stars=stars,
                        value=value,
                        when=o.closed_at or o.created_at,
                        owner=owners.get(o.salesperson_employee_id),
                        link=link,
                    )
                )
        else:  # quotations
            deal_ids = [o.id for o, _, _ in self._opportunities(q, lo, hi)]
            names = dict(self._db.execute(select(Customer.id, Customer.name)).all())
            for quote in self._db.scalars(
                select(Quotation)
                .where(Quotation.opportunity_id.in_(deal_ids or [0]), Quotation.status != "Draft")
                .limit(q.page_size)
            ):
                rows.append(
                    DrillRow(
                        id=quote.id,
                        reference=quote.quotation_no,
                        title=names.get(quote.customer_id, "?"),
                        subtitle=None,
                        status=quote.status,
                        stars=None,
                        value=quote.total,
                        when=quote.created_at,
                        owner=owners.get(quote.salesperson_employee_id or 0),
                        link=f"/sales/quotations/{quote.id}",
                    )
                )
        if q.status:
            wanted = {
                "Open": {"Pending", "In Progress"},
                "Qualified": {"Qualified", "Converted"},
            }.get(q.status, {q.status})
            rows = [r for r in rows if r.status in wanted]
        return DrillResult(kind=q.kind, total=len(rows), rows=rows[: q.page_size])
