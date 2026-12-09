"""Bank reconciliation (step 3.4).

The bank side is the imported statement (step 3.3), the book side the ledger entries on the account's bank ledger
(posted by receipts, payments, vouchers, cheque charges ...). Lines and entries are matched (bank_match):

  * auto-match: 1) same amount and the entry's cheque / UTR / reference found in the line, the line dated 7 days
    before to 60 days after the entry; 2) same amount, the line 3 days before to 10 days after the entry, and the
    only candidate on both sides; 3) a ledger entry with its reversal when neither reached the bank.
  * by hand: any statement lines with any entries that come to the same amount.
  * a voucher made from a statement line (bank charges, interest ...) is matched with it when it posts.

The reconciliation statement at a date: book balance - deposits not yet credited + payments not yet debited
+ bank credits not in the books - bank debits not in the books = statement balance. An item counts as cleared at
the date when its match is settled (latest date on either side) by then. Statement lines before the company's
accounting start are history and are not reconciled.

Closing at a date needs a statement balance, every statement line up to the date matched and no difference. It
records the reconciliation and sets the account's reconciled-up-to date; matches settled by then are locked until
the latest reconciliation is reopened.
"""

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import Select, exists, func, or_, select
from sqlalchemy.orm import Session, aliased

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import ApiError, Conflict, NotFound
from trishul_api.common.schemas import Page
from trishul_api.db.models import (
    AppUser,
    BankAccount,
    BankMatch,
    BankMatchType,
    BankReconciliation,
    BankStatementLine,
    BankTxn,
    Cheque,
    Customer,
    GlEntry,
    Journal,
    Receipt,
    Supplier,
    SupplierPayment,
    Voucher,
)
from trishul_api.modules.acc.bank_match import (
    CHEQUE_CHARGES,
    create_match,
    entry_amount,
    line_amount,
    reconcilable_account,
    undo_match,
)
from trishul_api.modules.acc.cheque_register import CUSTOMER_RECEIPT, SUPPLIER_PAYMENT, VOUCHER
from trishul_api.modules.acc.common import now, visible_company_ids
from trishul_api.modules.acc.reconcile_schemas import (
    AutoMatchRequest,
    AutoMatchResult,
    BankMatchCreate,
    BankMatchDetail,
    BankReconciliationItem,
    BankReconciliationQuery,
    RecoClose,
    RecoEntry,
    RecoEntryPage,
    RecoLine,
    RecoLinePage,
    RecoQuery,
    RecoReopen,
    RecoSummary,
)
from trishul_api.modules.acc.voucher_service import account_label

ZERO = Decimal(0)
_REF_WINDOW = (-7, 60)
_AMOUNT_WINDOW = (-3, 10)
_MIN_REF = 4


def _norm(value: str | None) -> str:
    return re.sub(r"[^A-Z0-9]", "", (value or "").upper())


@dataclass
class _Doc:
    document_no: str | None = None
    party: str | None = None
    references: list[str] = field(default_factory=list)


