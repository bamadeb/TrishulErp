"""Service scheduling, phase 1: which services a machine gets from its warranty and ASC, that planning twice changes
nothing, and that the database refuses the same service twice (migration 0113)."""

import datetime as dt
import importlib.util
import random
from dataclasses import replace
from decimal import Decimal
from itertools import pairwise
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

from trishul_api.db.models import Base
from trishul_api.modules.service.machines.maintenance import _open_status, _Step
from trishul_api.modules.service.scheduling.rules import (
    MERGE_DAYS,
    MIN_GAP_DAYS,
    Contract,
    Existing,
    Machine,
    Plan,
    Service,
    Step,
    Warranty,
    current_status,
    plan_machine,
    spread,
)

from .sqlite_db import insert_row, sqlite_engine

TODAY = dt.date(2026, 12, 30)
YEAR_END = dt.date(2027, 12, 29)
BRANCH, OTHER_BRANCH, ENGINEER, OTHER_ENGINEER = 1, 2, 11, 12
MIGRATION = Path(__file__).parents[1] / "migrations" / "versions" / "20261230_0113_service_scheduling.py"


def day(n: int) -> dt.date:
    return TODAY + dt.timedelta(days=n)


def asc(**values: Any) -> Contract:
    defaults: dict[str, Any] = {"id": 1, "start": TODAY, "end": YEAR_END, "visits_included": 6}
    return Contract(**(defaults | values))


def machine(**values: Any) -> Machine:
    defaults: dict[str, Any] = {"id": 1, "schedule_start": TODAY}
    return Machine(**(defaults | values))


def saved(before: Machine, plan: Plan) -> Machine:
    """The machine after the plan is saved, checking the unique keys at every step as SQL Server would."""
    rows = {r.id: r for r in before.existing}
    new_id = max(rows, default=0)
    for change in plan.changes:
        if change.action == "Cancel":
            assert change.existing_id is not None
            assert change.reason
            del rows[change.existing_id]
        else:
            assert change.service is not None
            if change.existing_id is None:
                new_id += 1
                rows[new_id] = Existing(id=new_id, status="Upcoming", **vars(change.service))
            else:
                rows[change.existing_id] = replace(rows[change.existing_id], **vars(change.service))
        steps = [r.step_id for r in rows.values() if r.step_id is not None]
        visits = [(r.contract_id, r.period_no) for r in rows.values() if r.contract_id is not None]
        assert len(steps) == len(set(steps)), "the same model service twice"
        assert len(visits) == len(set(visits)), "the same ASC visit twice"
    return replace(before, existing=tuple(rows.values()))


def planned(before: Machine, today: dt.date = TODAY, **options: Any) -> Machine:
    return saved(before, plan_machine(before, today, **options))


def edit(m: Machine, row_id: int, **values: Any) -> Machine:
    return replace(m, existing=tuple(replace(r, **values) if r.id == row_id else r for r in m.existing))


def visits(m: Machine) -> list[int | None]:
    return [r.period_no for r in sorted(m.existing, key=lambda r: r.due_date or dt.date.max)]


# ------------------------------------------------------------------------------------------------- ASC


def test_a_new_asc_of_12_months_and_6_visits_gets_one_every_two_months() -> None:
    result = planned(machine(contracts=[asc()]))
    dates = sorted(r.due_date for r in result.existing if r.due_date)
    assert visits(result) == [1, 2, 3, 4, 5, 6]
    assert dates[0] == day(30)
    assert all(60 <= (b - a).days <= 61 for a, b in pairwise(dates))
    assert dates[-1] < YEAR_END


def test_a_contract_behind_its_pace_gets_only_future_visits() -> None:
    behind = asc(start=day(-200), end=day(165), visits_used=1)
    result = planned(machine(contracts=[behind]))
    assert visits(result) == [2, 3, 4, 5, 6]
    assert all(r.due_date is not None and r.due_date > TODAY for r in result.existing)


def test_the_nightly_run_does_not_push_visits_forward() -> None:
    first = planned(machine(contracts=[asc()]))
    for later in (0, 1, 29, 45, 200):  # the first visits become overdue and stay so
        assert plan_machine(first, day(later)).changes == []


def test_a_breakdown_visit_takes_one_planned_visit_and_spreads_the_rest() -> None:
    first = planned(machine(contracts=[asc()]))
    after = planned(replace(first, contracts=[asc(visits_used=1)]), day(10))
    assert visits(after) == [2, 3, 4, 5, 6]
    assert {r.due_date for r in after.existing} == set(spread(5, day(10), YEAR_END))


