"""The posting engine: turns a business document into a balanced journal in the ledger.

Documents call PostingService.post() inside their own transaction, so the journal is saved with the document or
not at all (the service flushes, it never commits). Rules:

  * A company posts only from its accounting start date (core.company.accounting_start_date); before that date, or
    with no date set, post() does nothing and returns None. That is how accounting is switched on per company.
  * The date must fall in an open month of a financial year that is not closed.
  * Lines are rounded to the paisa; a negative amount moves to the other side; zero lines are dropped. Debits must
    equal credits. Every ledger must be an active ledger of the company. Debtor / creditor (control) ledgers need
    the customer / supplier on the line, so party balances and ageing come from the ledger.
  * Journals are numbered per company and financial year (JOURNAL series, created on first use: JV/26-27/00001).
  * Posted journals are never changed or deleted. reverse() posts a mirror journal for a document's journals (on
    cancellation) and marks them Reversed.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from trishul_api.common.errors import ApiError
from trishul_api.common.numbering import next_document_no
from trishul_api.db.models import (
    AccountingPeriod,
    AccountRole,
    Company,
    CompanyAccount,
    FiscalYear,
    GlAccount,
    GlEntry,
    ItemCategoryAccount,
    Journal,
    JournalJournalType,
    NumberSeries,
    TaxAccount,
    TaxAccountComponent,
    TaxAccountDirection,
)
from trishul_api.modules.acc.common import now
from trishul_api.modules.acc.setup_rules import ROLE_RULES

ZERO = Decimal(0)
_PAISA = Decimal("0.01")
JOURNAL_SERIES = "JOURNAL"
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


class PostingError(ApiError):
    """The document can't be posted (closed month, missing ledger ...); the message says what to do."""