class ReconcileService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    # ------------------------------------------------------------------ statement
    def summary(self, account_id: int, as_of: date | None = None) -> RecoSummary:
        account = self._account(account_id)
        start = reconcilable_account(self._db, account)
        last_line = self._db.scalar(
            select(func.max(BankStatementLine.statement_date)).where(BankStatementLine.bank_account_id == account.id)
        )
        on = as_of or (last_line if last_line and last_line >= start else date.today())
        book = self._book_balance(account, on)
        deposits, payments = self._uncleared_entries(account, on)
        credits, debits = self._open_lines(account, start, on)
        adjusted = book - deposits + payments + credits - debits
        balance, balance_date = self._statement_balance(account.id, on)
        difference = balance - adjusted if balance is not None else None
        open_lines = self._count_open_lines(account, start, on)
        blockers: list[str] = []
        if account.last_reconciled_date and on <= account.last_reconciled_date:
            blockers.append(f"Already reconciled up to {account.last_reconciled_date:%d %b %Y}.")
        if on > date.today():
            blockers.append("The date is in the future.")
        if on < start:
            blockers.append(f"The date is before the accounting start ({start:%d %b %Y}).")
        if last_line is None or on > last_line:
            blockers.append(
                f"The statement only goes up to {last_line:%d %b %Y}." if last_line else "No statement imported."
            )
        if balance is None:
            blockers.append("The statement has no running balance up to this date.")
        if open_lines:
            blockers.append(f"{open_lines} statement line(s) up to this date are not matched.")
        if difference:
            blockers.append(f"Difference of {difference:,.2f} between the statement and the books.")
        return RecoSummary(
            bank_account_id=account.id,
            account=account_label(account),
            company_id=account.company_id,
            as_of_date=on,
            accounting_start_date=start,
            last_reconciled_date=account.last_reconciled_date,
            reconciled_balance=account.reconciled_balance,
            book_balance=book,
            uncleared_deposits=deposits,
            uncleared_payments=payments,
            bank_credits_not_in_books=credits,
            bank_debits_not_in_books=debits,
            adjusted_balance=adjusted,
            statement_balance=balance,
            statement_balance_date=balance_date,
            difference=difference,
            last_statement_date=last_line,
            unmatched_lines=self._count_open_lines(account, start, None),
            unmatched_entries=self._db.scalar(
                select(func.count(GlEntry.id)).where(
                    GlEntry.gl_account_id == account.gl_account_id, ~self._entry_matched()
                )
            )
            or 0,
            open_lines_to_date=open_lines,
            can_close=not blockers,
            close_blockers=blockers,
        )

    # ------------------------------------------------------------------ lists
    def lines(self, query: RecoQuery) -> RecoLinePage:
        account = self._account(query.bank_account_id)
        start = reconcilable_account(self._db, account)
        conditions: list[Any] = [
            BankStatementLine.bank_account_id == account.id,
            BankStatementLine.statement_date >= start,
        ]
        if query.status == "Unmatched":
            conditions.append(BankStatementLine.bank_match_id.is_(None))
        elif query.status == "Matched":
            conditions.append(BankStatementLine.bank_match_id.is_not(None))
        if query.date_from:
            conditions.append(BankStatementLine.statement_date >= query.date_from)
        if query.date_to:
            conditions.append(BankStatementLine.statement_date <= query.date_to)
        if query.search:
            like = f"%{query.search.strip()}%"
            conditions.append(or_(BankStatementLine.description.like(like), BankStatementLine.reference.like(like)))
        total, debit, credit = self._db.execute(
            select(
                func.count(BankStatementLine.id),
                func.coalesce(func.sum(BankStatementLine.debit), 0),
                func.coalesce(func.sum(BankStatementLine.credit), 0),
            ).where(*conditions)
        ).one()
        rows = self._db.execute(
            self._line_select()
            .where(*conditions)
            .order_by(
                BankStatementLine.statement_date,
                BankStatementLine.file_import_id,
                BankStatementLine.line_no,
                BankStatementLine.id,
            )
            .offset((query.page - 1) * query.page_size)
            .limit(query.page_size)
        ).all()
        return RecoLinePage(
            items=[self._line_out(*r) for r in rows], total=int(total or 0), page=query.page,
            page_size=query.page_size, total_debit=Decimal(debit or 0), total_credit=Decimal(credit or 0),
        )  # fmt: skip

    def entries(self, query: RecoQuery) -> RecoEntryPage:
        account = self._account(query.bank_account_id)
        reconcilable_account(self._db, account)
        conditions: list[Any] = [GlEntry.gl_account_id == account.gl_account_id]
        if query.status == "Unmatched":
            conditions.append(~self._entry_matched())
        elif query.status == "Matched":
            conditions.append(self._entry_matched())
        if query.date_from:
            conditions.append(GlEntry.entry_date >= query.date_from)
        if query.date_to:
            conditions.append(GlEntry.entry_date <= query.date_to)
        if query.search:
            like = f"%{query.search.strip()}%"
            conditions.append(
                or_(Journal.journal_no.like(like), Journal.narration.like(like), GlEntry.narration.like(like))
            )
        total, debit, credit = self._db.execute(
            select(
                func.count(GlEntry.id),
                func.coalesce(func.sum(GlEntry.debit), 0),
                func.coalesce(func.sum(GlEntry.credit), 0),
            )
            .join(Journal, Journal.id == GlEntry.journal_id)
            .where(*conditions)
        ).one()
        rows = self._db.execute(
            self._entry_select()
            .where(*conditions)
            .order_by(GlEntry.entry_date, GlEntry.journal_id, GlEntry.line_no)
            .offset((query.page - 1) * query.page_size)
            .limit(query.page_size)
        ).all()
        return RecoEntryPage(
            items=self._entries_out(rows), total=int(total or 0), page=query.page, page_size=query.page_size,
            total_debit=Decimal(debit or 0), total_credit=Decimal(credit or 0),
        )  # fmt: skip

    # ------------------------------------------------------------------ matching
    def match(self, data: BankMatchCreate) -> BankMatchDetail:
        account = self._account(data.bank_account_id)
        kind: BankMatchType = "Manual" if data.statement_line_ids and data.gl_entry_ids else "Pair"
        found = create_match(
            self._db, account, data.statement_line_ids, data.gl_entry_ids, kind, self._actor.id,
            (data.note or "").strip() or None,
        )  # fmt: skip
        self._db.commit()
        return self.get_match(found.id)

    def get_match(self, match_id: int) -> BankMatchDetail:
        found = self._match(match_id)
        lines = self._db.execute(
            self._line_select().where(BankStatementLine.bank_match_id == found.id).order_by(BankStatementLine.id)
        ).all()
        entries = self._db.execute(
            self._entry_select().where(BankTxn.bank_match_id == found.id).order_by(GlEntry.entry_date, GlEntry.id)
        ).all()
        user = self._db.get(AppUser, found.created_by_user_id) if found.created_by_user_id else None
        return BankMatchDetail(
            id=found.id,
            bank_account_id=found.bank_account_id,
            match_type=found.match_type,
            settled_date=found.settled_date,
            amount=found.amount,
            note=found.note,
            matched_by=user.username if user else None,
            matched_at=found.created_at,
            lines=[self._line_out(*r) for r in lines],
            entries=self._entries_out(entries),
        )

    def undo(self, match_id: int) -> RecoSummary:
        found = self._match(match_id)
        account_id = found.bank_account_id
        undo_match(self._db, found, self._actor.id)
        self._db.commit()
        return self.summary(account_id)

    def auto_match(self, account_id: int, data: AutoMatchRequest) -> AutoMatchResult:
        account = self._account(account_id)
        start = reconcilable_account(self._db, account)
        line_filter = [
            BankStatementLine.bank_account_id == account.id,
            BankStatementLine.bank_match_id.is_(None),
            BankStatementLine.statement_date >= start,
        ]
        if data.up_to:
            line_filter.append(BankStatementLine.statement_date <= data.up_to)
        lines = list(
            self._db.scalars(
                select(BankStatementLine)
                .where(*line_filter)
                .order_by(BankStatementLine.statement_date, BankStatementLine.file_import_id, BankStatementLine.line_no)
            ).all()
        )
        rows = self._db.execute(
            select(GlEntry, Journal)
            .join(Journal, Journal.id == GlEntry.journal_id)
            .where(GlEntry.gl_account_id == account.gl_account_id, ~self._entry_matched())
            .order_by(GlEntry.entry_date, GlEntry.id)
        ).all()
        entries = [r[0] for r in rows]
        journals = {r[1].id: r[1] for r in rows}
        docs = self._documents(list(journals.values()))
        refs: dict[int, set[str]] = {}
        for e in entries:
            cleaned = (_norm(x).lstrip("0") for x in docs.get(e.journal_id, _Doc()).references)
            refs[e.id] = {r for r in cleaned if len(r) >= _MIN_REF}
        by_amount: dict[Decimal, list[Any]] = defaultdict(list)
        for entry in entries:
            by_amount[entry_amount(entry)].append(entry)
        # entries of a journal and its reversal, both still open: only matched on a reference, else paired
        by_journal = {e.journal_id: e for e in entries}
        paired: dict[int, int] = {}
        for entry in entries:
            original = journals[entry.journal_id].reversed_journal_id
            other = by_journal.get(original) if original else None
            if other is not None and entry_amount(other) == -entry_amount(entry):
                paired[entry.id], paired[other.id] = other.id, entry.id
        used: set[int] = set()
        result = AutoMatchResult(by_reference=0, by_amount=0, pairs=0, unmatched_lines=0, unmatched_entries=0)

        def days(line: BankStatementLine, entry: GlEntry) -> int:
            return (line.statement_date - entry.entry_date).days

        def save(line_ids: list[int], entry_ids: list[int], kind: Any) -> bool:
            try:
                with self._db.begin_nested():
                    create_match(self._db, account, line_ids, entry_ids, kind, self._actor.id)
            except (ApiError, Conflict):
                return False
            used.update(entry_ids)
            return True

        open_lines: list[BankStatementLine] = []
        for line in lines:  # 1) amount + reference
            text = _norm(line.reference) + "|" + _norm(line.description)
            hits = [
                e for e in by_amount.get(line_amount(line), [])
                if e.id not in used and _REF_WINDOW[0] <= days(line, e) <= _REF_WINDOW[1]
                and any(r in text for r in refs[e.id])
            ]  # fmt: skip
            if hits:
                hits.sort(key=lambda e: abs(days(line, e)))
                if (len(hits) == 1 or abs(days(line, hits[0])) < abs(days(line, hits[1]))) and save(
                    [line.id], [hits[0].id], "Auto"
                ):
                    result.by_reference += 1
                    continue
            open_lines.append(line)

        for _ in range(2):  # 2) amount + close date, the only candidate both ways
            candidates: dict[int, list[GlEntry]] = {}
            wanted_by: dict[int, list[int]] = defaultdict(list)
            for line in open_lines:
                found = [
                    e for e in by_amount.get(line_amount(line), [])
                    if e.id not in used and e.id not in paired
                    and _AMOUNT_WINDOW[0] <= days(line, e) <= _AMOUNT_WINDOW[1]
                ]  # fmt: skip
                candidates[line.id] = found
                for e in found:
                    wanted_by[e.id].append(line.id)
            still: list[BankStatementLine] = []
            for line in open_lines:
                found = candidates[line.id]
                if len(found) == 1 and len(wanted_by[found[0].id]) == 1 and save([line.id], [found[0].id], "Auto"):
                    result.by_amount += 1
                else:
                    still.append(line)
            if len(still) == len(open_lines):
                break
            open_lines = still

        for entry_id, other_id in paired.items():  # 3) entry + its reversal, neither in the bank
            if (
                entry_id < other_id
                and entry_id not in used
                and other_id not in used
                and save([], [entry_id, other_id], "Pair")
            ):
                result.pairs += 1
        self._db.commit()
        summary = self.summary(account.id)
        result.unmatched_lines, result.unmatched_entries = summary.unmatched_lines, summary.unmatched_entries
        return result

    # ------------------------------------------------------------------ close / reopen
    def close(self, account_id: int, data: RecoClose) -> BankReconciliationItem:
        account = self._account(account_id)
        summary = self.summary(account.id, data.as_of_date)
        if not summary.can_close:
            raise ApiError("The account can't be closed at this date: " + " ".join(summary.close_blockers))
        assert summary.statement_balance is not None
        record = BankReconciliation(
            company_id=account.company_id,
            bank_account_id=account.id,
            as_of_date=summary.as_of_date,
            statement_balance=summary.statement_balance,
            book_balance=summary.book_balance,
            uncleared_deposits=summary.uncleared_deposits,
            uncleared_payments=summary.uncleared_payments,
            previous_date=account.last_reconciled_date,
            status="Closed",
            notes=(data.notes or "").strip() or None,
            created_at=now(),
            created_by_user_id=self._actor.id,
        )
        self._db.add(record)
        account.last_reconciled_date, account.reconciled_balance = summary.as_of_date, summary.statement_balance
        account.updated_at, account.updated_by_user_id = now(), self._actor.id
        self._db.commit()
        return self._history_item(record.id)

    def reopen(self, record_id: int, data: RecoReopen) -> BankReconciliationItem:
        record = self._record(record_id)
        account = self._db.get(BankAccount, record.bank_account_id)
        assert account is not None
        if record.status != "Closed" or account.last_reconciled_date != record.as_of_date:
            raise Conflict("Only the latest closed reconciliation of the account can be reopened.")
        previous = self._db.scalar(
            select(BankReconciliation)
            .where(
                BankReconciliation.bank_account_id == account.id,
                BankReconciliation.status == "Closed",
                BankReconciliation.id != record.id,
            )
            .order_by(BankReconciliation.as_of_date.desc(), BankReconciliation.id.desc())
            .limit(1)
        )
        stamp = now()
        record.status, record.reopened_by_user_id, record.reopened_at = "Reopened", self._actor.id, stamp
        record.reopen_reason = data.reason.strip()
        record.updated_at, record.updated_by_user_id = stamp, self._actor.id
        account.last_reconciled_date = previous.as_of_date if previous else None
        account.reconciled_balance = previous.statement_balance if previous else None
        account.updated_at, account.updated_by_user_id = stamp, self._actor.id
        self._db.commit()
        return self._history_item(record.id)

    def history(self, query: BankReconciliationQuery) -> Page[BankReconciliationItem]:
        account = self._account(query.bank_account_id)
        condition = BankReconciliation.bank_account_id == account.id
        total = self._db.scalar(select(func.count(BankReconciliation.id)).where(condition)) or 0
        ids = self._db.scalars(
            select(BankReconciliation.id)
            .where(condition)
            .order_by(BankReconciliation.as_of_date.desc(), BankReconciliation.id.desc())
            .offset((query.page - 1) * query.page_size)
            .limit(query.page_size)
        ).all()
        return Page(items=[self._history_item(i) for i in ids], total=total, page=query.page,
                    page_size=query.page_size)  # fmt: skip

    # ------------------------------------------------------------------ balances
    def _book_balance(self, account: BankAccount, on: date) -> Decimal:
        value = self._db.scalar(
            select(func.coalesce(func.sum(GlEntry.debit - GlEntry.credit), 0)).where(
                GlEntry.gl_account_id == account.gl_account_id, GlEntry.entry_date <= on
            )
        )
        return Decimal(value or 0)

    def _uncleared_entries(self, account: BankAccount, on: date) -> tuple[Decimal, Decimal]:
        settled = (
            select(BankTxn.id)
            .join(BankMatch, BankMatch.id == BankTxn.bank_match_id)
            .where(BankTxn.gl_entry_id == GlEntry.id, BankMatch.settled_date <= on)
        )
        debit, credit = self._db.execute(
            select(func.coalesce(func.sum(GlEntry.debit), 0), func.coalesce(func.sum(GlEntry.credit), 0)).where(
                GlEntry.gl_account_id == account.gl_account_id, GlEntry.entry_date <= on, ~exists(settled)
            )
        ).one()
        return Decimal(debit or 0), Decimal(credit or 0)

    def _open_line_conditions(self, account: BankAccount, start: date, on: date | None) -> list[Any]:
        conditions: list[Any] = [
            BankStatementLine.bank_account_id == account.id,
            BankStatementLine.statement_date >= start,
        ]
        if on is None:
            conditions.append(BankStatementLine.bank_match_id.is_(None))
            return conditions
        settled = select(BankMatch.id).where(
            BankMatch.id == BankStatementLine.bank_match_id, BankMatch.settled_date <= on
        )
        conditions += [BankStatementLine.statement_date <= on, ~exists(settled)]
        return conditions

    def _open_lines(self, account: BankAccount, start: date, on: date) -> tuple[Decimal, Decimal]:
        credit, debit = self._db.execute(
            select(
                func.coalesce(func.sum(BankStatementLine.credit), 0),
                func.coalesce(func.sum(BankStatementLine.debit), 0),
            ).where(*self._open_line_conditions(account, start, on))
        ).one()
        return Decimal(credit or 0), Decimal(debit or 0)

    def _count_open_lines(self, account: BankAccount, start: date, on: date | None) -> int:
        return (
            self._db.scalar(
                select(func.count(BankStatementLine.id)).where(*self._open_line_conditions(account, start, on))
            )
            or 0
        )

    def _statement_balance(self, account_id: int, on: date) -> tuple[Decimal | None, date | None]:
        """Balance after the last statement line up to the date: the last line with a balance, plus the lines after
        it (in file order) that have none."""
        anchor = self._db.scalar(
            select(BankStatementLine)
            .where(
                BankStatementLine.bank_account_id == account_id,
                BankStatementLine.statement_date <= on,
                BankStatementLine.balance.is_not(None),
            )
            .order_by(
                BankStatementLine.statement_date.desc(),
                BankStatementLine.file_import_id.desc(),
                BankStatementLine.line_no.desc(),
                BankStatementLine.id.desc(),
            )
            .limit(1)
        )
        if anchor is None or anchor.balance is None:
            return None, None

        def order(x: BankStatementLine) -> tuple[Any, ...]:
            return (x.statement_date, x.file_import_id or 0, x.line_no or 0, x.id)

        later = self._db.scalars(
            select(BankStatementLine).where(
                BankStatementLine.bank_account_id == account_id,
                BankStatementLine.statement_date >= anchor.statement_date,
                BankStatementLine.statement_date <= on,
                BankStatementLine.balance.is_(None),
            )
        ).all()
        balance = Decimal(anchor.balance) + sum((line_amount(x) for x in later if order(x) > order(anchor)), ZERO)
        last = max([anchor, *[x for x in later if order(x) > order(anchor)]], key=order)
        return balance, last.statement_date

    # ------------------------------------------------------------------ rows
    @staticmethod
    def _entry_matched() -> Any:
        txn = aliased(BankTxn)  # the entry lists also join bank_txn
        return exists(select(txn.id).where(txn.gl_entry_id == GlEntry.id))

    @staticmethod
    def _line_select() -> Select:  # type: ignore[type-arg]
        return select(BankStatementLine, BankMatch.match_type, BankMatch.settled_date).outerjoin(
            BankMatch, BankMatch.id == BankStatementLine.bank_match_id
        )

    @staticmethod
    def _entry_select() -> Select:  # type: ignore[type-arg]
        return (
            select(GlEntry, Journal, BankMatch.id.label("match_id"), BankMatch.match_type, BankMatch.settled_date)
            .join(Journal, Journal.id == GlEntry.journal_id)
            .outerjoin(BankTxn, BankTxn.gl_entry_id == GlEntry.id)
            .outerjoin(BankMatch, BankMatch.id == BankTxn.bank_match_id)
        )

    @staticmethod
    def _line_out(line: BankStatementLine, match_type: Any, settled: date | None) -> RecoLine:
        return RecoLine(
            id=line.id, statement_date=line.statement_date, value_date=line.value_date, description=line.description,
            reference=line.reference, debit=line.debit, credit=line.credit, balance=line.balance,
            match_id=line.bank_match_id, match_type=match_type, settled_date=settled,
        )  # fmt: skip

    def _entries_out(self, rows: Any) -> list[RecoEntry]:
        rows = list(rows)
        docs = self._documents([r[1] for r in rows])
        out = []
        for entry, journal, match_id, match_type, settled in rows:
            doc = docs.get(journal.id, _Doc())
            out.append(
                RecoEntry(
                    id=entry.id, entry_date=entry.entry_date, journal_id=journal.id, journal_no=journal.journal_no,
                    journal_type=journal.journal_type, source_type=journal.source_document_type,
                    source_id=journal.source_document_id, document_no=doc.document_no, party=doc.party,
                    reference=", ".join(dict.fromkeys(doc.references)) or None,
                    narration=entry.narration or journal.narration, debit=entry.debit, credit=entry.credit,
                    is_reversal=journal.reversed_journal_id is not None, match_id=match_id, match_type=match_type,
                    settled_date=settled,
                )
            )  # fmt: skip
        return out

    def _documents(self, journals: list[Journal]) -> dict[int, _Doc]:
        """Document number, party and references (UTR / cheque no) behind each journal."""
        wanted: dict[str, set[int]] = defaultdict(set)
        for j in journals:
            if j.source_document_type and j.source_document_id:
                wanted[j.source_document_type].add(j.source_document_id)
        found: dict[tuple[str, int], _Doc] = {}
        cheque_of: dict[tuple[str, int], int] = {}
        if wanted.get(CUSTOMER_RECEIPT):
            for r, name in self._db.execute(
                select(Receipt, Customer.name)
                .join(Customer, Customer.id == Receipt.customer_id)
                .where(Receipt.id.in_(wanted[CUSTOMER_RECEIPT]))
            ).all():
                found[(CUSTOMER_RECEIPT, r.id)] = _Doc(r.receipt_no, name, [x for x in (r.reference_no,) if x])
                if r.cheque_id:
                    cheque_of[(CUSTOMER_RECEIPT, r.id)] = r.cheque_id
        if wanted.get(SUPPLIER_PAYMENT):
            for p, name in self._db.execute(
                select(SupplierPayment, Supplier.name)
                .join(Supplier, Supplier.id == SupplierPayment.supplier_id)
                .where(SupplierPayment.id.in_(wanted[SUPPLIER_PAYMENT]))
            ).all():
                found[(SUPPLIER_PAYMENT, p.id)] = _Doc(p.payment_no, name, [x for x in (p.reference_no,) if x])
                if p.cheque_id:
                    cheque_of[(SUPPLIER_PAYMENT, p.id)] = p.cheque_id
        if wanted.get(VOUCHER):
            for v in self._db.scalars(select(Voucher).where(Voucher.id.in_(wanted[VOUCHER]))).all():
                found[(VOUCHER, v.id)] = _Doc(v.voucher_no, v.party_name, [x for x in (v.reference_no,) if x])
                if v.cheque_id:
                    cheque_of[(VOUCHER, v.id)] = v.cheque_id
        for cheque_id in wanted.get(CHEQUE_CHARGES, set()):
            cheque_of[(CHEQUE_CHARGES, cheque_id)] = cheque_id
        if cheque_of:
            cheques = {
                c.id: c for c in self._db.scalars(select(Cheque).where(Cheque.id.in_(set(cheque_of.values())))).all()
            }
            for key, cheque_id in cheque_of.items():
                cheque = cheques.get(cheque_id)
                if cheque is None:
                    continue
                doc = found.setdefault(key, _Doc(None, cheque.party_name))
                if cheque.cheque_no and cheque.cheque_no != "-":
                    doc.references.append(cheque.cheque_no)
        return {
            j.id: found[(j.source_document_type, j.source_document_id)]
            for j in journals
            if j.source_document_type
            and j.source_document_id
            and (j.source_document_type, j.source_document_id) in found
        }

    # ------------------------------------------------------------------ helpers
    def _account(self, account_id: int) -> BankAccount:
        account = self._db.get(BankAccount, account_id)
        if account is None or account.company_id not in visible_company_ids(self._db, self._actor):
            raise NotFound("Bank account not found.")
        return account

    def _match(self, match_id: int) -> BankMatch:
        found = self._db.get(BankMatch, match_id)
        if found is None or found.company_id not in visible_company_ids(self._db, self._actor):
            raise NotFound("Match not found.")
        return found

    def _record(self, record_id: int) -> BankReconciliation:
        record = self._db.get(BankReconciliation, record_id)
        if record is None or record.company_id not in visible_company_ids(self._db, self._actor):
            raise NotFound("Reconciliation not found.")
        return record

    def _history_item(self, record_id: int) -> BankReconciliationItem:
        closer, opener = aliased(AppUser), aliased(AppUser)
        record, closed_by, reopened_by, last_date = self._db.execute(
            select(BankReconciliation, closer.username, opener.username, BankAccount.last_reconciled_date)
            .join(BankAccount, BankAccount.id == BankReconciliation.bank_account_id)
            .outerjoin(closer, closer.id == BankReconciliation.created_by_user_id)
            .outerjoin(opener, opener.id == BankReconciliation.reopened_by_user_id)
            .where(BankReconciliation.id == record_id)
        ).one()
        return BankReconciliationItem(
            id=record.id, bank_account_id=record.bank_account_id, as_of_date=record.as_of_date,
            previous_date=record.previous_date, statement_balance=record.statement_balance,
            book_balance=record.book_balance, uncleared_deposits=record.uncleared_deposits,
            uncleared_payments=record.uncleared_payments, status=record.status, notes=record.notes,
            closed_by=closed_by, closed_at=record.created_at, reopened_by=reopened_by, reopened_at=record.reopened_at,
            reopen_reason=record.reopen_reason, can_reopen=record.status == "Closed" and last_date == record.as_of_date,
        )  # fmt: skip
