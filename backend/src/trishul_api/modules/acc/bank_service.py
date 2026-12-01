"""Bank and cash accounts per company (and branch), each tied to its own ledger.

A bank account gets a new Bank ledger unless an existing unused Bank / Cash ledger of the company is chosen:
current and savings accounts go under Bank Accounts (asset), overdraft and cash credit under Bank OD Accounts
(liability), cash under Cash-in-Hand. One ledger serves one account. The account number is shown in full only on
a single account to set-up users; lists show the last four digits. Cash accounts can be made for every branch at
once. Deactivating an account leaves its ledger (and any balance) in place.
"""

from sqlalchemy import case, select
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.concurrency import check_row_version
from trishul_api.common.errors import ApiError, Conflict, NotFound
from trishul_api.db.models import AccountGroup, BankAccount, Branch, Currency, GlAccount
from trishul_api.modules.acc.bank_schemas import (
    BankAccountCreate,
    BankAccountItem,
    BankAccountUpdate,
    BranchCashResult,
)
from trishul_api.modules.acc.common import SETUP_MANAGE, now, require_company, visible_company_ids

# account type -> (standard group code, ledger type, ledger code range)
_LEDGER_PLACE: dict[str, tuple[str, str, int, int]] = {
    "Current": ("BANK", "Bank", 1510, 1599),
    "Savings": ("BANK", "Bank", 1510, 1599),
    "Overdraft": ("BANKOD", "Bank", 2031, 2099),
    "Cash credit": ("BANKOD", "Bank", 2031, 2099),
    "Cash": ("CASH", "Cash", 1411, 1499),
}


def mask(number: str | None) -> str | None:
    return f"••••{number[-4:]}" if number else None


