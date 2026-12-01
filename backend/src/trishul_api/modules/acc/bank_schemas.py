from datetime import date

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, RowVersion
from trishul_api.db.models import BankAccountAccountType

_IFSC = r"^[A-Za-z]{4}0[A-Za-z0-9]{6}$"
_ACCOUNT_NO = r"^[0-9A-Za-z\-]{4,30}$"


class BankAccountQuery(ApiModel):
    company_id: int = Field(gt=0)
    include_inactive: bool = False


class BankAccountItem(ApiModel):
    id: int
    company_id: int
    branch_id: int | None
    branch_name: str | None = Field(description="Our branch the account belongs to (cash: the branch's cash box).")
    account_type: BankAccountAccountType
    bank_name: str
    account_name: str | None
    account_number_masked: str | None = Field(description="Last four digits only, e.g. ••••1234.")
    account_number: str | None = Field(description="Full number: only on one account, for set-up users.")
    ifsc: str | None
    bank_branch: str | None
    gl_account_id: int
    ledger_code: str
    ledger_name: str
    currency_code: str
    last_reconciled_date: date | None
    is_active: bool
    row_version: RowVersion


class BankAccountCreate(InputModel):
    company_id: int = Field(gt=0)
    account_type: BankAccountAccountType
    branch_id: int | None = Field(None, gt=0)
    bank_name: str = Field(min_length=1, max_length=100, description="For a cash account, e.g. 'Cash'.")
    account_name: str | None = Field(None, max_length=150, description="Name on the account.")
    account_number: str | None = Field(None, pattern=_ACCOUNT_NO)
    ifsc: str | None = Field(None, pattern=_IFSC)
    bank_branch: str | None = Field(None, max_length=100)
    gl_account_id: int | None = Field(
        None, gt=0, description="An existing Bank / Cash ledger to use; empty = a new ledger is made for it."
    )


class BankAccountUpdate(InputModel):
    branch_id: int | None = Field(None, gt=0)
    bank_name: str | None = Field(None, min_length=1, max_length=100)
    account_name: str | None = Field(None, max_length=150)
    account_number: str | None = Field(None, pattern=_ACCOUNT_NO)
    ifsc: str | None = Field(None, pattern=_IFSC)
    bank_branch: str | None = Field(None, max_length=100)


class BranchCashResult(ApiModel):
    created: int
    existing: int
