"""What purchase documents post to the ledger (called by the purchase services inside their own transaction).

  Supplier invoice   Cr Trade Creditors (supplier) = total (less TDS, which goes to TDS payable)
                     Dr per line:
                       billed from a GRN line: Goods received not invoiced at the GRN line's landed value (what
                         the GRN put there, freight share included); the difference to Purchases (the item
                         category's purchase ledger) - the invoice's own freight goes to Freight inward, so
                         capitalised freight and billed freight net off
                       billed from an order line not yet received: GRNI (the GRN will clear it)
                       direct: the line's expense ledger if set, else the item category's purchase ledger, else
                         Purchases
                     Dr Freight inward (other charges), Dr input CGST / SGST / IGST / Cess, Dr (or Cr) Round off
  Payment            Dr Trade Creditors (supplier) = amount + TDS  /  Cr the bank or cash account, Cr TDS payable
  Credit note        Dr Trade Creditors (supplier) = total  /  Cr input GST (credit reversed)
                       purchase return: Cr Stock at the batch cost of the goods sent back (the stock ledger's
                         value), the rest of the taxable value to Purchases
                       price difference, damage, other: Cr Purchases (item category ledger)

Allocations (payment or credit note against invoices) change nothing in the ledger: both sides are already on the
supplier's account. A company that is not posting yet posts nothing.
"""

from collections import defaultdict
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trishul_api.db.models import (
    BankAccount,
    Branch,
    DebitNote,
    DebitNoteLine,
    GrnLine,
    Item,
    Journal,
    StockMove,
    Supplier,
    SupplierInvoice,
    SupplierInvoiceLine,
    SupplierPayment,
)
from trishul_api.modules.acc.posting import ZERO, AccountResolver, Line, PostingError, PostingService, money

SUPPLIER_INVOICE = "SUPPLIER_INVOICE"
SUPPLIER_PAYMENT = "SUPPLIER_PAYMENT"
SUPPLIER_CREDIT_NOTE = "SUPPLIER_CREDIT_NOTE"


def _company(db: Session, branch_id: int) -> int:
    return int(db.scalar(select(Branch.company_id).where(Branch.id == branch_id)))  # type: ignore[arg-type]


def _supplier_name(db: Session, supplier_id: int) -> str:
    return db.scalar(select(Supplier.name).where(Supplier.id == supplier_id)) or ""


def _purchase_ledger(acc: AccountResolver, category_id: int | None) -> int:
    return acc.for_category(category_id, "purchase", "PURCHASES")


def _grn_value(db: Session, grn_line_id: int, quantity: Decimal, grn_cost: Decimal | None) -> Decimal:
    """What the GRN put into GRNI for this quantity of the line: its landed value (supplier price plus its share
    of the receipt's freight and charges, as the stock ledger valued it), pro rata; the supplier price when the
    stock ledger has no value for it."""
    grn_line = db.get(GrnLine, grn_line_id)
    if grn_line is not None and grn_line.qty_accepted:
        landed = db.scalar(
            select(func.sum(StockMove.value)).where(
                StockMove.source_document_type == "GRN",
                StockMove.source_document_id == grn_line.grn_id,
                StockMove.source_line_id == grn_line.id,
            )
        )
        if landed:
            return money(Decimal(landed) * quantity / grn_line.qty_accepted)
    return money(quantity * (grn_cost or ZERO))


