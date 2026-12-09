"""Branch cash reconciliation (step 3.5): the daily cash count.

Once a day a branch counts its cash and enters the amount (optionally note by note). The books' figure is the
balance of the branch's cash account at the end of that day: opening balance + cash in - cash out (deposits to the
bank are contra vouchers, so they are already in cash out). The day's cash receipts are listed by collector.

  counted = books      Matched (done)
  counted ≠ books      Mismatch: a reason is required; someone other than the person who counted approves it (the
                       difference posts: short  Dr Cash Short / Excess  Cr cash;  excess  Dr cash  Cr Cash Short /
                       Excess, dated the count's day), or escalates it with a note. A Mismatch or Escalated count can
                       be recounted (books re-read); approving checks the books have not changed since the count.

One count per branch and day (the table's unique key: branch, date, collector — collector is left empty). Only for
days the company posts (accounting start date) and branches with a cash account.
"""

import json
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session, aliased

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import ApiError, Conflict, Forbidden, NotFound
from trishul_api.common.schemas import Page
from trishul_api.db.models import (
    AppUser,
    BankAccount,
    Branch,
    CashReconciliation,
    Employee,
    GlEntry,
    Journal,
    Receipt,
)
from trishul_api.modules.acc.cash_schemas import (
    DENOMINATIONS,
    CashCollector,
    CashCountCreate,
    CashCountDetail,
    CashCountItem,
    CashCountQuery,
    CashDay,
    CashDecision,
    CashRecount,
    Denomination,
)
from trishul_api.modules.acc.common import now, require_company
from trishul_api.modules.acc.posting import ZERO, Line, PostingService, money

SOURCE = "CASH_COUNT"
OPEN_FOR_DECISION = ("Mismatch", "Escalated")


def _person(user: Any, employee: Any) -> Any:
    return func.coalesce(employee.first_name + " " + func.coalesce(employee.last_name, ""), user.username)


