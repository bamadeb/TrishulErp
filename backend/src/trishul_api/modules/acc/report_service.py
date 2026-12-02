"""Ledger screens: journals, an account's ledger, the trial balance (all per company, read only).

Balances are debit-positive. Reversed journals and their reversals both stay in the ledger, so they net to nil
and the history shows both. Opening balances from go-live (Phase 4) will add to the opening figures here.
"""

from collections import defaultdict
from decimal import Decimal

from sqlalchemy import Select, case, func, or_, select
from sqlalchemy.orm import Session, aliased

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import NotFound
from trishul_api.common.schemas import Page
from trishul_api.db.models import (
    AccountClass,
    AccountGroup,
    AppUser,
    Branch,
    Customer,
    Employee,
    GlAccount,
    GlEntry,
    Journal,
    Principal,
    Supplier,
)
from trishul_api.modules.acc.common import require_company, visible_company_ids
from trishul_api.modules.acc.report_schemas import (
    AccountLedger,
    AccountLedgerQuery,
    JournalDetail,
    JournalLineOut,
    JournalListItem,
    JournalQuery,
    LedgerEntryOut,
    TrialBalance,
    TrialBalanceQuery,
    TrialBalanceRow,
)

ZERO = Decimal(0)
LEDGER_LIMIT = 2000


def _party() -> object:
    """Customer, supplier or employee name of a ledger line."""
    return func.coalesce(
        Customer.name, Supplier.name, Employee.first_name + " " + func.coalesce(Employee.last_name, "")
    )


