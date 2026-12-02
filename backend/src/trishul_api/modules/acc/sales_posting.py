"""What sales documents post to the ledger (called by the sales services inside their own transaction).

  Sales invoice   Dr Debtors (customer) = total
                  Cr Sales, per line: the item category's sales ledger, else Sales; service items and service
                     charges go to Service income
                  Cr Other charges recovered, Cr output CGST / SGST / IGST / Cess, Cr (or Dr) Round off
  Receipt         Dr the bank / cash account's ledger (+ TDS receivable when the customer deducted TDS)
                  Cr Debtors (customer); an order advance goes to Customer advance until it is used
  Advance used    Dr Customer advance / Cr Debtors (customer), when an order advance is set against an invoice
  Credit note     Dr the sales / service ledgers of the lines credited (Discount allowed for a discount note),
                  Dr output GST (split as on the invoice) / Cr Debtors (customer); goods returned to stock are
                  valued by the stock posting (Dr Stock / Cr COGS)
  Cancel / reverse  the journals above are reversed (never edited)

Stock leaving on a direct invoice is valued and posted with the other stock movements (step 2.3).
A document of a company that is not posting yet (no accounting start date, or dated before it) posts nothing.
"""

from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from trishul_api.db.models import (
    BankAccount,
    Branch,
    CreditNote,
    CreditNoteLine,
    Customer,
    CustomerAllocation,
    Item,
    Journal,
    Receipt,
    SalesInvoice,
    SalesInvoiceLine,
)
from trishul_api.modules.acc.posting import ZERO, Line, PostingError, PostingService, money

SALES_INVOICE = "SALES_INVOICE"
SALES_CREDIT_NOTE = "SALES_CREDIT_NOTE"
CUSTOMER_RECEIPT = "CUSTOMER_RECEIPT"
CUSTOMER_ALLOCATION = "CUSTOMER_ALLOCATION"


def post_sales_invoice(db: Session, invoice: SalesInvoice, user_id: int | None) -> Journal | None:
    posting = PostingService(db, user_id)
    if not posting.is_posting(invoice.company_id, invoice.invoice_date):
        return None
    acc = posting.accounts(invoice.company_id)
    dims = {"branch_id": invoice.branch_id, "principal_id": invoice.principal_id}

    revenue: dict[int, Decimal] = defaultdict(lambda: ZERO)
    rows = db.execute(
        select(SalesInvoiceLine, Item.item_type, Item.category_id)
        .outerjoin(Item, Item.id == SalesInvoiceLine.item_id)
        .where(SalesInvoiceLine.sales_invoice_id == invoice.id)
        .order_by(SalesInvoiceLine.line_no)
    ).all()
    for line, item_type, category_id in rows:
        if item_type == "Service" or (line.item_id is None and line.service_charge_id is not None):
            ledger = acc.for_category(category_id, "sales", "SERVICE_INCOME")
        elif line.item_id is None:
            ledger = acc.role("SALES")
        else:
            ledger = acc.for_category(category_id, "sales", "SALES")
        revenue[ledger] += money(line.taxable_value)
    # Line rounding may differ from the invoice's taxable value by a paisa: the largest revenue line takes it.
    if revenue:
        gap = money(invoice.taxable_value) - sum(revenue.values(), ZERO)
        revenue[max(revenue, key=lambda k: revenue[k])] += gap
    elif invoice.taxable_value:
        revenue[acc.role("SALES")] = money(invoice.taxable_value)

    customer = db.scalar(select(Customer.name).where(Customer.id == invoice.customer_id)) or ""
    lines = [Line.dr(acc.role("DEBTORS"), invoice.total, customer_id=invoice.customer_id, **dims)]
    lines += [Line.cr(ledger, amount, **dims) for ledger, amount in revenue.items()]
    if invoice.other_charges:
        lines.append(Line.cr(acc.role("OTHER_CHARGES_INCOME"), invoice.other_charges, **dims))
    for component, amount in (("CGST", invoice.cgst), ("SGST", invoice.sgst), ("IGST", invoice.igst),
                              ("Cess", invoice.cess)):  # fmt: skip
        if amount:
            lines.append(Line.cr(acc.tax(component, "Output"), amount, **dims))  # type: ignore[arg-type]
    if invoice.round_off:
        lines.append(Line.cr(acc.role("ROUND_OFF"), invoice.round_off, **dims))
    journal = posting.post(
        company_id=invoice.company_id,
        journal_date=invoice.invoice_date,
        journal_type="Sales",
        source_type=SALES_INVOICE,
        source_id=invoice.id,
        branch_id=invoice.branch_id,
        narration=f"Sales invoice {invoice.invoice_no} - {customer}",
        lines=lines,
    )
    if journal is not None:
        invoice.journal_id = journal.id
    return journal


