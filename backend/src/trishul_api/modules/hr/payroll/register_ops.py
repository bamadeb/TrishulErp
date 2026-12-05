"""Payroll register and closure. Rows come from the payslip, its payment and the TA/DA line."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trishul_api.db.models import AppUser, AuditLog, PayrollPayment, PayrollRun, PayslipLine, SalaryComponent, StatusHistory
from trishul_api.modules.hr.payroll.cycle import payroll_cycle
from trishul_api.modules.hr.payroll.payslip_doc import _name, _people, _run
from trishul_api.modules.hr.payroll.workflow_schemas import ClosureRecord, PayrollRegister, RegisterRow, RegisterSummary

_MARK = "RegisterReconciled"


def register_marked(session: Session, run_id: int) -> bool:
    found = session.scalar(
        select(StatusHistory.id).where(
            StatusHistory.entity_type == "hr.payroll_run",
            StatusHistory.entity_id == run_id,
            StatusHistory.to_status == _MARK,
        )
    )
    return found is not None


def load_register(session: Session, month: date) -> PayrollRegister:
    period = month.replace(day=1)
    start, end = payroll_cycle(period)
    run = _run(session, period)
    status = str(run.status) if run is not None else "Not Processed"
    rows = _rows(session, run) if run is not None and status in {"Paid", "Locked"} else []
    summary = _summary(rows, marked=register_marked(session, int(run.id)) if run is not None else False, locked=status == "Locked", bank_complete=status in {"Paid", "Locked"} and bool(rows))
    previous, history = _closures(session, period)
    return PayrollRegister(
        period_month=period,
        period_start=start,
        period_end=end,
        run_status=status,
        summary=summary,
        departments=sorted({row.department for row in rows if row.department}),
        rows=rows,
        previous=previous,
        history=history,
    )


def mark_register(session: Session, actor_id: int, month: date):
    from trishul_api.common.errors import ApiError
    from trishul_api.modules.hr.payroll.workflow_ops import load_workflow

    period = month.replace(day=1)
    run = _open_paid(session, period)
    view = load_register(session, period)
    if view.summary.payslips_pending or not view.summary.bank_complete:
        raise ApiError("Reconcile the register after every payable employee is paid and every payslip is generated.")
    if view.summary.difference != 0:
        raise ApiError("Approved payroll and the bank payment still differ.")
    if not register_marked(session, int(run.id)):
        _stamp(session, actor_id, int(run.id), str(run.status), _MARK, "Payroll register reconciled.")
        _audit(session, actor_id, int(run.id), "register")
        session.commit()
    return load_workflow(session, period)


def lock_payroll(session: Session, actor_id: int, month: date):
    from trishul_api.common.errors import ApiError
    from trishul_api.modules.hr.payroll.workflow_ops import load_workflow

    period = month.replace(day=1)
    run = _open_paid(session, period)
    if str(run.status) == "Locked":
        raise ApiError("This payroll month is already locked.")
    if not register_marked(session, int(run.id)):
        raise ApiError("Mark the payroll register reconciled before closing the month.")
    previous = str(run.status)
    run.status = "Locked"  # type: ignore[assignment]
    now = datetime.now(UTC).replace(tzinfo=None)
    run.updated_at = now
    run.updated_by_user_id = actor_id
    _stamp(session, actor_id, int(run.id), previous, "Locked", "Payroll closed and locked.")
    _audit(session, actor_id, int(run.id), "lock")
    session.commit()
    return load_workflow(session, period)


def _open_paid(session: Session, period: date) -> PayrollRun:
    from trishul_api.common.errors import ApiError

    run = _run(session, period)
    if run is None or str(run.status) not in {"Paid", "Locked"}:
        raise ApiError("The register opens after bank payment and payslip generation.")
    return run


def _rows(session: Session, run: PayrollRun) -> list[RegisterRow]:
    people = _people(session, run)
    slip_ids = [int(slip.id) for slip, *_rest in people]
    generated = _generated(session, slip_ids)
    payments = _payments(session, int(run.id))
    tada = _tada(session, slip_ids)
    rows: list[RegisterRow] = []
    for slip, employee, department, designation, _company in people:
        pay = payments.get(int(slip.id))
        amount = tada.get(int(slip.id), Decimal("0.00"))
        gross = Decimal(slip.gross or 0) - amount
        rows.append(
            RegisterRow(
                employee_id=int(employee.id),
                employee_code=employee.employee_code,
                employee_name=_name(employee),
                department=department,
                designation=designation,
                paid_days=Decimal(slip.paid_days or 0),
                lop_days=Decimal(slip.lop_days or 0),
                gross=gross,
                deductions=Decimal(slip.total_deductions or 0),
                tada=amount,
                net_pay=Decimal(slip.net_pay or 0),
                approval_status=slip.approval_status or "Ready",
                payment_status="Paid" if pay == "Success" else (pay or "Pending"),
                payslip_status="Generated" if int(slip.id) in generated else "Pending",
            )
        )
    rows.sort(key=lambda row: row.employee_code)
    return rows


def _summary(rows: list[RegisterRow], *, marked: bool, locked: bool, bank_complete: bool) -> RegisterSummary:
    approved = [row for row in rows if row.approval_status == "Approved"]
    paid = [row for row in rows if row.payment_status == "Paid"]
    approved_net = sum((row.net_pay for row in approved), Decimal("0.00"))
    bank_paid = sum((row.net_pay for row in paid), Decimal("0.00"))
    generated = sum(1 for row in paid if row.payslip_status == "Generated")
    exceptions = sum(1 for row in approved if row.payment_status != "Paid" or row.payslip_status != "Generated")
    return RegisterSummary(
        employees=len(rows),
        net_payable=sum((row.net_pay for row in rows), Decimal("0.00")),
        bank_paid=bank_paid,
        approved_net=approved_net,
        difference=approved_net - bank_paid,
        payslips_generated=generated,
        payslips_pending=len(paid) - generated,
        paid_days=sum((row.paid_days for row in rows), Decimal("0.00")),
        lop_days=sum((row.lop_days for row in rows), Decimal("0.00")),
        gross=sum((row.gross for row in rows), Decimal("0.00")),
        deductions=sum((row.deductions for row in rows), Decimal("0.00")),
        tada=sum((row.tada for row in rows), Decimal("0.00")),
        exceptions=exceptions,
        marked=marked,
        locked=locked,
        bank_complete=bank_complete and bool(rows),
    )


def _generated(session: Session, slip_ids: list[int]) -> set[int]:
    if not slip_ids:
        return set()
    found = session.scalars(
        select(StatusHistory.entity_id).where(
            StatusHistory.entity_type == "hr.payslip",
            StatusHistory.to_status == "Generated",
            StatusHistory.entity_id.in_(slip_ids),
        )
    )
    return {int(item) for item in found}


def _payments(session: Session, run_id: int) -> dict[int, str]:
    found = session.execute(
        select(PayrollPayment.payslip_id, PayrollPayment.status, PayrollPayment.id).where(
            PayrollPayment.payroll_run_id == run_id,
            PayrollPayment.is_active == True,  # noqa: E712
        )
    ).all()
    latest: dict[int, tuple[int, str]] = {}
    for payslip_id, status, payment_id in found:
        current = latest.get(int(payslip_id))
        if current is None or int(payment_id) > current[0]:
            latest[int(payslip_id)] = (int(payment_id), str(status))
    return {payslip_id: status for payslip_id, (_payment_id, status) in latest.items()}


def _tada(session: Session, slip_ids: list[int]) -> dict[int, Decimal]:
    if not slip_ids:
        return {}
    found = session.execute(
        select(PayslipLine.payslip_id, func.sum(PayslipLine.amount))
        .join(SalaryComponent, SalaryComponent.id == PayslipLine.salary_component_id)
        .where(SalaryComponent.code == "TADA", PayslipLine.is_active == True, PayslipLine.payslip_id.in_(slip_ids))  # noqa: E712
        .group_by(PayslipLine.payslip_id)
    ).all()
    return {int(payslip_id): Decimal(amount or 0) for payslip_id, amount in found}


def _closures(session: Session, period: date) -> tuple[ClosureRecord | None, list[ClosureRecord]]:
    runs = session.scalars(
        select(PayrollRun).where(PayrollRun.status == "Locked", PayrollRun.is_active == True).order_by(PayrollRun.period_month.desc())  # noqa: E712
    ).all()
    history = [_closure(session, run) for run in runs]
    previous = next((item for item in history if item.period_month < period), None)
    return previous, history


def _closure(session: Session, run: PayrollRun) -> ClosureRecord:
    start, end = payroll_cycle(run.period_month)
    stamp = session.scalar(
        select(StatusHistory)
        .where(StatusHistory.entity_type == "hr.payroll_run", StatusHistory.entity_id == int(run.id), StatusHistory.to_status == "Locked")
        .order_by(StatusHistory.id.desc())
    )
    user_id = stamp.changed_by_user_id if stamp is not None else run.updated_by_user_id
    name = session.scalar(select(AppUser.username).where(AppUser.id == user_id)) if user_id else None
    return ClosureRecord(
        period_month=run.period_month,
        period_start=start,
        period_end=end,
        locked_at=stamp.changed_at if stamp is not None else run.updated_at,
        locked_by=name,
    )


def _stamp(session: Session, actor_id: int, run_id: int, previous: str, status: str, remarks: str) -> None:
    session.add(
        StatusHistory(
            entity_type="hr.payroll_run",
            entity_id=run_id,
            from_status=previous,
            to_status=status,
            changed_by_user_id=actor_id,
            changed_at=datetime.now(UTC).replace(tzinfo=None),
            remarks=remarks,
        )
    )


def _audit(session: Session, actor_id: int, run_id: int, action: str) -> None:
    session.add(
        AuditLog(
            entity_type="hr.payroll_run",
            entity_id=run_id,
            action="Update",
            old_values=None,
            new_values=str({"payment": action, "by": actor_id}).replace("'", '"')[:4000],
            changed_by_user_id=actor_id,
            changed_at=datetime.now(UTC).replace(tzinfo=None),
            source="API",
            ip_address=None,
        )
    )