class ReportService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    # ------------------------------------------------------------------ journals
    def journals(self, query: JournalQuery) -> Page[JournalListItem]:
        require_company(self._db, self._actor, query.company_id)
        statement = self._journal_select().where(Journal.company_id == query.company_id)
        if query.date_from:
            statement = statement.where(Journal.journal_date >= query.date_from)
        if query.date_to:
            statement = statement.where(Journal.journal_date <= query.date_to)
        if query.journal_type:
            statement = statement.where(Journal.journal_type == query.journal_type)
        if query.search:
            like = f"%{query.search.strip()}%"
            statement = statement.where(or_(Journal.journal_no.like(like), Journal.narration.like(like)))
        total = self._db.scalar(select(func.count()).select_from(statement.order_by(None).subquery())) or 0
        rows = (
            self._db.execute(
                statement.order_by(Journal.journal_date.desc(), Journal.id.desc())
                .offset((query.page - 1) * query.page_size)
                .limit(query.page_size)
            )
            .mappings()
            .all()
        )
        return Page(
            items=[JournalListItem.model_validate(r) for r in rows],
            total=total,
            page=query.page,
            page_size=query.page_size,
        )

    def journal(self, journal_id: int) -> JournalDetail:
        journal = self._db.get(Journal, journal_id)
        if journal is None or journal.company_id not in visible_company_ids(self._db, self._actor):
            raise NotFound("Journal not found.")
        head = self._db.execute(self._journal_select().where(Journal.id == journal.id)).mappings().one()
        posted_by = self._db.scalar(
            select(func.coalesce(Employee.first_name + " " + func.coalesce(Employee.last_name, ""), AppUser.username))
            .select_from(AppUser)
            .outerjoin(Employee, Employee.id == AppUser.employee_id)
            .where(AppUser.id == journal.posted_by_user_id)
        )
        reversal = self._db.scalar(select(Journal.id).where(Journal.reversed_journal_id == journal.id))
        line_branch = aliased(Branch)
        lines = (
            self._db.execute(
                select(
                    GlEntry.line_no,
                    GlEntry.gl_account_id,
                    GlAccount.account_code,
                    GlAccount.account_name,
                    GlEntry.debit,
                    GlEntry.credit,
                    func.trim(_party()).label("party"),
                    line_branch.name.label("branch_name"),
                    Principal.name.label("brand_name"),
                    GlEntry.narration,
                )
                .join(GlAccount, GlAccount.id == GlEntry.gl_account_id)
                .outerjoin(Customer, Customer.id == GlEntry.customer_id)
                .outerjoin(Supplier, Supplier.id == GlEntry.supplier_id)
                .outerjoin(Employee, Employee.id == GlEntry.employee_id)
                .outerjoin(line_branch, line_branch.id == GlEntry.branch_id)
                .outerjoin(Principal, Principal.id == GlEntry.principal_id)
                .where(GlEntry.journal_id == journal.id)
                .order_by(GlEntry.line_no)
            )
            .mappings()
            .all()
        )
        return JournalDetail(
            **dict(head),
            posted_by=(posted_by or "").strip() or None,
            posted_at=journal.posted_at,
            reversed_by_journal_id=reversal,
            lines=[JournalLineOut.model_validate(r) for r in lines],
        )

    def _journal_select(self) -> Select:  # type: ignore[type-arg]
        return select(
            Journal.id,
            Journal.journal_no,
            Journal.journal_date,
            Journal.journal_type,
            Journal.source_document_type,
            Journal.source_document_id,
            Journal.narration,
            Journal.total_debit.label("total"),
            Journal.status,
            Journal.reversed_journal_id,
            Branch.name.label("branch_name"),
        ).outerjoin(Branch, Branch.id == Journal.branch_id)

    # ------------------------------------------------------------------ account ledger
    def ledger(self, query: AccountLedgerQuery) -> AccountLedger:
        require_company(self._db, self._actor, query.company_id)
        account = self._db.execute(
            select(GlAccount, AccountClass.class_type)
            .join(AccountGroup, AccountGroup.id == GlAccount.account_group_id)
            .join(AccountClass, AccountClass.id == AccountGroup.account_class_id)
            .where(GlAccount.id == query.gl_account_id, GlAccount.company_id == query.company_id)
        ).first()
        if account is None:
            raise NotFound("Ledger not found.")
        gl, class_type = account
        filters = [GlEntry.gl_account_id == gl.id]
        if query.customer_id:
            filters.append(GlEntry.customer_id == query.customer_id)
        if query.supplier_id:
            filters.append(GlEntry.supplier_id == query.supplier_id)
        if query.branch_id:
            filters.append(GlEntry.branch_id == query.branch_id)
        opening = Decimal(
            self._db.scalar(
                select(func.coalesce(func.sum(GlEntry.debit - GlEntry.credit), 0)).where(
                    *filters, GlEntry.entry_date < query.date_from
                )
            )
            or 0
        )
        rows = (
            self._db.execute(
                select(
                    GlEntry.entry_date,
                    GlEntry.journal_id,
                    Journal.journal_no,
                    Journal.journal_type,
                    Journal.source_document_type,
                    Journal.source_document_id,
                    func.coalesce(GlEntry.narration, Journal.narration).label("narration"),
                    func.trim(_party()).label("party"),
                    GlEntry.debit,
                    GlEntry.credit,
                )
                .join(Journal, Journal.id == GlEntry.journal_id)
                .outerjoin(Customer, Customer.id == GlEntry.customer_id)
                .outerjoin(Supplier, Supplier.id == GlEntry.supplier_id)
                .outerjoin(Employee, Employee.id == GlEntry.employee_id)
                .where(*filters, GlEntry.entry_date >= query.date_from, GlEntry.entry_date <= query.date_to)
                .order_by(GlEntry.entry_date, GlEntry.journal_id, GlEntry.line_no)
                .limit(LEDGER_LIMIT + 1)
            )
            .mappings()
            .all()
        )
        truncated = len(rows) > LEDGER_LIMIT
        balance, debit_total, credit_total = opening, ZERO, ZERO
        entries = []
        for row in rows[:LEDGER_LIMIT]:
            balance += row["debit"] - row["credit"]
            debit_total += row["debit"]
            credit_total += row["credit"]
            entries.append(LedgerEntryOut(**dict(row), balance=balance))
        if truncated:  # totals must cover the whole period even when the list is cut
            debit_total, credit_total = self._db.execute(
                select(func.coalesce(func.sum(GlEntry.debit), 0), func.coalesce(func.sum(GlEntry.credit), 0)).where(
                    *filters, GlEntry.entry_date >= query.date_from, GlEntry.entry_date <= query.date_to
                )
            ).one()
        return AccountLedger(
            gl_account_id=gl.id,
            account_code=gl.account_code,
            account_name=gl.account_name,
            class_type=class_type,
            date_from=query.date_from,
            date_to=query.date_to,
            opening=opening,
            total_debit=Decimal(debit_total),
            total_credit=Decimal(credit_total),
            closing=opening + Decimal(debit_total) - Decimal(credit_total),
            entries=entries,
            truncated=truncated,
        )

    # ------------------------------------------------------------------ trial balance
    def trial_balance(self, query: TrialBalanceQuery) -> TrialBalance:
        require_company(self._db, self._actor, query.company_id)
        before = GlEntry.entry_date < query.date_from
        within = (GlEntry.entry_date >= query.date_from) & (GlEntry.entry_date <= query.date_to)
        filters = [GlAccount.company_id == query.company_id, GlEntry.entry_date <= query.date_to]
        if query.branch_id:
            filters.append(GlEntry.branch_id == query.branch_id)
        sums = {
            row.gl_account_id: row
            for row in self._db.execute(
                select(
                    GlEntry.gl_account_id,
                    func.sum(case((before, GlEntry.debit - GlEntry.credit), else_=0)).label("opening"),
                    func.sum(case((within, GlEntry.debit), else_=0)).label("debit"),
                    func.sum(case((within, GlEntry.credit), else_=0)).label("credit"),
                )
                .join(GlAccount, GlAccount.id == GlEntry.gl_account_id)
                .where(*filters)
                .group_by(GlEntry.gl_account_id)
            ).all()
        }
        accounts = self._db.execute(
            select(
                GlAccount.id,
                GlAccount.account_code,
                GlAccount.account_name,
                AccountGroup.id.label("group_id"),
                AccountGroup.name.label("group_name"),
                AccountClass.class_type,
            )
            .join(AccountGroup, AccountGroup.id == GlAccount.account_group_id)
            .join(AccountClass, AccountClass.id == AccountGroup.account_class_id)
            .where(GlAccount.company_id == query.company_id)
            .order_by(GlAccount.account_code)
        ).all()
        rows: list[TrialBalanceRow] = []
        totals: dict[str, Decimal] = defaultdict(lambda: ZERO)
        for a in accounts:
            s = sums.get(a.id)
            opening = Decimal(s.opening or 0) if s else ZERO
            debit = Decimal(s.debit or 0) if s else ZERO
            credit = Decimal(s.credit or 0) if s else ZERO
            closing = opening + debit - credit
            if not query.include_zero and not (opening or debit or credit):
                continue
            rows.append(
                TrialBalanceRow(
                    gl_account_id=a.id,
                    account_code=a.account_code,
                    account_name=a.account_name,
                    group_id=a.group_id,
                    group_name=a.group_name,
                    class_type=a.class_type,
                    opening=opening,
                    debit=debit,
                    credit=credit,
                    closing=closing,
                )
            )
            totals["debit"] += debit
            totals["credit"] += credit
            totals["closing_debit"] += closing if closing > 0 else ZERO
            totals["closing_credit"] += -closing if closing < 0 else ZERO
        return TrialBalance(
            company_id=query.company_id,
            date_from=query.date_from,
            date_to=query.date_to,
            rows=rows,
            total_debit=totals["debit"],
            total_credit=totals["credit"],
            closing_debit=totals["closing_debit"],
            closing_credit=totals["closing_credit"],
            balanced=totals["debit"] == totals["credit"] and totals["closing_debit"] == totals["closing_credit"],
        )
