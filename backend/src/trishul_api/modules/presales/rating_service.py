# ruff: noqa: E501
"""Ratings: how good a lead or a deal looks, and how well a salesperson works.

Three separate ratings, never mixed:

  * Lead quality and deal quality   1 to 5 stars from weighted criteria (customer interest, requirement clarity, value,
                                    timeline, budget, decision-maker, follow-up progress, probability). Each criterion
                                    is worked out from the records (activity outcomes, deal fields, the SOP, the loan and
                                    the advance) unless someone has assessed it by hand, which always wins. A criterion
                                    nobody can judge yet is left out, not scored zero. A manager may override the stars
                                    with a reason; the calculated stars stay on record, and "clear" returns to them.
  * Activity performance            a salesperson's month: tasks completed, on time, visits verified at the customer,
                                    follow-ups kept, outcomes recorded. It judges the quality of the work, not how many
                                    tasks were created, and says nothing about whether the leads turned into business.

Every change of the stars in force is written to pre.rating_history. Ratings are refreshed when the record changes (a
failure to rate never blocks the action) and again every night.
"""

import json
import logging
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from trishul_api.auth import CurrentUser
from trishul_api.common.concurrency import check_row_version
from trishul_api.common.errors import ApiError, Conflict, NotFound
from trishul_api.db.models import (
    AppUser,
    EntityRating,
    FinanceApplication,
    Lead,
    LocationCheck,
    LookupValue,
    Opportunity,
    PerformanceRating,
    RatingAssessment,
    RatingCriterion,
    RatingHistory,
    Receipt,
    SalesActivity,
)
from trishul_api.modules.presales.common import (
    LEAD_MANAGE,
    OPP_MANAGE,
    RATING_MANAGE,
    err,
    now,
    require,
    visible_leads,
    visible_opportunities,
)
from trishul_api.modules.presales.rating_schemas import (
    AssessmentIn,
    CriterionCreate,
    CriterionIn,
    CriterionOut,
    CriterionScore,
    OverrideIn,
    PerformanceItem,
    RatingDetail,
    RatingHistoryItem,
)
from trishul_api.modules.presales.sop_service import stages_for_brand

log = logging.getLogger(__name__)

ZERO = Decimal(0)
OUTCOME_SCORE = {"INTERESTED": 5, "DEMO_REQUESTED": 5, "QUOTE_REQUESTED": 5, "CALL_BACK": 3, "NOT_INTERESTED": 1}
#: Criteria the system can work out from the records; any other criterion is assessed by hand only.
DATA_CRITERIA = {
    "Lead": {"INTEREST", "CLARITY", "VALUE", "TIMELINE", "FOLLOW_UP", "PROBABILITY"},
    "Opportunity": {"INTEREST", "CLARITY", "VALUE", "TIMELINE", "BUDGET", "FOLLOW_UP", "PROBABILITY"},
    "Activity": {"COMPLETION", "ON_TIME", "VERIFIED", "FOLLOW_UP_DISCIPLINE", "OUTCOMES"},
}
FIELD_TYPES = ("Visit", "Demo", "Meeting")
MIN_TASKS_TO_RATE = 3  # a month with fewer tasks than this is not rated: one task says nothing


def half_up(value: float | Decimal) -> int:
    """2.5 -> 3 (not banker's rounding), kept inside 1..5."""
    return max(1, min(5, int(Decimal(str(value)) + Decimal("0.5"))))


def scale(share: float) -> int:
    """A share from 0 to 1 as a score from 1 to 5."""
    return half_up(1 + 4 * max(0.0, min(1.0, share)))


def months_ahead(day: date | None) -> int | None:
    """Score for how soon a date is: this month or past 5, within 3 months 4, within 6 months 3, a year 2, later 1."""
    if day is None:
        return None
    months = (day - date.today()).days / 30
    if months <= 1:
        return 5
    if months <= 3:
        return 4
    if months <= 6:
        return 3
    if months <= 12:
        return 2
    return 1


