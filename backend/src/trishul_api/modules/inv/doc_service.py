"""Stock documents, each posted to the stock ledger when saved.

  (GRN, goods received from a supplier, is in modules/pur/grn_service.py.)
  Opening stock  stock already on hand at go-live, entered with its original GRN number and date, so the
                 ageing is right from day one.
  Transfer       between branches, warehouses or racks (same location, different rack). Moves the same
                 batches, oldest GRN date first unless a batch is named, so their age carries on.
  Adjustment     + or - with a reason, by a user holding inv.stock.adjust (recorded as posted_by).
                 A decrease takes the oldest batch first (or the batch named); an increase adds to a named
                 batch or starts a new one dated on the adjustment.

Posted documents are not edited: a mistake is corrected with another transfer or adjustment, so the
history stays complete.
"""

import json
from collections.abc import Iterable
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import Select, case, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import ApiError, Conflict, Forbidden, NotFound
from trishul_api.common.numbering import next_document_no
from trishul_api.common.paging import order_by_sort, paginate
from trishul_api.common.schemas import Page
from trishul_api.db.models import (
    AppUser,
    Bin,
    Branch,
    Company,
    GstinRegistration,
    HsnSac,
    Item,
    Location,
    LookupType,
    LookupValue,
    LotBalance,
    Pincode,
    SerialBatch,
    State,
    StockAdjustment,
    StockAdjustmentLine,
    StockLot,
    StockMove,
    StockTransfer,
    StockTransferLine,
    Supplier,
    Uom,
    UomConversion,
)
from trishul_api.modules.acc.stock_posting import post_stock
from trishul_api.modules.inv import serials
from trishul_api.modules.inv.common import (
    ADJUSTMENT_APPROVE,
    TRANSFER_MANAGE,
    ZERO,
    adjustment_approval_limit,
    branch_document_no,
    company_of_branch,
    now,
    rack_of,
    stock_item,
    stock_location,
    today,
    visible_location,
)
from trishul_api.modules.inv.doc_schemas import (
    AdjustmentCreate,
    AdjustmentDecision,
    AdjustmentDetail,
    AdjustmentLineOut,
    AdjustmentListItem,
    AdjustmentQuery,
    BatchMoved,
    ChallanLine,
    ChallanParty,
    DeliveryChallan,
    LotListItem,
    LotQuery,
    OpeningStockCreate,
    TransferCancel,
    TransferCreate,
    TransferDetail,
    TransferLineOut,
    TransferListItem,
    TransferQuery,
    TransferReceive,
    TransferSerial,
)
from trishul_api.modules.inv.ledger import Source, StockLedger, not_blocked
from trishul_api.modules.inv.masters_service import ADJUSTMENT_REASON

_COST = Decimal("0.0001")
_QTY = Decimal("0.001")
_VALUE = Decimal("0.01")


def _err(field: str, message: str, detail: str | None = None) -> ApiError:
    return ApiError(message, errors={field: [detail or message]})


