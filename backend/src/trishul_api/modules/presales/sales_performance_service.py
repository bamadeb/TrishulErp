"""Sales performance rating: one score out of 100 for each person, team and manager.

Eight measures in three groups, each worth points kept in pre.performance_rule (the points are the weight, 100 in all):

  * Activity: leads generated and follow-ups done a month, tasks completed.
  * Quality: leads qualified, and the average star rating of the leads and deals.
  * Results: opportunities created a month, deals won out of those closed, value won out of the value closed.

A measure earns its points times (actual / target), at most 100%. The score is the points earned, out of 100. A
measure the records say too little about (win rate and value won before MIN_CLOSED_DEALS deals are closed, a
percentage with nothing to divide) is left out and the score is scaled over the others, so nobody is marked down for
it. Someone with no leads, no activities and no deals in the period is not rated. Bands: 85+ Excellent, 70+ Good,
50+ Average, else Needs improvement.

Teams are the departments the salespeople belong to; a manager is the person their employee record reports to. Records
come through the same visibility rules as the rest of pre-sales, so a salesperson sees only their own card.
"""

from collections import defaultdict
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.concurrency import check_row_version
from trishul_api.common.errors import ApiError, NotFound
from trishul_api.db.models import (
    Department,
    Employee,
    PerformanceRule,
    Quotation,
    Team,
    TeamMember,
)
from trishul_api.modules.presales.common import RATING_MANAGE, err, now, require
from trishul_api.modules.presales.performance_schemas import PerformanceQuery
from trishul_api.modules.presales.performance_service import PerformanceService
from trishul_api.modules.presales.sales_performance_schemas import (
    DealFigures,
    GroupScore,
    LeadFigures,
    MemberMix,
    MetricScore,
    PerformanceCard,
    PerformanceRuleIn,
    PerformanceRuleOut,
    PerformanceScore,
    SalesPerformanceDashboard,
    SalesPerformanceOption,
    SalesPerformanceOptions,
    SalesPerformanceQuery,
)

ZERO = Decimal(0)
DAYS_PER_MONTH = Decimal("30.4375")
SALES_DEPARTMENT = "SALES"
OUTSTANDING_QUOTATION = ("Submitted", "Sent")
MIN_CLOSED_DEALS = 3  # win rate and value won say little before this many deals are closed
GROUPS = {"ACTIVITY": "Activity", "QUALITY": "Quality", "RESULTS": "Results"}
BANDS = ((Decimal(85), "Excellent"), (Decimal(70), "Good"), (Decimal(50), "Average"))
NOT_RATED = "Not rated: no leads, activities or deals in this period"


def _q(value: Decimal, places: str = "0.1") -> Decimal:
    return value.quantize(Decimal(places))


def _pct(part: int | Decimal, whole: int | Decimal) -> Decimal | None:
    return _q(Decimal(part) * 100 / Decimal(whole)) if whole else None


def _avg(values: list[int]) -> Decimal | None:
    return _q(Decimal(sum(values)) / len(values)) if values else None


def band_of(score: Decimal | None) -> str | None:
    """Excellent 85 and over, Good 70, Average 50, otherwise Needs improvement."""
    if score is None:
        return None
    return next((name for floor, name in BANDS if score >= floor), "Needs improvement")


def achievement(value: Decimal, target: Decimal) -> Decimal:
    """The share of the target reached, as 0 to 1: better than the target still counts as all of it."""
    return max(ZERO, min(Decimal(1), value / target))


class _Records:
    """One person's, team's or manager's records in the period."""

    def __init__(self) -> None:
        self.leads: list[tuple[Any, int | None]] = []
        self.deals: list[tuple[Any, int | None, Decimal]] = []
        self.tasks: list[tuple[Any, str | None, str | None]] = []