def post_supplier_invoice(db: Session, invoice: SupplierInvoice, user_id: int | None) -> Journal | None:
    company_id = _company(db, invoice.branch_id)
    posting = PostingService(db, user_id)
    if not posting.is_posting(company_id, invoice.supplier_invoice_date):
        return None
    acc = posting.accounts(company_id)
    dims = {"branch_id": invoice.branch_id, "principal_id": invoice.principal_id}
    debits: dict[int, Decimal] = defaultdict(lambda: ZERO)
    rows = db.execute(
        select(SupplierInvoiceLine, GrnLine.unit_cost, Item.category_id)
        .outerjoin(GrnLine, GrnLine.id == SupplierInvoiceLine.grn_line_id)
        .outerjoin(Item, Item.id == SupplierInvoiceLine.item_id)
        .where(SupplierInvoiceLine.supplier_invoice_id == invoice.id)
    ).all()
    for line, grn_cost, category_id in rows:
        taxable = money(line.taxable_value)
        if line.grn_line_id is not None:
            at_grn_cost = _grn_value(db, line.grn_line_id, line.quantity, grn_cost)
            debits[acc.role("GRNI")] += at_grn_cost
            debits[_purchase_ledger(acc, category_id)] += taxable - at_grn_cost  # price difference
        elif line.purchase_order_line_id is not None:
            debits[acc.role("GRNI")] += taxable
        elif line.gl_account_id is not None:
            debits[line.gl_account_id] += taxable
        else:
            debits[_purchase_ledger(acc, category_id)] += taxable
    lines = [Line.dr(ledger, amount, **dims) for ledger, amount in debits.items()]
    if invoice.other_charges:
        lines.append(Line.dr(acc.role("FREIGHT_INWARD"), invoice.other_charges, **dims))
    for component, amount in (("CGST", invoice.cgst), ("SGST", invoice.sgst), ("IGST", invoice.igst),
                              ("Cess", invoice.cess)):  # fmt: skip
        if amount:
            lines.append(Line.dr(acc.tax(component, "Input"), amount, **dims))  # type: ignore[arg-type]
    if invoice.round_off:
        lines.append(Line.dr(acc.role("ROUND_OFF"), invoice.round_off, **dims))
    tds = money(invoice.tds_amount or ZERO)
    if tds:
        lines.append(Line.cr(acc.role("TDS_PAYABLE"), tds, supplier_id=invoice.supplier_id, **dims))
    lines.append(Line.cr(acc.role("CREDITORS"), money(invoice.total) - tds, supplier_id=invoice.supplier_id, **dims))
    journal = posting.post(
        company_id=company_id,
        journal_date=invoice.supplier_invoice_date,
        journal_type="Purchase",
        source_type=SUPPLIER_INVOICE,
        source_id=invoice.id,
        branch_id=invoice.branch_id,
        narration=f"Supplier invoice {invoice.supplier_invoice_no} ({invoice.invoice_no}) - "
        f"{_supplier_name(db, invoice.supplier_id)}",
        lines=lines,
    )
    if journal is not None:
        invoice.journal_id = journal.id
    return journal


def check_payment_account(db: Session, company_id: int, bank_account_id: int, payment_mode: str) -> BankAccount:
    """The account a payment is made from: active, of the branch's company, cash for cash payments."""
    account = db.get(BankAccount, bank_account_id)
    if account is None or account.company_id != company_id or not account.is_active:
        raise PostingError(
            "Pick an active bank or cash account of this company.", errors={"bankAccountId": ["Not found."]}
        )
    if (payment_mode == "Cash") != (account.account_type == "Cash"):
        wanted = "a cash account" if payment_mode == "Cash" else "a bank account"
        raise PostingError(
            f"A {payment_mode} payment is made from {wanted}.", errors={"bankAccountId": ["Wrong account."]}
        )
    return account


