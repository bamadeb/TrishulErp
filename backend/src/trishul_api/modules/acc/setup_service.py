"""Posting set-up per company (default ledgers per role, GST ledgers, item category ledgers) and cost centres.

Every posting role must have a ledger before a company can post (Phase 2); the chart template fills them, and this
is where they are changed. A ledger is accepted for a role only if it is an active ledger of the same company whose
class (and, where the role needs one, type) fits: see setup_rules. Roles can be changed but never left empty; the
CGST / SGST / IGST ledgers likewise, while Cess ledgers may be cleared when Cess is not used.
"""

from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.concurrency import check_row_version
from trishul_api.common.errors import ApiError, Conflict, NotFound
from trishul_api.db.models import (
    AccountClass,
    AccountGroup,
    Branch,
    CompanyAccount,
    CostCentre,
    GlAccount,
    ItemCategory,
    ItemCategoryAccount,
    Principal,
    TaxAccount,
)
from trishul_api.modules.acc.common import now, require_company, visible_company_ids
from trishul_api.modules.acc.setup_rules import (
    CATEGORY_FIELDS,
    REQUIRED_TAX,
    ROLE_RULES,
    TAX_COMPONENTS,
    TAX_DIRECTION_CLASSES,
    TAX_DIRECTIONS,
)
from trishul_api.modules.acc.setup_schemas import (
    CategoryLedgerItem,
    CategoryLedgerSet,
    CostCentreBranchResult,
    CostCentreCreate,
    CostCentreItem,
    CostCentreOptions,
    CostCentreUpdate,
    LedgerRef,
    OptionItem,
    PostingRoleItem,
    PostingRoleSet,
    PostingSetup,
    TaxLedgerItem,
    TaxLedgerSet,
)

_BRANCH_CENTRE_TYPE = {"Warehouse": "Warehouse", "Head office": "Admin"}