def test_a_planned_visit_that_was_made_leaves_the_others_alone() -> None:
    m = planned(machine(contracts=[asc()]))
    raised = edit(m, 1, status="Call raised", visit_counted=False)
    assert plan_machine(raised, day(30)).changes == []
    # The engineer reaches the site: the contract counts the visit before the call is completed.
    at_site = replace(edit(raised, 1, visit_counted=True), contracts=[asc(visits_used=1)])
    assert plan_machine(at_site, day(30)).changes == []
    done = edit(at_site, 1, status="Done")
    assert plan_machine(done, day(30)).changes == []


def test_a_later_visit_made_first_still_leaves_the_right_number() -> None:
    m = planned(machine(contracts=[asc()]))
    early = replace(edit(m, 5, status="Done", visit_counted=True), contracts=[asc(visits_used=1)])
    assert plan_machine(early, day(5)).changes == []


def test_a_skipped_visit_is_not_planned_again() -> None:
    m = edit(planned(machine(contracts=[asc()])), 2, status="Skipped")
    assert plan_machine(m, day(1)).changes == []


def test_a_visit_moved_by_hand_stays_where_it_was_put() -> None:
    m = edit(planned(machine(contracts=[asc()])), 2, changed_by_hand=True, due_date=day(100), engineer_id=99)
    after = planned(replace(m, contracts=[asc(visits_used=1)]), day(3), respread=True)
    moved = next(r for r in after.existing if r.id == 2)
    assert (moved.due_date, moved.engineer_id) == (day(100), 99)
    assert len(after.existing) == 5


@pytest.mark.parametrize(
    "contracts",
    [[asc(visits_used=6)], [asc(visits_used=8)], [asc(end=day(-1), start=day(-365))], []],
    ids=["all used", "over-used", "expired", "cancelled"],
)
def test_an_asc_with_nothing_left_has_its_untouched_visits_cancelled(contracts: list[Contract]) -> None:
    m = edit(planned(machine(contracts=[asc()])), 1, status="Done", visit_counted=True)
    after = planned(replace(m, contracts=contracts))
    assert [r.status for r in after.existing] == ["Done"]


def test_a_service_moved_by_hand_is_reported_when_its_asc_is_over() -> None:
    m = edit(planned(machine(contracts=[asc()])), 2, changed_by_hand=True)
    plan = plan_machine(replace(m, contracts=[]), TODAY)
    assert [r.code for r in plan.reviews] == ["ASC_OVER"]
    assert 2 not in [c.existing_id for c in plan.changes]


def test_visits_are_a_week_apart_and_the_rest_reported() -> None:
    plan = plan_machine(machine(contracts=[asc(start=day(-340), end=day(22))]), TODAY)
    assert len(plan.changes) == 3
    assert [r.code for r in plan.reviews] == ["VISITS_DO_NOT_FIT"]
    after = saved(machine(contracts=[asc(start=day(-340), end=day(22))]), plan)
    again = plan_machine(after, day(10))
    assert again.changes == []
    assert [r.code for r in again.reviews] == ["VISITS_DO_NOT_FIT"]


@pytest.mark.parametrize("change", [{"changed_by_hand": True}, {"status": "Skipped"}, {"status": "Call raised"}])
def test_changing_a_visit_near_the_end_does_not_bring_another(change: dict[str, Any]) -> None:
    m = planned(machine(contracts=[asc(start=day(-200), end=day(12), visits_included=4, visits_used=1)]))
    assert len(m.existing) == 1
    assert plan_machine(edit(m, 1, **change), TODAY).changes == []


def test_new_dates_when_the_asc_is_extended_or_shortened() -> None:
    m = planned(machine(contracts=[asc()]))
    longer = replace(m, contracts=[asc(end=day(700))])
    assert {r.due_date for r in planned(longer, respread=True).existing} == set(spread(6, TODAY, day(700)))
    shorter = planned(replace(m, contracts=[asc(end=day(200))]))
    assert all(r.due_date is not None and r.due_date <= day(200) for r in shorter.existing)


