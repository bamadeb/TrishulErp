"""Item status: where one item is, what is coming and what is wanted, within the user's branches.

- On hand, value and the oldest GRN date come from the GRN batches (inv.lot_balance / inv.stock_lot).
- On order: approved purchase orders not fully received, at their "deliver to" location.
- In transit: transfers dispatched to a location and not yet received there.
- Demand: approved sales orders not fully delivered, and part requests still open on open service
  calls. Neither names a warehouse location, so demand is per branch.
- Last in / last out: the newest stock movement each way; moves between racks of one location are left out.
"""

from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from trishul_api.auth import CurrentUser, RequestScope
from trishul_api.common.errors import NotFound
from trishul_api.db.models import (
    Branch,
    Customer,
    Item,
    ItemStorageRule,
    Location,
    LotBalance,
    MovementType,
    PurchaseOrder,
    PurchaseOrderLine,
    SalesOrder,
    SalesOrderLine,
    ServiceCall,
    ServicePartRequest,
    StockLot,
    StockMove,
    StockTransfer,
    StockTransferLine,
    Supplier,
    Uom,
)
from trishul_api.modules.inv.common import COST_VIEWERS, ZERO, today, visible_branch, visible_item, visible_location
from trishul_api.modules.inv.item_status_schemas import (
    ItemDemandLine,
    ItemOnOrderLine,
    ItemStatus,
    ItemStatusBranch,
    ItemStatusLocation,
)

#: Purchase orders the supplier is still to deliver against.
OPEN_PO_STATUSES = ("Approved", "Sent", "Part received")
#: Sales orders the customer is still owed goods on (drafts and those awaiting approval are not committed).
OPEN_SO_STATUSES = ("Approved", "Confirmed", "Part delivered", "Part invoiced")
#: Part requests that still want the part: not issued, fitted, returned, rejected or cancelled.
OPEN_PART_REQUEST_STATUSES = (
    "Requested",
    "Under review",
    "Quoted",
    "Customer approved",
    "Approved",
    "Reserved",
    "Ordered",
)
#: Service call statuses after which an open part request is no longer real demand.
FINISHED_CALL_STATUSES = ("Closed", "Completed", "Cancelled")
#: Movements between racks of one location: not stock coming in or going out.
RACK_MOVES = ("BIN_IN", "BIN_OUT")


def _qty(value: Any) -> Decimal:
    return Decimal(value) if value is not None else ZERO


