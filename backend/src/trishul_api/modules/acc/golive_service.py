"""Switching a company's accounting on: the readiness checklist and the accounting start date.

From the start date, the company's documents post to the ledger (posting.PostingService.is_posting). It can only
be set when nothing that posting needs is missing: PAN and state, a financial year covering the date with that
month open, every posting role and required GST ledger, and an active GSTIN. Other gaps are warnings (branches
without a GSTIN or cash account, no bank account, opening balances not loaded yet).

The date must be today or later: documents saved before going live never posted, so an earlier date would leave
them out of the books. It can be moved or cleared only while the company has no journal yet.
"""

import re
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import ApiError, Conflict
from trishul_api.db.models import (
    AccountingPeriod,
    BankAccount,
    Branch,
    Company,
    FiscalYear,
    GstinRegistration,
    Journal,
    OpeningBalance,
)
from trishul_api.modules.acc.common import now, require_company
from trishul_api.modules.acc.golive_schemas import AccountingStart, AccountingStatus, ReadinessCheck
from trishul_api.modules.acc.setup_service import SetupService

PAN = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _check(code: str, label: str, ok: bool, detail_ok: str, detail_bad: str, route: str | None,
           *, blocking: bool = True) -> ReadinessCheck:  # fmt: skip
    status = "ok" if ok else ("missing" if blocking else "warning")
    return ReadinessCheck(code=code, label=label, status=status, detail=detail_ok if ok else detail_bad,
                          fix_route=None if ok else route)  # fmt: skip


