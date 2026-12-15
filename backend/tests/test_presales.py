"""Pre-sales phase 1: lead sources, leads, activities and the geofenced check-in."""

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from trishul_api.common.errors import ApiError, Conflict, Forbidden, NotFound
from trishul_api.db import set_audit_context
from trishul_api.db.models import Lead, LocationCheck, StatusHistory
from trishul_api.modules.presales.activity_schemas import (
    ActivityComplete,
    ActivityCreate,
    ActivityQuery,
    ActivityUpdate,
    CheckIn,
    FollowUpQuery,
)
from trishul_api.modules.presales.activity_service import ActivityService
from trishul_api.modules.presales.lead_schemas import (
    LeadAssign,
    LeadCreate,
    LeadFeedbackIn,
    LeadLose,
    LeadNote,
    LeadQualify,
    LeadQuery,
)
from trishul_api.modules.presales.lead_service import LeadService
from trishul_api.modules.presales.master_schemas import CampaignIn, CompetitorIn, LeadSourceIn
from trishul_api.modules.presales.master_service import MasterService

from .conftest import make_user
from .sqlite_db import insert_row, sqlite_engine

TABLES = [
    "core.company", "core.region", "core.branch", "core.principal", "core.customer", "core.customer_site", "core.contact",
    "core.employee", "core.app_user", "core.role", "core.user_role", "core.number_series", "core.lookup_type", "core.lookup_value",
    "core.status_history", "core.audit_log", "core.machine_model", "core.district", "core.state",
    "pre.lead_source", "pre.campaign", "pre.competitor", "pre.lead", "pre.opportunity", "pre.opportunity_item",
    "pre.sales_activity",
    "pre.location_check",
    "pre.task_category", "pre.task_type", "pre.rating_criterion", "pre.rating_assessment", "pre.entity_rating",
    "pre.rating_history", "pre.performance_rating", "pre.finance_application", "sal.receipt", "pre.sop_stage", "pre.sop_checklist_item", "pre.sop_progress",
]  # fmt: skip
CO, BRANCH, OTHER_BRANCH, BRAND, USER, MANAGER_USER = 1, 10, 11, 20, 5, 6
ME, COLLEAGUE, BOSS = 100, 101, 102
CUSTOMER = 50
SITE = (20.2961, 85.8245)  # Bhubaneswar
SALES_PERMS = frozenset({"pre.lead.view", "pre.lead.manage", "pre.activity.manage", "pre.checkin.manage"})
MANAGER_PERMS = frozenset(
    {"pre.lead.view", "pre.lead.view.team", "pre.lead.manage", "pre.lead.assign", "pre.activity.manage",
     "pre.activity.view.team", "pre.master.manage"}
)  # fmt: skip


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def sales_user(**kw: object):
    values = dict(
        id=USER,
        employee_id=ME,
        default_branch_id=BRANCH,
        branch_ids=frozenset({BRANCH}),
        principal_ids=None,
        permissions=SALES_PERMS,
    )
    values.update(kw)
    return make_user(**values)


def boss_user(**kw: object):
    values = dict(
        id=MANAGER_USER,
        employee_id=BOSS,
        default_branch_id=BRANCH,
        branch_ids=frozenset({BRANCH}),
        principal_ids=None,
        permissions=MANAGER_PERMS,
    )
    values.update(kw)
    return make_user(**values)