class DocumentService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    # ================================================================ opening stock

    def create_opening(self, data: OpeningStockCreate) -> list[LotListItem]:
        location = stock_location(self._db, self._actor, data.location_id)
        prepared = []
        for index, line in enumerate(data.lines):
            item = stock_item(self._db, self._actor, line.item_id, f"lines[{index}].itemId")
            bin_id = rack_of(self._db, location, line.bin_id, f"lines[{index}].binId")
            self._not_future(line.grn_date, f"lines[{index}].grnDate")
            if line.supplier_id is not None:
                supplier = self._db.get(Supplier, line.supplier_id)
                if supplier is None:
                    raise _err(f"lines[{index}].supplierId", "Choose a supplier from the list.")
            if item.is_batch_tracked and not (line.batch_no or "").strip():
                raise _err(f"lines[{index}].batchNo", f"{item.item_code} is batch-tracked: enter its batch number.")
            prepared.append((line, item, bin_id))
        company_id = company_of_branch(self._db, location.branch_id)
        ledger = StockLedger(self._db, company_id=company_id, user_id=self._actor.id, at=now())
        lot_ids = []
        for index, (line, item, bin_id) in enumerate(prepared):
            lot = ledger.receive(
                item=item,
                location_id=location.id,
                bin_id=bin_id,
                quantity=line.quantity,
                unit_cost=line.unit_cost,
                source_type="Opening",
                grn_no=line.grn_no,
                grn_date=line.grn_date,
                movement="OPENING",
                source=Source("OPENING", 0, line.grn_no),
                supplier_id=line.supplier_id,
                remarks=line.remarks,
                serial_numbers=line.serial_numbers,
                serial_field=f"lines[{index}].serialNumbers",
                batch_no=(line.batch_no or "").strip() or None,
                mfg_date=line.mfg_date,
                expiry_date=line.expiry_date,
            )
            lot_ids.append(lot.id)
        # The ledger rows name the batch itself as their document.
        for move in self._db.scalars(
            select(StockMove).where(StockMove.stock_lot_id.in_(lot_ids), StockMove.source_document_type == "OPENING")
        ):
            move.source_document_id = move.stock_lot_id or 0
        self._commit()
        return [lot for lot in self._lots(select_ids=lot_ids)]

    # ================================================================ batches

    def lots(self, query: LotQuery) -> Page[LotListItem]:
        statement = self._lot_select()
        if query.item_id is not None:
            statement = statement.where(StockLot.item_id == query.item_id)
        if query.source_type is not None:
            statement = statement.where(StockLot.source_type == query.source_type)
        if query.branch_id is not None:
            statement = statement.where(Location.branch_id == query.branch_id)
        if query.in_stock:
            statement = statement.where(self._on_hand_column() > 0)
        if query.search:
            term = query.search.strip()
            statement = statement.where(
                or_(
                    StockLot.lot_no.contains(term, autoescape=True),
                    StockLot.grn_no.contains(term, autoescape=True),
                    Item.item_code.contains(term, autoescape=True),
                    Item.description.contains(term, autoescape=True),
                )
            )
        statement = order_by_sort(
            statement,
            query.sort,
            {"grnDate": StockLot.grn_date, "lotNo": StockLot.lot_no, "itemCode": Item.item_code},
            default="-grnDate",
            tiebreaker=StockLot.id.desc(),
        )
        total = self._db.scalar(select(func.count()).select_from(statement.order_by(None).subquery())) or 0
        rows = self._db.execute(statement.offset((query.page - 1) * query.page_size).limit(query.page_size)).mappings()
        return Page(
            items=[self._lot_item(row) for row in rows], total=total, page=query.page, page_size=query.page_size
        )

    def _lots(self, select_ids: Iterable[int]) -> list[LotListItem]:
        statement = self._lot_select().where(StockLot.id.in_(list(select_ids))).order_by(StockLot.id)
        return [self._lot_item(row) for row in self._db.execute(statement).mappings()]

    def _on_hand_column(self) -> Any:
        return (
            select(func.coalesce(func.sum(LotBalance.qty_on_hand), 0))
            .where(LotBalance.stock_lot_id == StockLot.id)
            .correlate(StockLot)
            .scalar_subquery()
        )

    def _lot_select(self) -> Select[*tuple[Any, ...]]:
        on_hand = self._on_hand_column()
        return (
            select(
                StockLot.id,
                StockLot.lot_no,
                StockLot.source_type,
                StockLot.item_id,
                Item.item_code,
                Item.description.label("item_description"),
                Uom.code.label("uom_code"),
                StockLot.grn_id,
                StockLot.grn_no,
                StockLot.grn_date,
                Supplier.name.label("supplier_name"),
                Location.name.label("received_location_name"),
                Branch.name.label("received_branch_name"),
                StockLot.unit_cost,
                StockLot.qty_received,
                on_hand.label("qty_on_hand"),
                (on_hand * StockLot.unit_cost).label("value_on_hand"),
                StockLot.remarks,
                StockLot.batch_no,
                StockLot.expiry_date,
                StockLot.created_at,
            )
            .join(Item, Item.id == StockLot.item_id)
            .join(Uom, Uom.id == Item.uom_id)
            .join(Location, Location.id == StockLot.received_location_id)
            .join(Branch, Branch.id == Location.branch_id)
            .outerjoin(Supplier, Supplier.id == StockLot.supplier_id)
            .where(visible_location(self._actor))
        )

    @staticmethod
    def _lot_item(row: Any) -> LotListItem:
        return LotListItem.model_validate({**row, "age_days": (today() - row["grn_date"]).days})

    # ================================================================ transfers

    def create_transfer(self, data: TransferCreate) -> TransferDetail:
        """Within one branch the stock moves at once (Received). To another branch it is Dispatched: the stock
        leaves now and is in transit until the receiving branch records what arrived (receive_transfer)."""
        source = stock_location(self._db, self._actor, data.from_location_id, "fromLocationId")
        target = stock_location(self._db, self._actor, data.to_location_id, "toLocationId")
        same_place = source.id == target.id
        travels = source.branch_id != target.branch_id
        company_id = company_of_branch(self._db, source.branch_id)
        if company_of_branch(self._db, target.branch_id) != company_id:
            raise _err("toLocationId", "Stock can only be transferred within one company.")
        transfer_date = data.transfer_date or today()
        self._not_future(transfer_date, "transferDate")

        prepared = []
        for index, line in enumerate(data.lines):
            item = stock_item(self._db, self._actor, line.item_id, f"lines[{index}].itemId")
            from_bin = rack_of(self._db, source, line.from_bin_id, f"lines[{index}].fromBinId")
            to_bin = rack_of(self._db, target, line.to_bin_id, f"lines[{index}].toBinId")
            if same_place and (from_bin is None or to_bin is None or from_bin == to_bin):
                raise _err(
                    f"lines[{index}].toBinId",
                    "Within one location, choose the rack to move from and a different rack to move to.",
                )
            self._check_lot(line.stock_lot_id, item, f"lines[{index}].stockLotId")
            prepared.append((line, item, from_bin, to_bin))

        at = now()
        transfer = StockTransfer(
            transfer_no=next_document_no(
                self._db, company_id=company_id, document_type="STOCK_TRANSFER", branch_id=source.branch_id
            ),
            from_location_id=source.id,
            to_location_id=target.id,
            transfer_date=transfer_date,
            status="Dispatched" if travels else "Received",
            dispatched_at=at,
            received_at=None if travels else at,
            received_by_user_id=None if travels else self._actor.id,
            remarks=data.remarks,
            vehicle_no=data.vehicle_no,
            transporter_name=data.transporter_name,
            created_by_user_id=self._actor.id,
        )
        if travels:
            # Goods leaving the branch travel on a delivery challan (no sale between branches of one GSTIN).
            transfer.delivery_challan_no = branch_document_no(
                self._db, company_id=company_id, branch_id=source.branch_id, document_type="DELIVERY_CHALLAN",
                part="/DC/", user_id=self._actor.id,
            )  # fmt: skip
        self._db.add(transfer)
        self._db.flush()
        ledger = StockLedger(self._db, company_id=company_id, user_id=self._actor.id, at=at)
        for line, item, from_bin, to_bin in prepared:
            row = StockTransferLine(
                stock_transfer_id=transfer.id,
                item_id=item.id,
                hsn_sac_id=item.hsn_sac_id,
                qty_sent=line.quantity,
                qty_received=None if travels else line.quantity,
                from_bin_id=from_bin,
                to_bin_id=to_bin,
                created_by_user_id=self._actor.id,
            )
            self._db.add(row)
            self._db.flush()
            document = Source("STOCK_TRANSFER", transfer.id, transfer.transfer_no, row.id)
            taken = ledger.take(
                item=item,
                location_id=source.id,
                bin_id=from_bin,
                quantity=line.quantity,
                movement="TRANSFER_OUT",
                source=document,
                lot_id=line.stock_lot_id,
                location_label=source.name,
                serial_ids=line.serial_ids or None,
            )
            value = ZERO
            for portion in taken:
                if not travels:
                    ledger.put(
                        portion.lot, target.id, to_bin, portion.quantity, "TRANSFER_IN", document, portion.serial_ids
                    )
                value += portion.quantity * portion.lot.unit_cost
            row.unit_value = (value / line.quantity).quantize(_COST)
            row.taxable_value = value.quantize(_VALUE)
        self._commit()
        return self.transfer(transfer.id)

    def receive_transfer(self, transfer_id: int, data: TransferReceive) -> TransferDetail:
        """The receiving branch records what arrived, line by line. What arrived goes into stock there in its
        original GRN batches (so its age carries on); anything less than sent is a shortage, with a reason, and
        its serial numbers are recorded Missing."""
        transfer = self._in_transit(transfer_id)
        if not self._may_manage_at(transfer.to_location_id):
            raise Forbidden("Only the receiving branch can record what arrived.")
        target = stock_location(self._db, self._actor, transfer.to_location_id, "toLocationId")
        rows = self._db.scalars(
            select(StockTransferLine)
            .where(StockTransferLine.stock_transfer_id == transfer.id)
            .order_by(StockTransferLine.id)
        ).all()
        given = {line.line_id: line for line in data.lines}
        unknown = set(given) - {row.id for row in rows}
        if unknown:
            raise _err("lines", f"Line {min(unknown)} is not a line of transfer {transfer.transfer_no}.")
        at = now()
        ledger = StockLedger(
            self._db, company_id=company_of_branch(self._db, target.branch_id), user_id=self._actor.id, at=at
        )
        for index, row in enumerate(rows):
            field = f"lines[{index}]"
            line = given.get(row.id)
            if line is None:
                raise _err("lines", "Record what arrived for every line of the transfer.")
            if line.qty_received > row.qty_sent:
                raise _err(f"{field}.qtyReceived", f"Only {row.qty_sent.normalize():f} was sent on this line.")
            short = line.qty_received < row.qty_sent
            remarks = (line.remarks or "").strip() or None
            if short and remarks is None:
                raise _err(f"{field}.remarks", "Say why less arrived than was sent.")
            item = self._db.get(Item, row.item_id)
            assert item is not None
            to_bin = rack_of(
                self._db, target, line.to_bin_id if line.to_bin_id is not None else row.to_bin_id, f"{field}.toBinId"
            )
            document = Source("STOCK_TRANSFER", transfer.id, transfer.transfer_no, row.id)
            sent = self._sent(transfer.id, row.id)
            all_serials = [sid for _, _, ids in sent for sid in ids]
            if item.is_serialized:
                serials.whole_units(item, line.qty_received, f"{field}.qtyReceived")
            if all_serials:  # serial numbers went out: put back exactly the ones that arrived
                arrived = set(all_serials) if not short else set(line.serial_ids or [])
                if short and (len(arrived) != line.qty_received or not arrived <= set(all_serials)):
                    raise _err(
                        f"{field}.serialIds",
                        f"Choose the {line.qty_received.normalize():f} serial numbers of {item.item_code} "
                        "that arrived.",
                    )
                for lot, _, ids in sent:
                    here = [sid for sid in ids if sid in arrived]
                    if here:
                        ledger.put(lot, target.id, to_bin, Decimal(len(here)), "TRANSFER_IN", document, here)
                missing = [sid for sid in all_serials if sid not in arrived]
                for serial in (
                    self._db.scalars(select(SerialBatch).where(SerialBatch.id.in_(missing))) if missing else []
                ):
                    serial.status = "Missing"
                    serial.updated_at = at
                    serial.updated_by_user_id = self._actor.id
            else:
                left = line.qty_received
                for lot, quantity, _ in sent:  # oldest batch first, as it was taken
                    portion = min(left, quantity)
                    if portion > 0:
                        ledger.put(lot, target.id, to_bin, portion, "TRANSFER_IN", document)
                    left -= portion
            row.qty_received = line.qty_received
            row.to_bin_id = to_bin
            row.receipt_remarks = remarks
            row.updated_at = at
            row.updated_by_user_id = self._actor.id
        transfer.status = "Received"
        transfer.received_at = at
        transfer.received_by_user_id = self._actor.id
        transfer.receipt_remarks = (data.remarks or "").strip() or None
        transfer.updated_at = at
        transfer.updated_by_user_id = self._actor.id
        self._commit()
        return self.transfer(transfer.id)

    def cancel_transfer(self, transfer_id: int, data: TransferCancel) -> TransferDetail:
        """Calls back a transfer still in transit: the same batches and serial numbers go back to the place they
        were taken from, so nothing about their age changes."""
        transfer = self._in_transit(transfer_id)
        if not self._may_manage_at(transfer.from_location_id):
            raise Forbidden("Only the sending branch can call a transfer back.")
        source = stock_location(self._db, self._actor, transfer.from_location_id, "fromLocationId")
        at = now()
        ledger = StockLedger(
            self._db, company_id=company_of_branch(self._db, source.branch_id), user_id=self._actor.id, at=at
        )
        moves = self._db.scalars(
            select(StockMove)
            .where(
                StockMove.source_document_type == "STOCK_TRANSFER",
                StockMove.source_document_id == transfer.id,
                StockMove.quantity < 0,
            )
            .order_by(StockMove.id)
        ).all()
        back: dict[tuple[int, int | None, int | None], tuple[Decimal, list[int]]] = {}
        for move in moves:
            assert move.stock_lot_id is not None  # every stock move is of a batch
            key = (move.stock_lot_id, move.bin_id, move.source_line_id)
            quantity, ids = back.get(key, (ZERO, []))
            back[key] = (quantity - move.quantity, ids + ([move.serial_batch_id] if move.serial_batch_id else []))
        for (lot_id, bin_id, line_id), (quantity, ids) in back.items():
            lot = self._db.get(StockLot, lot_id)
            assert lot is not None
            document = Source("STOCK_TRANSFER_CANCEL", transfer.id, transfer.transfer_no, line_id)
            ledger.put(lot, source.id, bin_id, quantity, "TRANSFER_RETURN", document, ids)
        transfer.status = "Cancelled"
        transfer.cancelled_at = at
        transfer.cancelled_by_user_id = self._actor.id
        transfer.cancel_reason = data.reason.strip()
        transfer.updated_at = at
        transfer.updated_by_user_id = self._actor.id
        self._commit()
        return self.transfer(transfer.id)

    def _in_transit(self, transfer_id: int) -> StockTransfer:
        transfer = self._db.get(StockTransfer, transfer_id)
        if transfer is None or not self._sees_transfer(transfer):
            raise NotFound("Transfer not found.")
        if transfer.status != "Dispatched":
            raise Conflict(f"Transfer {transfer.transfer_no} is {transfer.status.lower()}, not in transit.")
        return transfer

    def _sees_transfer(self, transfer: StockTransfer) -> bool:
        if self._actor.branch_ids is None:
            return True
        return bool(
            {self._branch_of(transfer.from_location_id), self._branch_of(transfer.to_location_id)}
            & set(self._actor.branch_ids)
        )

    def _branch_of(self, location_id: int) -> int | None:
        location = self._db.get(Location, location_id)
        return None if location is None else location.branch_id

    def _may_manage_at(self, location_id: int) -> bool:
        if not self._actor.can(TRANSFER_MANAGE):
            return False
        branch_id = self._branch_of(location_id)
        return branch_id is not None and (self._actor.branch_ids is None or branch_id in self._actor.branch_ids)

    def _sent(self, transfer_id: int, line_id: int) -> list[tuple[StockLot, Decimal, list[int]]]:
        """What a line took out, per batch in the order taken (oldest first): (batch, quantity, serial ids)."""
        sent: dict[int, tuple[Decimal, list[int]]] = {}
        for move in self._db.scalars(
            select(StockMove)
            .where(
                StockMove.source_document_type == "STOCK_TRANSFER",
                StockMove.source_document_id == transfer_id,
                StockMove.source_line_id == line_id,
                StockMove.quantity < 0,
            )
            .order_by(StockMove.id)
        ):
            assert move.stock_lot_id is not None  # every stock move is of a batch
            quantity, ids = sent.get(move.stock_lot_id, (ZERO, []))
            sent[move.stock_lot_id] = (
                quantity - move.quantity,
                ids + ([move.serial_batch_id] if move.serial_batch_id else []),
            )
        result = []
        for lot_id, (quantity, ids) in sent.items():
            lot = self._db.get(StockLot, lot_id)
            assert lot is not None
            result.append((lot, quantity, ids))
        return result

    def transfers(self, query: TransferQuery) -> Page[TransferListItem]:
        statement = self._transfer_select()
        if query.status is not None:
            statement = statement.where(StockTransfer.status == query.status)
        if query.branch_id is not None:
            statement = statement.where(
                or_(self._from_loc.branch_id == query.branch_id, self._to_loc.branch_id == query.branch_id)
            )
        if query.location_id is not None:
            statement = statement.where(
                or_(
                    StockTransfer.from_location_id == query.location_id,
                    StockTransfer.to_location_id == query.location_id,
                )
            )
        if query.from_date is not None:
            statement = statement.where(StockTransfer.transfer_date >= query.from_date)
        if query.to_date is not None:
            statement = statement.where(StockTransfer.transfer_date <= query.to_date)
        if query.search:
            statement = statement.where(StockTransfer.transfer_no.contains(query.search.strip(), autoescape=True))
        statement = order_by_sort(
            statement,
            query.sort,
            {"transferDate": StockTransfer.transfer_date, "transferNo": StockTransfer.transfer_no},
            default="-transferDate",
            tiebreaker=StockTransfer.id.desc(),
        )
        return paginate(self._db, statement, query, TransferListItem)

    def transfer(self, transfer_id: int) -> TransferDetail:
        receiver, canceller = aliased(AppUser), aliased(AppUser)
        header = (
            self._db.execute(
                self._transfer_select()
                .add_columns(
                    StockTransfer.remarks,
                    StockTransfer.vehicle_no,
                    StockTransfer.transporter_name,
                    AppUser.username.label("created_by"),
                    StockTransfer.dispatched_at,
                    StockTransfer.received_at,
                    receiver.username.label("received_by"),
                    StockTransfer.receipt_remarks,
                    StockTransfer.cancelled_at,
                    canceller.username.label("cancelled_by"),
                    StockTransfer.cancel_reason,
                )
                .outerjoin(AppUser, AppUser.id == StockTransfer.created_by_user_id)
                .outerjoin(receiver, receiver.id == StockTransfer.received_by_user_id)
                .outerjoin(canceller, canceller.id == StockTransfer.cancelled_by_user_id)
                .where(StockTransfer.id == transfer_id)
            )
            .mappings()
            .first()
        )
        if header is None:
            raise NotFound("Transfer not found.")
        from_bin, to_bin = aliased(Bin), aliased(Bin)
        lines = [
            TransferLineOut.model_validate(row)
            for row in self._db.execute(
                select(
                    StockTransferLine.id,
                    StockTransferLine.item_id,
                    Item.item_code,
                    Item.description.label("item_description"),
                    Uom.code.label("uom_code"),
                    StockTransferLine.qty_sent.label("quantity"),
                    StockTransferLine.qty_received,
                    from_bin.code.label("from_bin_code"),
                    StockTransferLine.to_bin_id,
                    to_bin.code.label("to_bin_code"),
                    StockTransferLine.taxable_value.label("value"),
                    HsnSac.code.label("hsn_code"),
                    Item.is_serialized,
                    StockTransferLine.receipt_remarks,
                )
                .join(Item, Item.id == StockTransferLine.item_id)
                .join(Uom, Uom.id == Item.uom_id)
                .outerjoin(HsnSac, HsnSac.id == func.coalesce(StockTransferLine.hsn_sac_id, Item.hsn_sac_id))
                .outerjoin(from_bin, from_bin.id == StockTransferLine.from_bin_id)
                .outerjoin(to_bin, to_bin.id == StockTransferLine.to_bin_id)
                .where(StockTransferLine.stock_transfer_id == transfer_id)
                .order_by(StockTransferLine.id)
            ).mappings()
        ]
        received = header["status"] == "Received"
        if received:
            batches = self._batches("STOCK_TRANSFER", transfer_id, incoming_only=True)
        else:  # in transit or called back: what left the source
            batches = [
                b.model_copy(update={"quantity": -b.quantity, "value": -b.value})
                for b in self._batches("STOCK_TRANSFER", transfer_id, incoming_only=False)
                if b.quantity < 0
            ]
        sent_serials: dict[int, list[TransferSerial]] = {}
        for line_id, serial_id, serial_no in self._db.execute(
            select(StockMove.source_line_id, SerialBatch.id, SerialBatch.serial_or_batch_no)
            .join(SerialBatch, SerialBatch.id == StockMove.serial_batch_id)
            .where(
                StockMove.source_document_type == "STOCK_TRANSFER",
                StockMove.source_document_id == transfer_id,
                StockMove.quantity < 0,
            )
            .order_by(SerialBatch.serial_or_batch_no)
        ):
            if line_id is None:
                continue
            sent_serials.setdefault(line_id, []).append(TransferSerial(id=serial_id, serial_no=serial_no))
        lines = [line.model_copy(update={"serials": sent_serials.get(line.id, [])}) for line in lines]
        in_transit = header["status"] == "Dispatched"
        return TransferDetail.model_validate(
            {
                **header,
                "can_receive": in_transit and self._may_manage_at(header["to_location_id"]),
                "can_cancel": in_transit and self._may_manage_at(header["from_location_id"]),
                "lines": lines,
                "batches": batches,
                "total_value": sum((b.value for b in batches), ZERO),
            }
        )

    def _transfer_select(self) -> Select[*tuple[Any, ...]]:
        self._from_loc, self._to_loc = aliased(Location), aliased(Location)
        from_branch, to_branch = aliased(Branch), aliased(Branch)
        totals = (
            select(
                StockTransferLine.stock_transfer_id,
                func.count(StockTransferLine.id).label("line_count"),
                func.sum(StockTransferLine.qty_sent).label("total_qty"),
            )
            .group_by(StockTransferLine.stock_transfer_id)
            .subquery()
        )
        statement = (
            select(
                StockTransfer.id,
                StockTransfer.transfer_no,
                StockTransfer.transfer_date,
                StockTransfer.from_location_id,
                self._from_loc.name.label("from_location_name"),
                from_branch.name.label("from_branch_name"),
                StockTransfer.to_location_id,
                self._to_loc.name.label("to_location_name"),
                to_branch.name.label("to_branch_name"),
                StockTransfer.delivery_challan_no,
                func.coalesce(totals.c.line_count, 0).label("line_count"),
                func.coalesce(totals.c.total_qty, 0).label("total_qty"),
                StockTransfer.status,
                StockTransfer.created_at,
            )
            .join(self._from_loc, self._from_loc.id == StockTransfer.from_location_id)
            .join(from_branch, from_branch.id == self._from_loc.branch_id)
            .join(self._to_loc, self._to_loc.id == StockTransfer.to_location_id)
            .join(to_branch, to_branch.id == self._to_loc.branch_id)
            .outerjoin(totals, totals.c.stock_transfer_id == StockTransfer.id)
        )
        if self._actor.branch_ids is not None:
            statement = statement.where(
                or_(
                    self._from_loc.branch_id.in_(self._actor.branch_ids),
                    self._to_loc.branch_id.in_(self._actor.branch_ids),
                )
            )
        return statement

    def challan(self, transfer_id: int) -> DeliveryChallan:
        detail = self.transfer(transfer_id)
        if detail.delivery_challan_no is None:
            raise NotFound("This transfer stayed within one branch, so it has no delivery challan.")
        transfer = self._db.get(StockTransfer, transfer_id)
        assert transfer is not None
        lines = [
            ChallanLine.model_validate(row)
            for row in self._db.execute(
                select(
                    func.row_number().over(order_by=StockTransferLine.id).label("line_no"),
                    Item.item_code,
                    Item.description,
                    HsnSac.code.label("hsn_code"),
                    Uom.code.label("uom_code"),
                    StockTransferLine.qty_sent.label("quantity"),
                    StockTransferLine.unit_value,
                    StockTransferLine.taxable_value,
                )
                .join(Item, Item.id == StockTransferLine.item_id)
                .join(Uom, Uom.id == Item.uom_id)
                .outerjoin(HsnSac, HsnSac.id == func.coalesce(StockTransferLine.hsn_sac_id, Item.hsn_sac_id))
                .where(StockTransferLine.stock_transfer_id == transfer_id)
                .order_by(StockTransferLine.id)
            ).mappings()
        ]
        return DeliveryChallan(
            transfer_id=transfer.id,
            transfer_no=transfer.transfer_no,
            delivery_challan_no=detail.delivery_challan_no,
            challan_date=transfer.transfer_date,
            reason="Stock transfer between branches (not a sale)",
            consignor=self._party(transfer.from_location_id),
            consignee=self._party(transfer.to_location_id),
            vehicle_no=transfer.vehicle_no,
            transporter_name=transfer.transporter_name,
            remarks=transfer.remarks,
            lines=lines,
            total_qty=sum((line.quantity for line in lines), ZERO),
            total_value=sum((line.taxable_value or ZERO for line in lines), ZERO),
        )

    def _party(self, location_id: int) -> ChallanParty:
        row = (
            self._db.execute(
                select(
                    func.coalesce(Company.trade_name, Company.legal_name).label("company_name"),
                    Branch.name.label("branch_name"),
                    Location.name.label("location_name"),
                    Branch.address,
                    Pincode.pincode,
                    State.name.label("state_name"),
                    State.gst_state_code.label("state_code"),
                    GstinRegistration.gstin,
                    Branch.phone,
                )
                .join(Branch, Branch.id == Location.branch_id)
                .join(Company, Company.id == Branch.company_id)
                .outerjoin(State, State.id == Branch.state_id)
                .outerjoin(Pincode, Pincode.id == Branch.pincode_id)
                .outerjoin(GstinRegistration, GstinRegistration.id == Branch.gstin_registration_id)
                .where(Location.id == location_id)
            )
            .mappings()
            .one()
        )
        return ChallanParty.model_validate(row)

    # ================================================================ adjustments

    def create_adjustment(self, data: AdjustmentCreate) -> AdjustmentDetail:
        """Posts at once when the user may approve adjustments or the value is within the approval limit;
        otherwise the adjustment waits (Pending approval) and moves no stock until it is approved."""
        location = stock_location(self._db, self._actor, data.location_id)
        reason = self._db.execute(
            select(LookupValue)
            .join(LookupType, LookupType.id == LookupValue.lookup_type_id)
            .where(LookupValue.id == data.reason_id, LookupType.code == ADJUSTMENT_REASON, LookupValue.is_active)
        ).scalar_one_or_none()
        if reason is None:
            raise _err("reasonId", "Choose a reason for the adjustment.")
        adjustment_date = data.adjustment_date or today()
        self._not_future(adjustment_date, "adjustmentDate")
        prepared = []
        for index, line in enumerate(data.lines):
            item = stock_item(self._db, self._actor, line.item_id, f"lines[{index}].itemId")
            bin_id = rack_of(self._db, location, line.bin_id, f"lines[{index}].binId")
            self._check_lot(line.stock_lot_id, item, f"lines[{index}].stockLotId")
            numbers: list[str] = []
            if line.qty_change > 0 and item.is_serialized:
                field = f"lines[{index}].serialNumbers"
                numbers = serials.clean_numbers(item, line.qty_change, line.serial_numbers, field)
            new_batch = line.qty_change > 0 and line.stock_lot_id is None
            if new_batch and item.is_batch_tracked and not (line.batch_no or "").strip():
                raise _err(f"lines[{index}].batchNo", f"{item.item_code} is batch-tracked: enter its batch number.")
            prepared.append((line, item, bin_id, numbers))

        value = sum(
            (abs(line.qty_change) * self._estimated_cost(item, location.id, line) for line, item, _, _ in prepared),
            ZERO,
        )
        post_now = self._actor.can(ADJUSTMENT_APPROVE)
        if not post_now:
            limit = adjustment_approval_limit(self._db)
            post_now = limit > 0 and value <= limit
        if not post_now:
            for index, (line, item, bin_id, _) in enumerate(prepared):
                if line.qty_change < 0:
                    self._check_available(item, location, bin_id, line.stock_lot_id, -line.qty_change, index)

        company_id = company_of_branch(self._db, location.branch_id)
        adjustment = StockAdjustment(
            adjustment_no=next_document_no(
                self._db, company_id=company_id, document_type="STOCK_ADJUSTMENT", branch_id=location.branch_id
            ),
            location_id=location.id,
            adjustment_date=adjustment_date,
            reason_lookup_id=reason.id,
            status="Pending approval",
            remarks=data.remarks,
            created_by_user_id=self._actor.id,
        )
        self._db.add(adjustment)
        self._db.flush()
        for line, item, bin_id, numbers in prepared:
            new_batch = line.qty_change > 0 and line.stock_lot_id is None
            pending: dict[str, Any] = {}
            if numbers:
                pending["numbers"] = numbers
            elif line.qty_change < 0 and line.serial_ids:
                pending["ids"] = list(line.serial_ids)
            if new_batch and (line.batch_no or line.expiry_date):
                pending["batch"] = {
                    "no": (line.batch_no or "").strip() or None,
                    "expiry": line.expiry_date.isoformat() if line.expiry_date else None,
                }
            serial_data = json.dumps(pending) if pending else None
            self._db.add(
                StockAdjustmentLine(
                    stock_adjustment_id=adjustment.id,
                    item_id=item.id,
                    bin_id=bin_id,
                    stock_lot_id=line.stock_lot_id,
                    qty_change=line.qty_change,
                    unit_cost=line.unit_cost if new_batch else None,
                    remarks=line.remarks,
                    serial_data=serial_data,
                    created_by_user_id=self._actor.id,
                )
            )
        self._db.flush()
        if post_now:
            self._post_adjustment(adjustment, location)
        self._commit()
        return self.adjustment(adjustment.id)

    def approve_adjustment(self, adjustment_id: int, data: AdjustmentDecision) -> AdjustmentDetail:
        """Moves the stock now, checking it again: what was there when the adjustment was asked for may have
        gone since. If it can't be posted any more, nothing changes and the approver can reject it instead."""
        adjustment, location = self._waiting(adjustment_id)
        adjustment.decided_at = now()
        adjustment.decided_by_user_id = self._actor.id
        adjustment.decision_remarks = (data.remarks or "").strip() or None
        self._post_adjustment(adjustment, location)
        self._commit()
        return self.adjustment(adjustment.id)

    def reject_adjustment(self, adjustment_id: int, data: AdjustmentDecision) -> AdjustmentDetail:
        if not data.remarks or not data.remarks.strip():
            raise _err("remarks", "Say why the adjustment is rejected.")
        adjustment, _ = self._waiting(adjustment_id)
        at = now()
        adjustment.status = "Rejected"
        adjustment.decided_at = at
        adjustment.decided_by_user_id = self._actor.id
        adjustment.decision_remarks = data.remarks.strip()
        adjustment.updated_at = at
        adjustment.updated_by_user_id = self._actor.id
        self._commit()
        return self.adjustment(adjustment.id)

    def _waiting(self, adjustment_id: int) -> tuple[StockAdjustment, Location]:
        adjustment = self._db.get(StockAdjustment, adjustment_id)
        location = None if adjustment is None else self._db.get(Location, adjustment.location_id)
        if (
            adjustment is None
            or location is None
            or (self._actor.branch_ids is not None and location.branch_id not in self._actor.branch_ids)
        ):
            raise NotFound("Adjustment not found.")
        if adjustment.status != "Pending approval":
            raise Conflict(
                f"Adjustment {adjustment.adjustment_no} is {adjustment.status.lower()}, not waiting for approval."
            )
        return adjustment, location

    def _post_adjustment(self, adjustment: StockAdjustment, location: Location) -> None:
        """Moves the stock of every line through the ledger and marks the adjustment Posted."""
        at = now()
        company_id = company_of_branch(self._db, location.branch_id)
        ledger = StockLedger(self._db, company_id=company_id, user_id=self._actor.id, at=at)
        rows = self._db.scalars(
            select(StockAdjustmentLine)
            .where(StockAdjustmentLine.stock_adjustment_id == adjustment.id)
            .order_by(StockAdjustmentLine.id)
        ).all()
        for index, row in enumerate(rows):
            item = stock_item(self._db, self._actor, row.item_id, f"lines[{index}].itemId")
            pending = json.loads(row.serial_data) if row.serial_data else {}
            numbers: list[str] = pending.get("numbers") or []
            batch = pending.get("batch") or {}
            serial_ids: list[int] = pending.get("ids") or []
            document = Source("STOCK_ADJUSTMENT", adjustment.id, adjustment.adjustment_no, row.id)
            if row.qty_change > 0:
                if row.stock_lot_id is not None:
                    lot = self._db.get(StockLot, row.stock_lot_id)
                    assert lot is not None  # checked when the adjustment was made
                    added: list[int] = []
                    if item.is_serialized:
                        field = f"lines[{index}].serialNumbers"
                        numbers = serials.clean_numbers(item, row.qty_change, numbers, field)
                        created = serials.create(self._db, item, lot, location.id, numbers, self._actor.id, at)
                        added = [s.id for s in created]
                    ledger.put(lot, location.id, row.bin_id, row.qty_change, "ADJUST_IN", document, added)
                else:
                    cost = row.unit_cost
                    if cost is None:
                        cost = item.standard_cost or item.last_purchase_cost or ZERO
                    lot = ledger.receive(
                        item=item,
                        location_id=location.id,
                        bin_id=row.bin_id,
                        quantity=row.qty_change,
                        unit_cost=cost,
                        source_type="Adjustment",
                        grn_no=adjustment.adjustment_no,
                        grn_date=adjustment.adjustment_date,
                        movement="ADJUST_IN",
                        source=document,
                        stock_adjustment_id=adjustment.id,
                        remarks=row.remarks,
                        serial_numbers=numbers or None,
                        serial_field=f"lines[{index}].serialNumbers",
                        batch_no=batch.get("no"),
                        expiry_date=date.fromisoformat(batch["expiry"]) if batch.get("expiry") else None,
                    )
                    row.stock_lot_id = lot.id
                row.unit_cost = lot.unit_cost
            else:
                taken = ledger.take(
                    item=item,
                    location_id=location.id,
                    bin_id=row.bin_id,
                    quantity=-row.qty_change,
                    movement="ADJUST_OUT",
                    source=document,
                    lot_id=row.stock_lot_id,
                    location_label=location.name,
                    serial_ids=serial_ids or None,
                )
                value = sum((p.quantity * p.lot.unit_cost for p in taken), ZERO)
                row.unit_cost = (value / -row.qty_change).quantize(_COST)
            row.serial_data = None
        adjustment.status = "Posted"
        adjustment.posted_at = at
        adjustment.posted_by_user_id = self._actor.id
        # The adjustment's stock value goes to the ledger when its stock moves (on save, or on approval).
        post_stock(self._db, company_id=company_of_branch(self._db, location.branch_id),
                   document_type="STOCK_ADJUSTMENT", document_id=adjustment.id,
                   journal_date=adjustment.adjustment_date, reference=adjustment.adjustment_no,
                   user_id=self._actor.id)  # fmt: skip

    def _estimated_cost(self, item: Item, location_id: int, line: Any) -> Decimal:
        """Cost per unit an adjustment line is expected to move (for the approval limit, and on screen while it
        waits): a named batch's cost; for a new batch the cost given, else the item's; for a removal without a
        batch, the average cost of the item's stock at the location. line: AdjustmentLineIn or the saved line."""
        if line.stock_lot_id is not None:
            lot = self._db.get(StockLot, line.stock_lot_id)
            if lot is not None:
                return Decimal(lot.unit_cost)
        if line.qty_change > 0 and line.unit_cost is not None:
            return Decimal(line.unit_cost)
        if line.qty_change < 0:
            qty, value = self._db.execute(
                select(func.sum(LotBalance.qty_on_hand), func.sum(LotBalance.qty_on_hand * StockLot.unit_cost))
                .join(StockLot, StockLot.id == LotBalance.stock_lot_id)
                .where(
                    LotBalance.item_id == item.id,
                    LotBalance.location_id == location_id,
                    LotBalance.qty_on_hand > 0,
                )
            ).one()
            if qty:
                return Decimal(value) / Decimal(qty)
        return Decimal(item.standard_cost or item.last_purchase_cost or ZERO)

    def _check_available(
        self, item: Item, location: Location, bin_id: int | None, lot_id: int | None, quantity: Decimal, index: int
    ) -> None:
        """A removal waiting for approval must at least be possible now (the ledger checks it again on approval)."""
        statement = select(func.coalesce(func.sum(LotBalance.qty_on_hand), 0)).where(
            LotBalance.item_id == item.id, LotBalance.location_id == location.id
        )
        if bin_id is not None:
            statement = statement.where(LotBalance.bin_id == bin_id)
        else:
            statement = statement.where(not_blocked())
        if lot_id is not None:
            statement = statement.where(LotBalance.stock_lot_id == lot_id)
        available = Decimal(self._db.scalar(statement) or 0)
        if available < quantity:
            where = "in that rack or batch" if bin_id is not None or lot_id is not None else f"at {location.name}"
            raise _err(
                f"lines[{index}].quantity",
                f"Only {available.normalize():f} of {item.item_code} {where}; can't remove {quantity.normalize():f}.",
            )

    def adjustments(self, query: AdjustmentQuery) -> Page[AdjustmentListItem]:
        statement = self._adjustment_select().where(visible_location(self._actor))
        if query.status is not None:
            statement = statement.where(StockAdjustment.status == query.status)
        if query.branch_id is not None:
            statement = statement.where(Location.branch_id == query.branch_id)
        if query.location_id is not None:
            statement = statement.where(StockAdjustment.location_id == query.location_id)
        if query.from_date is not None:
            statement = statement.where(StockAdjustment.adjustment_date >= query.from_date)
        if query.to_date is not None:
            statement = statement.where(StockAdjustment.adjustment_date <= query.to_date)
        if query.search:
            statement = statement.where(StockAdjustment.adjustment_no.contains(query.search.strip(), autoescape=True))
        statement = order_by_sort(
            statement,
            query.sort,
            {"adjustmentDate": StockAdjustment.adjustment_date, "adjustmentNo": StockAdjustment.adjustment_no},
            default="-adjustmentDate",
            tiebreaker=StockAdjustment.id.desc(),
        )
        return paginate(self._db, statement, query, AdjustmentListItem)

    def adjustment(self, adjustment_id: int) -> AdjustmentDetail:
        header = (
            self._db.execute(
                self._adjustment_select()
                .add_columns(
                    StockAdjustment.remarks,
                    StockAdjustment.decided_at,
                    StockAdjustment.decision_remarks,
                    self._decider.username.label("decided_by"),
                )
                .outerjoin(self._decider, self._decider.id == StockAdjustment.decided_by_user_id)
                .where(StockAdjustment.id == adjustment_id, visible_location(self._actor))
            )
            .mappings()
            .first()
        )
        if header is None:
            raise NotFound("Adjustment not found.")
        lines = [
            AdjustmentLineOut.model_validate(row)
            for row in self._db.execute(
                select(
                    StockAdjustmentLine.id,
                    StockAdjustmentLine.item_id,
                    Item.item_code,
                    Item.description.label("item_description"),
                    Uom.code.label("uom_code"),
                    StockAdjustmentLine.qty_change,
                    Bin.code.label("bin_code"),
                    StockAdjustmentLine.unit_cost,
                    StockAdjustmentLine.remarks,
                )
                .join(Item, Item.id == StockAdjustmentLine.item_id)
                .join(Uom, Uom.id == Item.uom_id)
                .outerjoin(Bin, Bin.id == StockAdjustmentLine.bin_id)
                .where(StockAdjustmentLine.stock_adjustment_id == adjustment_id)
                .order_by(StockAdjustmentLine.id)
            ).mappings()
        ]
        batches = self._batches("STOCK_ADJUSTMENT", adjustment_id, incoming_only=False)
        estimated = None
        if header["status"] == "Pending approval":
            estimated = ZERO
            for row in self._db.scalars(
                select(StockAdjustmentLine).where(StockAdjustmentLine.stock_adjustment_id == adjustment_id)
            ):
                item = self._db.get(Item, row.item_id)
                assert item is not None
                cost = self._estimated_cost(item, header["location_id"], row)
                estimated += (row.qty_change * cost).quantize(_VALUE)
        return AdjustmentDetail.model_validate(
            {
                **header,
                "lines": lines,
                "batches": batches,
                "value_change": sum((b.value for b in batches), ZERO),
                "estimated_value": estimated,
            }
        )

    def _adjustment_select(self) -> Select[*tuple[Any, ...]]:
        requester, self._decider = aliased(AppUser), aliased(AppUser)
        totals = (
            select(
                StockAdjustmentLine.stock_adjustment_id,
                func.count(StockAdjustmentLine.id).label("line_count"),
                func.sum(case((StockAdjustmentLine.qty_change > 0, StockAdjustmentLine.qty_change), else_=0)).label(
                    "qty_in"
                ),
                func.sum(case((StockAdjustmentLine.qty_change < 0, -StockAdjustmentLine.qty_change), else_=0)).label(
                    "qty_out"
                ),
            )
            .group_by(StockAdjustmentLine.stock_adjustment_id)
            .subquery()
        )
        return (
            select(
                StockAdjustment.id,
                StockAdjustment.adjustment_no,
                StockAdjustment.adjustment_date,
                StockAdjustment.location_id,
                Location.name.label("location_name"),
                Branch.name.label("branch_name"),
                LookupValue.label.label("reason"),
                func.coalesce(totals.c.line_count, 0).label("line_count"),
                func.coalesce(totals.c.qty_in, 0).label("qty_in"),
                func.coalesce(totals.c.qty_out, 0).label("qty_out"),
                StockAdjustment.status,
                requester.username.label("requested_by"),
                AppUser.username.label("posted_by"),
                StockAdjustment.posted_at,
            )
            .join(Location, Location.id == StockAdjustment.location_id)
            .join(Branch, Branch.id == Location.branch_id)
            .join(LookupValue, LookupValue.id == StockAdjustment.reason_lookup_id)
            .outerjoin(AppUser, AppUser.id == StockAdjustment.posted_by_user_id)
            .outerjoin(requester, requester.id == StockAdjustment.created_by_user_id)
            .outerjoin(totals, totals.c.stock_adjustment_id == StockAdjustment.id)
        )

    # ================================================================ helpers

    def _batches(self, document_type: str, document_id: int, *, incoming_only: bool) -> list[BatchMoved]:
        statement = (
            select(
                StockMove.source_line_id.label("line_id"),
                StockMove.stock_lot_id,
                StockLot.lot_no,
                StockLot.grn_no,
                StockLot.grn_date,
                Bin.code.label("bin_code"),
                StockMove.quantity,
                StockMove.unit_cost,
                StockMove.value,
            )
            .join(StockLot, StockLot.id == StockMove.stock_lot_id)
            .outerjoin(Bin, Bin.id == StockMove.bin_id)
            .where(StockMove.source_document_type == document_type, StockMove.source_document_id == document_id)
            .order_by(StockMove.source_line_id, StockMove.id)
        )
        if incoming_only:
            statement = statement.where(StockMove.quantity > 0)
        return [
            BatchMoved.model_validate({**row, "unit_cost": row["unit_cost"] or ZERO, "value": row["value"] or ZERO})
            for row in self._db.execute(statement).mappings()
        ]

    def unit_factor(self, item: Item, uom_id: int | None, field: str) -> Decimal:
        """Stock units in one received unit."""
        if uom_id is None or uom_id == item.uom_id:
            return Decimal(1)

        def find(item_id: int | None, from_uom: int, to_uom: int) -> Decimal | None:
            return self._db.scalar(
                select(UomConversion.factor).where(
                    UomConversion.is_active,
                    UomConversion.from_uom_id == from_uom,
                    UomConversion.to_uom_id == to_uom,
                    UomConversion.item_id.is_(None) if item_id is None else UomConversion.item_id == item_id,
                )
            )

        for item_id in (item.id, None):
            factor = find(item_id, uom_id, item.uom_id)
            if factor:
                return Decimal(factor)
            reverse = find(item_id, item.uom_id, uom_id)
            if reverse:
                return Decimal(1) / Decimal(reverse)
        raise _err(field, f"There is no conversion from that unit to {item.item_code}'s stock unit. Add one first.")

    def _check_lot(self, lot_id: int | None, item: Item, field: str) -> None:
        if lot_id is None:
            return
        lot = self._db.get(StockLot, lot_id)
        if lot is None or lot.item_id != item.id:
            raise _err(field, f"That batch is not a batch of {item.item_code}.")

    @staticmethod
    def _not_future(day: date, field: str) -> None:
        if day > today():
            raise _err(field, "The date can't be in the future.")

    def _commit(self) -> None:
        try:
            self._db.flush()
            self._db.commit()
        except IntegrityError as error:
            self._db.rollback()
            # Stock went below zero (CHECK) or a document number clashed: someone posted at the same time.
            raise Conflict("Stock changed while this was being saved. Check the quantities and try again.") from error
