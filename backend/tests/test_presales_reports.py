# ruff: noqa: E501
"""Pre-sales phase 6: reports, targets, the daily snapshot, the tracking views and the alert conditions."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from trishul_api.common.errors import ApiError, Forbidden
from trishul_api.db import set_audit_context
from trishul_api.db.models import PipelineSnapshot, SalesTarget
from trishul_api.modules.alerts.conditions import Scope, evaluate
from trishul_api.modules.presales.activity_schemas import ActivityComplete, ActivityCreate, CheckIn
from trishul_api.modules.presales.activity_service import ActivityService
from trishul_api.modules.presales.lead_schemas import LeadCreate
from trishul_api.modules.presales.lead_service import LeadService
from trishul_api.modules.presales.opportunity_schemas import OpportunityLose
from trishul_api.modules.presales.opportunity_service import OpportunityService
from trishul_api.modules.presales.report_schemas import MonthQuery, PeriodQuery, TargetIn
from trishul_api.modules.presales.report_service import ReportService
from trishul_api.modules.presales.snapshot_service import take_snapshot

from .sqlite_db import insert_row
from .test_presales_opportunities import (
    BOSS,
    BOSS_PERMS,
    BRANCH,
    BRAND,
    CO,
    ME,
    PERMS,
    TABLES,
    boss_user,
    build_engine,
    make_deal,
    sales_user,
)

REPORT_TABLES = [
    *TABLES, "pre.pipeline_snapshot", "pre.sales_target", "trk.trackable_activity", "trk.trip", "trk.trip_gps_point",
    "sal.sales_order", "sal.quotation", "core.customer_site",
]  # fmt: skip
TODAY = date.today()
NOW = datetime.now(UTC).replace(tzinfo=None)
SITE = (20.2961, 85.8245)


def field_user(**kw: object):
    return sales_user(permissions=PERMS | {"pre.checkin.manage"}, **kw)


def manager(**kw: object):
    return boss_user(
        permissions=BOSS_PERMS | {"pre.target.manage", "pre.tracking.view.team", "pre.activity.view.team"}, **kw
    )


@pytest.fixture
def db() -> Session:
    engine = build_engine(list(dict.fromkeys(REPORT_TABLES)))
    insert_row(
        engine,
        "core.customer_site",
        customer_id=50,
        site_name="Pit",
        address="x",
        latitude=SITE[0],
        longitude=SITE[1],
        is_default=True,
    )
    session = Session(engine, expire_on_commit=False)
    set_audit_context(session, user_id=5, source="Web", ip_address="127.0.0.1")
    return session


def set_deal(db: Session, deal: int, **values: object) -> None:
    sets = ", ".join(f"{k} = :{k}" for k in values)
    db.execute(text(f"update pre.opportunity set {sets} where id = :id"), {**values, "id": deal})  # noqa: S608
    db.commit()


def lose(db: Session, deal: int, reason: str = "PRICE", competitor: int | None = None) -> None:
    from trishul_api.db.models import LookupType, LookupValue

    reason_id = db.scalar(
        select(LookupValue.id)
        .join(LookupType, LookupType.id == LookupValue.lookup_type_id)
        .where(LookupType.code == "LOST_REASON", LookupValue.code == reason)
    )
    OpportunityService(db, sales_user()).lose(
        deal, OpportunityLose(reason_lookup_id=reason_id, lost_to_competitor_id=competitor)
    )


# ---------------------------------------------------------------- funnel, pipeline, win and loss


def test_the_funnel_counts_each_step_and_each_source(db: Session) -> None:
    insert_row(db.get_bind(), "pre.lead_source", id=2, code="EXPO", name="Expo", source_type="Campaign")
    won = make_deal(db)
    set_deal(db, won, status="Won", won_sales_order_id=1, closed_at=NOW)
    make_deal(db, phone="9437011111", lead_source_id=2)
    LeadService(db, sales_user()).create(LeadCreate(lead_source_id=2, prospect_name="Cold", phone="9437022222"))
    report = ReportService(db, sales_user()).funnel(PeriodQuery())
    steps = {s.label: s.count for s in report.steps}
    assert steps == {
        "Leads captured": 3,
        "Contacted": 2,
        "Qualified": 2,
        "Deals created": 2,
        "Deals won": 1,
        "Deals lost": 0,
    }
    assert report.lead_to_deal_pct == Decimal("66.7") and report.deal_to_won_pct == Decimal("50.0")
    sources = {s.source_name: s for s in report.by_source}
    assert (sources["Walk-in"].leads, sources["Walk-in"].converted, sources["Walk-in"].won) == (1, 1, 1)
    assert (sources["Expo"].leads, sources["Expo"].converted, sources["Expo"].won) == (2, 1, 0)


def test_a_salesperson_sees_only_their_own_numbers(db: Session) -> None:
    make_deal(db)
    assert ReportService(db, manager()).funnel(PeriodQuery()).steps[0].count == 1
    assert ReportService(db, sales_user(id=77, employee_id=101)).funnel(PeriodQuery()).steps[0].count == 0
    with pytest.raises(ApiError, match="end date"):
        ReportService(db, sales_user()).funnel(PeriodQuery(from_date=TODAY, to_date=TODAY - timedelta(days=1)))


def test_the_pipeline_counts_values_and_late_deals_and_the_snapshot_draws_the_trend(db: Session) -> None:
    a, b = make_deal(db), make_deal(db, phone="9437011111")
    set_deal(db, a, estimated_value=1000000, probability_pct=50)
    set_deal(db, b, estimated_value=500000, stage_entered_at=NOW - timedelta(days=5))  # stage 1 allows 2 days
    report = ReportService(db, sales_user()).pipeline(PeriodQuery())
    assert (report.total_deals, report.total_value, report.late_deals) == (2, Decimal(1500000), 1)
    stage = report.stages[0]
    assert (stage.sequence, stage.deals, stage.late, stage.weighted_value) == (1, 2, 1, Decimal("500000.00"))
    assert report.trend == []
    assert take_snapshot(db) == 1  # both deals share one owner and stage
    db.commit()
    assert take_snapshot(db) == 1  # again: the day's rows are replaced, not doubled
    db.commit()
    rows = db.scalars(select(PipelineSnapshot)).all()
    assert len(rows) == 1 and rows[0].opportunity_count == 2 and rows[0].pipeline_value == Decimal(1500000)
    trend = ReportService(db, sales_user()).pipeline(PeriodQuery()).trend
    assert [(t.snapshot_date, t.deals, t.value) for t in trend] == [(TODAY, 2, Decimal(1500000))]
    assert ReportService(db, sales_user(id=77, employee_id=101)).pipeline(PeriodQuery()).trend == []


def test_win_and_loss_with_reasons_and_competitors(db: Session) -> None:
    insert_row(db.get_bind(), "pre.competitor", id=4, name="Komatsu")
    won, lost, other = make_deal(db), make_deal(db, phone="9437011111"), make_deal(db, phone="9437022222")
    set_deal(
        db,
        won,
        status="Won",
        won_sales_order_id=1,
        closed_at=NOW,
        estimated_value=2000000,
        created_at=NOW - timedelta(days=10),
    )
    set_deal(db, lost, estimated_value=700000)
    set_deal(db, other, estimated_value=300000)
    lose(db, lost, competitor=3)
    lose(db, other)
    report = ReportService(db, sales_user()).win_loss(PeriodQuery())
    assert (report.won_deals, report.won_value, report.lost_deals, report.lost_value) == (
        1,
        Decimal(2000000),
        2,
        Decimal(1000000),
    )
    assert report.win_rate_pct == Decimal("33.3") and report.average_days_to_win == Decimal("10.0")
    assert [(r.name, r.deals) for r in report.lost_reasons] == [("Price", 2)]
    assert {r.name: r.deals for r in report.lost_to} == {"Komatsu": 1, "Nobody / not known": 1}


# ---------------------------------------------------------------- targets


def test_targets_are_set_replaced_measured_and_removed(db: Session) -> None:
    deal = make_deal(db)
    set_deal(db, deal, status="Won", won_sales_order_id=1, closed_at=NOW, estimated_value=2000000, quantity=2)
    service = ReportService(db, manager())
    made = service.set_target(
        TargetIn(employee_id=ME, principal_id=BRAND, period_month=TODAY, target_units=4, target_value=Decimal(8000000))
    )
    assert (made.actual_units, made.actual_value, made.units_pct, made.value_pct) == (
        2,
        Decimal(2000000),
        Decimal("50.0"),
        Decimal("25.0"),
    )
    again = service.set_target(TargetIn(employee_id=ME, principal_id=BRAND, period_month=TODAY, target_units=2))
    assert again.id == made.id and again.target_value is None and again.units_pct == Decimal("100.0")
    assert len(db.scalars(select(SalesTarget)).all()) == 1
    model = service.set_target(
        TargetIn(employee_id=ME, principal_id=BRAND, period_month=TODAY, machine_model_id=7, target_units=1)
    )
    assert model.machine_model_name == "Excavator 210" and model.actual_units == 2
    mine = ReportService(db, sales_user()).targets(MonthQuery())
    assert len(mine) == 2
    assert ReportService(db, sales_user(id=77, employee_id=101)).targets(MonthQuery()) == []
    service.delete_target(model.id, model.row_version)
    assert len(service.targets(MonthQuery())) == 1


def test_target_rules(db: Session) -> None:
    with pytest.raises(Forbidden):
        ReportService(db, sales_user()).set_target(
            TargetIn(employee_id=ME, principal_id=BRAND, period_month=TODAY, target_units=1)
        )
    with pytest.raises(ValueError):
        TargetIn(employee_id=ME, principal_id=BRAND, period_month=TODAY)
    with pytest.raises(ApiError, match="model of that brand"):
        ReportService(db, manager()).set_target(
            TargetIn(employee_id=ME, principal_id=BRAND, period_month=TODAY, machine_model_id=999, target_units=1)
        )


# ---------------------------------------------------------------- activities and tracking


def plan(db: Session, kind: str, lead: int, when: datetime | None, user=None) -> int:
    return (
        ActivityService(db, user or sales_user())
        .create(ActivityCreate(activity_type=kind, lead_id=lead, planned_at=when))
        .id
    )


def lead_with_site(db: Session) -> int:
    return (
        LeadService(db, sales_user())
        .create(
            LeadCreate(
                lead_source_id=1,
                prospect_name="Site Buyer",
                phone="9437033333",
                captured_latitude=SITE[0],
                captured_longitude=SITE[1],
            )
        )
        .id
    )


def test_the_activity_report_counts_by_person(db: Session) -> None:
    lead = lead_with_site(db)
    plan(db, "Call", lead, NOW)
    done = plan(db, "Visit", lead, NOW)
    service = ActivityService(db, sales_user())
    service.complete(done, service.get(done).row_version, ActivityComplete())
    db.execute(
        text("update pre.sales_activity set next_follow_up_at = :t where id = :i"),
        {"t": NOW - timedelta(days=2), "i": done},
    )
    db.commit()
    report = ReportService(db, manager()).activities(PeriodQuery())
    row = next(r for r in report if r.employee_id == ME)
    assert (row.calls, row.visits, row.completed, row.still_planned, row.follow_ups_overdue, row.leads_captured) == (
        1,
        1,
        1,
        1,
        1,
        1,
    )
    assert ReportService(db, sales_user(id=77, employee_id=101)).activities(PeriodQuery()) == []


def test_visit_checks_flag_what_a_manager_should_look_at(db: Session) -> None:
    lead = lead_with_site(db)
    service = ActivityService(db, field_user())
    good = plan(db, "Visit", lead, NOW)
    far = plan(db, "Visit", lead, NOW)
    mock = plan(db, "Demo", lead, NOW)
    late = plan(db, "Meeting", lead, NOW - timedelta(hours=3))
    no_check = plan(db, "Visit", lead, NOW)
    missed = plan(db, "Visit", lead, NOW - timedelta(days=3))
    service.check_in(good, CheckIn(latitude=SITE[0], longitude=SITE[1]))
    service.check_in(far, CheckIn(latitude=SITE[0] + 0.05, longitude=SITE[1]))
    service.check_in(mock, CheckIn(latitude=SITE[0], longitude=SITE[1], is_mock_location=True))
    service.check_in(late, CheckIn(latitude=SITE[0], longitude=SITE[1]))
    service.complete(no_check, service.get(no_check).row_version, ActivityComplete())
    report = ReportService(db, manager()).visit_checks(PeriodQuery(from_date=TODAY - timedelta(days=5)))
    flags = {r.activity_id: r.flags for r in report.rows}
    assert flags[good] == [] and flags[far] == ["outsideGeofence"] and flags[mock] == ["mockLocation"]
    assert flags[late] == ["late"] and flags[no_check] == ["noCheckIn"] and flags[missed] == ["missed"]
    assert (report.visits, report.verified, report.flagged) == (6, 1, 5)
    own = ReportService(db, sales_user(id=77, employee_id=101)).visit_checks(
        PeriodQuery(from_date=TODAY - timedelta(days=5))
    )
    assert own.visits == 0  # someone else cannot read these, whatever they ask for
    assert (
        ReportService(db, sales_user()).visit_checks(PeriodQuery(employee_id=BOSS)).visits == 6
    )  # own, the filter is ignored


def test_travel_adds_up_trips_made_for_sales_activities(db: Session) -> None:
    lead = lead_with_site(db)
    visit = plan(db, "Visit", lead, NOW)
    pre = insert_row(
        db.get_bind(),
        "trk.trackable_activity",
        module_code="PRE",
        activity_kind="Sales activity",
        source_schema="pre",
        source_table="sales_activity",
        source_id=visit,
        employee_id=ME,
        title="Visit",
    )
    svc = insert_row(
        db.get_bind(),
        "trk.trackable_activity",
        module_code="SVC",
        activity_kind="Service visit",
        source_schema="svc",
        source_table="service_visit",
        source_id=1,
        employee_id=ME,
        title="Call",
    )
    for activity, km, adjusted in ((pre, 12.5, None), (pre, 8.0, 10.0), (svc, 99.0, None)):
        insert_row(
            db.get_bind(),
            "trk.trip",
            trackable_activity_id=activity,
            employee_id=ME,
            trip_type="To site",
            start_at=NOW - timedelta(hours=2),
            status="Completed",
            gps_distance_km=km,
            adjusted_distance_km=adjusted,
            duration_minutes=30,
        )
    rows = ReportService(db, manager()).travel(PeriodQuery())
    assert [(r.employee_id, r.trips, r.distance_km, r.minutes) for r in rows] == [(ME, 2, Decimal("22.5"), 60)]


def test_team_today_says_where_each_person_is(db: Session) -> None:
    lead = lead_with_site(db)
    visit = plan(db, "Visit", lead, NOW)
    other = plan(db, "Visit", lead, NOW, user=manager())
    with pytest.raises(Forbidden):
        ReportService(db, sales_user()).team_today()
    ActivityService(db, field_user()).check_in(visit, CheckIn(latitude=SITE[0], longitude=SITE[1]))
    rows = {r.employee_id: r for r in ReportService(db, manager()).team_today()}
    assert (
        rows[ME].state == "At the customer"
        and rows[ME].planned_today == 1
        and rows[ME].last_latitude == Decimal("20.2961")
    )
    assert rows[BOSS].state == "Idle" and other
    trackable = insert_row(
        db.get_bind(),
        "trk.trackable_activity",
        module_code="PRE",
        activity_kind="Sales activity",
        source_schema="pre",
        source_table="sales_activity",
        source_id=other,
        employee_id=BOSS,
        title="Visit",
    )
    trip = insert_row(
        db.get_bind(),
        "trk.trip",
        trackable_activity_id=trackable,
        employee_id=BOSS,
        trip_type="To site",
        start_at=NOW,
        status="In progress",
    )
    insert_row(
        db.get_bind(),
        "trk.trip_gps_point",
        trip_id=trip,
        recorded_at=NOW,
        latitude=Decimal("20.30"),
        longitude=Decimal("85.80"),
        battery_pct=61,
    )
    rows = {r.employee_id: r for r in ReportService(db, manager()).team_today()}
    assert rows[BOSS].state == "On a trip" and rows[BOSS].battery_pct == 61


def test_the_overview_has_the_headline_tiles(db: Session) -> None:
    make_deal(db)
    tiles = {t.label: t for t in ReportService(db, sales_user()).overview().tiles}
    assert tiles["Leads this month"].value == "1" and tiles["Open deals"].value == "1"
    assert set(tiles) == {
        "Leads this month",
        "Open deals",
        "Late deals",
        "Won this month",
        "Target reached",
        "Follow-ups overdue",
    }


# ---------------------------------------------------------------- alerts


def scope() -> Scope:
    return Scope(company_id=CO)


def test_follow_up_alert_matches_overdue_follow_ups_only(db: Session) -> None:
    lead = lead_with_site(db)
    service = ActivityService(db, sales_user())
    act = plan(db, "Call", lead, NOW)
    service.complete(act, service.get(act).row_version, ActivityComplete())
    db.execute(
        text("update pre.sales_activity set next_follow_up_at = :t where id = :i"),
        {"t": NOW - timedelta(days=2), "i": act},
    )
    db.commit()
    found = evaluate(db, "PRE_FOLLOW_UP_OVERDUE", scope(), {"afterHours": 24}, NOW)
    assert [(c.entity_type, c.entity_id, c.assigned_engineer_id) for c in found] == [("pre.sales_activity", act, ME)]
    assert found[0].dedupe_key == f"pre.sales_activity:{act}:follow-up" and "Site Buyer" in found[0].title
    assert evaluate(db, "PRE_FOLLOW_UP_OVERDUE", scope(), {"afterHours": 72}, NOW) == []  # not 72 hours late yet
    plan(db, "Visit", lead, NOW)  # a later activity follows it up
    assert evaluate(db, "PRE_FOLLOW_UP_OVERDUE", scope(), {"afterHours": 24}, NOW) == []


def test_deal_late_alert_is_per_stage_and_clears_when_the_deal_moves(db: Session) -> None:
    deal = make_deal(db)
    assert evaluate(db, "PRE_DEAL_LATE", scope(), {"graceDays": 0}, NOW) == []
    set_deal(db, deal, stage_entered_at=NOW - timedelta(days=5))
    found = evaluate(db, "PRE_DEAL_LATE", scope(), {"graceDays": 0}, NOW)
    assert [(c.entity_id, c.assigned_engineer_id) for c in found] == [(deal, ME)]
    assert found[0].dedupe_key == f"pre.opportunity:{deal}:stage:1" and "5 days" in found[0].message
    assert evaluate(db, "PRE_DEAL_LATE", scope(), {"graceDays": 3}, NOW) == []
    assert evaluate(db, "PRE_DEAL_LATE", Scope(company_id=CO, branch_id=999), {"graceDays": 0}, NOW) == []


def test_quote_expiring_alert_needs_a_sent_quotation_of_an_open_deal(db: Session) -> None:
    deal = make_deal(db)
    customer = OpportunityService(db, sales_user()).get(deal).customer_id
    quote = insert_row(
        db.get_bind(), "sal.quotation", quotation_no="BBSR/QT/1", principal_id=BRAND, branch_id=BRANCH, customer_id=customer,
        quotation_type="Machine", quotation_date=TODAY, valid_until=TODAY + timedelta(days=2), status="Submitted",
        current_version=1, subtotal=Decimal(1), discount_total=Decimal(0), tax_total=Decimal(0), total=Decimal(1), opportunity_id=deal,
    )  # fmt: skip
    found = evaluate(db, "PRE_QUOTE_EXPIRING", scope(), {"withinDays": 3}, NOW)
    assert [(c.entity_type, c.entity_id, c.assigned_engineer_id) for c in found] == [("sal.quotation", quote, ME)]
    assert evaluate(db, "PRE_QUOTE_EXPIRING", scope(), {"withinDays": 1}, NOW) == []
    db.execute(text("update sal.quotation set status = 'Accepted'"))
    assert evaluate(db, "PRE_QUOTE_EXPIRING", scope(), {"withinDays": 3}, NOW) == []
