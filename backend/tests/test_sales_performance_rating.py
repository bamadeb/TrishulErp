# ruff: noqa: F811
"""Sales performance rating: a score out of 100 per person, team and manager from eight rule-driven measures."""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from trishul_api.common.errors import Forbidden
from trishul_api.db.models import PerformanceRule
from trishul_api.modules.presales.sales_performance_schemas import PerformanceRuleIn, SalesPerformanceQuery
from trishul_api.modules.presales.sales_performance_service import (
    SalesPerformanceService,
    achievement,
    band_of,
)

from .sqlite_db import insert_row
from .test_presales_opportunities import BOSS, COLLEAGUE, ME
from .test_presales_performance import build_team, db, lead_manager, mine  # noqa: F401

D = Decimal

RULES = (
    ("ACTIVITY", "LEADS_PER_MONTH", 15, 10, "count"),
    ("ACTIVITY", "FOLLOW_UPS_PER_MONTH", 15, 40, "count"),
    ("ACTIVITY", "TASK_COMPLETION_PCT", 10, 90, "pct"),
    ("QUALITY", "QUALIFICATION_PCT", 10, 40, "pct"),
    ("QUALITY", "RATING_AVG", 10, 5, "stars"),
    ("RESULTS", "OPPS_PER_MONTH", 10, 5, "count"),
    ("RESULTS", "WIN_RATE_PCT", 15, 50, "pct"),
    ("RESULTS", "VALUE_WIN_PCT", 15, 50, "pct"),
)


def rule_rows() -> list[PerformanceRule]:
    return [
        PerformanceRule(
            id=i, section=g, code=c, name=c, unit=u, weight=D(w), target_value=D(t), sort_order=i, is_active=True
        )
        for i, (g, c, w, t, u) in enumerate(RULES, start=1)
    ]


def test_a_measure_earns_its_share_of_the_target_and_no_more() -> None:
    assert achievement(D(0), D(10)) == D(0)
    assert achievement(D(5), D(10)) == D("0.5")
    assert achievement(D(99), D(10)) == D(1)  # better than the target is still all of it
    assert achievement(D(-3), D(10)) == D(0)


def test_the_bands_follow_the_score() -> None:
    scores = [D(100), D(85), D("84.9"), D(70), D(69), D(50), D("49.9"), D(0), None]
    assert [band_of(s) for s in scores] == [
        "Excellent", "Excellent", "Good", "Good", "Average", "Average", "Needs improvement", "Needs improvement", None,
    ]  # fmt: skip


def test_the_worked_example_scores_74_and_is_good() -> None:
    values = {
        "LEADS_PER_MONTH": D(6), "FOLLOW_UPS_PER_MONTH": D(30), "TASK_COMPLETION_PCT": D(80),
        "QUALIFICATION_PCT": D("33.3"), "RATING_AVG": D("2.75"), "OPPS_PER_MONTH": D(2),
        "WIN_RATE_PCT": D(50), "VALUE_WIN_PCT": D(40),
    }  # fmt: skip
    result = SalesPerformanceService.score(values, rule_rows())
    assert result.score == D("74.0") and result.band == "Good" and not result.scaled
    assert [(g.name, g.out_of) for g in result.groups] == [("Activity", D(40)), ("Quality", D(20)), ("Results", D(40))]
    assert abs(sum(m.weight for m in result.metrics) - 100) < D("0.05")  # shares are rounded to 2 places


def test_a_measure_with_too_little_data_is_left_out_and_the_rest_scaled() -> None:
    everything = {r[1]: D(r[3]) for r in RULES}  # every measure exactly on target
    assert SalesPerformanceService.score(everything, rule_rows()).score == D("100.0")
    values = {**everything, "WIN_RATE_PCT": None, "VALUE_WIN_PCT": None}
    scaled = SalesPerformanceService.score(values, rule_rows())
    assert scaled.score == D("100.0") and scaled.scaled  # nobody is marked down for deals not yet closed
    win = next(m for m in scaled.metrics if m.code == "WIN_RATE_PCT")
    assert win.points is None and win.note is not None and "3 deals" in win.note


def test_nobody_with_no_records_is_rated() -> None:
    zeros = {r[1]: D(0) for r in RULES}
    idle = SalesPerformanceService.score(zeros, rule_rows(), busy=False)
    assert idle.score is None and idle.band is None and "Not rated" in idle.label
    busy = SalesPerformanceService.score(zeros, rule_rows(), busy=True)
    assert busy.score == D("0.0") and busy.band == "Needs improvement"