def value_band(value: Decimal | None) -> int | None:
    """Deal size in rupees: under 5 lakh 1, 10 lakh 2, 25 lakh 3, 50 lakh 4, more 5."""
    if value is None:
        return None
    for limit, score in ((500_000, 1), (1_000_000, 2), (2_500_000, 3), (5_000_000, 4)):
        if value < limit:
            return score
    return 5


def month_bounds(month: date) -> tuple[datetime, datetime]:
    first = month.replace(day=1)
    following = (first.replace(day=28) + timedelta(days=4)).replace(day=1)
    return datetime.combine(first, time.min), datetime.combine(following, time.min)


class RatingService:
    def __init__(self, db: Session, actor: CurrentUser | None = None) -> None:
        self._db = db
        self._actor = actor

    # ------------------------------------------------------------------ criteria (configuration)

    def criteria(self, subject: str | None = None, include_inactive: bool = False) -> list[CriterionOut]:
        statement = select(RatingCriterion).order_by(
            RatingCriterion.subject, RatingCriterion.sort_order, RatingCriterion.id
        )
        if subject is not None:
            statement = statement.where(RatingCriterion.subject == subject)
        if not include_inactive:
            statement = statement.where(RatingCriterion.is_active)
        return [self._criterion_out(c) for c in self._db.scalars(statement)]

    def update_criterion(self, criterion_id: int, expected: bytes, data: CriterionIn) -> CriterionOut:
        self._require_manage("Changing the rating criteria needs the rating permission.")
        row = self._db.get(RatingCriterion, criterion_id)
        if row is None:
            raise NotFound("No such criterion.")
        check_row_version(row.row_version, expected)
        row.name, row.description, row.weight = data.name, data.description, data.weight
        row.sort_order, row.is_active = data.sort_order, data.is_active
        row.updated_at, row.updated_by_user_id = now(), self._actor.id if self._actor else None
        self._flush("The criterion could not be saved.")
        self._db.refresh(row)
        return self._criterion_out(row)

    def create_criterion(self, data: CriterionCreate) -> CriterionOut:
        self._require_manage("Adding a rating criterion needs the rating permission.")
        code = data.code.upper()
        if self._db.scalar(
            select(RatingCriterion.id).where(RatingCriterion.subject == data.subject, RatingCriterion.code == code)
        ):
            raise err("code", "This subject already has a criterion with that code.")
        row = RatingCriterion(
            subject=data.subject, code=code, name=data.name, description=data.description, weight=data.weight,
            sort_order=data.sort_order, is_active=data.is_active, created_by_user_id=self._actor.id if self._actor else None,
        )  # fmt: skip
        self._db.add(row)
        self._flush("The criterion could not be saved.")
        self._db.refresh(row)
        return self._criterion_out(row)

    @staticmethod
    def _criterion_out(c: RatingCriterion) -> CriterionOut:
        return CriterionOut(
            id=c.id, subject=c.subject, code=c.code, name=c.name, description=c.description, weight=c.weight,
            sort_order=c.sort_order, is_active=c.is_active,
            worked_out_from_data=c.code in DATA_CRITERIA.get(c.subject, set()), row_version=c.row_version,
        )  # fmt: skip

    # ------------------------------------------------------------------ one lead or deal

    def detail(self, subject: str, entity_id: int) -> RatingDetail:
        entity = self._visible(subject, entity_id)
        rating = self._rating_row(subject, entity.id) or self.refresh(subject, entity.id)
        return self._detail(subject, entity, rating)

    def assess(self, subject: str, entity_id: int, data: AssessmentIn) -> RatingDetail:
        require(
            self._actor,
            LEAD_MANAGE if subject == "Lead" else OPP_MANAGE,
            "Assessing needs the lead or deal permission.",
        )
        entity = self._visible(subject, entity_id)
        valid = {c.id: c for c in self._db.scalars(select(RatingCriterion).where(RatingCriterion.subject == subject))}
        for answer in data.answers:
            criterion = valid.get(answer.criterion_id)
            if criterion is None or not criterion.is_active:
                raise err("criterionId", "That is not a criterion of this rating.")
            existing = self._db.scalar(
                select(RatingAssessment).where(
                    RatingAssessment.subject == subject,
                    RatingAssessment.entity_id == entity.id,
                    RatingAssessment.rating_criterion_id == criterion.id,
                )
            )
            if answer.score is None:
                if existing is not None:
                    self._db.delete(existing)
                continue
            if existing is None:
                existing = RatingAssessment(subject=subject, entity_id=entity.id, rating_criterion_id=criterion.id)
                self._db.add(existing)
            existing.score, existing.remarks = answer.score, answer.remarks
            existing.assessed_by_user_id, existing.assessed_at = (self._actor.id if self._actor else None), now()
        self._db.flush()
        rating = self.refresh(subject, entity.id, reason="Assessment changed")
        self._db.commit()
        return self._detail(subject, entity, rating)

    def override(self, subject: str, entity_id: int, data: OverrideIn) -> RatingDetail:
        self._require_manage("Overriding a rating needs the rating permission.")
        entity = self._visible(subject, entity_id)
        rating = self._rating_row(subject, entity.id) or self.refresh(subject, entity.id)
        old = rating.stars
        rating.manual_stars, rating.manual_reason = data.stars, data.reason
        rating.manual_by_user_id, rating.manual_at = (self._actor.id if self._actor else None), now()
        rating.stars = data.stars
        self._log(
            subject, entity.id, rating.employee_id, old, rating.stars, rating.calculated_score, "Manual", data.reason
        )
        self._db.commit()
        return self._detail(subject, entity, rating)

    def clear_override(self, subject: str, entity_id: int) -> RatingDetail:
        self._require_manage("Clearing an override needs the rating permission.")
        entity = self._visible(subject, entity_id)
        rating = self._rating_row(subject, entity.id)
        if rating is None or rating.manual_stars is None:
            raise Conflict("This rating has no manual override.")
        old = rating.stars
        rating.manual_stars = rating.manual_reason = rating.manual_by_user_id = rating.manual_at = None
        rating.stars = rating.calculated_stars
        self._log(
            subject, entity.id, rating.employee_id, old, rating.stars, rating.calculated_score, "Manual cleared", None
        )
        self._db.commit()
        return self._detail(subject, entity, rating)

    def history(self, subject: str, entity_id: int) -> list[RatingHistoryItem]:
        self._visible(subject, entity_id)
        return self._history(subject, entity_id)

    # ------------------------------------------------------------------ the engine

    def refresh(self, subject: str, entity_id: int, *, reason: str | None = None) -> EntityRating:
        """Works the rating out again and keeps the old one's history. The caller commits."""
        entity = self._load(subject, entity_id)
        owner = entity.assigned_to_employee_id if subject == "Lead" else entity.salesperson_employee_id
        criteria = list(
            self._db.scalars(
                select(RatingCriterion).where(RatingCriterion.subject == subject, RatingCriterion.is_active)
                .order_by(RatingCriterion.sort_order)
            )
        )  # fmt: skip
        scores = self._scores(subject, entity, criteria)
        used = [(c, s) for c, (s, _) in zip(criteria, scores, strict=True) if s is not None]
        weight = sum((Decimal(c.weight) for c, _ in used), ZERO)
        calculated_score = (
            (sum((Decimal(c.weight) * s for c, s in used), ZERO) / weight).quantize(Decimal("0.01")) if used and weight > 0 else None
        )  # fmt: skip
        calculated_stars = half_up(calculated_score) if calculated_score is not None else None
        rating = self._rating_row(subject, entity.id)
        old_stars = rating.stars if rating is not None else None
        created = rating is None
        if rating is None:
            rating = EntityRating(subject=subject, entity_id=entity.id)
            self._db.add(rating)
        rating.employee_id = owner
        rating.calculated_score, rating.calculated_stars = calculated_score, calculated_stars
        rating.criteria_used, rating.criteria_total = len(used), len(criteria)
        rating.stars = rating.manual_stars if rating.manual_stars is not None else calculated_stars
        rating.calculated_at = now()
        self._db.flush()
        if (created and rating.stars is not None) or (not created and old_stars != rating.stars):
            self._log(subject, entity.id, owner, old_stars, rating.stars, calculated_score, "Calculated", reason)
        return rating

    def _scores(self, subject: str, entity: Any, criteria: list[RatingCriterion]) -> list[tuple[int | None, str]]:
        manual = {
            a.rating_criterion_id: a.score
            for a in self._db.scalars(
                select(RatingAssessment).where(
                    RatingAssessment.subject == subject, RatingAssessment.entity_id == entity.id
                )
            )
        }
        data = self._lead_data(entity) if subject == "Lead" else self._deal_data(entity)
        out: list[tuple[int | None, str]] = []
        for c in criteria:
            if c.id in manual:
                out.append((manual[c.id], "Manual"))
            elif data.get(c.code) is not None:
                out.append((data[c.code], "Data"))
            else:
                out.append((None, "None"))
        return out

    # -- lead

    def _lead_data(self, lead: Lead) -> dict[str, int | None]:
        age_days = (now() - lead.created_at).days if lead.created_at else 0
        present = [
            lead.principal_id,
            lead.interested_model_id,
            lead.quantity,
            lead.application_lookup_id,
            lead.expected_purchase_month,
        ]
        quantity = lead.quantity
        recent = self._db.scalar(
            select(func.count()).select_from(SalesActivity).where(
                SalesActivity.lead_id == lead.id, SalesActivity.is_active, SalesActivity.ended_at >= now() - timedelta(days=14)
            )
        ) or 0  # fmt: skip
        anything = self._db.scalar(
            select(func.count()).select_from(SalesActivity).where(SalesActivity.lead_id == lead.id, SalesActivity.is_active)
        ) or 0  # fmt: skip
        follow = (
            5
            if recent >= 3
            else 4
            if recent == 2
            else 3
            if recent == 1
            else 2
            if anything
            else (1 if age_days >= 2 else None)
        )
        status_score = {"New": 1, "Contacted": 2, "Qualified": 4, "Converted": 5, "Lost": 1}
        return {
            "INTEREST": self._interest(or_(SalesActivity.lead_id == lead.id)),
            "CLARITY": scale(sum(1 for p in present if p) / len(present)),
            "VALUE": None
            if quantity is None
            else (2 if quantity <= 1 else 3 if quantity == 2 else 4 if quantity <= 4 else 5),
            "TIMELINE": months_ahead(lead.expected_purchase_month),
            "FOLLOW_UP": follow,
            "PROBABILITY": status_score.get(lead.status),
        }

    # -- deal

    def _deal_data(self, opp: Opportunity) -> dict[str, int | None]:
        stages = stages_for_brand(self._db, opp.principal_id)
        position = None
        for index, stage in enumerate(stages):
            if stage.id == opp.current_sop_stage_id:
                position = index / max(len(stages) - 1, 1)
        present = [
            opp.machine_model_id,
            opp.contact_id,
            opp.finance_mode,
            opp.expected_close_date,
            opp.estimated_value,
            opp.quantity,
        ]
        last = self._db.scalar(
            select(func.max(SalesActivity.ended_at)).where(
                SalesActivity.is_active,
                or_(
                    SalesActivity.opportunity_id == opp.id,
                    and_(opp.lead_id is not None, SalesActivity.lead_id == opp.lead_id),
                ),
            )
        )
        idle = (now() - last).days if last else None
        recency = 1 if idle is None else 5 if idle <= 7 else 4 if idle <= 14 else 3 if idle <= 30 else 2
        stage_score = scale(position) if position is not None else None
        follow = recency if stage_score is None else half_up((stage_score + recency) / 2)
        loans = {
            s
            for (s,) in self._db.execute(
                select(FinanceApplication.status).where(
                    FinanceApplication.opportunity_id == opp.id, FinanceApplication.status != "Rejected"
                )
            )
        }
        advance = self._db.scalar(
            select(func.count()).select_from(Receipt).where(Receipt.opportunity_id == opp.id, Receipt.status == "Posted")  # type: ignore[attr-defined]
        ) or 0  # fmt: skip
        budget = (
            5 if advance or loans & {"Sanctioned", "Disbursed"} else 3 if "Submitted" in loans else 2 if loans else None
        )
        if opp.probability_pct is not None:
            probability: int | None = half_up(1 + float(opp.probability_pct) / 25)
        else:
            probability = stage_score
        return {
            "INTEREST": self._interest(
                or_(
                    SalesActivity.opportunity_id == opp.id,
                    and_(opp.lead_id is not None, SalesActivity.lead_id == opp.lead_id),
                )
            ),
            "CLARITY": scale(sum(1 for p in present if p) / len(present)),
            "VALUE": value_band(opp.estimated_value),
            "TIMELINE": months_ahead(opp.expected_close_date),
            "BUDGET": budget,
            "FOLLOW_UP": follow,
            "PROBABILITY": probability,
        }

    def _interest(self, condition: Any) -> int | None:
        code = self._db.scalar(
            select(LookupValue.code)
            .join(SalesActivity, SalesActivity.outcome_lookup_id == LookupValue.id)
            .where(condition, SalesActivity.is_active, SalesActivity.ended_at.is_not(None))
            .order_by(SalesActivity.ended_at.desc(), SalesActivity.id.desc())
            .limit(1)
        )
        return OUTCOME_SCORE.get(code) if code else None

    # ------------------------------------------------------------------ salesperson performance

    def performance(self, employee_id: int, month: date | None = None) -> PerformanceItem:
        """The employee's activity-performance rating for the month, worked out now and kept."""
        first = (month or date.today()).replace(day=1)
        row = self._calculate_performance(employee_id, first)
        self._db.commit()
        return self._performance_item(row)

    def _calculate_performance(self, employee_id: int, first: date) -> PerformanceRating:
        lo, hi = month_bounds(first)
        stamp = now()
        cutoff = min(hi, stamp)
        mine = SalesActivity.employee_id == employee_id
        due = list(
            self._db.scalars(
                select(SalesActivity).where(
                    mine, SalesActivity.is_active, SalesActivity.planned_at >= lo, SalesActivity.planned_at < cutoff
                )
            )
        )
        done = [a for a in due if a.ended_at is not None]
        finished = list(
            self._db.scalars(
                select(SalesActivity).where(
                    mine, SalesActivity.is_active, SalesActivity.ended_at >= lo, SalesActivity.ended_at < hi
                )
            )
        )
        visits = [a for a in due if a.activity_type in FIELD_TYPES]
        verified = 0
        for visit in visits:
            check = self._db.scalars(
                select(LocationCheck)
                .where(LocationCheck.sales_activity_id == visit.id, LocationCheck.check_type == "Check in")
                .limit(1)
            ).first()
            if check is not None and check.is_within_geofence is not False and not check.is_mock_location:
                verified += 1
        follow_set = [a for a in finished if a.next_follow_up_at is not None and a.next_follow_up_at < stamp]
        later = aliased(SalesActivity)
        overdue = 0
        for a in follow_set:
            followed = self._db.scalar(
                select(
                    exists().where(
                        later.is_active, later.id > a.id,
                        or_(
                            and_(later.lead_id.is_not(None), later.lead_id == a.lead_id),
                            and_(later.customer_id.is_not(None), later.customer_id == a.customer_id),
                            and_(later.opportunity_id.is_not(None), later.opportunity_id == a.opportunity_id),
                        ),
                    )
                )
            )  # fmt: skip
            overdue += 0 if followed else 1
        on_time = [
            a
            for a in done
            if a.planned_at is not None and a.ended_at is not None and a.ended_at.date() <= a.planned_at.date()
        ]
        shares: dict[str, float | None] = {
            "COMPLETION": len(done) / len(due) if due else None,
            "ON_TIME": len(on_time) / len(done) if done else None,
            "VERIFIED": verified / len(visits) if visits else None,
            "FOLLOW_UP_DISCIPLINE": 1 - overdue / len(follow_set) if follow_set else None,
            "OUTCOMES": sum(1 for a in finished if a.outcome_lookup_id is not None) / len(finished)
            if finished
            else None,
        }
        if len(due) + len(finished) < MIN_TASKS_TO_RATE:
            shares = dict.fromkeys(shares)  # too little work in the month to judge
        criteria = list(
            self._db.scalars(
                select(RatingCriterion)
                .where(RatingCriterion.subject == "Activity", RatingCriterion.is_active)
                .order_by(RatingCriterion.sort_order)
            )
        )
        used = [(c, scale(shares[c.code])) for c in criteria if shares.get(c.code) is not None]
        weight = sum((Decimal(c.weight) for c, _ in used), ZERO)
        score = (
            (sum((Decimal(c.weight) * s for c, s in used), ZERO) / weight).quantize(Decimal("0.01"))
            if used and weight > 0
            else None
        )
        row = self._db.scalar(
            select(PerformanceRating).where(
                PerformanceRating.employee_id == employee_id, PerformanceRating.period_month == first
            )
        )
        old_stars = row.stars if row is not None else None
        created = row is None
        if row is None:
            row = PerformanceRating(employee_id=employee_id, period_month=first)
            self._db.add(row)
        row.score, row.stars = score, half_up(score) if score is not None else None
        row.breakdown = json.dumps({c.code: s for c, s in used})
        row.calculated_at = stamp
        self._db.flush()
        if (created and row.stars is not None) or (not created and old_stars != row.stars):
            self._log(
                "Performance", row.id, employee_id, old_stars, row.stars, score, "Calculated", f"Month {first:%b %Y}"
            )
        return row

    def _performance_item(self, row: PerformanceRating) -> PerformanceItem:
        parts = json.loads(row.breakdown or "{}")
        criteria = list(
            self._db.scalars(
                select(RatingCriterion)
                .where(RatingCriterion.subject == "Activity")
                .order_by(RatingCriterion.sort_order)
            )
        )
        return PerformanceItem(
            employee_id=row.employee_id,
            period_month=f"{row.period_month:%Y-%m}",
            stars=row.stars,
            score=row.score,
            criteria=[
                CriterionScore(
                    criterion_id=c.id, code=c.code, name=c.name, description=c.description, weight=c.weight,
                    data_score=parts.get(c.code), manual_score=None, manual_remarks=None, used_score=parts.get(c.code),
                    used_from="Data" if c.code in parts else "None",
                )
                for c in criteria
            ],
        )  # fmt: skip

    def refresh_all(self) -> int:
        """The nightly pass: every open lead and deal, and this month's performance of everyone who worked."""
        count = 0
        for lead_id in list(
            self._db.scalars(select(Lead.id).where(Lead.is_active, Lead.status.in_(("New", "Contacted", "Qualified"))))
        ):
            self.refresh("Lead", lead_id, reason="Nightly review")
            count += 1
        for opp_id in list(
            self._db.scalars(
                select(Opportunity.id).where(Opportunity.is_active, Opportunity.status.in_(("Open", "On hold")))
            )
        ):
            self.refresh("Opportunity", opp_id, reason="Nightly review")
            count += 1
        first = date.today().replace(day=1)
        lo, hi = month_bounds(first)
        people = set(
            self._db.scalars(
                select(SalesActivity.employee_id).where(
                    SalesActivity.is_active, SalesActivity.planned_at >= lo, SalesActivity.planned_at < hi
                )
            )
        )
        for employee_id in people:
            self._calculate_performance(employee_id, first)
            count += 1
        self._db.commit()
        return count

    # ------------------------------------------------------------------ helpers

    def _detail(self, subject: str, entity: Any, rating: EntityRating) -> RatingDetail:
        criteria = list(
            self._db.scalars(
                select(RatingCriterion)
                .where(RatingCriterion.subject == subject, RatingCriterion.is_active)
                .order_by(RatingCriterion.sort_order)
            )
        )
        data = self._lead_data(entity) if subject == "Lead" else self._deal_data(entity)
        manual = {
            a.rating_criterion_id: a
            for a in self._db.scalars(
                select(RatingAssessment).where(
                    RatingAssessment.subject == subject, RatingAssessment.entity_id == entity.id
                )
            )
        }
        rows = []
        for c in criteria:
            answer = manual.get(c.id)
            data_score = data.get(c.code)
            used = answer.score if answer else data_score
            rows.append(
                CriterionScore(
                    criterion_id=c.id, code=c.code, name=c.name, description=c.description, weight=c.weight,
                    data_score=data_score, manual_score=answer.score if answer else None,
                    manual_remarks=answer.remarks if answer else None, used_score=used,
                    used_from="Manual" if answer else ("Data" if data_score is not None else "None"),
                )
            )  # fmt: skip
        return RatingDetail(
            subject=subject, entity_id=entity.id, stars=rating.stars,  # type: ignore[arg-type]
            source="Manual" if rating.manual_stars is not None else ("Calculated" if rating.stars is not None else "Unrated"),
            calculated_stars=rating.calculated_stars, calculated_score=rating.calculated_score,
            criteria_used=rating.criteria_used, criteria_total=rating.criteria_total, manual_stars=rating.manual_stars,
            manual_reason=rating.manual_reason, manual_at=rating.manual_at, calculated_at=rating.calculated_at,
            criteria=rows, history=self._history(subject, entity.id),
        )  # fmt: skip

    def _history(self, subject: str, entity_id: int) -> list[RatingHistoryItem]:
        who = aliased(AppUser)
        rows = self._db.execute(
            select(RatingHistory, who.username)
            .outerjoin(who, who.id == RatingHistory.changed_by_user_id)
            .where(RatingHistory.subject == subject, RatingHistory.entity_id == entity_id)
            .order_by(RatingHistory.changed_at.desc(), RatingHistory.id.desc())
            .limit(50)
        ).all()
        return [
            RatingHistoryItem(
                source=h.source, old_stars=h.old_stars, new_stars=h.new_stars, new_score=h.new_score, reason=h.reason,
                changed_by=name or ("System" if h.changed_by_user_id is None else None), changed_at=h.changed_at,
            )
            for h, name in rows
        ]  # fmt: skip

    def _log(self, subject: str, entity_id: int, employee_id: int | None, old: int | None, new: int | None,
             score: Decimal | None, source: str, reason: str | None) -> None:  # fmt: skip
        self._db.add(
            RatingHistory(
                subject=subject, entity_id=entity_id, employee_id=employee_id, old_stars=old, new_stars=new, new_score=score,
                source=source, reason=reason, changed_by_user_id=self._actor.id if self._actor and source != "Calculated" else None,
                changed_at=now(),
            )
        )  # fmt: skip

    def _rating_row(self, subject: str, entity_id: int) -> EntityRating | None:
        return self._db.scalar(
            select(EntityRating).where(EntityRating.subject == subject, EntityRating.entity_id == entity_id)
        )

    def _load(self, subject: str, entity_id: int) -> Any:
        model = Lead if subject == "Lead" else Opportunity
        entity = self._db.get(model, entity_id)
        if entity is None:
            raise NotFound(f"No such {subject.lower()}.")
        return entity

    def _visible(self, subject: str, entity_id: int) -> Any:
        if self._actor is None:
            return self._load(subject, entity_id)
        if subject == "Lead":
            entity = self._db.scalar(select(Lead).where(Lead.id == entity_id, *visible_leads(self._actor)))
        else:
            entity = self._db.scalar(
                select(Opportunity).where(Opportunity.id == entity_id, *visible_opportunities(self._actor))
            )
        if entity is None:
            raise NotFound(f"No such {subject.lower()}, or you may not see it.")
        return entity

    def _require_manage(self, message: str) -> None:
        if self._actor is None:
            raise ApiError(message)
        require(self._actor, RATING_MANAGE, message)

    def _flush(self, message: str) -> None:
        try:
            self._db.flush()
            self._db.commit()
        except IntegrityError as error:
            self._db.rollback()
            raise ApiError(message) from error


def refresh_quietly(db: Session, subject: str, entity_id: int | None) -> None:
    """Re-rates a record after something changed. A failure here is logged and never stops the user's action."""
    if entity_id is None:
        return
    try:
        RatingService(db).refresh(subject, entity_id, reason="Record changed")
        db.commit()
    except Exception:
        db.rollback()
        log.warning("Could not rate %s %s", subject, entity_id, exc_info=True)
