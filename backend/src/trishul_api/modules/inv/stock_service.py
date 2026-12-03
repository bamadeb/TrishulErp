"""Stock on hand, inventory ageing and stock movements, read from the GRN batches.

Age is today minus the batch's GRN date: a transfer moves the batch, it never re-dates it. The ageing
buckets are counted with date comparisons (grn_date >= today - 30, ...), so the same SQL works on
SQL Server and in the SQLite tests. Values use each batch's actual GRN cost.
"""

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import ColumnElement, Select, and_, case, func, literal, or_, select, true
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser, RequestScope
from trishul_api.common.errors import NotFound
from trishul_api.common.paging import order_by_sort
from trishul_api.common.schemas import Page
from trishul_api.db.models import (
    AppUser,
    Bin,
    Branch,
    Item,
    ItemCategory,
    Location,
    LotBalance,
    MovementType,
    StockLot,
    StockMove,
    Supplier,
    Uom,
)
from trishul_api.modules.inv.common import ZERO, today, visible_item, visible_location
from trishul_api.modules.inv.stock_schemas import (
    AGEING_BUCKETS,
    AgeingCell,
    AgeingQuery,
    AgeingReport,
    AgeingRow,
    MovementQuery,
    MovementRow,
    MovementTypeOut,
    RackHistoryOut,
    StockFilter,
    StockQuery,
    StockRow,
    StockSummaryQuery,
    StockSummaryReport,
    StockSummaryRow,
    SummaryAmounts,
)

_NO_RACK = "No rack"
#: Movements between locations and racks: in the summary they are neither received nor issued.
_RELOCATIONS = ("TRANSFER_IN", "TRANSFER_OUT", "TRANSFER_RETURN", "BIN_IN", "BIN_OUT")


def bucket_of(age_days: int) -> str:
    for label, low, high in AGEING_BUCKETS:
        if age_days >= low and (high is None or age_days <= high):
            return label
    return AGEING_BUCKETS[0][0]  # a GRN dated in the future counts as new stock


def _bucket_condition(as_of: date, low: int, high: int | None) -> ColumnElement[bool]:
    """Batches aged low..high days on as_of (inclusive), compared on the GRN date.
    The first bucket has no lower limit, so a GRN dated after as_of still lands in it."""
    conditions: list[ColumnElement[bool]] = []
    if low > 0:
        conditions.append(StockLot.grn_date <= as_of - timedelta(days=low))
    if high is not None:
        conditions.append(StockLot.grn_date >= as_of - timedelta(days=high))
    return and_(*conditions)


