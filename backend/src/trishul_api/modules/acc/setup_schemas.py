from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, RowVersion
from trishul_api.db.models import (
    AccountRole,
    CostCentreCostCentreType,
    TaxAccountComponent,
    TaxAccountDirection,
)


class PostingSetupQuery(ApiModel):
    company_id: int = Field(gt=0)


class LedgerRef(ApiModel):
    id: int
    account_code: str
    account_name: str


class PostingRoleItem(ApiModel):
    role: AccountRole
    label: str
    description: str
    allowed_classes: list[str] = Field(description="Ledger classes that fit this role.")
    required_type: str | None = Field(description="Ledger type the role needs, if any (e.g. Receivable).")
    ledger: LedgerRef | None


class TaxLedgerItem(ApiModel):
    tax_component: TaxAccountComponent
    direction: TaxAccountDirection
    allowed_classes: list[str]
    required: bool = Field(description="Needed before posting (Cess only if used).")
    ledger: LedgerRef | None


class CategoryLedgerItem(ApiModel):
    item_category_id: int
    code: str
    name: str
    sales: LedgerRef | None
    purchase: LedgerRef | None
    stock: LedgerRef | None
    cogs: LedgerRef | None


class PostingSetup(ApiModel):
    company_id: int
    roles: list[PostingRoleItem]
    tax_ledgers: list[TaxLedgerItem]
    categories: list[CategoryLedgerItem]
    missing: list[str] = Field(description="What is still to be set before the company can post.")


class PostingRoleSet(InputModel):
    role: AccountRole
    gl_account_id: int = Field(gt=0)


class TaxLedgerSet(InputModel):
    tax_component: TaxAccountComponent
    direction: TaxAccountDirection
    gl_account_id: int | None = Field(None, gt=0, description="Empty = clear (Cess and reverse-charge Cess only).")


class CategoryLedgerSet(InputModel):
    item_category_id: int = Field(gt=0)
    sales_gl_account_id: int | None = Field(None, gt=0, description="Empty = the company's default.")
    purchase_gl_account_id: int | None = Field(None, gt=0)
    stock_gl_account_id: int | None = Field(None, gt=0)
    cogs_gl_account_id: int | None = Field(None, gt=0)


# ---------------------------------------------------------------------- cost centres
class CostCentreQuery(ApiModel):
    company_id: int = Field(gt=0)
    include_inactive: bool = False


class CostCentreItem(ApiModel):
    id: int
    company_id: int
    code: str
    name: str
    cost_centre_type: CostCentreCostCentreType
    branch_id: int | None
    branch_name: str | None
    principal_id: int | None
    principal_name: str | None
    is_active: bool
    row_version: RowVersion


class CostCentreCreate(InputModel):
    company_id: int = Field(gt=0)
    code: str = Field(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9][A-Za-z0-9\-/.]*$")
    name: str = Field(min_length=1, max_length=100)
    cost_centre_type: CostCentreCostCentreType
    branch_id: int | None = Field(None, gt=0)
    principal_id: int | None = Field(None, gt=0, description="Brand, for brand-wise results.")


class CostCentreUpdate(InputModel):
    name: str | None = Field(None, min_length=1, max_length=100)
    cost_centre_type: CostCentreCostCentreType | None = None
    branch_id: int | None = Field(None, gt=0)
    principal_id: int | None = Field(None, gt=0)


class CostCentreBranchResult(ApiModel):
    created: int
    existing: int


class OptionItem(ApiModel):
    id: int
    code: str
    name: str


class CostCentreOptions(ApiModel):
    branches: list[OptionItem] = Field(description="Active branches of the company.")
    brands: list[OptionItem] = Field(description="Active brands (principals).")
