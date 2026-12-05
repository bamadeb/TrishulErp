import datetime as dt
from decimal import Decimal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, RowVersion, UtcDateTime
from trishul_api.db.models.generated.pre import FinanceApplicationStatus, FinancerFinancerType

MONEY = dict(max_digits=18, decimal_places=2)


class FinancerIn(InputModel):
    code: str = Field(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9_]+$")
    name: str = Field(min_length=1, max_length=120)
    financer_type: FinancerFinancerType
    contact_person: str | None = Field(None, max_length=100)
    phone: str | None = Field(None, max_length=15)
    email: str | None = Field(None, max_length=120)
    branch_address: str | None = Field(None, max_length=500)
    is_empanelled: bool = True
    is_active: bool = True


class FinancerOut(ApiModel):
    id: int
    code: str
    name: str
    financer_type: FinancerFinancerType
    contact_person: str | None
    phone: str | None
    email: str | None
    branch_address: str | None
    is_empanelled: bool
    is_active: bool
    row_version: RowVersion


class FinanceApplicationIn(InputModel):
    financer_id: int
    loan_amount: Decimal = Field(gt=0, **MONEY)
    down_payment: Decimal | None = Field(None, ge=0, **MONEY)
    tenure_months: int | None = Field(None, ge=1, le=360)
    interest_rate: Decimal | None = Field(None, ge=0, le=99.99, max_digits=5, decimal_places=2)
    financer_reference: str | None = Field(None, max_length=60)


class FinanceSanction(InputModel):
    sanctioned_amount: Decimal = Field(gt=0, **MONEY)
    sanctioned_on: dt.date | None = Field(None, description="Default today.")
    interest_rate: Decimal | None = Field(None, ge=0, le=99.99, max_digits=5, decimal_places=2)
    tenure_months: int | None = Field(None, ge=1, le=360)
    financer_reference: str | None = Field(None, max_length=60)


class FinanceDisbursement(InputModel):
    disbursed_amount: Decimal = Field(gt=0, **MONEY)
    disbursed_on: dt.date | None = Field(None, description="Default today.")


class FinanceNote(InputModel):
    note: str | None = Field(None, max_length=300)


class FinanceHistoryItem(ApiModel):
    from_status: str | None
    to_status: str
    changed_at: UtcDateTime
    changed_by: str | None
    remarks: str | None


class FinanceApplicationOut(ApiModel):
    id: int
    application_no: str
    opportunity_id: int
    financer_id: int
    financer_name: str
    financer_type: FinancerFinancerType
    loan_amount: Decimal
    down_payment: Decimal | None
    tenure_months: int | None
    interest_rate: Decimal | None
    applied_on: dt.date | None
    status: FinanceApplicationStatus
    sanctioned_amount: Decimal | None
    sanctioned_on: dt.date | None
    disbursed_amount: Decimal | None
    disbursed_on: dt.date | None
    financer_reference: str | None
    history: list[FinanceHistoryItem]
    row_version: RowVersion
