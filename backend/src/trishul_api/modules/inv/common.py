"""Shared pieces of the inventory module: permissions, the user's branch / brand limits, lookups.

Who sees what:
  * stock and locations: only locations of the branches the user may work in (CurrentUser.branch_ids);
  * items: common items (no brand) plus the brands the user may see; the brand picked in the header
    narrows that to common items plus that brand.
"""

from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import ColumnElement, case, func, or_, select, true
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser, RequestScope
from trishul_api.common.errors import ApiError, Forbidden, NotFound
from trishul_api.common.numbering import next_document_no
from trishul_api.db.models import (
    Bin,
    Branch,
    Item,
    Location,
    LotBalance,
    NumberSeries,
    StockReservation,
    SystemSetting,
)

ITEM_VIEW = "inv.item.view"
ITEM_MANAGE = "inv.item.manage"
LOCATION_MANAGE = "inv.location.manage"
STOCK_VIEW = "inv.stock.view"
GRN_MANAGE = "inv.grn.manage"
TRANSFER_MANAGE = "inv.transfer.manage"
STOCK_ADJUST = "inv.stock.adjust"
#: Approve or reject waiting adjustments; the holder's own adjustments post at once.
ADJUSTMENT_APPROVE = "inv.adjustment.approve"
RESERVATION_MANAGE = "inv.reservation.manage"
STOCK_ISSUE = "inv.stock.issue"
DEFECTIVE_MANAGE = "inv.defective.manage"

#: Sales users who pick items, dispatch locations and racks (quotations, orders, deliveries, invoices).
SALES_PICKERS = ("sal.quotation.manage", "sal.order.manage", "sal.delivery.manage", "sal.invoice.direct")
#: Any inventory permission: enough to read the masters the inventory screens pick from.
ANY_INVENTORY = (
    ITEM_VIEW, ITEM_MANAGE, LOCATION_MANAGE, STOCK_VIEW, GRN_MANAGE, TRANSFER_MANAGE, STOCK_ADJUST,
    RESERVATION_MANAGE, STOCK_ISSUE, DEFECTIVE_MANAGE, ADJUSTMENT_APPROVE, *SALES_PICKERS,
)  # fmt: skip
#: Who may see what items cost us (standard / last purchase cost, stock value). Others, e.g. service engineers
#: who only look items up, get these fields empty.
COST_VIEWERS = (
    ITEM_MANAGE, STOCK_VIEW, GRN_MANAGE, TRANSFER_MANAGE, STOCK_ADJUST, ADJUSTMENT_APPROVE,
    "pur.po.manage", "pur.invoice.manage", "pur.credit_note.manage",
)  # fmt: skip
#: Screens that work with stock (pick a location, see what is there; deliveries pick a batch).
STOCK_USERS = (STOCK_VIEW, GRN_MANAGE, TRANSFER_MANAGE, STOCK_ADJUST, "sal.delivery.manage", "sal.invoice.direct")

ZERO = Decimal(0)


def now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def today() -> date:
    return date.today()


def visible_branch(actor: CurrentUser) -> ColumnElement[bool]:
    """Condition on core.branch.id (or a column holding it): a branch the user may work in."""
    if actor.branch_ids is None:
        return true()
    return Branch.id.in_(actor.branch_ids)


def visible_location(actor: CurrentUser) -> ColumnElement[bool]:
    """Condition on core.location: in one of the user's branches."""
    if actor.branch_ids is None:
        return true()
    return Location.branch_id.in_(actor.branch_ids)


def visible_item(actor: CurrentUser, scope: RequestScope | None = None) -> ColumnElement[bool]:
    """Condition on core.item: a common item, or a brand the user may see (and the selected brand)."""
    conditions: list[ColumnElement[bool]] = []
    if actor.principal_ids is not None:
        conditions.append(or_(Item.principal_id.is_(None), Item.principal_id.in_(actor.principal_ids)))
    if scope is not None and scope.principal_id is not None:
        conditions.append(or_(Item.principal_id.is_(None), Item.principal_id == scope.principal_id))
    if not conditions:
        return true()
    condition = conditions[0]
    for extra in conditions[1:]:
        condition = condition & extra
    return condition