class SalesPerformanceService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor
        self._base = PerformanceService(db, actor)

    # ------------------------------------------------------------------ the rules

    def rules(self, include_inactive: bool = False) -> list[PerformanceRuleOut]:
        statement = select(PerformanceRule).order_by(PerformanceRule.sort_order, PerformanceRule.id)
        if not include_inactive:
            statement = statement.where(PerformanceRule.is_active)
        return [self._rule_out(r) for r in self._db.scalars(statement)]

    def update_rule(self, rule_id: int, expected: bytes, data: PerformanceRuleIn) -> PerformanceRuleOut:
        require(self._actor, RATING_MANAGE, "Changing the performance rules needs the rating permission.")
        row = self._db.get(PerformanceRule, rule_id)
        if row is None:
            raise NotFound("No such rule.")
        check_row_version(row.row_version, expected)
        if row.unit == "stars" and data.target_value > 5:
            raise err("targetValue", "A star rating cannot be above 5.")
        if row.unit == "pct" and data.target_value > 100:
            raise err("targetValue", "A percentage cannot be above 100.")
        row.weight, row.is_active, row.target_value = data.weight, data.is_active, data.target_value
        row.updated_at, row.updated_by_user_id = now(), self._actor.id
        try:
            self._db.flush()
            self._db.commit()
        except IntegrityError as error:
            self._db.rollback()
            raise ApiError("The rule could not be saved.") from error
        self._db.refresh(row)
        return self._rule_out(row)

    @staticmethod
    def _rule_out(r: PerformanceRule) -> PerformanceRuleOut:
        return PerformanceRuleOut(
            id=r.id, group=r.section, code=r.code, name=r.name, description=r.description, unit=r.unit,
            weight=r.weight, target_value=r.target_value or ZERO, is_active=r.is_active, row_version=r.row_version,
        )  # fmt: skip

    # ------------------------------------------------------------------ the dashboard

    def dashboard(self, q: SalesPerformanceQuery) -> SalesPerformanceDashboard:
        rules = [r for r in self._db.scalars(select(PerformanceRule).where(PerformanceRule.is_active))]
        base = PerformanceQuery(from_date=q.from_date, to_date=q.to_date, lead_source_id=q.lead_source_id)
        start, end, lo, hi = self._base._range(base)
        months = _q(Decimal((end - start).days + 1) / DAYS_PER_MONTH, "0.01")
        leads = self._base._leads(base, lo, hi)
        deals = self._base._opportunities(base, lo, hi)
        tasks = self._base._tasks(base, lo, hi)

        # The people in view: anyone with records in the period, and the sales department even when idle.
        team_viewer = self._actor.can("pre.performance.view")
        own = self._actor.employee_id
        owners: set[int] = {a.employee_id for a, _, _ in tasks}
        owners |= {lead.assigned_to_employee_id for lead, _ in leads if lead.assigned_to_employee_id}
        owners |= {o.salesperson_employee_id for o, _, _ in deals}
        if team_viewer:
            owners |= set(
                self._db.scalars(
                    select(Employee.id)
                    .join(Department, Department.id == Employee.department_id)
                    .where(Department.code == SALES_DEPARTMENT, Employee.is_active)
                )
            )
        else:
            owners = {own} if own is not None else set()
        employees = {e.id: e for e in self._db.scalars(select(Employee).where(Employee.id.in_(owners or [0])))}
        pool = [i for i in owners if i in employees]

        manager_ids = {employees[i].reporting_manager_id for i in pool if employees[i].reporting_manager_id}
        # Teams are the ones kept in Team Management: a team lead and members with join and leave dates.
        team_rows = {t.id: t for t in self._db.scalars(select(Team).where(Team.is_active))}
        in_team: dict[int, set[int]] = defaultdict(set)  # employee -> teams they belonged to in the period
        for m in self._db.scalars(
            select(TeamMember).where(
                TeamMember.is_active,
                TeamMember.employee_id.in_(pool or [0]),
                TeamMember.from_date <= end,
                (TeamMember.to_date.is_(None)) | (TeamMember.to_date >= start),
            )
        ):
            if m.team_id in team_rows:
                in_team[m.employee_id].add(m.team_id)
        names: dict[int, str] = dict(
            self._db.execute(
                select(Employee.id, func.trim(Employee.first_name + " " + func.coalesce(Employee.last_name, ""))).where(
                    Employee.id.in_(
                        list(owners | manager_ids | {t.team_lead_employee_id for t in team_rows.values()}) or [0]
                    )
                )
            ).all()
        )
        teams = {t.id: t.name for t in team_rows.values()}
        leads_of = {t.id: names.get(t.team_lead_employee_id) for t in team_rows.values()}
        options = SalesPerformanceOptions(
            teams=sorted(
                (SalesPerformanceOption(id=t, name=teams[t]) for t in {t for i in pool for t in in_team[i]}),
                key=lambda o: o.name,
            ),
            managers=sorted(
                (SalesPerformanceOption(id=m, name=names.get(m, "?")) for m in manager_ids), key=lambda o: o.name
            ),
            people=sorted((SalesPerformanceOption(id=i, name=names.get(i, "?")) for i in pool), key=lambda o: o.name),
        )

        # The filters.
        def wanted(i: int) -> bool:
            e = employees[i]
            return (
                (q.employee_id is None or not team_viewer or i == q.employee_id)
                and (q.team_id is None or q.team_id in in_team[i])
                and (q.manager_id is None or e.reporting_manager_id == q.manager_id)
            )

        people = [i for i in pool if wanted(i)]
        if q.opportunity_status is not None:
            deals = [d for d in deals if d[0].status == q.opportunity_status]

        mine: dict[int, _Records] = {i: _Records() for i in people}
        for lead, stars in leads:
            if lead.assigned_to_employee_id in mine:
                mine[lead.assigned_to_employee_id].leads.append((lead, stars))
        for deal in deals:
            if deal[0].salesperson_employee_id in mine:
                mine[deal[0].salesperson_employee_id].deals.append(deal)
        for task in tasks:
            if task[0].employee_id in mine:
                mine[task[0].employee_id].tasks.append(task)

        in_view = [d[0].id for r in mine.values() for d in r.deals]
        negotiating = self._negotiating(in_view)

        def card(kind: str, key: int, name: str, parent: str | None, members: list[int]) -> PerformanceCard:
            rec = _Records()
            for i in members:
                rec.leads += mine[i].leads
                rec.deals += mine[i].deals
                rec.tasks += mine[i].tasks
            return self._card(kind, key, name, parent, len(members), rec, months, (lo, hi), rules, negotiating)

        person_cards = [
            card(
                "Person",
                i,
                names.get(i, "?"),
                " / ".join(
                    x
                    for x in (
                        ", ".join(sorted(teams[t] for t in in_team[i])),
                        names.get(employees[i].reporting_manager_id or 0),
                    )
                    if x
                ) or None,
                [i],
            )
            for i in sorted(people, key=lambda i: names.get(i, ""))
        ]  # fmt: skip
        by_id = {c.id: c for c in person_cards}

        def grouped(
            kind: str, keys_of: Any, name_of: Any, missing: str, note_of: Any = lambda _: None
        ) -> list[PerformanceCard]:
            groups: dict[int, list[int]] = defaultdict(list)
            for i in people:
                for key in keys_of(i) or [0]:
                    groups[key].append(i)
            out = []
            for key, members in groups.items():
                c = card(kind, key, name_of(key) if key else missing, note_of(key), members)
                mix = [by_id[i].performance.band for i in members]
                c.members = MemberMix(
                    excellent=mix.count("Excellent"),
                    good=mix.count("Good"),
                    average=mix.count("Average"),
                    needs_improvement=mix.count("Needs improvement"),
                    unrated=mix.count(None),
                )
                out.append(c)
            return sorted(out, key=lambda c: (-(c.performance.score or ZERO), c.name))

        team_cards = grouped(
            "Team",
            lambda i: sorted(in_team[i]),
            lambda k: teams.get(k, "?"),
            "No team",
            lambda k: f"Team lead: {leads_of[k]}" if leads_of.get(k) else None,
        )
        return SalesPerformanceDashboard(
            from_date=start,
            to_date=end,
            months=months,
            everyone=card("All", 0, "Everyone in view", None, people),
            people=sorted(person_cards, key=lambda c: (-(c.performance.score or ZERO), c.name)),
            teams=team_cards,
            managers=grouped(
                "Manager", lambda i: [employees[i].reporting_manager_id or 0], lambda k: names.get(k, "?"), "No manager"
            ),
            options=options,
        )

    def _negotiating(self, deal_ids: list[int]) -> set[int]:
        """Deals whose quotation is with the customer: that is where the negotiation happens."""
        if not deal_ids:
            return set()
        return set(
            self._db.scalars(
                select(Quotation.opportunity_id).where(
                    Quotation.opportunity_id.in_(deal_ids), Quotation.status.in_(OUTSTANDING_QUOTATION)
                )
            )
        )

    # ------------------------------------------------------------------ one card

    def _card(
        self,
        kind: str,
        key: int,
        name: str,
        parent: str | None,
        people: int,
        rec: _Records,
        months: Decimal,
        window: tuple[Any, Any],
        rules: list[PerformanceRule],
        negotiating: set[int],
    ) -> PerformanceCard:
        lead_fig, lead_values = self._lead_side(rec, people, months)
        deal_fig, deal_values = self._deal_side(rec, people, months, window, negotiating)
        stars = [s for _, s in rec.leads if s is not None] + [s for _, s, _ in rec.deals if s is not None]
        values = {**lead_values, **deal_values, "RATING_AVG": _avg(stars)}
        busy = bool(rec.leads or rec.tasks or rec.deals)
        return PerformanceCard(
            kind=kind, id=key, name=name, parent=parent, people=people,
            performance=self.score(values, rules, busy), lead_figures=lead_fig, deal_figures=deal_fig, members=None,
        )  # fmt: skip

    @staticmethod
    def _lead_side(rec: _Records, people: int, months: Decimal) -> tuple[LeadFigures, dict[str, Decimal | None]]:
        leads = [lead for lead, _ in rec.leads]
        stars = [s for _, s in rec.leads if s is not None]
        qualified = sum(1 for lead in leads if lead.status in ("Qualified", "Converted"))
        done = sum(1 for a, _, _ in rec.tasks if a.ended_at is not None)
        kinds = [a.activity_type for a, _, _ in rec.tasks]
        calls, emails = kinds.count("Call"), kinds.count("Email")
        meetings = sum(1 for k in kinds if k in ("Visit", "Demo", "Meeting"))
        figures = LeadFigures(
            leads_generated=len(leads), leads_qualified=qualified,
            leads_converted=sum(1 for lead in leads if lead.status == "Converted"),
            activities=len(kinds), activities_completed=done, calls=calls, meetings=meetings, emails=emails,
            other_interactions=len(kinds) - calls - emails - meetings, average_lead_rating=_avg(stars),
        )  # fmt: skip
        per = Decimal(max(people, 1)) * months
        return figures, {
            "LEADS_PER_MONTH": _q(Decimal(len(leads)) / per, "0.01"),
            "FOLLOW_UPS_PER_MONTH": _q(Decimal(done) / per, "0.01"),
            "TASK_COMPLETION_PCT": _pct(done, len(kinds)),
            "QUALIFICATION_PCT": _pct(qualified, len(leads)),
        }

    @staticmethod
    def _deal_side(
        rec: _Records,
        people: int,
        months: Decimal,
        window: tuple[Any, Any],
        negotiating: set[int],
    ) -> tuple[DealFigures, dict[str, Decimal | None]]:
        lo, hi = window
        deals = rec.deals  # created or closed in the period
        created = [d for d in deals if d[0].created_at is not None and lo <= d[0].created_at < hi]
        open_ = [d for d in deals if d[0].status in ("Open", "On hold")]
        closed = [d for d in deals if d[0].closed_at is not None and lo <= d[0].closed_at < hi]
        won = [d for d in closed if d[0].status == "Won"]
        lost = [d for d in closed if d[0].status == "Lost"]
        won_value = sum((v for _, _, v in won), ZERO)
        lost_value = sum((v for _, _, v in lost), ZERO)
        stars = [s for _, s, _ in deals if s is not None]
        figures = DealFigures(
            opportunities_created=len(created), in_progress=len(open_),
            under_negotiation=sum(1 for o, _, _ in open_ if o.id in negotiating),
            won=len(won), lost=len(lost),
            potential_value=sum((o.estimated_value or ZERO for o, _, _ in created), ZERO),
            pipeline_value=sum((v for _, _, v in open_), ZERO), won_value=won_value, lost_value=lost_value,
            conversion_pct=_pct(len(won), len(deals)), win_rate_pct=_pct(len(won), len(won) + len(lost)),
            average_deal_rating=_avg(stars),
        )  # fmt: skip
        per = Decimal(max(people, 1)) * months
        enough = len(won) + len(lost) >= MIN_CLOSED_DEALS
        return figures, {
            "OPPS_PER_MONTH": _q(Decimal(len(created)) / per, "0.01"),
            # Too few closed deals say nothing about how often someone wins.
            "WIN_RATE_PCT": figures.win_rate_pct if enough else None,
            "VALUE_WIN_PCT": _pct(won_value, won_value + lost_value) if enough else None,
        }

    # ------------------------------------------------------------------ the rating rules applied

    @staticmethod
    def score(values: dict[str, Decimal | None], rules: list[PerformanceRule], busy: bool = True) -> PerformanceScore:
        """Each measure earns its points times its achievement; the score is the points earned out of 100."""
        active = [r for r in rules if r.target_value]
        total_weight = sum((r.weight for r in active), ZERO)
        metrics: list[MetricScore] = []
        earned: dict[str, Decimal] = defaultdict(Decimal)
        available: dict[str, Decimal] = defaultdict(Decimal)
        counted_weight = ZERO
        for r in sorted(active, key=lambda r: (r.sort_order, r.id)):
            assert r.target_value is not None
            share = _q(r.weight * 100 / total_weight, "0.01") if total_weight else ZERO
            value = values.get(r.code)
            reached = None if value is None else achievement(value, r.target_value)
            points = None if reached is None else _q(share * reached, "0.01")
            note = None
            if value is None:
                note = (
                    f"Counted once {MIN_CLOSED_DEALS} deals are closed"
                    if r.code in ("WIN_RATE_PCT", "VALUE_WIN_PCT")
                    else "Nothing to measure yet"
                )
            available[r.section] += share
            if points is not None:
                earned[r.section] += points
                counted_weight += share
            metrics.append(
                MetricScore(
                    code=r.code, name=r.name, group=r.section, unit=r.unit, value=value, target_value=r.target_value,
                    weight=share, points=points, achievement_pct=None if reached is None else _q(reached * 100),
                    note=note,
                )
            )  # fmt: skip
        groups = [
            GroupScore(group=g, name=name, points=_q(earned[g], "0.1"), out_of=_q(available[g], "0.1"))
            for g, name in GROUPS.items()
            if g in available
        ]
        if not busy or not counted_weight:
            return PerformanceScore(
                score=None, band=None, label=NOT_RATED, scaled=False, groups=groups, metrics=metrics
            )
        score = _q(sum(earned.values(), ZERO) * 100 / counted_weight)
        band = band_of(score)
        assert band is not None
        return PerformanceScore(
            score=score, band=band, label=band, scaled=counted_weight < sum(available.values(), ZERO),
            groups=groups, metrics=metrics,
        )  # fmt: skip
