"""Stock planning.

Movement classes (FSN): an item is Fast, Slow or Non-moving by how many sales and issues took it out of stock in
the last 12 months (documents, not quantity; cancelled ones do not count). The thresholds are on
inv.movement_class.min_issues_per_year (F 12, S 1, N 0 to start). Recalculating stores the class on
core.item.movement_class_id.

Reorder: an active stock item with a reorder level is due when what is available (on hand less reserved) plus
what is on order from suppliers is at or below the level. The suggestion is the reorder quantity, or enough to
get back to the level if that is more. Due items can be put on a draft purchase order in one step.
"""

from datetime import timedelta
from decimal import ROUND_CEILING, Decimal
from typing import Any

from sqlalchemy import Select, case, exists, func, or_, select, true, update
from sqlalchemy.orm import Session, aliased

from trishul_api.auth import CurrentUser
from trishul_api.common.concurrency import check_row_version
from trishul_api.common.errors import ApiError, NotFound
from trishul_api.common.paging import order_by_sort, paginate
from trishul_api.common.schemas import Page
from trishul_api.db.models import (
    Item,
    ItemCategory,
    Location,
    LotBalance,
    MovementClass,
    MovementType,
    PurchaseOrder,
    PurchaseOrderLine,
    StockLot,
    StockMove,
    StockReservation,
    Supplier,
    Uom,
)
from trishul_api.modules.inv import reservations
from trishul_api.modules.inv.common import ZERO, now, visible_item, visible_location
from trishul_api.modules.inv.planning_schemas import (
    ClassificationCreate,
    ClassificationResult,
    MovementAnalysisQuery,
    MovementAnalysisRow,
    MovementClassOut,
    MovementClassUpdate,
    ReorderOrderCreate,
    ReorderOrderOut,
    ReorderQuery,
    ReorderRow,
)

#: Stock leaving to a customer, engineer or internal use: what "moving" means.
OUT_MOVEMENTS = ("SALE", "ISSUE_SERVICE", "ISSUE_INTERNAL")
#: Purchase orders whose undelivered quantity is still coming.
OPEN_PO = ("Draft", "Pending approval", "Approved", "Sent", "Part received")
_CHUNK = 1000


def out_documents(since: Any) -> Any:
    """Per item: sales and issues since the date (one per document, cancelled ones left out), their quantity and
    the last one."""
    cancel = aliased(StockMove)
    docs = (
        select(
            StockMove.item_id,
            StockMove.source_document_type,
            StockMove.source_document_id,
            func.sum(-StockMove.quantity).label("qty"),
            func.max(StockMove.move_at).label("last_at"),
        )
        .join(MovementType, MovementType.id == StockMove.movement_type_id)
        .where(
            MovementType.code.in_(OUT_MOVEMENTS),
            StockMove.move_at >= since,
            ~exists().where(
                cancel.source_document_type == StockMove.source_document_type + "_CANCEL",
                cancel.source_document_id == StockMove.source_document_id,
            ),
        )
        .group_by(StockMove.item_id, StockMove.source_document_type, StockMove.source_document_id)
        .subquery()
    )
    return (
        select(
            docs.c.item_id,
            func.count().label("issues"),
            func.sum(docs.c.qty).label("qty"),
            func.max(docs.c.last_at).label("last_at"),
        )
        .group_by(docs.c.item_id)
        .subquery()
    )


