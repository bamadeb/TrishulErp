"""Chart of accounts per company: account groups (standard + the company's own) and ledgers.

Standard groups (migration 0059) are shared and fixed; a company may add its own groups under them, which take the
class of their parent. Ledgers always belong to one company, with a code unique within it. A ledger's type must
suit its class (a bank or stock ledger is an asset, a payable a liability ...). Ledgers are never deleted: they are
deactivated, which is refused while the company's posting set-up, GST ledgers or a bank account point at them.
"""

from collections import defaultdict
from collections.abc import Iterable

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.concurrency import check_row_version
from trishul_api.common.errors import ApiError, Conflict, NotFound
from trishul_api.db.models import (
    AccountClass,
    AccountGroup,
    BankAccount,
    CompanyAccount,
    GlAccount,
    TaxAccount,
)
from trishul_api.modules.acc import coa_template
from trishul_api.modules.acc.coa_schemas import (
    AccountGroupCreate,
    AccountGroupItem,
    AccountGroupUpdate,
    LedgerCreate,
    LedgerItem,
    LedgerQuery,
    LedgerUpdate,
    TemplateResult,
)
from trishul_api.modules.acc.common import now, require_company, visible_company_ids

# Which classes each ledger type may sit in.
_TYPE_CLASSES: dict[str, set[str]] = {
    "Bank": {"Asset", "Liability"},  # Liability: overdraft / cash credit accounts
    "Cash": {"Asset"},
    "Receivable": {"Asset"},
    "Stock": {"Asset"},
    "Payable": {"Liability"},
    "Tax": {"Asset", "Liability"},
    "Income": {"Income"},
    "Expense": {"Expense"},
    "General": {"Asset", "Liability", "Equity", "Income", "Expense"},
}
_CONTROL_TYPES = {"Receivable", "Payable"}