class CashCountService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    # ------------------------------------------------------------------ the books for a day
    def day(self, branch_id: int, on: date) -> CashDay:
        branch = self._branch(branch_id)
        account = self._cash_account(branch)
        self._check_posting(branch, on)
        return self._day(branch, account, on)

    def _day(self, branch: Branch, account: BankAccount, on: date) -> CashDay:
        ledger = account.gl_account_id
        opening = self._db.scalar(
            select(func.coalesce(func.sum(GlEntry.debit - GlEntry.credit), 0)).where(
                GlEntry.gl_account_id == ledger, GlEntry.entry_date < on
            )
        )
        cash_in, cash_out = self._db.execute(
            select(func.coalesce(func.sum(GlEntry.debit), 0), func.coalesce(func.sum(GlEntry.credit), 0)).where(
                GlEntry.gl_account_id == ledger, GlEntry.entry_date == on
            )
        ).one()
        deposited = self._db.scalar(
            select(func.coalesce(func.sum(GlEntry.credit), 0))
            .join(Journal, Journal.id == GlEntry.journal_id)
            .where(GlEntry.gl_account_id == ledger, GlEntry.entry_date == on, Journal.journal_type == "Contra")
        )
        opening, cash_in, cash_out = money(opening or 0), money(cash_in or 0), money(cash_out or 0)
        count_id = self._db.scalar(
            select(CashReconciliation.id).where(
                CashReconciliation.branch_id == branch.id,
                CashReconciliation.recon_date == on,
                CashReconciliation.collector_employee_id.is_(None),
            )
        )
        return CashDay(
            branch_id=branch.id,
            branch_name=branch.name,
            company_id=branch.company_id,
            recon_date=on,
            cash_account_id=account.id,
            cash_account_name=account.account_name or "Cash",
            opening_amount=opening,
            cash_in_amount=cash_in,
            cash_out_amount=cash_out,
            deposited_amount=money(deposited or 0),
            expected_amount=opening + cash_in - cash_out,
            collectors=self._collectors(branch.id, account.id, on),
            count_id=count_id,
        )

    def _collectors(self, branch_id: int, account_id: int, on: date) -> list[CashCollector]:
        rows = self._db.execute(
            select(
                Receipt.collected_by_employee_id,
                Employee.first_name,
                Employee.last_name,
                func.count(Receipt.id),
                func.sum(Receipt.amount),
            )
            .outerjoin(Employee, Employee.id == Receipt.collected_by_employee_id)
            .where(
                Receipt.branch_id == branch_id,
                Receipt.receipt_date == on,
                Receipt.payment_mode == "Cash",
                Receipt.status == "Posted",
                or_(Receipt.bank_account_id.is_(None), Receipt.bank_account_id == account_id),
            )
            .group_by(Receipt.collected_by_employee_id, Employee.first_name, Employee.last_name)
            .order_by(func.sum(Receipt.amount).desc())
        ).all()
        return [
            CashCollector(
                employee_id=employee_id,
                name=" ".join(p for p in (first, last) if p) if employee_id else "At the branch",
                receipts=int(n),
                amount=money(amount or 0),
            )
            for employee_id, first, last, n, amount in rows
        ]

    # ------------------------------------------------------------------ count, recount, decide
    def create(self, data: CashCountCreate) -> CashCountDetail:
        branch = self._branch(data.branch_id)
        account = self._cash_account(branch)
        if data.recon_date > date.today():
            raise ApiError("Cash is counted for today or an earlier day.", errors={"reconDate": ["In the future."]})
        self._check_posting(branch, data.recon_date)
        day = self._day(branch, account, data.recon_date)
        if day.count_id is not None:
            raise Conflict(
                f"{branch.name} already has a cash count for {data.recon_date:%d %b %Y}; recount it instead."
            )
        row = CashReconciliation(
            branch_id=branch.id,
            recon_date=data.recon_date,
            collector_employee_id=None,
            bank_account_id=account.id,
            created_by_user_id=self._actor.id,
        )
        row.counted_by_user_id = self._actor.id
        self._apply(row, day, data.counted_amount, data.denominations, data.reason)
        self._db.add(row)
        self._db.commit()
        return self.get(row.id)

    def recount(self, count_id: int, data: CashRecount) -> CashCountDetail:
        row = self._require(count_id)
        if row.status not in OPEN_FOR_DECISION:
            raise Conflict(f"This count is {row.status.lower()}; it can't be changed.")
        branch = self._branch(row.branch_id)
        day = self._day(branch, self._cash_account(branch), row.recon_date)
        self._apply(row, day, data.counted_amount, data.denominations, data.reason)
        row.decision_note = None
        row.counted_by_user_id = self._actor.id
        row.updated_at, row.updated_by_user_id = now(), self._actor.id
        self._db.commit()
        return self.get(row.id)

    def approve(self, count_id: int, data: CashDecision) -> CashCountDetail:
        row = self._for_decision(count_id)
        branch = self._branch(row.branch_id)
        account = self._cash_account(branch)
        books = self._day(branch, account, row.recon_date).expected_amount
        if books != money(row.expected_amount):
            raise Conflict(
                f"The books for this day changed since the count (now ₹{books:,.2f}, counted against "
                f"₹{money(row.expected_amount):,.2f}). Recount it first."
            )
        difference = money(row.counted_amount) - money(row.expected_amount)
        posting = PostingService(self._db, self._actor.id)
        ledger = posting.accounts(branch.company_id).role("CASH_DIFFERENCE")
        cash, size = account.gl_account_id, abs(difference)
        word = "short" if difference < ZERO else "excess"
        lines = (
            [Line.dr(ledger, size, branch_id=branch.id), Line.cr(cash, size, branch_id=branch.id)]
            if difference < ZERO
            else [Line.dr(cash, size, branch_id=branch.id), Line.cr(ledger, size, branch_id=branch.id)]
        )
        journal = posting.post(
            company_id=branch.company_id,
            journal_date=row.recon_date,
            journal_type="Manual",
            source_type=SOURCE,
            source_id=row.id,
            lines=lines,
            branch_id=branch.id,
            narration=f"Cash {word} at {branch.name} on {row.recon_date:%d %b %Y}: {row.reason or ''}"[:500],
        )
        row.journal_id = journal.id if journal is not None else None
        row.status = "Approved"
        row.approved_by_user_id, row.approved_at = self._actor.id, now()
        row.decision_note = data.note
        row.updated_at, row.updated_by_user_id = now(), self._actor.id
        self._db.commit()
        return self.get(row.id)

    def escalate(self, count_id: int, data: CashDecision) -> CashCountDetail:
        if not (data.note or "").strip():
            raise ApiError("Say why the difference is escalated.", errors={"note": ["Required."]})
        row = self._for_decision(count_id)
        if row.status != "Mismatch":
            raise Conflict("This count is already escalated.")
        row.status = "Escalated"
        row.decision_note = data.note
        row.updated_at, row.updated_by_user_id = now(), self._actor.id
        self._db.commit()
        return self.get(row.id)

    # ------------------------------------------------------------------ read
    def search(self, query: CashCountQuery) -> Page[CashCountItem]:
        require_company(self._db, self._actor, query.company_id)
        conditions: list[Any] = [Branch.company_id == query.company_id, CashReconciliation.is_active]
        if self._actor.branch_ids is not None:
            conditions.append(CashReconciliation.branch_id.in_(self._actor.branch_ids or [0]))
        if query.branch_id is not None:
            conditions.append(CashReconciliation.branch_id == query.branch_id)
        if query.status is not None:
            conditions.append(CashReconciliation.status == query.status)
        if query.date_from is not None:
            conditions.append(CashReconciliation.recon_date >= query.date_from)
        if query.date_to is not None:
            conditions.append(CashReconciliation.recon_date <= query.date_to)
        total = self._db.scalar(
            select(func.count(CashReconciliation.id))
            .join(Branch, Branch.id == CashReconciliation.branch_id)
            .where(*conditions)
        )
        rows = self._db.execute(
            self._select()
            .where(*conditions)
            .order_by(CashReconciliation.recon_date.desc(), Branch.name)
            .offset((query.page - 1) * query.page_size)
            .limit(query.page_size)
        ).all()
        return Page(items=[_item(r) for r in rows], total=total or 0, page=query.page, page_size=query.page_size)

    def get(self, count_id: int) -> CashCountDetail:
        row = self._require(count_id)
        listed = self._db.execute(self._select().where(CashReconciliation.id == row.id)).one()
        account = self._db.get(BankAccount, row.bank_account_id) if row.bank_account_id else None
        journal = self._db.get(Journal, row.journal_id) if row.journal_id else None
        branch = self._db.get(Branch, row.branch_id)
        assert branch is not None
        return CashCountDetail(
            **_item(listed).model_dump(),
            company_id=branch.company_id,
            cash_account_id=row.bank_account_id,
            cash_account_name=(account.account_name or "Cash") if account else None,
            opening_amount=row.opening_amount,
            cash_in_amount=row.cash_in_amount,
            cash_out_amount=row.cash_out_amount,
            deposited_amount=money(row.deposited_amount or 0),
            denominations=_read_denominations(row.denominations),
            reason=row.reason,
            decision_note=row.decision_note,
            approved_at=row.approved_at,
            journal_id=row.journal_id,
            journal_no=journal.journal_no if journal else None,
            counted_by_user_id=row.counted_by_user_id,
            collectors=self._collectors(row.branch_id, row.bank_account_id or 0, row.recon_date),
        )

    # ------------------------------------------------------------------ helpers
    def _apply(
        self,
        row: CashReconciliation,
        day: CashDay,
        counted: Decimal,
        denominations: list[Denomination] | None,
        reason: str | None,
    ) -> None:
        counted = money(counted)
        if denominations:
            _check_denominations(denominations, counted)
        reason = (reason or "").strip() or None
        if counted != day.expected_amount and reason is None:
            raise ApiError(
                f"The count differs from the books (₹{day.expected_amount:,.2f}) by "
                f"₹{counted - day.expected_amount:,.2f}. Give a reason.",
                errors={"reason": ["Required when the count differs from the books."]},
            )
        row.opening_amount = day.opening_amount
        row.cash_in_amount = day.cash_in_amount
        row.cash_out_amount = day.cash_out_amount
        row.deposited_amount = day.deposited_amount
        row.expected_amount = day.expected_amount
        row.counted_amount = counted
        row.denominations = (
            json.dumps({str(d.value): d.count for d in denominations if d.count}) if denominations else None
        )
        row.reason = reason
        row.status = "Matched" if counted == day.expected_amount else "Mismatch"

    def _for_decision(self, count_id: int) -> CashReconciliation:
        row = self._require(count_id)
        if row.status not in OPEN_FOR_DECISION:
            raise Conflict(f"This count is {row.status.lower()}; there is nothing to decide.")
        if row.counted_by_user_id == self._actor.id:
            raise Forbidden("A cash difference is approved by someone other than the person who counted.")
        return row

    def _require(self, count_id: int) -> CashReconciliation:
        row = self._db.get(CashReconciliation, count_id)
        if row is None or not row.is_active or not self._actor.can_use_branch(row.branch_id):
            raise NotFound("Cash count not found.")
        return row

    def _branch(self, branch_id: int) -> Branch:
        branch = self._db.get(Branch, branch_id)
        if branch is None or not self._actor.can_use_branch(branch_id):
            raise NotFound("Branch not found.")
        require_company(self._db, self._actor, branch.company_id)
        return branch

    def _cash_account(self, branch: Branch) -> BankAccount:
        account = self._db.scalars(
            select(BankAccount)
            .where(
                BankAccount.branch_id == branch.id,
                BankAccount.account_type == "Cash",
                BankAccount.is_active,
            )
            .order_by(BankAccount.id)
        ).first()
        if account is None:
            raise ApiError(
                f"{branch.name} has no cash account. Add one in Accounts > Bank & cash accounts.",
                errors={"branchId": ["No cash account."]},
            )
        return account

    def _check_posting(self, branch: Branch, on: date) -> None:
        if not PostingService(self._db, self._actor.id).is_posting(branch.company_id, on):
            raise ApiError(
                "Accounting is not switched on for this company on that day, so the books have no cash figure.",
                errors={"reconDate": ["Before the accounting start date."]},
            )

    def _select(self) -> Select[Any]:
        counter_user, counter_emp = aliased(AppUser), aliased(Employee)
        approver_user, approver_emp = aliased(AppUser), aliased(Employee)
        return (
            select(
                CashReconciliation,
                Branch.name,
                _person(counter_user, counter_emp),
                _person(approver_user, approver_emp),
            )
            .join(Branch, Branch.id == CashReconciliation.branch_id)
            .outerjoin(counter_user, counter_user.id == CashReconciliation.counted_by_user_id)
            .outerjoin(counter_emp, counter_emp.id == counter_user.employee_id)
            .outerjoin(approver_user, approver_user.id == CashReconciliation.approved_by_user_id)
            .outerjoin(approver_emp, approver_emp.id == approver_user.employee_id)
        )