def reorder_statement(
    *,
    location_filter: Any = None,
    po_filter: Any = None,
    item_filter: Any = None,
    at: Any = None,
) -> Select[Any]:
    """Items at or below their reorder level, with the quantities that make them due."""
    at = at or now()
    location_filter = location_filter if location_filter is not None else true()
    stock = (
        select(LotBalance.item_id, func.sum(LotBalance.qty_on_hand).label("qty"))
        .join(Location, Location.id == LotBalance.location_id)
        .where(LotBalance.qty_on_hand > 0, location_filter)
        .group_by(LotBalance.item_id)
        .subquery()
    )
    held = (
        select(StockReservation.item_id, func.sum(reservations.remaining()).label("qty"))
        .join(Location, Location.id == StockReservation.location_id)
        .where(reservations.holding(at), location_filter)
        .group_by(StockReservation.item_id)
        .subquery()
    )
    ordered = (
        select(
            PurchaseOrderLine.item_id,
            func.sum(
                case(
                    (
                        PurchaseOrderLine.quantity > PurchaseOrderLine.qty_received,
                        PurchaseOrderLine.quantity - PurchaseOrderLine.qty_received,
                    ),
                    else_=0,
                )
            ).label("qty"),
        )
        .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderLine.purchase_order_id)
        .where(PurchaseOrder.status.in_(OPEN_PO), po_filter if po_filter is not None else true())
        .group_by(PurchaseOrderLine.item_id)
        .subquery()
    )
    on_hand = func.coalesce(stock.c.qty, 0)
    reserved = func.coalesce(held.c.qty, 0)
    on_order = func.coalesce(ordered.c.qty, 0)
    available = on_hand - reserved
    shortfall = Item.reorder_level - available - on_order
    suggested = case(
        (func.coalesce(Item.reorder_qty, 0) > shortfall, func.coalesce(Item.reorder_qty, 0)), else_=shortfall
    )
    last_lot = aliased(StockLot)
    last_supplier = (
        select(last_lot.supplier_id)
        .where(last_lot.item_id == Item.id, last_lot.supplier_id.is_not(None))
        .order_by(last_lot.grn_date.desc(), last_lot.id.desc())
        .limit(1)
        .correlate(Item)
        .scalar_subquery()
    )
    return (
        select(
            Item.id.label("item_id"),
            Item.item_code,
            Item.description.label("item_description"),
            Uom.code.label("uom_code"),
            Item.principal_id,
            Item.reorder_level,
            Item.reorder_qty,
            Item.lead_time_days,
            on_hand.label("qty_on_hand"),
            reserved.label("qty_reserved"),
            available.label("qty_available"),
            on_order.label("qty_on_order"),
            suggested.label("suggested_qty"),
            last_supplier.label("last_supplier_id"),
            select(Supplier.name).where(Supplier.id == last_supplier).scalar_subquery().label("last_supplier_name"),
            Item.last_purchase_cost.label("last_cost"),
        )
        .join(Uom, Uom.id == Item.uom_id)
        .outerjoin(stock, stock.c.item_id == Item.id)
        .outerjoin(held, held.c.item_id == Item.id)
        .outerjoin(ordered, ordered.c.item_id == Item.id)
        .where(
            Item.is_active,
            Item.item_type == "Stock",
            Item.reorder_level.is_not(None),
            Item.reorder_level > 0,
            available + on_order <= Item.reorder_level,
            item_filter if item_filter is not None else true(),
        )
    )