@pytest.fixture
def engine() -> Engine:
    e = sqlite_engine(TABLES)
    insert_row(e, "core.company", id=CO, code="TREAD", legal_name="Trishul Tread")
    insert_row(e, "core.branch", id=BRANCH, company_id=CO, code="BBSR", name="Bhubaneswar")
    insert_row(e, "core.branch", id=OTHER_BRANCH, company_id=CO, code="ANGUL", name="Angul")
    insert_row(e, "core.principal", id=BRAND, code="TH", name="Tata Hitachi", company_id=CO)
    insert_row(
        e, "core.customer", id=CUSTOMER, company_id=CO, code="C1", name="Mahanadi Coal", primary_phone="9437000001"
    )
    insert_row(
        e,
        "core.customer_site",
        customer_id=CUSTOMER,
        site_name="Pit",
        address="x",
        latitude=SITE[0],
        longitude=SITE[1],
        is_default=True,
    )
    for i, name in ((ME, "Asha"), (COLLEAGUE, "Biju"), (BOSS, "Chitra")):
        insert_row(
            e,
            "core.employee",
            id=i,
            company_id=CO,
            employee_code=f"E{i}",
            first_name=name,
            last_name="Das",
            branch_id=BRANCH,
            status="Active",
        )
    for uid in (USER, MANAGER_USER):
        insert_row(e, "core.app_user", id=uid, username=f"u{uid}@t.co", cognito_sub=f"s{uid}")
    insert_row(e, "core.role", id=1, code="SALESPERSON", name="Salesperson")  # the sales team: leads can go to them
    for i in (ME, COLLEAGUE, BOSS):
        insert_row(e, "core.app_user", id=9000 + i, username=f"emp{i}@t.co", cognito_sub=f"emp{i}", employee_id=i)
        insert_row(e, "core.user_role", app_user_id=9000 + i, role_id=1)
    insert_row(
        e,
        "core.number_series",
        company_id=CO,
        branch_id=BRANCH,
        document_type="LEAD",
        prefix="BBSR/LD/",
        next_number=1,
        padding=5,
    )
    insert_row(e, "core.machine_model", id=7, model_code="EX210", model_name="Excavator 210", principal_id=BRAND)
    lists = (
        ("LOST_REASON", ["PRICE", "NO_BUDGET"]),
        ("ACTIVITY_OUTCOME", ["INTERESTED", "NOT_INTERESTED"]),
        ("LEAD_APPLICATION", ["MINING"]),
    )
    for code, values in lists:  # fmt: skip
        tid = insert_row(e, "core.lookup_type", code=code, name=code)
        for v in values:
            insert_row(e, "core.lookup_value", lookup_type_id=tid, code=v, label=v.title())
    insert_row(e, "pre.lead_source", id=1, code="WALKIN", name="Walk-in", source_type="Walk in")
    return e


@pytest.fixture
def db(engine: Engine) -> Session:
    session = Session(engine, expire_on_commit=False)
    set_audit_context(session, user_id=USER, source="Web", ip_address="127.0.0.1")
    return session


def lead_data(**kw: object) -> LeadCreate:
    values = dict(lead_source_id=1, prospect_name="Ramesh Nayak", phone="9437012345", interested_model_id=7)
    values.update(kw)
    return LeadCreate(**values)  # type: ignore[arg-type]


def lookup(db: Session, type_code: str, value_code: str) -> int:
    from trishul_api.db.models import LookupType, LookupValue

    return db.scalar(
        select(LookupValue.id).join(LookupType, LookupType.id == LookupValue.lookup_type_id)
        .where(LookupType.code == type_code, LookupValue.code == value_code)
    )  # fmt: skip


# ---------------------------------------------------------------- leads


def test_capture_numbers_the_lead_and_assigns_it_to_the_salesperson(db: Session) -> None:
    lead = LeadService(db, sales_user()).create(lead_data())
    assert lead.lead_no == "BBSR/LD/00001"
    assert lead.status == "New"
    assert lead.assigned_to_employee_id == ME
    assert lead.branch_id == BRANCH
    assert [h.to_status for h in lead.history] == ["New"]
    second = LeadService(db, sales_user()).create(lead_data(phone="9437099999"))
    assert second.lead_no == "BBSR/LD/00002"


def test_the_same_client_uuid_returns_the_same_lead(db: Session) -> None:
    from uuid import uuid4

    key = uuid4()
    a = LeadService(db, sales_user()).create(lead_data(client_uuid=key))
    b = LeadService(db, sales_user()).create(lead_data(client_uuid=key))
    assert a.id == b.id


def test_an_open_lead_with_the_same_phone_is_refused_unless_confirmed(db: Session) -> None:
    service = LeadService(db, sales_user())
    service.create(lead_data())
    with pytest.raises(Conflict, match="already has this phone"):
        service.create(lead_data(prospect_name="Other"))
    again = service.create(lead_data(prospect_name="Other", allow_duplicate=True))
    assert again.lead_no == "BBSR/LD/00002"


def test_duplicates_look_at_leads_customers_and_contacts(db: Session) -> None:
    service = LeadService(db, sales_user())
    service.create(lead_data(phone="9437000001"))
    kinds = {m.kind for m in service.duplicates("9437000001", None)}
    assert kinds == {"Lead", "Customer"}


def test_a_salesperson_cannot_hand_a_lead_to_someone_else(db: Session) -> None:
    with pytest.raises(Forbidden):
        LeadService(db, sales_user()).create(lead_data(assigned_to_employee_id=COLLEAGUE))
    lead = LeadService(db, boss_user()).create(lead_data(assigned_to_employee_id=COLLEAGUE))
    assert lead.assigned_to_employee_id == COLLEAGUE


