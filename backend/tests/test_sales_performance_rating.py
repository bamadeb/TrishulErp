# ruff: noqa: E501, F811
"""Sales performance rating: rules-driven 1-5 ratings per person, team and manager, in two sections and overall."""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from trishul_api.common.errors import Forbidden
from trishul_api.modules.presales.sales_performance_schemas import PerformanceRuleIn, SalesPerformanceQuery
from trishul_api.modules.presales.sales_performance_service import (
    SalesPerformanceService,
    combine,
    indicator_of,
    score_measure,
)

from .sqlite_db import insert_row
from .test_presales_opportunities import BOSS, COLLEAGUE, ME
from .test_presales_performance import build_team, db, lead_manager, mine  # noqa: F401

D = Decimal


def test_a_measure_scores_one_at_the_floor_and_five_at_the_target() -> None:
    assert score_measure(D(0), D(0), D(10)) == D("1.00")
    assert score_measure(D(5), D(0), D(10)) == D("3.00")
    assert score_measure(D(10), D(0), D(10)) == D("5.00")
    assert score_measure(D(99), D(0), D(10)) == D("5.00")  # better than the target is still 5
    assert score_measure(D(2), D(30), D(90)) == D("1.00")  # worse than the floor is still 1


def test_the_traffic_light_follows_the_rating() -> None:
    assert [indicator_of(r) for r in (5, 4, 3, 2, 1, None)] == ["Green", "Green", "Yellow", "Red", "Red", None]


def test_measures_with_no_data_carry_no_weight() -> None:
    assert combine([(D(5), D(30)), (D(1), D(10))]) == D("4.00")
    assert combine([]) is None
    assert combine([(D(5), D(0))]) is None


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
    rules = [
        ("LEAD", "LEADS_PER_MONTH", 25, 0, 10, "count"),
        ("LEAD", "FOLLOW_UPS_PER_MONTH", 25, 0, 40, "count"),
        ("LEAD", "TASK_COMPLETION_PCT", 15, 30, 90, "pct"),
        ("LEAD", "LEAD_QUALITY", 20, 1, 4, "stars"),
        ("LEAD", "QUALIFICATION_PCT", 15, 5, 40, "pct"),
        ("DEAL", "OPPS_PER_MONTH", 15, 0, 5, "count"),
        ("DEAL", "PROGRESSION_PCT", 20, 10, 70, "pct"),
        ("DEAL", "WIN_RATE_PCT", 30, 10, 50, "pct"),
        ("DEAL", "VALUE_WIN_PCT", 20, 10, 50, "pct"),
        ("DEAL", "DEAL_QUALITY", 15, 1, 4, "stars"),
    ]
    for order, (section, code, weight, floor, target, unit) in enumerate(rules, start=1):
        insert_row(db.get_bind(), "pre.performance_rule", section=section, code=code, name=code, unit=unit,
                   weight=weight, floor_value=floor, target_value=target, sort_order=order)  # fmt: skip
    insert_row(
        db.get_bind(),
        "pre.performance_rule",
        section="OVERALL",
        code="LEAD",
        name="Lead",
        unit="weight",
        weight=40,
        sort_order=11,
    )
    insert_row(
        db.get_bind(),
        "pre.performance_rule",
        section="OVERALL",
        code="DEAL",
        name="Deal",
        unit="weight",
        weight=60,
        sort_order=12,
    )
    db.commit()


def dashboard(db: Session, **kw: object):
    return SalesPerformanceService(db, lead_manager()).dashboard(SalesPerformanceQuery(**kw))


def test_each_person_gets_two_section_ratings_and_an_overall_one(db: Session) -> None:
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
        assert (
            card.lead.rating in range(1, 6) and card.deal.rating in range(1, 6) and card.overall.rating in range(1, 6)
        )
        assert card.overall.indicator == indicator_of(card.overall.rating)
        assert {m.code for m in card.lead.metrics} == {
            "LEADS_PER_MONTH",
            "FOLLOW_UPS_PER_MONTH",
            "TASK_COMPLETION_PCT",
            "LEAD_QUALITY",
            "QUALIFICATION_PCT",
        }
    # Asha closed a deal each way; Biju closed nothing, so no win rate is held against him
    assert next(m for m in asha.deal.metrics if m.code == "WIN_RATE_PCT").value == D("50.0")
    assert next(m for m in biju.deal.metrics if m.code == "WIN_RATE_PCT").value is None
    assert next(m for m in biju.deal.metrics if m.code == "WIN_RATE_PCT").score is None
    assert asha.overall.score is not None and asha.overall.score > biju.overall.score  # type: ignore[operator]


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
    assert manager.members.green + manager.members.yellow + manager.members.red + manager.members.unrated == 2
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
    assert won_only.everyone.lead_figures.leads_generated == 7  # the status filter touches the deal section only
    by_source = dashboard(db, lead_source_id=1)
    assert by_source.everyone.lead_figures.leads_generated == 7


def test_a_salesperson_sees_only_their_own_card(db: Session) -> None:
    build_team(db)
    seed(db)
    d = SalesPerformanceService(db, mine()).dashboard(SalesPerformanceQuery(employee_id=COLLEAGUE))
    assert [c.id for c in d.people] == [ME]
    assert d.everyone.lead_figures.leads_generated == 4


def test_changing_a_rule_changes_the_rating_and_only_a_rating_manager_may(db: Session) -> None:
    build_team(db)
    seed(db)
    asha = next(c for c in dashboard(db).people if c.id == ME)
    service = SalesPerformanceService(db, lead_manager())
    rules = {r.code + r.section: r for r in service.rules()}
    leads = rules["LEADS_PER_MONTHLEAD"]
    # Four leads in the first days of a month beat a target of 10 a month by a mile; ask for far more and the score drops
    service.update_rule(
        leads.id,
        leads.row_version,
        PerformanceRuleIn(weight=D(25), floor_value=D(0), target_value=D(100000), is_active=True),
    )
    after = next(c for c in dashboard(db).people if c.id == ME)
    first = next(m for m in asha.lead.metrics if m.code == "LEADS_PER_MONTH")
    second = next(m for m in after.lead.metrics if m.code == "LEADS_PER_MONTH")
    assert second.score is not None and first.score is not None and second.score < first.score
    with pytest.raises(Forbidden):
        SalesPerformanceService(db, mine()).update_rule(
            leads.id, b"x", PerformanceRuleIn(weight=D(1), floor_value=D(0), target_value=D(1))
        )


def test_a_rule_must_keep_its_target_above_its_floor(db: Session) -> None:
    build_team(db)
    seed(db)
    service = SalesPerformanceService(db, lead_manager())
    rule = service.rules()[0]
    from trishul_api.common.errors import ApiError

    with pytest.raises(ApiError, match="above"):
        service.update_rule(
            rule.id, rule.row_version, PerformanceRuleIn(weight=D(10), floor_value=D(5), target_value=D(5))
        )
    with pytest.raises(ApiError, match="1 star"):
        service.update_rule(rule.id, rule.row_version, PerformanceRuleIn(weight=D(10)))
