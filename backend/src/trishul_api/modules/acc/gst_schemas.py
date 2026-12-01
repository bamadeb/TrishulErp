from datetime import date

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, RowVersion
from trishul_api.db.models import GstinRegistrationRegistrationType

_GSTIN = r"^[0-9]{2}[A-Za-z]{5}[0-9]{4}[A-Za-z][1-9A-Za-z][Zz][0-9A-Za-z]$"


class GstinQuery(ApiModel):
    company_id: int = Field(gt=0)


class GstinItem(ApiModel):
    id: int
    company_id: int
    gstin: str
    state_id: int
    state_name: str
    state_code: str = Field(description="GST state code, e.g. 21 = Odisha.")
    legal_name: str
    trade_name: str | None
    address: str | None
    registration_type: GstinRegistrationRegistrationType
    effective_from: date | None
    e_invoice_from: date | None = Field(description="E-invoicing applies to invoices from this date.")
    is_active: bool
    branch_count: int = Field(description="Active branches that invoice under this GSTIN.")
    row_version: RowVersion


class GstinCreate(InputModel):
    company_id: int = Field(gt=0)
    gstin: str = Field(pattern=_GSTIN, description="15 characters; the state comes from its first two digits.")
    legal_name: str | None = Field(None, max_length=200, description="Empty = the company's legal name.")
    trade_name: str | None = Field(None, max_length=200)
    address: str | None = Field(None, max_length=500, description="Principal place of business.")
    registration_type: GstinRegistrationRegistrationType = "Regular"
    effective_from: date | None = None
    e_invoice_from: date | None = None


class GstinUpdate(InputModel):
    legal_name: str | None = Field(None, min_length=1, max_length=200)
    trade_name: str | None = Field(None, max_length=200)
    address: str | None = Field(None, max_length=500)
    registration_type: GstinRegistrationRegistrationType | None = None
    effective_from: date | None = None
    e_invoice_from: date | None = None


class GstBranchQuery(ApiModel):
    company_id: int = Field(gt=0)


class GstBranchItem(ApiModel):
    id: int
    code: str
    name: str
    branch_type: str
    state_id: int
    state_name: str
    gstin_registration_id: int | None
    gstin: str | None


class GstBranchLink(InputModel):
    branch_ids: list[int] = Field(min_length=1, max_length=500)