class SetupService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    # ------------------------------------------------------------------ posting set-up
    def posting_setup(self, company_id: int) -> PostingSetup:
        require_company(self._db, self._actor, company_id)
        ledgers = self._ledger_refs(company_id)
        roles = {
            r.account_role: r.gl_account_id
            for r in self._db.scalars(
                select(CompanyAccount).where(CompanyAccount.company_id == company_id, CompanyAccount.is_active)
            )
        }
        taxes = {
            (t.tax_component, t.direction): t.gl_account_id
            for t in self._db.scalars(
                select(TaxAccount).where(TaxAccount.company_id == company_id, TaxAccount.is_active)
            )
        }
        role_items = [
            PostingRoleItem(
                role=role,
                label=rule.label,
                description=rule.description,
                allowed_classes=sorted(rule.classes),
                required_type=rule.account_type,
                ledger=ledgers.get(roles.get(role, 0)),
            )
            for role, rule in ROLE_RULES.items()
        ]
        tax_items = [
            TaxLedgerItem(
                tax_component=component,
                direction=direction,
                allowed_classes=sorted(TAX_DIRECTION_CLASSES[direction]),
                required=(component, direction) in REQUIRED_TAX,
                ledger=ledgers.get(taxes.get((component, direction), 0)),
            )
            for direction in TAX_DIRECTIONS
            for component in TAX_COMPONENTS
        ]
        category_rows = {
            c.item_category_id: c
            for c in self._db.scalars(
                select(ItemCategoryAccount).where(
                    ItemCategoryAccount.company_id == company_id, ItemCategoryAccount.is_active
                )
            )
        }
        categories = []
        for category in self._db.scalars(
            select(ItemCategory).where(ItemCategory.is_active).order_by(ItemCategory.name)
        ):
            row = category_rows.get(category.id)
            categories.append(
                CategoryLedgerItem(
                    item_category_id=category.id,
                    code=category.code,
                    name=category.name,
                    sales=ledgers.get(row.sales_gl_account_id or 0) if row else None,
                    purchase=ledgers.get(row.purchase_gl_account_id or 0) if row else None,
                    stock=ledgers.get(row.stock_gl_account_id or 0) if row else None,
                    cogs=ledgers.get(row.cogs_gl_account_id or 0) if row else None,
                )
            )
        missing = [f"{r.label} ledger" for r in role_items if r.ledger is None]
        missing += [f"{t.direction} {t.tax_component} ledger" for t in tax_items if t.required and t.ledger is None]
        return PostingSetup(
            company_id=company_id, roles=role_items, tax_ledgers=tax_items, categories=categories, missing=missing
        )

    def set_role(self, company_id: int, data: PostingRoleSet) -> PostingSetup:
        require_company(self._db, self._actor, company_id)
        rule = ROLE_RULES[data.role]
        self._check_fit(company_id, data.gl_account_id, rule.classes, rule.account_type, rule.label)
        row = self._db.scalar(
            select(CompanyAccount).where(
                CompanyAccount.company_id == company_id, CompanyAccount.account_role == data.role
            )
        )
        stamp = now()
        if row is None:
            self._db.add(
                CompanyAccount(
                    company_id=company_id,
                    account_role=data.role,
                    gl_account_id=data.gl_account_id,
                    created_at=stamp,
                    created_by_user_id=self._actor.id,
                )
            )
        else:
            row.gl_account_id, row.is_active = data.gl_account_id, True
            row.updated_at, row.updated_by_user_id = stamp, self._actor.id
        self._db.commit()
        return self.posting_setup(company_id)

    def set_tax_ledger(self, company_id: int, data: TaxLedgerSet) -> PostingSetup:
        require_company(self._db, self._actor, company_id)
        key = (data.tax_component, data.direction)
        row = self._db.scalar(
            select(TaxAccount).where(
                TaxAccount.company_id == company_id,
                TaxAccount.tax_component == data.tax_component,
                TaxAccount.direction == data.direction,
            )
        )
        stamp = now()
        if data.gl_account_id is None:
            if key in REQUIRED_TAX:
                raise ApiError(f"The {data.direction.lower()} {data.tax_component} ledger can't be left empty.")
            if row is not None and row.is_active:
                row.is_active = False
                row.updated_at, row.updated_by_user_id = stamp, self._actor.id
        else:
            label = f"{data.direction} {data.tax_component}"
            self._check_fit(company_id, data.gl_account_id, TAX_DIRECTION_CLASSES[data.direction], None, label)
            if row is None:
                self._db.add(
                    TaxAccount(
                        company_id=company_id,
                        tax_component=data.tax_component,
                        direction=data.direction,
                        gl_account_id=data.gl_account_id,
                        created_at=stamp,
                        created_by_user_id=self._actor.id,
                    )
                )
            else:
                row.gl_account_id, row.is_active = data.gl_account_id, True
                row.updated_at, row.updated_by_user_id = stamp, self._actor.id
        self._db.commit()
        return self.posting_setup(company_id)

    def set_category_ledgers(self, company_id: int, data: CategoryLedgerSet) -> PostingSetup:
        require_company(self._db, self._actor, company_id)
        category = self._db.get(ItemCategory, data.item_category_id)
        if category is None or not category.is_active:
            raise NotFound("Item category not found.")
        chosen = {
            "sales": data.sales_gl_account_id,
            "purchase": data.purchase_gl_account_id,
            "stock": data.stock_gl_account_id,
            "cogs": data.cogs_gl_account_id,
        }
        for field, ledger_id in chosen.items():
            if ledger_id is not None:
                classes, account_type = CATEGORY_FIELDS[field]
                self._check_fit(company_id, ledger_id, classes, account_type, f"{category.name} {field}")
        row = self._db.scalar(
            select(ItemCategoryAccount).where(
                ItemCategoryAccount.company_id == company_id,
                ItemCategoryAccount.item_category_id == category.id,
            )
        )
        stamp = now()
        if row is None:
            row = ItemCategoryAccount(
                company_id=company_id, item_category_id=category.id, created_at=stamp, created_by_user_id=self._actor.id
            )
            self._db.add(row)
        else:
            row.updated_at, row.updated_by_user_id = stamp, self._actor.id
        row.sales_gl_account_id = chosen["sales"]
        row.purchase_gl_account_id = chosen["purchase"]
        row.stock_gl_account_id = chosen["stock"]
        row.cogs_gl_account_id = chosen["cogs"]
        row.is_active = any(v is not None for v in chosen.values())
        self._db.commit()
        return self.posting_setup(company_id)

    # ------------------------------------------------------------------ cost centres
    def cost_centres(self, company_id: int, include_inactive: bool) -> list[CostCentreItem]:
        require_company(self._db, self._actor, company_id)
        return self._centres(company_id, None, include_inactive)

    def get_cost_centre(self, centre_id: int) -> CostCentreItem:
        centre = self._centre(centre_id)
        return self._centres(centre.company_id, centre.id, True)[0]

    def create_cost_centre(self, data: CostCentreCreate) -> CostCentreItem:
        require_company(self._db, self._actor, data.company_id)
        code = data.code.upper()
        self._check_centre_code(data.company_id, code)
        self._check_centre_refs(data.company_id, data.branch_id, data.principal_id)
        centre = CostCentre(
            company_id=data.company_id,
            code=code,
            name=data.name,
            cost_centre_type=data.cost_centre_type,
            branch_id=data.branch_id,
            principal_id=data.principal_id,
            created_at=now(),
            created_by_user_id=self._actor.id,
        )
        self._db.add(centre)
        try:
            self._db.commit()
        except IntegrityError as exc:
            self._db.rollback()
            raise Conflict(f"Cost centre code {code} is already used.") from exc
        return self.get_cost_centre(centre.id)

    def update_cost_centre(self, centre_id: int, expected_row_version: bytes, data: CostCentreUpdate) -> CostCentreItem:
        centre = self._centre(centre_id)
        check_row_version(centre.row_version, expected_row_version)
        changed = data.model_fields_set
        branch_id = data.branch_id if "branch_id" in changed else centre.branch_id
        principal_id = data.principal_id if "principal_id" in changed else centre.principal_id
        self._check_centre_refs(centre.company_id, branch_id, principal_id)
        if "name" in changed and data.name:
            centre.name = data.name
        if "cost_centre_type" in changed and data.cost_centre_type:
            centre.cost_centre_type = data.cost_centre_type
        centre.branch_id, centre.principal_id = branch_id, principal_id
        centre.updated_at, centre.updated_by_user_id = now(), self._actor.id
        self._db.commit()
        return self.get_cost_centre(centre.id)

    def set_cost_centre_active(self, centre_id: int, active: bool) -> CostCentreItem:
        centre = self._centre(centre_id)
        if centre.is_active != active:
            centre.is_active = active
            centre.updated_at, centre.updated_by_user_id = now(), self._actor.id
            self._db.commit()
        return self.get_cost_centre(centre.id)

    def cost_centre_options(self, company_id: int) -> CostCentreOptions:
        require_company(self._db, self._actor, company_id)
        branches = (
            self._db.execute(
                select(Branch.id, Branch.code, Branch.name)
                .where(Branch.company_id == company_id, Branch.is_active)
                .order_by(Branch.name)
            )
            .mappings()
            .all()
        )  # read fully: SQL Server allows one open result per connection
        brands = (
            self._db.execute(
                select(Principal.id, Principal.code, Principal.name).where(Principal.is_active).order_by(Principal.name)
            )
            .mappings()
            .all()
        )
        return CostCentreOptions(
            branches=[OptionItem.model_validate(b) for b in branches],
            brands=[OptionItem.model_validate(b) for b in brands],
        )

    def cost_centres_from_branches(self, company_id: int) -> CostCentreBranchResult:
        """One cost centre per active branch of the company (code = branch code), where it has none yet."""
        require_company(self._db, self._actor, company_id)
        have_branch = set(
            self._db.scalars(
                select(CostCentre.branch_id).where(
                    CostCentre.company_id == company_id, CostCentre.branch_id.is_not(None)
                )
            )
        )
        codes = set(self._db.scalars(select(CostCentre.code).where(CostCentre.company_id == company_id)))
        stamp, created, existing = now(), 0, 0
        branches = self._db.scalars(
            select(Branch).where(Branch.company_id == company_id, Branch.is_active).order_by(Branch.code)
        ).all()
        for branch in branches:
            if branch.id in have_branch:
                existing += 1
                continue
            code = branch.code.upper()
            if code in codes:
                code = f"BR-{branch.code}".upper()[:20]
            if code in codes:
                existing += 1
                continue
            codes.add(code)
            self._db.add(
                CostCentre(
                    company_id=company_id,
                    code=code,
                    name=branch.name,
                    cost_centre_type=_BRANCH_CENTRE_TYPE.get(branch.branch_type, "Branch"),
                    branch_id=branch.id,
                    created_at=stamp,
                    created_by_user_id=self._actor.id,
                )
            )
            created += 1
        self._db.commit()
        return CostCentreBranchResult(created=created, existing=existing)

    # ------------------------------------------------------------------ helpers
    def _ledger_refs(self, company_id: int) -> dict[int, LedgerRef]:
        return {
            ledger.id: LedgerRef(id=ledger.id, account_code=ledger.account_code, account_name=ledger.account_name)
            for ledger in self._db.scalars(select(GlAccount).where(GlAccount.company_id == company_id))
        }

    def _check_fit(
        self, company_id: int, ledger_id: int, classes: Iterable[str], account_type: str | None, label: str
    ) -> None:
        row = self._db.execute(
            select(GlAccount, AccountClass.class_type)
            .join(AccountGroup, AccountGroup.id == GlAccount.account_group_id)
            .join(AccountClass, AccountClass.id == AccountGroup.account_class_id)
            .where(GlAccount.id == ledger_id)
        ).first()
        if row is None or row[0].company_id != company_id or not row[0].is_active:
            raise ApiError("Pick an active ledger of this company.", errors={"glAccountId": ["Not found."]})
        ledger, class_type = row
        allowed = set(classes)
        if class_type not in allowed:
            raise ApiError(
                f"{ledger.account_name} is an {class_type.lower()} ledger; the {label} ledger must be "
                f"{' or '.join(sorted(c.lower() for c in allowed))}.",
                errors={"glAccountId": ["Wrong kind of ledger."]},
            )
        if account_type and ledger.account_type != account_type:
            raise ApiError(
                f"The {label} ledger must be of type {account_type} ({ledger.account_name} is {ledger.account_type}).",
                errors={"glAccountId": ["Wrong ledger type."]},
            )

    def _centre(self, centre_id: int) -> CostCentre:
        centre = self._db.get(CostCentre, centre_id)
        if centre is None or centre.company_id not in visible_company_ids(self._db, self._actor):
            raise NotFound("Cost centre not found.")
        return centre

    def _check_centre_code(self, company_id: int, code: str) -> None:
        taken = self._db.scalar(
            select(CostCentre.id).where(CostCentre.company_id == company_id, CostCentre.code == code)
        )
        if taken is not None:
            raise Conflict(f"Cost centre code {code} is already used.", errors={"code": ["Already used."]})

    def _check_centre_refs(self, company_id: int, branch_id: int | None, principal_id: int | None) -> None:
        if branch_id is not None:
            branch = self._db.get(Branch, branch_id)
            if branch is None or branch.company_id != company_id:
                raise ApiError("Pick a branch of this company.", errors={"branchId": ["Not found."]})
        if principal_id is not None and self._db.get(Principal, principal_id) is None:
            raise ApiError("That brand doesn't exist.", errors={"principalId": ["Not found."]})

    def _centres(self, company_id: int, centre_id: int | None, include_inactive: bool) -> list[CostCentreItem]:
        statement = (
            select(
                CostCentre.id,
                CostCentre.company_id,
                CostCentre.code,
                CostCentre.name,
                CostCentre.cost_centre_type,
                CostCentre.branch_id,
                Branch.name.label("branch_name"),
                CostCentre.principal_id,
                Principal.name.label("principal_name"),
                CostCentre.is_active,
                CostCentre.row_version,
            )
            .outerjoin(Branch, Branch.id == CostCentre.branch_id)
            .outerjoin(Principal, Principal.id == CostCentre.principal_id)
            .where(CostCentre.company_id == company_id)
            .order_by(CostCentre.code)
        )
        if centre_id is not None:
            statement = statement.where(CostCentre.id == centre_id)
        elif not include_inactive:
            statement = statement.where(CostCentre.is_active)
        return [CostCentreItem.model_validate(r) for r in self._db.execute(statement).mappings()]
