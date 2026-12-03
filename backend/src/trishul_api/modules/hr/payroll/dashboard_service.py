"""Payroll dashboard counts from employees, salary structures, the attendance lock and payroll runs."""

from datetime import date
from decimal import Decimal

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.db.models import (
    Designation,
    Employee,
    EmployeeProfile,
    PayrollRun,
    Payslip,
    SalaryComponent,
    SalaryStructure,
    SalaryStructureLine,
    SalaryTemplate,
)
from trishul_api.modules.hr.attendance.finalization_ops import is_month_finalized
from trishul_api.modules.hr.payroll.dashboard_schemas import (
    PayrollDashboard,
    PayrollSummary,
    PayrollTask,
    PayrollWorkflowStep,
)
from trishul_api.modules.hr.payroll.structure_repository import _current_structures

ON_PAYROLL = ("Active", "Notice")
MANAGE = ("hr.salary_component.manage", "core.employee.manage")
DEDUCTION_TYPES = ("Employee Deduction", "Deduction")
EMPLOYER_TYPES = ("Employer Contribution", "Employer contribution")


def _money(value: object) -> Decimal:
    return Decimal(value or 0).quantize(Decimal("0.01"))


def _person(first: str, last: str | None) -> str:
    return f"{first} {last or ''}".strip()


