"""Loan and salary-advance applications. JSON uses camelCase."""

from datetime import date, datetime
from decimal import Decimal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, PageQuery

LOAN_PURPOSES = ("Medical emergency", "Child education", "Child's marriage", "Own marriage")
LOAN_LIMIT = Decimal("30000")
MAX_INSTALLMENTS = 6


class LoanWrite(InputModel):
    request_type: str = Field(pattern="^(Loan|Salary advance)$")
    purpose: str = Field(min_length=2, max_length=80)
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=2)
    request_date: date
    needed_on: date | None = None
    installments: int | None = Field(None, ge=1, le=24)
    remarks: str = Field("", max_length=500)


class LoanDecision(InputModel):
    recommendation: str = Field(pattern="^(Recommended|Not recommended|Clarification)$")
    comments: str = Field("", max_length=500)


class LoanCommitteeDecision(InputModel):
    approved: bool
    remarks: str = Field(min_length=2, max_length=500)


class LoanDisbursement(InputModel):
    reference: str = Field(min_length=2, max_length=80)
    paid_on: date


class LoanBulkDecision(InputModel):
    application_ids: list[int] = Field(min_length=1, max_length=50)
    comments: str = Field("", max_length=500)


class LoanListQuery(PageQuery):
    audience: str = Field("mine", pattern="^(mine|team|committee|finance)$")
    tab: str = Field("all", max_length=20)
    search: str | None = Field(None, max_length=80)
    request_type: str | None = Field(None, max_length=30)
    purpose: str | None = Field(None, max_length=80)
    date_from: date | None = None
    date_to: date | None = None


class LoanCheck(ApiModel):
    label: str
    result: str
    detail: str


class LoanInstallment(ApiModel):
    month: str
    amount: Decimal


class LoanRow(ApiModel):
    id: int
    application_no: str
    employee_id: int
    employee_code: str
    employee_name: str
    department: str
    request_type: str
    purpose: str
    amount: Decimal
    installments: int | None = None
    request_date: date
    service_period: str
    previous_clearance: str
    status: str
    can_review: bool
    can_recommend: bool
    can_decide: bool
    can_disburse: bool


class LoanHistoryItem(ApiModel):
    at: datetime
    actor: str
    to_status: str
    remarks: str


class LoanDetail(LoanRow):
    designation: str
    date_of_joining: date | None = None
    employment_type: str
    payroll_status: str
    manager: str
    hierarchy: str
    needed_on: date | None = None
    remarks: str
    recommendation: str | None = None
    recommendation_note: str | None = None
    committee_note: str | None = None
    disbursement_reference: str | None = None
    disbursed_on: date | None = None
    document_name: str | None = None
    checks: list[LoanCheck]
    schedule: list[LoanInstallment]
    history: list[LoanHistoryItem]
    policy_note: str


class LoanDashboard(ApiModel):
    total: int
    pending: int
    forwarded: int
    approved: int
    rejected: int
    purposes: list[str]


class LoanPolicy(ApiModel):
    """Active loan rules plus the signed-in employee's eligibility. Dates stay empty when no policy master exists."""

    eligible: bool
    summary: str
    checks: list[LoanCheck]
    purposes: list[str]
    maximum_amount: Decimal
    max_installments: int
    illustrative_emi: Decimal
    notice_days: int
    salary_advance_summary: str
    effective_on: date | None = None
    updated_on: date | None = None


class LoanBulkResult(ApiModel):
    forwarded: int
    application_nos: list[str]