class BankService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    def accounts(self, company_id: int, include_inactive: bool) -> list[BankAccountItem]:
        require_company(self._db, self._actor, company_id)
        return self._items(company_id, None, include_inactive)

    def get(self, account_id: int) -> BankAccountItem:
        account = self._require(account_id)
        item = self._items(account.company_id, account.id, True)[0]
        if self._actor.can(SETUP_MANAGE):
            item.account_number = account.account_number
        return item

    def create(self, data: BankAccountCreate) -> BankAccountItem:
        company = require_company(self._db, self._actor, data.company_id)
        self._check_branch(company.id, data.branch_id)
        is_cash = data.account_type == "Cash"
        if not is_cash and not data.account_number:
            raise ApiError("Enter the bank account number.", errors={"accountNumber": ["Required."]})
        if data.gl_account_id is not None:
            ledger = self._usable_ledger(company.id, data.gl_account_id, "Cash" if is_cash else "Bank")
        else:
            ledger = self._new_ledger(
                company.id, data.account_type, _ledger_name(data, self._branch_name(data.branch_id))
            )
        account = BankAccount(
            company_id=company.id,
            branch_id=data.branch_id,
            gl_account_id=ledger.id,
            bank_name=data.bank_name,
            account_name=data.account_name,
            account_number=data.account_number,
            ifsc=data.ifsc.upper() if data.ifsc else None,
            branch_name=data.bank_branch,
            account_type=data.account_type,
            currency_id=self._inr(),
            created_at=now(),
            created_by_user_id=self._actor.id,
        )
        self._db.add(account)
        self._db.commit()
        return self.get(account.id)

    def update(self, account_id: int, expected_row_version: bytes, data: BankAccountUpdate) -> BankAccountItem:
        account = self._require(account_id)
        check_row_version(account.row_version, expected_row_version)
        changed = data.model_fields_set
        if "branch_id" in changed:
            self._check_branch(account.company_id, data.branch_id)
            account.branch_id = data.branch_id
        if "bank_name" in changed and data.bank_name:
            account.bank_name = data.bank_name
        if "account_name" in changed:
            account.account_name = data.account_name
        if "account_number" in changed:
            if account.account_type != "Cash" and not data.account_number:
                raise ApiError("A bank account needs its number.", errors={"accountNumber": ["Required."]})
            account.account_number = data.account_number
        if "ifsc" in changed:
            account.ifsc = data.ifsc.upper() if data.ifsc else None
        if "bank_branch" in changed:
            account.branch_name = data.bank_branch
        account.updated_at, account.updated_by_user_id = now(), self._actor.id
        self._db.commit()
        return self.get(account.id)

    def set_active(self, account_id: int, active: bool) -> BankAccountItem:
        account = self._require(account_id)
        if account.is_active != active:
            account.is_active = active
            account.updated_at, account.updated_by_user_id = now(), self._actor.id
            self._db.commit()
        return self.get(account.id)

    def branch_cash_accounts(self, company_id: int) -> BranchCashResult:
        """A cash account (and its Cash ledger) for every active branch of the company that has none."""
        require_company(self._db, self._actor, company_id)
        have = set(
            self._db.scalars(
                select(BankAccount.branch_id).where(
                    BankAccount.company_id == company_id,
                    BankAccount.account_type == "Cash",
                    BankAccount.branch_id.is_not(None),
                )
            )
        )
        created = existing = 0
        currency = self._inr()
        # Read fully first: making a ledger inside the loop runs more queries on the same connection.
        branches = self._db.scalars(
            select(Branch).where(Branch.company_id == company_id, Branch.is_active).order_by(Branch.code)
        ).all()
        for branch in branches:
            if branch.id in have:
                existing += 1
                continue
            ledger = self._new_ledger(company_id, "Cash", f"Cash - {branch.name}")
            self._db.add(
                BankAccount(
                    company_id=company_id,
                    branch_id=branch.id,
                    gl_account_id=ledger.id,
                    bank_name="Cash",
                    account_name=f"Cash - {branch.name}",
                    account_type="Cash",
                    currency_id=currency,
                    created_at=now(),
                    created_by_user_id=self._actor.id,
                )
            )
            created += 1
        self._db.commit()
        return BranchCashResult(created=created, existing=existing)

    # ------------------------------------------------------------------ helpers
    def _require(self, account_id: int) -> BankAccount:
        account = self._db.get(BankAccount, account_id)
        if account is None or account.company_id not in visible_company_ids(self._db, self._actor):
            raise NotFound("Bank account not found.")
        return account

    def _check_branch(self, company_id: int, branch_id: int | None) -> None:
        if branch_id is None:
            return
        branch = self._db.get(Branch, branch_id)
        if branch is None or branch.company_id != company_id:
            raise ApiError("Pick a branch of this company.", errors={"branchId": ["Not found."]})

    def _branch_name(self, branch_id: int | None) -> str | None:
        return self._db.scalar(select(Branch.name).where(Branch.id == branch_id)) if branch_id else None

    def _inr(self) -> int:
        currency = self._db.scalar(select(Currency.id).where(Currency.code == "INR")) or self._db.scalar(
            select(Currency.id).order_by(Currency.id).limit(1)
        )
        if currency is None:
            raise ApiError("No currency is set up (INR).")
        return currency

    def _usable_ledger(self, company_id: int, ledger_id: int, ledger_type: str) -> GlAccount:
        ledger = self._db.get(GlAccount, ledger_id)
        if ledger is None or ledger.company_id != company_id or not ledger.is_active:
            raise ApiError("Pick an active ledger of this company.", errors={"glAccountId": ["Not found."]})
        if ledger.account_type != ledger_type:
            raise ApiError(
                f"{ledger.account_name} is a {ledger.account_type} ledger; pick a {ledger_type} ledger.",
                errors={"glAccountId": ["Wrong ledger type."]},
            )
        used = self._db.scalar(select(BankAccount.bank_name).where(BankAccount.gl_account_id == ledger.id))
        if used is not None:
            raise Conflict(f"{ledger.account_name} already belongs to another account.")
        return ledger

    def _new_ledger(self, company_id: int, account_type: str, name: str) -> GlAccount:
        group_code, ledger_type, low, high = _LEDGER_PLACE[account_type]
        group_id = self._db.scalar(
            select(AccountGroup.id).where(AccountGroup.company_id.is_(None), AccountGroup.code == group_code)
        )
        if group_id is None:
            raise ApiError(f"The standard group {group_code} is missing; apply migration 0059 first.")
        taken = set(self._db.scalars(select(GlAccount.account_code).where(GlAccount.company_id == company_id)))
        code = next((str(n) for n in range(low, high + 1) if str(n) not in taken), None)
        if code is None:
            raise Conflict(f"Ledger codes {low}-{high} are all used; add the ledger by hand and pick it here.")
        ledger = GlAccount(
            company_id=company_id,
            account_code=code,
            account_name=name[:150],
            account_group_id=group_id,
            account_type=ledger_type,
            is_control_account=False,
            allow_manual_entry=True,
            created_at=now(),
            created_by_user_id=self._actor.id,
        )
        self._db.add(ledger)
        self._db.flush()
        return ledger

    def _items(self, company_id: int, account_id: int | None, include_inactive: bool) -> list[BankAccountItem]:
        statement = (
            select(BankAccount, Branch.name, GlAccount.account_code, GlAccount.account_name, Currency.code)
            .join(GlAccount, GlAccount.id == BankAccount.gl_account_id)
            .join(Currency, Currency.id == BankAccount.currency_id)
            .outerjoin(Branch, Branch.id == BankAccount.branch_id)
            .where(BankAccount.company_id == company_id)
            .order_by(case((BankAccount.account_type == "Cash", 1), else_=0), BankAccount.bank_name, Branch.name)
        )
        if account_id is not None:
            statement = statement.where(BankAccount.id == account_id)
        elif not include_inactive:
            statement = statement.where(BankAccount.is_active)
        return [
            BankAccountItem(
                id=a.id,
                company_id=a.company_id,
                branch_id=a.branch_id,
                branch_name=branch_name,
                account_type=a.account_type,
                bank_name=a.bank_name,
                account_name=a.account_name,
                account_number_masked=mask(a.account_number),
                account_number=None,
                ifsc=a.ifsc,
                bank_branch=a.branch_name,
                gl_account_id=a.gl_account_id,
                ledger_code=code,
                ledger_name=ledger_name,
                currency_code=currency,
                last_reconciled_date=a.last_reconciled_date,
                is_active=a.is_active,
                row_version=a.row_version,
            )
            for a, branch_name, code, ledger_name, currency in self._db.execute(statement)
        ]


def _ledger_name(data: BankAccountCreate, branch_name: str | None) -> str:
    if data.account_type == "Cash":
        return f"Cash - {branch_name}" if branch_name else (data.account_name or "Cash")
    tail = f" {mask(data.account_number)}" if data.account_number else ""
    return f"{data.bank_name} {data.account_type} A/c{tail}"
