"""Employee-level decisions on an existing payroll run.

The payslip remains the payroll record. Approval status is stored on that row and
each change is appended to the existing status history. Amounts are not recalculated.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import ApiError
from trishul_api.db.models import (
    AppUser,
    Attendance,
    AuditLog,
    Department,
    Designation,
    Employee,
    PayrollRun,
    Payslip,
    PayslipLine,
    SalaryComponent,
    SalaryStructure,
    StatusHistory,
)
from trishul_api.modules.hr.payroll.cycle import payroll_cycle, payroll_period_locked
from trishul_api.modules.hr.payroll.run_repository import PayrollRunRepository, _employee_name
from trishul_api.modules.hr.payroll.run_schemas import (
    PayrollApprovalDecision,
    PayrollApprovalDecisionIn,
    PayrollApprovalDetail,
    PayrollApprovalHistory,
    PayrollApprovalLine,
    PayrollApprovalPage,
    PayrollApprovalPrior,
    PayrollApprovalQuery,
    PayrollApprovalRow,
    PayrollApprovalSummary,
    PayrollStructureHistory,
)
from trishul_api.modules.hr.payroll.run_service import _workflow_stage

READY = "Ready"
HOLD = "On Hold"
APPROVED = "Approved"
REJECTED = "Rejected"
RETURNED = "Returned"
DRAFT = "Draft"
_LABELS = {
    READY: "Ready for Approval",
    HOLD: "On Hold",
    APPROVED: "Approved",
    REJECTED: "Rejected",
    RETURNED: "Returned for Correction",
    DRAFT: "Not processed",
}
_DECIDABLE = {"Processed", "Approved"}
_PAGE_SIZES = {25, 50, 100}


def approval_page(repo: PayrollRunRepository, month, query: PayrollApprovalQuery) -> PayrollApprovalPage:
    if query.page_size not in _PAGE_SIZES:
        raise ApiError("Page size must be 25, 50 or 100.")
    run = repo.month_run(month)
    start, end = payroll_cycle(month)
    if run is None:
        return _empty(month, start, end, "Not Processed")
    summary = _summary(repo._session, int(run.id), str(run.status))
    total, rows = _page(repo._session, run, query)
    departments, designations = _facets(repo._session, int(run.id))
    finalized = payroll_period_locked(repo._session, month)
    processed = str(run.status) in {"Processed", "Approved", "Paid", "Locked"}
    return PayrollApprovalPage(
        run_id=int(run.id),
        period_month=month,
        period_start=start,
        period_end=end,
        run_status=str(run.status),
        workflow_stage=_workflow_stage(
            attendance_processed=processed or finalized,
            attendance_finalized=finalized,
            run_status=str(run.status),
        ),
        can_decide=str(run.status) in _DECIDABLE,
        summary=summary,
        departments=departments,
        designations=designations,
        total=total,
        page=query.page,
        page_size=query.page_size,
        items=rows,
    )


def approval_detail(
    repo: PayrollRunRepository,
    month,
    employee_id: int,
    query: PayrollApprovalQuery,
) -> PayrollApprovalDetail:
    run = repo.month_run(month)
    if run is None:
        raise ApiError("No payroll run exists for this month.")
    row = _one(repo._session, run, employee_id)
    if row is None:
        raise ApiError("This employee is not in the selected payroll run.")
    start, end = payroll_cycle(month)
    present, absent, half_day, leave = _attendance(repo._session, employee_id, start, end)
    previous_id, next_id = _neighbors(repo._session, run, query, employee_id)
    return PayrollApprovalDetail(
        row=row,
        period_start=start,
        period_end=end,
        present=present,
        absent=absent,
        half_day=half_day,
        leave=leave,
        lines=_lines(repo._session, row.payslip_id),
        prior_payroll=_prior(repo._session, employee_id, int(run.id)),
        structures=_structures(repo._session, employee_id),
        decisions=_decisions(repo._session, row.payslip_id),
        previous_employee_id=previous_id,
        next_employee_id=next_id,
    )


def decide(
    repo: PayrollRunRepository,
    actor: CurrentUser,
    month,
    body: PayrollApprovalDecisionIn,
) -> PayrollApprovalDecision:
    run = repo.month_run(month)
    if run is None or str(run.status) not in _DECIDABLE:
        raise ApiError("Payroll can be approved after it is processed and before it is paid.")
    reason = body.reason.strip()
    if body.action in {"hold", "return", "reject"} and len(reason) < 10:
        raise ApiError("A reason of at least 10 characters is required.")
    session = repo._session
    locked = session.scalar(
        select(PayrollRun).where(PayrollRun.id == run.id).with_for_update()
    )
    if locked is None or str(locked.status) not in _DECIDABLE:
        raise ApiError("Payroll can be approved after it is processed and before it is paid.")
    slips = list(
        session.scalars(
            select(Payslip)
            .where(Payslip.payroll_run_id == locked.id, Payslip.is_active == True)  # noqa: E712
            .with_for_update()
        ).all()
    )
    chosen = {slip.employee_id for slip in slips} if body.all_ready else set(body.employee_ids)
    if not chosen:
        raise ApiError("Select at least one employee.")
    changed = skipped = 0
    now = datetime.now(UTC).replace(tzinfo=None)
    for slip in slips:
        if slip.employee_id not in chosen:
            continue
        current = slip.approval_status or READY
        nxt = _next_status(body.action, current)
        if nxt is None:
            skipped += 1
            continue
        session.add(
            StatusHistory(
                entity_type="hr.payslip",
                entity_id=int(slip.id),
                from_status=current,
                to_status=nxt,
                changed_by_user_id=actor.id,
                changed_at=now,
                remarks=reason[:500] or None,
            )
        )
        slip.approval_status = nxt
        slip.approval_note = reason[:500] or None
        slip.updated_at = now
        slip.updated_by_user_id = actor.id
        changed += 1
    if changed == 0:
        raise ApiError("None of the selected employees can take that approval action.")
    statuses = [slip.approval_status or READY for slip in slips]
    locked.status = "Approved" if statuses and all(status == APPROVED for status in statuses) else "Processed"  # type: ignore[assignment]
    session.add(
        AuditLog(
            entity_type="hr.payroll_run",
            entity_id=int(locked.id),
            action="Update",
            old_values=None,
            new_values=(
                f'{{"action":"{body.action}","changed":{changed},"skipped":{skipped},'
                f'"status":"{locked.status}","by":{actor.id}}}'
            ),
            changed_by_user_id=actor.id,
            changed_at=now,
            source="API",
            ip_address=None,
        )
    )
    session.commit()
    return PayrollApprovalDecision(
        run_id=int(locked.id),
        run_status=str(locked.status),
        changed=changed,
        skipped=skipped,
        message=f"{changed} employee payroll record(s) updated. {skipped} skipped. Payroll status is {locked.status}.",
    )


def _next_status(action: str, current: str) -> str | None:
    if action == "approve" and current == READY:
        return APPROVED
    if action == "hold" and current in {READY, RETURNED}:
        return HOLD
    if action == "release" and current == HOLD:
        return READY
    if action == "return" and current in {READY, APPROVED, HOLD}:
        return RETURNED
    if action == "reject" and current in {READY, HOLD, RETURNED}:
        return REJECTED
    return None


def _empty(month, start, end, status: str) -> PayrollApprovalPage:
    return PayrollApprovalPage(
        run_id=None,
        period_month=month,
        period_start=start,
        period_end=end,
        run_status=status,
        workflow_stage=1,
        can_decide=False,
        summary=PayrollApprovalSummary(
            total_employees=0,
            ready=0,
            on_hold=0,
            approved=0,
            rejected=0,
            returned=0,
            net_payable=Decimal("0.00"),
            ready_net=Decimal("0.00"),
        ),
        departments=[],
        designations=[],
        total=0,
        page=1,
        page_size=50,
        items=[],
    )


def _status_expr(run_status: str):
    if run_status in _DECIDABLE or run_status in {"Paid", "Locked"}:
        return func.coalesce(Payslip.approval_status, READY)
    return func.coalesce(Payslip.approval_status, DRAFT)


def _summary(session: Session, run_id: int, run_status: str) -> PayrollApprovalSummary:
    status = _status_expr(run_status)
    row = session.execute(
        select(
            func.count(Payslip.id),
            func.coalesce(func.sum(case((status == READY, 1), else_=0)), 0),
            func.coalesce(func.sum(case((status == HOLD, 1), else_=0)), 0),
            func.coalesce(func.sum(case((status == APPROVED, 1), else_=0)), 0),
            func.coalesce(func.sum(case((status == REJECTED, 1), else_=0)), 0),
            func.coalesce(func.sum(case((status == RETURNED, 1), else_=0)), 0),
            func.coalesce(func.sum(Payslip.net_pay), 0),
            func.coalesce(func.sum(case((status == READY, Payslip.net_pay), else_=0)), 0),
        ).where(Payslip.payroll_run_id == run_id, Payslip.is_active == True)  # noqa: E712
    ).one()
    return PayrollApprovalSummary(
        total_employees=int(row[0]),
        ready=int(row[1]),
        on_hold=int(row[2]),
        approved=int(row[3]),
        rejected=int(row[4]),
        returned=int(row[5]),
        net_payable=Decimal(row[6]),
        ready_net=Decimal(row[7]),
    )


def _tada():
    return (
        select(PayslipLine.payslip_id.label("payslip_id"), func.sum(PayslipLine.amount).label("amount"))
        .join(SalaryComponent, SalaryComponent.id == PayslipLine.salary_component_id)
        .where(SalaryComponent.code == "TADA", PayslipLine.is_active == True)  # noqa: E712
        .group_by(PayslipLine.payslip_id)
        .subquery()
    )


def _base(run: PayrollRun, query: PayrollApprovalQuery, tada):
    status = _status_expr(str(run.status))
    name = _employee_name()
    gross = Payslip.gross - func.coalesce(tada.c.amount, 0)
    stmt = (
        select(
            Payslip.id,
            Employee.id,
            Employee.employee_code,
            name,
            Department.name,
            Designation.name,
            Payslip.paid_days,
            Payslip.lop_days,
            gross,
            Payslip.total_deductions,
            func.coalesce(tada.c.amount, 0),
            Payslip.net_pay,
            status,
        )
        .join(Employee, Employee.id == Payslip.employee_id)
        .outerjoin(Department, Department.id == Employee.department_id)
        .outerjoin(Designation, Designation.id == Employee.designation_id)
        .outerjoin(tada, tada.c.payslip_id == Payslip.id)
        .where(Payslip.payroll_run_id == run.id, Payslip.is_active == True)  # noqa: E712
    )
    if query.search.strip():
        term = f"%{query.search.strip()}%"
        stmt = stmt.where(or_(Employee.employee_code.ilike(term), name.ilike(term)))
    if query.department:
        stmt = stmt.where(Department.name == query.department)
    if query.designation:
        stmt = stmt.where(Designation.name == query.designation)
    if query.status:
        wanted = READY if query.status == _LABELS[READY] else query.status
        stmt = stmt.where(status == wanted)
    return stmt, status, name, gross


def _order(query: PayrollApprovalQuery, status, name, gross, tada):
    columns = {
        "employeeCode": Employee.employee_code,
        "fullName": name,
        "department": Department.name,
        "designation": Designation.name,
        "paidDays": Payslip.paid_days,
        "lopDays": Payslip.lop_days,
        "gross": gross,
        "deductions": Payslip.total_deductions,
        "tada": func.coalesce(tada.c.amount, 0),
        "netPay": Payslip.net_pay,
        "status": status,
    }
    column = columns[query.sort]
    return column.desc() if query.direction == "desc" else column.asc()


def _page(session: Session, run: PayrollRun, query: PayrollApprovalQuery) -> tuple[int, list[PayrollApprovalRow]]:
    tada = _tada()
    stmt, status, name, gross = _base(run, query, tada)
    total = session.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    offset = (query.page - 1) * query.page_size
    rows = session.execute(
        stmt.order_by(_order(query, status, name, gross, tada), Payslip.id).offset(offset).limit(query.page_size)
    ).all()
    return int(total), [_row(item) for item in rows]


def _one(session: Session, run: PayrollRun, employee_id: int) -> PayrollApprovalRow | None:
    query = PayrollApprovalQuery(page=1, page_size=50)
    tada = _tada()
    stmt, _status, _name, _gross = _base(run, query, tada)
    found = session.execute(stmt.where(Employee.id == employee_id)).first()
    return _row(found) if found else None


def _row(item) -> PayrollApprovalRow:
    status = str(item[12])
    return PayrollApprovalRow(
        payslip_id=int(item[0]),
        employee_id=int(item[1]),
        employee_code=item[2],
        full_name=item[3],
        department=item[4],
        designation=item[5],
        paid_days=item[6],
        lop_days=item[7],
        gross=item[8],
        deductions=item[9],
        tada=item[10],
        net_pay=item[11],
        status=status,
        status_label=_LABELS.get(status, status),
    )


def _facets(session: Session, run_id: int) -> tuple[list[str], list[str]]:
    departments = session.scalars(
        select(Department.name)
        .join(Employee, Employee.department_id == Department.id)
        .join(Payslip, Payslip.employee_id == Employee.id)
        .where(Payslip.payroll_run_id == run_id, Payslip.is_active == True, Department.name.is_not(None))  # noqa: E712
        .distinct()
        .order_by(Department.name)
    ).all()
    designations = session.scalars(
        select(Designation.name)
        .join(Employee, Employee.designation_id == Designation.id)
        .join(Payslip, Payslip.employee_id == Employee.id)
        .where(Payslip.payroll_run_id == run_id, Payslip.is_active == True, Designation.name.is_not(None))  # noqa: E712
        .distinct()
        .order_by(Designation.name)
    ).all()
    return list(departments), list(designations)


def _lines(session: Session, payslip_id: int) -> list[PayrollApprovalLine]:
    rows = session.execute(
        select(SalaryComponent.code, SalaryComponent.name, PayslipLine.amount, SalaryComponent.component_type)
        .join(SalaryComponent, SalaryComponent.id == PayslipLine.salary_component_id)
        .where(PayslipLine.payslip_id == payslip_id, PayslipLine.is_active == True)  # noqa: E712
        .order_by(SalaryComponent.display_order, SalaryComponent.code)
    ).all()
    return [
        PayrollApprovalLine(code=code, name=name, amount=amount, component_type=component_type)
        for code, name, amount, component_type in rows
    ]


def _attendance(session: Session, employee_id: int, start, end) -> tuple[int, int, int, int]:
    rows = session.execute(
        select(Attendance.status, func.count())
        .where(
            Attendance.employee_id == employee_id,
            Attendance.attendance_date >= start,
            Attendance.attendance_date <= end,
            Attendance.is_active == True,  # noqa: E712
        )
        .group_by(Attendance.status)
    ).all()
    counts = {status: int(count) for status, count in rows}
    return counts.get("Present", 0), counts.get("Absent", 0), counts.get("Half day", 0), counts.get("Leave", 0)


def _prior(session: Session, employee_id: int, run_id: int) -> list[PayrollApprovalPrior]:
    rows = session.execute(
        select(PayrollRun.period_month, PayrollRun.status, Payslip.net_pay, func.coalesce(Payslip.approval_status, READY))
        .join(PayrollRun, PayrollRun.id == Payslip.payroll_run_id)
        .where(Payslip.employee_id == employee_id, Payslip.payroll_run_id != run_id, Payslip.is_active == True)  # noqa: E712
        .order_by(PayrollRun.period_month.desc())
        .limit(12)
    ).all()
    return [
        PayrollApprovalPrior(period_month=period, run_status=status, net_pay=net, approval_status=approval)
        for period, status, net, approval in rows
    ]


def _structures(session: Session, employee_id: int) -> list[PayrollStructureHistory]:
    rows = session.execute(
        select(
            SalaryStructure.effective_from,
            SalaryStructure.effective_to,
            SalaryStructure.approval_status,
            SalaryStructure.monthly_gross,
        )
        .where(SalaryStructure.employee_id == employee_id, SalaryStructure.is_active == True)  # noqa: E712
        .order_by(SalaryStructure.effective_from.desc())
        .limit(12)
    ).all()
    return [
        PayrollStructureHistory(
            effective_from=start,
            effective_to=end,
            approval_status=status,
            monthly_gross=gross,
        )
        for start, end, status, gross in rows
    ]


def _decisions(session: Session, payslip_id: int) -> list[PayrollApprovalHistory]:
    rows = session.execute(
        select(
            StatusHistory.changed_at,
            StatusHistory.from_status,
            StatusHistory.to_status,
            StatusHistory.remarks,
            AppUser.username,
        )
        .outerjoin(AppUser, AppUser.id == StatusHistory.changed_by_user_id)
        .where(StatusHistory.entity_type == "hr.payslip", StatusHistory.entity_id == payslip_id)
        .order_by(StatusHistory.changed_at.desc(), StatusHistory.id.desc())
        .limit(20)
    ).all()
    return [
        PayrollApprovalHistory(
            changed_at=changed_at,
            from_status=previous,
            to_status=current,
            remarks=remarks,
            changed_by=username or "User",
        )
        for changed_at, previous, current, remarks, username in rows
    ]


def _neighbors(session: Session, run: PayrollRun, query: PayrollApprovalQuery, employee_id: int) -> tuple[int | None, int | None]:
    tada = _tada()
    stmt, status, name, gross = _base(run, query, tada)
    ids = list(
        session.scalars(
            stmt.with_only_columns(Employee.id).order_by(_order(query, status, name, gross, tada), Payslip.id)
        ).all()
    )
    if employee_id not in ids:
        return None, None
    index = ids.index(employee_id)
    previous = ids[index - 1] if index > 0 else None
    nxt = ids[index + 1] if index + 1 < len(ids) else None
    return previous, nxt
