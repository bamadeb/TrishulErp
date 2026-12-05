"""Deal documents (site photos, KYC, quotations received...) use the shared document service, entityType
'pre.opportunity'. Whoever may see the deal may see its documents; whoever may manage deals may add or remove them
while the deal is open."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.db.models import Customer, Opportunity, SalesActivity
from trishul_api.modules.core.documents.registry import DocumentTarget, register_target
from trishul_api.modules.presales.common import ACTIVITY_MANAGE, OPP_MANAGE, visible_activities, visible_opportunities

ENTITY_TYPE = "pre.opportunity"


def _visible(db: Session, user: CurrentUser, opportunity_id: int) -> Opportunity | None:
    return db.scalar(select(Opportunity).where(Opportunity.id == opportunity_id, *visible_opportunities(user)))


def _can_view(db: Session, user: CurrentUser, opportunity_id: int) -> bool:
    return _visible(db, user, opportunity_id) is not None


def _can_edit(db: Session, user: CurrentUser, opportunity_id: int) -> bool:
    opp = _visible(db, user, opportunity_id)
    return opp is not None and user.can(OPP_MANAGE) and opp.status in ("Open", "On hold")


def _exists(db: Session, _user: CurrentUser, opportunity_id: int) -> bool:
    opp = db.get(Opportunity, opportunity_id)
    return opp is not None and opp.is_active


def _labels(db: Session, ids: list[int]) -> dict[int, str]:
    rows = db.execute(
        select(Opportunity.id, Opportunity.opportunity_no, Customer.name)
        .join(Customer, Customer.id == Opportunity.customer_id)
        .where(Opportunity.id.in_(ids))
    )
    return {r.id: f"Deal {r.opportunity_no} · {r.name}" for r in rows}


register_target(
    DocumentTarget(
        entity_type=ENTITY_TYPE,
        label="Sales deal",
        can_view=_can_view,
        can_edit=_can_edit,
        exists=_exists,
        describe=_labels,
        max_documents=30,
    )
)


ACTIVITY_ENTITY = "pre.sales_activity"


def _activity(db: Session, user: CurrentUser, activity_id: int) -> SalesActivity | None:
    return db.scalar(select(SalesActivity).where(SalesActivity.id == activity_id, *visible_activities(user)))


def _activity_can_view(db: Session, user: CurrentUser, activity_id: int) -> bool:
    return _activity(db, user, activity_id) is not None


def _activity_can_edit(db: Session, user: CurrentUser, activity_id: int) -> bool:
    activity = _activity(db, user, activity_id)
    return activity is not None and user.can(ACTIVITY_MANAGE) and activity.ended_at is None


def _activity_exists(db: Session, _user: CurrentUser, activity_id: int) -> bool:
    activity = db.get(SalesActivity, activity_id)
    return activity is not None and activity.is_active


def _activity_labels(db: Session, ids: list[int]) -> dict[int, str]:
    rows = db.execute(
        select(SalesActivity.id, SalesActivity.activity_type, SalesActivity.title).where(SalesActivity.id.in_(ids))
    )
    return {r.id: f"Task {r.id} · {r.title or r.activity_type}" for r in rows}


register_target(
    DocumentTarget(
        entity_type=ACTIVITY_ENTITY,
        label="Sales task",
        can_view=_activity_can_view,
        can_edit=_activity_can_edit,
        exists=_activity_exists,
        describe=_activity_labels,
        max_documents=10,
    )
)
