"""One payroll workflow for every payroll page. The current step comes from attendance and the run."""

from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from trishul_api.db.models import PayrollRun
from trishul_api.modules.hr.payroll.cycle import payroll_cycle, payroll_period_locked

STEPS: tuple[tuple[int, str, str, str], ...] = (
    (1, "Attendance Processed", "fact_check", "/hr/attendance/finalization"),
    (2, "Attendance Finalized & Locked", "lock", "/hr/attendance/finalization"),
    (3, "Payroll Processed", "calculate", "/hr/payroll/processing"),
    (4, "Payroll Approved", "verified", "/hr/payroll/approvals"),
    (5, "Bank Payment", "account_balance", "/hr/payroll/payments"),
    (6, "Payslip Generation", "receipt_long", "/hr/payroll/payslips"),
    (7, "Payroll Register & Reconciliation", "menu_book", "/hr/payroll/register"),
    (8, "Payroll Closure & Lock", "lock_clock", "/hr/payroll/closure"),
)


def payroll_workflow_stage(
    *,
    attendance_processed: bool,
    attendance_finalized: bool,
    run_status: str,
    payable: int,
    confirmed: int,
    payslips_required: int = 0,
    payslips_generated: int = 0,
    register_marked: bool = False,
) -> int:
    """Current step from 1 to 8. A locked run finishes the cycle. A marked register opens closure."""
    if run_status == "Locked":
        return 9
    bank_complete = run_status == "Paid" and payable > 0 and confirmed == payable
    payslips_done = bank_complete and payslips_required > 0 and payslips_generated >= payslips_required
    if payslips_done and register_marked:
        return 8
    if payslips_done:
        return 7
    if bank_complete:
        return 6
    if run_status in {"Approved", "Paid"}:
        return 5
    if run_status == "Processed":
        return 4
    if attendance_finalized:
        return 3
    if attendance_processed:
        return 2
    return 1


def _step_status(state: str) -> str:
    if state == "done":
        return "Completed"
    if state == "pending":
        return "Pending"
    return "In Progress"


def load_workflow(session: Session, month: date):
    """Read the shared workflow. Imported lazily so the payment service can call it."""
    from trishul_api.modules.hr.payroll.payment_ops import PayrollPaymentService
    from trishul_api.modules.hr.payroll.run_service import _attendance_gate
    from trishul_api.modules.hr.payroll.workflow_schemas import PayrollWorkflow, WorkflowStep

    period = month.replace(day=1)
    start, end = payroll_cycle(period)
    finalized = payroll_period_locked(session, period)
    gate = _attendance_gate(session, period, finalized)
    run = session.scalar(
        select(PayrollRun).where(PayrollRun.period_month == period, PayrollRun.is_active == True).order_by(PayrollRun.id)  # noqa: E712
    )
    status = str(run.status) if run is not None else "Not Processed"
    payable, confirmed = PayrollPaymentService(session)._payable_progress(run) if run is not None else (0, 0)
    required, generated, generated_employees = _payslip_progress(session, run)
    from trishul_api.modules.hr.payroll.register_ops import register_marked

    marked = register_marked(session, int(run.id)) if run is not None else False
    current = payroll_workflow_stage(
        attendance_processed=gate.processed,
        attendance_finalized=finalized,
        run_status=status,
        payable=payable,
        confirmed=confirmed,
        payslips_required=required,
        payslips_generated=generated,
        register_marked=marked,
    )
    detail = f"{generated} of {required} generated" if required and current >= 6 else None
    steps = []
    for number, label, icon, route in STEPS:
        state = "done" if number < current else "current" if number == current else "pending"
        steps.append(
            WorkflowStep(
                number=number,
                label=label,
                icon=icon,
                route=route,
                state=state,  # type: ignore[arg-type]
                status_label=_step_status(state),
                detail=detail if number == 6 else None,
            )
        )
    return PayrollWorkflow(
        period_month=period,
        period_start=start,
        period_end=end,
        run_status=status,
        current_step=current,
        payslip_required=required,
        payslip_generated=generated,
        generated_employee_ids=generated_employees,
        steps=steps,
    )


def generate_payslips(session: Session, actor_id: int, month: date, employee_ids: list[int]):
    """Record issued payslips. Amounts on the payslip are not changed."""
    from datetime import UTC, datetime

    from trishul_api.common.errors import ApiError
    from trishul_api.db.models import AuditLog, StatusHistory

    period = month.replace(day=1)
    run = session.scalar(
        select(PayrollRun).where(PayrollRun.period_month == period, PayrollRun.is_active == True).order_by(PayrollRun.id)  # noqa: E712
    )
    if run is None or str(run.status) not in {"Paid", "Locked"}:
        raise ApiError("Payslip generation opens after bank payment is reconciled.")
    required, _generated, _employees = _payslip_progress(session, run)
    if required == 0:
        raise ApiError("This payroll month has no payslip to generate.")
    wanted = set(employee_ids)
    now = datetime.now(UTC).replace(tzinfo=None)
    issued = 0
    for slip in _required_slips(session, run):
        if wanted and int(slip.employee_id) not in wanted:
            continue
        if _is_generated(session, int(slip.id)):
            continue
        session.add(
            StatusHistory(
                entity_type="hr.payslip",
                entity_id=int(slip.id),
                from_status=slip.approval_status,
                to_status="Generated",
                changed_by_user_id=actor_id,
                changed_at=now,
                remarks="Payslip generated after bank payment.",
            )
        )
        issued += 1
    if issued == 0:
        raise ApiError("The selected payslips are already generated.")
    session.add(
        AuditLog(
            entity_type="hr.payroll_run",
            entity_id=int(run.id),
            action="Update",
            old_values=None,
            new_values=str({"payment": "payslip", "issued": issued, "by": actor_id}).replace("'", '"')[:4000],
            changed_by_user_id=actor_id,
            changed_at=now,
            source="API",
            ip_address=None,
        )
    )
    session.commit()
    return load_workflow(session, period)


def _payslip_progress(session: Session, run: PayrollRun | None) -> tuple[int, int, list[int]]:
    if run is None or str(run.status) not in {"Paid", "Locked"}:
        return 0, 0, []
    slips = _required_slips(session, run)
    generated_employees = [int(slip.employee_id) for slip in slips if _is_generated(session, int(slip.id))]
    return len(slips), len(generated_employees), generated_employees


def _required_slips(session: Session, run: PayrollRun):
    from trishul_api.db.models import PayrollPayment, Payslip

    slips = list(
        session.scalars(select(Payslip).where(Payslip.payroll_run_id == run.id, Payslip.is_active == True))  # noqa: E712
    )
    paid_ids = {
        int(payslip_id)
        for payslip_id in session.scalars(
            select(PayrollPayment.payslip_id).where(
                PayrollPayment.payroll_run_id == run.id,
                PayrollPayment.status == "Success",
                PayrollPayment.is_active == True,  # noqa: E712
            )
        )
    }
    if paid_ids:
        return [slip for slip in slips if int(slip.id) in paid_ids]
    return slips


def _is_generated(session: Session, payslip_id: int) -> bool:
    from trishul_api.db.models import StatusHistory

    found = session.scalar(
        select(StatusHistory.id).where(
            StatusHistory.entity_type == "hr.payslip",
            StatusHistory.entity_id == payslip_id,
            StatusHistory.to_status == "Generated",
        )
    )
    return found is not None