def reverse_sales_invoice(
    db: Session, invoice: SalesInvoice, allocation_ids: list[int], on: date, user_id: int | None
) -> None:
    """On cancellation: the invoice's journal and those of the advances that had been set against it."""
    for allocation_id in allocation_ids:
        reverse_allocation(db, allocation_id, on, user_id)
    if invoice.journal_id is not None:
        PostingService(db, user_id).reverse(
            source_type=SALES_INVOICE, source_id=invoice.id, on=on, narration=f"Invoice {invoice.invoice_no} cancelled"
        )


def check_receipt_account(db: Session, company_id: int, bank_account_id: int, payment_mode: str) -> BankAccount:
    """The account a receipt goes into: active, of the branch's company, cash for cash receipts."""
    account = db.get(BankAccount, bank_account_id)
    if account is None or account.company_id != company_id or not account.is_active:
        raise PostingError(
            "Pick an active bank or cash account of this company.", errors={"bankAccountId": ["Not found."]}
        )
    if (payment_mode == "Cash") != (account.account_type == "Cash"):
        wanted = "a cash account" if payment_mode == "Cash" else "a bank account"
        raise PostingError(
            f"A {payment_mode} receipt goes into {wanted}.", errors={"bankAccountId": ["Wrong account."]}
        )
    return account


def post_receipt(db: Session, receipt: Receipt, user_id: int | None) -> Journal | None:
    company_id = int(db.scalar(select(Branch.company_id).where(Branch.id == receipt.branch_id)))  # type: ignore[arg-type]
    posting = PostingService(db, user_id)
    if not posting.is_posting(company_id, receipt.receipt_date):
        return None
    if receipt.bank_account_id is None and receipt.payment_mode == "Cash":
        # A cash receipt without an account goes into its branch's cash account.
        receipt.bank_account_id = db.scalar(
            select(BankAccount.id).where(
                BankAccount.company_id == company_id,
                BankAccount.branch_id == receipt.branch_id,
                BankAccount.account_type == "Cash",
                BankAccount.is_active,
            )
        )
    if receipt.bank_account_id is None:
        raise PostingError(
            "Say which bank or cash account the money went into."
            + (" The branch has no cash account: add one in Accounts > Bank and cash accounts."
               if receipt.payment_mode == "Cash" else ""),
            errors={"bankAccountId": ["Required."]},
        )  # fmt: skip
    account = check_receipt_account(db, company_id, receipt.bank_account_id, receipt.payment_mode)
    acc = posting.accounts(company_id)
    party = {"customer_id": receipt.customer_id, "branch_id": receipt.branch_id}
    credit_role = "CUSTOMER_ADVANCE" if receipt.receipt_type == "Order advance" else "DEBTORS"
    lines = [Line.dr(account.gl_account_id, receipt.amount, branch_id=receipt.branch_id)]
    if receipt.tds_deducted:
        lines.append(Line.dr(acc.role("TDS_RECEIVABLE"), receipt.tds_deducted, **party))
    lines.append(Line.cr(acc.role(credit_role), receipt.amount + (receipt.tds_deducted or ZERO), **party))  # type: ignore[arg-type]
    customer = db.scalar(select(Customer.name).where(Customer.id == receipt.customer_id)) or ""
    journal = posting.post(
        company_id=company_id,
        journal_date=receipt.receipt_date,
        journal_type="Receipt",
        source_type=CUSTOMER_RECEIPT,
        source_id=receipt.id,
        branch_id=receipt.branch_id,
        narration=f"{receipt.receipt_type} {receipt.receipt_no} - {customer} ({receipt.payment_mode})",
        lines=lines,
    )
    if journal is not None:
        receipt.journal_id = journal.id
    return journal