def test_two_ascs_on_the_same_days_plan_one_and_report_the_other() -> None:
    m = machine(contracts=[asc(id=1, start=day(-100)), asc(id=2, start=day(-50))])
    plan = plan_machine(m, TODAY)
    assert {c.service.contract_id for c in plan.changes if c.service} == {2}
    assert [(r.code, r.contract_id) for r in plan.reviews] == [("OVERLAPPING_ASC", 1)]


def test_a_renewal_after_the_current_asc_is_planned_too() -> None:
    m = machine(contracts=[asc(id=1, end=day(60), start=day(-300), visits_used=5), asc(id=2, start=day(61))])
    plan = plan_machine(m, TODAY)
    assert plan.reviews == []
    assert [c.service.contract_id for c in plan.changes if c.service] == [1, 2, 2, 2, 2, 2, 2]


def test_an_asc_without_a_visit_count_is_reported() -> None:
    plan = plan_machine(machine(contracts=[asc(visits_included=None)]), TODAY)
    assert plan.changes == []
    assert [r.code for r in plan.reviews] == ["NO_VISIT_COUNT"]


# -------------------------------------------------------------------------------------------- warranty

STEPS = (
    Step(1, "50 h", due_at_hmr=50, due_after_days=30),
    Step(2, "250 h", due_at_hmr=250, due_after_days=120),
    Step(3, "500 h", due_at_hmr=500, due_after_days=240),
    Step(4, "2000 h", due_at_hmr=2000, due_after_days=500),
)
COVER = Warranty(TODAY, day(365))


def steps(plan: Plan) -> list[int | None]:
    return [c.service.step_id for c in plan.changes if c.service]


def test_steps_inside_the_warranty_are_planned() -> None:
    plan = plan_machine(machine(warranty=COVER, steps=STEPS), TODAY)
    assert [(c.service.step_id, c.service.due_date, c.service.source) for c in plan.changes if c.service] == [
        (1, day(30), "Warranty"),
        (2, day(120), "Warranty"),
        (3, day(240), "Warranty"),
    ]


def test_the_warranty_hours_limit_ends_the_steps_too() -> None:
    limited = replace(COVER, hours_limit=250)
    assert steps(plan_machine(machine(warranty=limited, steps=STEPS), TODAY)) == [1, 2]


def test_nothing_is_planned_without_warranty_dates_or_after_the_warranty() -> None:
    assert plan_machine(machine(steps=STEPS), TODAY).changes == []
    old = machine(schedule_start=day(-400), warranty=Warranty(day(-400), day(-35)), steps=STEPS)
    assert plan_machine(old, TODAY).changes == []


def test_steps_past_by_date_or_hours_are_not_created() -> None:
    m = machine(schedule_start=day(-60), warranty=Warranty(day(-60), day(305)), steps=STEPS)
    assert steps(plan_machine(m, TODAY)) == [2, 3]
    assert steps(plan_machine(replace(m, current_hmr=Decimal("260.0")), TODAY)) == [3]


def test_a_planned_step_becomes_overdue_and_stays() -> None:
    m = planned(machine(warranty=COVER, steps=STEPS))
    assert plan_machine(m, day(31)).changes == []


def test_earlier_steps_go_when_a_later_one_was_done() -> None:
    m = edit(planned(machine(warranty=COVER, steps=STEPS)), 2, status="Done", source="Model")
    after = planned(m, day(121))
    assert [r.step_id for r in after.existing] == [2, 3]


def test_a_step_already_marked_done_is_not_planned_again() -> None:
    done = Existing(id=7, status="Done", step_id=1)  # marked on the machine page before scheduling existed
    assert steps(plan_machine(machine(warranty=COVER, steps=STEPS, existing=[done]), TODAY)) == [2, 3]


# ---------------------------------------------------------------------------------- warranty with an ASC


def test_a_step_near_an_asc_visit_is_one_service_on_the_steps_date() -> None:
    m = machine(warranty=COVER, steps=[Step(1, "Free service", due_after_days=100)], contracts=[asc()])
    after = planned(m)  # visits on days 30, 91, 152 ...: the second is 9 days before the step
    both = [r for r in after.existing if r.step_id == 1]
    assert [(r.due_date, r.contract_id, r.period_no, r.source) for r in both] == [(day(100), 1, 2, "ASC")]
    assert len(after.existing) == 6
    assert plan_machine(after, TODAY).changes == []


def test_a_step_far_from_every_visit_stays_separate() -> None:
    m = machine(warranty=COVER, steps=[Step(1, "Free service", due_after_days=121)], contracts=[asc()])
    assert len(planned(m).existing) == 7


