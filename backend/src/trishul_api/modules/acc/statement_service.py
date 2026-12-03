"""Bank statement import (step 3.3).

Preview reads the file with the account's saved column map (or a guess from the headers) and shows what it would
import; nothing is stored. Import stores the file (int.file_import), saves the map on the account, and adds the
statement lines that are not already there: a line counts as already there when an earlier import of the account has
one with the same date, withdrawal, deposit, balance, reference and narration (so overlapping statements can be
imported). Each import keeps its period, opening and closing balance, and how many rows broke the running balance.
An import can be removed again (its lines are deleted) until its lines are reconciled (step 3.4).
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import asdict
from datetime import date
from decimal import Decimal
from itertools import pairwise
from typing import Any

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import ApiError, Conflict, NotFound
from trishul_api.common.schemas import Page
from trishul_api.db.models import (
    AppUser,
    BankAccount,
    BankStatementImport,
    BankStatementLine,
    BankTxn,
    FileImport,
)
from trishul_api.modules.acc.common import now, require_company, visible_company_ids
from trishul_api.modules.acc.statement_reader import (
    ColumnMap,
    StatementRow,
    check_file,
    guess_map,
    headers_at,
    parse,
    read_grid,
    text,
)
from trishul_api.modules.acc.statement_schemas import (
    StatementFormat,
    StatementImportItem,
    StatementImportQuery,
    StatementLineOut,
    StatementLinePage,
    StatementLineQuery,
    StatementPreview,
)
from trishul_api.modules.acc.voucher_service import account_label
from trishul_api.modules.core.documents import storage

ZERO = Decimal(0)
_SAMPLE = 15


def _key(row: StatementRow | BankStatementLine) -> tuple[Any, ...]:
    def clean(value: str | None) -> str:
        return " ".join((value or "").lower().split())[:100]

    balance = row.balance.quantize(Decimal("0.01")) if row.balance is not None else None
    return (
        row.statement_date,
        Decimal(row.debit).quantize(Decimal("0.01")),
        Decimal(row.credit).quantize(Decimal("0.01")),
        balance,
        clean(row.reference),
        clean(row.description),
    )


def _breaks(rows: list[StatementRow]) -> int:
    count = 0
    for before, row in pairwise(rows):
        if before.balance is None or row.balance is None:
            continue
        if before.balance + row.credit - row.debit != row.balance:
            count += 1
    return count


def chronological(rows: list[StatementRow]) -> tuple[list[StatementRow], int]:
    """Rows oldest first (statements also come newest first) and the running-balance breaks in that order."""
    if not rows:
        return rows, 0
    backwards = list(reversed(rows))
    if rows[0].statement_date > rows[-1].statement_date:
        return backwards, _breaks(backwards)
    if rows[0].statement_date < rows[-1].statement_date:
        return rows, _breaks(rows)
    ahead, behind = _breaks(rows), _breaks(backwards)
    return (rows, ahead) if ahead <= behind else (backwards, behind)


class StatementService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    # ------------------------------------------------------------------ preview / import
    def preview(self, account_id: int, file_name: str, raw: bytes, given: StatementFormat | None) -> StatementPreview:
        account = self._account(account_id)
        grid = read_grid(check_file(file_name, raw), raw)
        mapping, source = self._mapping(account, grid, given)
        if mapping is None:
            first = next((i for i, cells in enumerate(grid) if any(text(c) for c in cells)), 0)
            return StatementPreview(
                file_name=file_name, headers=[text(c) or "" for c in grid[first]] if grid else [], format=None,
                format_source="None", raw_rows=self._raw(grid, first + 1), lines=[], lines_found=0, skipped=[],
                skipped_count=0, period_from=None, period_to=None, total_debit=ZERO, total_credit=ZERO,
                balance_breaks=0,
            )  # fmt: skip
        parsed = parse(grid, mapping)
        rows, breaks = chronological(parsed.rows)
        return StatementPreview(
            file_name=file_name,
            headers=headers_at(grid, mapping.header_row),
            format=StatementFormat.model_validate(asdict(mapping)),
            format_source=source,
            raw_rows=self._raw(grid, mapping.header_row),
            lines=[self._line(r, i + 1) for i, r in enumerate(rows[:_SAMPLE])],
            lines_found=len(rows),
            skipped=parsed.skipped[:20],
            skipped_count=len(parsed.skipped),
            period_from=rows[0].statement_date if rows else None,
            period_to=rows[-1].statement_date if rows else None,
            total_debit=sum((r.debit for r in rows), ZERO),
            total_credit=sum((r.credit for r in rows), ZERO),
            balance_breaks=breaks,
        )

    def import_file(self, account_id: int, file_name: str, raw: bytes, given: StatementFormat) -> StatementImportItem:
        account = self._account(account_id)
        grid = read_grid(check_file(file_name, raw), raw)
        mapping = ColumnMap(**given.model_dump())
        parsed = parse(grid, mapping)
        rows, breaks = chronological(parsed.rows)
        if not rows:
            raise ApiError(
                "No transactions were read with this column map." + (f" {parsed.skipped[0]}." if parsed.skipped else "")
            )
        start, end = rows[0].statement_date, rows[-1].statement_date
        existing = Counter(
            _key(line)
            for line in self._db.scalars(
                select(BankStatementLine).where(
                    BankStatementLine.bank_account_id == account.id,
                    BankStatementLine.statement_date >= start,
                    BankStatementLine.statement_date <= end,
                )
            ).all()
        )
        fresh: list[StatementRow] = []
        duplicates = 0
        for row in rows:
            key = _key(row)
            if existing[key] > 0:
                existing[key] -= 1
                duplicates += 1
            else:
                fresh.append(row)
        stamp = now()
        file_import = FileImport(
            import_type="Bank statement",
            file_name=storage.clean_file_name(file_name)[:200],
            s3_key=storage.store("acc_bank_statement", account.id, file_name, raw),
            uploaded_by_user_id=self._actor.id,
            uploaded_at=stamp,
            total_rows=len(rows) + len(parsed.skipped),
            success_rows=len(fresh),
            error_rows=len(parsed.skipped),
            status="Imported",
            created_at=stamp,
            created_by_user_id=self._actor.id,
        )
        self._db.add(file_import)
        self._db.flush()
        for position, row in enumerate(fresh, start=1):
            self._db.add(
                BankStatementLine(
                    bank_account_id=account.id,
                    statement_date=row.statement_date,
                    value_date=row.value_date,
                    description=row.description,
                    reference=row.reference,
                    debit=row.debit,
                    credit=row.credit,
                    balance=row.balance,
                    file_import_id=file_import.id,
                    line_no=position,
                )
            )
        first, last = rows[0], rows[-1]
        opening = first.balance - first.credit + first.debit if first.balance is not None else None
        notes = self._continuity(account.id, start, opening)
        if parsed.skipped:
            notes.append(f"{len(parsed.skipped)} row(s) not read: " + "; ".join(parsed.skipped[:10]))
        record = BankStatementImport(
            company_id=account.company_id,
            bank_account_id=account.id,
            file_import_id=file_import.id,
            period_from=start,
            period_to=end,
            opening_balance=opening,
            closing_balance=last.balance,
            rows_read=len(rows),
            lines_added=len(fresh),
            duplicates=duplicates,
            unreadable=len(parsed.skipped),
            balance_breaks=breaks,
            notes=(" ".join(notes)[:2000]) or None,
            status="Imported",
            created_at=stamp,
            created_by_user_id=self._actor.id,
        )
        self._db.add(record)
        account.statement_format = json.dumps(given.model_dump(mode="json"), separators=(",", ":"))[:1000]
        account.updated_at, account.updated_by_user_id = stamp, self._actor.id
        self._db.commit()
        return self.get_import(record.id)

    def remove(self, import_id: int) -> StatementImportItem:
        record = self._import(import_id)
        if record.status == "Removed":
            raise Conflict("This import is already removed.")
        matched = self._db.scalar(
            select(func.count())
            .select_from(BankTxn)
            .join(BankStatementLine, BankStatementLine.id == BankTxn.bank_statement_line_id)
            .where(BankStatementLine.file_import_id == record.file_import_id)
        )
        if matched:
            raise Conflict(f"{matched} line(s) of this statement are reconciled; undo those matches first.")
        self._db.execute(delete(BankStatementLine).where(BankStatementLine.file_import_id == record.file_import_id))
        record.status = "Removed"
        record.updated_at, record.updated_by_user_id = now(), self._actor.id
        self._db.commit()
        return self.get_import(record.id)

    # ------------------------------------------------------------------ read
    def imports(self, query: StatementImportQuery) -> Page[StatementImportItem]:
        require_company(self._db, self._actor, query.company_id)
        statement = self._import_select().where(BankStatementImport.company_id == query.company_id)
        if query.bank_account_id:
            statement = statement.where(BankStatementImport.bank_account_id == query.bank_account_id)
        if not query.include_removed:
            statement = statement.where(BankStatementImport.status == "Imported")
        total = self._db.scalar(statement.with_only_columns(func.count(BankStatementImport.id)).order_by(None)) or 0
        rows = self._db.execute(
            statement.order_by(BankStatementImport.id.desc())
            .offset((query.page - 1) * query.page_size)
            .limit(query.page_size)
        ).all()
        return Page(items=[self._import_item(*r) for r in rows], total=total, page=query.page,
                    page_size=query.page_size)  # fmt: skip

    def get_import(self, import_id: int) -> StatementImportItem:
        record = self._import(import_id)
        row = self._db.execute(self._import_select().where(BankStatementImport.id == record.id)).one()
        return self._import_item(*row)

    def lines(self, query: StatementLineQuery) -> StatementLinePage:
        account = self._account(query.bank_account_id, for_import=False)
        conditions = [BankStatementLine.bank_account_id == account.id]
        if query.import_id:
            record = self._import(query.import_id)
            conditions.append(BankStatementLine.file_import_id == record.file_import_id)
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
        rows = self._db.scalars(
            select(BankStatementLine)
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
        return StatementLinePage(
            items=[
                StatementLineOut(
                    id=r.id,
                    line_no=r.line_no,
                    statement_date=r.statement_date,
                    value_date=r.value_date,
                    description=r.description,
                    reference=r.reference,
                    debit=r.debit,
                    credit=r.credit,
                    balance=r.balance,
                )
                for r in rows
            ],
            total=int(total or 0),
            page=query.page,
            page_size=query.page_size,
            total_debit=Decimal(debit or 0),
            total_credit=Decimal(credit or 0),
        )

    # ------------------------------------------------------------------ helpers
    def _mapping(
        self, account: BankAccount, grid: list[list[Any]], given: StatementFormat | None
    ) -> tuple[ColumnMap | None, str]:
        if given is not None:
            return ColumnMap(**given.model_dump()), "Given"
        if account.statement_format:
            try:
                saved = ColumnMap(**json.loads(account.statement_format))
                labels = set(headers_at(grid, saved.header_row))
                wanted = {saved.date, saved.debit, saved.credit, saved.amount, saved.drcr} - {None}
                if wanted <= labels:
                    return saved, "Saved"
            except (ValueError, TypeError, ApiError):
                pass  # the saved map does not fit this file: fall back to a guess
        guessed = guess_map(grid)
        return (guessed, "Guessed") if guessed else (None, "None")

    def _continuity(self, account_id: int, start: date, opening: Decimal | None) -> list[str]:
        if opening is None:
            return []
        before = self._db.execute(
            select(BankStatementLine.statement_date, BankStatementLine.balance)
            .where(
                BankStatementLine.bank_account_id == account_id,
                BankStatementLine.statement_date < start,
                BankStatementLine.balance.is_not(None),
            )
            .order_by(
                BankStatementLine.statement_date.desc(),
                BankStatementLine.file_import_id.desc(),
                BankStatementLine.line_no.desc(),
            )
            .limit(1)
        ).first()
        if before is None or before[1] == opening:
            return []
        return [
            f"The statement opens at {opening:,.2f} but the last imported balance ({before[0]:%d %b %Y}) is "
            f"{before[1]:,.2f}: a period may be missing."
        ]

    @staticmethod
    def _raw(grid: list[list[Any]], header_row: int) -> list[list[str | None]]:
        return [[text(c) for c in cells] for cells in grid[header_row : header_row + _SAMPLE]]

    @staticmethod
    def _line(row: StatementRow, position: int) -> StatementLineOut:
        return StatementLineOut(
            id=None, line_no=position, statement_date=row.statement_date, value_date=row.value_date,
            description=row.description, reference=row.reference, debit=row.debit, credit=row.credit,
            balance=row.balance,
        )  # fmt: skip

    def _account(self, account_id: int, *, for_import: bool = True) -> BankAccount:
        account = self._db.get(BankAccount, account_id)
        if account is None or account.company_id not in visible_company_ids(self._db, self._actor):
            raise NotFound("Bank account not found.")
        if for_import and (not account.is_active or account.account_type == "Cash"):
            raise ApiError("Statements are imported for an active bank account (not cash).")
        return account

    def _import(self, import_id: int) -> BankStatementImport:
        record = self._db.get(BankStatementImport, import_id)
        if record is None or record.company_id not in visible_company_ids(self._db, self._actor):
            raise NotFound("Statement import not found.")
        return record

    def _import_select(self) -> Any:
        return (
            select(BankStatementImport, BankAccount, FileImport.file_name, FileImport.uploaded_at, AppUser.username)
            .join(BankAccount, BankAccount.id == BankStatementImport.bank_account_id)
            .join(FileImport, FileImport.id == BankStatementImport.file_import_id)
            .outerjoin(AppUser, AppUser.id == FileImport.uploaded_by_user_id)
        )

    @staticmethod
    def _import_item(
        record: BankStatementImport, account: BankAccount, file_name: str, uploaded_at: Any, username: str | None
    ) -> StatementImportItem:
        return StatementImportItem(
            id=record.id,
            bank_account_id=record.bank_account_id,
            account=account_label(account),
            file_name=file_name,
            uploaded_by=username,
            uploaded_at=uploaded_at,
            period_from=record.period_from,
            period_to=record.period_to,
            opening_balance=record.opening_balance,
            closing_balance=record.closing_balance,
            rows_read=record.rows_read,
            lines_added=record.lines_added,
            duplicates=record.duplicates,
            unreadable=record.unreadable,
            balance_breaks=record.balance_breaks,
            notes=record.notes,
            status=record.status,
        )