def seed(db: Session) -> None:
    """Teams and a manager: Asha and Biju sit in department 1 under Chitra; Chitra heads her own."""
    engine = db.get_bind()
    insert_row(engine, "hr.department", id=1, code="SALES", name="SALES")
    insert_row(
        engine,
        "core.team",
        id=1,
        branch_id=10,
        name="North sales",
        team_type="Sales",
        team_lead_employee_id=BOSS,
        department_id=1,
    )
    insert_row(
        engine,
        "core.team",
        id=2,
        branch_id=10,
        name="Empty team",
        team_type="Sales",
        team_lead_employee_id=BOSS,
        department_id=1,
    )
    for member in (ME, COLLEAGUE):
        insert_row(engine, "core.team_member", team_id=1, employee_id=member, from_date=date(2020, 1, 1))
    for i, manager in ((ME, BOSS), (COLLEAGUE, BOSS), (BOSS, None)):
        db.execute(
            text("update core.employee set department_id = 1, reporting_manager_id = :m where id = :i"),
            {"m": manager, "i": i},
        )
    for order, (group, code, weight, target, unit) in enumerate(RULES, start=1):
        insert_row(db.get_bind(), "pre.performance_rule", section=group, code=code, name=code, unit=unit,
                   weight=weight, target_value=target, sort_order=order)  # fmt: skip
    db.commit()


def dashboard(db: Session, **kw: object):
    return SalesPerformanceService(db, lead_manager()).dashboard(SalesPerformanceQuery(**kw))


def test_each_person_gets_one_score_with_a_band(db: Session) -> None:
    build_team(db)
    seed(db)
    d = dashboard(db)
    asha = next(c for c in d.people if c.id == ME)
    biju = next(c for c in d.people if c.id == COLLEAGUE)
    assert (asha.lead_figures.leads_generated, asha.lead_figures.leads_qualified) == (4, 3)
    assert (asha.deal_figures.won, asha.deal_figures.lost, asha.deal_figures.opportunities_created) == (1, 1, 3)
    assert (asha.deal_figures.in_progress, asha.deal_figures.won_value) == (1, D(1_250_000))
    assert asha.deal_figures.win_rate_pct == D("50.0")
    for card in (asha, biju):
        p = card.performance
        assert p.score is not None and D(0) <= p.score <= D(100) and p.band == band_of(p.score)
        assert [m.code for m in p.metrics] == [r[1] for r in RULES]
        assert sum(m.weight for m in p.metrics) == D(100)
    # one deal each way is too few to judge a win rate, so it is left out for Asha as well
    for card in (asha, biju):
        win = next(m for m in card.performance.metrics if m.code == "WIN_RATE_PCT")
        assert win.value is None and win.points is None
    assert asha.performance.score is not None and biju.performance.score is not None
    assert asha.performance.score > biju.performance.score


def test_teams_and_managers_are_rated_together_with_a_mix_of_their_people(db: Session) -> None:
    build_team(db)
    seed(db)
    d = dashboard(db)
    team = next(c for c in d.teams if c.name == "North sales")
    assert team.people == 2 and team.lead_figures.leads_generated == 7 and team.parent == "Team lead: Chitra Das"
    assert [t.name for t in d.options.teams] == ["North sales"]
    manager = next(c for c in d.managers if c.id == BOSS)
    assert manager.name.startswith("Chitra") and manager.people == 2 and manager.lead_figures.leads_generated == 7
    assert manager.members is not None
    m = manager.members
    assert m.excellent + m.good + m.average + m.needs_improvement + m.unrated == 2
    assert d.everyone.lead_figures.leads_generated == 7


def test_filters_narrow_the_people_and_the_deals(db: Session) -> None:
    build_team(db)
    seed(db)
    assert [c.id for c in dashboard(db, employee_id=ME).people] == [ME]
    assert {c.id for c in dashboard(db, manager_id=BOSS).people} == {ME, COLLEAGUE}
    assert dashboard(db, manager_id=ME).people == []
    assert {c.id for c in dashboard(db, team_id=1).people} == {ME, COLLEAGUE}
    assert dashboard(db, team_id=2).people == []
    won_only = dashboard(db, opportunity_status="Won")
    assert won_only.everyone.deal_figures.won == 1 and won_only.everyone.deal_figures.lost == 0
    assert won_only.everyone.lead_figures.leads_generated == 7  # the status filter touches the deals only
    by_source = dashboard(db, lead_source_id=1)
    assert by_source.everyone.lead_figures.leads_generated == 7