class StockService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    # ------------------------------------------------------------------ stock by batch

    def _base(self, scope: RequestScope, filters: StockFilter) -> Select[*tuple[Any, ...]]:
        """Batch balances with stock, joined to everything the screens show, within the user's limits."""
        statement = (
            select(LotBalance)
            .join(StockLot, StockLot.id == LotBalance.stock_lot_id)
            .join(Item, Item.id == LotBalance.item_id)
            .join(Uom, Uom.id == Item.uom_id)
            .join(Location, Location.id == LotBalance.location_id)
            .join(Branch, Branch.id == Location.branch_id)
            .outerjoin(Bin, Bin.id == LotBalance.bin_id)
            .outerjoin(Supplier, Supplier.id == StockLot.supplier_id)
            .where(LotBalance.qty_on_hand > 0, visible_location(self._actor), visible_item(self._actor, scope))
        )
        if filters.item_id is not None:
            statement = statement.where(LotBalance.item_id == filters.item_id)
        if filters.category_id is not None:
            statement = statement.where(Item.category_id.in_(self._category_and_children(filters.category_id)))
        if filters.branch_id is not None:
            statement = statement.where(Location.branch_id == filters.branch_id)
        if filters.location_id is not None:
            statement = statement.where(LotBalance.location_id == filters.location_id)
        if filters.bin_id is not None:
            statement = statement.where(LotBalance.bin_id == filters.bin_id)
        if filters.search:
            term = filters.search.strip()
            statement = statement.where(
                or_(
                    Item.item_code.contains(term, autoescape=True),
                    Item.description.contains(term, autoescape=True),
                    StockLot.grn_no.contains(term, autoescape=True),
                    StockLot.lot_no.contains(term, autoescape=True),
                    StockLot.batch_no.contains(term, autoescape=True),
                )
            )
        return statement

    def stock(self, scope: RequestScope, query: StockQuery) -> Page[StockRow]:
        statement: Select[*tuple[Any, ...]] = self._base(scope, query).with_only_columns(
            LotBalance.id.label("lot_balance_id"),
            StockLot.id.label("stock_lot_id"),
            StockLot.lot_no,
            StockLot.source_type,
            Item.id.label("item_id"),
            Item.item_code,
            Item.description.label("item_description"),
            Uom.code.label("uom_code"),
            StockLot.grn_no,
            StockLot.grn_date,
            Supplier.name.label("supplier_name"),
            Branch.id.label("branch_id"),
            Branch.code.label("branch_code"),
            Branch.name.label("branch_name"),
            Branch.branch_type,
            Location.id.label("location_id"),
            Location.code.label("location_code"),
            Location.name.label("location_name"),
            Bin.id.label("bin_id"),
            Bin.code.label("bin_code"),
            LotBalance.qty_on_hand,
            StockLot.unit_cost,
            (LotBalance.qty_on_hand * StockLot.unit_cost).label("value"),
            StockLot.batch_no,
            StockLot.expiry_date,
            maintain_column_froms=True,
        )
        if query.expiring_within_days is not None:
            statement = statement.where(
                StockLot.expiry_date.is_not(None),
                StockLot.expiry_date <= today() + timedelta(days=query.expiring_within_days),
            )
        statement = order_by_sort(
            statement,
            query.sort,
            {
                "grnDate": StockLot.grn_date,
                "expiryDate": StockLot.expiry_date,
                "itemCode": Item.item_code,
                "locationCode": Location.code,
                "binCode": Bin.code,
                "qtyOnHand": LotBalance.qty_on_hand,
                "value": LotBalance.qty_on_hand * StockLot.unit_cost,
            },
            default="grnDate",
            tiebreaker=LotBalance.id.asc(),
        )
        total = self._db.scalar(select(func.count()).select_from(statement.order_by(None).subquery())) or 0
        rows = self._db.execute(statement.offset((query.page - 1) * query.page_size).limit(query.page_size)).mappings()
        as_of = today()
        items = []
        for row in rows:
            age = (as_of - row["grn_date"]).days
            items.append(StockRow.model_validate({**row, "age_days": age, "bucket": bucket_of(age)}))
        return Page(items=items, total=total, page=query.page, page_size=query.page_size)

    # ------------------------------------------------------------------ ageing

    def ageing(self, scope: RequestScope, query: AgeingQuery) -> AgeingReport:
        as_of = today()
        qty = LotBalance.qty_on_hand
        value = LotBalance.qty_on_hand * StockLot.unit_cost
        sums: list[Any] = []
        for index, (_, low, high) in enumerate(AGEING_BUCKETS):
            condition = _bucket_condition(as_of, low, high)
            sums.append(func.sum(case((condition, qty), else_=0)).label(f"q{index}"))
            sums.append(func.sum(case((condition, value), else_=0)).label(f"v{index}"))

        keys = self._group_columns(query)
        statement = (
            self._base(scope, query)
            .with_only_columns(
                *keys,
                func.min(StockLot.grn_date).label("oldest"),
                func.sum(qty).label("qty"),
                func.sum(value).label("value"),
                *sums,
                maintain_column_froms=True,
            )
            .group_by(*keys)
        )
        rows = []
        for row in self._db.execute(statement).mappings():
            rows.append(self._ageing_row(query, row, as_of))
        rows.sort(key=lambda r: (-r.value, r.code))

        totals = [
            AgeingCell(
                qty=sum((r.buckets[i].qty for r in rows), ZERO), value=sum((r.buckets[i].value for r in rows), ZERO)
            )
            for i in range(len(AGEING_BUCKETS))
        ]
        return AgeingReport(
            group_by=query.group_by,
            as_of=as_of,
            buckets=[label for label, _, _ in AGEING_BUCKETS],
            rows=rows,
            totals=totals,
            total_qty=sum((r.qty for r in rows), ZERO),
            total_value=sum((r.value for r in rows), ZERO),
        )

    @staticmethod
    def _group_columns(query: AgeingQuery) -> list[Any]:
        match query.group_by:
            case "item":
                return [Item.id.label("item_id"), Item.item_code, Item.description, Uom.code.label("uom_code")]
            case "grn":
                return [StockLot.grn_no, StockLot.source_type, Supplier.name.label("supplier_name")]
            case "branch":
                return [
                    Branch.id.label("branch_id"),
                    Branch.code.label("branch_code"),
                    Branch.name.label("branch_name"),
                    Branch.branch_type,
                ]
            case "location":
                return [
                    Location.id.label("location_id"),
                    Location.code.label("location_code"),
                    Location.name.label("location_name"),
                    Branch.name.label("branch_name"),
                ]
            case "rack":
                return [
                    Location.id.label("location_id"),
                    Location.code.label("location_code"),
                    Branch.name.label("branch_name"),
                    Bin.id.label("bin_id"),
                    Bin.code.label("bin_code"),
                    Bin.description.label("bin_description"),
                ]

    @staticmethod
    def _ageing_row(query: AgeingQuery, row: Any, as_of: date) -> AgeingRow:
        buckets = [
            AgeingCell(qty=Decimal(row[f"q{i}"] or 0), value=Decimal(row[f"v{i}"] or 0))
            for i in range(len(AGEING_BUCKETS))
        ]
        fields: dict[str, Any] = {
            "item_id": None,
            "branch_id": None,
            "location_id": None,
            "bin_id": None,
            "grn_no": None,
            "context": None,
        }
        match query.group_by:
            case "item":
                fields |= {
                    "key": f"item-{row['item_id']}",
                    "code": row["item_code"],
                    "name": row["description"],
                    "context": row["uom_code"],
                    "item_id": row["item_id"],
                }
            case "grn":
                fields |= {
                    "key": f"grn-{row['grn_no']}",
                    "code": row["grn_no"],
                    "name": row["supplier_name"] or row["source_type"],
                    "context": row["source_type"],
                    "grn_no": row["grn_no"],
                }
            case "branch":
                fields |= {
                    "key": f"branch-{row['branch_id']}",
                    "code": row["branch_code"],
                    "name": row["branch_name"],
                    "context": row["branch_type"],
                    "branch_id": row["branch_id"],
                }
            case "location":
                fields |= {
                    "key": f"location-{row['location_id']}",
                    "code": row["location_code"],
                    "name": row["location_name"],
                    "context": row["branch_name"],
                    "location_id": row["location_id"],
                }
            case "rack":
                fields |= {
                    "key": f"rack-{row['location_id']}-{row['bin_id'] or 0}",
                    "code": row["bin_code"] or _NO_RACK,
                    "name": row["bin_description"] or (row["bin_code"] and f"Rack {row['bin_code']}") or _NO_RACK,
                    "context": f"{row['location_code']} · {row['branch_name']}",
                    "location_id": row["location_id"],
                    "bin_id": row["bin_id"],
                }
        oldest: date = row["oldest"]
        return AgeingRow(
            **fields,
            oldest_grn_date=oldest,
            oldest_age_days=(as_of - oldest).days,
            buckets=buckets,
            qty=Decimal(row["qty"] or 0),
            value=Decimal(row["value"] or 0),
        )

    # ------------------------------------------------------------------ movements

    def movements(self, query: MovementQuery) -> Page[MovementRow]:
        statement: Select[*tuple[Any, ...]] = (
            select(
                StockMove.id,
                StockMove.move_at,
                MovementType.code.label("movement_code"),
                MovementType.name.label("movement_name"),
                StockMove.item_id,
                Item.item_code,
                Item.description.label("item_description"),
                Branch.name.label("branch_name"),
                Location.code.label("location_code"),
                Location.name.label("location_name"),
                Bin.code.label("bin_code"),
                StockMove.stock_lot_id,
                StockLot.lot_no,
                StockLot.grn_no,
                StockLot.grn_date,
                StockMove.quantity,
                StockMove.unit_cost,
                StockMove.value,
                StockMove.source_document_type,
                StockMove.source_document_id,
                StockMove.reference,
                AppUser.username.label("performed_by"),
            )
            .join(MovementType, MovementType.id == StockMove.movement_type_id)
            .join(Item, Item.id == StockMove.item_id)
            .join(Location, Location.id == StockMove.location_id)
            .join(Branch, Branch.id == Location.branch_id)
            .outerjoin(Bin, Bin.id == StockMove.bin_id)
            .outerjoin(StockLot, StockLot.id == StockMove.stock_lot_id)
            .outerjoin(AppUser, AppUser.id == StockMove.performed_by_user_id)
            .where(visible_location(self._actor), visible_item(self._actor))
        )
        if query.item_id is not None:
            statement = statement.where(StockMove.item_id == query.item_id)
        if query.stock_lot_id is not None:
            statement = statement.where(StockMove.stock_lot_id == query.stock_lot_id)
        if query.branch_id is not None:
            statement = statement.where(Location.branch_id == query.branch_id)
        if query.location_id is not None:
            statement = statement.where(StockMove.location_id == query.location_id)
        if query.from_date is not None:
            statement = statement.where(StockMove.move_at >= query.from_date)
        if query.to_date is not None:
            statement = statement.where(StockMove.move_at < query.to_date + timedelta(days=1))
        if query.movement_code:
            statement = statement.where(MovementType.code == query.movement_code)
        if query.direction == "In":
            statement = statement.where(StockMove.quantity > 0)
        elif query.direction == "Out":
            statement = statement.where(StockMove.quantity < 0)
        if query.category_id is not None:
            statement = statement.where(Item.category_id.in_(self._category_and_children(query.category_id)))
        if query.search:
            term = query.search.strip()
            statement = statement.where(
                or_(
                    StockMove.reference.contains(term, autoescape=True),
                    Item.item_code.contains(term, autoescape=True),
                    Item.description.contains(term, autoescape=True),
                    StockLot.grn_no.contains(term, autoescape=True),
                )
            )
        statement = order_by_sort(
            statement, query.sort, {"moveAt": StockMove.move_at}, default="-moveAt", tiebreaker=StockMove.id.desc()
        )
        total = self._db.scalar(select(func.count()).select_from(statement.order_by(None).subquery())) or 0
        rows = self._db.execute(statement.offset((query.page - 1) * query.page_size).limit(query.page_size)).mappings()
        return Page(
            items=[MovementRow.model_validate(row) for row in rows],
            total=total,
            page=query.page,
            page_size=query.page_size,
        )

    def rack_history(self, item_id: int, location_id: int) -> list[RackHistoryOut]:
        """The racks an item has been in at a location, from the stock ledger: racks holding it now first (most
        first), then the others by latest use. Stock kept without a rack is left out."""
        if self._db.scalar(select(Item.id).where(Item.id == item_id, visible_item(self._actor))) is None:
            raise NotFound("Item not found.")
        visible = and_(visible_location(self._actor), visible_item(self._actor))
        rows = self._db.execute(
            select(StockMove.bin_id, Bin.code, StockMove.move_at, MovementType.name)
            .join(Bin, Bin.id == StockMove.bin_id)
            .join(MovementType, MovementType.id == StockMove.movement_type_id)
            .join(Item, Item.id == StockMove.item_id)
            .join(Location, Location.id == StockMove.location_id)
            .where(StockMove.item_id == item_id, StockMove.location_id == location_id, visible)
            .order_by(StockMove.move_at.desc(), StockMove.id.desc())
        ).all()
        held = dict(
            self._db.execute(
                select(LotBalance.bin_id, func.sum(LotBalance.qty_on_hand))
                .where(
                    LotBalance.item_id == item_id,
                    LotBalance.location_id == location_id,
                    LotBalance.bin_id.is_not(None),
                )
                .group_by(LotBalance.bin_id)
            ).all()
        )
        history: dict[int, dict[str, Any]] = {}
        for bin_id, code, move_at, name in rows:  # newest first
            if bin_id is None:
                continue
            entry = history.get(bin_id)
            if entry is None:
                history[bin_id] = {
                    "bin_id": bin_id,
                    "bin_code": code,
                    "qty_on_hand": held.get(bin_id) or ZERO,
                    "last_move_at": move_at,
                    "last_movement": name,
                    "first_move_at": move_at,
                    "move_count": 1,
                }
            else:
                entry["first_move_at"] = move_at
                entry["move_count"] += 1
        result = [RackHistoryOut.model_validate(entry) for entry in history.values()]
        result.sort(key=lambda r: (r.qty_on_hand <= 0, -r.qty_on_hand, -r.last_move_at.timestamp()))
        return result

    def movement_types(self) -> list[MovementTypeOut]:
        rows = self._db.execute(
            select(MovementType.code, MovementType.name, MovementType.direction).order_by(MovementType.name)
        ).mappings()
        return [MovementTypeOut.model_validate(row) for row in rows]

    # ------------------------------------------------------------------ stock summary and valuation

    def summary(self, scope: RequestScope, query: StockSummaryQuery) -> StockSummaryReport:
        """From the stock ledger: each move counts at its batch's cost. Opening = moves before from_date; in / out
        = receipts and issues in the period; transfers = moves between locations and racks (they net to nil
        across the company, except stock in transit); closing = everything up to the end of to_date. Without a
        from_date it is a valuation as on to_date (opening nil, everything in the columns that follow)."""
        to_date = query.to_date or today()
        end = datetime.combine(to_date + timedelta(days=1), time.min)
        start = datetime.combine(query.from_date, time.min) if query.from_date is not None else None
        qty = StockMove.quantity
        value = func.coalesce(StockMove.value, 0)
        # Without a from_date there is no opening, and no condition: SQL Server rejects a constant in CASE WHEN.
        before: ColumnElement[bool] | None = StockMove.move_at < start if start is not None else None
        within: ColumnElement[bool] = StockMove.move_at >= start if start is not None else true()
        moved = MovementType.code.in_(_RELOCATIONS)

        def total(condition: ColumnElement[bool] | None, amount: Any) -> Any:
            if condition is None:
                return literal(0)
            return func.coalesce(func.sum(case((condition, amount), else_=0)), 0)

        amounts = {
            "opening_qty": total(before, qty),
            "opening_value": total(before, value),
            "in_qty": total(and_(within, ~moved, qty > 0), qty),
            "in_value": total(and_(within, ~moved, qty > 0), value),
            "out_qty": total(and_(within, ~moved, qty < 0), -qty),
            "out_value": total(and_(within, ~moved, qty < 0), -value),
            "transfer_qty": total(and_(within, moved), qty),
            "transfer_value": total(and_(within, moved), value),
            "closing_qty": func.coalesce(func.sum(qty), 0),
            "closing_value": func.coalesce(func.sum(value), 0),
        }
        keys: list[Any] = [
            Item.id.label("item_id"),
            Item.item_code,
            Item.description.label("item_description"),
            Uom.code.label("uom_code"),
            ItemCategory.name.label("category_name"),
        ]
        if query.group_by == "location":
            keys += [Branch.name.label("branch_name"), Location.id.label("location_id"),
                     Location.name.label("location_name")]  # fmt: skip
        statement = (
            select(*keys, *(column.label(name) for name, column in amounts.items()))
            .select_from(StockMove)
            .join(MovementType, MovementType.id == StockMove.movement_type_id)
            .join(Item, Item.id == StockMove.item_id)
            .join(Uom, Uom.id == Item.uom_id)
            .outerjoin(ItemCategory, ItemCategory.id == Item.category_id)
            .join(Location, Location.id == StockMove.location_id)
            .join(Branch, Branch.id == Location.branch_id)
            .where(StockMove.move_at < end, visible_location(self._actor), visible_item(self._actor, scope))
            .group_by(*[k.element if hasattr(k, "element") else k for k in keys])
        )
        if query.branch_id is not None:
            statement = statement.where(Location.branch_id == query.branch_id)
        if query.location_id is not None:
            statement = statement.where(StockMove.location_id == query.location_id)
        if query.category_id is not None:
            statement = statement.where(Item.category_id.in_(self._category_and_children(query.category_id)))
        if query.search:
            term = query.search.strip()
            statement = statement.where(
                or_(Item.item_code.contains(term, autoescape=True), Item.description.contains(term, autoescape=True))
            )
        activity = or_(amounts["in_qty"] != 0, amounts["out_qty"] != 0, amounts["transfer_qty"] != 0)
        if query.with_activity_only and start is not None:
            statement = statement.having(activity)
        else:
            statement = statement.having(
                or_(activity, amounts["opening_qty"] != 0, amounts["closing_qty"] != 0, amounts["closing_value"] != 0)
            )
        rows_query = statement.subquery()
        count = self._db.scalar(select(func.count()).select_from(rows_query)) or 0
        sums = (
            self._db.execute(select(*(func.coalesce(func.sum(rows_query.c[name]), 0).label(name) for name in amounts)))
            .mappings()
            .one()
        )
        order = [Item.item_code] + ([Branch.name, Location.name] if query.group_by == "location" else [])
        page = self._db.execute(
            statement.order_by(*order).offset((query.page - 1) * query.page_size).limit(query.page_size)
        ).mappings()
        return StockSummaryReport(
            from_date=query.from_date,
            to_date=to_date,
            group_by=query.group_by,
            rows=[StockSummaryRow.model_validate(row) for row in page],
            total=count,
            page=query.page,
            page_size=query.page_size,
            totals=SummaryAmounts.model_validate(dict(sums)),
        )

    # ------------------------------------------------------------------ helpers

    def _category_and_children(self, category_id: int) -> list[int]:
        parents = dict(self._db.execute(select(ItemCategory.id, ItemCategory.parent_category_id)).all())
        wanted = {category_id}
        grew = True
        while grew:
            grew = False
            for child, parent in parents.items():
                if parent in wanted and child not in wanted:
                    wanted.add(child)
                    grew = True
        return sorted(wanted)
