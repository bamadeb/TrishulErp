"""Customer credit notes against a sales invoice.

  Sales return      the customer sends goods back. Stock items go back into stock at the location chosen, in the
                    same GRN batches they were sold from (so their age and cost carry on), serial numbers named;
                    no more than invoiced less already returned, per invoice line.
  Price adjustment  value only (no goods): a lower price agreed after invoicing.
  Discount          value only.

Every credit note reduces what the customer owes (common.balance_of) and is set against its invoice at once,
up to what the invoice still has outstanding; any rest stays as credit on the account. Per invoice line, the
value credited never exceeds the line's taxable value. GST follows the invoice line's rate. Credit notes are
posted at once and not edited: a mistake is corrected with a new invoice or credit note. An invoice with credit
notes can't be cancelled (account_service.cancel_invoice).
"""

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import Select, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import AlreadyExists, ApiError, Conflict, NotFound
from trishul_api.common.numbering import GST_DOCUMENT_NO_MAX_LENGTH, next_document_no
from trishul_api.common.paging import order_by_sort
from trishul_api.common.schemas import Page
from trishul_api.db.models import (
    AppUser,
    Bin,
    Branch,
    CreditNote,
    CreditNoteLine,
    Customer,
    CustomerAllocation,
    DeliveryNote,
    DeliveryNoteLine,
    Item,
    Location,
    LookupType,
    LookupValue,
    SalesInvoice,
    SalesInvoiceLine,
    SerialBatch,
    StockLot,
    StockMove,
)
from trishul_api.modules.acc.sales_posting import post_customer_credit_note
from trishul_api.modules.acc.stock_posting import post_stock
from trishul_api.modules.inv.common import company_of_branch, now, rack_of, stock_location
from trishul_api.modules.inv.ledger import Source, StockLedger
from trishul_api.modules.sal.account_service import SalesAccountService
from trishul_api.modules.sal.common import ZERO, allocated_to_invoice, err, money
from trishul_api.modules.sal.credit_note_schemas import (
    CustomerCreditNoteCreate,
    CustomerCreditNoteDetail,
    CustomerCreditNoteLineOut,
    CustomerCreditNoteListItem,
    CustomerCreditNoteQuery,
    ReturnableInvoice,
    ReturnableLine,
    ReturnableSerial,
)

DOCUMENT = "SALES_CREDIT_NOTE"
RETURN = "Sales return"
RETURN_REASON = "RETURN_REASON"
#: Invoices a credit note can be made against.
CREDITABLE = ("Posted", "Part paid", "Paid")
_PRICE = Decimal("0.0001")


class _Sold:
    """What one invoice line took out of stock, per batch, less what earlier returns brought back."""

    def __init__(self) -> None:
        self.by_lot: dict[int, Decimal] = defaultdict(lambda: ZERO)
        self.order: list[int] = []  # batches in the order they were taken
        self.serials: dict[int, int] = {}  # serial id -> batch, still with the customer


