"""Former employees from core.employee and the latest exit row on hr.employment_history."""

from __future__ import annotations

import csv
import io
import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import Select, and_, exists, extract, func, or_, select
from sqlalchemy.orm import Session, aliased

from trishul_api.auth.users import CurrentUser
from trishul_api.common.errors import ApiError, Forbidden, NotFound
from trishul_api.db.models import (
    AppUser,
    Attachment,
    Department,
    Designation,
    Employee,
    EmployeeDocument,
    EmploymentHistory,
    Notification,
    SalaryStructure,
)
from trishul_api.db.models.former_employees import ExitReason, RehireApproval, RehireRequest
from trishul_api.modules.hr.former_employees.schemas import (
    DepartmentChoice,
    DepartmentHod,
    EmployeeDocumentItem,
    ExitHistoryItem,
    FormerEmployeeCounts,
    FormerEmployeeDetail,
    FormerEmployeePage,
    FormerEmployeeQuery,
    FormerEmployeeRow,
    ManagerChoice,
    RehireApprovalItem,
    RehireDecision,
    RehireInitiate,
    RehireRequestDetail,
    RehireRequestPage,
    RehireRequestRow,
)

_EXIT = ("Resigned", "Terminated", "Retired")
_SORT = {
    "employeeCode": Employee.employee_code,
    "fullName": Employee.first_name,
    "department": Department.name,
    "designation": Designation.name,
    "dateOfJoining": Employee.date_of_joining,
    "lastWorkingDate": Employee.date_of_exit,
    "exitReason": EmploymentHistory.event_type,
}


def _name(first: str | None, last: str | None) -> str:
    return " ".join(part for part in (first, last) if part)


def _eligible(event_type: str | None, flag: bool | None) -> bool:
    if flag is not None:
        return bool(flag)
    return event_type == "Resigned"


