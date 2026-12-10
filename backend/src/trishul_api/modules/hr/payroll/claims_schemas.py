"""Reimbursement claims. Amounts stay Decimal; JSON uses camelCase."""

from datetime import date, datetime
from decimal import Decimal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, PageQuery

ClaimPaidVia = str


class ClaimCategory(ApiModel):
    id: int
    code: str
    label: str


class ClaimPolicy(ApiModel):
    period_from: date
    period_to: date
    per_claim_limit: Decimal | None = None
    claimed_in_period: Decimal
    remaining: Decimal | None = None
    categories: list[ClaimCategory]
    note: str


class ClaimWrite(InputModel):
    expense_type_id: int = Field(gt=0)
    expense_date: date
    amount: Decimal = Field(gt=0, le=Decimal("99999999.99"))
    description: str = Field(min_length=3, max_length=300)
    paid_via: str = Field(pattern="^(Payroll|Direct)$")
    period: date


class ClaimDecision(InputModel):
    remarks: str = Field(default="", max_length=500)


class ClaimPayment(InputModel):
    method: str = Field(pattern="^(Payroll|Direct)$")
    reference: str = Field(min_length=3, max_length=60)
    paid_on: date


class ClaimBulkPayment(InputModel):
    claim_ids: list[int] = Field(min_length=1, max_length=100)
    method: str = Field(pattern="^(Payroll|Direct)$")
    reference: str = Field(min_length=3, max_length=60)
    paid_on: date


class ClaimCategoryWrite(InputModel):
    code: str = Field(min_length=2, max_length=40)
    label: str = Field(min_length=2, max_length=120)


class ClaimListQuery(PageQuery):
    period: date
    status: str | None = Field(None, max_length=20)
    department_id: int | None = Field(None, gt=0)
    category_id: int | None = Field(None, gt=0)
    date_from: date | None = None
    date_to: date | None = None
    audience: str = Field("mine", pattern="^(mine|team|organization)$")


class ClaimRow(ApiModel):
    id: int
    claim_no: str
    employee_id: int
    employee_code: str
    employee_name: str
    department: str
    category: str
    category_id: int
    claim_date: date
    expense_date: date
    amount: Decimal
    approved_amount: Decimal | None = None
    status: str
    pending_with: str | None = None
    paid_via: str | None = None
    can_view: bool
    can_edit: bool
    can_approve: bool
    can_reject: bool
    can_pay: bool
    can_withdraw: bool = False
    can_clarify: bool = False


class ClaimHistoryItem(ApiModel):
    at: datetime
    actor: str
    from_status: str | None = None
    to_status: str
    remarks: str


class ClaimDetail(ClaimRow):
    description: str
    eligible_amount: Decimal
    period_from: date | None = None
    period_to: date | None = None
    designation: str
    manager: str
    policy_note: str
    receipt_name: str | None = None
    receipt_id: int | None = None
    payment_reference: str | None = None
    payment_date: date | None = None
    bank_name: str | None = None
    bank_account: str | None = None
    history: list[ClaimHistoryItem]
    current_step: str | None = None


class ClaimDepartment(ApiModel):
    id: int
    name: str


class ClaimSlice(ApiModel):
    label: str
    count: int
    amount: Decimal


class ClaimTrendPoint(ApiModel):
    month: str
    label: str
    count: int
    amount: Decimal


class ClaimStage(ApiModel):
    label: str
    state: str
    when: date | None = None


class ClaimDashboard(ApiModel):
    period_from: date
    period_to: date
    total_claims: int
    pending_approval: int
    approved_amount: Decimal
    payment_pending: Decimal
    paid_amount: Decimal
    status_slices: list[ClaimSlice]
    trend: list[ClaimTrendPoint]
    categories: list[ClaimSlice]
    departments: list[ClaimDepartment]
    can_configure: bool
    can_raise: bool
    progress_claim_no: str | None = None
    progress_category: str | None = None
    progress: list[ClaimStage] = Field(default_factory=list)


class ClaimPaymentResult(ApiModel):
    paid: int
    claim_nos: list[str]