def _item(r: Any) -> CashCountItem:
    row: CashReconciliation = r[0]
    expected, counted = money(row.expected_amount), money(row.counted_amount)
    return CashCountItem(
        id=row.id,
        branch_id=row.branch_id,
        branch_name=r[1],
        recon_date=row.recon_date,
        expected_amount=expected,
        counted_amount=counted,
        difference_amount=counted - expected,
        status=row.status,
        counted_by=r[2],
        approved_by=r[3],
    )


def _check_denominations(denominations: list[Denomination], counted: Decimal) -> None:
    seen: set[int] = set()
    for d in denominations:
        if d.value not in DENOMINATIONS:
            raise ApiError(f"₹{d.value} is not a note or coin.", errors={"denominations": ["Unknown value."]})
        if d.value in seen:
            raise ApiError(f"₹{d.value} is listed twice.", errors={"denominations": ["Listed twice."]})
        seen.add(d.value)
    total = money(sum(d.value * d.count for d in denominations))
    if total != counted:
        raise ApiError(
            f"The notes and coins add up to ₹{total:,.2f}, not ₹{counted:,.2f}.",
            errors={"denominations": ["Does not add up to the amount."]},
        )


def _read_denominations(text: str | None) -> list[Denomination] | None:
    if not text:
        return None
    counts = json.loads(text)
    return [Denomination(value=v, count=int(counts[str(v)])) for v in DENOMINATIONS if str(v) in counts]