class FormerEmployeeService:
    def __init__(self, db: Session) -> None:
        self._db = db

    def list_former(self, query: FormerEmployeeQuery) -> FormerEmployeePage:
        statement = self._former_select()
        statement = self._filter(statement, query)
        total = self._db.scalar(select(func.count()).select_from(statement.subquery())) or 0
        sort = query.sort or "employeeCode"
        descending = sort.startswith("-")
        column = _SORT.get(sort[1:] if descending else sort, Employee.employee_code)
        ordered = column.desc() if descending else column.asc()
        if column is Employee.employee_code:
            statement = statement.order_by(ordered)
        else:
            statement = statement.order_by(ordered, Employee.employee_code)
        rows = self._db.execute(statement.offset((query.page - 1) * query.page_size).limit(query.page_size)).all()
        return FormerEmployeePage(
            items=[self._row(row) for row in rows],
            total=total,
            page=query.page,
            page_size=query.page_size,
            counts=self.counts(),
            departments=self.departments(),
            exit_years=self.exit_years(),
        )

    def counts(self) -> FormerEmployeeCounts:
        rows = self._db.execute(self._former_select()).all()
        reasons = [row.event_type for row in rows]
        return FormerEmployeeCounts(
            total=len(rows),
            resigned=sum(1 for reason in reasons if reason == "Resigned"),
            terminated=sum(1 for reason in reasons if reason == "Terminated"),
            retired=sum(1 for reason in reasons if reason == "Retired"),
        )

    def departments(self) -> list[DepartmentChoice]:
        rows = self._db.execute(
            select(Department.id, Department.name)
            .join(Employee, Employee.department_id == Department.id)
            .where(Employee.status == "Exited", Employee.is_active == False)  # noqa: E712
            .distinct()
            .order_by(Department.name)
        ).all()
        return [DepartmentChoice(id=row.id, name=row.name) for row in rows]

    def exit_years(self) -> list[int]:
        rows = self._db.scalars(
            select(extract("year", Employee.date_of_exit))
            .where(
                Employee.status == "Exited",
                Employee.is_active == False,  # noqa: E712
                Employee.date_of_exit.is_not(None),
            )
            .distinct()
            .order_by(extract("year", Employee.date_of_exit).desc())
        ).all()
        return [int(year) for year in rows if year is not None]

    def detail(self, employee_id: int) -> FormerEmployeeDetail:
        row = self._db.execute(self._former_select().where(Employee.id == employee_id)).first()
        if row is None:
            raise NotFound("Former employee not found.")
        base = self._row(row)
        manager = None
        if row.reporting_manager_id:
            manager_row = self._db.get(Employee, row.reporting_manager_id)
            if manager_row is not None:
                manager = _name(manager_row.first_name, manager_row.last_name)
        return FormerEmployeeDetail(
            **base.model_dump(),
            exit_recorded_on=row.exit_recorded_at.date() if row.exit_recorded_at is not None else None,
            remarks=row.remarks,
            reporting_manager_name=manager,
            history=self.history(employee_id),
            documents=self.documents(employee_id),
        )

    def history(self, employee_id: int) -> list[ExitHistoryItem]:
        self._require_employee(employee_id)
        rows = self._db.scalars(
            select(EmploymentHistory)
            .where(EmploymentHistory.employee_id == employee_id, EmploymentHistory.is_active == True)  # noqa: E712
            .order_by(EmploymentHistory.effective_date, EmploymentHistory.id)
        ).all()
        return [
            ExitHistoryItem(
                id=row.id,
                event_type=row.event_type,
                effective_date=row.effective_date,
                remarks=row.remarks,
                rehire_eligible=getattr(row, "rehire_eligible", None),
            )
            for row in rows
        ]

    def documents(self, employee_id: int) -> list[EmployeeDocumentItem]:
        self._require_employee(employee_id)
        rows = self._db.execute(
            select(EmployeeDocument.id, Attachment.file_name)
            .join(Attachment, Attachment.id == EmployeeDocument.attachment_id)
            .where(EmployeeDocument.employee_id == employee_id, EmployeeDocument.is_active == True)  # noqa: E712
            .order_by(EmployeeDocument.id.desc())
        ).all()
        return [EmployeeDocumentItem(id=row.id, file_name=row.file_name) for row in rows]

    def details_csv(self, employee_id: int) -> str:
        detail = self.detail(employee_id)
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(
            [
                "Employee ID",
                "Employee Name",
                "Department",
                "Designation",
                "Date of Joining",
                "Last Working Date",
                "Exit Reason",
                "Rehire Eligibility",
                "Rehire Status",
            ]
        )
        writer.writerow(
            [
                detail.employee_code,
                detail.full_name,
                detail.department or "",
                detail.designation or "",
                detail.date_of_joining.isoformat() if detail.date_of_joining else "",
                detail.last_working_date.isoformat() if detail.last_working_date else "",
                detail.exit_reason or "",
                "Yes" if detail.rehire_eligible else "No",
                detail.rehire_status,
            ]
        )
        return buffer.getvalue()

    def department_hod(self, department_id: int) -> DepartmentHod:
        department = self._db.get(Department, department_id)
        if department is None:
            raise NotFound("Department was not found.")
        hod = self._active_hod(department.head_employee_id)
        return DepartmentHod(
            department_id=department.id,
            department=department.name,
            hod_employee_id=hod.id if hod is not None else None,
            hod_employee_code=hod.employee_code if hod is not None else None,
            hod_name=_name(hod.first_name, hod.last_name) if hod is not None else None,
        )

    def managers(self) -> list[ManagerChoice]:
        rows = self._db.scalars(
            select(Employee)
            .where(Employee.status == "Active", Employee.is_active == True)  # noqa: E712
            .order_by(Employee.first_name, Employee.employee_code)
        ).all()
        return [
            ManagerChoice(id=row.id, employee_code=row.employee_code, full_name=_name(row.first_name, row.last_name))
            for row in rows
        ]

    def initiate(self, actor: CurrentUser, employee_id: int, data: RehireInitiate) -> RehireRequestRow:
        if not actor.can("core.employee.manage"):
            raise Forbidden("You do not have permission for this action.")
        former = self.detail(employee_id)
        if not former.rehire_eligible:
            raise ApiError("This employee is not eligible for rehire.")
        if former.exit_history_id is None:
            raise ApiError("This employee has no exit history to rehire from.")
        if data.proposed_joining_date <= (former.last_working_date or date.min):
            raise ApiError("The proposed joining date must be after the last working date.")
        department = self._db.get(Department, data.department_id)
        if department is None:
            raise ApiError("Department was not found.")
        hod = self._active_hod(department.head_employee_id)
        if hod is None:
            raise ApiError("The selected department has no HOD assigned.")
        hr_approver = self._designated_hr(actor)
        if hr_approver is None:
            raise ApiError("No active HR approver is assigned. Ask HR/Admin to assign one.")
        if self._db.get(Designation, data.designation_id) is None:
            raise ApiError("Designation was not found.")
        if data.reporting_manager_id is not None:
            manager = self._db.get(Employee, data.reporting_manager_id)
            if manager is None or manager.status != "Active" or not manager.is_active:
                raise ApiError("Reporting manager was not found.")
        pending = self._db.scalar(
            select(RehireRequest.id).where(
                RehireRequest.employee_id == employee_id,
                RehireRequest.status == "Pending",
                RehireRequest.is_active == True,  # noqa: E712
            )
        )
        if pending is not None:
            raise ApiError("An active rehire request already exists for this employee.")
        request = RehireRequest(
            employee_id=employee_id,
            exit_history_id=former.exit_history_id,
            proposed_joining_date=data.proposed_joining_date,
            department_id=data.department_id,
            designation_id=data.designation_id,
            reporting_manager_id=data.reporting_manager_id,
            annual_ctc=data.annual_ctc,
            monthly_gross=data.monthly_gross,
            status="Pending",
            stage="HodApproval",
            hod_employee_id=hod.id,
            hr_approver_employee_id=hr_approver.id,
            initiated_by_user_id=actor.id,
            created_by_user_id=actor.id,
        )
        self._db.add(request)
        self._db.flush()
        self._db.add(
            RehireApproval(
                rehire_request_id=request.id,
                stage="HodApproval",
                approver_employee_id=hod.id,
                approver_user_id=self._user_id_for_employee(hod.id),
                approver_role="HOD",
                status="Pending",
                created_by_user_id=actor.id,
            )
        )
        self._db.add(
            RehireApproval(
                rehire_request_id=request.id,
                stage="HrApproval",
                approver_employee_id=hr_approver.id,
                approver_user_id=self._user_id_for_employee(hr_approver.id),
                approver_role="HR",
                status="Waiting",
                created_by_user_id=actor.id,
            )
        )
        self._notify(
            hod.id,
            request.id,
            "Rehire approval pending",
            f"A rehire request for {_name(former.full_name, None) or former.employee_code} is waiting for your HOD approval.",
        )
        self._db.commit()
        self._db.refresh(request)
        return self._request_row(request.id, actor)

    def list_requests(
        self, actor: CurrentUser, page: int, page_size: int, status: str | None, search: str | None
    ) -> RehireRequestPage:
        self._require_request_access(actor)
        statement = self._request_select()
        if status:
            statement = statement.where(RehireRequest.status == status)
        if search:
            term = f"%{search.strip()}%"
            statement = statement.where(or_(Employee.employee_code.ilike(term), Employee.first_name.ilike(term), Employee.last_name.ilike(term)))
        if not actor.can("core.employee.view", "core.employee.manage"):
            statement = statement.where(RehireRequest.hod_employee_id == actor.employee_id)
        total = self._db.scalar(select(func.count()).select_from(statement.subquery())) or 0
        rows = self._db.execute(
            statement.order_by(RehireRequest.requested_at.desc(), RehireRequest.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
        return RehireRequestPage(
            items=[self._request_from_row(row, actor) for row in rows],
            total=total,
            page=page,
            page_size=page_size,
        )

    def team_queue(self, actor: CurrentUser) -> list[RehireRequestRow]:
        statement = self._request_select().where(RehireRequest.status == "Pending")
        clauses = []
        if actor.employee_id is not None:
            clauses.append(
                (RehireRequest.stage == "HodApproval") & (RehireRequest.hod_employee_id == actor.employee_id)
            )
        if actor.can("core.employee.manage"):
            assigned_hr = exists(
                select(RehireApproval.id).where(
                    RehireApproval.rehire_request_id == RehireRequest.id,
                    RehireApproval.stage == "HrApproval",
                    RehireApproval.is_active == True,  # noqa: E712
                    or_(
                        RehireApproval.approver_user_id == actor.id,
                        and_(
                            RehireApproval.approver_user_id.is_(None),
                            RehireApproval.approver_employee_id == actor.employee_id,
                        ),
                    ),
                )
            )
            clauses.append((RehireRequest.stage == "HrApproval") & assigned_hr)
        if not clauses:
            return []
        rows = self._db.execute(
            statement.where(or_(*clauses)).order_by(RehireRequest.requested_at.desc(), RehireRequest.id.desc())
        ).all()
        return [self._request_from_row(row, actor) for row in rows]

    def request_detail(self, actor: CurrentUser, request_id: int) -> RehireRequestDetail:
        self._require_request_access(actor)
        request = self._db.get(RehireRequest, request_id)
        if request is None or not request.is_active:
            raise NotFound("Rehire request not found.")
        self._require_request_row_access(actor, request)
        row = self._request_row(request_id, actor)
        employee = self._db.get(Employee, row.employee_id)
        if employee is None:
            raise NotFound("Rehire request not found.")
        manager_name = None
        if request.reporting_manager_id:
            manager = self._db.get(Employee, request.reporting_manager_id)
            if manager is not None:
                manager_name = _name(manager.first_name, manager.last_name)
        previous_designation = None
        if employee.designation_id:
            designation = self._db.get(Designation, employee.designation_id)
            previous_designation = designation.name if designation is not None else None
        return RehireRequestDetail(
            **row.model_dump(),
            reporting_manager_name=manager_name,
            documents=self.documents(employee.id),
            previous_designation=previous_designation,
            last_working_date=employee.date_of_exit,
            hod_remarks=request.hod_remarks,
            decision_remarks=request.decision_remarks,
            approval_history=self._approval_history(request.id),
        )

    def decide(self, actor: CurrentUser, request_id: int, approve: bool, data: RehireDecision) -> RehireRequestRow:
        request = self._db.get(RehireRequest, request_id)
        if request is None or not request.is_active:
            raise NotFound("Rehire request not found.")
        if request.status != "Pending":
            raise ApiError("This rehire request has already been decided.")
        employee = self._db.get(Employee, request.employee_id)
        if employee is None:
            raise NotFound("Employee not found.")
        if actor.employee_id is not None and actor.employee_id == request.employee_id:
            raise Forbidden("You cannot approve or reject your own rehire request.")
        if request.stage == "HrApproval":
            self._require_hr_actor(actor, request)
        now = datetime.now(UTC).replace(tzinfo=None)
        request.updated_at = now
        request.updated_by_user_id = actor.id
        if request.stage == "HodApproval":
            self._require_hod_actor(actor, request)
            if actor.id == request.initiated_by_user_id:
                raise Forbidden("You cannot approve a rehire request you initiated.")
            request.hod_decided_by_user_id = actor.id
            request.hod_decided_at = now
            request.hod_remarks = data.remarks
            if not approve:
                request.status = "Rejected"
                request.stage = "Completed"
                request.decided_by_user_id = actor.id
                request.decided_at = now
                request.decision_remarks = data.remarks
                self._close_approval(request.id, "HodApproval", "Rejected", actor, now, data.remarks)
                self._close_approval(request.id, "HrApproval", "Cancelled", actor, now, data.remarks)
                self._db.commit()
                return self._request_row(request.id, actor)
            request.stage = "HrApproval"
            self._close_approval(request.id, "HodApproval", "Approved", actor, now, data.remarks)
            self._open_hr_approval(request, actor, now)
            if request.hr_approver_employee_id is not None:
                self._notify(
                    request.hr_approver_employee_id,
                    request.id,
                    "Rehire final approval pending",
                    "A rehire request is waiting for HR final approval.",
                )
            self._db.commit()
            return self._request_row(request.id, actor)
        if request.stage != "HrApproval":
            raise ApiError("This rehire request is not waiting for HR final approval.")
        remarks = (data.remarks or "").strip() or None
        if not approve and remarks is None:
            raise ApiError("Rejection remarks are mandatory. Please provide a reason.")
        request.decided_by_user_id = actor.id
        request.decided_at = now
        request.decision_remarks = remarks
        if not approve:
            request.status = "Rejected"
            request.stage = "Completed"
            self._close_approval(request.id, "HrApproval", "Rejected", actor, now, remarks)
            self._db.commit()
            return self._request_row(request.id, actor)
        if employee.status != "Exited" or employee.is_active:
            raise ApiError("Only an inactive former employee can be rehired.")
        try:
            self._activate_rehired_employee(request, employee, actor, now)
            request.status = "Approved"
            request.stage = "Completed"
            self._close_approval(request.id, "HrApproval", "Approved", actor, now, remarks)
            if not self._is_activated(request, employee):
                raise ApiError("The employee master and new employment period were not updated.")
            self._db.commit()
        except Exception:
            self._db.rollback()
            raise
        return self._request_row(request.id, actor)

    def _activate_rehired_employee(
        self, request: RehireRequest, employee: Employee, actor: CurrentUser, now: datetime
    ) -> None:
        history_count = self._db.scalar(
            select(func.count()).select_from(EmploymentHistory).where(EmploymentHistory.employee_id == employee.id)
        )
        employee.status = "Active"
        employee.is_active = True
        employee.date_of_exit = None
        employee.date_of_joining = request.proposed_joining_date
        employee.department_id = request.department_id
        employee.designation_id = request.designation_id
        employee.reporting_manager_id = request.reporting_manager_id
        employee.updated_at = now
        employee.updated_by_user_id = actor.id
        if not self._rehire_join_exists(employee.id, request.id):
            self._db.add(
                EmploymentHistory(
                    employee_id=employee.id,
                    event_type="Joined",
                    effective_date=request.proposed_joining_date,
                    to_designation_id=request.designation_id,
                    remarks=f"Rehired after previous exit. Request {request.id}.",
                    created_by_user_id=actor.id,
                )
            )
        if self._was_confirmed(employee.id) and not self._confirmed_for_period(employee.id, request.proposed_joining_date):
            self._db.add(
                EmploymentHistory(
                    employee_id=employee.id,
                    event_type="Confirmed",
                    effective_date=request.proposed_joining_date,
                    remarks=f"Confirmation restored after rehire. Request {request.id}.",
                    created_by_user_id=actor.id,
                )
            )
        previous = self._db.scalars(
            select(SalaryStructure).where(
                SalaryStructure.employee_id == employee.id,
                SalaryStructure.is_active == True,  # noqa: E712
                SalaryStructure.effective_to.is_(None),
            )
        ).all()
        close_on = request.proposed_joining_date - timedelta(days=1)
        for structure in previous:
            if structure.effective_from == request.proposed_joining_date:
                continue
            structure.effective_to = close_on
            structure.updated_at = now
            structure.updated_by_user_id = actor.id
        if not any(structure.effective_from == request.proposed_joining_date for structure in previous):
            self._db.add(
                SalaryStructure(
                    employee_id=employee.id,
                    effective_from=request.proposed_joining_date,
                    annual_ctc=request.annual_ctc,
                    monthly_gross=request.monthly_gross,
                    approval_status="Approved",
                    created_by_user_id=actor.id,
                )
            )
        self._db.flush()
        remaining = self._db.scalar(
            select(func.count()).select_from(EmploymentHistory).where(EmploymentHistory.employee_id == employee.id)
        )
        if remaining is None or history_count is None or remaining < history_count:
            raise ApiError("Employment history was not preserved.")

    def _rehire_join_exists(self, employee_id: int, request_id: int) -> bool:
        found = self._db.scalar(
            select(EmploymentHistory.id).where(
                EmploymentHistory.employee_id == employee_id,
                EmploymentHistory.event_type == "Joined",
                EmploymentHistory.is_active == True,  # noqa: E712
                EmploymentHistory.remarks == f"Rehired after previous exit. Request {request_id}.",
            )
        )
        return found is not None

    def _was_confirmed(self, employee_id: int) -> bool:
        found = self._db.scalar(
            select(EmploymentHistory.id).where(
                EmploymentHistory.employee_id == employee_id,
                EmploymentHistory.event_type == "Confirmed",
                EmploymentHistory.is_active == True,  # noqa: E712
            )
        )
        return found is not None

    def _confirmed_for_period(self, employee_id: int, joining: date) -> bool:
        found = self._db.scalar(
            select(EmploymentHistory.id).where(
                EmploymentHistory.employee_id == employee_id,
                EmploymentHistory.event_type == "Confirmed",
                EmploymentHistory.effective_date >= joining,
                EmploymentHistory.is_active == True,  # noqa: E712
            )
        )
        return found is not None

    def _is_activated(self, request: RehireRequest, employee: Employee) -> bool:
        return (
            employee.status == "Active"
            and bool(employee.is_active)
            and employee.date_of_exit is None
            and employee.department_id == request.department_id
            and employee.designation_id == request.designation_id
            and employee.date_of_joining == request.proposed_joining_date
            and self._rehire_join_exists(employee.id, request.id)
        )

    def _request_activated(self, request: RehireRequest) -> bool:
        if request.status != "Approved":
            return False
        employee = self._db.get(Employee, request.employee_id)
        return employee is not None and self._is_activated(request, employee)

    def _former_select(self) -> Select:
        latest = (
            select(
                EmploymentHistory.employee_id.label("employee_id"),
                func.max(EmploymentHistory.id).label("history_id"),
            )
            .where(EmploymentHistory.is_active == True, EmploymentHistory.event_type.in_(_EXIT))  # noqa: E712
            .group_by(EmploymentHistory.employee_id)
            .subquery()
        )
        return (
            select(
                Employee.id,
                Employee.employee_code,
                Employee.first_name,
                Employee.last_name,
                Employee.department_id,
                Department.name.label("department"),
                Employee.designation_id,
                Designation.name.label("designation"),
                Employee.date_of_joining,
                Employee.date_of_exit,
                Employee.reporting_manager_id,
                EmploymentHistory.id.label("exit_history_id"),
                EmploymentHistory.event_type,
                EmploymentHistory.rehire_eligible,
                EmploymentHistory.remarks,
                EmploymentHistory.created_at.label("exit_recorded_at"),
                ExitReason.code.label("exit_reason_code"),
                RehireRequest.id.label("rehire_request_id"),
            )
            .join(latest, latest.c.employee_id == Employee.id)
            .join(EmploymentHistory, EmploymentHistory.id == latest.c.history_id)
            .outerjoin(Department, Department.id == Employee.department_id)
            .outerjoin(Designation, Designation.id == Employee.designation_id)
            .outerjoin(ExitReason, ExitReason.id == EmploymentHistory.exit_reason_id)
            .outerjoin(
                RehireRequest,
                (RehireRequest.employee_id == Employee.id)
                & (RehireRequest.status == "Pending")
                & (RehireRequest.is_active == True),  # noqa: E712
            )
            .where(
                Employee.status == "Exited",
                Employee.is_active == False,  # noqa: E712
                EmploymentHistory.event_type.in_(_EXIT),
            )
        )

    def _filter(self, statement: Select, query: FormerEmployeeQuery) -> Select:
        if query.search:
            term = f"%{query.search.strip()}%"
            statement = statement.where(
                or_(
                    Employee.employee_code.ilike(term),
                    Employee.first_name.ilike(term),
                    Employee.last_name.ilike(term),
                    (Employee.first_name + " " + func.coalesce(Employee.last_name, "")).ilike(term),
                )
            )
        if query.exit_reason:
            statement = statement.where(EmploymentHistory.event_type == query.exit_reason)
        if query.department_id:
            statement = statement.where(Employee.department_id == query.department_id)
        if query.exit_year:
            statement = statement.where(extract("year", Employee.date_of_exit) == query.exit_year)
        return statement

    def _row(self, row) -> FormerEmployeeRow:
        reason = row.exit_reason_code or row.event_type
        in_progress = row.rehire_request_id is not None
        rehire_status = "Rehire In Progress" if in_progress else "Inactive"
        return FormerEmployeeRow(
            id=row.id,
            employee_code=row.employee_code,
            full_name=_name(row.first_name, row.last_name),
            department_id=row.department_id,
            department=row.department,
            designation_id=row.designation_id,
            designation=row.designation,
            date_of_joining=row.date_of_joining,
            last_working_date=row.date_of_exit,
            exit_reason=reason,
            rehire_eligible=_eligible(reason, row.rehire_eligible),
            rehire_status=rehire_status,
            status=rehire_status,
            rehire_request_id=row.rehire_request_id,
            exit_history_id=row.exit_history_id,
        )

    def _require_employee(self, employee_id: int) -> Employee:
        employee = self._db.get(Employee, employee_id)
        if employee is None:
            raise NotFound("Employee not found.")
        return employee

    def _active_hod(self, employee_id: int | None) -> Employee | None:
        if employee_id is None:
            return None
        hod = self._db.get(Employee, employee_id)
        if hod is None or hod.status != "Active" or not hod.is_active:
            return None
        return hod

    def _require_request_access(self, actor: CurrentUser) -> None:
        if actor.can("core.employee.view", "core.employee.manage"):
            return
        if actor.employee_id is None:
            raise Forbidden("You do not have permission for this action.")
        headed = self._db.scalar(select(Department.id).where(Department.head_employee_id == actor.employee_id))
        if headed is None:
            raise Forbidden("You do not have permission for this action.")

    def _require_request_row_access(self, actor: CurrentUser, request: RehireRequest) -> None:
        if actor.can("core.employee.view", "core.employee.manage"):
            return
        if actor.employee_id is not None and actor.employee_id in {
            request.hod_employee_id,
            request.hr_approver_employee_id,
        }:
            return
        raise Forbidden("You do not have permission for this action.")

    def _require_hod_actor(self, actor: CurrentUser, request: RehireRequest) -> None:
        if actor.employee_id is not None and actor.employee_id == request.hod_employee_id:
            return
        raise Forbidden("Only the selected department HOD can decide this rehire request.")

    def _require_hr_actor(self, actor: CurrentUser, request: RehireRequest) -> None:
        if request.status != "Pending" or request.stage != "HrApproval":
            raise Forbidden("You are not authorized to approve this rehire request. Only the assigned HR approver can take action.")
        if not actor.can("core.employee.manage"):
            raise Forbidden("You are not authorized to approve this rehire request. Only the assigned HR approver can take action.")
        if self._is_assigned_hr(actor, request):
            return
        raise Forbidden("You are not authorized to approve this rehire request. Only the assigned HR approver can take action.")

    def _is_assigned_hr(self, actor: CurrentUser, request: RehireRequest) -> bool:
        approval = self._approval(request.id, "HrApproval")
        assigned_user_id = approval.approver_user_id if approval is not None else None
        assigned_employee_id = (
            approval.approver_employee_id if approval is not None else request.hr_approver_employee_id
        )
        if assigned_user_id is None and assigned_employee_id is not None:
            assigned_user_id = self._user_id_for_employee(assigned_employee_id)
        if assigned_user_id is not None:
            return actor.id == assigned_user_id
        return actor.employee_id is not None and actor.employee_id == assigned_employee_id

    def _can_decide(self, actor: CurrentUser | None, request: RehireRequest) -> bool:
        if actor is None or request.status != "Pending":
            return False
        if actor.employee_id is not None and actor.employee_id == request.employee_id:
            return False
        if request.stage == "HodApproval":
            return (
                actor.employee_id is not None
                and actor.employee_id == request.hod_employee_id
                and actor.id != request.initiated_by_user_id
            )
        if request.stage == "HrApproval":
            return actor.can("core.employee.manage") and self._is_assigned_hr(actor, request)
        return False

    def _user_id_for_employee(self, employee_id: int | None) -> int | None:
        if employee_id is None:
            return None
        user_id = self._db.scalar(
            select(AppUser.id).where(AppUser.employee_id == employee_id, AppUser.is_active == True)  # noqa: E712
        )
        return int(user_id) if user_id is not None else None

    def _request_select(self) -> Select:
        initiator_user = aliased(AppUser)
        initiator = aliased(Employee)
        hod = aliased(Employee)
        hr_approver = aliased(Employee)
        previous_department = aliased(Department)
        return (
            select(
                RehireRequest,
                Employee.employee_code,
                Employee.first_name,
                Employee.last_name,
                EmploymentHistory.event_type,
                Department.name.label("department"),
                Designation.name.label("designation"),
                previous_department.name.label("previous_department"),
                initiator.first_name.label("initiator_first"),
                initiator.last_name.label("initiator_last"),
                initiator_user.username.label("initiator_username"),
                hod.first_name.label("hod_first"),
                hod.last_name.label("hod_last"),
                hr_approver.first_name.label("hr_first"),
                hr_approver.last_name.label("hr_last"),
            )
            .join(Employee, Employee.id == RehireRequest.employee_id)
            .join(EmploymentHistory, EmploymentHistory.id == RehireRequest.exit_history_id)
            .outerjoin(Department, Department.id == RehireRequest.department_id)
            .outerjoin(previous_department, previous_department.id == Employee.department_id)
            .outerjoin(Designation, Designation.id == RehireRequest.designation_id)
            .outerjoin(initiator_user, initiator_user.id == RehireRequest.initiated_by_user_id)
            .outerjoin(initiator, initiator.id == initiator_user.employee_id)
            .outerjoin(hod, hod.id == RehireRequest.hod_employee_id)
            .outerjoin(hr_approver, hr_approver.id == RehireRequest.hr_approver_employee_id)
            .where(RehireRequest.is_active == True)  # noqa: E712
        )

    def _request_row(self, request_id: int, actor: CurrentUser | None = None) -> RehireRequestRow:
        row = self._db.execute(self._request_select().where(RehireRequest.id == request_id)).first()
        if row is None:
            raise NotFound("Rehire request not found.")
        return self._request_from_row(row, actor)

    def _request_from_row(self, row, actor: CurrentUser | None = None) -> RehireRequestRow:
        request = row.RehireRequest
        initiated = _name(row.initiator_first, row.initiator_last) or row.initiator_username
        requested = request.requested_at.date() if request.requested_at else date.today()
        pending = self._pending_with(request)
        return RehireRequestRow(
            id=request.id,
            employee_id=request.employee_id,
            employee_code=row.employee_code,
            full_name=_name(row.first_name, row.last_name),
            previous_exit_reason=row.event_type,
            request_date=requested,
            proposed_joining_date=request.proposed_joining_date,
            department=row.department,
            designation=row.designation,
            initiated_by=initiated,
            status=request.status,
            stage=request.stage or "HodApproval",
            department_id=request.department_id,
            hod_employee_id=request.hod_employee_id,
            hod_name=_name(row.hod_first, row.hod_last) or None,
            hr_approver_employee_id=request.hr_approver_employee_id,
            hr_approver_user_id=self._assigned_hr_user_id(request),
            hr_approver_name=_name(row.hr_first, row.hr_last) or None,
            pending_with=pending[0],
            pending_with_employee_id=pending[1],
            pending_with_role=pending[2],
            previous_department=row.previous_department,
            can_decide=self._can_decide(actor, request),
            activated=self._request_activated(request),
            annual_ctc=Decimal(request.annual_ctc),
            monthly_gross=Decimal(request.monthly_gross),
        )

    def _notify(self, employee_id: int, request_id: int, title: str, message: str) -> None:
        user_id = self._db.scalar(select(AppUser.id).where(AppUser.employee_id == employee_id, AppUser.is_active == True))  # noqa: E712
        if user_id is None:
            return
        self._db.add(
            Notification(
                channel="Push",
                recipient_user_id=int(user_id),
                entity_type="hr.rehire_request",
                entity_id=request_id,
                payload=json.dumps({"title": title, "message": message[:900]}, separators=(",", ":")),
                status="Queued",
            )
        )

    def _designated_hr(self, actor: CurrentUser) -> Employee | None:
        employee_id = actor.employee_id
        if employee_id is None:
            user = self._db.get(AppUser, actor.id)
            employee_id = user.employee_id if user is not None else None
        hr = self._active_hod(employee_id)
        if hr is not None:
            return hr
        department = self._db.scalar(select(Department).where(Department.name == "HR"))
        if department is None:
            return None
        return self._active_hod(department.head_employee_id)

    def _approvals(self, request_id: int) -> list[RehireApproval]:
        return list(
            self._db.scalars(
                select(RehireApproval)
                .where(RehireApproval.rehire_request_id == request_id, RehireApproval.is_active == True)  # noqa: E712
                .order_by(RehireApproval.id)
            ).all()
        )

    def _approval(self, request_id: int, stage: str) -> RehireApproval | None:
        return self._db.scalar(
            select(RehireApproval).where(
                RehireApproval.rehire_request_id == request_id,
                RehireApproval.stage == stage,
                RehireApproval.is_active == True,  # noqa: E712
            )
        )

    def _close_approval(
        self,
        request_id: int,
        stage: str,
        status: str,
        actor: CurrentUser,
        now: datetime,
        remarks: str | None,
    ) -> None:
        row = self._approval(request_id, stage)
        if row is None:
            return
        row.status = status  # type: ignore[assignment]
        row.decided_by_user_id = actor.id
        row.decided_at = now
        row.remarks = remarks
        row.updated_at = now
        row.updated_by_user_id = actor.id

    def _open_hr_approval(self, request: RehireRequest, actor: CurrentUser, now: datetime) -> None:
        row = self._approval(request.id, "HrApproval")
        if row is None:
            self._db.add(
                RehireApproval(
                    rehire_request_id=request.id,
                    stage="HrApproval",
                    approver_employee_id=request.hr_approver_employee_id,
                    approver_user_id=self._user_id_for_employee(request.hr_approver_employee_id),
                    approver_role="HR",
                    status="Pending",
                    created_by_user_id=actor.id,
                )
            )
            return
        row.status = "Pending"
        if row.approver_user_id is None:
            row.approver_user_id = self._user_id_for_employee(row.approver_employee_id or request.hr_approver_employee_id)
        row.updated_at = now
        row.updated_by_user_id = actor.id

    def _assigned_hr_user_id(self, request: RehireRequest) -> int | None:
        approval = self._approval(request.id, "HrApproval")
        if approval is not None and approval.approver_user_id is not None:
            return approval.approver_user_id
        return self._user_id_for_employee(request.hr_approver_employee_id)

    def _employee_name(self, employee_id: int | None) -> str | None:
        if employee_id is None:
            return None
        employee = self._db.get(Employee, employee_id)
        if employee is None:
            return None
        return _name(employee.first_name, employee.last_name) or None

    def _user_employee_name(self, user_id: int | None) -> str | None:
        if user_id is None:
            return None
        user = self._db.get(AppUser, user_id)
        if user is None:
            return None
        return self._employee_name(user.employee_id) or user.username

    def _pending_with(self, request: RehireRequest) -> tuple[str, int | None, str | None]:
        approvals = self._approvals(request.id)
        if request.status == "Approved":
            return ("Activated" if self._request_activated(request) else "Approved – Activation Pending"), None, None
        if request.status == "Rejected":
            rejected = next((row for row in approvals if row.status == "Rejected"), None)
            name = None
            if rejected is not None:
                name = self._user_employee_name(rejected.decided_by_user_id) or self._employee_name(rejected.approver_employee_id)
            if not name:
                name = self._user_employee_name(request.decided_by_user_id)
            return f"Rejected by – {name or 'Approver'}", None, None
        current = next((row for row in approvals if row.status == "Pending"), None)
        if current is None:
            return "HR/Admin exception", None, None
        approver = self._active_hod(current.approver_employee_id)
        if approver is None:
            return "HR/Admin exception", current.approver_employee_id, current.approver_role
        return f"{_name(approver.first_name, approver.last_name)} ({current.approver_role})", approver.id, current.approver_role

    def _approval_history(self, request_id: int) -> list[RehireApprovalItem]:
        items: list[RehireApprovalItem] = []
        for row in self._approvals(request_id):
            items.append(
                RehireApprovalItem(
                    stage=row.stage,
                    approver_employee_id=row.approver_employee_id,
                    approver_user_id=row.approver_user_id,
                    approver_name=self._employee_name(row.approver_employee_id),
                    approver_role=row.approver_role,
                    status=row.status,
                    decided_at=row.decided_at,
                    remarks=row.remarks,
                )
            )
        return items