def post_supplier_payment(db: Session, payment: SupplierPayment, user_id: int | None) -> Journal | None:
    company_id = _company(db, payment.branch_id)
    posting = PostingService(db, user_id)
    if not posting.is_posting(company_id, payment.payment_date):
        return None
    if payment.bank_account_id is None and payment.payment_mode == "Cash":
        payment.bank_account_id = db.scalar(
            select(BankAccount.id).where(
                BankAccount.company_id == company_id,
                BankAccount.branch_id == payment.branch_id,
                BankAccount.account_type == "Cash",
                BankAccount.is_active,
            )
        )
    if payment.bank_account_id is None:
        raise PostingError(
            "Say which bank or cash account the payment was made from."
            + (" The branch has no cash account: add one in Accounts > Bank and cash accounts."
               if payment.payment_mode == "Cash" else ""),
            errors={"bankAccountId": ["Required."]},
        )  # fmt: skip
    account = check_payment_account(db, company_id, payment.bank_account_id, payment.payment_mode)
    acc = posting.accounts(company_id)
    tds = money(payment.tds_deducted or ZERO)
    party = {"supplier_id": payment.supplier_id, "branch_id": payment.branch_id}
    lines = [
        Line.dr(acc.role("CREDITORS"), money(payment.amount) + tds, **party),
        Line.cr(account.gl_account_id, payment.amount, branch_id=payment.branch_id),
    ]
    if tds:
        lines.append(Line.cr(acc.role("TDS_PAYABLE"), tds, **party))
    journal = posting.post(
        company_id=company_id,
        journal_date=payment.payment_date,
        journal_type="Payment",
        source_type=SUPPLIER_PAYMENT,
        source_id=payment.id,
        branch_id=payment.branch_id,
        narration=f"Payment {payment.payment_no} - {_supplier_name(db, payment.supplier_id)} ({payment.payment_mode})",
        lines=lines,
    )
    if journal is not None:
        payment.journal_id = journal.id
    return journal


def post_credit_note(db: Session, note: DebitNote, user_id: int | None) -> Journal | None:
    assert note.branch_id is not None
    company_id = _company(db, note.branch_id)
    posting = PostingService(db, user_id)
    if not posting.is_posting(company_id, note.note_date):
        return None
    acc = posting.accounts(company_id)
    dims = {"branch_id": note.branch_id}
    credits: dict[int, Decimal] = defaultdict(lambda: ZERO)
    stock_value = ZERO
    if note.note_type == "Purchase return":
        # The goods left at their batch cost (negative values in the stock ledger).
        for value, category_id in db.execute(
            select(StockMove.value, Item.category_id)
            .join(Item, Item.id == StockMove.item_id)
            .where(StockMove.source_document_type == SUPPLIER_CREDIT_NOTE, StockMove.source_document_id == note.id)
        ).all():
            out = -money(value or ZERO)
            credits[acc.for_category(category_id, "stock", "STOCK")] += out
            stock_value += out
    note_lines = db.execute(
        select(DebitNoteLine.taxable_value, Item.category_id)
        .outerjoin(Item, Item.id == DebitNoteLine.item_id)
        .where(DebitNoteLine.debit_note_id == note.id)
    ).all()
    rest = money(note.taxable_value) - stock_value  # the part of the taxable value not explained by stock cost
    if note.note_type == "Purchase return" or len(note_lines) == 0:
        if rest:
            credits[acc.role("PURCHASES")] += rest
    else:
        for taxable, category_id in note_lines:
            credits[_purchase_ledger(acc, category_id)] += money(taxable)
    lines = [Line.dr(acc.role("CREDITORS"), note.total, supplier_id=note.supplier_id, **dims)]
    lines += [Line.cr(ledger, amount, **dims) for ledger, amount in credits.items()]
    for component, amount in (("CGST", note.cgst), ("SGST", note.sgst), ("IGST", note.igst)):
        if amount:
            lines.append(Line.cr(acc.tax(component, "Input"), amount, **dims))  # type: ignore[arg-type]
    gap = (
        money(note.total)
        - money(note.taxable_value)
        - sum((money(x or ZERO) for x in (note.cgst, note.sgst, note.igst)), ZERO)
    )
    if gap:
        lines.append(Line.cr(acc.role("ROUND_OFF"), gap, **dims))
    journal = posting.post(
        company_id=company_id,
        journal_date=note.note_date,
        journal_type="Purchase",
        source_type=SUPPLIER_CREDIT_NOTE,
        source_id=note.id,
        branch_id=note.branch_id,
        narration=f"{note.note_type} {note.debit_note_no} - {_supplier_name(db, note.supplier_id)}",
        lines=lines,
    )
    if journal is not None:
        note.journal_id = journal.id
    return journal