def check_branch(actor: CurrentUser, branch_id: int | None) -> None:
    if branch_id is not None and not actor.can_use_branch(branch_id):
        raise Forbidden("You do not have access to this branch.")


def stock_location(db: Session, actor: CurrentUser, location_id: int, field: str = "locationId") -> Location:
    """An active stock location in one of the user's branches, or a 400 naming the field."""
    location = db.get(Location, location_id)
    if location is None or not location.is_active:
        raise ApiError("Choose an active location.", errors={field: [f"Unknown or inactive location {location_id}."]})
    if not actor.can_use_branch(location.branch_id):
        raise ApiError(
            "That location is in a branch you do not work in.", errors={field: ["Not one of your branches."]}
        )
    if not location.is_stock_location:
        raise ApiError("That location does not hold stock.", errors={field: ["Not a stock location."]})
    return location


def rack_of(db: Session, location: Location, bin_id: int | None, field: str) -> int | None:
    """The rack id after checking it belongs to the location and is active (None = no rack)."""
    if bin_id is None:
        return None
    rack = db.get(Bin, bin_id)
    if rack is None or not rack.is_active or rack.location_id != location.id:
        raise ApiError(
            f"That rack is not in location {location.code}.",
            errors={field: [f"Rack {bin_id} is not in this location."]},
        )
    return rack.id


def stock_item(db: Session, actor: CurrentUser, item_id: int, field: str = "itemId") -> Item:
    """An active stock item of a brand the user may see."""
    item = db.get(Item, item_id)
    if item is None or not item.is_active:
        raise ApiError("Choose an active item.", errors={field: [f"Unknown or inactive item {item_id}."]})
    if item.principal_id is not None and not actor.can_see_principal(item.principal_id):
        raise ApiError("You do not have access to that item's brand.", errors={field: ["Not one of your brands."]})
    if item.item_type != "Stock":
        raise ApiError(
            f"{item.item_code} is a {item.item_type.lower()} item and is not kept in stock.",
            errors={field: ["Not a stock item."]},
        )
    return item


def company_of_branch(db: Session, branch_id: int) -> int:
    company_id = db.scalar(select(Branch.company_id).where(Branch.id == branch_id))
    if company_id is None:
        raise NotFound("Branch not found.")
    return int(company_id)


def default_company(db: Session, actor: CurrentUser, scope: RequestScope | None) -> int:
    """The company new masters (items, suppliers) belong to: the selected branch's, else the head office's."""
    branch_id = (scope.branch_id if scope else None) or actor.default_branch_id
    if branch_id is not None:
        company_id = db.scalar(select(Branch.company_id).where(Branch.id == branch_id))
        if company_id is not None:
            return int(company_id)
    company_id = db.scalar(
        select(Branch.company_id).order_by(case((Branch.branch_type == "Head office", 0), else_=1), Branch.id).limit(1)
    )
    if company_id is None:
        raise ApiError("No branch is set up yet, so there is no company to add this to.")
    return int(company_id)


def branch_document_no(
    db: Session, *, company_id: int, branch_id: int, document_type: str, part: str, user_id: int
) -> str:
    """The next number of a branch's series (<branch code><part>00001). Migration 0056 set up the series of the
    branches that existed; a branch added later gets its own on its first document. Two first documents at
    once: the unique index lets one insert win and the other uses that series."""
    exists = db.scalar(
        select(NumberSeries.id)
        .where(
            NumberSeries.company_id == company_id,
            NumberSeries.document_type == document_type,
            or_(NumberSeries.branch_id == branch_id, NumberSeries.branch_id.is_(None)),
        )
        .limit(1)
    )
    if exists is None:
        branch = db.get(Branch, branch_id)
        if branch is not None:
            try:
                with db.begin_nested():
                    db.add(
                        NumberSeries(
                            company_id=company_id,
                            branch_id=branch_id,
                            document_type=document_type,
                            prefix=f"{branch.code[:15]}{part}"[:20],
                            next_number=1,
                            padding=4,
                            is_active=True,
                            created_at=now(),
                            created_by_user_id=user_id,
                        )
                    )
            except IntegrityError:
                pass
    return next_document_no(db, company_id=company_id, document_type=document_type, branch_id=branch_id)