def test_leads_can_only_be_given_to_the_sales_team(db: Session) -> None:
    # Dev (no sales role, no sign-in) cannot be given a lead; Asha and Biju (Salesperson users) can.
    insert_row(db.get_bind(), "core.employee", id=70, company_id=CO, employee_code="E70", first_name="Dev",
               last_name="Service", branch_id=BRANCH, status="Active")  # fmt: skip
    insert_row(db.get_bind(), "core.app_user", id=9070, username="dev@t.co", cognito_sub="dev", employee_id=70)
    lead = LeadService(db, boss_user()).create(lead_data())
    for call in (
        lambda: LeadService(db, boss_user()).assign(lead.id, LeadAssign(employee_id=70)),
        lambda: LeadService(db, boss_user()).create(lead_data(phone="9437011111", assigned_to_employee_id=70)),
    ):
        with pytest.raises(ApiError, match="sales team"):
            call()
    # A user whose role is not a sales role does not count either; a sales role does.
    insert_row(db.get_bind(), "core.role", id=2, code="SERVICE_ENGINEER", name="Service engineer")
    insert_row(db.get_bind(), "core.user_role", app_user_id=9070, role_id=2)
    with pytest.raises(ApiError, match="sales team"):
        LeadService(db, boss_user()).assign(lead.id, LeadAssign(employee_id=70))
    insert_row(db.get_bind(), "core.role", id=3, code="SALES_MANAGER", name="Sales manager")
    insert_row(db.get_bind(), "core.user_role", app_user_id=9070, role_id=3)
    assert LeadService(db, boss_user()).assign(lead.id, LeadAssign(employee_id=70)).assigned_to_employee_id == 70


def test_form_options_offer_the_sales_team_to_assign_and_every_owner_to_filter(db: Session) -> None:
    insert_row(db.get_bind(), "core.employee", id=71, company_id=CO, employee_code="E71", first_name="Old",
               last_name="Owner", branch_id=BRANCH, status="Active")  # fmt: skip
    insert_row(db.get_bind(), "core.employee", id=72, company_id=CO, employee_code="E72", first_name="Idle",
               last_name="Clerk", branch_id=BRANCH, status="Active")  # fmt: skip
    db.add(Lead(lead_no="OLD/1", branch_id=BRANCH, lead_source_id=1, prospect_name="x", phone="9437099999",
                status="New", assigned_to_employee_id=71))  # fmt: skip
    db.flush()
    options = MasterService(db, boss_user()).form_options()
    assigning = {o.id for o in options.employees}
    filtering = {o.id for o in options.owners}
    assert assigning == {ME, COLLEAGUE, BOSS}  # only people who sign in with a sales role
    assert filtering == {ME, COLLEAGUE, BOSS, 71}  # plus someone who already owns a lead; not the idle clerk
    assert 72 not in assigning | filtering


def test_a_salesperson_sees_only_their_own_leads_and_a_manager_sees_all(db: Session) -> None:
    mine = LeadService(db, sales_user()).create(lead_data())
    theirs = LeadService(db, boss_user()).create(lead_data(phone="9437055555", assigned_to_employee_id=COLLEAGUE))
    seen = [x.id for x in LeadService(db, sales_user()).search(LeadQuery()).items]
    assert seen == [mine.id]
    assert {x.id for x in LeadService(db, boss_user()).search(LeadQuery()).items} == {mine.id, theirs.id}
    with pytest.raises(NotFound):
        LeadService(db, sales_user()).get(theirs.id)


def test_branch_scope_hides_other_branches(db: Session, engine: Engine) -> None:
    lead = LeadService(db, boss_user()).create(lead_data())
    outsider = boss_user(branch_ids=frozenset({OTHER_BRANCH}))
    assert LeadService(db, outsider).search(LeadQuery()).total == 0
    with pytest.raises(NotFound):
        LeadService(db, outsider).get(lead.id)


