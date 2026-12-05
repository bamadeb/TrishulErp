"""Pre-sales phase 8: lead and deal ratings, manual assessments and overrides, history and the performance rating."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from trishul_api.common.errors import ApiError, Conflict, Forbidden, NotFound
from trishul_api.db import set_audit_context
from trishul_api.db.models import EntityRating, RatingCriterion, RatingHistory
from trishul_api.modules.presales.activity_schemas import ActivityComplete, ActivityCreate, CheckIn
from trishul_api.modules.presales.activity_service import ActivityService
from trishul_api.modules.presales.lead_schemas import LeadCreate
from trishul_api.modules.presales.lead_service import LeadService
from trishul_api.modules.presales.opportunity_service import OpportunityService
from trishul_api.modules.presales.rating_schemas import AnswerIn, AssessmentIn, CriterionCreate, CriterionIn, OverrideIn
from trishul_api.modules.presales.rating_service import (
    RatingService,
    half_up,
    months_ahead,
    refresh_quietly,
    scale,
    value_band,
)

from .sqlite_db import insert_row
from .test_presales_opportunities import (
    BOSS_PERMS,
    BRAND,
    ME,
    PERMS,
    TABLES,
    boss_user,
    build_engine,
    make_deal,
    sales_user,
)

RATING_TABLES = [
    *TABLES, "pre.rating_criterion", "pre.rating_assessment", "pre.entity_rating", "pre.rating_history",
    "pre.financer", "sal.sales_order",
]  # fmt: skip
NOW = datetime.now(UTC).replace(tzinfo=None)
SITE = (20.2961, 85.8245)

CRITERIA = {
    "Lead": ["INTEREST", "CLARITY", "VALUE", "TIMELINE", "BUDGET", "DECISION_MAKER", "FOLLOW_UP", "PROBABILITY"],
    "Opportunity": ["INTEREST", "CLARITY", "VALUE", "TIMELINE", "BUDGET", "DECISION_MAKER", "FOLLOW_UP", "PROBABILITY"],
    "Activity": ["COMPLETION", "ON_TIME", "VERIFIED", "FOLLOW_UP_DISCIPLINE", "OUTCOMES"],
}
ACTIVITY_WEIGHTS = {"COMPLETION": 30, "ON_TIME": 20, "VERIFIED": 20, "FOLLOW_UP_DISCIPLINE": 20, "OUTCOMES": 10}


def rater(**kw: object):
    return boss_user(permissions=BOSS_PERMS | {"pre.rating.manage"}, **kw)


@pytest.fixture
def db() -> Session:
    engine = build_engine(list(dict.fromkeys(RATING_TABLES)))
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
                weight=ACTIVITY_WEIGHTS.get(code, 12.5) if subject == "Activity" else 12.5,
                sort_order=order,
            )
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


def criterion_id(db: Session, subject: str, code: str) -> int:
    return db.scalar(select(RatingCriterion.id).where(RatingCriterion.subject == subject, RatingCriterion.code == code))


def new_lead(db: Session, **kw: object) -> int:
    values = dict(
        lead_source_id=1,
        prospect_name="Ramesh",
        phone="9437012345",
        interested_model_id=7,
        principal_id=BRAND,
        quantity=3,
    )
    values.update(kw)
    return LeadService(db, sales_user()).create(LeadCreate(**values)).id  # type: ignore[arg-type]


def scores(detail) -> dict[str, tuple[int | None, str]]:
    return {c.code: (c.used_score, c.used_from) for c in detail.criteria}


# ---------------------------------------------------------------- small rules


def test_stars_round_half_up_and_stay_in_range() -> None:
    assert [half_up(x) for x in (0.2, 1.49, 2.5, 4.5, 9)] == [1, 1, 3, 5, 5]
    assert [scale(x) for x in (0, 0.5, 1)] == [1, 3, 5]
    assert value_band(None) is None and [
        value_band(Decimal(v)) for v in (100000, 800000, 2000000, 4000000, 9000000)
    ] == [1, 2, 3, 4, 5]
    assert months_ahead(None) is None
    assert (
        months_ahead(date.today() + timedelta(days=10)) == 5 and months_ahead(date.today() + timedelta(days=400)) == 1
    )


# ---------------------------------------------------------------- lead rating


def test_a_lead_is_rated_from_its_records_and_leaves_out_what_it_cannot_judge(db: Session) -> None:
    lead = new_lead(db, expected_purchase_month=date.today().replace(day=1) + timedelta(days=40))
    detail = RatingService(db, sales_user()).detail("Lead", lead)
    got = scores(detail)
    assert got["CLARITY"] == (4, "Data")  # four of five details known (no application)
    assert got["VALUE"] == (4, "Data") and got["PROBABILITY"] == (1, "Data")  # 3 units; a New lead
    assert got["TIMELINE"][1] == "Data" and got["BUDGET"] == (None, "None") and got["INTEREST"] == (None, "None")
    assert detail.source == "Calculated" and detail.stars is not None and detail.criteria_used < detail.criteria_total
    assert detail.calculated_score is not None and 1 <= detail.stars <= 5
    assert [h.source for h in detail.history] == ["Calculated"]


def test_the_last_outcome_sets_the_interest(db: Session) -> None:
    from trishul_api.db.models import LookupType, LookupValue

    tid = insert_row(db.get_bind(), "core.lookup_type", code="ACTIVITY_OUTCOME", name="o")
    interested = insert_row(
        db.get_bind(), "core.lookup_value", lookup_type_id=tid, code="INTERESTED", label="Interested"
    )
    not_interested = insert_row(
        db.get_bind(), "core.lookup_value", lookup_type_id=tid, code="NOT_INTERESTED", label="No"
    )
    assert LookupType and LookupValue
    lead = new_lead(db)
    service = ActivityService(db, sales_user())
    first = service.create(ActivityCreate(activity_type="Call", lead_id=lead)).id
    service.complete(first, service.get(first).row_version, ActivityComplete(outcome_lookup_id=interested))
    assert scores(RatingService(db, sales_user()).detail("Lead", lead))["INTEREST"] == (5, "Data")
    second = service.create(ActivityCreate(activity_type="Call", lead_id=lead)).id
    service.complete(second, service.get(second).row_version, ActivityComplete(outcome_lookup_id=not_interested))
    detail = RatingService(db, sales_user()).detail("Lead", lead)
    assert scores(detail)["INTEREST"] == (1, "Data")


def test_a_manual_answer_beats_the_data_and_can_be_taken_back(db: Session) -> None:
    lead = new_lead(db)
    service = RatingService(db, sales_user())
    before = service.detail("Lead", lead)
    detail = service.assess(
        "Lead",
        lead,
        AssessmentIn(
            answers=[
                AnswerIn(criterion_id=criterion_id(db, "Lead", "BUDGET"), score=5, remarks="Has the money"),
                AnswerIn(criterion_id=criterion_id(db, "Lead", "PROBABILITY"), score=5),
            ]
        ),
    )
    got = scores(detail)
    assert got["BUDGET"] == (5, "Manual") and got["PROBABILITY"] == (5, "Manual")
    assert detail.calculated_score > before.calculated_score
    cleared = service.assess(
        "Lead", lead, AssessmentIn(answers=[AnswerIn(criterion_id=criterion_id(db, "Lead", "PROBABILITY"), score=None)])
    )
    assert scores(cleared)["PROBABILITY"] == (1, "Data") and scores(cleared)["BUDGET"] == (5, "Manual")
    with pytest.raises(ApiError, match="not a criterion"):
        service.assess(
            "Lead",
            lead,
            AssessmentIn(answers=[AnswerIn(criterion_id=criterion_id(db, "Opportunity", "BUDGET"), score=3)]),
        )
    with pytest.raises(Forbidden):
        RatingService(db, sales_user(permissions=frozenset({"pre.lead.view"}))).assess(
            "Lead", lead, AssessmentIn(answers=[AnswerIn(criterion_id=criterion_id(db, "Lead", "BUDGET"), score=3)])
        )


def test_a_manager_override_keeps_the_calculated_stars_and_is_logged(db: Session) -> None:
    lead = new_lead(db)
    service = RatingService(db, rater())
    calculated = service.detail("Lead", lead).calculated_stars
    with pytest.raises(Forbidden):
        RatingService(db, sales_user()).override("Lead", lead, OverrideIn(stars=5, reason="Hot lead"))
    with pytest.raises(ValueError):
        OverrideIn(stars=5, reason="x")
    overridden = service.override("Lead", lead, OverrideIn(stars=5, reason="Customer confirmed the budget"))
    assert (overridden.stars, overridden.source, overridden.calculated_stars, overridden.manual_reason) == (
        5,
        "Manual",
        calculated,
        "Customer confirmed the budget",
    )
    # New data does not undo the override.
    service.assess(
        "Lead", lead, AssessmentIn(answers=[AnswerIn(criterion_id=criterion_id(db, "Lead", "BUDGET"), score=1)])
    )
    assert service.detail("Lead", lead).stars == 5
    back = service.clear_override("Lead", lead)
    assert back.source == "Calculated" and back.stars == back.calculated_stars
    assert [h.source for h in back.history][:2] == ["Manual cleared", "Manual"]
    with pytest.raises(Conflict):
        service.clear_override("Lead", lead)


def test_history_is_written_only_when_the_stars_in_force_change(db: Session) -> None:
    lead = new_lead(db)
    service = RatingService(db, sales_user())
    service.detail("Lead", lead)
    service.refresh("Lead", lead)
    service.refresh("Lead", lead)
    db.commit()
    assert db.scalars(select(RatingHistory).where(RatingHistory.subject == "Lead")).all().__len__() == 1


def test_ratings_follow_visibility(db: Session) -> None:
    lead = new_lead(db)
    RatingService(db, sales_user()).detail("Lead", lead)
    with pytest.raises(NotFound):
        RatingService(db, sales_user(id=77, employee_id=101)).detail("Lead", lead)


# ---------------------------------------------------------------- deal rating


def test_a_deal_is_rated_and_an_advance_counts_as_budget(db: Session) -> None:
    deal = make_deal(db)
    service = RatingService(db, sales_user())
    first = service.detail("Opportunity", deal)
    assert scores(first)["BUDGET"] == (None, "None") and scores(first)["CLARITY"][1] == "Data"
    insert_row(
        db.get_bind(),
        "sal.receipt",
        receipt_no="R1",
        branch_id=10,
        customer_id=OpportunityService(db, sales_user()).get(deal).customer_id,
        receipt_date=date.today(),
        receipt_type="Order advance",
        payment_mode="Cash",
        amount=Decimal(1000),
        status="Posted",
        opportunity_id=deal,
    )
    refreshed = service.assess(
        "Opportunity",
        deal,
        AssessmentIn(answers=[AnswerIn(criterion_id=criterion_id(db, "Opportunity", "DECISION_MAKER"), score=4)]),
    )
    assert scores(refreshed)["BUDGET"] == (5, "Data") and scores(refreshed)["DECISION_MAKER"] == (4, "Manual")
    assert refreshed.calculated_score > first.calculated_score


def test_the_chance_entered_on_the_deal_sets_the_probability(db: Session) -> None:
    deal = make_deal(db)
    db.execute(text("update pre.opportunity set probability_pct = 75, estimated_value = 6000000"))
    db.commit()
    got = scores(RatingService(db, sales_user()).detail("Opportunity", deal))
    assert got["PROBABILITY"] == (4, "Data") and got["VALUE"] == (5, "Data")


# ---------------------------------------------------------------- criteria and weights


def test_changing_a_weight_changes_the_stars_and_new_criteria_are_manual(db: Session) -> None:
    lead = new_lead(db, quantity=5)
    service = RatingService(db, rater())
    stars = service.detail("Lead", lead).calculated_score
    interest = next(c for c in service.criteria("Lead") if c.code == "PROBABILITY")  # a New lead scores 1 here
    service.update_criterion(
        interest.id,
        interest.row_version,
        CriterionIn(
            name=interest.name, description=interest.description, weight=Decimal(90), sort_order=interest.sort_order
        ),
    )
    assert service.refresh("Lead", lead).calculated_score < stars
    with pytest.raises(Forbidden):
        RatingService(db, sales_user()).update_criterion(
            interest.id, interest.row_version, CriterionIn(name="x", weight=Decimal(1))
        )
    made = service.create_criterion(
        CriterionCreate(subject="Lead", code="competition", name="Competition", weight=Decimal(10))
    )
    assert made.code == "COMPETITION" and not made.worked_out_from_data
    with pytest.raises(ApiError, match="already"):
        service.create_criterion(CriterionCreate(subject="Lead", code="COMPETITION", name="Again", weight=Decimal(10)))
    assert any(c.code == "COMPETITION" for c in service.criteria("Lead"))


def test_a_rating_failure_never_blocks_the_caller(db: Session) -> None:
    refresh_quietly(db, "Lead", 999999)  # no such lead: logged, not raised
    refresh_quietly(db, "Lead", None)


# ---------------------------------------------------------------- performance


def test_performance_rates_the_quality_of_the_work_not_the_number_of_tasks(db: Session) -> None:
    lead = new_lead(db, captured_latitude=SITE[0], captured_longitude=SITE[1])
    field = sales_user(permissions=PERMS | {"pre.checkin.manage"})
    service = ActivityService(db, field)
    done_on_time = service.create(
        ActivityCreate(activity_type="Visit", lead_id=lead, planned_at=NOW - timedelta(minutes=1))
    ).id
    service.check_in(done_on_time, CheckIn(latitude=SITE[0], longitude=SITE[1]))
    service.complete(done_on_time, service.get(done_on_time).row_version, ActivityComplete())
    service.create(
        ActivityCreate(activity_type="Call", lead_id=lead, planned_at=NOW - timedelta(hours=3))
    )  # due, never done
    item = RatingService(db, field).performance(ME)
    parts = {c.code: c.used_score for c in item.criteria}
    assert parts["COMPLETION"] == 3 and parts["ON_TIME"] == 5 and parts["VERIFIED"] == 5  # half done; on time; verified
    assert parts["OUTCOMES"] == 1 and parts["FOLLOW_UP_DISCIPLINE"] is None  # no outcome recorded; nothing to follow up
    assert item.stars in (3, 4) and item.period_month == f"{date.today():%Y-%m}"


def test_a_month_with_hardly_any_work_is_not_rated(db: Session) -> None:
    lead = new_lead(db)
    service = ActivityService(db, sales_user())
    one = service.create(ActivityCreate(activity_type="Call", lead_id=lead, planned_at=NOW - timedelta(minutes=1))).id
    service.complete(one, service.get(one).row_version, ActivityComplete())  # no outcome: would be 1 star on its own
    assert RatingService(db, sales_user()).performance(ME).stars is None


def test_nobody_is_rated_without_work(db: Session) -> None:
    item = RatingService(db, sales_user()).performance(ME)
    assert item.stars is None and item.score is None and all(c.used_from == "None" for c in item.criteria)


def test_the_nightly_pass_rates_open_leads_and_deals(db: Session) -> None:
    new_lead(db)
    make_deal(db, phone="9437066666")
    count = RatingService(db).refresh_all()
    assert count >= 2
    assert {r.subject for r in db.scalars(select(EntityRating))} == {"Lead", "Opportunity"}
