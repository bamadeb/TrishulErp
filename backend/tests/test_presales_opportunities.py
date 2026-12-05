"""Pre-sales phase 2: converting a lead, the SOP stages and checklist gating, and the deal lifecycle."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import Engine, func, select, update
from sqlalchemy.orm import Session

from trishul_api.common.errors import ApiError, Conflict, Forbidden, NotFound
from trishul_api.db import set_audit_context
from trishul_api.db.models import (
    Contact,
    Customer,
    Lead,
    LookupType,
    LookupValue,
    Opportunity,
    OpportunityStageLog,
    SalesActivity,
)
from trishul_api.modules.presales.activity_schemas import ActivityCreate
from trishul_api.modules.presales.activity_service import ActivityService
from trishul_api.modules.presales.lead_schemas import LeadCreate, LeadQualify
from trishul_api.modules.presales.lead_service import LeadService
from trishul_api.modules.presales.opportunity_schemas import (
    AdvanceStage,
    BackStage,
    BoardQuery,
    ChecklistUpdate,
    ConvertLead,
    DealItemIn,
    OpportunityLose,
    OpportunityNote,
    OpportunityQuery,
    OpportunityUpdate,
)
from trishul_api.modules.presales.opportunity_service import OpportunityService
from trishul_api.modules.presales.sop_schemas import SopItemIn, SopStageIn
from trishul_api.modules.presales.sop_service import SopService, stages_for_brand

from .conftest import make_user
from .sqlite_db import insert_row, sqlite_engine

TABLES = [
    "core.company", "core.branch", "core.principal", "core.customer", "core.customer_site", "core.contact",
    "core.employee", "core.app_user", "core.role", "core.user_role", "core.number_series", "core.lookup_type", "core.lookup_value",
    "core.status_history", "core.audit_log", "core.machine_model", "core.district", "core.state", "core.attachment",
    "pre.lead_source", "pre.campaign", "pre.competitor", "pre.lead", "pre.opportunity", "pre.opportunity_item",
    "pre.opportunity_stage_log",
    "pre.sales_activity", "pre.location_check", "pre.sop_stage", "pre.sop_checklist_item", "pre.sop_progress",
    "pre.task_category", "pre.task_type", "pre.rating_criterion", "pre.rating_assessment", "pre.entity_rating", "pre.rating_history",
    "pre.performance_rating", "pre.finance_application", "sal.receipt",
]  # fmt: skip
CO, BRANCH, OTHER_BRANCH, BRAND, USER, BOSS_USER = 1, 10, 11, 20, 5, 6
ME, COLLEAGUE, BOSS = 100, 101, 102
PERMS = frozenset(
    {"pre.lead.view", "pre.lead.manage", "pre.activity.manage", "pre.opportunity.view", "pre.opportunity.manage"}
)
BOSS_PERMS = PERMS | {
    "pre.lead.view.team", "pre.lead.assign", "pre.opportunity.view.team", "pre.opportunity.stage.override",
    "pre.sop.manage", "pre.activity.view.team",
}  # fmt: skip


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def sales_user(**kw: object):
    values = dict(id=USER, employee_id=ME, default_branch_id=BRANCH, branch_ids=frozenset({BRANCH}),
                  principal_ids=None, permissions=PERMS)  # fmt: skip
    values.update(kw)
    return make_user(**values)


def boss_user(**kw: object):
    values = dict(id=BOSS_USER, employee_id=BOSS, default_branch_id=BRANCH, branch_ids=frozenset({BRANCH}),
                  principal_ids=None, permissions=BOSS_PERMS)  # fmt: skip
    values.update(kw)
    return make_user(**values)


def make_sales_team(e: Engine, employee_ids: tuple[int, ...] = (ME, COLLEAGUE, BOSS)) -> None:
    """These employees sign in with the Salesperson role: leads and deals can be given to them."""
    insert_row(e, "core.role", id=1, code="SALESPERSON", name="Salesperson")
    for i in employee_ids:
        insert_row(e, "core.app_user", id=9000 + i, username=f"emp{i}@t.co", cognito_sub=f"emp{i}", employee_id=i)
        insert_row(e, "core.user_role", app_user_id=9000 + i, role_id=1)


def build_engine(tables: list[str] = TABLES) -> Engine:
    """The seeded database; the phase 3 tests ask for more tables."""
    e = sqlite_engine(tables)
    insert_row(e, "core.company", id=CO, code="TREAD", legal_name="Trishul Tread")
    insert_row(e, "core.branch", id=BRANCH, company_id=CO, code="BBSR", name="Bhubaneswar")
    insert_row(e, "core.branch", id=OTHER_BRANCH, company_id=CO, code="ANGUL", name="Angul")
    insert_row(e, "core.principal", id=BRAND, code="TH", name="Tata Hitachi", company_id=CO)
    insert_row(e, "core.customer", id=50, company_id=CO, code="C1", name="Mahanadi Coal", primary_phone="9437000001")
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
    for uid in (USER, BOSS_USER):
        insert_row(e, "core.app_user", id=uid, username=f"u{uid}@t.co", cognito_sub=f"s{uid}")
    make_sales_team(e)
    for doc, prefix in (("LEAD", "BBSR/LD/"), ("OPPORTUNITY", "BBSR/OP/")):
        insert_row(
            e,
            "core.number_series",
            company_id=CO,
            branch_id=BRANCH,
            document_type=doc,
            prefix=prefix,
            next_number=1,
            padding=5,
        )
    insert_row(e, "core.machine_model", id=7, model_code="EX210", model_name="Excavator 210", principal_id=BRAND)
    insert_row(e, "core.machine_model", id=8, model_code="OTHER", model_name="Other brand", principal_id=99)
    for code, values in (("LOST_REASON", ["PRICE"]), ("LEAD_APPLICATION", ["MINING"])):
        tid = insert_row(e, "core.lookup_type", code=code, name=code)
        for v in values:
            insert_row(e, "core.lookup_value", lookup_type_id=tid, code=v, label=v.title())
    insert_row(e, "pre.lead_source", id=1, code="WALKIN", name="Walk-in", source_type="Walk in")
    insert_row(e, "pre.competitor", id=3, name="Komatsu")
    # Default SOP: three stages; stage 1 has a mandatory task, a mandatory task needing a document and an optional one.
    for seq, code, days in ((1, "ENQ", 2), (2, "SITE", 5), (3, "ADV", 7)):
        insert_row(e, "pre.sop_stage", id=seq, sequence=seq, code=code, name=f"Stage {seq}", expected_days=days)
    insert_row(
        e,
        "pre.sop_checklist_item",
        id=11,
        sop_stage_id=1,
        sequence=1,
        item_text="Capture requirement",
        is_mandatory=True,
        requires_attachment=False,
    )
    insert_row(
        e,
        "pre.sop_checklist_item",
        id=12,
        sop_stage_id=1,
        sequence=2,
        item_text="Site photos",
        is_mandatory=True,
        requires_attachment=True,
    )
    insert_row(
        e,
        "pre.sop_checklist_item",
        id=13,
        sop_stage_id=1,
        sequence=3,
        item_text="Nice to have",
        is_mandatory=False,
        requires_attachment=False,
    )
    insert_row(
        e,
        "pre.sop_checklist_item",
        id=21,
        sop_stage_id=2,
        sequence=1,
        item_text="Visit site",
        is_mandatory=True,
        requires_attachment=False,
    )
    return e


@pytest.fixture
def engine() -> Engine:
    return build_engine()


@pytest.fixture
def db(engine: Engine) -> Session:
    session = Session(engine, expire_on_commit=False)
    set_audit_context(session, user_id=USER, source="Web", ip_address="127.0.0.1")
    return session


def qualified_lead(db: Session, **kw: object) -> int:
    values = dict(lead_source_id=1, prospect_name="Ramesh Nayak", company_name="Nayak Earthmovers", phone="9437012345",
                  interested_model_id=7, quantity=2, principal_id=BRAND)  # fmt: skip
    values.update(kw)
    service = LeadService(db, sales_user())
    lead = service.create(LeadCreate(**values))  # type: ignore[arg-type]
    return service.qualify(lead.id, LeadQualify()).id


def make_deal(db: Session, **kw: object) -> int:
    lead_id = qualified_lead(db, **kw)
    return OpportunityService(db, sales_user()).convert_lead(lead_id, ConvertLead(estimated_value=2500000)).id


def attach(engine: Engine, opportunity_id: int) -> int:
    return insert_row(engine, "core.attachment", entity_type="pre.opportunity", entity_id=opportunity_id,
                      category="Photo", file_name="site.jpg", s3_key="k/site.jpg")  # fmt: skip


def finish_stage_one(db: Session, engine: Engine, deal: int) -> None:
    service = OpportunityService(db, sales_user())
    service.set_task(deal, 11, ChecklistUpdate(is_done=True))
    service.set_task(deal, 12, ChecklistUpdate(is_done=True, attachment_id=attach(engine, deal)))


# ---------------------------------------------------------------- conversion


def test_convert_creates_customer_contact_deal_and_closes_the_lead(db: Session) -> None:
    lead_id = qualified_lead(db)
    deal = OpportunityService(db, sales_user()).convert_lead(lead_id, ConvertLead(estimated_value=2500000))
    assert deal.opportunity_no == "BBSR/OP/00001"
    assert deal.status == "Open" and deal.current_stage_name == "Stage 1"
    assert deal.quantity == 2 and deal.machine_model_name == "Excavator 210" and deal.salesperson_employee_id == ME
    customer = db.get(Customer, deal.customer_id)
    assert customer.code == "CUST0001" and customer.name == "Nayak Earthmovers" and customer.customer_type == "Company"
    contact = db.scalar(select(Contact).where(Contact.customer_id == customer.id))
    assert contact.name == "Ramesh Nayak" and contact.is_primary
    lead = db.get(Lead, lead_id)
    assert lead.status == "Converted" and lead.converted_customer_id == customer.id
    assert db.scalars(select(OpportunityStageLog)).one().to_stage_id == 1


def test_an_individual_prospect_becomes_an_individual_customer(db: Session) -> None:
    deal = make_deal(db, company_name=None)
    assert OpportunityService(db, sales_user()).get(deal).customer_name == "Ramesh Nayak"
    assert db.scalar(select(Customer.customer_type).where(Customer.code == "CUST0001")) == "Individual"


def test_only_a_qualified_lead_converts(db: Session) -> None:
    lead = LeadService(db, sales_user()).create(
        LeadCreate(lead_source_id=1, prospect_name="X", phone="9437099999", interested_model_id=7)
    )
    with pytest.raises(Conflict, match="qualified"):
        OpportunityService(db, sales_user()).convert_lead(lead.id, ConvertLead())
    lost = qualified_lead(db, phone="9437077777")
    db.execute(update(Lead).where(Lead.id == lost).values(status="Lost"))
    db.commit()
    with pytest.raises(Conflict, match="lost"):
        OpportunityService(db, sales_user()).convert_lead(lost, ConvertLead())


def test_one_lead_can_become_several_deals_for_the_same_customer(db: Session) -> None:
    lead_id = qualified_lead(db, phone="9437088888")
    service = OpportunityService(db, sales_user())
    first = service.convert_lead(lead_id, ConvertLead())
    customers = db.scalar(select(func.count()).select_from(Customer))
    second = service.convert_lead(
        lead_id,
        ConvertLead(items=[DealItemIn(machine_model_id=7, quantity=3), DealItemIn(machine_model_id=7, quantity=1)]),
    )
    assert second.id != first.id and second.customer_id == first.customer_id and second.lead_id == first.lead_id
    assert [(i.line_no, i.quantity) for i in second.items] == [(1, 3), (2, 1)]
    assert second.quantity == 3 and second.machine_model_id == 7
    assert db.scalar(select(func.count()).select_from(Customer)) == customers  # no second customer
    assert db.scalar(select(Lead.status).where(Lead.id == lead_id)) == "Converted"
    page = service.search(OpportunityQuery(lead_id=lead_id))
    assert page.total == 2
    assert {i.machine_model_name for i in page.items} == {"Excavator 210", "Excavator 210 +1 more"}


def test_a_deal_covers_one_brand_and_its_lines_can_be_replaced(db: Session) -> None:
    deal = make_deal(db)
    service = OpportunityService(db, sales_user())
    view = service.get(deal)
    assert [i.quantity for i in view.items] == [2]  # the lead's own model and quantity became line 1
    base = {"contact_id": view.contact_id}
    with pytest.raises(ApiError, match="brand"):
        service.update(deal, view.row_version, OpportunityUpdate(items=[DealItemIn(machine_model_id=8)], **base))  # type: ignore[arg-type]
    done = service.update(
        deal,
        view.row_version,
        OpportunityUpdate(
            items=[
                DealItemIn(machine_model_id=7, quantity=1, expected_unit_price=Decimal("1000000")),
                DealItemIn(machine_model_id=7, quantity=2, expected_unit_price=Decimal("250000")),
            ],
            **base,  # type: ignore[arg-type]
        ),
    )
    assert [i.line_no for i in done.items] == [1, 2]
    assert done.estimated_value == Decimal("1500000")  # worked out from the lines when no value was given
    emptied = service.update(deal, done.row_version, OpportunityUpdate(items=[], **base))  # type: ignore[arg-type]
    assert emptied.items == [] and emptied.machine_model_id is None


def test_a_customer_with_the_same_phone_must_be_chosen_or_confirmed(db: Session) -> None:
    lead_id = qualified_lead(db, phone="9437000001")
    service = OpportunityService(db, sales_user())
    with pytest.raises(Conflict, match="Mahanadi Coal"):
        service.convert_lead(lead_id, ConvertLead())
    deal = service.convert_lead(lead_id, ConvertLead(existing_customer_id=50))
    assert deal.customer_id == 50
    assert db.scalar(select(Contact.name).where(Contact.customer_id == 50)) == "Ramesh Nayak"


def test_confirming_a_duplicate_creates_another_customer(db: Session) -> None:
    lead_id = qualified_lead(db, phone="9437000001")
    deal = OpportunityService(db, sales_user()).convert_lead(lead_id, ConvertLead(allow_duplicate_customer=True))
    assert deal.customer_id != 50


def test_open_activities_follow_the_lead_to_the_deal(db: Session) -> None:
    lead_id = qualified_lead(db)
    activity = ActivityService(db, sales_user()).create(ActivityCreate(activity_type="Visit", lead_id=lead_id))
    deal = OpportunityService(db, sales_user()).convert_lead(lead_id, ConvertLead())
    row = db.get(SalesActivity, activity.id)
    assert row.opportunity_id == deal.id and row.customer_id == deal.customer_id
    assert deal.activity_count == 1


def test_convert_needs_the_permission_and_an_sop(db: Session, engine: Engine) -> None:
    lead_id = qualified_lead(db)
    with pytest.raises(Forbidden):
        OpportunityService(db, sales_user(permissions=PERMS - {"pre.opportunity.manage"})).convert_lead(
            lead_id, ConvertLead()
        )
    db.execute(update(Lead).where(Lead.id == lead_id).values(principal_id=BRAND))
    db.execute(__import__("sqlalchemy").text("update pre.sop_stage set is_active = 0"))
    with pytest.raises(Conflict, match="No SOP"):
        OpportunityService(db, sales_user()).convert_lead(lead_id, ConvertLead())


def test_handing_the_deal_to_someone_else_needs_the_assign_permission(db: Session) -> None:
    lead_id = qualified_lead(db)
    with pytest.raises(Forbidden):
        OpportunityService(db, sales_user()).convert_lead(lead_id, ConvertLead(salesperson_employee_id=COLLEAGUE))


# ---------------------------------------------------------------- SOP gating


def test_a_deal_cannot_advance_until_its_mandatory_tasks_are_done(db: Session, engine: Engine) -> None:
    deal = make_deal(db)
    service = OpportunityService(db, sales_user())
    view = service.get(deal)
    assert not view.can_advance and set(view.open_tasks) == {"Capture requirement", "Site photos"}
    with pytest.raises(Conflict, match="Capture requirement"):
        service.advance(deal, AdvanceStage())
    service.set_task(deal, 11, ChecklistUpdate(is_done=True))
    with pytest.raises(ApiError, match="needs a document"):
        service.set_task(deal, 12, ChecklistUpdate(is_done=True))
    service.set_task(deal, 12, ChecklistUpdate(is_done=True, attachment_id=attach(engine, deal)))
    assert service.get(deal).can_advance
    moved = service.advance(deal, AdvanceStage(remarks="Requirement clear"))
    assert moved.current_stage_name == "Stage 2" and moved.days_in_stage == 0
    assert [s.state for s in moved.stages] == ["Done", "Current", "Upcoming"]


def test_a_document_of_another_deal_does_not_count(db: Session, engine: Engine) -> None:
    deal = make_deal(db)
    other = make_deal(db, phone="9437077777")
    with pytest.raises(ApiError, match="Attach the document to this deal"):
        OpportunityService(db, sales_user()).set_task(
            deal, 12, ChecklistUpdate(is_done=True, attachment_id=attach(engine, other))
        )


def test_tasks_of_a_later_stage_cannot_be_ticked(db: Session) -> None:
    deal = make_deal(db)
    with pytest.raises(Conflict, match="later stage"):
        OpportunityService(db, sales_user()).set_task(deal, 21, ChecklistUpdate(is_done=True))


def test_untick_reopens_the_task(db: Session, engine: Engine) -> None:
    deal = make_deal(db)
    finish_stage_one(db, engine, deal)
    service = OpportunityService(db, sales_user())
    assert service.get(deal).can_advance
    service.set_task(deal, 11, ChecklistUpdate(is_done=False))
    assert service.get(deal).open_tasks == ["Capture requirement"]


def test_override_needs_the_permission_and_a_reason(db: Session) -> None:
    deal = make_deal(db)
    with pytest.raises(Conflict):
        OpportunityService(db, sales_user()).advance(deal, AdvanceStage())
    with pytest.raises(Forbidden):
        OpportunityService(db, sales_user()).advance(deal, AdvanceStage(override=True, remarks="x"))
    manager = OpportunityService(db, boss_user())
    with pytest.raises(ApiError, match="Say why"):
        manager.advance(deal, AdvanceStage(override=True))
    assert (
        manager.advance(deal, AdvanceStage(override=True, remarks="Customer in a hurry")).current_stage_name
        == "Stage 2"
    )
    log = db.scalars(select(OpportunityStageLog).order_by(OpportunityStageLog.id)).all()[-1]
    assert log.remarks == "Override: Customer in a hurry"


def test_the_last_stage_cannot_advance_and_back_needs_a_reason(db: Session, engine: Engine) -> None:
    deal = make_deal(db)
    manager = OpportunityService(db, boss_user())
    manager.advance(deal, AdvanceStage(override=True, remarks="a"))
    manager.advance(deal, AdvanceStage(override=True, remarks="b"))
    with pytest.raises(Conflict, match="last stage"):
        manager.advance(deal, AdvanceStage(override=True, remarks="c"))
    assert manager.back(deal, BackStage(remarks="Spec changed")).current_stage_name == "Stage 2"
    manager.back(deal, BackStage(remarks="Again"))
    with pytest.raises(Conflict, match="first stage"):
        manager.back(deal, BackStage(remarks="Again"))
    with pytest.raises(ValueError):
        BackStage(remarks="")


def test_stage_log_counts_the_days_spent(db: Session, engine: Engine) -> None:
    deal = make_deal(db)
    finish_stage_one(db, engine, deal)
    db.execute(update(Opportunity).where(Opportunity.id == deal).values(stage_entered_at=utcnow() - timedelta(days=4)))
    OpportunityService(db, sales_user()).advance(deal, AdvanceStage())
    assert (
        db.scalars(select(OpportunityStageLog).order_by(OpportunityStageLog.id)).all()[-1].days_in_previous_stage == 4
    )


def test_overdue_follows_the_stage_allowance(db: Session, engine: Engine) -> None:
    deal = make_deal(db)
    service = OpportunityService(db, sales_user())
    assert service.search(OpportunityQuery(overdue=True)).total == 0
    db.execute(update(Opportunity).where(Opportunity.id == deal).values(stage_entered_at=utcnow() - timedelta(days=3)))
    assert service.search(OpportunityQuery(overdue=True)).total == 1  # stage 1 allows 2 days
    assert service.get(deal).is_overdue
    assert service.board(BoardQuery()).columns[0].cards[0].is_overdue


# ---------------------------------------------------------------- lifecycle and visibility


def test_hold_resume_and_lose(db: Session) -> None:
    deal = make_deal(db)
    service = OpportunityService(db, sales_user())
    assert service.hold(deal, OpportunityNote(note="Customer travelling")).status == "On hold"
    with pytest.raises(Conflict):
        service.advance(deal, AdvanceStage())
    assert service.resume(deal, OpportunityNote()).status == "Open"
    reason = db.scalar(
        select(LookupValue.id)
        .join(LookupType, LookupType.id == LookupValue.lookup_type_id)
        .where(LookupType.code == "LOST_REASON")
    )
    lost = service.lose(deal, OpportunityLose(reason_lookup_id=reason, lost_to_competitor_id=3))
    assert lost.status == "Lost" and lost.lost_reason == "Price" and lost.lost_to_competitor_name == "Komatsu"
    assert lost.closed_at is not None
    with pytest.raises(Conflict):
        service.hold(deal, OpportunityNote())


def test_update_validates_the_contact_model_and_owner(db: Session) -> None:
    deal = make_deal(db)
    service = OpportunityService(db, sales_user())
    view = service.get(deal)
    base = dict(quantity=3, estimated_value=3000000, expected_close_date=None, finance_mode="Financed")
    updated = service.update(deal, view.row_version, OpportunityUpdate(machine_model_id=7, competitor_id=3, **base))  # type: ignore[arg-type]
    assert updated.quantity == 3 and updated.finance_mode == "Financed" and updated.competitor_name == "Komatsu"
    with pytest.raises(ApiError, match="deal's brand"):
        service.update(deal, updated.row_version, OpportunityUpdate(machine_model_id=8, **base))  # type: ignore[arg-type]
    with pytest.raises(ApiError, match="contact"):
        service.update(deal, updated.row_version, OpportunityUpdate(contact_id=999, **base))  # type: ignore[arg-type]
    with pytest.raises(Forbidden):
        service.update(deal, updated.row_version, OpportunityUpdate(salesperson_employee_id=COLLEAGUE, **base))  # type: ignore[arg-type]


def test_a_salesperson_sees_only_their_own_deals(db: Session) -> None:
    mine = make_deal(db)
    theirs = (
        OpportunityService(db, boss_user())
        .convert_lead(
            LeadService(db, boss_user())
            .qualify(
                LeadService(db, boss_user())
                .create(
                    LeadCreate(
                        lead_source_id=1,
                        prospect_name="Z",
                        phone="9437055555",
                        interested_model_id=7,
                        principal_id=BRAND,
                        assigned_to_employee_id=COLLEAGUE,
                    )
                )
                .id,
                LeadQualify(),
            )
            .id,
            ConvertLead(),
        )
        .id
    )
    assert [i.id for i in OpportunityService(db, sales_user()).search(OpportunityQuery()).items] == [mine]
    assert {i.id for i in OpportunityService(db, boss_user()).search(OpportunityQuery()).items} == {mine, theirs}
    with pytest.raises(NotFound):
        OpportunityService(db, sales_user()).get(theirs)
    outsider = boss_user(branch_ids=frozenset({OTHER_BRANCH}))
    assert OpportunityService(db, outsider).search(OpportunityQuery()).total == 0


def test_timeline_and_board(db: Session, engine: Engine) -> None:
    deal = make_deal(db)
    finish_stage_one(db, engine, deal)
    service = OpportunityService(db, sales_user())
    service.advance(deal, AdvanceStage(remarks="Ready"))
    ActivityService(db, sales_user()).create(ActivityCreate(activity_type="Call", opportunity_id=deal))
    kinds = [e.kind for e in service.timeline(deal)]
    assert {"Stage", "Status", "Activity", "Task"} <= set(kinds)
    board = service.board(BoardQuery())
    assert [c.name for c in board.columns] == ["Stage 1", "Stage 2", "Stage 3"]
    assert [c.count for c in board.columns] == [0, 1, 0]
    assert board.columns[1].value == 2500000 and board.on_hold == 0
    service.hold(deal, OpportunityNote())
    assert service.board(BoardQuery()).on_hold == 1


# ---------------------------------------------------------------- SOP master


def test_a_brand_with_its_own_sop_uses_it(db: Session) -> None:
    sop = SopService(db, boss_user())
    assert [s.code for s in stages_for_brand(db, BRAND)] == ["ENQ", "SITE", "ADV"]
    stage = sop.create_stage(
        SopStageIn(principal_id=BRAND, sequence=1, code="own1", name="Brand stage", expected_days=3)
    )
    sop.create_item(SopItemIn(sop_stage_id=stage.id, sequence=1, item_text="Brand task"))
    assert [s.code for s in stages_for_brand(db, BRAND)] == ["OWN1"]
    assert [s.code for s in stages_for_brand(db, 999)] == ["ENQ", "SITE", "ADV"]
    listed = sop.list(BRAND)
    assert listed[0].principal_name == "Tata Hitachi" and listed[0].items[0].item_text == "Brand task"


def test_sop_changes_need_the_permission_and_unique_positions(db: Session) -> None:
    with pytest.raises(Forbidden):
        SopService(db, sales_user()).create_stage(SopStageIn(sequence=9, code="X", name="X"))
    sop = SopService(db, boss_user())
    with pytest.raises(ApiError, match="position"):
        sop.create_stage(SopStageIn(sequence=1, code="NEW", name="Clash"))
    with pytest.raises(ApiError, match="code"):
        sop.create_stage(SopStageIn(sequence=9, code="enq", name="Clash"))
    stage = sop.create_stage(SopStageIn(sequence=9, code="LATE", name="Late"))
    again = sop.update_stage(
        stage.id, stage.row_version, SopStageIn(sequence=9, code="LATE", name="Later", is_active=False)
    )
    assert again.name == "Later" and not again.is_active
    assert [s.code for s in stages_for_brand(db, None)] == ["ENQ", "SITE", "ADV"]


def test_a_deal_can_only_be_given_to_the_sales_team(db: Session) -> None:
    deal = make_deal(db)
    insert_row(db.get_bind(), "core.employee", id=70, company_id=CO, employee_code="E70", first_name="Dev",
               last_name="Service", branch_id=BRANCH, status="Active")  # fmt: skip
    service = OpportunityService(db, boss_user())
    view = service.get(deal)
    base = {"contact_id": view.contact_id}
    with pytest.raises(ApiError, match="sales team"):
        service.update(deal, view.row_version, OpportunityUpdate(salesperson_employee_id=70, **base))  # type: ignore[arg-type]
    done = service.update(deal, view.row_version, OpportunityUpdate(salesperson_employee_id=COLLEAGUE, **base))  # type: ignore[arg-type]
    assert done.salesperson_employee_id == COLLEAGUE