class GoLiveService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    def status(self, company_id: int, start_date: date | None) -> AccountingStatus:
        company = require_company(self._db, self._actor, company_id)
        on = start_date or company.accounting_start_date or date.today()
        checks = self._checks(company, on)
        journals = self._db.scalar(select(func.count()).where(Journal.company_id == company.id)) or 0
        return AccountingStatus(
            company_id=company.id,
            company_code=company.code,
            accounting_start_date=company.accounting_start_date,
            journal_count=journals,
            start_date_checked=on,
            checks=checks,
            can_start=all(c.status != "missing" for c in checks),
        )

    def start(self, company_id: int, data: AccountingStart) -> AccountingStatus:
        company = require_company(self._db, self._actor, company_id)
        if data.start_date < date.today():
            raise ApiError(
                "The start date can't be in the past: documents saved before going live never posted.",
                errors={"startDate": ["Today or later."]},
            )
        self._no_journals(company, "moved")
        missing = [c.label for c in self._checks(company, data.start_date) if c.status == "missing"]
        if missing:
            raise ApiError(f"{company.code} can't start accounting yet. Missing: {', '.join(missing)}.")
        company.accounting_start_date = data.start_date
        company.updated_at, company.updated_by_user_id = now(), self._actor.id
        self._db.commit()
        return self.status(company.id, data.start_date)

    def stop(self, company_id: int) -> AccountingStatus:
        company = require_company(self._db, self._actor, company_id)
        self._no_journals(company, "cleared")
        if company.accounting_start_date is not None:
            company.accounting_start_date = None
            company.updated_at, company.updated_by_user_id = now(), self._actor.id
            self._db.commit()
        return self.status(company.id, None)

    def _no_journals(self, company: Company, what: str) -> None:
        if company.accounting_start_date is None:
            return
        if self._db.scalar(select(Journal.id).where(Journal.company_id == company.id).limit(1)) is not None:
            raise Conflict(
                f"{company.code} has posted journals since {company.accounting_start_date:%d %b %Y}; "
                f"the start date can't be {what} any more."
            )

    def _checks(self, company: Company, on: date) -> list[ReadinessCheck]:
        org = "/hr/organization"
        pan = (company.pan or "").upper()
        checks = [
            _check("pan", "PAN", bool(PAN.match(pan)), f"PAN {pan}.",
                   "Enter the company's PAN (5 letters, 4 digits, 1 letter)." if not pan
                   else f"{pan} is not a valid PAN.", org),
            _check("state", "State", company.state_id is not None, "Registered office state recorded.",
                   "Enter the state of the registered office.", org),
        ]  # fmt: skip

        year = self._db.scalar(
            select(FiscalYear).where(
                FiscalYear.company_id == company.id,
                FiscalYear.is_active,
                FiscalYear.start_date <= on,
                FiscalYear.end_date >= on,
            )
        )
        day = f"{on.day} {_MONTHS[on.month - 1]} {on.year}"
        locked = (
            year is not None
            and self._db.scalar(
                select(AccountingPeriod.is_locked).where(
                    AccountingPeriod.fiscal_year_id == year.id,
                    AccountingPeriod.period_month == date(on.year, on.month, 1),
                )
            )
            is True
        )
        checks.append(
            _check(
                "year",
                "Financial year",
                year is not None and not year.is_closed and not locked,
                f"{year.code if year else ''} covers {day}, month open.",
                f"No open financial year covers {day}."
                if year is None or year.is_closed
                else f"{_MONTHS[on.month - 1]} {on.year} is locked.",
                "/accounts/setup/fiscal-years",
            )
        )

        missing = SetupService(self._db, self._actor).posting_setup(company.id).missing
        checks.append(
            _check(
                "posting",
                "Posting set-up",
                not missing,
                "Every ledger posting needs is set.",
                f"Not set: {', '.join(missing[:6])}{' …' if len(missing) > 6 else ''}.",
                "/accounts/setup/posting",
            )
        )

        gstins = (
            self._db.scalar(
                select(func.count()).where(GstinRegistration.company_id == company.id, GstinRegistration.is_active)
            )
            or 0
        )
        checks.append(
            _check(
                "gstin",
                "GST registration",
                gstins > 0,
                f"{gstins} active GSTIN(s).",
                "Register the company's GSTIN.",
                "/accounts/setup/gst",
            )
        )
        branches = self._db.execute(
            select(Branch.id, Branch.gstin_registration_id).where(Branch.company_id == company.id, Branch.is_active)
        ).all()
        unlinked = sum(1 for b in branches if b.gstin_registration_id is None)
        checks.append(
            _check(
                "branch_gstin",
                "Branches linked to a GSTIN",
                unlinked == 0,
                f"All {len(branches)} branches linked.",
                f"{unlinked} of {len(branches)} branches have no GSTIN: their invoices show none.",
                "/accounts/setup/gst",
                blocking=False,
            )
        )
        accounts = self._db.execute(
            select(BankAccount.account_type, BankAccount.branch_id).where(
                BankAccount.company_id == company.id, BankAccount.is_active
            )
        ).all()
        banks = sum(1 for a in accounts if a.account_type != "Cash")
        checks.append(
            _check(
                "bank",
                "Bank account",
                banks > 0,
                f"{banks} bank account(s).",
                "No bank account: bank receipts and payments can't post.",
                "/accounts/setup/bank-accounts",
                blocking=False,
            )
        )
        with_cash = {a.branch_id for a in accounts if a.account_type == "Cash"}
        no_cash = sum(1 for b in branches if b.id not in with_cash)
        checks.append(
            _check(
                "cash",
                "Branch cash accounts",
                no_cash == 0,
                "Every branch has a cash account.",
                f"{no_cash} of {len(branches)} branches have no cash account: their cash receipts can't post.",
                "/accounts/setup/bank-accounts",
                blocking=False,
            )
        )
        opening = (
            self._db.scalar(
                select(func.count()).where(OpeningBalance.company_id == company.id, OpeningBalance.is_active)
            )
            or 0
        )
        checks.append(
            _check(
                "opening",
                "Opening balances",
                opening > 0,
                f"{opening} opening balance(s) loaded.",
                "None loaded yet: balances start at zero until they are imported (Phase 4).",
                None,
                blocking=False,
            )
        )
        return checks