class CreditNoteService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    # ------------------------------------------------------------------ what can be credited

    def returnable(self, invoice_id: int) -> ReturnableInvoice:
        invoice = self._invoice(invoice_id)
        customer = self._db.get(Customer, invoice.customer_id)
        assert customer is not None
        lines = []
        for line in self._invoice_lines(invoice.id):
            item = self._db.get(Item, line.item_id) if line.item_id is not None else None
            returned, credited = self._credited(line.id)
            sold = self._sold(invoice, line) if item is not None and item.item_type == "Stock" else _Sold()
            serial_rows = (
                self._db.execute(
                    select(SerialBatch.id, SerialBatch.serial_or_batch_no)
                    .where(SerialBatch.id.in_(list(sold.serials)))
                    .order_by(SerialBatch.serial_or_batch_no)
                ).all()
                if sold.serials
                else []
            )
            lines.append(
                ReturnableLine(
                    sales_invoice_line_id=line.id,
                    item_id=line.item_id,
                    item_code=item.item_code if item else None,
                    description=line.description,
                    is_stock=item is not None and item.item_type == "Stock",
                    is_serialized=bool(item and item.is_serialized),
                    quantity=line.quantity,
                    qty_returnable=max(line.quantity - returned, ZERO),
                    unit_price=self._net_price(line),
                    gst_pct=line.gst_pct,
                    value_creditable=max(line.taxable_value - credited, ZERO),
                    serials=[ReturnableSerial(id=sid, serial_no=no) for sid, no in serial_rows],
                )
            )
        return ReturnableInvoice(
            sales_invoice_id=invoice.id,
            invoice_no=invoice.invoice_no,
            invoice_date=invoice.invoice_date,
            customer_id=invoice.customer_id,
            customer_name=customer.name,
            branch_id=invoice.branch_id,
            location_id=invoice.location_id or self._delivery_location(invoice.id),
            lines=lines,
        )

    # ------------------------------------------------------------------ create

    def create(self, data: CustomerCreditNoteCreate) -> CustomerCreditNoteDetail:
        invoice = self._invoice(data.sales_invoice_id)
        note_date = data.note_date or date.today()
        if note_date > date.today():
            raise err("noteDate", "The date can't be in the future.")
        if note_date < invoice.invoice_date:
            raise err("noteDate", f"The credit note can't be dated before invoice {invoice.invoice_no}.")
        if data.reason_id is not None:
            self._check_reason(data.reason_id)
        is_return = data.note_type == RETURN
        by_id = {line.id: line for line in self._invoice_lines(invoice.id)}

        prepared = []
        for index, given in enumerate(data.lines):
            field = f"lines[{index}]"
            line = by_id.get(given.sales_invoice_line_id)
            if line is None:
                raise err(f"{field}.salesInvoiceLineId", f"That is not a line of invoice {invoice.invoice_no}.")
            returned, credited = self._credited(line.id)
            net = self._net_price(line)
            price = given.unit_price if given.unit_price is not None else (net if is_return else None)
            if price is None:
                raise err(f"{field}.unitPrice", "Enter the credit per unit.")
            if price > net:
                raise err(f"{field}.unitPrice", f"More than the invoiced price ({net:.2f} per unit).")
            if is_return and given.quantity > line.quantity - returned:
                raise err(
                    f"{field}.quantity",
                    f"Only {(line.quantity - returned).normalize():f} of this line can still be returned.",
                )
            if not is_return and given.quantity > line.quantity:
                raise err(f"{field}.quantity", f"Only {line.quantity.normalize():f} was invoiced on this line.")
            taxable = money(given.quantity * price)
            if taxable > line.taxable_value - credited:
                raise err(
                    f"{field}.unitPrice",
                    f"Only {max(line.taxable_value - credited, ZERO):.2f} of this line can still be credited.",
                )
            prepared.append((given, line, price, taxable))

        company_id = invoice.company_id
        note = CreditNote(
            credit_note_no=next_document_no(
                self._db,
                company_id=company_id,
                document_type=DOCUMENT,
                branch_id=invoice.branch_id,
                max_length=GST_DOCUMENT_NO_MAX_LENGTH,
            ),
            principal_id=invoice.principal_id,
            customer_id=invoice.customer_id,
            sales_invoice_id=invoice.id,
            note_date=note_date,
            note_type=data.note_type,
            reason_lookup_id=data.reason_id,
            taxable_value=ZERO,
            tax_amount=ZERO,
            total=ZERO,
            status="Posted",
            remarks=(data.remarks or "").strip() or None,
            created_by_user_id=self._actor.id,
        )
        self._db.add(note)
        self._db.flush()
        at = now()
        ledger: StockLedger | None = None
        taxable_total = tax_total = ZERO
        for index, (given, line, price, taxable) in enumerate(prepared):
            field = f"lines[{index}]"
            tax = money(taxable * line.gst_pct / 100)
            row = CreditNoteLine(
                credit_note_id=note.id,
                sales_invoice_line_id=line.id,
                item_id=line.item_id,
                quantity=given.quantity,
                unit_price=price.quantize(_PRICE),
                gst_pct=line.gst_pct,
                tax_amount=tax,
                line_total=taxable + tax,
                created_by_user_id=self._actor.id,
            )
            self._db.add(row)
            self._db.flush()
            taxable_total += taxable
            tax_total += tax
            item = self._db.get(Item, line.item_id) if line.item_id is not None else None
            if not is_return or item is None or item.item_type != "Stock":
                continue
            location_id = given.location_id or invoice.location_id or self._delivery_location(invoice.id)
            if location_id is None:
                raise err(f"{field}.locationId", "Say where the returned goods go back into stock.")
            location = stock_location(self._db, self._actor, location_id, f"{field}.locationId")
            bin_id = rack_of(self._db, location, given.bin_id, f"{field}.binId")
            row.return_location_id = location.id
            row.bin_id = bin_id
            if ledger is None:
                ledger = StockLedger(
                    self._db, company_id=company_of_branch(self._db, location.branch_id), user_id=self._actor.id, at=at
                )
            self._put_back(ledger, invoice, line, item, row, given.quantity, given.serial_ids, location.id, bin_id,
                           note, field)  # fmt: skip

        note.taxable_value = taxable_total
        note.tax_amount = tax_total
        note.total = taxable_total + tax_total
        self._db.flush()
        outstanding = invoice.total - allocated_to_invoice(self._db, invoice.id)
        amount = min(note.total, outstanding)
        if amount > 0 and invoice.status in ("Posted", "Part paid"):
            self._db.add(
                CustomerAllocation(
                    sales_invoice_id=invoice.id,
                    credit_note_id=note.id,
                    amount=amount,
                    allocated_on=note_date,
                    allocated_by_user_id=self._actor.id,
                    created_by_user_id=self._actor.id,
                )
            )
            self._db.flush()
            SalesAccountService(self._db, self._actor)._refresh_invoice(invoice.id)
        post_customer_credit_note(self._db, note, self._actor.id)
        post_stock(self._db, company_id=invoice.company_id, document_type=DOCUMENT, document_id=note.id,
                   journal_date=note_date, reference=note.credit_note_no, user_id=self._actor.id)  # fmt: skip
        try:
            self._db.flush()
            self._db.commit()
        except IntegrityError as error:
            self._db.rollback()
            raise AlreadyExists("The credit note could not be saved; try again.") from error
        return self.get(note.id)

    def _put_back(
        self,
        ledger: StockLedger,
        invoice: SalesInvoice,
        line: SalesInvoiceLine,
        item: Item,
        row: CreditNoteLine,
        quantity: Decimal,
        serial_ids: list[int] | None,
        location_id: int,
        bin_id: int | None,
        note: CreditNote,
        field: str,
    ) -> None:
        """Back into the batches the line was sold from, oldest first (or those of the serial numbers named)."""
        sold = self._sold(invoice, line)
        source = Source(DOCUMENT, note.id, note.credit_note_no, row.id)
        if sold.serials:
            chosen = list(dict.fromkeys(serial_ids or []))
            if len(chosen) != quantity or not set(chosen) <= set(sold.serials):
                raise err(
                    f"{field}.serialIds",
                    f"Choose the {quantity.normalize():f} serial numbers of {item.item_code} coming back.",
                )
            by_lot: dict[int, list[int]] = defaultdict(list)
            for serial_id in chosen:
                by_lot[sold.serials[serial_id]].append(serial_id)
            for lot_id, ids in by_lot.items():
                lot = self._db.get(StockLot, lot_id)
                assert lot is not None
                ledger.put(lot, location_id, bin_id, Decimal(len(ids)), "SALES_RETURN", source, ids)
            return
        left = quantity
        for lot_id in sold.order:
            portion = min(left, sold.by_lot[lot_id])
            if portion <= 0:
                continue
            lot = self._db.get(StockLot, lot_id)
            assert lot is not None
            ledger.put(lot, location_id, bin_id, portion, "SALES_RETURN", source)
            left -= portion
            if left <= 0:
                break
        if left > 0:
            raise ApiError(
                f"Only {(quantity - left).normalize():f} of {item.item_code} went out of stock on this invoice line, "
                "so no more can come back.",
                errors={f"{field}.quantity": ["More than was taken out of stock."]},
            )

    # ------------------------------------------------------------------ read

    def credit_notes(self, query: CustomerCreditNoteQuery) -> Page[CustomerCreditNoteListItem]:
        statement = self._select()
        if query.customer_id is not None:
            statement = statement.where(CreditNote.customer_id == query.customer_id)
        if query.branch_id is not None:
            statement = statement.where(SalesInvoice.branch_id == query.branch_id)
        if query.from_date is not None:
            statement = statement.where(CreditNote.note_date >= query.from_date)
        if query.to_date is not None:
            statement = statement.where(CreditNote.note_date <= query.to_date)
        if query.sales_invoice_id is not None:
            statement = statement.where(CreditNote.sales_invoice_id == query.sales_invoice_id)
        if query.note_type is not None:
            statement = statement.where(CreditNote.note_type == query.note_type)
        if query.search:
            term = query.search.strip()
            statement = statement.where(
                or_(
                    CreditNote.credit_note_no.contains(term, autoescape=True),
                    SalesInvoice.invoice_no.contains(term, autoescape=True),
                    Customer.name.contains(term, autoescape=True),
                )
            )
        statement = order_by_sort(
            statement,
            query.sort,
            {"noteDate": CreditNote.note_date, "total": CreditNote.total},
            default="-noteDate",
            tiebreaker=CreditNote.id.desc(),
        )
        total = self._db.scalar(select(func.count()).select_from(statement.order_by(None).subquery())) or 0
        rows = self._db.execute(statement.offset((query.page - 1) * query.page_size).limit(query.page_size))
        items = [CustomerCreditNoteListItem.model_validate(row) for row in rows.mappings()]
        return Page(items=items, total=total, page=query.page, page_size=query.page_size)

    def get(self, note_id: int) -> CustomerCreditNoteDetail:
        creator = aliased(AppUser)
        adjusted = (
            select(func.coalesce(func.sum(CustomerAllocation.amount), 0))
            .where(CustomerAllocation.credit_note_id == CreditNote.id, CustomerAllocation.is_active)
            .correlate(CreditNote)
            .scalar_subquery()
        )
        header = (
            self._db.execute(
                self._select()
                .add_columns(
                    LookupValue.label.label("reason"),
                    CreditNote.remarks,
                    creator.username.label("created_by"),
                    adjusted.label("adjusted"),
                )
                .outerjoin(LookupValue, LookupValue.id == CreditNote.reason_lookup_id)
                .outerjoin(creator, creator.id == CreditNote.created_by_user_id)
                .where(CreditNote.id == note_id)
            )
            .mappings()
            .first()
        )
        if header is None:
            raise NotFound("Credit note not found.")
        serials: dict[int, list[str]] = defaultdict(list)
        for line_id, serial_no in self._db.execute(
            select(StockMove.source_line_id, SerialBatch.serial_or_batch_no)
            .join(SerialBatch, SerialBatch.id == StockMove.serial_batch_id)
            .where(StockMove.source_document_type == DOCUMENT, StockMove.source_document_id == note_id)
            .order_by(SerialBatch.serial_or_batch_no)
        ):
            if line_id is not None:
                serials[line_id].append(serial_no)
        lines = [
            CustomerCreditNoteLineOut.model_validate({**row, "serials": serials.get(row["id"], [])})
            for row in self._db.execute(
                select(
                    CreditNoteLine.id,
                    CreditNoteLine.sales_invoice_line_id,
                    CreditNoteLine.item_id,
                    Item.item_code,
                    func.coalesce(SalesInvoiceLine.description, Item.description, "").label("description"),
                    CreditNoteLine.quantity,
                    CreditNoteLine.unit_price,
                    CreditNoteLine.gst_pct,
                    CreditNoteLine.tax_amount,
                    CreditNoteLine.line_total,
                    Location.name.label("location_name"),
                    Bin.code.label("bin_code"),
                )
                .outerjoin(Item, Item.id == CreditNoteLine.item_id)
                .outerjoin(SalesInvoiceLine, SalesInvoiceLine.id == CreditNoteLine.sales_invoice_line_id)
                .outerjoin(Location, Location.id == CreditNoteLine.return_location_id)
                .outerjoin(Bin, Bin.id == CreditNoteLine.bin_id)
                .where(CreditNoteLine.credit_note_id == note_id)
                .order_by(CreditNoteLine.id)
            ).mappings()
        ]
        return CustomerCreditNoteDetail.model_validate({**header, "lines": lines})

    def _select(self) -> Select[*tuple[Any, ...]]:
        statement = (
            select(
                CreditNote.id,
                CreditNote.credit_note_no,
                CreditNote.note_date,
                CreditNote.note_type,
                CreditNote.customer_id,
                Customer.name.label("customer_name"),
                CreditNote.sales_invoice_id,
                SalesInvoice.invoice_no,
                Branch.name.label("branch_name"),
                CreditNote.taxable_value,
                CreditNote.tax_amount,
                CreditNote.total,
                CreditNote.status,
                CreditNote.created_at,
            )
            .join(Customer, Customer.id == CreditNote.customer_id)
            .outerjoin(SalesInvoice, SalesInvoice.id == CreditNote.sales_invoice_id)
            .outerjoin(Branch, Branch.id == SalesInvoice.branch_id)
        )
        if self._actor.branch_ids is not None:
            statement = statement.where(SalesInvoice.branch_id.in_(self._actor.branch_ids))
        if self._actor.principal_ids is not None:
            statement = statement.where(CreditNote.principal_id.in_(self._actor.principal_ids))
        return statement

    # ------------------------------------------------------------------ helpers

    def _invoice(self, invoice_id: int) -> SalesInvoice:
        invoice = self._db.get(SalesInvoice, invoice_id)
        if invoice is None or not self._actor.can_use_branch(invoice.branch_id):
            raise NotFound("Sales invoice not found.")
        if invoice.status not in CREDITABLE:
            raise Conflict(f"Invoice {invoice.invoice_no} is {invoice.status.lower()}; it can't be credited.")
        return invoice

    def _invoice_lines(self, invoice_id: int) -> list[SalesInvoiceLine]:
        return list(
            self._db.scalars(
                select(SalesInvoiceLine)
                .where(SalesInvoiceLine.sales_invoice_id == invoice_id)
                .order_by(SalesInvoiceLine.line_no, SalesInvoiceLine.id)
            )
        )

    @staticmethod
    def _net_price(line: SalesInvoiceLine) -> Decimal:
        """Per unit after discount, before GST."""
        return (line.taxable_value / line.quantity).quantize(_PRICE) if line.quantity else ZERO

    def _credited(self, invoice_line_id: int) -> tuple[Decimal, Decimal]:
        """(quantity returned, taxable value credited) on posted credit notes for an invoice line."""
        returned = Decimal(
            self._db.scalar(
                select(func.coalesce(func.sum(CreditNoteLine.quantity), 0))
                .join(CreditNote, CreditNote.id == CreditNoteLine.credit_note_id)
                .where(
                    CreditNoteLine.sales_invoice_line_id == invoice_line_id,
                    CreditNote.status == "Posted",
                    CreditNote.note_type == RETURN,
                )
            )
            or 0
        )
        credited = Decimal(
            self._db.scalar(
                select(func.coalesce(func.sum(CreditNoteLine.line_total - CreditNoteLine.tax_amount), 0))
                .join(CreditNote, CreditNote.id == CreditNoteLine.credit_note_id)
                .where(CreditNoteLine.sales_invoice_line_id == invoice_line_id, CreditNote.status == "Posted")
            )
            or 0
        )
        return returned, credited

    def _sold(self, invoice: SalesInvoice, line: SalesInvoiceLine) -> _Sold:
        """Batches (and serial numbers) the line's goods left stock from: by its delivery line, or by the invoice
        itself for a direct invoice; less what credit notes have brought back since."""
        if line.delivery_note_line_id is not None:
            out = (StockMove.source_document_type == "DELIVERY_NOTE") & (
                StockMove.source_line_id == line.delivery_note_line_id
            )
            sharing = select(SalesInvoiceLine.id).where(
                SalesInvoiceLine.delivery_note_line_id == line.delivery_note_line_id
            )
        else:
            out = (
                (StockMove.source_document_type == "SALES_INVOICE")
                & (StockMove.source_document_id == invoice.id)
                & (StockMove.source_line_id == line.id)
            )
            sharing = select(SalesInvoiceLine.id).where(SalesInvoiceLine.id == line.id)
        sold = _Sold()
        for move in self._db.scalars(select(StockMove).where(out, StockMove.quantity < 0).order_by(StockMove.id)):
            assert move.stock_lot_id is not None
            if move.stock_lot_id not in sold.by_lot:
                sold.order.append(move.stock_lot_id)
            sold.by_lot[move.stock_lot_id] -= move.quantity
            if move.serial_batch_id is not None:
                sold.serials[move.serial_batch_id] = move.stock_lot_id
        back = select(CreditNoteLine.id).where(CreditNoteLine.sales_invoice_line_id.in_(sharing))
        for move in self._db.scalars(
            select(StockMove).where(
                StockMove.source_document_type == DOCUMENT, StockMove.source_line_id.in_(back), StockMove.quantity > 0
            )
        ):
            assert move.stock_lot_id is not None
            sold.by_lot[move.stock_lot_id] -= move.quantity
            if move.serial_batch_id is not None:
                sold.serials.pop(move.serial_batch_id, None)
        return sold

    def _delivery_location(self, invoice_id: int) -> int | None:
        """Where a delivery-based invoice's goods were dispatched from (its first delivery)."""
        return self._db.scalar(
            select(DeliveryNote.from_location_id)
            .join(DeliveryNoteLine, DeliveryNoteLine.delivery_note_id == DeliveryNote.id)
            .join(SalesInvoiceLine, SalesInvoiceLine.delivery_note_line_id == DeliveryNoteLine.id)
            .where(SalesInvoiceLine.sales_invoice_id == invoice_id)
            .limit(1)
        )

    def _check_reason(self, reason_id: int) -> None:
        found = self._db.scalar(
            select(LookupValue.id)
            .join(LookupType, LookupType.id == LookupValue.lookup_type_id)
            .where(LookupValue.id == reason_id, LookupType.code == RETURN_REASON, LookupValue.is_active)
        )
        if found is None:
            raise err("reasonId", "Choose a reason from the list.")
