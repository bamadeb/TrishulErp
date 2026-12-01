from typing import Literal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, RowVersion
from trishul_api.db.models import AccountClassClassType, GlAccountAccountType

LedgerStatusFilter = Literal["active", "inactive", "all"]

_CODE = r"^[A-Za-z0-9][A-Za-z0-9\-/.]*$"


class AccountGroupItem(ApiModel):
    id: int
    code: str
    name: str
    class_type: AccountClassClassType
    parent_group_id: int | None
    company_id: int | None = Field(description="Empty = a standard group shared by every company.")
    sort_order: int
    ledger_count: int = Field(description="Active ledgers of the company in this group.")
    row_version: RowVersion
    row_version: RowVersion


class AccountGroupQuery(ApiModel):
    company_id: int = Field(gt=0)


class AccountGroupCreate(InputModel):
    company_id: int = Field(gt=0)
    code: str = Field(min_length=1, max_length=10, pattern=_CODE)
    name: str = Field(min_length=1, max_length=100)
    parent_group_id: int = Field(gt=0, description="The group it sits under; its class comes from there.")


class AccountGroupUpdate(InputModel):
    name: str = Field(min_length=1, max_length=100)


class LedgerQuery(ApiModel):
    company_id: int = Field(gt=0)
    status: LedgerStatusFilter = "active"
    search: str | None = Field(None, max_length=100, description="Code or name.")
    account_group_id: int | None = Field(None, gt=0)


class LedgerItem(ApiModel):
    id: int
    company_id: int
    account_code: str
    account_name: str
    account_group_id: int
    group_name: str
    class_type: AccountClassClassType
    account_type: GlAccountAccountType
    is_control_account: bool
    allow_manual_entry: bool
    is_active: bool
    roles: list[str] = Field(description="Posting roles and GST ledgers this ledger is set as.")
    row_version: RowVersion


class LedgerCreate(InputModel):
    company_id: int = Field(gt=0)
    account_code: str = Field(min_length=1, max_length=20, pattern=_CODE)
    account_name: str = Field(min_length=1, max_length=150)
    account_group_id: int = Field(gt=0)
    account_type: GlAccountAccountType = "General"
    allow_manual_entry: bool = True


class LedgerUpdate(InputModel):
    account_code: str | None = Field(None, min_length=1, max_length=20, pattern=_CODE)
    account_name: str | None = Field(None, min_length=1, max_length=150)
    account_group_id: int | None = Field(None, gt=0)
    account_type: GlAccountAccountType | None = None
    allow_manual_entry: bool | None = None


class TemplateResult(ApiModel):
    ledgers_created: int
    ledgers_existing: int
    roles_filled: int
    tax_ledgers_filled: int