def test_an_asc_added_later_takes_over_the_warranty_service() -> None:
    m = planned(machine(warranty=COVER, steps=[Step(1, "Free service", due_after_days=100)]))
    after = planned(replace(m, contracts=[asc()]))
    assert len(after.existing) == 6
    assert [r.period_no for r in after.existing if r.step_id == 1] == [2]


def test_the_warranty_service_comes_back_when_the_asc_is_cancelled() -> None:
    m = planned(machine(warranty=COVER, steps=[Step(1, "Free service", due_after_days=100)], contracts=[asc()]))
    after = planned(replace(m, contracts=[]))
    assert [(r.step_id, r.contract_id, r.due_date, r.source) for r in after.existing] == [
        (1, None, day(100), "Warranty")
    ]


# ------------------------------------------------------------------------------ who, status, any machine


def test_engineer_and_branch_come_from_the_asc_then_the_machine() -> None:
    m = machine(selling_branch_id=BRANCH, engineer_id=ENGINEER)
    own = plan_machine(replace(m, contracts=[asc(branch_id=OTHER_BRANCH, engineer_id=OTHER_ENGINEER)]), TODAY)
    assert {(c.service.branch_id, c.service.engineer_id) for c in own.changes if c.service} == {
        (OTHER_BRANCH, OTHER_ENGINEER)
    }
    fallback = plan_machine(replace(m, contracts=[asc()]), TODAY)
    assert {(c.service.branch_id, c.service.engineer_id) for c in fallback.changes if c.service} == {(BRANCH, ENGINEER)}
    nobody = plan_machine(machine(contracts=[asc()]), TODAY)
    assert {c.service.engineer_id for c in nobody.changes if c.service} == {None}


def test_a_new_contract_engineer_takes_the_open_visits_without_moving_them() -> None:
    m = planned(machine(contracts=[asc(engineer_id=ENGINEER)]))
    after = planned(replace(m, contracts=[asc(engineer_id=OTHER_ENGINEER)]), day(5))
    assert {r.engineer_id for r in after.existing} == {OTHER_ENGINEER}
    assert [r.due_date for r in after.existing] == [r.due_date for r in m.existing]


@pytest.mark.parametrize("days", [None, -1, 0, 15, 16])
@pytest.mark.parametrize("hours", [None, "0", "449.9", "450", "500", "510", "510.1"])
def test_status_is_the_same_as_on_maintenance_due(days: int | None, hours: str | None) -> None:
    hmr = Decimal(hours) if hours else None
    due = None if days is None else day(days)
    step = _Step(1, "500 h", 500, None if days is None else 1, 10, False)
    expected = _open_status(step, due, hmr, TODAY, TODAY, 15)[0]
    assert current_status("Upcoming", due, 500, TODAY, hmr, 10) == expected


def test_a_finished_service_keeps_its_status() -> None:
    assert current_status("Call raised", day(-9), None, TODAY) == "Call raised"


def test_any_machine_planned_twice_changes_nothing_and_never_has_duplicates() -> None:
    """Random machines living through half a year of random events; saved() checks the unique keys at every step."""
    rng = random.Random(113)  # noqa: S311 - test data
    for _ in range(1500):
        m = _random_machine(rng)
        today = TODAY
        for _ in range(4):
            m = planned(m, today, respread=rng.random() < 0.3)
            assert plan_machine(m, today).changes == []
            _check(m)
            today += dt.timedelta(days=rng.randrange(60))
            m = _event(m, rng)


def _random_machine(rng: random.Random) -> Machine:
    start = day(-rng.randrange(500))
    contracts = []
    for n in range(rng.randrange(4)):
        begins = day(rng.randrange(-400, 60))
        included = rng.randrange(1, 13)
        contracts.append(
            asc(
                id=n + 1,
                start=begins,
                end=begins + dt.timedelta(days=rng.randrange(20, 800)),
                visits_included=included,
                visits_used=rng.randrange(included + 2),
            )
        )
    return machine(
        schedule_start=start,
        warranty=Warranty(start, start + dt.timedelta(days=rng.choice((365, 730)))) if rng.random() < 0.7 else None,
        steps=[Step(n, f"S{n}", due_after_days=rng.randrange(1, 900)) for n in range(1, rng.randrange(1, 9))],
        contracts=contracts,
    )


