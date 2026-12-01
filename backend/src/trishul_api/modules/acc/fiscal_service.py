"""Financial years and their monthly periods, per company.

A financial year runs twelve months from the company's start month (April by default) and is created with its
twelve periods. A locked period refuses postings dated in it (checked by the posting service in Phase 2); locking
and unlocking record who and when. Years never overlap within a company. Closing a year comes with year-end
(Phase 8); a closed year's months can no longer be unlocked.
"""

from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import Conflict, NotFound
from trishul_api.db.models import AccountingPeriod, AppUser, Company, Employee, FiscalYear
from trishul_api.modules.acc.common import now, require_company, visible_company_ids
from trishul_api.modules.acc.fiscal_schemas import (
    AccCompany,
    AccountingPeriodOut,
    FiscalYearCreate,
    FiscalYearDetail,
    FiscalYearListItem,
    FiscalYearQuery,
)


def _add_months(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


def year_code(start: date) -> str:
    """FY2026-27 for a year starting in 2026 (FY2026 when it runs January to December)."""
    end = _add_months(start, 11)
    return f"FY{start.year}" if end.year == start.year else f"FY{start.year}-{end.year % 100:02d}"


class FiscalYearService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    # ------------------------------------------------------------------ companies
    def companies(self) -> list[AccCompany]:
        ids = visible_company_ids(self._db, self._actor)
        if not ids:
            return []
        rows = self._db.scalars(select(Company).where(Company.id.in_(ids), Company.is_active).order_by(Company.code))
        return [AccCompany.model_validate(c) for c in rows]

    # ------------------------------------------------------------------ years
    def list(self, query: FiscalYearQuery) -> list[FiscalYearListItem]:
        ids = visible_company_ids(self._db, self._actor)
        if query.company_id is not None:
            ids &= {query.company_id}
        if not ids:
            return []
        locked = (
            select(func.count())
            .where(AccountingPeriod.fiscal_year_id == FiscalYear.id, AccountingPeriod.is_locked)
            .scalar_subquery()
        )
        months = select(func.count()).where(AccountingPeriod.fiscal_year_id == FiscalYear.id).scalar_subquery()
        rows = self._db.execute(
            select(
                FiscalYear.id,
                FiscalYear.company_id,
                Company.code.label("company_code"),
                FiscalYear.code,
                FiscalYear.start_date,
                FiscalYear.end_date,
                FiscalYear.is_closed,
                locked.label("locked_months"),
                months.label("month_count"),
            )
            .join(Company, Company.id == FiscalYear.company_id)
            .where(FiscalYear.company_id.in_(ids), FiscalYear.is_active)
            .order_by(Company.code, FiscalYear.start_date.desc())
        ).mappings()
        return [FiscalYearListItem.model_validate(r) for r in rows]

    def get(self, year_id: int) -> FiscalYearDetail:
        year = self._require(year_id)
        company = self._db.get(Company, year.company_id)
        assert company is not None
        locked_by = func.coalesce(Employee.first_name + " " + func.coalesce(Employee.last_name, ""), AppUser.username)
        periods = self._db.execute(
            select(
                AccountingPeriod.id,
                AccountingPeriod.period_month,
                AccountingPeriod.is_locked,
                func.trim(locked_by).label("locked_by"),
                AccountingPeriod.locked_at,
            )
            .outerjoin(AppUser, AppUser.id == AccountingPeriod.locked_by_user_id)
            .outerjoin(Employee, Employee.id == AppUser.employee_id)
            .where(AccountingPeriod.fiscal_year_id == year.id)
            .order_by(AccountingPeriod.period_month)
        ).mappings()
        items = [AccountingPeriodOut.model_validate(p) for p in periods]
        for item in items:
            if not item.is_locked:
                item.locked_by = None
        return FiscalYearDetail(
            id=year.id,
            company_id=year.company_id,
            company_code=company.code,
            code=year.code,
            start_date=year.start_date,
            end_date=year.end_date,
            is_closed=year.is_closed,
            locked_months=sum(1 for p in items if p.is_locked),
            month_count=len(items),
            periods=items,
        )

    def create(self, data: FiscalYearCreate) -> FiscalYearDetail:
        company = require_company(self._db, self._actor, data.company_id)
        start = date(data.start_year, company.fiscal_year_start_month or 4, 1)
        end = date.fromordinal(_add_months(start, 12).toordinal() - 1)
        code = year_code(start)
        overlapping = self._db.scalar(
            select(FiscalYear.code)
            .where(
                FiscalYear.company_id == company.id,
                FiscalYear.is_active,
                FiscalYear.start_date <= end,
                FiscalYear.end_date >= start,
            )
            .limit(1)
        )
        if overlapping is not None:
            raise Conflict(f"{company.code} already has {overlapping} covering these months.")
        stamp, user = now(), self._actor.id
        year = FiscalYear(
            company_id=company.id,
            code=code,
            start_date=start,
            end_date=end,
            is_closed=False,
            created_at=stamp,
            created_by_user_id=user,
        )
        self._db.add(year)
        self._db.flush()
        for offset in range(12):
            self._db.add(
                AccountingPeriod(
                    fiscal_year_id=year.id,
                    period_month=_add_months(start, offset),
                    is_locked=False,
                    created_at=stamp,
                    created_by_user_id=user,
                )
            )
        self._db.commit()
        return self.get(year.id)

    # ------------------------------------------------------------------ periods
    def lock(self, year_id: int, period_id: int) -> FiscalYearDetail:
        period = self._period(year_id, period_id)
        if not period.is_locked:
            period.is_locked = True
            period.locked_by_user_id = self._actor.id
            period.locked_at = now()
            period.updated_at, period.updated_by_user_id = period.locked_at, self._actor.id
            self._db.commit()
        return self.get(year_id)

    def unlock(self, year_id: int, period_id: int) -> FiscalYearDetail:
        year = self._require(year_id)
        if year.is_closed:
            raise Conflict(f"{year.code} is closed; its months cannot be unlocked.")
        period = self._period(year_id, period_id)
        if period.is_locked:
            period.is_locked = False
            period.locked_by_user_id = self._actor.id
            period.locked_at = now()
            period.updated_at, period.updated_by_user_id = period.locked_at, self._actor.id
            self._db.commit()
        return self.get(year_id)

    # ------------------------------------------------------------------ helpers
    def _require(self, year_id: int) -> FiscalYear:
        year = self._db.get(FiscalYear, year_id)
        if year is None or not year.is_active or year.company_id not in visible_company_ids(self._db, self._actor):
            raise NotFound("Financial year not found.")
        return year

    def _period(self, year_id: int, period_id: int) -> AccountingPeriod:
        self._require(year_id)
        period = self._db.get(AccountingPeriod, period_id)
        if period is None or period.fiscal_year_id != year_id:
            raise NotFound("Month not found.")
        return period
