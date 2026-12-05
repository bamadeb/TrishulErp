"""Shared payroll workflow response. The current step is calculated once on the server."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel

StepState = Literal["done", "current", "pending"]


class WorkflowStep(ApiModel):
    number: int
    label: str
    icon: str
    route: str
    state: StepState
    status_label: str
    detail: str | None = None


class PayrollWorkflow(ApiModel):
    period_month: date
    period_start: date
    period_end: date
    run_status: str
    current_step: int
    payslip_required: int = 0
    payslip_generated: int = 0
    generated_employee_ids: list[int] = []
    steps: list[WorkflowStep]


class PayslipGenerateIn(InputModel):
    employee_ids: list[int] = Field(default_factory=list)


class RegisterRow(ApiModel):
    employee_id: int
    employee_code: str
    employee_name: str
    department: str | None
    designation: str | None
    paid_days: Decimal
    lop_days: Decimal
    gross: Decimal
    deductions: Decimal
    tada: Decimal
    net_pay: Decimal
    approval_status: str
    payment_status: str
    payslip_status: str


class RegisterSummary(ApiModel):
    employees: int
    net_payable: Decimal
    bank_paid: Decimal
    approved_net: Decimal
    difference: Decimal
    payslips_generated: int
    payslips_pending: int
    paid_days: Decimal
    lop_days: Decimal
    gross: Decimal
    deductions: Decimal
    tada: Decimal
    exceptions: int
    marked: bool
    locked: bool
    bank_complete: bool


class ClosureRecord(ApiModel):
    period_month: date
    period_start: date
    period_end: date
    locked_at: datetime | None
    locked_by: str | None


class PayrollRegister(ApiModel):
    period_month: date
    period_start: date
    period_end: date
    run_status: str
    summary: RegisterSummary
    departments: list[str]
    rows: list[RegisterRow]
    previous: ClosureRecord | None
    history: list[ClosureRecord]