class ChartService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    # ------------------------------------------------------------------ groups
    def groups(self, company_id: int) -> list[AccountGroupItem]:
        require_company(self._db, self._actor, company_id)
        ledgers = (
            select(func.count())
            .where(
                GlAccount.account_group_id == AccountGroup.id,
                GlAccount.company_id == company_id,
                GlAccount.is_active,
            )
            .scalar_subquery()
        )
        rows = self._db.execute(
            select(
                AccountGroup.id,
                AccountGroup.code,
                AccountGroup.name,
                AccountClass.class_type,
                AccountGroup.parent_group_id,
                AccountGroup.company_id,
                AccountGroup.sort_order,
                ledgers.label("ledger_count"),
                AccountGroup.row_version,
            )
            .join(AccountClass, AccountClass.id == AccountGroup.account_class_id)
            .where(
                AccountGroup.is_active,
                or_(AccountGroup.company_id.is_(None), AccountGroup.company_id == company_id),
            )
            .order_by(AccountGroup.sort_order, AccountGroup.name)
        ).mappings()
        return [AccountGroupItem.model_validate(r) for r in rows]

    def create_group(self, data: AccountGroupCreate) -> AccountGroupItem:
        require_company(self._db, self._actor, data.company_id)
        parent = self._group_for(data.company_id, data.parent_group_id)
        code = data.code.upper()
        taken = self._db.scalar(
            select(AccountGroup.id)
            .where(
                AccountGroup.code == code,
                or_(AccountGroup.company_id.is_(None), AccountGroup.company_id == data.company_id),
            )
            .limit(1)
        )
        if taken is not None:
            raise Conflict(f"Group code {code} is already used.", errors={"code": ["Already used."]})
        group = AccountGroup(
            company_id=data.company_id,
            code=code,
            name=data.name,
            account_class_id=parent.account_class_id,
            parent_group_id=parent.id,
            sort_order=parent.sort_order + 5,
            created_at=now(),
            created_by_user_id=self._actor.id,
        )
        self._db.add(group)
        self._db.commit()
        return self._group_item(data.company_id, group.id)

    def update_group(self, group_id: int, expected_row_version: bytes, data: AccountGroupUpdate) -> AccountGroupItem:
        group = self._db.get(AccountGroup, group_id)
        if group is None or not group.is_active:
            raise NotFound("Group not found.")
        if group.company_id is None:
            raise Conflict("Standard groups can't be changed; add the company's own group under one instead.")
        require_company(self._db, self._actor, group.company_id)
        check_row_version(group.row_version, expected_row_version)
        group.name = data.name
        group.updated_at, group.updated_by_user_id = now(), self._actor.id
        self._db.commit()
        return self._group_item(group.company_id, group.id)

    # ------------------------------------------------------------------ ledgers
    def ledgers(self, query: LedgerQuery) -> list[LedgerItem]:
        require_company(self._db, self._actor, query.company_id)
        statement = (
            select(GlAccount, AccountGroup.name.label("group_name"), AccountClass.class_type)
            .join(AccountGroup, AccountGroup.id == GlAccount.account_group_id)
            .join(AccountClass, AccountClass.id == AccountGroup.account_class_id)
            .where(GlAccount.company_id == query.company_id)
            .order_by(GlAccount.account_code)
        )
        if query.status != "all":
            statement = statement.where(GlAccount.is_active == (query.status == "active"))
        if query.account_group_id is not None:
            statement = statement.where(GlAccount.account_group_id == query.account_group_id)
        if query.search:
            like = f"%{query.search.strip()}%"
            statement = statement.where(or_(GlAccount.account_code.like(like), GlAccount.account_name.like(like)))
        rows = self._db.execute(statement).all()
        roles = self._roles(query.company_id)
        return [
            _item(ledger, group_name, class_type, roles.get(ledger.id, [])) for ledger, group_name, class_type in rows
        ]

    def get_ledger(self, ledger_id: int) -> LedgerItem:
        ledger = self._ledger(ledger_id)
        group_name, class_type = self._db.execute(
            select(AccountGroup.name, AccountClass.class_type)
            .join(AccountClass, AccountClass.id == AccountGroup.account_class_id)
            .where(AccountGroup.id == ledger.account_group_id)
        ).one()
        return _item(ledger, group_name, class_type, self._roles(ledger.company_id).get(ledger.id, []))

    def create_ledger(self, data: LedgerCreate) -> LedgerItem:
        require_company(self._db, self._actor, data.company_id)
        group = self._group_for(data.company_id, data.account_group_id)
        self._check_type(data.account_type, group)
        self._check_code(data.company_id, data.account_code.upper(), None)
        ledger = GlAccount(
            company_id=data.company_id,
            account_code=data.account_code.upper(),
            account_name=data.account_name,
            account_group_id=group.id,
            account_type=data.account_type,
            is_control_account=data.account_type in _CONTROL_TYPES,
            allow_manual_entry=data.allow_manual_entry and data.account_type not in _CONTROL_TYPES,
            created_at=now(),
            created_by_user_id=self._actor.id,
        )
        self._db.add(ledger)
        self._save_code(ledger.account_code)
        return self.get_ledger(ledger.id)

    def update_ledger(self, ledger_id: int, expected_row_version: bytes, data: LedgerUpdate) -> LedgerItem:
        ledger = self._ledger(ledger_id)
        check_row_version(ledger.row_version, expected_row_version)
        changed = data.model_fields_set
        group = self._group_for(
            ledger.company_id,
            data.account_group_id
            if "account_group_id" in changed and data.account_group_id
            else ledger.account_group_id,
        )
        account_type = data.account_type if "account_type" in changed and data.account_type else ledger.account_type
        self._check_type(account_type, group)
        if "account_code" in changed and data.account_code:
            self._check_code(ledger.company_id, data.account_code.upper(), ledger.id)
            ledger.account_code = data.account_code.upper()
        if "account_name" in changed and data.account_name:
            ledger.account_name = data.account_name
        ledger.account_group_id = group.id
        ledger.account_type = account_type
        ledger.is_control_account = account_type in _CONTROL_TYPES
        if "allow_manual_entry" in changed and data.allow_manual_entry is not None:
            ledger.allow_manual_entry = data.allow_manual_entry
        if ledger.is_control_account:
            ledger.allow_manual_entry = False
        ledger.updated_at, ledger.updated_by_user_id = now(), self._actor.id
        self._save_code(ledger.account_code)
        return self.get_ledger(ledger.id)

    def deactivate_ledger(self, ledger_id: int) -> LedgerItem:
        ledger = self._ledger(ledger_id)
        if ledger.is_active:
            uses = self._roles(ledger.company_id).get(ledger.id, [])
            if self._db.scalar(select(BankAccount.id).where(BankAccount.gl_account_id == ledger.id).limit(1)):
                uses = [*uses, "a bank account"]
            if uses:
                raise Conflict(f"{ledger.account_name} is in use ({', '.join(uses)}). Set another ledger there first.")
            ledger.is_active = False
            ledger.updated_at, ledger.updated_by_user_id = now(), self._actor.id
            self._db.commit()
        return self.get_ledger(ledger.id)

    def activate_ledger(self, ledger_id: int) -> LedgerItem:
        ledger = self._ledger(ledger_id)
        if not ledger.is_active:
            ledger.is_active = True
            ledger.updated_at, ledger.updated_by_user_id = now(), self._actor.id
            self._db.commit()
        return self.get_ledger(ledger.id)

    # ------------------------------------------------------------------ template
    def apply_template(self, company_id: int) -> TemplateResult:
        require_company(self._db, self._actor, company_id)
        groups = {
            g.code: g
            for g in self._db.scalars(
                select(AccountGroup).where(AccountGroup.company_id.is_(None), AccountGroup.is_active)
            )
        }
        existing = {
            ledger.account_code: ledger
            for ledger in self._db.scalars(select(GlAccount).where(GlAccount.company_id == company_id))
        }
        stamp, user = now(), self._actor.id
        created = 0
        for t in coa_template.LEDGERS:
            if t.code in existing:
                continue
            group = groups.get(t.group)
            if group is None:
                raise ApiError(f"The standard group {t.group} is missing; apply migration 0059 first.")
            ledger = GlAccount(
                company_id=company_id,
                account_code=t.code,
                account_name=t.name,
                account_group_id=group.id,
                account_type=t.account_type,
                is_control_account=t.control,
                allow_manual_entry=t.manual,
                created_at=stamp,
                created_by_user_id=user,
            )
            self._db.add(ledger)
            existing[t.code] = ledger
            created += 1
        self._db.flush()

        have_roles = set(
            self._db.scalars(
                select(CompanyAccount.account_role).where(
                    CompanyAccount.company_id == company_id, CompanyAccount.is_active
                )
            )
        )
        roles_filled = 0
        for t in coa_template.LEDGERS:
            if t.role and t.role not in have_roles and existing[t.code].is_active:
                self._db.add(
                    CompanyAccount(
                        company_id=company_id,
                        account_role=t.role,
                        gl_account_id=existing[t.code].id,
                        created_at=stamp,
                        created_by_user_id=user,
                    )
                )
                have_roles.add(t.role)
                roles_filled += 1

        have_tax = {
            (component, direction)
            for component, direction in self._db.execute(
                select(TaxAccount.tax_component, TaxAccount.direction).where(
                    TaxAccount.company_id == company_id, TaxAccount.is_active
                )
            )
        }
        tax_filled = 0
        for (component, direction), code in coa_template.TAX_LEDGERS.items():
            tax_ledger = existing.get(code)
            if (component, direction) not in have_tax and tax_ledger is not None and tax_ledger.is_active:
                self._db.add(
                    TaxAccount(
                        company_id=company_id,
                        tax_component=component,
                        direction=direction,
                        gl_account_id=tax_ledger.id,
                        created_at=stamp,
                        created_by_user_id=user,
                    )
                )
                tax_filled += 1
        self._db.commit()
        return TemplateResult(
            ledgers_created=created,
            ledgers_existing=len(coa_template.LEDGERS) - created,
            roles_filled=roles_filled,
            tax_ledgers_filled=tax_filled,
        )

    # ------------------------------------------------------------------ helpers
    def _ledger(self, ledger_id: int) -> GlAccount:
        ledger = self._db.get(GlAccount, ledger_id)
        if ledger is None or ledger.company_id not in visible_company_ids(self._db, self._actor):
            raise NotFound("Ledger not found.")
        return ledger

    def _group_for(self, company_id: int, group_id: int) -> AccountGroup:
        group = self._db.get(AccountGroup, group_id)
        if group is None or not group.is_active or group.company_id not in (None, company_id):
            raise ApiError("Pick a group of this company's chart.", errors={"accountGroupId": ["Not found."]})
        return group

    def _group_item(self, company_id: int, group_id: int) -> AccountGroupItem:
        return next(g for g in self.groups(company_id) if g.id == group_id)

    def _check_type(self, account_type: str, group: AccountGroup) -> None:
        class_type = self._db.scalar(select(AccountClass.class_type).where(AccountClass.id == group.account_class_id))
        allowed = _TYPE_CLASSES.get(account_type, set())
        if class_type not in allowed:
            raise ApiError(
                f"A {account_type.lower()} ledger can't sit in an {str(class_type).lower()} group ({group.name}).",
                errors={"accountType": [f"Allowed in: {', '.join(sorted(allowed))}."]},
            )

    def _check_code(self, company_id: int, code: str, ledger_id: int | None) -> None:
        taken = self._db.scalar(
            select(GlAccount.id).where(
                GlAccount.company_id == company_id,
                GlAccount.account_code == code,
                GlAccount.id != (ledger_id or 0),
            )
        )
        if taken is not None:
            raise Conflict(
                f"Ledger code {code} is already used in this company.", errors={"accountCode": ["Already used."]}
            )

    def _save_code(self, code: str) -> None:
        try:
            self._db.commit()
        except IntegrityError as exc:
            self._db.rollback()
            raise Conflict(
                f"Ledger code {code} is already used in this company.", errors={"accountCode": ["Already used."]}
            ) from exc

    def _roles(self, company_id: int) -> dict[int, list[str]]:
        """Ledger id -> what it is set as: posting roles ("Debtors") and GST ledgers ("Output IGST")."""
        uses: dict[int, list[str]] = defaultdict(list)
        for ledger_id, role in self._db.execute(
            select(CompanyAccount.gl_account_id, CompanyAccount.account_role).where(
                CompanyAccount.company_id == company_id, CompanyAccount.is_active
            )
        ):
            uses[ledger_id].append(role_label(role))
        for ledger_id, component, direction in self._db.execute(
            select(TaxAccount.gl_account_id, TaxAccount.tax_component, TaxAccount.direction).where(
                TaxAccount.company_id == company_id, TaxAccount.is_active
            )
        ):
            uses[ledger_id].append(f"{direction} {component}")
        return uses


def role_label(role: str) -> str:
    """DEBTORS -> Debtors, GRNI -> GRNI, CUSTOMER_ADVANCE -> Customer advance."""
    special = {"GRNI": "GRNI", "COGS": "COGS", "TDS_PAYABLE": "TDS payable", "TDS_RECEIVABLE": "TDS receivable"}
    return special.get(role, role.replace("_", " ").capitalize())


def _item(ledger: GlAccount, group_name: str, class_type: str, roles: Iterable[str]) -> LedgerItem:
    return LedgerItem(
        id=ledger.id,
        company_id=ledger.company_id,
        account_code=ledger.account_code,
        account_name=ledger.account_name,
        account_group_id=ledger.account_group_id,
        group_name=group_name,
        class_type=class_type,
        account_type=ledger.account_type,
        is_control_account=ledger.is_control_account,
        allow_manual_entry=ledger.allow_manual_entry,
        is_active=ledger.is_active,
        roles=list(roles),
        row_version=ledger.row_version,
    )