def _event(m: Machine, rng: random.Random) -> Machine:
    if m.contracts and rng.random() < 0.5:  # a breakdown visit, or the ASC is cancelled
        changed = list(m.contracts)
        n = rng.randrange(len(changed))
        if rng.random() < 0.8:
            changed[n] = replace(changed[n], visits_used=changed[n].visits_used + 1)
        else:
            del changed[n]
        m = replace(m, contracts=changed)
    if m.existing and rng.random() < 0.7:
        row = rng.choice(list(m.existing))
        kind = rng.randrange(3)
        if kind == 0 and row.status == "Upcoming" and row.due_date:
            moved = row.due_date + dt.timedelta(days=rng.randrange(40))
            return edit(m, row.id, changed_by_hand=True, due_date=moved)
        return edit(m, row.id, status="Done" if kind == 1 else "Skipped")
    return m


def _check(m: Machine) -> None:
    for contract in m.contracts:
        mine = [r for r in m.existing if r.contract_id == contract.id]
        free = sorted(r.due_date for r in mine if not r.fixed and r.due_date)
        assert len(free) <= contract.left
        assert all(contract.start <= date <= contract.end for date in free)
        if all(r.step_id is None for r in mine):  # merged visits sit on the step's date instead
            assert all((b - a).days >= MIN_GAP_DAYS for a, b in pairwise(free))
    assert MERGE_DAYS >= MIN_GAP_DAYS


# ------------------------------------------------------------------------------------------ the database


@pytest.fixture(scope="module")
def migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location("service_scheduling", MIGRATION)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def db(migration: ModuleType) -> Engine:
    """svc.planned_service with the migration's own unique indexes."""
    engine = sqlite_engine(["svc.planned_service"])
    with engine.begin() as connection:
        for name, (columns, where) in migration.UNIQUE_INDEXES.items():
            rule = where.replace("N'", "'")
            connection.execute(text(f"CREATE UNIQUE INDEX svc.{name} ON planned_service ({columns}) WHERE {rule}"))
    return engine


def add(db: Engine, **values: Any) -> int:
    return insert_row(
        db, "svc.planned_service", **{"machine_unit_id": 1, "status": "Upcoming", "source": "ASC"} | values
    )


def test_the_same_model_service_twice_is_refused(db: Engine) -> None:
    add(db, schedule_template_id=5, source="Warranty")
    add(db, schedule_template_id=6, source="Warranty")
    add(db, schedule_template_id=5, source="Warranty", machine_unit_id=2)
    with pytest.raises(IntegrityError):
        add(db, schedule_template_id=5, source="Model", status="Done")


def test_the_same_asc_visit_twice_is_refused(db: Engine) -> None:
    add(db, service_contract_id=5, period_no=1)
    add(db, service_contract_id=5, period_no=2)
    with pytest.raises(IntegrityError):
        add(db, service_contract_id=5, period_no=1)


def test_a_cancelled_or_reopened_service_can_be_planned_again(db: Engine) -> None:
    add(db, service_contract_id=5, period_no=1, status="Cancelled")
    add(db, service_contract_id=5, period_no=1, is_active=False)
    add(db, service_contract_id=5, period_no=1)


def test_a_plan_fits_the_table(db: Engine) -> None:
    m = machine(warranty=COVER, steps=STEPS, contracts=[asc()])
    names = {
        "step_id": "schedule_template_id",
        "contract_id": "service_contract_id",
        "engineer_id": "engineer_employee_id",
    }
    for change in plan_machine(m, TODAY).changes:
        assert isinstance(change.service, Service)
        add(db, **{names.get(key, key): value for key, value in vars(change.service).items()})


def test_the_model_has_the_columns_of_the_migration(migration: ModuleType) -> None:
    columns = Base.metadata.tables["svc.planned_service"].columns
    for name, definition in migration.COLUMNS.items():
        assert columns[name].nullable == ("NOT NULL" not in definition), name


def test_only_the_agreed_roles_manage_schedules(migration: ModuleType) -> None:
    manage = {role for role, code in migration.GRANTS if code == "svc.schedule.manage"}
    view = {role for role, code in migration.GRANTS if code == "svc.schedule.view"}
    assert manage == {"ADMIN", "SERVICE_MANAGER", "ASC_MANAGER", "TEAM_LEAD"}
    assert view - manage == {"SERVICE_ENGINEER", "MANAGEMENT"}