def _add_months(day: date, months: int) -> date:
    month = day.month - 1 + months
    year, month = day.year + month // 12, month % 12 + 1
    # 31 Jan + 1 month = 28 / 29 Feb: the day is capped at the month's last day.
    last = (date(year + month // 12, month % 12 + 1, 1) - date(year, month, 1)).days
    return date(year, month, min(day.day, last))


def age_parts(start: date, end: date | None = None) -> tuple[int, int, int]:
    """Calendar age from start (the GRN date) to end (today): whole years, then months, then days."""
    end = end or today()
    if end <= start:
        return 0, 0, 0
    months = (end.year - start.year) * 12 + end.month - start.month
    if _add_months(start, months) > end:
        months -= 1
    days = (end - _add_months(start, months)).days
    return months // 12, months % 12, days


def age_text(start: date, end: date | None = None) -> str:
    """'1 year 2 months 5 days'; '0 days' on the GRN date itself."""
    years, months, days = age_parts(start, end)
    parts = [
        f"{n} {unit}{'' if n == 1 else 's'}" for n, unit in ((years, "year"), (months, "month"), (days, "day")) if n
    ]
    return " ".join(parts) or "0 days"


def stock_held(db: Session, item_id: int) -> tuple[Decimal, Decimal]:
    """(on hand, reserved) of an item across every location, whoever may see them. While either is above zero
    the item can't be deactivated, change type away from Stock, or switch serial tracking."""
    on_hand = db.scalar(select(func.coalesce(func.sum(LotBalance.qty_on_hand), 0)).where(LotBalance.item_id == item_id))
    reserved = db.scalar(
        select(func.coalesce(func.sum(StockReservation.quantity - StockReservation.qty_consumed), 0)).where(
            StockReservation.item_id == item_id, StockReservation.status == "Active"
        )
    )
    return Decimal(on_hand or 0), Decimal(reserved or 0)


def held_text(on_hand: Decimal, reserved: Decimal) -> str:
    """'5 on hand and 2 reserved'."""
    parts = []
    if on_hand > 0:
        parts.append(f"{on_hand.normalize():f} on hand")
    if reserved > 0:
        parts.append(f"{reserved.normalize():f} reserved")
    return " and ".join(parts)


ADJUSTMENT_LIMIT_KEY = "INV_ADJUSTMENT_APPROVAL_LIMIT"
_ADJUSTMENT_LIMIT_TEXT = (
    "A stock adjustment worth no more than this (rupees) posts without approval; 0 = all need approval"
)


def _adjustment_limit_row(db: Session) -> SystemSetting | None:
    return db.scalars(
        select(SystemSetting)
        .where(
            SystemSetting.setting_key == ADJUSTMENT_LIMIT_KEY,
            SystemSetting.company_id.is_(None),
            SystemSetting.is_active,
        )
        .limit(1)
    ).first()


def adjustment_approval_limit(db: Session) -> Decimal:
    """Rupees: an adjustment worth no more than this posts without approval. 0 (the default) = every adjustment
    by a user without inv.adjustment.approve waits for approval."""
    row = _adjustment_limit_row(db)
    try:
        return max(ZERO, Decimal(row.setting_value)) if row is not None and row.setting_value else ZERO
    except ArithmeticError:
        return ZERO


def set_adjustment_approval_limit(db: Session, value: Decimal, user_id: int) -> Decimal:
    row = _adjustment_limit_row(db)
    if row is None:
        row = SystemSetting(
            company_id=None,
            setting_key=ADJUSTMENT_LIMIT_KEY,
            data_type="Number",
            description=_ADJUSTMENT_LIMIT_TEXT,
            created_by_user_id=user_id,
        )
        db.add(row)
    row.setting_value = f"{value.normalize():f}"
    row.updated_by_user_id = user_id
    row.updated_at = now()
    db.commit()
    return value