class PayrollDashboardService:
    def __init__(self, db: Session) -> None:
        self._db = db

    def dashboard(self, actor: CurrentUser) -> PayrollDashboard:
        period = date.today().replace(day=1)
        locked = is_month_finalized(self._db, period.year, period.month)
        current = _current_structures()
        on_payroll = and_(Employee.status.in_(ON_PAYROLL), Employee.is_active == True)  # noqa: E712
        counts = {
            status: int(total)
            for status, total in self._db.execute(
                select(current.c.approval_status, func.count())
                .select_from(Employee)
                .outerjoin(current, current.c.employee_id == Employee.id)
                .where(on_payroll)
                .group_by(current.c.approval_status)
            )
        }
        employees = sum(counts.values())
        pending = counts.get("Pending Approval", 0)
        approved = counts.get("Approved", 0)
        drafts = counts.get("Draft", 0) + counts.get("Returned", 0) + counts.get("Rejected", 0)
        assigned = employees - counts.get(None, 0)
        templates = int(
            self._db.scalar(
                select(func.count())
                .select_from(SalaryTemplate)
                .where(SalaryTemplate.is_active == True, SalaryTemplate.approval_status == "Approved")  # noqa: E712
            )
            or 0
        )
        run_counts = {
            status: int(total)
            for status, total in self._db.execute(
                select(PayrollRun.status, func.count())
                .where(PayrollRun.is_active == True)  # noqa: E712
                .group_by(PayrollRun.status)
            )
        }
        run = self._db.scalars(
            select(PayrollRun)
            .where(PayrollRun.is_active == True, PayrollRun.period_month == period)  # noqa: E712
            .order_by(PayrollRun.id.desc())
        ).first()
        approved_ids = (
            select(current.c.structure_id)
            .select_from(Employee)
            .join(current, current.c.employee_id == Employee.id)
            .where(on_payroll, current.c.approval_status == "Approved")
        )
        gross = self._sum_structure(current.c.monthly_gross, current, approved_ids)
        annual = self._sum_structure(current.c.annual_ctc, current, approved_ids)
        deductions = self._sum_lines(approved_ids, DEDUCTION_TYPES)
        employer = self._sum_lines(approved_ids, EMPLOYER_TYPES)
        if run is None:
            summary = PayrollSummary(
                employees=employees,
                included_in_gross=approved,
                monthly_gross=gross,
                employee_deductions=deductions,
                employer_contributions=employer,
                estimated_net_pay=gross - deductions,
                annual_ctc=annual,
                payroll_status="Not processed",
                figures_from="approved-structures",
            )
        else:
            paid = int(
                self._db.scalar(
                    select(func.count())
                    .select_from(Payslip)
                    .where(Payslip.payroll_run_id == run.id, Payslip.is_active == True)  # noqa: E712
                )
                or 0
            )
            summary = PayrollSummary(
                employees=employees,
                included_in_gross=paid,
                monthly_gross=_money(run.total_gross),
                employee_deductions=_money(run.total_deductions),
                employer_contributions=employer,
                estimated_net_pay=_money(run.total_net),
                annual_ctc=annual,
                payroll_status=run.status,
                figures_from="payroll-run",
            )
        workflow = self._workflow(
            employees=employees,
            assigned=assigned,
            pending=pending,
            approved=approved,
            drafts=drafts,
            templates=templates,
            locked=locked,
            run_status=None if run is None else run.status,
        )
        return PayrollDashboard(
            period=period,
            employees=employees,
            pending_salary_approvals=pending,
            approved_structures=approved,
            payrolls_in_progress=run_counts.get("Draft", 0) + run_counts.get("Processed", 0),
            pending_payments=run_counts.get("Approved", 0),
            attendance_locked=locked,
            full_access=actor.can(*MANAGE),
            access_label="Full Access" if actor.can(*MANAGE) else "View",
            summary=summary,
            workflow=workflow,
            tasks=self._tasks(actor, period, workflow),
        )

    def _sum_structure(self, column: object, current: object, approved_ids: object) -> Decimal:
        return _money(
            self._db.scalar(select(func.coalesce(func.sum(column), 0)).where(current.c.structure_id.in_(approved_ids)))  # type: ignore[attr-defined]
        )

    def _sum_lines(self, approved_ids: object, types: tuple[str, ...]) -> Decimal:
        return _money(
            self._db.scalar(
                select(func.coalesce(func.sum(SalaryStructureLine.monthly_amount), 0))
                .join(SalaryComponent, SalaryComponent.id == SalaryStructureLine.salary_component_id)
                .where(
                    SalaryStructureLine.salary_structure_id.in_(approved_ids),  # type: ignore[attr-defined]
                    SalaryStructureLine.is_active == True,  # noqa: E712
                    SalaryComponent.component_type.in_(types),
                )
            )
        )

    def _workflow(
        self,
        *,
        employees: int,
        assigned: int,
        pending: int,
        approved: int,
        drafts: int,
        templates: int,
        locked: bool,
        run_status: str | None,
    ) -> list[PayrollWorkflowStep]:
        if employees == 0:
            assign = "blocked"
        elif assigned == employees:
            assign = "completed"
        else:
            assign = "pending"
        if pending or drafts:
            salary = "pending"
        elif assigned == 0:
            salary = "blocked"
        else:
            salary = "completed"
        if run_status in ("Processed", "Approved", "Paid", "Locked"):
            process = "completed"
        elif run_status == "Draft":
            process = "pending"
        elif not locked or approved == 0:
            process = "blocked"
        else:
            process = "pending"
        if run_status in ("Approved", "Paid", "Locked"):
            payroll = "completed"
        elif run_status == "Processed":
            payroll = "pending"
        else:
            payroll = "blocked"
        if run_status in ("Paid", "Locked"):
            payment = "completed"
        elif run_status == "Approved":
            payment = "pending"
        else:
            payment = "blocked"
        return [
            PayrollWorkflowStep(
                key="templates",
                label="Configure Templates & Components",
                state="completed" if templates else "pending",
                route="/hr/payroll/templates",
            ),
            PayrollWorkflowStep(
                key="assign",
                label="Assign Salary Structure",
                state=assign,
                route="/hr/payroll/salary-structure",
            ),
            PayrollWorkflowStep(
                key="approve-salary",
                label="Approve Salary Structure",
                state=salary,
                route="/hr/payroll/salary-approvals",
            ),
            PayrollWorkflowStep(
                key="attendance",
                label="Finalize Attendance",
                state="completed" if locked else "pending",
                route="/hr/attendance/finalization",
            ),
            PayrollWorkflowStep(
                key="process",
                label="Process Payroll",
                state=process,
                route="/hr/payroll/processing",
            ),
            PayrollWorkflowStep(
                key="approve-payroll",
                label="Approve Payroll",
                state=payroll,
                route="/hr/payroll/approvals",
            ),
            PayrollWorkflowStep(
                key="payment",
                label="Bank Payment",
                state=payment,
                route="/hr/payroll/approvals",
            ),
        ]

    def _tasks(self, actor: CurrentUser, period: date, workflow: list[PayrollWorkflowStep]) -> list[PayrollTask]:
        manage = actor.can(*MANAGE)
        tasks: list[PayrollTask] = []
        salary_rows = self._db.execute(
            select(
                Employee.id,
                Employee.employee_code,
                Employee.first_name,
                Employee.last_name,
                Designation.name,
                SalaryStructure.monthly_gross,
                SalaryStructure.annual_ctc,
                SalaryStructure.submitted_at,
                SalaryStructure.row_version,
            )
            .join(SalaryStructure, SalaryStructure.employee_id == Employee.id)
            .outerjoin(Designation, Designation.id == Employee.designation_id)
            .where(SalaryStructure.is_active == True, SalaryStructure.approval_status == "Pending Approval")  # noqa: E712
            .order_by(SalaryStructure.submitted_at.asc(), SalaryStructure.id.asc())
            .limit(25)
        )
        for row in salary_rows:
            tasks.append(
                PayrollTask(
                    kind="salary-approval",
                    title="Salary Structure Approval",
                    employee_id=row.id,
                    employee_code=row.employee_code,
                    employee_name=_person(row.first_name, row.last_name),
                    designation=row.name,
                    details=row.name or "No designation",
                    submitted_at=row.submitted_at,
                    status="Pending Approval",
                    monthly_gross=_money(row.monthly_gross),
                    annual_ctc=_money(row.annual_ctc),
                    row_version=row.row_version,
                    can_decide=manage and actor.employee_id != row.id,
                )
            )
        for run in self._db.scalars(
            select(PayrollRun)
            .where(PayrollRun.is_active == True, PayrollRun.status == "Processed")  # noqa: E712
            .order_by(PayrollRun.period_month.desc(), PayrollRun.id.desc())
            .limit(6)
        ):
            tasks.append(
                PayrollTask(
                    kind="payroll-approval",
                    title="Payroll Approval",
                    details="Calculated payroll is waiting for approval",
                    status=run.status,
                    run_id=run.id,
                    period_month=run.period_month,
                    monthly_gross=_money(run.total_gross),
                    can_decide=False,
                )
            )
        process = next(step for step in workflow if step.key == "process")
        if process.state == "pending":
            tasks.append(
                PayrollTask(
                    kind="payroll-processing",
                    title="Payroll Processing",
                    details="Attendance is locked and this month has no completed payroll run",
                    status="Pending",
                    period_month=period,
                    can_decide=manage,
                )
            )
        from trishul_api.config import get_settings

        missing_bank = or_(
            EmployeeProfile.id.is_(None),
            EmployeeProfile.bank_name.is_(None),
            func.trim(EmployeeProfile.bank_name) == "",
            EmployeeProfile.bank_account_no.is_(None),
            func.trim(EmployeeProfile.bank_account_no) == "",
            EmployeeProfile.ifsc.is_(None),
            func.trim(EmployeeProfile.ifsc) == "",
        )
        if get_settings().environment != "dev":
            missing_bank = or_(missing_bank, EmployeeProfile.bank_remarks.like("TEST DATA%"))
        bank_rows = self._db.execute(
            select(Employee.id, Employee.employee_code, Employee.first_name, Employee.last_name, Designation.name)
            .outerjoin(
                EmployeeProfile,
                and_(EmployeeProfile.employee_id == Employee.id, EmployeeProfile.is_active == True),  # noqa: E712
            )
            .outerjoin(Designation, Designation.id == Employee.designation_id)
            .where(Employee.status.in_(ON_PAYROLL), Employee.is_active == True, missing_bank)  # noqa: E712
            .order_by(Employee.employee_code.asc())
            .limit(12)
        )
        for row in bank_rows:
            tasks.append(
                PayrollTask(
                    kind="bank-verification",
                    title="Employee Bank Detail Verification",
                    employee_id=row.id,
                    employee_code=row.employee_code,
                    employee_name=_person(row.first_name, row.last_name),
                    designation=row.name,
                    details="Bank name, account or IFSC is not saved",
                    status="Pending",
                    can_decide=False,
                )
            )
        return tasks