def test_lead_lifecycle_contact_qualify_lose_reopen(db: Session) -> None:
    service = LeadService(db, sales_user())
    lead = service.create(lead_data())
    assert service.contact(lead.id, LeadNote(note="Called")).status == "Contacted"
    with pytest.raises(Conflict):
        service.contact(lead.id, LeadNote())
    with pytest.raises(ApiError, match="brand"):
        service.qualify(lead.id, LeadQualify())
    qualified = service.qualify(lead.id, LeadQualify(principal_id=BRAND))
    assert qualified.status == "Qualified" and qualified.principal_id == BRAND
    reason = lookup(db, "LOST_REASON", "PRICE")
    lost = service.lose(lead.id, LeadLose(reason_lookup_id=reason, note="Bought elsewhere"))
    assert lost.status == "Lost" and lost.lost_reason == "Price"
    with pytest.raises(Conflict):
        service.lose(lead.id, LeadLose(reason_lookup_id=reason))
    assert service.reopen(lead.id, LeadNote()).status == "Contacted"
    assert [h.to_status for h in service.get(lead.id).history] == ["New", "Contacted", "Qualified", "Lost", "Contacted"]


def test_qualify_needs_a_machine_model(db: Session) -> None:
    service = LeadService(db, sales_user())
    lead = service.create(lead_data(interested_model_id=None, principal_id=BRAND))
    with pytest.raises(ApiError, match="machine model"):
        service.qualify(lead.id, LeadQualify())


def test_lose_rejects_a_reason_from_another_list(db: Session) -> None:
    service = LeadService(db, sales_user())
    lead = service.create(lead_data())
    with pytest.raises(ApiError):
        service.lose(lead.id, LeadLose(reason_lookup_id=lookup(db, "ACTIVITY_OUTCOME", "INTERESTED")))


def test_lost_lead_cannot_be_edited_and_assign_needs_permission(db: Session) -> None:
    service = LeadService(db, sales_user())
    lead = service.create(lead_data())
    with pytest.raises(Forbidden):
        service.assign(lead.id, LeadAssign(employee_id=COLLEAGUE))
    manager = LeadService(db, boss_user())
    assert manager.assign(lead.id, LeadAssign(employee_id=COLLEAGUE)).assigned_to_employee_id == COLLEAGUE
    service_owner = LeadService(db, boss_user())
    service_owner.lose(lead.id, LeadLose(reason_lookup_id=lookup(db, "LOST_REASON", "NO_BUDGET")))
    row = db.scalar(select(Lead).where(Lead.id == lead.id))
    with pytest.raises(Conflict, match="lost"):
        service_owner.update(lead.id, row.row_version, lead_data())


def test_a_past_expected_month_is_refused(db: Session) -> None:
    last_month = (date.today().replace(day=1) - timedelta(days=1)).replace(day=1)
    with pytest.raises(ApiError):
        LeadService(db, sales_user()).create(lead_data(expected_purchase_month=last_month))


def test_status_history_is_written(db: Session) -> None:
    LeadService(db, sales_user()).create(lead_data())
    assert db.scalars(select(StatusHistory).where(StatusHistory.entity_type == "pre.lead")).all()


# ---------------------------------------------------------------- activities


def make_lead(db: Session, **kw: object) -> int:
    return LeadService(db, sales_user()).create(lead_data(**kw)).id


def test_activity_needs_a_subject() -> None:
    with pytest.raises(ValueError):
        ActivityCreate(activity_type="Call")


def test_plan_complete_and_the_lead_becomes_contacted(db: Session) -> None:
    lead_id = make_lead(db)
    service = ActivityService(db, sales_user())
    activity = service.create(ActivityCreate(activity_type="Call", lead_id=lead_id, planned_at=utcnow()))
    assert activity.employee_id == ME and activity.ended_at is None
    done = service.complete(
        activity.id, activity.row_version,
        ActivityComplete(outcome_lookup_id=lookup(db, "ACTIVITY_OUTCOME", "INTERESTED"), notes="Wants a demo",
                         next_follow_up_at=utcnow() + timedelta(days=2)),
    )  # fmt: skip
    assert done.ended_at is not None and done.outcome == "Interested"
    assert LeadService(db, sales_user()).get(lead_id).status == "Contacted"
    with pytest.raises(Conflict):
        service.update(activity.id, done.row_version, ActivityUpdate(activity_type="Visit"))


def test_activities_are_private_to_the_salesperson_but_visible_to_the_team_viewer(db: Session) -> None:
    lead_id = make_lead(db)
    ActivityService(db, sales_user()).create(ActivityCreate(activity_type="Visit", lead_id=lead_id))
    assert ActivityService(db, sales_user(employee_id=COLLEAGUE)).search(ActivityQuery()).total == 0
    assert ActivityService(db, boss_user()).search(ActivityQuery()).total == 1
    with pytest.raises(Forbidden):
        ActivityService(db, sales_user()).search(ActivityQuery(employee_id=COLLEAGUE))


