"""Sales performance rating: two sections and an overall rating for each person, team and manager.

  * Lead generation and follow-up: leads, follow-up activity, task completion, lead quality, qualification.
  * Opportunity and deal conversion: opportunities, progression, win rate, value won, deal quality.

Every measure is scored 1 to 5 by a business rule kept in pre.performance_rule (the value that scores 1, the value that
scores 5, a straight line between, and a weight); nothing is rated by hand. A measure the records say nothing about yet
(a win rate with no deal closed) is left out and the others carry its weight. A section's score is the weighted average
of its measures, its rating that score rounded to a whole star, and the colour follows the rating: 4-5 green, 3 yellow,
1-2 red. The overall rating is the weighted average of the two sections.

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
    OpportunityStageLog,
    PerformanceRule,
    Quotation,
    Team,
    TeamMember,
)
from trishul_api.modules.presales.common import RATING_MANAGE, err, now, require
from trishul_api.modules.presales.performance_schemas import PerformanceQuery
from trishul_api.modules.presales.performance_service import PerformanceService
from trishul_api.modules.presales.rating_service import half_up
from trishul_api.modules.presales.sales_performance_schemas import (
    DealFigures,
    LeadFigures,
    MemberMix,
    MetricScore,
    PerformanceCard,
    PerformanceRuleIn,
    PerformanceRuleOut,
    SalesPerformanceDashboard,
    SalesPerformanceOption,
    SalesPerformanceOptions,
    SalesPerformanceQuery,
    SectionScore,
)

ZERO = Decimal(0)
DAYS_PER_MONTH = Decimal("30.4375")
SALES_DEPARTMENT = "SALES"
OUTSTANDING_QUOTATION = ("Submitted", "Sent")
LABELS = {"Green": "Good performance", "Yellow": "Average performance", "Red": "Poor performance"}
NOT_RATED = "Not rated: no data yet"


def _q(value: Decimal, places: str = "0.1") -> Decimal:
    return value.quantize(Decimal(places))


def _pct(part: int | Decimal, whole: int | Decimal) -> Decimal | None:
    return _q(Decimal(part) * 100 / Decimal(whole)) if whole else None


def _avg(values: list[int]) -> Decimal | None:
    return _q(Decimal(sum(values)) / len(values)) if values else None


def indicator_of(rating: int | None) -> str | None:
    """The traffic light: 4-5 green, 3 yellow, 1-2 red."""
    if rating is None:
        return None
    return "Green" if rating >= 4 else "Yellow" if rating == 3 else "Red"


def score_measure(value: Decimal, floor: Decimal, target: Decimal) -> Decimal:
    """1 star at the floor or worse, 5 at the target or better, a straight line between."""
    share = max(ZERO, min(Decimal(1), (value - floor) / (target - floor)))
    return _q(1 + 4 * share, "0.01")


def combine(scored: list[tuple[Decimal, Decimal]]) -> Decimal | None:
    """The weighted average of (score, weight) pairs; empty when nothing carries weight."""
    total = sum((w for _, w in scored), ZERO)
    if not total:
        return None
    return _q(sum((s * w for s, w in scored), ZERO) / total, "0.01")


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
        if row.section == "OVERALL":
            data = PerformanceRuleIn(weight=data.weight, is_active=data.is_active)
        else:
            if data.floor_value is None or data.target_value is None:
                raise err("targetValue", "Give the value that scores 1 star and the value that scores 5 stars.")
            if data.target_value <= data.floor_value:
                raise err("targetValue", "The value that scores 5 stars must be above the one that scores 1 star.")
            if row.unit == "stars" and data.target_value > 5:
                raise err("targetValue", "A star rating cannot be above 5.")
        row.weight, row.is_active = data.weight, data.is_active
        if row.section != "OVERALL":
            row.floor_value, row.target_value = data.floor_value, data.target_value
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
            id=r.id, section=r.section, code=r.code, name=r.name, description=r.description, unit=r.unit,
            weight=r.weight, floor_value=r.floor_value, target_value=r.target_value, is_active=r.is_active,
            row_version=r.row_version,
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
        progress = self._progress(in_view, lo, hi)
        negotiating = self._negotiating(in_view)

        def card(kind: str, key: int, name: str, parent: str | None, members: list[int]) -> PerformanceCard:
            rec = _Records()
            for i in members:
                rec.leads += mine[i].leads
                rec.deals += mine[i].deals
                rec.tasks += mine[i].tasks
            return self._card(
                kind, key, name, parent, len(members), rec, months, (lo, hi), rules, progress, negotiating
            )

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
                mix = [by_id[i].overall.rating for i in members]
                c.members = MemberMix(
                    green=sum(1 for r in mix if r is not None and r >= 4),
                    yellow=sum(1 for r in mix if r == 3),
                    red=sum(1 for r in mix if r is not None and r <= 2),
                    unrated=sum(1 for r in mix if r is None),
                )
                out.append(c)
            return sorted(out, key=lambda c: (-(c.overall.score or ZERO), c.name))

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
            people=sorted(person_cards, key=lambda c: (-(c.overall.score or ZERO), c.name)),
            teams=team_cards,
            managers=grouped(
                "Manager", lambda i: [employees[i].reporting_manager_id or 0], lambda k: names.get(k, "?"), "No manager"
            ),
            options=options,
        )

    def _progress(self, deal_ids: list[int], lo: Any, hi: Any) -> dict[str, set[int]]:
        """Deals that moved to a later stage, and deals that were quoted, in the period."""
        moved: set[int] = set()
        quoted: set[int] = set()
        if deal_ids:
            moved = set(
                self._db.scalars(
                    select(OpportunityStageLog.opportunity_id).where(
                        OpportunityStageLog.opportunity_id.in_(deal_ids),
                        OpportunityStageLog.from_stage_id.is_not(None),
                        OpportunityStageLog.changed_at >= lo,
                        OpportunityStageLog.changed_at < hi,
                    )
                )
            )
            quoted = set(
                self._db.scalars(
                    select(Quotation.opportunity_id).where(
                        Quotation.opportunity_id.in_(deal_ids),
                        Quotation.status != "Draft",
                        Quotation.created_at >= lo,
                        Quotation.created_at < hi,
                    )
                )
            )
        return {"moved": moved, "quoted": quoted}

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
        progress: dict[str, set[int]],
        negotiating: set[int],
    ) -> PerformanceCard:
        lead_fig, lead_values = self._lead_side(rec, people, months)
        deal_fig, deal_values = self._deal_side(rec, people, months, window, progress, negotiating)
        lead = self.section("LEAD", lead_values, rules)
        deal = self.section("DEAL", deal_values, rules)
        weights = {r.code: r.weight for r in rules if r.section == "OVERALL"}
        overall_score = combine(
            [(s.score, weights.get(code, ZERO)) for code, s in (("LEAD", lead), ("DEAL", deal)) if s.score is not None]
        )
        return PerformanceCard(
            kind=kind, id=key, name=name, parent=parent, people=people,
            lead=lead, lead_figures=lead_fig, deal=deal, deal_figures=deal_fig,
            overall=self._section_of(overall_score, []), members=None,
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
            "FOLLOW_UPS_PER_MONTH": _q(Decimal(len(kinds)) / per, "0.01"),
            "TASK_COMPLETION_PCT": _pct(done, len(kinds)),
            "LEAD_QUALITY": figures.average_lead_rating,
            "QUALIFICATION_PCT": _pct(qualified, len(leads)),
        }

    @staticmethod
    def _deal_side(
        rec: _Records,
        people: int,
        months: Decimal,
        window: tuple[Any, Any],
        progress: dict[str, set[int]],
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
        moved = progress["moved"] | progress["quoted"]
        advanced = sum(1 for o, _, _ in deals if o.id in moved or o.status == "Won")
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
        return figures, {
            "OPPS_PER_MONTH": _q(Decimal(len(created)) / per, "0.01"),
            "PROGRESSION_PCT": _pct(advanced, len(deals)),
            "WIN_RATE_PCT": figures.win_rate_pct,
            "VALUE_WIN_PCT": _pct(won_value, won_value + lost_value),
            "DEAL_QUALITY": figures.average_deal_rating,
        }

    # ------------------------------------------------------------------ the rating rules applied

    def section(self, name: str, values: dict[str, Decimal | None], rules: list[PerformanceRule]) -> SectionScore:
        """Scores each measure by its rule and combines them by weight."""
        metrics: list[MetricScore] = []
        scored: list[tuple[Decimal, Decimal]] = []
        for r in sorted((r for r in rules if r.section == name), key=lambda r: (r.sort_order, r.id)):
            if r.floor_value is None or r.target_value is None:
                continue
            value = values.get(r.code)
            score = None if value is None else score_measure(value, r.floor_value, r.target_value)
            metrics.append(
                MetricScore(
                    code=r.code, name=r.name, unit=r.unit, value=value, score=score, weight=r.weight,
                    floor_value=r.floor_value, target_value=r.target_value,
                )
            )  # fmt: skip
            if score is not None:
                scored.append((score, r.weight))
        return self._section_of(combine(scored), metrics)

    @staticmethod
    def _section_of(score: Decimal | None, metrics: list[MetricScore]) -> SectionScore:
        rating = None if score is None else half_up(score)
        light = indicator_of(rating)
        return SectionScore(
            score=score, rating=rating, indicator=light,
            label=LABELS[light] if light else NOT_RATED, metrics=metrics,
        )  # fmt: skip