def post_allocation(db: Session, allocation: CustomerAllocation, user_id: int | None) -> Journal | None:
    """Only an order advance moves in the ledger when used: Customer advance -> Debtors. Other receipts were
    credited to Debtors already, so setting them against an invoice changes nothing there."""
    if allocation.receipt_id is None or allocation.sales_invoice_id is None:
        return None
    receipt = db.get(Receipt, allocation.receipt_id)
    invoice = db.get(SalesInvoice, allocation.sales_invoice_id)
    if receipt is None or invoice is None or receipt.receipt_type != "Order advance" or receipt.journal_id is None:
        return None
    posting = PostingService(db, user_id)
    acc = posting.accounts(invoice.company_id)
    party = {"customer_id": receipt.customer_id, "branch_id": invoice.branch_id}
    return posting.post(
        company_id=invoice.company_id,
        journal_date=allocation.allocated_on,
        journal_type="Receipt",
        source_type=CUSTOMER_ALLOCATION,
        source_id=allocation.id,
        branch_id=invoice.branch_id,
        narration=f"Advance {receipt.receipt_no} set against {invoice.invoice_no}",
        lines=[
            Line.dr(acc.role("CUSTOMER_ADVANCE"), allocation.amount, **party),
            Line.cr(acc.role("DEBTORS"), allocation.amount, **party),
        ],
    )


def reverse_allocation(db: Session, allocation_id: int, on: date, user_id: int | None) -> None:
    """Only an order advance that is in the ledger posted anything when it was set against an invoice."""
    receipt = db.scalar(
        select(Receipt)
        .join(CustomerAllocation, CustomerAllocation.receipt_id == Receipt.id)
        .where(CustomerAllocation.id == allocation_id)
    )
    if receipt is None or receipt.receipt_type != "Order advance" or receipt.journal_id is None:
        return
    PostingService(db, user_id).reverse(source_type=CUSTOMER_ALLOCATION, source_id=allocation_id, on=on)


def post_customer_credit_note(db: Session, note: CreditNote, user_id: int | None) -> Journal | None:
    """A credit note against an invoice: the lines' revenue and GST come back off the customer."""
    if note.sales_invoice_id is None:
        return None
    invoice = db.get(SalesInvoice, note.sales_invoice_id)
    if invoice is None:
        return None
    posting = PostingService(db, user_id)
    if not posting.is_posting(invoice.company_id, note.note_date):
        return None
    acc = posting.accounts(invoice.company_id)
    dims = {"branch_id": invoice.branch_id, "principal_id": note.principal_id}
    revenue: dict[int, Decimal] = defaultdict(lambda: ZERO)
    rows = db.execute(
        select(CreditNoteLine, SalesInvoiceLine.service_charge_id, Item.item_type, Item.category_id)
        .outerjoin(SalesInvoiceLine, SalesInvoiceLine.id == CreditNoteLine.sales_invoice_line_id)
        .outerjoin(Item, Item.id == CreditNoteLine.item_id)
        .where(CreditNoteLine.credit_note_id == note.id)
    ).all()
    for line, service_charge_id, item_type, category_id in rows:
        taxable = money(line.line_total) - money(line.tax_amount)
        if note.note_type == "Discount":
            ledger = acc.role("DISCOUNT")
        elif item_type == "Service" or (line.item_id is None and service_charge_id is not None):
            ledger = acc.for_category(category_id, "sales", "SERVICE_INCOME")
        elif line.item_id is None:
            ledger = acc.role("SALES")
        else:
            ledger = acc.for_category(category_id, "sales", "SALES")
        revenue[ledger] += taxable
    tax = money(note.tax_amount)
    lines = [Line.dr(ledger, amount, **dims) for ledger, amount in revenue.items()]
    if tax:
        if invoice.igst:
            lines.append(Line.dr(acc.tax("IGST", "Output"), tax, **dims))
        else:
            half = money(tax / 2)
            lines.append(Line.dr(acc.tax("CGST", "Output"), half, **dims))
            lines.append(Line.dr(acc.tax("SGST", "Output"), tax - half, **dims))
    gap = money(note.total) - sum(revenue.values(), ZERO) - tax
    if gap:
        lines.append(Line.dr(acc.role("ROUND_OFF"), gap, **dims))
    lines.append(Line.cr(acc.role("DEBTORS"), note.total, customer_id=note.customer_id, **dims))
    customer = db.scalar(select(Customer.name).where(Customer.id == note.customer_id)) or ""
    journal = posting.post(
        company_id=invoice.company_id,
        journal_date=note.note_date,
        journal_type="Sales",
        source_type=SALES_CREDIT_NOTE,
        source_id=note.id,
        branch_id=invoice.branch_id,
        narration=f"{note.note_type} {note.credit_note_no} against {invoice.invoice_no} - {customer}",
        lines=lines,
    )
    if journal is not None:
        note.journal_id = journal.id
    return journal
