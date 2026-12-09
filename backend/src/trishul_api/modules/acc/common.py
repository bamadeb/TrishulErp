"""What every accounting screen shares: permission codes, the companies a user may work with, the clock."""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import NotFound
from trishul_api.db.models import Branch, Company

SETUP_MANAGE = "acc.setup.manage"
COA_MANAGE = "acc.coa.manage"
REPORT_VIEW = "acc.report.view"
PERIOD_LOCK = "acc.period.lock"
VOUCHER_MANAGE = "acc.voucher.manage"
VOUCHER_APPROVE = "acc.voucher.approve"
JOURNAL_AUTO_LEDGERS = "acc.journal.auto_ledgers"
CHEQUE_MANAGE = "acc.cheque.manage"
BANK_RECONCILE = "acc.bank.reconcile"
CASH_RECONCILE = "acc.cash.reconcile"

#: Anyone who works in accounting may read the set-up.
ACC_USERS = (
    REPORT_VIEW,
    SETUP_MANAGE,
    COA_MANAGE,
    PERIOD_LOCK,
    VOUCHER_MANAGE,
    VOUCHER_APPROVE,
    CHEQUE_MANAGE,
    BANK_RECONCILE,
    CASH_RECONCILE,
)


def now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def visible_company_ids(db: Session, actor: CurrentUser) -> set[int]:
    """Companies the user may do accounting for: those with a branch the user works in (all for an
    all-branch user, including companies that have no branch yet)."""
    if actor.branch_ids is None:
        return set(db.scalars(select(Company.id).where(Company.is_active)))
    if not actor.branch_ids:
        return set()
    return set(db.scalars(select(Branch.company_id).where(Branch.id.in_(actor.branch_ids)).distinct()))


def require_company(db: Session, actor: CurrentUser, company_id: int) -> Company:
    """The company, if the user may work with it; otherwise 404 (no hint that it exists)."""
    company = db.get(Company, company_id)
    if company is None or company_id not in visible_company_ids(db, actor):
        raise NotFound("Company not found.")
    return company
