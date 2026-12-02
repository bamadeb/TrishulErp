"""Stock value in the ledger (perpetual): each stock document posts the value of the stock it moved.

The stock ledger (inv.stock_move) already writes every movement with its value at GRN batch cost, signed (+ in,
- out). After a document's movements are saved, post_stock() sums them per ledger and posts:

  GRN                 Dr Stock                       Cr Goods received not invoiced (GRNI)
  Delivery, direct    Dr Cost of goods sold          Cr Stock
    stock invoice
  Adjustment / count  Dr Stock (gain)                Cr Stock adjustment       (a loss the other way round)
  Issue to a service  Dr Cost of goods sold          Cr Stock
    call
  Internal issue /    Dr Stock adjustment            Cr Stock
    samples
  Sales return        Dr Stock                       Cr Cost of goods sold     (customer credit note)

The stock and COGS ledgers come from the item's category when it has its own, else the company default; lines
carry the branch of the location and the item's brand. A cancelled document's stock journal is reversed
(reverse_stock), since cancelling puts the same batches back at the same cost.

Not posted: transfers between branches of one company and bin moves (stock stays in the company at the same
value), defective returns (not stock), purchase returns (posted with the supplier credit note, step 2.4) and
opening stock (part of the opening balances at go-live, Phase 4).
"""

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import NamedTuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from trishul_api.db.models import (
    AccountRole,
    Company,
    Item,
    Journal,
    JournalJournalType,
    Location,
    MovementType,
    StockMove,
)
from trishul_api.modules.acc.posting import ZERO, AccountResolver, Line, PostingService


class _Rule(NamedTuple):
    other_role: AccountRole
    other_kind: str | None  # item category ledger kind for the other side (cogs), or None for a plain role
    label: str


# movement code -> the ledger opposite Stock
RULES: dict[str, _Rule] = {
    "GRN": _Rule("GRNI", None, "Goods received"),
    "SALE": _Rule("COGS", "cogs", "Cost of goods sold"),
    "ADJUST_IN": _Rule("STOCK_ADJUSTMENT", None, "Stock adjustment"),
    "ADJUST_OUT": _Rule("STOCK_ADJUSTMENT", None, "Stock adjustment"),
    "ISSUE_SERVICE": _Rule("COGS", "cogs", "Parts issued to service calls"),
    "ISSUE_INTERNAL": _Rule("STOCK_ADJUSTMENT", None, "Internal issue"),
    "SALES_RETURN": _Rule("COGS", "cogs", "Sales return"),
}

JOURNAL_TYPE: JournalJournalType = "Stock"


def stock_source(document_type: str) -> str:
    """The journal source type for a document's stock value, e.g. STOCK:GRN."""
    return f"STOCK:{document_type}"


def post_stock(
    db: Session,
    *,
    company_id: int,
    document_type: str,
    document_id: int,
    journal_date: date,
    reference: str | None,
    user_id: int | None,
) -> Journal | None:
    """Post the value of a document's stock movements (once; a second call does nothing)."""
    posting = PostingService(db, user_id)
    if not posting.is_posting(company_id, journal_date):
        return None
    source = stock_source(document_type)
    if db.scalar(
        select(Journal.id).where(
            Journal.source_document_type == source,
            Journal.source_document_id == document_id,
            Journal.reversed_journal_id.is_(None),
        )
    ):
        return None
    moves = db.execute(
        select(StockMove.value, MovementType.code, Item.category_id, Item.principal_id, Location.branch_id)
        .join(MovementType, MovementType.id == StockMove.movement_type_id)
        .join(Item, Item.id == StockMove.item_id)
        .join(Location, Location.id == StockMove.location_id)
        .where(
            StockMove.company_id == company_id,
            StockMove.source_document_type == document_type,
            StockMove.source_document_id == document_id,
        )
    ).all()
    acc: AccountResolver = posting.accounts(company_id)
    # (ledger, branch, brand) -> signed amount, debit positive
    sums: dict[tuple[int, int | None, int | None], Decimal] = defaultdict(lambda: ZERO)
    branch_of_document: int | None = None
    for value, code, category_id, principal_id, branch_id in moves:
        rule = RULES.get(code)
        if rule is None or not value:
            continue
        branch_of_document = branch_of_document or branch_id
        stock_ledger = acc.for_category(category_id, "stock", "STOCK")
        other_ledger = (
            acc.for_category(category_id, rule.other_kind, rule.other_role)
            if rule.other_kind
            else acc.role(rule.other_role)
        )
        amount = Decimal(value)  # + stock came in (Dr Stock), - stock went out (Cr Stock)
        sums[(stock_ledger, branch_id, principal_id)] += amount
        sums[(other_ledger, branch_id, principal_id)] -= amount
    lines = [
        Line.dr(ledger, amount, branch_id=branch, principal_id=brand)
        for (ledger, branch, brand), amount in sums.items()
        if amount
    ]
    if not lines:
        return None
    return posting.post(
        company_id=company_id,
        journal_date=journal_date,
        journal_type=JOURNAL_TYPE,
        source_type=source,
        source_id=document_id,
        branch_id=branch_of_document,
        narration=f"Stock value: {reference or document_type}",
        lines=lines,
    )


def reverse_stock(
    db: Session, *, company_id: int, document_type: str, document_id: int, on: date, user_id: int | None
) -> None:
    """A cancelled document puts its batches back at the same cost: its stock journal is reversed. A company that
    has never posted (no accounting start date) has nothing to reverse."""
    if db.scalar(select(Company.accounting_start_date).where(Company.id == company_id)) is None:
        return
    PostingService(db, user_id).reverse(
        source_type=stock_source(document_type), source_id=document_id, on=on, narration="Cancelled: stock back"
    )