def test_follow_up_list_drops_a_follow_up_once_a_later_activity_exists(db: Session) -> None:
    lead_id = make_lead(db)
    service = ActivityService(db, sales_user())
    first = service.create(ActivityCreate(activity_type="Call", lead_id=lead_id))
    service.complete(first.id, first.row_version, ActivityComplete(next_follow_up_at=utcnow() + timedelta(minutes=1)))
    due = service.follow_ups(FollowUpQuery(up_to=date.today() + timedelta(days=1)))
    assert [i.id for i in due.items] == [first.id]
    service.create(ActivityCreate(activity_type="Visit", lead_id=lead_id))
    assert service.follow_ups(FollowUpQuery(up_to=date.today() + timedelta(days=1))).total == 0


def test_activity_idempotent_by_client_uuid(db: Session) -> None:
    from uuid import uuid4

    key = uuid4()
    lead_id = make_lead(db)
    a = ActivityService(db, sales_user()).create(ActivityCreate(activity_type="Call", lead_id=lead_id, client_uuid=key))
    b = ActivityService(db, sales_user()).create(ActivityCreate(activity_type="Call", lead_id=lead_id, client_uuid=key))
    assert a.id == b.id


# ---------------------------------------------------------------- check-in / check-out


def visit(db: Session) -> int:
    return ActivityService(db, sales_user()).create(ActivityCreate(activity_type="Visit", customer_id=CUSTOMER)).id


def fix(lat: float, lon: float, **kw: object) -> CheckIn:
    return CheckIn(latitude=lat, longitude=lon, **kw)  # type: ignore[arg-type]


def test_check_in_at_the_customer_is_verified_and_starts_the_activity(db: Session) -> None:
    activity_id = visit(db)
    result = ActivityService(db, sales_user()).check_in(activity_id, fix(SITE[0] + 0.0003, SITE[1]))
    assert result.flags == []
    assert result.check.is_within_geofence is True and result.check.distance_from_target_m < 200
    assert result.activity.started_at is not None


def test_check_in_far_away_or_with_a_mock_location_is_flagged_not_refused(db: Session) -> None:
    activity_id = visit(db)
    far = ActivityService(db, sales_user()).check_in(activity_id, fix(SITE[0] + 0.05, SITE[1], is_mock_location=True))
    assert set(far.flags) == {"outsideGeofence", "mockLocation"}
    assert far.check.is_mock_location is True and far.check.distance_from_target_m > 1000
    assert db.scalars(select(LocationCheck)).all()  # recorded


def test_a_lead_without_a_customer_uses_where_it_was_captured(db: Session) -> None:
    lead_id = make_lead(db, captured_latitude=SITE[0], captured_longitude=SITE[1])
    activity = ActivityService(db, sales_user()).create(ActivityCreate(activity_type="Visit", lead_id=lead_id))
    result = ActivityService(db, sales_user()).check_in(activity.id, fix(SITE[0], SITE[1]))
    assert result.check.is_within_geofence is True


def test_no_target_is_reported(db: Session) -> None:
    lead_id = make_lead(db)
    activity = ActivityService(db, sales_user()).create(ActivityCreate(activity_type="Visit", lead_id=lead_id))
    assert ActivityService(db, sales_user()).check_in(activity.id, fix(20.0, 85.0)).flags == ["noTarget"]


def test_check_in_out_order_is_enforced(db: Session) -> None:
    activity_id = visit(db)
    service = ActivityService(db, sales_user())
    with pytest.raises(Conflict, match="Check in before"):
        service.check_out(activity_id, fix(*SITE))
    service.check_in(activity_id, fix(*SITE, captured_at=utcnow() - timedelta(minutes=30)))
    with pytest.raises(Conflict, match="already checked in"):
        service.check_in(activity_id, fix(*SITE))
    service.check_out(activity_id, fix(*SITE))
    assert [c.check_type for c in service.checks(activity_id)] == ["Check in", "Check out"]


def test_a_retried_check_in_is_one_check(db: Session) -> None:
    activity_id = visit(db)
    service = ActivityService(db, sales_user())
    stamp = utcnow() - timedelta(minutes=2)
    a = service.check_in(activity_id, fix(*SITE, captured_at=stamp))
    b = service.check_in(activity_id, fix(*SITE, captured_at=stamp))
    assert a.check.id == b.check.id


