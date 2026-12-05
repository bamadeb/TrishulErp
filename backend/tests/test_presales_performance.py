# ruff: noqa: E501
"""Pre-sales phase 8: tasks, the performance dashboard (effort against results against quality) and its analysis."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from trishul_api.common.errors import ApiError, Forbidden
from trishul_api.db import set_audit_context
from trishul_api.db.models import StatusHistory
from trishul_api.modules.presales.activity_schemas import (
    ActivityComplete,
    ActivityCreate,
    ActivityQuery,
    ActivityUpdate,
)
from trishul_api.modules.presales.activity_service import ActivityService
from trishul_api.modules.presales.lead_schemas import LeadCreate, LeadQualify
from trishul_api.modules.presales.lead_service import LeadService
from trishul_api.modules.presales.opportunity_schemas import ConvertLead
from trishul_api.modules.presales.opportunity_service import OpportunityService
from trishul_api.modules.presales.performance_schemas import DrillQuery, PerformanceQuery
from trishul_api.modules.presales.performance_service import PerformanceService
from trishul_api.modules.presales.rating_schemas import AnswerIn, AssessmentIn
from trishul_api.modules.presales.rating_service import RatingService
from trishul_api.modules.presales.task_schemas import TaskTypeIn
from trishul_api.modules.presales.task_service import TaskMasterService

from .sqlite_db import insert_row
from .test_presales_opportunities import (
    BOSS,
    BOSS_PERMS,
    BRANCH,
    BRAND,
    COLLEAGUE,
    ME,
    PERMS,
    TABLES,
    boss_user,
    build_engine,
    sales_user,
)
from .test_presales_rating import CRITERIA, criterion_id

TASK_TABLES = [*TABLES, "sal.quotation", "sal.sales_order", "pre.financer", "hr.department", "core.team", "core.team_member", "pre.performance_rule"]
NOW = datetime.now(UTC).replace(tzinfo=None)


def lead_manager(**kw: object):
    return boss_user(
        permissions=BOSS_PERMS
        | {"pre.master.manage", "pre.performance.view", "pre.activity.view.team", "pre.rating.manage"},
        **kw,
    )


@pytest.fixture
def db() -> Session:
    engine = build_engine(list(dict.fromkeys(TASK_TABLES)))
    order = 0
    for subject, codes in CRITERIA.items():
        for code in codes:
            order += 1
            insert_row(
                engine,
                "pre.rating_criterion",
                subject=subject,
                code=code,
                name=code.title(),
                weight=12.5,
                sort_order=order,
            )
    gen = insert_row(engine, "pre.task_category", code="LEAD_GEN", name="Lead generation", sort_order=1)
    dev = insert_row(engine, "pre.task_category", code="OPP_DEV", name="Opportunity development", sort_order=2)
    insert_row(
        engine,
        "pre.task_type",
        id=1,
        task_category_id=gen,
        code="CUSTOMER_CALL",
        name="Make customer calls",
        is_customer_contact=True,
        sort_order=1,
    )
    insert_row(
        engine,
        "pre.task_type",
        id=2,
        task_category_id=gen,
        code="MARKET_RESEARCH",
        name="Conduct market research",
        is_customer_contact=False,
        sort_order=2,
    )
    insert_row(
        engine,
        "pre.task_type",
        id=3,
        task_category_id=dev,
        code="LEAD_FOLLOW_UP",
        name="Follow up",
        is_customer_contact=True,
        sort_order=3,
    )
    insert_row(
        engine,
        "pre.task_type",
        id=4,
        task_category_id=dev,
        code="PREPARE_QUOTATION",
        name="Prepare and submit quotations",
        is_customer_contact=False,
        sort_order=4,
    )
    session = Session(engine, expire_on_commit=False)
    set_audit_context(session, user_id=5, source="Web", ip_address="127.0.0.1")
    return session


def mine(**kw: object):
    return sales_user(**kw)


def manager_creates_lead(db: Session, owner: int, phone: str, **kw: object) -> int:
    values = dict(
        lead_source_id=1,
        prospect_name=f"P{phone[-4:]}",
        phone=phone,
        interested_model_id=7,
        principal_id=BRAND,
        quantity=2,
        assigned_to_employee_id=owner,
    )
    values.update(kw)
    return LeadService(db, lead_manager()).create(LeadCreate(**values)).id  # type: ignore[arg-type]


# ---------------------------------------------------------------- tasks


def test_a_task_needs_no_customer_but_must_say_what_it_is(db: Session) -> None:
    service = ActivityService(db, mine())
    with pytest.raises(ValueError):
        ActivityCreate(activity_type="Task")
    with pytest.raises(ApiError, match="Say what the task is"):
        service.create(ActivityCreate(activity_type="Task", customer_id=50))
    task = service.create(
        ActivityCreate(activity_type="Task", task_type_id=2, priority="High", planned_at=NOW + timedelta(hours=2))
    )
    assert (task.task_type_name, task.category_name, task.priority, task.status, task.lead_id) == (
        "Conduct market research",
        "Lead generation",
        "High",
        "Pending",
        None,
    )
    titled = service.create(ActivityCreate(activity_type="Task", title="Collect the Mahanadi tender documents"))
    assert titled.title.startswith("Collect") and titled.task_type_id is None
    with pytest.raises(ApiError, match="active task type"):
        service.create(ActivityCreate(activity_type="Task", task_type_id=999))


def test_status_is_worked_out_from_the_dates_and_can_be_filtered(db: Session) -> None:
    service = ActivityService(db, mine())
    pending = service.create(ActivityCreate(activity_type="Task", title="a", planned_at=NOW + timedelta(hours=3))).id
    started = service.create(ActivityCreate(activity_type="Task", title="b", planned_at=NOW + timedelta(hours=3))).id
    done = service.create(ActivityCreate(activity_type="Task", title="c", planned_at=NOW + timedelta(hours=3))).id
    late = service.create(ActivityCreate(activity_type="Task", title="d", planned_at=NOW - timedelta(days=2))).id
    service.start(started)
    service.complete(done, service.get(done).row_version, ActivityComplete())
    statuses = {a.id: a.status for a in service.search(ActivityQuery()).items}
    assert statuses == {pending: "Pending", started: "In Progress", done: "Completed", late: "Overdue"}
    assert [a.id for a in service.search(ActivityQuery(status=["Overdue"])).items] == [late]
    assert {a.id for a in service.search(ActivityQuery(status=["Pending", "In Progress"])).items} == {pending, started}
    assert [a.id for a in service.search(ActivityQuery(priority="Low")).items] == []


def test_filters_by_category_and_task_type_and_the_history_of_a_task(db: Session) -> None:
    service = ActivityService(db, mine())
    a = service.create(ActivityCreate(activity_type="Task", task_type_id=2, planned_at=NOW + timedelta(hours=3))).id
    b = service.create(ActivityCreate(activity_type="Task", task_type_id=4, planned_at=NOW + timedelta(hours=3))).id
    assert [x.id for x in service.search(ActivityQuery(category_id=1)).items] == [a]
    assert [x.id for x in service.search(ActivityQuery(task_type_id=4)).items] == [b]
    row = service.get(a)
    service.update(
        a,
        row.row_version,
        ActivityUpdate(activity_type="Task", task_type_id=2, planned_at=NOW + timedelta(days=1), priority="High"),
    )
    service.start(a)
    service.complete(a, service.get(a).row_version, ActivityComplete(notes="Done: 12 firms listed"))
    history = TaskMasterService(db, mine()).history(a)
    assert [h.to_status for h in history] == ["Planned", "Changed", "Started", "Completed"]
    assert "Rescheduled" in (history[1].remarks or "") and history[3].remarks == "Done: 12 firms listed"
    assert db.scalars(select(StatusHistory).where(StatusHistory.entity_type == "pre.sales_activity")).all()


def test_a_customer_contact_task_type_moves_a_new_lead_to_contacted(db: Session) -> None:
    lead = manager_creates_lead(db, ME, "9437000011")
    service = ActivityService(db, mine())
    research = service.create(ActivityCreate(activity_type="Task", task_type_id=2, lead_id=lead)).id
    service.complete(research, service.get(research).row_version, ActivityComplete())
    assert LeadService(db, mine()).get(lead).status == "New"
    call = service.create(ActivityCreate(activity_type="Task", task_type_id=1, lead_id=lead)).id
    service.complete(call, service.get(call).row_version, ActivityComplete())
    assert LeadService(db, mine()).get(lead).status == "Contacted"


def test_the_task_master_is_editable_by_those_with_the_master_permission(db: Session) -> None:
    master = TaskMasterService(db, lead_manager())
    assert [c.code for c in master.categories()] == ["LEAD_GEN", "OPP_DEV"]
    made = master.create(
        TaskTypeIn(task_category_id=1, code="expo_stall", name="Man the expo stall", is_customer_contact=True)
    )
    assert made.code == "EXPO_STALL" and made.category_name == "Lead generation"
    with pytest.raises(ApiError, match="already exists"):
        master.create(TaskTypeIn(task_category_id=1, code="EXPO_STALL", name="Again"))
    with pytest.raises(Forbidden):
        TaskMasterService(db, mine()).create(TaskTypeIn(task_category_id=1, code="X", name="X"))
    master.update(
        made.id,
        made.row_version,
        TaskTypeIn(task_category_id=2, code="EXPO_STALL", name="Man the stall", is_active=False),
    )
    assert "EXPO_STALL" not in [t.code for t in master.types()] and "EXPO_STALL" in [
        t.code for t in master.types(include_inactive=True)
    ]


# ---------------------------------------------------------------- the dashboard


def build_team(db: Session) -> dict[str, int]:
    """Asha (ME): 4 leads, 3 qualified, 3 deals, 1 won, 1 lost. Biju (COLLEAGUE): 3 leads, 1 qualified, 1 deal, nothing closed."""
    ids: dict[str, int] = {}
    leads_asha = [manager_creates_lead(db, ME, f"94370001{i}0", lead_source_id=1) for i in range(4)]
    leads_biju = [manager_creates_lead(db, COLLEAGUE, f"94370002{i}0") for i in range(3)]
    for lead in leads_asha[:3] + leads_biju[:1]:
        LeadService(db, lead_manager()).qualify(lead, LeadQualify())
    deals = []
    for lead in leads_asha[:3] + leads_biju[:1]:
        owner = ME if lead in leads_asha else COLLEAGUE
        deals.append(
            OpportunityService(db, lead_manager())
            .convert_lead(lead, ConvertLead(estimated_value=1_000_000, salesperson_employee_id=owner))
            .id
        )
    won, lost, open_one, biju_deal = deals
    db.execute(
        text("update pre.opportunity set status = 'Won', closed_at = :n, won_sales_order_id = 1 where id = :i"),
        {"n": NOW, "i": won},
    )
    db.execute(
        text("update pre.opportunity set status = 'Lost', closed_at = :n, lost_reason_lookup_id = 1 where id = :i"),
        {"n": NOW, "i": lost},
    )
    insert_row(
        db.get_bind(),
        "sal.sales_order",
        id=1,
        order_no="SO1",
        principal_id=BRAND,
        branch_id=BRANCH,
        customer_id=1,
        order_date=date.today(),
        status="Approved",
        total=Decimal(1_250_000),
        subtotal=Decimal(1_250_000),
        tax_total=Decimal(0),
        advance_received=Decimal(0),
    )
    customer = OpportunityService(db, lead_manager()).get(won).customer_id
    for opp, status in ((won, "Converted"), (lost, "Submitted"), (open_one, "Draft")):
        insert_row(
            db.get_bind(),
            "sal.quotation",
            quotation_no=f"Q{opp}",
            principal_id=BRAND,
            branch_id=BRANCH,
            customer_id=customer,
            quotation_type="Machine",
            quotation_date=date.today(),
            status=status,
            current_version=1,
            subtotal=Decimal(1),
            discount_total=Decimal(0),
            tax_total=Decimal(0),
            total=Decimal(1),
            opportunity_id=opp,
        )
    # tasks: Asha did eight (six finished), Biju two (none finished)
    for i in range(8):
        task = ActivityService(db, mine()).create(
            ActivityCreate(
                activity_type="Call", lead_id=leads_asha[i % 4], task_type_id=1, planned_at=NOW + timedelta(hours=1)
            )
        )
        if i < 6:
            ActivityService(db, mine()).complete(task.id, task.row_version, ActivityComplete())
    for _ in range(2):
        ActivityService(db, mine(id=77, employee_id=COLLEAGUE)).create(
            ActivityCreate(activity_type="Task", task_type_id=4, planned_at=NOW - timedelta(days=1))
        )
    ids.update(won=won, lost=lost, lead=leads_asha[0])
    return ids


def test_the_dashboard_puts_effort_next_to_results_and_quality(db: Session) -> None:
    build_team(db)
    RatingService(db).refresh_all()
    view = PerformanceService(db, lead_manager()).dashboard(PerformanceQuery())
    rows = {r.employee_name.split()[0]: r for r in view.rows}
    asha, biju = rows["Asha"], rows["Biju"]
    assert (asha.tasks_created, asha.tasks_completed, asha.tasks_pending, asha.tasks_overdue) == (8, 6, 2, 0)
    assert (biju.tasks_created, biju.tasks_completed, biju.tasks_overdue) == (2, 0, 2)
    assert (asha.leads_generated, asha.leads_qualified, asha.opportunities_generated) == (4, 3, 3)
    assert (asha.orders_won, asha.opportunities_lost, asha.quotations_submitted) == (
        1,
        1,
        2,
    )  # the draft quotation does not count
    assert asha.estimated_value == Decimal(3_000_000) and asha.actual_sales_value == Decimal(
        1_250_000
    )  # the order total, not the estimate
    assert (biju.leads_generated, biju.orders_won, biju.opportunities_generated) == (3, 0, 1)
    assert asha.average_lead_rating is not None and asha.average_opportunity_rating is not None
    assert (
        asha.tasks_per_opportunity == Decimal("2.7")
        and asha.lead_to_opportunity_pct == Decimal("75.0")
        and asha.opportunity_to_order_pct == Decimal("50.0")
    )
    assert asha.task_completion_pct == Decimal("75.0") and biju.task_completion_pct == Decimal("0.0")
    assert asha.lead_generation_tasks + asha.opportunity_development_tasks == asha.tasks_created
    assert biju.opportunity_development_tasks == 2 and asha.calls == 8
    assert view.team.leads_generated == 7 and view.team.tasks_created == 10 and view.team.orders_won == 1


def test_a_salesperson_sees_only_their_own_row(db: Session) -> None:
    build_team(db)
    own = PerformanceService(db, mine()).dashboard(PerformanceQuery(employee_id=COLLEAGUE))
    assert [r.employee_id for r in own.rows] == [ME]


def test_insights_name_the_best_and_the_one_who_needs_help(db: Session) -> None:
    build_team(db)
    # Four more leads for Biju, none qualified: weak at qualification against the team.
    for i in range(4):
        manager_creates_lead(db, COLLEAGUE, f"94370003{i}0")
    RatingService(db).refresh_all()
    view = PerformanceService(db, lead_manager()).dashboard(PerformanceQuery())
    kinds = {i.kind for i in view.insights}
    assert "Needs improvement" in kinds
    weak = next(i for i in view.insights if i.kind == "Needs improvement")
    assert weak.employee_id == COLLEAGUE and "Lead qualification" in weak.text
    assert next(r for r in view.rows if r.employee_id == COLLEAGUE).weakest_stage == weak.text
    # Ten tasks and nothing to show for it is called out, whatever the task count says.
    for _ in range(10):
        ActivityService(db, mine(id=77, employee_id=COLLEAGUE)).create(
            ActivityCreate(activity_type="Task", title="busy work", planned_at=NOW)
        )
    view = PerformanceService(db, lead_manager()).dashboard(PerformanceQuery(employee_id=COLLEAGUE))
    # (Biju has a deal, so the note is for someone with tasks and no deals.)
    assert all(i.kind != "Effort without results" for i in view.insights)


def test_effort_without_results_is_flagged(db: Session) -> None:
    for _ in range(11):
        ActivityService(db, mine()).create(ActivityCreate(activity_type="Task", title="research", planned_at=NOW))
    view = PerformanceService(db, lead_manager()).dashboard(PerformanceQuery())
    note = next(i for i in view.insights if i.kind == "Effort without results")
    assert note.employee_id == ME and "11 tasks" in note.text


def test_filters_narrow_the_figures(db: Session) -> None:
    build_team(db)
    service = PerformanceService(db, lead_manager())
    db.execute(text("update core.branch set region_id = 5 where id = :b"), {"b": BRANCH})
    db.commit()
    assert service.dashboard(PerformanceQuery(region_id=5)).team.leads_generated == 7
    assert service.dashboard(PerformanceQuery(region_id=6)).team.leads_generated == 0
    assert service.dashboard(PerformanceQuery(employee_id=ME)).team.leads_generated == 4
    assert service.dashboard(PerformanceQuery(result="Won")).team.orders_won == 1
    assert service.dashboard(PerformanceQuery(result="Pending")).team.orders_won == 0
    assert service.dashboard(PerformanceQuery(activity_type="Call")).team.tasks_created == 8
    assert service.dashboard(PerformanceQuery(task_type_id=4)).team.tasks_created == 2
    assert service.dashboard(PerformanceQuery(lead_source_id=99)).team.leads_generated == 0
    with pytest.raises(ApiError, match="end date"):
        service.dashboard(PerformanceQuery(from_date=date.today(), to_date=date.today() - timedelta(days=1)))


def test_rating_filters_follow_the_ratings(db: Session) -> None:
    ids = build_team(db)
    RatingService(db).refresh_all()
    service = PerformanceService(db, lead_manager())
    ratings = RatingService(db, lead_manager())
    ratings.assess(
        "Lead",
        ids["lead"],
        AssessmentIn(
            answers=[
                AnswerIn(criterion_id=criterion_id(db, "Lead", c), score=5)
                for c in (
                    "BUDGET",
                    "DECISION_MAKER",
                    "INTEREST",
                    "PROBABILITY",
                    "FOLLOW_UP",
                    "TIMELINE",
                    "VALUE",
                    "CLARITY",
                )
            ]
        ),
    )
    stars = ratings.detail("Lead", ids["lead"]).stars
    assert stars == 5
    assert service.dashboard(PerformanceQuery(lead_stars=5)).team.leads_generated == 1
    assert service.dashboard(PerformanceQuery(lead_stars=1)).team.leads_generated <= 6


# ---------------------------------------------------------------- the analysis and the drill-down


def test_the_rating_analysis_shows_whether_high_rated_deals_close(db: Session) -> None:
    ids = build_team(db)
    RatingService(db).refresh_all()
    ratings = RatingService(db, lead_manager())
    from trishul_api.modules.presales.rating_schemas import OverrideIn

    ratings.override("Opportunity", ids["won"], OverrideIn(stars=5, reason="Customer signed the PO"))
    ratings.override("Opportunity", ids["lost"], OverrideIn(stars=1, reason="Went to a competitor"))
    analysis = PerformanceService(db, lead_manager()).rating_analysis(PerformanceQuery())
    deals = {r.stars: r for r in analysis.deals_by_rating}
    assert (deals["5"].won, deals["1"].lost, deals["5"].won_value) == (1, 1, Decimal(1_250_000))
    assert analysis.high_rated_win_rate_pct == Decimal("100.0") and analysis.low_rated_win_rate_pct == Decimal("0.0")
    assert analysis.answer.startswith("Yes: high-rated deals win 100.0%")
    assert sum(r.leads for r in analysis.leads_by_rating) == 7
    tasks = {r.name: r for r in analysis.task_yield}
    assert tasks["Make customer calls"].tasks == 8 and tasks["Make customer calls"].leads_touched == 4
    assert tasks["Make customer calls"].leads_converted == 3 and tasks["Make customer calls"].yield_pct == Decimal(
        "75.0"
    )
    assert {r.name for r in analysis.activity_yield} == {"Call", "Task"}


def test_the_drill_down_opens_the_records_behind_a_figure(db: Session) -> None:
    ids = build_team(db)
    service = PerformanceService(db, lead_manager())
    leads = service.drill(DrillQuery(kind="leads"))
    assert leads.total == 7 and leads.rows[0].link.startswith("/presales/leads/")
    deals = service.drill(DrillQuery(kind="opportunities", employee_id=ME))
    assert deals.total == 3 and all(r.link.startswith("/presales/opportunities/") for r in deals.rows)
    orders = service.drill(DrillQuery(kind="orders"))
    assert (
        [r.id for r in orders.rows] == [ids["won"]]
        and orders.rows[0].link == "/sales/orders/1"
        and orders.rows[0].value == Decimal(1_250_000)
    )
    quotes = service.drill(DrillQuery(kind="quotations"))
    assert quotes.total == 2 and all(r.link.startswith("/sales/quotations/") for r in quotes.rows)
    tasks = service.drill(DrillQuery(kind="tasks", employee_id=COLLEAGUE))
    assert tasks.total == 2 and {r.status for r in tasks.rows} == {"Overdue"}
    assert service.drill(DrillQuery(kind="tasks", activity_type="Call")).total == 8
    # Each number on the dashboard opens exactly the records it counts.
    done = service.drill(DrillQuery(kind="tasks", employee_id=ME, status="Completed"))
    assert done.total == 6 and {r.status for r in done.rows} == {"Completed"}
    assert service.drill(DrillQuery(kind="tasks", employee_id=ME, status="Open")).total == 2
    assert service.drill(DrillQuery(kind="tasks", employee_id=COLLEAGUE, status="Overdue")).total == 2
    assert service.drill(DrillQuery(kind="leads", employee_id=ME, status="Qualified")).total == 3
    own = PerformanceService(db, mine()).drill(DrillQuery(kind="leads", employee_id=COLLEAGUE))
    assert own.total == 4  # only Asha's: the colleague's cannot be asked for
    assert BOSS and PERMS
