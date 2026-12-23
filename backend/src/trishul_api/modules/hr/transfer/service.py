"""Employee transfers. Completion updates the existing employee master and writes employment history."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from html import escape

from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session, aliased

from trishul_api.auth.users import CurrentUser
from trishul_api.common.errors import AlreadyExists, ApiError, Forbidden, NotFound
from trishul_api.db.models import (
    AppUser,
    Branch,
    Company,
    Department,
    Designation,
    Employee,
    EmploymentHistory,
    Notification,
    Permission,
    ReportingAssignment,
    RolePermission,
    UserRole,
)
from trishul_api.db.models.employee_transfer import EmployeeTransfer, EmployeeTransferApproval
from trishul_api.modules.hr.transfer.order import transfer_order_pdf
from trishul_api.modules.hr.transfer.schemas import (
    TransferApprovalItem,
    TransferChoice,
    TransferDashboard,
    TransferDecision,
    TransferDetail,
    TransferEmployee,
    TransferLookups,
    TransferPage,
    TransferQuery,
    TransferReport,
    TransferRow,
    TransferWrite,
)

OPEN_STATUSES = ("Draft", "Pending", "Approved")
TYPES = ("Inter-Department", "Inter-Location", "Inter-Plant", "Inter-Company")


def _full_name(employee: Employee | None) -> str:
    if employee is None:
        return ""
    return " ".join(part for part in (employee.first_name, employee.last_name) if part)


def _company_name(company: Company | None) -> str | None:
    if company is None:
        return None
    return company.trade_name or company.legal_name


def _fy_bounds(financial_year: str | None) -> tuple[date, date, str]:
    today = date.today()
    start_year = today.year if today.month >= 4 else today.year - 1
    if financial_year:
        digits = "".join(ch for ch in financial_year if ch.isdigit() or ch == "-")
        try:
            start_year = int(digits.split("-")[0][:4])
        except (TypeError, ValueError, IndexError):
            pass
    label = f"FY {start_year}-{str(start_year + 1)[-2:]}"
    return date(start_year, 4, 1), date(start_year + 1, 3, 31), label


def _financial_years() -> list[str]:
    start_year = date.today().year if date.today().month >= 4 else date.today().year - 1
    return [f"FY {year}-{str(year + 1)[-2:]}" for year in range(start_year, start_year - 3, -1)]


def _display(row: EmployeeTransfer) -> str:
    if row.status == "Draft":
        return "Draft"
    if row.status == "Rejected":
        return "Rejected"
    if row.status == "Completed":
        return "Completed"
    if row.stage == "HodApproval":
        return "Pending HOD"
    if row.stage == "HrApproval":
        return "HR Verification"
    if row.stage == "Scheduled" or row.status == "Approved":
        return "Scheduled"
    return "Approved"


def _can_view_all(user: CurrentUser) -> bool:
    return user.can("hr.transfer.manage", "hr.transfer.approve", "core.employee.manage")


def _require_view(user: CurrentUser) -> None:
    if not user.can("hr.transfer.view", "hr.transfer.manage", "hr.transfer.approve", "core.employee.manage"):
        raise Forbidden("You cannot view employee transfers.")


def _require_manage(user: CurrentUser) -> None:
    if not user.can("hr.transfer.manage", "core.employee.manage"):
        raise Forbidden("You cannot initiate employee transfers.")


def _employee(db: Session, employee_id: int) -> Employee:
    row = db.get(Employee, employee_id)
    if row is None or not row.is_active:
        raise NotFound("Employee not found.")
    return row


def _name(db: Session, employee_id: int | None) -> str | None:
    if employee_id is None:
        return None
    return _full_name(db.get(Employee, employee_id)) or None


def _label(db: Session, model, row_id: int | None) -> str | None:
    if row_id is None:
        return None
    row = db.get(model, row_id)
    if row is None:
        return None
    if model is Company:
        return _company_name(row)
    return getattr(row, "name", None)


def _next_no(db: Session, prefix: str) -> str:
    year = date.today().year
    column = EmployeeTransfer.transfer_no if prefix == "TRF" else EmployeeTransfer.order_no
    latest = db.scalar(select(column).where(column.like(f"{prefix}/{year}/%")).order_by(column.desc()))
    serial = 1
    if latest:
        try:
            serial = int(str(latest).rsplit("/", 1)[-1]) + 1
        except ValueError:
            serial = 1
    return f"{prefix}/{year}/{serial:04d}"


def _hod_id(db: Session, department_id: int | None) -> int | None:
    if department_id is None:
        return None
    department = db.get(Department, department_id)
    return department.head_employee_id if department else None


def _open_for(db: Session, employee_id: int, exclude_id: int | None = None) -> EmployeeTransfer | None:
    query = select(EmployeeTransfer).where(
        EmployeeTransfer.employee_id == employee_id,
        EmployeeTransfer.status.in_(OPEN_STATUSES),
    )
    if exclude_id is not None:
        query = query.where(EmployeeTransfer.id != exclude_id)
    return db.scalar(query.order_by(EmployeeTransfer.id.desc()))


def _notify(db: Session, employee_id: int | None, title: str, message: str, transfer_id: int) -> None:
    if employee_id is None:
        return
    user_id = db.scalar(select(AppUser.id).where(AppUser.employee_id == employee_id, AppUser.is_active == True))  # noqa: E712
    if user_id is None:
        return
    db.add(
        Notification(
            channel="Push",
            recipient_user_id=int(user_id),
            entity_type="hr.employee_transfer",
            entity_id=transfer_id,
            payload=json.dumps({"title": title, "message": message[:900]}, separators=(",", ":")),
            status="Queued",
        )
    )


def _notify_hr(db: Session, row: EmployeeTransfer) -> None:
    user_ids = db.scalars(
        select(UserRole.app_user_id)
        .join(RolePermission, RolePermission.role_id == UserRole.role_id)
        .join(Permission, Permission.id == RolePermission.permission_id)
        .where(Permission.code.in_(("hr.transfer.approve", "core.employee.manage")))
    ).all()
    for user_id in set(user_ids):
        db.add(
            Notification(
                channel="Push",
                recipient_user_id=int(user_id),
                entity_type="hr.employee_transfer",
                entity_id=row.id,
                payload=json.dumps(
                    {"title": "Transfer HR approval", "message": f"{row.transfer_no} is waiting for HR verification."},
                    separators=(",", ":"),
                ),
                status="Queued",
            )
        )


def _validate_write(db: Session, body: TransferWrite, employee: Employee) -> None:
    if employee.status != "Active":
        raise ApiError("Only an active employee can be transferred.")
    if body.to_department_id is None and body.to_branch_id is None and body.to_company_id is None:
        raise ApiError("Choose the new department, location, or company.")
    if body.to_manager_id == employee.id:
        raise ApiError("An employee cannot report to themselves.")
    if body.transfer_type == "Inter-Department" and (body.to_department_id is None or body.to_department_id == employee.department_id):
        raise ApiError("Choose a different department.")
    if body.transfer_type in ("Inter-Location", "Inter-Plant") and (body.to_branch_id is None or body.to_branch_id == employee.branch_id):
        raise ApiError("Choose a different location.")
    if body.transfer_type == "Inter-Company" and (body.to_company_id is None or body.to_company_id == employee.company_id):
        raise ApiError("Choose a different company.")
    if body.to_branch_id and db.get(Branch, body.to_branch_id) is None:
        raise NotFound("Location not found.")
    if body.to_department_id and db.get(Department, body.to_department_id) is None:
        raise NotFound("Department not found.")
    if body.to_designation_id and db.get(Designation, body.to_designation_id) is None:
        raise NotFound("Designation not found.")
    if body.to_company_id and db.get(Company, body.to_company_id) is None:
        raise NotFound("Company not found.")
    if body.to_manager_id:
        manager = _employee(db, body.to_manager_id)
        if manager.status != "Active":
            raise ApiError("The new reporting manager must be active.")


def _apply_write(db: Session, row: EmployeeTransfer, body: TransferWrite, employee: Employee, user: CurrentUser) -> None:
    row.employee_id = employee.id
    row.transfer_type = body.transfer_type
    row.from_company_id = employee.company_id
    row.from_branch_id = employee.branch_id
    row.from_department_id = employee.department_id
    row.from_designation_id = employee.designation_id
    row.from_manager_id = employee.reporting_manager_id
    row.to_company_id = body.to_company_id or employee.company_id
    row.to_branch_id = body.to_branch_id or employee.branch_id
    row.to_department_id = body.to_department_id or employee.department_id
    row.to_designation_id = body.to_designation_id or employee.designation_id
    row.to_manager_id = body.to_manager_id if body.to_manager_id is not None else employee.reporting_manager_id
    row.effective_date = body.effective_date
    row.reason = body.reason
    row.remarks = body.remarks
    row.initiated_by_user_id = user.id
    row.hod_employee_id = _hod_id(db, employee.department_id)
    row.updated_at = datetime.now(UTC).replace(tzinfo=None)
    row.updated_by_user_id = user.id


def _ensure_step(db: Session, row: EmployeeTransfer, stage: str, role: str, approver_id: int | None) -> None:
    existing = db.scalar(
        select(EmployeeTransferApproval).where(
            EmployeeTransferApproval.transfer_id == row.id,
            EmployeeTransferApproval.stage == stage,
        )
    )
    if existing is None:
        db.add(
            EmployeeTransferApproval(
                transfer_id=row.id,
                stage=stage,
                approver_employee_id=approver_id,
                approver_role=role,
                status="Pending",
            )
        )
        return
    existing.status = "Pending"
    existing.approver_employee_id = approver_id
    existing.decided_at = None
    existing.remarks = None


def _submit(db: Session, row: EmployeeTransfer, user: CurrentUser) -> None:
    row.status = "Pending"
    row.requested_at = datetime.now(UTC).replace(tzinfo=None)
    hod_id = row.hod_employee_id
    if hod_id and hod_id != row.employee_id and hod_id != user.employee_id:
        row.stage = "HodApproval"
        _ensure_step(db, row, "HodApproval", "HOD", hod_id)
        _notify(db, hod_id, "Transfer approval", f"{row.transfer_no} is waiting for your approval.", row.id)
    else:
        row.stage = "HrApproval"
        _ensure_step(db, row, "HrApproval", "HR", None)
        _notify_hr(db, row)


def _can_decide(user: CurrentUser, row: EmployeeTransfer) -> bool:
    if row.status != "Pending":
        return False
    if row.stage == "HodApproval":
        return user.employee_id == row.hod_employee_id or user.can("core.employee.manage")
    if row.stage == "HrApproval":
        return user.can("hr.transfer.approve", "core.employee.manage")
    return False


def _complete(db: Session, row: EmployeeTransfer, user: CurrentUser) -> None:
    employee = _employee(db, row.employee_id)
    if employee.status != "Active":
        raise ApiError("The employee is no longer active.")
    if row.to_company_id:
        employee.company_id = row.to_company_id
    if row.to_branch_id:
        employee.branch_id = row.to_branch_id
    if row.to_department_id:
        employee.department_id = row.to_department_id
    if row.to_designation_id:
        employee.designation_id = row.to_designation_id
    if row.to_manager_id != employee.reporting_manager_id:
        previous = db.scalars(
            select(ReportingAssignment).where(
                ReportingAssignment.employee_id == employee.id,
                ReportingAssignment.effective_to.is_(None),
            )
        ).all()
        for assignment in previous:
            assignment.effective_to = row.effective_date
        employee.reporting_manager_id = row.to_manager_id
        db.add(
            ReportingAssignment(
                employee_id=employee.id,
                previous_manager_id=row.from_manager_id,
                manager_id=row.to_manager_id,
                effective_from=row.effective_date,
                remarks=row.reason or "Employee transfer",
                created_by_user_id=user.id,
            )
        )
    db.add(
        EmploymentHistory(
            employee_id=employee.id,
            event_type="Transferred",
            effective_date=row.effective_date,
            from_branch_id=row.from_branch_id,
            to_branch_id=row.to_branch_id,
            from_designation_id=row.from_designation_id,
            to_designation_id=row.to_designation_id,
            remarks=row.reason or row.transfer_no,
            created_by_user_id=user.id,
        )
    )
    now = datetime.now(UTC).replace(tzinfo=None)
    row.status = "Completed"
    row.stage = "Completed"
    row.completed_at = now
    row.order_no = row.order_no or _next_no(db, "TRF-ORD")
    row.decided_by_user_id = user.id
    row.decided_at = now
    _notify(db, employee.id, "Transfer completed", f"Your transfer {row.transfer_no} is complete.", row.id)


def apply_due_transfers(db: Session, user: CurrentUser) -> None:
    due = db.scalars(
        select(EmployeeTransfer).where(
            EmployeeTransfer.status == "Approved",
            EmployeeTransfer.stage == "Scheduled",
            EmployeeTransfer.effective_date <= date.today(),
        )
    ).all()
    for row in due:
        _complete(db, row, user)
    if due:
        db.commit()


def _base_query(user: CurrentUser) -> Select:
    query = select(EmployeeTransfer)
    if not _can_view_all(user):
        if user.employee_id is None:
            return query.where(EmployeeTransfer.id == -1)
        query = query.where(
            or_(
                EmployeeTransfer.employee_id == user.employee_id,
                EmployeeTransfer.hod_employee_id == user.employee_id,
            )
        )
    return query


def _filtered(user: CurrentUser, query_in: TransferQuery) -> Select:
    query = _base_query(user)
    employee = aliased(Employee)
    query = query.join(employee, employee.id == EmployeeTransfer.employee_id)
    if query_in.search:
        term = f"%{query_in.search.strip()}%"
        query = query.where(
            or_(
                employee.first_name.like(term),
                employee.last_name.like(term),
                employee.employee_code.like(term),
                EmployeeTransfer.transfer_no.like(term),
            )
        )
    if query_in.transfer_type:
        query = query.where(EmployeeTransfer.transfer_type == query_in.transfer_type)
    if query_in.department_id:
        query = query.where(
            or_(
                EmployeeTransfer.from_department_id == query_in.department_id,
                EmployeeTransfer.to_department_id == query_in.department_id,
            )
        )
    if query_in.branch_id:
        query = query.where(
            or_(EmployeeTransfer.from_branch_id == query_in.branch_id, EmployeeTransfer.to_branch_id == query_in.branch_id)
        )
    if query_in.from_date:
        query = query.where(EmployeeTransfer.effective_date >= query_in.from_date)
    if query_in.to_date:
        query = query.where(EmployeeTransfer.effective_date <= query_in.to_date)
    if query_in.financial_year:
        start, end, _ = _fy_bounds(query_in.financial_year)
        query = query.where(EmployeeTransfer.requested_at >= datetime.combine(start, datetime.min.time()))
        query = query.where(EmployeeTransfer.requested_at <= datetime.combine(end, datetime.max.time()))
    if query_in.pending_only:
        query = query.where(EmployeeTransfer.status == "Pending")
    if query_in.history_only:
        query = query.where(EmployeeTransfer.status.in_(("Completed", "Rejected")))
    if query_in.status:
        status = query_in.status
        if status == "Pending":
            query = query.where(EmployeeTransfer.status == "Pending")
        elif status == "Pending HOD":
            query = query.where(EmployeeTransfer.stage == "HodApproval", EmployeeTransfer.status == "Pending")
        elif status in ("HR Verification", "HR Approval"):
            query = query.where(EmployeeTransfer.stage == "HrApproval", EmployeeTransfer.status == "Pending")
        elif status == "Scheduled":
            query = query.where(EmployeeTransfer.stage == "Scheduled")
        elif status in ("Draft", "Rejected", "Completed", "Approved"):
            query = query.where(EmployeeTransfer.status == status)
    return query


def _row(db: Session, user: CurrentUser, row: EmployeeTransfer) -> TransferRow:
    employee = db.get(Employee, row.employee_id)
    return TransferRow(
        id=row.id,
        transfer_no=row.transfer_no,
        employee_id=row.employee_id,
        employee_code=employee.employee_code if employee else "",
        employee_name=_full_name(employee),
        transfer_type=row.transfer_type,  # type: ignore[arg-type]
        from_department=_label(db, Department, row.from_department_id),
        to_department=_label(db, Department, row.to_department_id),
        from_branch=_label(db, Branch, row.from_branch_id),
        to_branch=_label(db, Branch, row.to_branch_id),
        from_designation=_label(db, Designation, row.from_designation_id),
        to_designation=_label(db, Designation, row.to_designation_id),
        effective_date=row.effective_date,
        status=row.status,  # type: ignore[arg-type]
        stage=row.stage,  # type: ignore[arg-type]
        display_status=_display(row),  # type: ignore[arg-type]
        requested_at=row.requested_at,
        order_no=row.order_no,
        can_decide=_can_decide(user, row),
    )


def list_transfers(db: Session, user: CurrentUser, query_in: TransferQuery) -> TransferPage:
    _require_view(user)
    apply_due_transfers(db, user)
    filtered = _filtered(user, query_in)
    total = db.scalar(select(func.count()).select_from(filtered.subquery())) or 0
    sort = query_in.sort or "-requestedAt"
    descending = sort.startswith("-")
    field = sort[1:] if descending else sort
    column = {
        "requestedAt": EmployeeTransfer.requested_at,
        "effectiveDate": EmployeeTransfer.effective_date,
        "transferNo": EmployeeTransfer.transfer_no,
        "status": EmployeeTransfer.status,
    }.get(field, EmployeeTransfer.requested_at)
    rows = db.scalars(
        filtered.order_by(column.desc() if descending else column.asc())
        .offset((query_in.page - 1) * query_in.page_size)
        .limit(query_in.page_size)
    ).all()
    count_query = TransferQuery(page=1, page_size=1, financial_year=query_in.financial_year)
    all_rows = db.scalars(_filtered(user, count_query)).all()
    counts = {
        "all": len(all_rows),
        "pending": sum(1 for item in all_rows if _display(item) in ("Pending HOD", "HR Verification")),
        "approved": sum(1 for item in all_rows if item.status in ("Approved", "Completed")),
        "rejected": sum(1 for item in all_rows if item.status == "Rejected"),
        "scheduled": sum(1 for item in all_rows if item.stage == "Scheduled"),
        "draft": sum(1 for item in all_rows if item.status == "Draft"),
    }
    return TransferPage(
        items=[_row(db, user, row) for row in rows],
        total=total,
        page=query_in.page,
        page_size=query_in.page_size,
        counts=counts,
    )


def _employee_card(db: Session, employee: Employee) -> TransferEmployee:
    return TransferEmployee(
        id=employee.id,
        employee_code=employee.employee_code,
        full_name=_full_name(employee),
        company_id=employee.company_id,
        company=_label(db, Company, employee.company_id),
        branch_id=employee.branch_id,
        branch=_label(db, Branch, employee.branch_id),
        department_id=employee.department_id,
        department=_label(db, Department, employee.department_id),
        designation_id=employee.designation_id,
        designation=_label(db, Designation, employee.designation_id),
        reporting_manager_id=employee.reporting_manager_id,
        reporting_manager=_name(db, employee.reporting_manager_id),
        date_of_joining=employee.date_of_joining,
        status=employee.status,
    )


def get_transfer(db: Session, user: CurrentUser, transfer_id: int) -> TransferDetail:
    _require_view(user)
    apply_due_transfers(db, user)
    row = db.get(EmployeeTransfer, transfer_id)
    if row is None:
        raise NotFound("Transfer not found.")
    if not _can_view_all(user) and user.employee_id not in (row.employee_id, row.hod_employee_id):
        raise NotFound("Transfer not found.")
    employee = _employee(db, row.employee_id)
    approvals = db.scalars(
        select(EmployeeTransferApproval)
        .where(EmployeeTransferApproval.transfer_id == row.id)
        .order_by(EmployeeTransferApproval.id)
    ).all()
    initiator = db.get(AppUser, row.initiated_by_user_id) if row.initiated_by_user_id else None
    base = _row(db, user, row)
    return TransferDetail(
        **base.model_dump(),
        from_company_id=row.from_company_id,
        to_company_id=row.to_company_id,
        from_company=_label(db, Company, row.from_company_id),
        to_company=_label(db, Company, row.to_company_id),
        from_branch_id=row.from_branch_id,
        to_branch_id=row.to_branch_id,
        from_department_id=row.from_department_id,
        to_department_id=row.to_department_id,
        from_designation_id=row.from_designation_id,
        to_designation_id=row.to_designation_id,
        from_manager_id=row.from_manager_id,
        to_manager_id=row.to_manager_id,
        from_manager=_name(db, row.from_manager_id),
        to_manager=_name(db, row.to_manager_id),
        reason=row.reason,
        remarks=row.remarks,
        decision_remarks=row.decision_remarks,
        initiated_by=initiator.username if initiator else None,
        hod_name=_name(db, row.hod_employee_id),
        completed_at=row.completed_at,
        employee=_employee_card(db, employee),
        approval_history=[
            TransferApprovalItem(
                stage=item.stage,  # type: ignore[arg-type]
                approver_employee_id=item.approver_employee_id,
                approver_name=_name(db, item.approver_employee_id),
                approver_role=item.approver_role,  # type: ignore[arg-type]
                status=item.status,
                decided_at=item.decided_at,
                remarks=item.remarks,
            )
            for item in approvals
        ],
    )


def create_transfer(db: Session, user: CurrentUser, body: TransferWrite) -> TransferDetail:
    _require_manage(user)
    employee = _employee(db, body.employee_id)
    if _open_for(db, employee.id):
        raise AlreadyExists("This employee already has an open transfer.")
    _validate_write(db, body, employee)
    row = EmployeeTransfer(
        transfer_no=_next_no(db, "TRF"),
        employee_id=employee.id,
        transfer_type=body.transfer_type,
        effective_date=body.effective_date,
        status="Draft",
        stage="Draft",
        initiated_by_user_id=user.id,
        requested_at=datetime.now(UTC).replace(tzinfo=None),
        created_by_user_id=user.id,
    )
    _apply_write(db, row, body, employee, user)
    db.add(row)
    db.flush()
    if body.submit:
        _submit(db, row, user)
    db.commit()
    return get_transfer(db, user, row.id)


def update_transfer(db: Session, user: CurrentUser, transfer_id: int, body: TransferWrite) -> TransferDetail:
    _require_manage(user)
    row = db.get(EmployeeTransfer, transfer_id)
    if row is None:
        raise NotFound("Transfer not found.")
    if row.status not in ("Draft", "Rejected"):
        raise ApiError("Only a draft or a request sent back can be edited.")
    employee = _employee(db, body.employee_id)
    if _open_for(db, employee.id, exclude_id=row.id):
        raise AlreadyExists("This employee already has an open transfer.")
    _validate_write(db, body, employee)
    _apply_write(db, row, body, employee, user)
    row.status = "Draft"
    row.stage = "Draft"
    if body.submit:
        _submit(db, row, user)
    db.commit()
    return get_transfer(db, user, row.id)


def _decide(db: Session, user: CurrentUser, transfer_id: int, action: str, body: TransferDecision) -> TransferDetail:
    _require_view(user)
    row = db.get(EmployeeTransfer, transfer_id)
    if row is None:
        raise NotFound("Transfer not found.")
    if not _can_decide(user, row):
        raise Forbidden("This transfer is not waiting for your decision.")
    now = datetime.now(UTC).replace(tzinfo=None)
    step = db.scalar(
        select(EmployeeTransferApproval).where(
            EmployeeTransferApproval.transfer_id == row.id,
            EmployeeTransferApproval.stage == row.stage,
            EmployeeTransferApproval.status == "Pending",
        )
    )
    if step is None:
        raise ApiError("The approval step is missing.")
    if action in ("reject", "send-back") and not (body.remarks or "").strip():
        raise ApiError("Enter remarks.")
    step.remarks = body.remarks
    step.decided_at = now
    step.approver_employee_id = user.employee_id or step.approver_employee_id
    step.approver_user_id = user.id
    step.decided_by_user_id = user.id
    row.decision_remarks = body.remarks
    row.decided_by_user_id = user.id
    row.decided_at = now
    if action == "approve":
        step.status = "Approved"
        if row.stage == "HodApproval":
            row.stage = "HrApproval"
            _ensure_step(db, row, "HrApproval", "HR", None)
            _notify_hr(db, row)
        elif row.effective_date > date.today():
            row.status = "Approved"
            row.stage = "Scheduled"
            row.order_no = row.order_no or _next_no(db, "TRF-ORD")
            _notify(
                db,
                row.employee_id,
                "Transfer scheduled",
                f"{row.transfer_no} is scheduled for {row.effective_date:%d-%b-%Y}.",
                row.id,
            )
        else:
            _complete(db, row, user)
    elif action == "reject":
        step.status = "Rejected"
        row.status = "Rejected"
        _notify(db, row.employee_id, "Transfer rejected", f"{row.transfer_no} was rejected.", row.id)
    else:
        step.status = "Sent Back"
        row.status = "Draft"
        row.stage = "Draft"
        _notify(db, row.employee_id, "Transfer sent back", f"{row.transfer_no} was sent back for correction.", row.id)
    db.commit()
    return get_transfer(db, user, row.id)


def approve_transfer(db: Session, user: CurrentUser, transfer_id: int, body: TransferDecision) -> TransferDetail:
    return _decide(db, user, transfer_id, "approve", body)


def reject_transfer(db: Session, user: CurrentUser, transfer_id: int, body: TransferDecision) -> TransferDetail:
    return _decide(db, user, transfer_id, "reject", body)


def send_back_transfer(db: Session, user: CurrentUser, transfer_id: int, body: TransferDecision) -> TransferDetail:
    return _decide(db, user, transfer_id, "send-back", body)


def dashboard(db: Session, user: CurrentUser, financial_year: str | None) -> TransferDashboard:
    _require_view(user)
    apply_due_transfers(db, user)
    start, end, label = _fy_bounds(financial_year)
    rows = db.scalars(
        _base_query(user).where(
            EmployeeTransfer.requested_at >= datetime.combine(start, datetime.min.time()),
            EmployeeTransfer.requested_at <= datetime.combine(end, datetime.max.time()),
        )
    ).all()
    month_start = date.today().replace(day=1)
    trend = []
    for month in range(4, 16):
        year = start.year if month <= 12 else start.year + 1
        month_no = month if month <= 12 else month - 12
        month_rows = [row for row in rows if row.requested_at.year == year and row.requested_at.month == month_no]
        trend.append(
            {
                "month": date(year, month_no, 1).strftime("%b"),
                "requests": len(month_rows),
                "approved": sum(1 for row in month_rows if row.status in ("Approved", "Completed")),
            }
        )
    by_type = [{"name": transfer_type, "count": sum(1 for row in rows if row.transfer_type == transfer_type)} for transfer_type in TYPES]
    return TransferDashboard(
        financial_year=label,
        financial_years=_financial_years(),
        total=len(rows),
        pending=sum(1 for row in rows if row.status == "Pending"),
        approved=sum(1 for row in rows if row.status in ("Approved", "Completed")),
        rejected=sum(1 for row in rows if row.status == "Rejected"),
        scheduled=sum(1 for row in rows if row.stage == "Scheduled"),
        completed_this_month=sum(
            1 for row in rows if row.status == "Completed" and row.completed_at and row.completed_at.date() >= month_start
        ),
        trend=trend,
        by_type=by_type,
    )


def lookups(db: Session, user: CurrentUser) -> TransferLookups:
    _require_view(user)
    employees = db.scalars(
        select(Employee).where(Employee.is_active == True, Employee.status == "Active").order_by(Employee.first_name)  # noqa: E712
    ).all()
    companies = db.scalars(select(Company).order_by(Company.legal_name)).all()
    branches = db.scalars(select(Branch).order_by(Branch.name)).all()
    departments = db.scalars(select(Department).order_by(Department.name)).all()
    designations = db.scalars(select(Designation).order_by(Designation.name)).all()
    return TransferLookups(
        employees=[_employee_card(db, row) for row in employees],
        companies=[TransferChoice(id=row.id, name=_company_name(row) or row.legal_name) for row in companies],
        branches=[TransferChoice(id=row.id, name=row.name) for row in branches],
        departments=[TransferChoice(id=row.id, name=row.name) for row in departments],
        designations=[TransferChoice(id=row.id, name=row.name, department_id=row.department_id) for row in designations],
        managers=[
            TransferChoice(id=row.id, name=_full_name(row), department_id=row.department_id) for row in employees
        ],
    )


def report(db: Session, user: CurrentUser, query_in: TransferQuery) -> TransferReport:
    _require_view(user)
    apply_due_transfers(db, user)
    rows = db.scalars(_filtered(user, query_in.model_copy(update={"page": 1, "page_size": 200}))).all()
    by_status: dict[str, int] = {}
    by_type: dict[str, int] = {}
    by_department: dict[str, int] = {}
    for row in rows:
        by_status[_display(row)] = by_status.get(_display(row), 0) + 1
        by_type[row.transfer_type] = by_type.get(row.transfer_type, 0) + 1
        name = _label(db, Department, row.to_department_id) or "Unassigned"
        by_department[name] = by_department.get(name, 0) + 1
    return TransferReport(
        total=len(rows),
        by_status=[{"name": key, "count": value} for key, value in by_status.items()],
        by_type=[{"name": key, "count": value} for key, value in by_type.items()],
        by_department=[{"name": key, "count": value} for key, value in by_department.items()],
        items=[_row(db, user, row) for row in rows[:50]],
    )


def order_pdf(db: Session, user: CurrentUser, transfer_id: int) -> tuple[bytes, str]:
    detail = get_transfer(db, user, transfer_id)
    if detail.status not in ("Completed", "Approved"):
        raise ApiError("A transfer order is available after HR approval.")
    lines = [
        f"Order No.: {escape(detail.order_no or detail.transfer_no)}",
        f"Date: {date.today():%d-%b-%Y}",
        "",
        f"Employee: {escape(detail.employee_name)} ({escape(detail.employee_code)})",
        f"Transfer type: {escape(detail.transfer_type)}",
        f"From department: {escape(detail.from_department or '—')}    To department: {escape(detail.to_department or '—')}",
        f"From location: {escape(detail.from_branch or '—')}    To location: {escape(detail.to_branch or '—')}",
        f"From designation: {escape(detail.from_designation or '—')}    To designation: {escape(detail.to_designation or '—')}",
        f"Reporting manager: {escape(detail.to_manager or '—')}",
        f"Effective date: {detail.effective_date:%d-%b-%Y}",
        "",
        f"Reason: {escape(detail.reason or '—')}",
        f"Remarks: {escape(detail.remarks or '—')}",
        "",
        "This order records the approved change of posting. Historical attendance and payroll stay with the original records.",
    ]
    return transfer_order_pdf(lines), detail.order_no or detail.transfer_no
