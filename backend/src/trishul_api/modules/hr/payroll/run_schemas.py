"""Payroll run requests and responses. JSON is camelCase."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel
from trishul_api.db.models.generated.hr import PayrollRunStatus


class PayrollRunRequest(InputModel):
    month: date


class PayrollLine(ApiModel):
    code: str
    name: str
    amount: Decimal
    source: str


class PayrollEmployeeDetail(ApiModel):
    employee_id: int
    employee_code: str
    full_name: str
    department: str | None
    designation: str | None
    paid_days: Decimal
    lop_days: Decimal
    gross: Decimal
    deductions: Decimal
    net_pay: Decimal
    lines: list[PayrollLine]


class PayrollDifference(ApiModel):
    employee_code: str
    full_name: str
    previous_net: Decimal | None
    next_net: Decimal | None
    change: str


class PayrollPreview(ApiModel):
    run_id: int
    status: PayrollRunStatus
    previous_employees: int
    next_employees: int
    previous_gross: Decimal
    next_gross: Decimal
    previous_deductions: Decimal
    next_deductions: Decimal
    previous_net: Decimal
    next_net: Decimal
    differences: list[PayrollDifference]


class PayrollException(ApiModel):
    employee_id: int
    employee_code: str
    full_name: str
    issue: str
    details: str
    action: str


class PayrollValidation(ApiModel):
    period_month: date
    checked_at: datetime
    processed: bool
    total_active_employees: int
    eligible_for_payroll: int
    payroll_tada: Decimal
    amount_for_payroll: Decimal
    outside_payroll: Decimal
    missing_salary_structure: int
    unverified_bank_details: int
    attendance_not_finalized: int
    other_exceptions: int
    attendance_finalized: bool
    attendance_processed: bool = False
    attendance_period_start: date
    attendance_period_end: date
    attendance_finalized_at: datetime | None = None
    attendance_finalized_by: str = ""
    run_id: int | None = None
    run_status: str = "Draft"
    workflow_stage: int = Field(default=1, ge=1, le=6)
    can_proceed: bool
    blocked_reasons: list[str] = Field(default_factory=list)
    exceptions: list[PayrollException]


PayslipApprovalStatus = Literal["Ready", "On Hold", "Approved", "Rejected", "Returned", "Draft"]
PayrollApprovalAction = Literal["approve", "hold", "release", "return", "reject"]
PayrollApprovalSort = Literal[
    "employeeCode",
    "fullName",
    "department",
    "designation",
    "paidDays",
    "lopDays",
    "gross",
    "deductions",
    "tada",
    "netPay",
    "status",
]


class PayrollApprovalQuery(ApiModel):
    page: int = Field(1, ge=1)
    page_size: int = Field(50, ge=25, le=100, alias="pageSize")
    search: str = ""
    department: str = ""
    designation: str = ""
    status: str = ""
    sort: PayrollApprovalSort = "employeeCode"
    direction: Literal["asc", "desc"] = "asc"


class PayrollApprovalSummary(ApiModel):
    total_employees: int
    ready: int
    on_hold: int
    approved: int
    rejected: int
    returned: int
    net_payable: Decimal
    ready_net: Decimal


class PayrollApprovalRow(ApiModel):
    payslip_id: int
    employee_id: int
    employee_code: str
    full_name: str
    department: str | None
    designation: str | None
    paid_days: Decimal
    lop_days: Decimal
    gross: Decimal
    deductions: Decimal
    tada: Decimal
    net_pay: Decimal
    status: str
    status_label: str


class PayrollApprovalPage(ApiModel):
    run_id: int | None
    period_month: date
    period_start: date
    period_end: date
    run_status: str
    workflow_stage: int
    can_decide: bool
    summary: PayrollApprovalSummary
    departments: list[str]
    designations: list[str]
    total: int
    page: int
    page_size: int
    items: list[PayrollApprovalRow]


class PayrollApprovalLine(ApiModel):
    code: str
    name: str
    amount: Decimal
    component_type: str


class PayrollApprovalHistory(ApiModel):
    changed_at: datetime
    from_status: str | None
    to_status: str
    remarks: str | None
    changed_by: str


class PayrollApprovalPrior(ApiModel):
    period_month: date
    run_status: str
    net_pay: Decimal
    approval_status: str


class PayrollStructureHistory(ApiModel):
    effective_from: date
    effective_to: date | None
    approval_status: str
    monthly_gross: Decimal


class PayrollApprovalDetail(ApiModel):
    row: PayrollApprovalRow
    period_start: date
    period_end: date
    present: int
    absent: int
    half_day: int
    leave: int
    lines: list[PayrollApprovalLine]
    prior_payroll: list[PayrollApprovalPrior]
    structures: list[PayrollStructureHistory]
    decisions: list[PayrollApprovalHistory]
    previous_employee_id: int | None
    next_employee_id: int | None


class PayrollApprovalDecisionIn(InputModel):
    action: PayrollApprovalAction
    employee_ids: list[int] = Field(default_factory=list, alias="employeeIds")
    reason: str = ""
    all_ready: bool = Field(False, alias="allReady")


class PayrollApprovalDecision(ApiModel):
    run_id: int
    run_status: str
    changed: int
    skipped: int
    message: str


class PayrollRunItem(ApiModel):
    id: int
    period_month: date
    run_date: date
    status: PayrollRunStatus
    employees: int = Field(ge=0)
    gross: Decimal
    deductions: Decimal
    net_pay: Decimal
