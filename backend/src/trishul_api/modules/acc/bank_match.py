"""Matching bank statement lines with ledger entries of the bank's ledger (step 3.4).

Kept free of the voucher / cheque services so the voucher service can match a voucher made from a statement line.

A match ties statement line(s) and ledger entries that come to the same net amount: statement credit - debit equals
ledger debit - credit (the bank ledger is an asset: a debit is money in). Either side may be empty when the other
nets to zero (a ledger entry and its reversal; a bank debit and the credit that undoes it). Each matched ledger
entry gets a bank_txn row (the cleared bank book entry). A cheque behind a matched receipt / payment / voucher is
marked Cleared on the bank's date; undoing the match puts it back.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from trishul_api.common.errors import ApiError, Conflict
from trishul_api.db.models import (
    BankAccount,
    BankMatch,
    BankMatchType,
    BankStatementLine,
    BankTxn,
    Cheque,
    Company,
    GlEntry,
    Journal,
    Receipt,
    SupplierPayment,
    Voucher,
)
from trishul_api.modules.acc.cheque_register import CUSTOMER_RECEIPT, SUPPLIER_PAYMENT, VOUCHER
from trishul_api.modules.acc.common import now

ZERO = Decimal(0)
CHEQUE_CHARGES = "CHEQUE_CHARGES"
_OPEN_CHEQUE = ("In hand", "Deposited", "Issued")


def line_amount(line: BankStatementLine) -> Decimal:
    """+ = money into the bank."""
    return Decimal(line.credit or 0) - Decimal(line.debit or 0)


def entry_amount(entry: GlEntry) -> Decimal:
    """+ = money into the bank (a debit on the bank ledger)."""
    return Decimal(entry.debit or 0) - Decimal(entry.credit or 0)


def reconcilable_account(db: Session, account: BankAccount) -> date:
    """The company's accounting start date; refuses cash accounts and companies that don't post yet."""
    if account.account_type == "Cash":
        raise ApiError("Cash accounts are counted (branch cash reconciliation), not reconciled with a statement.")
    company = db.get(Company, account.company_id)
    start = company.accounting_start_date if company else None
    if start is None:
        raise ApiError("This company does not post to the ledger yet (Accounts > Go live): nothing to reconcile.")
    return start


@dataclass
class _Sides:
    lines: list[BankStatementLine]
    entries: list[GlEntry]


def _load(db: Session, account: BankAccount, line_ids: Sequence[int], entry_ids: Sequence[int]) -> _Sides:
    start = reconcilable_account(db, account)
    if len(set(line_ids)) != len(line_ids) or len(set(entry_ids)) != len(entry_ids):
        raise ApiError("A line or entry is listed twice.")
    lines = (
        list(db.scalars(select(BankStatementLine).where(BankStatementLine.id.in_(line_ids))).all()) if line_ids else []
    )
    if len(lines) != len(line_ids) or any(x.bank_account_id != account.id for x in lines):
        raise ApiError("Some statement lines are not of this account.", errors={"statementLineIds": ["Not found."]})
    if any(x.bank_match_id is not None for x in lines):
        raise Conflict("Some statement lines are already matched; refresh and try again.")
    if any(x.statement_date < start for x in lines):
        raise ApiError(f"Statement lines before the accounting start ({start:%d %b %Y}) are not reconciled.")
    entries = list(db.scalars(select(GlEntry).where(GlEntry.id.in_(entry_ids))).all()) if entry_ids else []
    if len(entries) != len(entry_ids) or any(x.gl_account_id != account.gl_account_id for x in entries):
        raise ApiError("Some ledger entries are not on this account's ledger.", errors={"glEntryIds": ["Not found."]})
    if entry_ids and db.scalar(select(BankTxn.id).where(BankTxn.gl_entry_id.in_(entry_ids)).limit(1)):
        raise Conflict("Some ledger entries are already matched; refresh and try again.")
    return _Sides(lines, entries)


def create_match(
    db: Session,
    account: BankAccount,
    line_ids: Sequence[int],
    entry_ids: Sequence[int],
    match_type: BankMatchType,
    user_id: int | None,
    note: str | None = None,
) -> BankMatch:
    """Checks and saves one match (flush only)."""
    sides = _load(db, account, line_ids, entry_ids)
    if len(sides.lines) + len(sides.entries) < 2:
        raise ApiError("Pick at least two items: statement lines and ledger entries, or a pair that cancels out.")
    bank = sum((line_amount(x) for x in sides.lines), ZERO)
    books = sum((entry_amount(x) for x in sides.entries), ZERO)
    if bank != books:
        raise ApiError(f"The statement side comes to {bank:,.2f} and the ledger side to {books:,.2f}; they must agree.")
    settled = max([x.statement_date for x in sides.lines] + [x.entry_date for x in sides.entries])
    if account.last_reconciled_date and settled <= account.last_reconciled_date:
        raise Conflict(
            f"The account is reconciled up to {account.last_reconciled_date:%d %b %Y}; reopen that reconciliation "
            "to change matches up to then."
        )
    stamp = now()
    match = BankMatch(
        company_id=account.company_id,
        bank_account_id=account.id,
        match_type=match_type,
        settled_date=settled,
        amount=bank,
        note=note,
        created_at=stamp,
        created_by_user_id=user_id,
    )
    db.add(match)
    db.flush()
    for line in sides.lines:
        line.bank_match_id = match.id
    journals = _journals(db, sides.entries)
    bank_date = max((x.statement_date for x in sides.lines), default=None)
    only_line = sides.lines[0].id if len(sides.lines) == 1 else None
    for entry in sides.entries:
        journal = journals[entry.journal_id]
        amount = entry_amount(entry)
        db.add(
            BankTxn(
                bank_account_id=account.id,
                txn_date=entry.entry_date,
                value_date=bank_date,
                txn_type=_txn_type(journal, amount),
                amount=amount,
                reference_no=None,
                journal_id=journal.id,
                source_document_type=journal.source_document_type,
                source_document_id=journal.source_document_id,
                is_reconciled=True,
                reconciled_on=settled,
                bank_statement_line_id=only_line,
                gl_entry_id=entry.id,
                bank_match_id=match.id,
                created_at=stamp,
                created_by_user_id=user_id,
            )
        )
        if bank_date is not None and journal.reversed_journal_id is None:
            _clear_cheque(db, journal, bank_date, user_id)
    db.flush()
    return match


def undo_match(db: Session, match: BankMatch, user_id: int | None) -> None:
    """Deletes a match (flush only); its lines and entries are unmatched again."""
    account = db.get(BankAccount, match.bank_account_id)
    assert account is not None
    if account.last_reconciled_date and match.settled_date <= account.last_reconciled_date:
        raise Conflict(
            f"This match is inside the reconciliation up to {account.last_reconciled_date:%d %b %Y}; reopen it first."
        )
    bank_date = db.scalar(
        select(BankStatementLine.statement_date)
        .where(BankStatementLine.bank_match_id == match.id)
        .order_by(BankStatementLine.statement_date.desc())
        .limit(1)
    )
    if bank_date is not None:
        journal_ids = db.scalars(select(BankTxn.journal_id).where(BankTxn.bank_match_id == match.id)).all()
        for journal in db.scalars(select(Journal).where(Journal.id.in_([j for j in journal_ids if j]))).all():
            _unclear_cheque(db, journal, bank_date, user_id)
    db.execute(update(BankStatementLine).where(BankStatementLine.bank_match_id == match.id).values(bank_match_id=None))
    db.execute(delete(BankTxn).where(BankTxn.bank_match_id == match.id))
    db.delete(match)
    db.flush()


def match_journal_to_line(db: Session, line_id: int, journal_id: int, account_id: int, user_id: int | None) -> None:
    """Matches a just-posted journal's entry on the account's ledger with a statement line (voucher from a line)."""
    account = db.get(BankAccount, account_id)
    assert account is not None
    entry_ids = db.scalars(
        select(GlEntry.id).where(GlEntry.journal_id == journal_id, GlEntry.gl_account_id == account.gl_account_id)
    ).all()
    create_match(db, account, [line_id], list(entry_ids), "Voucher", user_id)


def check_line_for_voucher(db: Session, line_id: int, expected: dict[int, Decimal]) -> int:
    """For a voucher made from a statement line: checks the line is unmatched, of one of the voucher's accounts and
    of the amount the voucher moves on it (expected: account id -> + money in / - money out). Returns the account."""
    line = db.get(BankStatementLine, line_id)
    if line is None or line.bank_account_id not in expected:
        raise ApiError("The statement line is not of this account.", errors={"statementLineId": ["Not found."]})
    if line.bank_match_id is not None:
        raise Conflict("The statement line is already matched.")
    want = expected[line.bank_account_id]
    if line_amount(line) != want:
        raise ApiError(
            f"The voucher moves {want:,.2f} on the account but the statement line is {line_amount(line):,.2f}.",
            errors={"statementLineId": ["Amount differs."]},
        )
    return line.bank_account_id


def _journals(db: Session, entries: list[GlEntry]) -> dict[int, Journal]:
    ids = {x.journal_id for x in entries}
    return {j.id: j for j in db.scalars(select(Journal).where(Journal.id.in_(ids))).all()} if ids else {}


def _txn_type(journal: Journal, amount: Decimal) -> str:
    if journal.journal_type == "Contra":
        return "Transfer"
    if journal.source_document_type == CHEQUE_CHARGES:
        return "Charges"
    return "Receipt" if amount > 0 else "Payment"


def _cheque_of(db: Session, journal: Journal) -> Cheque | None:
    kind, source = journal.source_document_type, journal.source_document_id
    if source is None:
        return None
    model = {CUSTOMER_RECEIPT: Receipt, SUPPLIER_PAYMENT: SupplierPayment, VOUCHER: Voucher}.get(kind or "")
    if model is None:
        return None
    document = db.get(model, source)
    cheque_id = getattr(document, "cheque_id", None)
    return db.get(Cheque, cheque_id) if cheque_id else None


def _clear_cheque(db: Session, journal: Journal, on: date, user_id: int | None) -> None:
    cheque = _cheque_of(db, journal)
    if cheque is None or cheque.status not in _OPEN_CHEQUE:
        return
    if cheque.direction == "Received" and cheque.deposit_date is None:
        cheque.deposit_date = on
    cheque.status, cheque.clearing_date = "Cleared", on
    cheque.updated_at, cheque.updated_by_user_id = now(), user_id


def _unclear_cheque(db: Session, journal: Journal, on: date, user_id: int | None) -> None:
    if journal.reversed_journal_id is not None:
        return
    cheque = _cheque_of(db, journal)
    if cheque is None or cheque.status != "Cleared" or cheque.clearing_date != on:
        return
    cheque.status = "Deposited" if cheque.direction == "Received" else "Issued"
    cheque.clearing_date = None
    cheque.updated_at, cheque.updated_by_user_id = now(), user_id