def test_only_the_owner_with_the_permission_can_check_in(db: Session) -> None:
    activity_id = visit(db)
    with pytest.raises(NotFound):
        ActivityService(db, sales_user(employee_id=COLLEAGUE)).check_in(activity_id, fix(*SITE))
    with pytest.raises(Forbidden):
        ActivityService(db, sales_user(permissions=frozenset({"pre.activity.manage"}))).check_in(
            activity_id, fix(*SITE)
        )


def test_stale_and_future_fixes_are_refused(db: Session) -> None:
    activity_id = visit(db)
    service = ActivityService(db, sales_user())
    with pytest.raises(ApiError):
        service.check_in(activity_id, fix(*SITE, captured_at=utcnow() + timedelta(hours=2)))
    with pytest.raises(ApiError):
        service.check_in(activity_id, fix(*SITE, captured_at=utcnow() - timedelta(days=3)))


# ---------------------------------------------------------------- masters


def test_masters_need_the_permission_and_reject_duplicates(db: Session) -> None:
    with pytest.raises(Forbidden):
        MasterService(db, sales_user()).create_source(LeadSourceIn(code="x", name="X", source_type="Other"))
    masters = MasterService(db, boss_user())
    made = masters.create_source(LeadSourceIn(code="expo1", name="Expo", source_type="Campaign"))
    assert made.code == "EXPO1"
    with pytest.raises(ApiError):
        masters.create_source(LeadSourceIn(code="EXPO1", name="Again", source_type="Campaign"))
    masters.update_source(
        made.id, made.row_version, LeadSourceIn(code="EXPO1", name="Expo 2026", source_type="Campaign", is_active=False)
    )
    assert [s.code for s in masters.list_sources()] == ["WALKIN"]
    assert len(masters.list_sources(include_inactive=True)) == 2
    competitor = masters.create_competitor(CompetitorIn(name="Komatsu"))
    with pytest.raises(ApiError):
        masters.create_competitor(CompetitorIn(name="Komatsu"))
    with pytest.raises(ApiError):
        masters.create_campaign(
            CampaignIn(name="Mela", campaign_type="Mela", start_date=date(2026, 5, 2), end_date=date(2026, 5, 1))
        )
    assert competitor.is_active


def test_form_options_lists_what_the_forms_need(db: Session) -> None:
    options = MasterService(db, sales_user()).form_options()
    assert [s.code for s in options.sources] if False else options.sources[0].name == "Walk-in"
    assert [b.name for b in options.branches] == ["Bhubaneswar"]
    assert {r.code for r in options.lost_reasons} == {"PRICE", "NO_BUDGET"}
    assert options.models[0].principal_id == BRAND


# ---------------------------------------------------------------- lead list fields and feedback


def test_the_client_lead_list_fields_are_saved_and_the_date_defaults_to_today(db: Session) -> None:
    detail = LeadService(db, sales_user()).create(
        lead_data(
            location_text="Patia",
            requirement_note="Requirement of BHL in Dushera",
            expected_purchase_note="OCT/NOV",
        )
    )
    assert detail.lead_date == date.today()
    assert (detail.location_text, detail.requirement_note, detail.expected_purchase_note) == (
        "Patia",
        "Requirement of BHL in Dushera",
        "OCT/NOV",
    )


def test_a_lead_can_be_back_dated_but_not_dated_in_the_future(db: Session) -> None:
    earlier = date.today() - timedelta(days=40)
    assert LeadService(db, sales_user()).create(lead_data(lead_date=earlier)).lead_date == earlier
    with pytest.raises(ApiError):
        LeadService(db, sales_user()).create(lead_data(phone="9437099999", lead_date=date.today() + timedelta(days=1)))


def test_an_old_lead_keeps_a_stale_expected_month_when_edited(db: Session) -> None:
    service = LeadService(db, sales_user())
    lead = service.create(lead_data())
    stale = (date.today().replace(day=1) - timedelta(days=40)).replace(day=1)
    row = db.scalar(select(Lead).where(Lead.id == lead.id))
    row.expected_purchase_month = stale
    db.commit()
    updated = service.update(lead.id, row.row_version, lead_data(expected_purchase_month=stale, location_text="Puri"))
    assert updated.expected_purchase_month == stale and updated.location_text == "Puri"