class PlanningService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    # ================================================================ movement classes

    def classes(self) -> list[MovementClassOut]:
        counts = (
            select(Item.movement_class_id, func.count().label("n"))
            .where(Item.is_active, Item.item_type == "Stock")
            .group_by(Item.movement_class_id)
            .subquery()
        )
        rows = self._db.execute(
            select(
                MovementClass.id,
                MovementClass.code,
                MovementClass.name,
                MovementClass.criteria,
                MovementClass.min_issues_per_year,
                func.coalesce(counts.c.n, 0).label("item_count"),
                MovementClass.row_version,
            )
            .outerjoin(counts, counts.c.movement_class_id == MovementClass.id)
            .where(MovementClass.is_active)
            .order_by(MovementClass.min_issues_per_year.desc())
        ).mappings()
        return [MovementClassOut.model_validate(r) for r in rows]

    def update_class(self, class_id: int, expected: bytes, data: MovementClassUpdate) -> MovementClassOut:
        row = self._db.get(MovementClass, class_id)
        if row is None:
            raise NotFound("Movement class not found.")
        check_row_version(row.row_version, expected)
        others = {
            c.code: c.min_issues_per_year or 0
            for c in self._db.scalars(
                select(MovementClass).where(MovementClass.id != class_id, MovementClass.is_active)
            )
        }
        if row.code == "N" and data.min_issues_per_year != 0:
            raise ApiError("Non-moving is always 0 issues.", errors={"minIssuesPerYear": ["Must be 0."]})
        if row.code == "F" and data.min_issues_per_year <= others.get("S", 0):
            raise ApiError("Fast moving needs more issues than slow moving.", errors={"minIssuesPerYear": ["Too low."]})
        if row.code == "S" and not 0 < data.min_issues_per_year < others.get("F", 10**9):
            raise ApiError(
                "Slow moving needs at least 1 issue, and fewer than fast moving.",
                errors={"minIssuesPerYear": ["Out of range."]},
            )
        row.min_issues_per_year = data.min_issues_per_year
        if data.criteria is not None:
            row.criteria = data.criteria
        row.updated_at = now()
        row.updated_by_user_id = self._actor.id
        self._db.commit()
        return next(c for c in self.classes() if c.id == class_id)

    def classify(self, data: ClassificationCreate) -> ClassificationResult:
        at = now()
        classes = sorted(
            self._db.scalars(select(MovementClass).where(MovementClass.is_active)),
            key=lambda c: c.min_issues_per_year or 0,
            reverse=True,
        )
        if not classes:
            raise ApiError("No movement classes are set up.")
        out = out_documents(at - timedelta(days=data.lookback_days))
        rows = self._db.execute(
            select(Item.id, func.coalesce(out.c.issues, 0))
            .outerjoin(out, out.c.item_id == Item.id)
            .where(Item.is_active, Item.item_type == "Stock")
        ).all()
        chosen: dict[int, list[int]] = {c.id: [] for c in classes}
        for item_id, issues in rows:
            klass = next((c for c in classes if issues >= (c.min_issues_per_year or 0)), classes[-1])
            chosen[klass.id].append(item_id)
        for class_id, ids in chosen.items():
            for start in range(0, len(ids), _CHUNK):
                self._db.execute(
                    update(Item)
                    .where(Item.id.in_(ids[start : start + _CHUNK]))
                    .values(movement_class_id=class_id)
                    .execution_options(synchronize_session=False)
                )
        self._db.commit()
        return ClassificationResult(
            classified_at=at,
            items=len(rows),
            by_class={c.code: len(chosen[c.id]) for c in classes},
        )

    def movement(self, query: MovementAnalysisQuery) -> Page[MovementAnalysisRow]:
        at = now()
        out = out_documents(at - timedelta(days=365))
        stock = (
            select(
                LotBalance.item_id,
                func.sum(LotBalance.qty_on_hand).label("qty"),
                func.sum(LotBalance.qty_on_hand * StockLot.unit_cost).label("value"),
            )
            .join(StockLot, StockLot.id == LotBalance.stock_lot_id)
            .join(Location, Location.id == LotBalance.location_id)
            .where(LotBalance.qty_on_hand > 0, visible_location(self._actor))
            .group_by(LotBalance.item_id)
            .subquery()
        )
        statement = (
            select(
                Item.id.label("item_id"),
                Item.item_code,
                Item.description.label("item_description"),
                ItemCategory.name.label("category_name"),
                Uom.code.label("uom_code"),
                MovementClass.code.label("class_code"),
                MovementClass.name.label("class_name"),
                func.coalesce(out.c.issues, 0).label("issue_count"),
                func.coalesce(out.c.qty, 0).label("qty_out"),
                out.c.last_at.label("last_out_at"),
                func.coalesce(stock.c.qty, 0).label("qty_on_hand"),
                func.coalesce(stock.c.value, 0).label("stock_value"),
            )
            .join(Uom, Uom.id == Item.uom_id)
            .outerjoin(ItemCategory, ItemCategory.id == Item.category_id)
            .outerjoin(MovementClass, MovementClass.id == Item.movement_class_id)
            .outerjoin(out, out.c.item_id == Item.id)
            .outerjoin(stock, stock.c.item_id == Item.id)
            .where(Item.is_active, Item.item_type == "Stock", visible_item(self._actor))
        )
        if query.class_code:
            statement = statement.where(MovementClass.code == query.class_code)
        if query.category_id is not None:
            statement = statement.where(
                or_(Item.category_id == query.category_id, ItemCategory.parent_category_id == query.category_id)
            )
        if query.search:
            term = query.search.strip()
            statement = statement.where(
                or_(Item.item_code.contains(term, autoescape=True), Item.description.contains(term, autoescape=True))
            )
        statement = order_by_sort(
            statement,
            query.sort,
            {
                "itemCode": Item.item_code,
                "issueCount": func.coalesce(out.c.issues, 0),
                "stockValue": func.coalesce(stock.c.value, 0),
                "lastOutAt": out.c.last_at,
            },
            default="-stockValue",
            tiebreaker=Item.id,
        )
        return paginate(self._db, statement, query, MovementAnalysisRow)

    # ================================================================ reorder

    def reorder(self, query: ReorderQuery) -> Page[ReorderRow]:
        location_filter = visible_location(self._actor)
        po_filter = true() if self._actor.branch_ids is None else PurchaseOrder.branch_id.in_(self._actor.branch_ids)
        if query.branch_id is not None:
            location_filter = location_filter & (Location.branch_id == query.branch_id)
            po_filter = po_filter & (PurchaseOrder.branch_id == query.branch_id)
        item_filter = visible_item(self._actor)
        if query.category_id is not None:
            item_filter = item_filter & or_(
                Item.category_id == query.category_id,
                Item.category_id.in_(
                    select(ItemCategory.id).where(ItemCategory.parent_category_id == query.category_id)
                ),
            )
        if query.search:
            term = query.search.strip()
            item_filter = item_filter & or_(
                Item.item_code.contains(term, autoescape=True), Item.description.contains(term, autoescape=True)
            )
        statement = reorder_statement(location_filter=location_filter, po_filter=po_filter, item_filter=item_filter)
        statement = order_by_sort(
            statement, query.sort, {"itemCode": Item.item_code}, default="itemCode", tiebreaker=Item.id
        )
        page = paginate(self._db, statement, query, ReorderRow)
        for row in page.items:
            row.suggested_qty = row.suggested_qty.to_integral_value(ROUND_CEILING) if row.suggested_qty > 0 else ZERO
        return page

    def order(self, data: ReorderOrderCreate) -> ReorderOrderOut:
        # Imported here: purchases depends on inventory, not the other way round at import time.
        from trishul_api.modules.pur.po_schemas import PoCreate, PoLineIn
        from trishul_api.modules.pur.po_service import PurchaseOrderService

        lines = []
        for index, line in enumerate(data.lines):
            item = self._db.get(Item, line.item_id)
            if item is None or not item.is_active:
                raise ApiError("Choose an active item.", errors={f"lines[{index}].itemId": ["Unknown or inactive."]})
            price = line.unit_price
            if price is None:
                price = item.last_purchase_cost or item.standard_cost or ZERO
            lines.append(PoLineIn(item_id=item.id, quantity=line.quantity, unit_price=Decimal(price)))
        po = PurchaseOrderService(self._db, self._actor).create(
            PoCreate(
                supplier_id=data.supplier_id,
                delivery_location_id=data.delivery_location_id,
                expected_date=data.expected_date,
                remarks=data.remarks or "Raised from the reorder list",
                lines=lines,
            )
        )
        return ReorderOrderOut(purchase_order_id=po.id, po_no=po.po_no, line_count=len(lines))