def money(value: Decimal | int | float) -> Decimal:
    return Decimal(str(value)).quantize(_PAISA, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class Line:
    """One ledger line. Use Line.dr(...) / Line.cr(...)."""

    gl_account_id: int
    debit: Decimal = ZERO
    credit: Decimal = ZERO
    customer_id: int | None = None
    supplier_id: int | None = None
    employee_id: int | None = None
    branch_id: int | None = None
    principal_id: int | None = None
    cost_centre_id: int | None = None
    narration: str | None = None

    @classmethod
    def dr(cls, gl_account_id: int, amount: Decimal | int | float, **dims: int | str | None) -> "Line":
        return cls(gl_account_id, debit=money(amount), **dims)  # type: ignore[arg-type]

    @classmethod
    def cr(cls, gl_account_id: int, amount: Decimal | int | float, **dims: int | str | None) -> "Line":
        return cls(gl_account_id, credit=money(amount), **dims)  # type: ignore[arg-type]

    def net(self) -> Decimal:
        return money(self.debit) - money(self.credit)


@dataclass
class AccountResolver:
    """The company's ledger for a posting role, GST component or item category (read once, then cached)."""

    db: Session
    company_id: int
    _roles: dict[str, int] = field(default_factory=dict)
    _taxes: dict[tuple[str, str], int] = field(default_factory=dict)
    _categories: dict[int, ItemCategoryAccount | None] = field(default_factory=dict)
    _loaded: bool = False

    def _load(self) -> None:
        if self._loaded:
            return
        self._roles = {
            r.account_role: r.gl_account_id
            for r in self.db.scalars(
                select(CompanyAccount).where(CompanyAccount.company_id == self.company_id, CompanyAccount.is_active)
            ).all()
        }
        self._taxes = {
            (t.tax_component, t.direction): t.gl_account_id
            for t in self.db.scalars(
                select(TaxAccount).where(TaxAccount.company_id == self.company_id, TaxAccount.is_active)
            ).all()
        }
        self._loaded = True

    def role(self, role: AccountRole) -> int:
        self._load()
        ledger = self._roles.get(role)
        if ledger is None:
            raise PostingError(
                f"The {ROLE_RULES[role].label} ledger is not set for this company. Set it in Accounts > Posting set-up."
            )
        return ledger

    def tax(self, component: TaxAccountComponent, direction: TaxAccountDirection) -> int:
        self._load()
        ledger = self._taxes.get((component, direction))
        if ledger is None:
            raise PostingError(
                f"The {direction.lower()} {component} ledger is not set for this company. "
                "Set it in Accounts > Posting set-up."
            )
        return ledger

    def for_category(self, item_category_id: int | None, kind: str, fallback: AccountRole) -> int:
        """kind: sales / purchase / stock / cogs. The category's own ledger, else the company default."""
        if item_category_id is not None:
            if item_category_id not in self._categories:
                self._categories[item_category_id] = self.db.scalar(
                    select(ItemCategoryAccount).where(
                        ItemCategoryAccount.company_id == self.company_id,
                        ItemCategoryAccount.item_category_id == item_category_id,
                        ItemCategoryAccount.is_active,
                    )
                )
            row = self._categories[item_category_id]
            ledger = getattr(row, f"{kind}_gl_account_id", None) if row else None
            if ledger is not None:
                return int(ledger)
        return self.role(fallback)


class PostingService:
    def __init__(self, db: Session, user_id: int | None) -> None:
        self._db = db
        self._user_id = user_id

    def accounts(self, company_id: int) -> AccountResolver:
        return AccountResolver(self._db, company_id)

    def is_posting(self, company_id: int, on: date) -> bool:
        """Whether a document of this company dated `on` goes to the ledger."""
        start = self._db.scalar(select(Company.accounting_start_date).where(Company.id == company_id))
        return start is not None and on >= start

    # ------------------------------------------------------------------ post
    def post(
        self,
        *,
        company_id: int,
        journal_date: date,
        journal_type: JournalJournalType,
        source_type: str,
        source_id: int,
        lines: Sequence[Line],
        branch_id: int | None = None,
        narration: str | None = None,
    ) -> Journal | None:
        """Write the journal for one document; None when the company does not post on that date (or all lines
        are zero)."""
        if not self.is_posting(company_id, journal_date):
            return None
        normal = _normalise(lines)
        if not normal:
            return None
        return self._write(
            company_id=company_id,
            journal_date=journal_date,
            journal_type=journal_type,
            source_type=source_type,
            source_id=source_id,
            lines=normal,
            branch_id=branch_id,
            narration=narration,
            reversed_journal_id=None,
        )

    def reverse(self, *, source_type: str, source_id: int, on: date, narration: str | None = None) -> list[Journal]:
        """Mirror every live journal of a document (dated `on`, or the original date if later); marks them Reversed.
        Nothing to do (and no error) when the document never posted."""
        originals = self._db.scalars(
            select(Journal).where(
                Journal.source_document_type == source_type,
                Journal.source_document_id == source_id,
                Journal.status == "Posted",
                Journal.reversed_journal_id.is_(None),
            )
        ).all()
        reversals = []
        for original in originals:
            entries = self._db.scalars(
                select(GlEntry).where(GlEntry.journal_id == original.id).order_by(GlEntry.line_no)
            ).all()
            mirrored = [
                Line(
                    e.gl_account_id,
                    debit=e.credit,
                    credit=e.debit,
                    customer_id=e.customer_id,
                    supplier_id=e.supplier_id,
                    employee_id=e.employee_id,
                    branch_id=e.branch_id,
                    principal_id=e.principal_id,
                    cost_centre_id=e.cost_centre_id,
                    narration=e.narration,
                )
                for e in entries
            ]
            reversal = self._write(
                company_id=original.company_id,
                journal_date=max(on, original.journal_date),
                journal_type=original.journal_type,
                source_type=source_type,
                source_id=source_id,
                lines=mirrored,
                branch_id=original.branch_id,
                narration=narration or f"Reversal of {original.journal_no}",
                reversed_journal_id=original.id,
            )
            original.status = "Reversed"
            original.updated_at, original.updated_by_user_id = now(), self._user_id
            reversals.append(reversal)
        self._db.flush()
        return reversals

    # ------------------------------------------------------------------ internals
    def _write(
        self,
        *,
        company_id: int,
        journal_date: date,
        journal_type: JournalJournalType,
        source_type: str,
        source_id: int,
        lines: list[Line],
        branch_id: int | None,
        narration: str | None,
        reversed_journal_id: int | None,
    ) -> Journal:
        debit = sum((money(x.debit) for x in lines), ZERO)
        credit = sum((money(x.credit) for x in lines), ZERO)
        if debit != credit:
            raise PostingError(f"The journal does not balance (debit {debit}, credit {credit}).")
        self._check_ledgers(company_id, lines)
        year, period = self._open_period(company_id, journal_date)
        stamp = now()
        journal = Journal(
            journal_no=self._next_number(company_id, year),
            company_id=company_id,
            branch_id=branch_id,
            journal_date=journal_date,
            fiscal_year_id=year.id,
            accounting_period_id=period.id,
            journal_type=journal_type,
            source_document_type=source_type,
            source_document_id=source_id,
            narration=(narration or "")[:500] or None,
            total_debit=debit,
            total_credit=credit,
            status="Posted",
            reversed_journal_id=reversed_journal_id,
            posted_by_user_id=self._user_id,
            posted_at=stamp,
            created_at=stamp,
            created_by_user_id=self._user_id,
        )
        self._db.add(journal)
        self._db.flush()
        for number, line in enumerate(lines, start=1):
            party = (
                "Customer"
                if line.customer_id
                else "Supplier"
                if line.supplier_id
                else ("Employee" if line.employee_id else None)
            )
            self._db.add(
                GlEntry(
                    journal_id=journal.id,
                    line_no=number,
                    entry_date=journal_date,
                    gl_account_id=line.gl_account_id,
                    debit=money(line.debit),
                    credit=money(line.credit),
                    cost_centre_id=line.cost_centre_id,
                    principal_id=line.principal_id,
                    branch_id=line.branch_id if line.branch_id is not None else branch_id,
                    party_type=party,
                    customer_id=line.customer_id,
                    supplier_id=line.supplier_id,
                    employee_id=line.employee_id,
                    narration=(line.narration or "")[:300] or None,
                )
            )
        self._db.flush()
        return journal

    def _check_ledgers(self, company_id: int, lines: list[Line]) -> None:
        ids = {x.gl_account_id for x in lines}
        ledgers = {g.id: g for g in self._db.scalars(select(GlAccount).where(GlAccount.id.in_(ids))).all()}
        for line in lines:
            ledger = ledgers.get(line.gl_account_id)
            if ledger is None or ledger.company_id != company_id:
                raise PostingError("A ledger in this posting does not belong to the company.")
            if not ledger.is_active:
                raise PostingError(f"Ledger {ledger.account_code} {ledger.account_name} is inactive.")
            if ledger.account_type == "Receivable" and not line.customer_id:
                raise PostingError(f"{ledger.account_name} needs the customer on the line.")
            if ledger.account_type == "Payable" and not line.supplier_id:
                raise PostingError(f"{ledger.account_name} needs the supplier on the line.")

    def _open_period(self, company_id: int, on: date) -> tuple[FiscalYear, AccountingPeriod]:
        code = self._db.scalar(select(Company.code).where(Company.id == company_id))
        year = self._db.scalar(
            select(FiscalYear).where(
                FiscalYear.company_id == company_id,
                FiscalYear.is_active,
                FiscalYear.start_date <= on,
                FiscalYear.end_date >= on,
            )
        )
        day = f"{on.day} {_MONTHS[on.month - 1]} {on.year}"
        if year is None:
            raise PostingError(f"No financial year of {code} covers {day}. Add it in Accounts > Financial years.")
        if year.is_closed:
            raise PostingError(f"{year.code} of {code} is closed; nothing can be posted dated {day}.")
        period = self._db.scalar(
            select(AccountingPeriod).where(
                AccountingPeriod.fiscal_year_id == year.id,
                AccountingPeriod.period_month == date(on.year, on.month, 1),
            )
        )
        if period is None:
            raise PostingError(f"{year.code} of {code} has no month for {day}.")
        if period.is_locked:
            raise PostingError(
                f"{_MONTHS[on.month - 1]} {on.year} is locked for {code}; nothing can be posted dated {day}. "
                "Unlock it in Accounts > Financial years if this is a correction."
            )
        return year, period

    def _next_number(self, company_id: int, year: FiscalYear) -> str:
        return year_document_no(self._db, company_id, year, JOURNAL_SERIES, "JV", self._user_id)


def year_document_no(
    db: Session, company_id: int, year: FiscalYear, document_type: str, letters: str, user_id: int | None
) -> str:
    """The next number of a per-company, per-financial-year series, e.g. JV/26-27/00001; the series is created
    on first use."""
    exists = db.scalar(
        select(NumberSeries.id).where(
            NumberSeries.company_id == company_id,
            NumberSeries.document_type == document_type,
            NumberSeries.is_active,
            (NumberSeries.fiscal_year_id == year.id) | NumberSeries.fiscal_year_id.is_(None),
        )
    )
    if exists is None:
        short = year.code.removeprefix("FY")  # 2026-27
        db.add(
            NumberSeries(
                company_id=company_id,
                document_type=document_type,
                fiscal_year_id=year.id,
                prefix=f"{letters}/{short[2:]}/" if len(short) > 4 else f"{letters}/{short}/",
                next_number=1,
                padding=5,
                created_at=now(),
                created_by_user_id=user_id,
            )
        )
        db.flush()
    return next_document_no(db, company_id=company_id, document_type=document_type, fiscal_year_id=year.id)


def _normalise(lines: Sequence[Line]) -> list[Line]:
    """Round, move negatives to the other side, drop zero lines."""
    out = []
    for line in lines:
        net = line.net()
        if net == ZERO:
            continue
        out.append(
            Line(
                line.gl_account_id,
                debit=net if net > ZERO else ZERO,
                credit=-net if net < ZERO else ZERO,
                customer_id=line.customer_id,
                supplier_id=line.supplier_id,
                employee_id=line.employee_id,
                branch_id=line.branch_id,
                principal_id=line.principal_id,
                cost_centre_id=line.cost_centre_id,
                narration=line.narration,
            )
        )
    return out