def test_feedback_is_numbered_in_order_shown_in_the_list_and_can_be_removed(db: Session) -> None:
    service = LeadService(db, sales_user())
    lead = service.create(lead_data())
    service.add_feedback(
        lead.id, LeadFeedbackIn(feedback_text="After rain", feedback_date=date.today() - timedelta(days=9))
    )
    items = service.add_feedback(lead.id, LeadFeedbackIn(feedback_text="  Planning after Durga Puja  "))
    assert [(f.sequence_no, f.feedback_text) for f in items] == [(1, "After rain"), (2, "Planning after Durga Puja")]
    assert service.get(lead.id).feedback == items
    listed = next(i for i in service.search(LeadQuery()).items if i.id == lead.id)
    assert (listed.feedback_count, listed.last_feedback_text) == (2, "Planning after Durga Puja")
    service.remove_feedback(lead.id, items[0].id, items[0].row_version)
    assert [f.sequence_no for f in service.feedback(lead.id)] == [2]


def test_feedback_cannot_be_future_dated_and_only_the_writer_or_a_manager_removes_it(db: Session) -> None:
    mine = LeadService(db, sales_user())
    lead = mine.create(lead_data())
    with pytest.raises(ApiError):
        mine.add_feedback(lead.id, LeadFeedbackIn(feedback_text="x", feedback_date=date.today() + timedelta(days=1)))
    item = mine.add_feedback(lead.id, LeadFeedbackIn(feedback_text="Call back"))[0]
    other = LeadService(db, sales_user(id=77, employee_id=COLLEAGUE, permissions=SALES_PERMS | {"pre.lead.view.team"}))
    with pytest.raises(Forbidden):
        other.remove_feedback(lead.id, item.id, item.row_version)
    LeadService(db, boss_user()).remove_feedback(lead.id, item.id, item.row_version)
    assert mine.feedback(lead.id) == []


def test_the_lead_list_filters_by_lead_month_and_expected_month(db: Session) -> None:
    service = LeadService(db, sales_user())
    old_date = (date.today().replace(day=1) - timedelta(days=45)).replace(day=1)
    service.create(lead_data(lead_date=old_date))
    service.create(lead_data(phone="9437011111"))
    assert len(service.search(LeadQuery(lead_month=old_date)).items) == 1
    assert len(service.search(LeadQuery(lead_month=date.today())).items) == 1
    month = date.today().replace(day=1)
    service.create(lead_data(phone="9437022222", expected_purchase_month=month))
    assert len(service.search(LeadQuery(expected_month=month)).items) == 1


# ---------------------------------------------------------------- ownership and the workload shown when assigning


def test_a_lead_given_to_someone_else_leaves_the_creators_list(db: Session) -> None:
    mine = LeadService(db, sales_user())
    lead = mine.create(lead_data())
    assert [x.id for x in mine.search(LeadQuery()).items] == [lead.id]
    LeadService(db, boss_user()).assign(lead.id, LeadAssign(employee_id=COLLEAGUE))
    assert mine.search(LeadQuery()).items == []
    with pytest.raises(NotFound):
        mine.get(lead.id)
    colleague = LeadService(db, sales_user(id=77, employee_id=COLLEAGUE))
    assert [x.id for x in colleague.search(LeadQuery()).items] == [lead.id]
    assert colleague.get(lead.id).history[0].changed_by is not None  # who captured it stays on record


def test_someone_who_assigns_leaves_a_captured_lead_unassigned_until_they_choose(db: Session) -> None:
    boss = LeadService(db, boss_user())
    assert boss.create(lead_data()).assigned_to_employee_id is None
    assert (
        boss.create(lead_data(phone="9437011112", assigned_to_employee_id=COLLEAGUE)).assigned_to_employee_id
        == COLLEAGUE
    )
    assert boss.create(lead_data(phone="9437011113", assigned_to_employee_id=BOSS)).assigned_to_employee_id == BOSS
    assert LeadService(db, sales_user()).create(lead_data(phone="9437011114")).assigned_to_employee_id == ME


