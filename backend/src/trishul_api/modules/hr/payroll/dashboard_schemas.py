"""Payroll dashboard responses. JSON is camelCase. Amounts come from saved rows."""

from datetime import date
from decimal import Decimal
from typing import Literal

from trishul_api.common.schemas import ApiModel, RowVersion, UtcDateTime

WorkflowState = Literal["completed", "pending", "blocked"]
TaskKind = Literal["salary-approval", "payroll-approval", "bank-verification", "payroll-processing"]
FiguresFrom = Literal["payroll-run", "approved-structures"]


class PayrollWorkflowStep(ApiModel):
    key: str
    label: str
    state: WorkflowState
    route: str


class PayrollTask(ApiModel):
    kind: TaskKind
    title: str
    employee_id: int | None = None
    employee_code: str | None = None
    employee_name: str | None = None
    designation: str | None = None
    details: str
    submitted_at: UtcDateTime | None = None
    status: str
    monthly_gross: Decimal | None = None
    annual_ctc: Decimal | None = None
    row_version: RowVersion | None = None
    run_id: int | None = None
    period_month: date | None = None
    can_decide: bool = False


class PayrollSummary(ApiModel):
    employees: int
    included_in_gross: int
    monthly_gross: Decimal
    employee_deductions: Decimal
    employer_contributions: Decimal
    estimated_net_pay: Decimal
    annual_ctc: Decimal
    payroll_status: str
    figures_from: FiguresFrom


class PayrollDashboard(ApiModel):
    period: date
    employees: int
    pending_salary_approvals: int
    approved_structures: int
    payrolls_in_progress: int
    pending_payments: int
    attendance_locked: bool
    full_access: bool
    access_label: str
    summary: PayrollSummary
    workflow: list[PayrollWorkflowStep]
    tasks: list[PayrollTask]