def test_only_the_sales_department_is_rated_and_other_teams_are_left_out(db: Session) -> None:
    build_team(db)
    seed(db)
    engine = db.get_bind()
    # Biju moves to the service department and sits in a service team; he still has leads, deals and activities.
    insert_row(engine, "hr.department", id=2, code="SERVICE", name="Service")
    db.execute(text("update core.employee set department_id = 2 where id = :i"), {"i": COLLEAGUE})
    insert_row(
        engine, "core.team", id=3, branch_id=10, name="Service team", team_type="Service",
        team_lead_employee_id=COLLEAGUE, department_id=2,
    )  # fmt: skip
    insert_row(engine, "core.team_member", team_id=3, employee_id=COLLEAGUE, from_date=date(2020, 1, 1))
    db.commit()
    d = dashboard(db)
    assert COLLEAGUE not in {c.id for c in d.people} and ME in {c.id for c in d.people}
    assert COLLEAGUE not in {o.id for o in d.options.people}
    assert [t.name for t in d.options.teams] == ["North sales"]  # no Service team
    assert d.everyone.lead_figures.leads_generated == 4  # Biju's leads are not in the totals either
    assert dashboard(db, employee_id=COLLEAGUE).people == []


def test_a_salesperson_sees_only_their_own_card(db: Session) -> None:
    build_team(db)
    seed(db)
    d = SalesPerformanceService(db, mine()).dashboard(SalesPerformanceQuery(employee_id=COLLEAGUE))
    assert [c.id for c in d.people] == [ME]
    assert d.everyone.lead_figures.leads_generated == 4


def test_changing_a_rule_changes_the_score_and_only_a_rating_manager_may(db: Session) -> None:
    build_team(db)
    seed(db)
    asha = next(c for c in dashboard(db).people if c.id == ME)
    service = SalesPerformanceService(db, lead_manager())
    leads = next(r for r in service.rules() if r.code == "LEADS_PER_MONTH")
    # Four leads in a few days beat a target of 10 a month; ask for far more and the points drop
    service.update_rule(leads.id, leads.row_version, PerformanceRuleIn(weight=D(15), target_value=D(100000)))
    after = next(c for c in dashboard(db).people if c.id == ME)
    first = next(m for m in asha.performance.metrics if m.code == "LEADS_PER_MONTH")
    second = next(m for m in after.performance.metrics if m.code == "LEADS_PER_MONTH")
    assert first.points is not None and second.points is not None and second.points < first.points
    with pytest.raises(Forbidden):
        SalesPerformanceService(db, mine()).update_rule(
            leads.id, b"x", PerformanceRuleIn(weight=D(1), target_value=D(1))
        )


def test_the_points_are_worked_out_over_the_weights_that_are_active(db: Session) -> None:
    build_team(db)
    seed(db)
    service = SalesPerformanceService(db, lead_manager())
    rule = next(r for r in service.rules() if r.code == "OPPS_PER_MONTH")
    service.update_rule(rule.id, rule.row_version, PerformanceRuleIn(weight=D(10), target_value=D(5), is_active=False))
    asha = next(c for c in dashboard(db).people if c.id == ME)
    assert "OPPS_PER_MONTH" not in [m.code for m in asha.performance.metrics]
    assert abs(sum(m.weight for m in asha.performance.metrics) - 100) < D("0.05")  # the rest are spread over 100 points


def test_a_rule_target_must_fit_its_unit(db: Session) -> None:
    build_team(db)
    seed(db)
    service = SalesPerformanceService(db, lead_manager())
    from trishul_api.common.errors import ApiError

    stars = next(r for r in service.rules() if r.unit == "stars")
    with pytest.raises(ApiError, match="above 5"):
        service.update_rule(stars.id, stars.row_version, PerformanceRuleIn(weight=D(10), target_value=D(6)))
    pct = next(r for r in service.rules() if r.unit == "pct")
    with pytest.raises(ApiError, match="above 100"):
        service.update_rule(pct.id, pct.row_version, PerformanceRuleIn(weight=D(10), target_value=D(120)))