def test_the_workload_counts_each_salespersons_open_leads_and_marks_the_lightest(db: Session) -> None:
    from trishul_api.modules.presales.lead_workload_service import LeadWorkloadService

    mine = LeadService(db, sales_user())
    first = mine.create(lead_data())
    mine.create(lead_data(phone="9437011112"))
    mine.contact(first.id, LeadNote())
    boss = LeadService(db, boss_user())
    boss.create(lead_data(phone="9437011113", assigned_to_employee_id=COLLEAGUE))
    lost = boss.create(lead_data(phone="9437011114", assigned_to_employee_id=COLLEAGUE))
    boss.lose(lost.id, LeadLose(reason_lookup_id=lookup(db, "LOST_REASON", "PRICE")))
    insert_row(
        db.get_bind(), "pre.sales_activity", employee_id=ME, lead_id=first.id, activity_type="Call",
        planned_at=utcnow(), started_at=utcnow() - timedelta(days=3), ended_at=utcnow() - timedelta(days=2),
        next_follow_up_at=utcnow() - timedelta(days=1), created_by_user_id=USER,
    )  # fmt: skip
    insert_row(
        db.get_bind(), "pre.sales_activity", employee_id=ME, activity_type="Visit", planned_at=utcnow(),
        created_by_user_id=USER,
    )  # fmt: skip
    team = {w.employee_id: w for w in LeadWorkloadService(db, boss_user()).team()}
    assert set(team) == {ME, COLLEAGUE, BOSS}
    asha, biju, chitra = team[ME], team[COLLEAGUE], team[BOSS]
    assert (asha.open_leads, asha.not_contacted, asha.new_last_7_days) == (2, 1, 2)
    assert (asha.overdue_follow_ups, asha.activities_today) == (1, 1)
    assert biju.open_leads == 1  # the lost lead is not load
    assert (chitra.open_leads, chitra.is_lightest) == (0, True)
    assert not asha.is_lightest and not biju.is_lightest
    assert LeadWorkloadService(db, boss_user()).team()[0].employee_id == BOSS  # lightest first


def test_only_someone_who_assigns_may_see_the_workload(db: Session) -> None:
    from trishul_api.modules.presales.lead_workload_service import LeadWorkloadService

    with pytest.raises(Forbidden):
        LeadWorkloadService(db, sales_user()).team()


def test_fixed_lead_paths_are_not_taken_for_a_lead_id() -> None:
    from starlette.routing import Match

    from trishul_api.modules.presales.router import router

    for method, path, name in (
        ("GET", "/pre/leads/import-template", "get_lead_import_template"),
        ("GET", "/pre/leads/assignment-workload", "list_lead_assignment_workload"),
        ("GET", "/pre/leads/duplicates", "find_lead_duplicates"),
        ("POST", "/pre/leads/import", "import_leads"),
    ):
        scope = {"type": "http", "method": method, "path": path}
        first = next(r for r in router.routes if r.matches(scope)[0] == Match.FULL)  # type: ignore[attr-defined]
        assert first.name == name, f"{method} {path} is answered by {first.name}"  # type: ignore[attr-defined]


def test_a_model_label_does_not_repeat_its_code() -> None:
    from trishul_api.modules.presales.master_service import _model_label

    assert _model_label("EX-200 PRIME", "EX-200 PRIME") == "EX-200 PRIME"
    assert _model_label("EX210", "Excavator 210") == "EX210 Excavator 210"
    assert _model_label("ANY-BHL", "BHL (any backhoe loader)") == "BHL (any backhoe loader)"
    assert _model_label("TH-76", "") == "TH-76"


def test_a_lead_from_an_existing_customer_is_linked_and_skips_the_duplicate_check(db: Session) -> None:
    service = LeadService(db, sales_user())
    service.create(lead_data(phone="9437000001"))  # same phone as the customer and an open lead
    lead = service.create(lead_data(phone="9437000001", prospect_name="Mahanadi Coal", customer_id=CUSTOMER))
    detail = service.get(lead.id)
    assert detail.customer_id == CUSTOMER
    assert detail.customer_name == "Mahanadi Coal"
    listed = next(i for i in service.search(LeadQuery()).items if i.id == lead.id)
    assert listed.customer_name == "Mahanadi Coal"


def test_a_lead_cannot_be_linked_to_a_customer_that_does_not_exist(db: Session) -> None:
    with pytest.raises(ApiError):
        LeadService(db, sales_user()).create(lead_data(customer_id=99999))


def test_customers_can_be_searched_by_name_or_phone(db: Session) -> None:
    service = LeadService(db, sales_user())
    assert [c.id for c in service.customers("mahanadi")] == [CUSTOMER]
    assert [c.id for c in service.customers("9437000001")] == [CUSTOMER]
    assert service.customers("zzz") == []
    with pytest.raises(Forbidden):
        LeadService(db, make_user(permissions=frozenset())).customers(None)