class ItemStatusService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    def status(self, item_id: int, scope: RequestScope) -> ItemStatus:
        item = self._db.execute(
            select(Item.id, Item.item_code, Item.description, Item.reorder_level, Item.reorder_qty, Uom.code)
            .join(Uom, Uom.id == Item.uom_id)
            .where(Item.id == item_id, visible_item(self._actor, scope))
        ).one_or_none()
        if item is None:
            raise NotFound("Item not found.")
        see_cost = self._actor.can(*COST_VIEWERS)
        as_of = today()

        locations = self._locations()
        stock = self._stock(item_id)
        on_order_lines = self._on_order(item_id)
        in_transit = self._in_transit(item_id)
        last_in, last_out = self._last_moves(item_id)
        minimums = self._minimums(item_id)
        demand_lines = self._demand(item_id)

        on_order_by_location: dict[int, Decimal] = defaultdict(Decimal)
        for line in on_order_lines:
            on_order_by_location[line.location_id] += line.quantity
        demand_by_branch: dict[int, Decimal] = defaultdict(Decimal)
        for need in demand_lines:
            demand_by_branch[need.branch_id] += need.quantity

        branches: dict[int, dict[str, Any]] = {}
        for loc in locations:
            branch = branches.setdefault(loc.branch_id, self._branch_entry(loc))
            held = stock.get(loc.location_id)
            oldest: date | None = held["oldest"] if held else None
            branch["locations"].append(
                ItemStatusLocation(
                    location_id=loc.location_id,
                    location_code=loc.location_code,
                    location_name=loc.location_name,
                    qty_on_hand=_qty(held["qty"]) if held else ZERO,
                    value=(_qty(held["value"]) if held else ZERO) if see_cost else None,
                    min_qty=minimums.get(loc.location_id),
                    on_order=on_order_by_location.get(loc.location_id, ZERO),
                    in_transit=in_transit.get(loc.location_id, ZERO),
                    oldest_grn_date=oldest,
                    oldest_age_days=(as_of - oldest).days if oldest else None,
                    last_in_at=last_in.get(loc.location_id),
                    last_out_at=last_out.get(loc.location_id),
                )
            )
        # A branch with demand but no stock location of its own still gets a row, so its need is seen.
        missing = set(demand_by_branch) - set(branches)
        if missing:
            for row in self._branch_rows(missing):
                branches[row.branch_id] = self._branch_entry(row)

        branch_rows: list[ItemStatusBranch] = []
        for entry in sorted(branches.values(), key=lambda b: (b["branch_type"] != "Warehouse", b["branch_name"])):
            held_here = sum((loc.qty_on_hand for loc in entry["locations"]), ZERO)
            demand = demand_by_branch.get(entry["branch_id"], ZERO)
            branch_rows.append(
                ItemStatusBranch(
                    **{k: v for k, v in entry.items() if k != "locations"},
                    qty_on_hand=held_here,
                    value=sum((loc.value or ZERO for loc in entry["locations"]), ZERO) if see_cost else None,
                    on_order=sum((loc.on_order for loc in entry["locations"]), ZERO),
                    in_transit=sum((loc.in_transit for loc in entry["locations"]), ZERO),
                    demand=demand,
                    available=held_here - demand,
                    locations=entry["locations"],
                )
            )

        first_received = self._first_received(item_id)
        on_hand = sum((b.qty_on_hand for b in branch_rows), ZERO)
        demand_total = sum((b.demand for b in branch_rows), ZERO)
        return ItemStatus(
            item_id=item.id,
            item_code=item.item_code,
            description=item.description,
            uom_code=item.code,
            reorder_level=item.reorder_level,
            reorder_qty=item.reorder_qty,
            first_received_date=first_received,
            total_age_days=(as_of - first_received).days if first_received else None,
            qty_on_hand=on_hand,
            value=sum((b.value or ZERO for b in branch_rows), ZERO) if see_cost else None,
            on_order=sum((b.on_order for b in branch_rows), ZERO),
            in_transit=sum((b.in_transit for b in branch_rows), ZERO),
            demand=demand_total,
            available=on_hand - demand_total,
            below_reorder=item.reorder_level is not None and on_hand <= item.reorder_level,
            branches=branch_rows,
            demand_lines=demand_lines,
            on_order_lines=on_order_lines,
        )

    # ------------------------------------------------------------------ pieces

    @staticmethod
    def _branch_entry(row: Any) -> dict[str, Any]:
        return {
            "branch_id": row.branch_id,
            "branch_code": row.branch_code,
            "branch_name": row.branch_name,
            "branch_type": row.branch_type,
            "supplied_from": row.supplied_from,
            "locations": [],
        }

    def _branch_columns(self) -> tuple[Any, ...]:
        warehouse = aliased(Branch)
        return (
            warehouse,
            (
                Branch.id.label("branch_id"),
                Branch.code.label("branch_code"),
                Branch.name.label("branch_name"),
                Branch.branch_type,
                warehouse.name.label("supplied_from"),
            ),
        )

    def _locations(self) -> list[Any]:
        """Every active stock location the user may see, with its branch."""
        warehouse, columns = self._branch_columns()
        return list(
            self._db.execute(
                select(
                    *columns,
                    Location.id.label("location_id"),
                    Location.code.label("location_code"),
                    Location.name.label("location_name"),
                )
                .join(Branch, Branch.id == Location.branch_id)
                .outerjoin(warehouse, warehouse.id == Branch.parent_warehouse_id)
                .where(Location.is_active, Location.is_stock_location, visible_location(self._actor))
                .order_by(Branch.name, Location.code)
            )
        )

    def _branch_rows(self, branch_ids: set[int]) -> list[Any]:
        warehouse, columns = self._branch_columns()
        return list(
            self._db.execute(
                select(*columns)
                .outerjoin(warehouse, warehouse.id == Branch.parent_warehouse_id)
                .where(Branch.id.in_(branch_ids))
            )
        )

    def _stock(self, item_id: int) -> dict[int, dict[str, Any]]:
        rows = self._db.execute(
            select(
                LotBalance.location_id,
                func.sum(LotBalance.qty_on_hand).label("qty"),
                func.sum(LotBalance.qty_on_hand * StockLot.unit_cost).label("value"),
                func.min(StockLot.grn_date).label("oldest"),
            )
            .join(StockLot, StockLot.id == LotBalance.stock_lot_id)
            .join(Location, Location.id == LotBalance.location_id)
            .where(LotBalance.item_id == item_id, LotBalance.qty_on_hand > 0, visible_location(self._actor))
            .group_by(LotBalance.location_id)
        )
        return {r.location_id: {"qty": r.qty, "value": r.value, "oldest": r.oldest} for r in rows}

    def _first_received(self, item_id: int) -> date | None:
        result: date | None = self._db.scalar(
            select(func.min(StockLot.grn_date))
            .join(Location, Location.id == StockLot.received_location_id)
            .where(StockLot.item_id == item_id, StockLot.is_active, visible_location(self._actor))
        )
        return result

    def _on_order(self, item_id: int) -> list[ItemOnOrderLine]:
        outstanding = PurchaseOrderLine.quantity - PurchaseOrderLine.qty_received
        rows = self._db.execute(
            select(
                PurchaseOrder.id,
                PurchaseOrder.po_no,
                PurchaseOrder.po_date,
                PurchaseOrder.expected_date,
                PurchaseOrder.status,
                Supplier.name.label("supplier_name"),
                Location.id.label("location_id"),
                Location.name.label("location_name"),
                func.sum(outstanding).label("quantity"),
            )
            .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderLine.purchase_order_id)
            .join(Supplier, Supplier.id == PurchaseOrder.supplier_id)
            .join(Location, Location.id == PurchaseOrder.delivery_location_id)
            .where(
                PurchaseOrderLine.item_id == item_id,
                PurchaseOrderLine.is_active,
                PurchaseOrder.is_active,
                PurchaseOrder.status.in_(OPEN_PO_STATUSES),
                outstanding > 0,
                visible_location(self._actor),
            )
            .group_by(
                PurchaseOrder.id,
                PurchaseOrder.po_no,
                PurchaseOrder.po_date,
                PurchaseOrder.expected_date,
                PurchaseOrder.status,
                Supplier.name,
                Location.id,
                Location.name,
            )
            .order_by(PurchaseOrder.expected_date, PurchaseOrder.po_date, PurchaseOrder.id)
        )
        return [
            ItemOnOrderLine(
                purchase_order_id=r.id,
                po_no=r.po_no,
                po_date=r.po_date,
                expected_date=r.expected_date,
                supplier_name=r.supplier_name,
                location_id=r.location_id,
                location_name=r.location_name,
                status=r.status,
                quantity=_qty(r.quantity),
            )
            for r in rows
        ]

    def _in_transit(self, item_id: int) -> dict[int, Decimal]:
        rows = self._db.execute(
            select(StockTransfer.to_location_id, func.sum(StockTransferLine.qty_sent))
            .join(StockTransfer, StockTransfer.id == StockTransferLine.stock_transfer_id)
            .join(Location, Location.id == StockTransfer.to_location_id)
            .where(
                StockTransferLine.item_id == item_id,
                StockTransferLine.is_active,
                StockTransfer.is_active,
                StockTransfer.status == "Dispatched",
                visible_location(self._actor),
            )
            .group_by(StockTransfer.to_location_id)
        )
        return {location_id: _qty(qty) for location_id, qty in rows}

    def _last_moves(self, item_id: int) -> tuple[dict[int, datetime], dict[int, datetime]]:
        rows = self._db.execute(
            select(StockMove.location_id, MovementType.direction, func.max(StockMove.move_at))
            .join(MovementType, MovementType.id == StockMove.movement_type_id)
            .join(Location, Location.id == StockMove.location_id)
            .where(
                StockMove.item_id == item_id,
                MovementType.code.not_in(RACK_MOVES),
                visible_location(self._actor),
            )
            .group_by(StockMove.location_id, MovementType.direction)
        )
        last_in: dict[int, datetime] = {}
        last_out: dict[int, datetime] = {}
        for location_id, direction, when in rows:
            (last_in if direction == "In" else last_out)[location_id] = when
        return last_in, last_out

    def _minimums(self, item_id: int) -> dict[int, Decimal]:
        rows = self._db.execute(
            select(ItemStorageRule.location_id, ItemStorageRule.min_qty).where(
                ItemStorageRule.item_id == item_id, ItemStorageRule.is_active, ItemStorageRule.min_qty.is_not(None)
            )
        )
        return {location_id: Decimal(min_qty) for location_id, min_qty in rows if min_qty is not None}

    def _demand(self, item_id: int) -> list[ItemDemandLine]:
        undelivered = SalesOrderLine.quantity - SalesOrderLine.qty_delivered
        orders = self._db.execute(
            select(
                SalesOrder.id,
                SalesOrder.order_no,
                SalesOrder.order_date,
                SalesOrder.status,
                Branch.id.label("branch_id"),
                Branch.name.label("branch_name"),
                Customer.name.label("customer_name"),
                func.sum(undelivered).label("quantity"),
            )
            .join(SalesOrder, SalesOrder.id == SalesOrderLine.sales_order_id)
            .join(Branch, Branch.id == SalesOrder.branch_id)
            .outerjoin(Customer, Customer.id == SalesOrder.customer_id)
            .where(
                SalesOrderLine.item_id == item_id,
                SalesOrderLine.is_active,
                SalesOrder.is_active,
                SalesOrder.status.in_(OPEN_SO_STATUSES),
                undelivered > 0,
                visible_branch(self._actor),
            )
            .group_by(
                SalesOrder.id,
                SalesOrder.order_no,
                SalesOrder.order_date,
                SalesOrder.status,
                Branch.id,
                Branch.name,
                Customer.name,
            )
        )
        lines = [
            ItemDemandLine(
                source="Sales order",
                document_id=r.id,
                document_no=r.order_no,
                document_date=r.order_date,
                branch_id=r.branch_id,
                branch_name=r.branch_name,
                customer_name=r.customer_name,
                status=r.status,
                quantity=_qty(r.quantity),
            )
            for r in orders
        ]
        requests = self._db.execute(
            select(
                ServiceCall.id,
                ServiceCall.call_no,
                ServiceCall.received_at,
                ServicePartRequest.status,
                Branch.id.label("branch_id"),
                Branch.name.label("branch_name"),
                Customer.name.label("customer_name"),
                func.sum(ServicePartRequest.quantity).label("quantity"),
            )
            .join(ServiceCall, ServiceCall.id == ServicePartRequest.service_call_id)
            .join(Branch, Branch.id == ServiceCall.branch_id)
            .outerjoin(Customer, Customer.id == ServiceCall.customer_id)
            .where(
                ServicePartRequest.item_id == item_id,
                ServicePartRequest.is_active,
                ServicePartRequest.status.in_(OPEN_PART_REQUEST_STATUSES),
                ServiceCall.is_active,
                ServiceCall.current_status.not_in(FINISHED_CALL_STATUSES),
                visible_branch(self._actor),
            )
            .group_by(
                ServiceCall.id,
                ServiceCall.call_no,
                ServiceCall.received_at,
                ServicePartRequest.status,
                Branch.id,
                Branch.name,
                Customer.name,
            )
        )
        lines += [
            ItemDemandLine(
                source="Part request",
                document_id=r.id,
                document_no=r.call_no,
                document_date=r.received_at.date() if isinstance(r.received_at, datetime) else r.received_at,
                branch_id=r.branch_id,
                branch_name=r.branch_name,
                customer_name=r.customer_name,
                status=r.status,
                quantity=_qty(r.quantity),
            )
            for r in requests
        ]
        return sorted(lines, key=lambda line: (line.document_date, line.document_no))
