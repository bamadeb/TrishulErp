"""Loan and salary-advance requests.

The reporting manager is snapshotted from core.employee.reporting_manager_id.
A manager can recommend or reject. Final approval is the management committee
(ADMIN). Finance records disbursement on the existing hr.employee_loan row.
Salary advances are not given the loan amount or instalment rules.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import ApiError, Forbidden, NotFound
from trishul_api.common.schemas import Page
from trishul_api.db.models import (
    AppUser,
    Attachment,
    Department,
    Designation,
    Employee,
    EmployeeLoan,
    LoanApplication,
    Notification,
    StatusHistory,
)
from trishul_api.modules.core.documents import storage
from trishul_api.modules.hr.payroll.loan_schemas import (
    LOAN_LIMIT,
    LOAN_PURPOSES,
    MAX_INSTALLMENTS,
    LoanBulkDecision,
    LoanBulkResult,
    LoanCheck,
    LoanCommitteeDecision,
    LoanDashboard,
    LoanDecision,
    LoanDetail,
    LoanDisbursement,
    LoanHistoryItem,
    LoanInstallment,
    LoanListQuery,
    LoanPolicy,
    LoanRow,
    LoanWrite,
)

ENTITY = "hr.loan_application"
OPEN = ("Submitted", "Clarification", "Forwarded", "Approved")
MONEY = Decimal("0.01")


def _name(employee: Employee | None) -> str:
    if employee is None:
        return "—"
    return " ".join(part for part in (employee.first_name, employee.last_name) if part)


def _add_months(value: date, months: int) -> date:
    index = value.month - 1 + months
    year = value.year + index // 12
    month = index % 12 + 1
    lengths = [31, 29 if year % 4 == 0 and (year % 100 != 0 or year % 400 == 0) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    return date(year, month, min(value.day, lengths[month - 1]))


def _service_months(joining: date | None, today: date) -> int | None:
    if joining is None or joining > today:
        return None
    months = (today.year - joining.year) * 12 + today.month - joining.month
    if today.day < joining.day:
        months -= 1
    return months


def _service(joining: date | None, today: date) -> str:
    months = _service_months(joining, today)
    if months is None:
        return "—"
    return f"{months // 12} Y {months % 12} M"


def _service_label(joining: date | None, today: date) -> str:
    months = _service_months(joining, today)
    if months is None:
        return "—"
    return f"{months // 12} Years {months % 12} Months"


def _service_phrase(joining: date | None, today: date) -> str:
    label = _service_label(joining, today)
    if label == "—":
        return label
    return f"{label[0].lower()}{label[1:]} of service."


class LoanService:
    def __init__(self, db: Session) -> None:
        self._db = db

    def dashboard(self, actor: CurrentUser, audience: str) -> LoanDashboard:
        rows = self._scoped(actor, audience)
        def count(statuses: set[str]) -> int:
            return sum(1 for row in rows if row.status in statuses)
        return LoanDashboard(
            total=len(rows),
            pending=count({"Submitted", "Clarification"}),
            forwarded=count({"Forwarded"}),
            approved=count({"Approved", "Disbursed"}),
            rejected=count({"Rejected"}),
            purposes=list(LOAN_PURPOSES),
        )

    def policy(self, actor: CurrentUser) -> LoanPolicy:
        employee = self._self(actor)
        today = date.today()
        permanent = employee.employee_type == "Permanent"
        payroll_ok = employee.status == "Active" and bool(employee.is_active)
        service_days = None if employee.date_of_joining is None else (today - employee.date_of_joining).days
        service_ok = service_days is not None and service_days >= 365
        clear = not self._uncleared(int(employee.id))
        payroll_label = {"Active": "Active regular payroll", "Notice": "Notice period", "Exited": "Not on payroll"}.get(employee.status, employee.status)
        if not employee.is_active:
            payroll_label = "Employee record is inactive"
        service_detail = f"{_service_label(employee.date_of_joining, today)} (≥ 1 year)." if service_ok else (
            "Date of joining is not recorded." if employee.date_of_joining is None else "Less than one year of service."
        )
        checks = [
            LoanCheck(
                label="Employment type",
                result="Eligible" if permanent else "Not eligible",
                detail="Permanent / regular payroll." if permanent else f"Recorded as {employee.employee_type}.",
            ),
            LoanCheck(label="Minimum service", result="Eligible" if service_ok else "Not eligible", detail=service_detail),
            LoanCheck(
                label="Previous loan / advance",
                result="Eligible" if clear else "Not eligible",
                detail="No open loan or advance." if clear else "An earlier loan or advance is still open.",
            ),
            LoanCheck(
                label="Payroll status",
                result="Eligible" if payroll_ok else "Not eligible",
                detail=f"{payroll_label}." if payroll_ok else f"{payroll_label}. A loan needs active regular payroll.",
            ),
        ]
        eligible = permanent and service_ok and clear and payroll_ok
        failed = next((item.detail for item in checks if item.result != "Eligible"), "")
        summary = (
            f"You are a permanent employee and have completed {_service_phrase(employee.date_of_joining, today)}"
            if eligible
            else failed
        )
        emi = (LOAN_LIMIT / Decimal(MAX_INSTALLMENTS)).quantize(MONEY, rounding=ROUND_HALF_UP)
        return LoanPolicy(
            eligible=eligible,
            summary=summary,
            checks=checks,
            purposes=list(LOAN_PURPOSES),
            maximum_amount=LOAN_LIMIT,
            max_installments=MAX_INSTALLMENTS,
            illustrative_emi=emi,
            notice_days=7,
            salary_advance_summary="No salary-advance policy is configured. Amount, tenure, purpose and notice are reviewed case by case and are not taken from the employee-loan limits.",
        )

    def list_applications(self, actor: CurrentUser, query: LoanListQuery) -> Page[LoanRow]:
        rows = self._filtered(actor, query)
        start = (query.page - 1) * query.page_size
        page = rows[start : start + query.page_size]
        return Page(items=[self._row(actor, item) for item in page], total=len(rows), page=query.page, page_size=query.page_size)

    def detail(self, actor: CurrentUser, application_id: int) -> LoanDetail:
        application = self._one(actor, application_id)
        return self._detail(actor, application)

    def create(self, actor: CurrentUser, data: LoanWrite, file_name: str | None, raw: bytes | None) -> LoanDetail:
        employee = self._self(actor)
        self._validate_new(employee, data, raw)
        manager = self._assign_manager(employee)
        application = LoanApplication(
            application_no="PENDING",
            employee_id=int(employee.id),
            manager_employee_id=int(manager.id) if manager is not None else None,
            request_type=data.request_type,
            purpose=data.purpose.strip(),
            amount=data.amount,
            request_date=data.request_date,
            needed_on=data.needed_on,
            installments=data.installments if data.request_type == "Loan" else data.installments,
            remarks=data.remarks.strip() or None,
            status="Submitted",
            is_active=True,
            created_by_user_id=actor.id,
        )
        self._db.add(application)
        self._db.flush()
        prefix = "LA" if data.request_type == "Loan" else "SA"
        application.application_no = f"{prefix}-{data.request_date.year}-{int(application.id):04d}"
        if file_name and raw:
            application.attachment_id = self._store(actor, int(application.id), file_name, raw)
        self._log(application, None, "Submitted", actor, f"manager:{application.manager_employee_id or 0}")
        self._notify_manager(application, manager)
        self._db.commit()
        return self._detail(actor, application)

    def recommend(self, actor: CurrentUser, application_id: int, data: LoanDecision) -> LoanDetail:
        application = self._one(actor, application_id)
        self._require_manager(actor, application)
        if application.status not in ("Submitted", "Clarification"):
            raise ApiError("This request is not waiting for a recommendation.")
        if data.recommendation != "Recommended" and not data.comments.strip():
            raise ApiError("A comment is required when the request is not recommended.")
        if data.recommendation == "Recommended":
            employee = self._db.get(Employee, application.employee_id)
            if employee is None:
                raise ApiError("The employee record was not found.")
            failed = [item.label for item in self._checks(application, employee) if item.result == "Failed"]
            if application.request_type == "Loan" and failed:
                raise ApiError("An ineligible loan cannot be recommended: " + "; ".join(failed))
            if application.request_type == "Loan" and application.purpose == "Medical emergency" and application.attachment_id is None:
                raise ApiError("A medical emergency needs a supporting document before it can be forwarded.")
            application.status = "Forwarded"
        elif data.recommendation == "Clarification":
            application.status = "Clarification"
        else:
            application.status = "Rejected"
        application.recommendation = data.recommendation
        application.recommendation_note = data.comments.strip() or None
        application.recommended_by_user_id = actor.id
        application.recommended_at = datetime.now(UTC).replace(tzinfo=None)
        application.updated_by_user_id = actor.id
        self._log(application, "Submitted", application.status, actor, data.comments.strip())
        self._notify_user(application, self._user_for_employee(application.employee_id), f"{application.application_no} is {application.status.lower()}.")
        if application.status == "Forwarded":
            self._notify_role(application, "ADMIN", f"{application.application_no} is waiting for the management committee.")
        self._db.commit()
        return self._detail(actor, application)

    def recommend_many(self, actor: CurrentUser, data: LoanBulkDecision) -> LoanBulkResult:
        forwarded: list[str] = []
        for application_id in data.application_ids:
            saved = self.recommend(
                actor,
                application_id,
                LoanDecision(recommendation="Recommended", comments=data.comments),
            )
            forwarded.append(saved.application_no)
        return LoanBulkResult(forwarded=len(forwarded), application_nos=forwarded)

    def committee(self, actor: CurrentUser, application_id: int, data: LoanCommitteeDecision) -> LoanDetail:
        if "ADMIN" not in actor.roles:
            raise Forbidden("Only the management committee can give final approval.")
        application = self._one(actor, application_id)
        if application.status != "Forwarded":
            raise ApiError("The request has to be forwarded by the reporting manager first.")
        application.status = "Approved" if data.approved else "Rejected"
        application.committee_note = data.remarks.strip()
        application.decided_by_user_id = actor.id
        application.decided_at = datetime.now(UTC).replace(tzinfo=None)
        application.updated_by_user_id = actor.id
        self._log(application, "Forwarded", application.status, actor, data.remarks.strip())
        self._notify_user(application, self._user_for_employee(application.employee_id), f"{application.application_no} was {application.status.lower()} by the committee.")
        if data.approved:
            self._notify_role(application, "ACCOUNTS", f"{application.application_no} is approved and waiting for disbursement.")
        self._db.commit()
        return self._detail(actor, application)

    def disburse(self, actor: CurrentUser, application_id: int, data: LoanDisbursement) -> LoanDetail:
        if "ACCOUNTS" not in actor.roles and not actor.can("hr.salary_component.manage"):
            raise Forbidden("Only finance can disburse an approved request.")
        application = self._one(actor, application_id)
        if application.status == "Disbursed":
            raise ApiError("This request is already disbursed.")
        if application.status != "Approved":
            raise ApiError("Finance can disburse only a committee-approved request.")
        installments = application.installments or 1
        emi = (application.amount / Decimal(installments)).quantize(MONEY, rounding=ROUND_HALF_UP)
        loan = EmployeeLoan(
            employee_id=application.employee_id,
            loan_type="Loan" if application.request_type == "Loan" else "Salary advance",
            amount=application.amount,
            sanctioned_on=data.paid_on,
            emi_amount=emi,
            installments=installments,
            balance=application.amount,
            status="Active",
            is_active=True,
            created_by_user_id=actor.id,
        )
        self._db.add(loan)
        self._db.flush()
        application.employee_loan_id = int(loan.id)
        application.status = "Disbursed"
        application.disbursement_reference = data.reference.strip()
        application.disbursed_on = data.paid_on
        application.updated_by_user_id = actor.id
        self._log(application, "Approved", "Disbursed", actor, f"{data.reference.strip()} on {data.paid_on.isoformat()}")
        self._notify_user(application, self._user_for_employee(application.employee_id), f"{application.application_no} was disbursed.")
        self._db.commit()
        return self._detail(actor, application)

    def document(self, actor: CurrentUser, application_id: int) -> tuple[str, str, bytes]:
        application = self._one(actor, application_id)
        if application.attachment_id is None:
            raise NotFound("No document is attached.")
        attachment = self._db.get(Attachment, application.attachment_id)
        if attachment is None:
            raise NotFound("No document is attached.")
        raw = storage.read(attachment.s3_key)
        if raw is None:
            raise NotFound("The document file is missing.")
        return attachment.file_name, attachment.content_type or "application/octet-stream", raw

    def _validate_new(self, employee: Employee, data: LoanWrite, raw: bytes | None) -> None:
        if data.request_type != "Loan":
            return
        if data.purpose not in LOAN_PURPOSES:
            raise ApiError("A loan is allowed only for a medical emergency, child education, a child's marriage, or the employee's own marriage.")
        if data.amount > LOAN_LIMIT:
            raise ApiError("A loan cannot be more than 30000.")
        if data.installments is None or data.installments > MAX_INSTALLMENTS:
            raise ApiError("A loan is repaid in at most six monthly instalments.")
        if employee.employee_type != "Permanent" or employee.status != "Active" or not employee.is_active:
            raise ApiError("A loan is available to a permanent employee on the regular payroll.")
        if employee.date_of_joining is None or (data.request_date - employee.date_of_joining).days < 365:
            raise ApiError("A loan needs at least one completed year of service.")
        if self._uncleared(int(employee.id)):
            raise ApiError("An earlier loan or advance is still open.")
        notice = data.needed_on or data.request_date
        if data.purpose != "Medical emergency" and (notice - data.request_date).days < 7:
            raise ApiError("A loan has to be requested at least seven days before it is needed.")
        if data.purpose == "Medical emergency" and not raw:
            raise ApiError("A medical emergency needs a supporting document.")

    def _checks(self, application: LoanApplication, employee: Employee) -> list[LoanCheck]:
        loan = application.request_type == "Loan"
        permanent = employee.employee_type == "Permanent" and employee.status == "Active" and employee.is_active
        service_days = None if employee.date_of_joining is None else (application.request_date - employee.date_of_joining).days
        purpose_ok = application.purpose in LOAN_PURPOSES
        clear = not self._uncleared(int(employee.id), ignore=int(application.id))
        amount_ok = application.amount <= LOAN_LIMIT
        tenure_ok = application.installments is not None and 1 <= application.installments <= MAX_INSTALLMENTS
        notice_days = 0 if application.needed_on is None else (application.needed_on - application.request_date).days
        notice_ok = application.purpose == "Medical emergency" or notice_days >= 7
        def gate(label: str, ok: bool, passed: str, failed: str, review: str) -> LoanCheck:
            if not loan:
                return LoanCheck(label=label, result="Requires verification", detail=review)
            return LoanCheck(label=label, result="Passed" if ok else "Failed", detail=passed if ok else failed)
        return [
            gate("Permanent / regular payroll", permanent, "Permanent employee on the active payroll.", "Not a permanent employee on the regular payroll.", "Salary-advance employment rules are not configured."),
            gate("One year of service", service_days is not None and service_days >= 365, _service(employee.date_of_joining, application.request_date), "Less than one year of service.", "Salary-advance service rules are not configured."),
            gate("Permitted purpose", purpose_ok, application.purpose, "This purpose is not in the loan policy.", "No salary-advance purpose list is configured."),
            LoanCheck(label="Earlier loans and advances cleared", result="Passed" if clear else ("Failed" if loan else "Requires verification"), detail="No open loan or advance." if clear else "An earlier loan or advance is still open."),
            gate("Amount within ₹30,000", amount_ok, f"{application.amount}", "Above the ₹30,000 loan limit.", "No salary-advance amount limit is configured."),
            gate("At most six instalments", tenure_ok, f"{application.installments} monthly instalments.", "More than six instalments.", "No salary-advance instalment rule is configured."),
            gate("Seven days' notice", notice_ok, "Requested in time, or a medical emergency.", "Needs at least seven days before the required date.", "No salary-advance notice rule is configured."),
        ]

    def _uncleared(self, employee_id: int, ignore: int | None = None) -> bool:
        loan = self._db.scalar(
            select(EmployeeLoan.id).where(
                EmployeeLoan.employee_id == employee_id,
                EmployeeLoan.is_active == True,  # noqa: E712
                EmployeeLoan.status == "Active",
                EmployeeLoan.balance > 0,
            )
        )
        if loan is not None:
            return True
        query = select(LoanApplication.id).where(
            LoanApplication.employee_id == employee_id,
            LoanApplication.is_active == True,  # noqa: E712
            LoanApplication.status.in_(OPEN),
        )
        if ignore is not None:
            query = query.where(LoanApplication.id != ignore)
        return self._db.scalar(query) is not None

    def _schedule(self, application: LoanApplication) -> list[LoanInstallment]:
        if application.request_type != "Loan" or not application.installments:
            return []
        start = application.disbursed_on or application.needed_on or application.request_date
        first = _add_months(start.replace(day=1), 1)
        count = int(application.installments)
        emi = (application.amount / Decimal(count)).quantize(MONEY, rounding=ROUND_HALF_UP)
        rows: list[LoanInstallment] = []
        running = Decimal("0")
        for index in range(count):
            amount = application.amount - running if index == count - 1 else emi
            running += amount
            month = _add_months(first, index)
            rows.append(LoanInstallment(month=month.strftime("%b %Y"), amount=amount))
        return rows

    def _assign_manager(self, employee: Employee) -> Employee | None:
        seen = {int(employee.id)}
        current = employee.reporting_manager_id
        while current and int(current) not in seen and len(seen) < 8:
            seen.add(int(current))
            manager = self._db.get(Employee, current)
            if manager is None:
                return None
            if manager.is_active and manager.status != "Exited" and int(manager.id) != int(employee.id):
                return manager
            current = manager.reporting_manager_id
        return None

    def _require_manager(self, actor: CurrentUser, application: LoanApplication) -> None:
        if actor.employee_id is not None and actor.employee_id == int(application.employee_id):
            raise ApiError("You cannot recommend your own request.")
        manager = self._db.get(Employee, application.manager_employee_id) if application.manager_employee_id else None
        if manager is not None and manager.is_active and actor.employee_id == int(manager.id):
            return
        if (manager is None or not manager.is_active) and "HR" in actor.roles:
            return
        raise Forbidden("This request is not assigned to you.")

    def _scoped(self, actor: CurrentUser, audience: str) -> list[LoanApplication]:
        query = select(LoanApplication).where(LoanApplication.is_active == True)  # noqa: E712
        if audience == "mine":
            employee = self._self(actor)
            query = query.where(LoanApplication.employee_id == employee.id)
        elif audience == "team":
            if actor.employee_id is None:
                raise Forbidden("Your login is not linked to an employee.")
            reports = self._report_ids(actor.employee_id)
            query = query.where(or_(
                LoanApplication.manager_employee_id == actor.employee_id,
                LoanApplication.employee_id.in_(reports or [-1]),
            ))
        elif audience == "committee":
            if "ADMIN" not in actor.roles:
                raise Forbidden("You cannot open the committee queue.")
        elif audience == "finance":
            if "ACCOUNTS" not in actor.roles and not actor.can("hr.salary_component.manage"):
                raise Forbidden("You cannot open loan disbursements.")
            query = query.where(LoanApplication.status.in_(("Approved", "Disbursed")))
        else:
            raise Forbidden("Unknown loan view.")
        return list(self._db.scalars(query.order_by(LoanApplication.request_date.desc(), LoanApplication.id.desc())))

    def _filtered(self, actor: CurrentUser, query: LoanListQuery) -> list[LoanApplication]:
        tabs = {
            "pending": {"Submitted", "Clarification"},
            "forwarded": {"Forwarded"},
            "approved": {"Approved", "Disbursed"},
            "rejected": {"Rejected"},
            "payable": {"Approved"},
            "disbursed": {"Disbursed"},
        }
        wanted = tabs.get(query.tab)
        search = (query.search or "").strip().lower()
        result = []
        for application in self._scoped(actor, query.audience):
            if wanted is not None and application.status not in wanted:
                continue
            if query.request_type and application.request_type != query.request_type:
                continue
            if query.purpose and application.purpose != query.purpose:
                continue
            if query.date_from and application.request_date < query.date_from:
                continue
            if query.date_to and application.request_date > query.date_to:
                continue
            employee = self._db.get(Employee, application.employee_id)
            haystack = " ".join((application.application_no, application.purpose, _name(employee), employee.employee_code if employee else "")).lower()
            if search and search not in haystack:
                continue
            result.append(application)
        return result

    def _one(self, actor: CurrentUser, application_id: int) -> LoanApplication:
        application = self._db.get(LoanApplication, application_id)
        if application is None or not application.is_active:
            raise NotFound("Application not found.")
        if not any(item.id == application.id for item in self._scoped(actor, self._audience_for(actor, application))):
            raise Forbidden("You cannot view this request.")
        return application

    def _audience_for(self, actor: CurrentUser, application: LoanApplication) -> str:
        if actor.employee_id == int(application.employee_id):
            return "mine"
        if "ADMIN" in actor.roles:
            return "committee"
        if "ACCOUNTS" in actor.roles or actor.can("hr.salary_component.manage"):
            return "finance" if application.status in ("Approved", "Disbursed") else "team"
        return "team"

    def _row(self, actor: CurrentUser, application: LoanApplication) -> LoanRow:
        employee = self._db.get(Employee, application.employee_id)
        department = self._db.get(Department, employee.department_id) if employee and employee.department_id else None
        waiting = application.status in ("Submitted", "Clarification")
        manager_turn = False
        try:
            self._require_manager(actor, application)
            manager_turn = True
        except (Forbidden, ApiError):
            manager_turn = False
        return LoanRow(
            id=int(application.id),
            application_no=application.application_no,
            employee_id=int(application.employee_id),
            employee_code=employee.employee_code if employee else "—",
            employee_name=_name(employee),
            department=department.name if department else "—",
            request_type=application.request_type,
            purpose=application.purpose,
            amount=application.amount,
            installments=application.installments,
            request_date=application.request_date,
            service_period=_service(employee.date_of_joining if employee else None, date.today()),
            previous_clearance="Cleared" if employee and not self._uncleared(int(employee.id), int(application.id)) else "Open",
            status=self._label(application.status),
            can_review=True,
            can_recommend=waiting and manager_turn,
            can_decide=application.status == "Forwarded" and "ADMIN" in actor.roles,
            can_disburse=application.status == "Approved" and ("ACCOUNTS" in actor.roles or actor.can("hr.salary_component.manage")),
        )

    def _detail(self, actor: CurrentUser, application: LoanApplication) -> LoanDetail:
        base = self._row(actor, application)
        employee = self._db.get(Employee, application.employee_id)
        designation = self._db.get(Designation, employee.designation_id) if employee and employee.designation_id else None
        manager = self._db.get(Employee, application.manager_employee_id) if application.manager_employee_id else None
        attachment = self._db.get(Attachment, application.attachment_id) if application.attachment_id else None
        payroll = {"Active": "Regular payroll", "Notice": "Notice period", "Exited": "Not on payroll"}.get(employee.status if employee else "", "—")
        note = (
            "Manager recommendation is not final approval. The management committee decides a loan. "
            "No interest rate is configured. Repayment, when approved, starts the month after disbursement."
            if application.request_type == "Loan"
            else "No salary-advance policy is configured. This request is shown for review only."
        )
        return LoanDetail(
            **base.model_dump(),
            designation=designation.name if designation else "—",
            date_of_joining=employee.date_of_joining if employee else None,
            employment_type=employee.employee_type if employee else "—",
            payroll_status=payroll,
            manager=_name(manager),
            hierarchy=self._hierarchy(employee) if employee else "—",
            needed_on=application.needed_on,
            remarks=application.remarks or "",
            recommendation=application.recommendation,
            recommendation_note=application.recommendation_note,
            committee_note=application.committee_note,
            disbursement_reference=application.disbursement_reference,
            disbursed_on=application.disbursed_on,
            document_name=attachment.file_name if attachment else None,
            checks=self._checks(application, employee) if employee else [],
            schedule=self._schedule(application),
            history=self._history(int(application.id)),
            policy_note=note,
        )

    def _hierarchy(self, employee: Employee) -> str:
        names = [_name(employee)]
        seen = {int(employee.id)}
        current = employee.reporting_manager_id
        while current and int(current) not in seen and len(names) < 6:
            seen.add(int(current))
            manager = self._db.get(Employee, current)
            if manager is None:
                break
            names.append(_name(manager))
            current = manager.reporting_manager_id
        return " → ".join(names)

    def _label(self, status: str) -> str:
        return {
            "Submitted": "Pending with manager",
            "Clarification": "Clarification",
            "Forwarded": "Forwarded to committee",
            "Approved": "Approved",
            "Rejected": "Rejected",
            "Disbursed": "Disbursed",
        }.get(status, status)

    def _history(self, application_id: int) -> list[LoanHistoryItem]:
        rows = self._db.execute(
            select(StatusHistory, AppUser.username)
            .outerjoin(AppUser, AppUser.id == StatusHistory.changed_by_user_id)
            .where(StatusHistory.entity_type == ENTITY, StatusHistory.entity_id == application_id)
            .order_by(StatusHistory.id)
        ).all()
        return [
            LoanHistoryItem(at=history.changed_at, actor=username or "User", to_status=self._label(history.to_status), remarks=history.remarks or "")
            for history, username in rows
        ]

    def _report_ids(self, manager_id: int) -> set[int]:
        rows = self._db.execute(select(Employee.id, Employee.reporting_manager_id)).all()
        children: dict[int | None, list[int]] = {}
        for employee_id, reports_to in rows:
            children.setdefault(reports_to, []).append(int(employee_id))
        found: set[int] = set()
        stack = list(children.get(manager_id, []))
        while stack:
            current = stack.pop()
            if current in found or current == manager_id:
                continue
            found.add(current)
            stack.extend(children.get(current, []))
        return found

    def _self(self, actor: CurrentUser) -> Employee:
        if actor.employee_id is None:
            raise ApiError("Your login is not linked to an employee.")
        employee = self._db.get(Employee, actor.employee_id)
        if employee is None or not employee.is_active:
            raise ApiError("Your employee record was not found.")
        return employee

    def _store(self, actor: CurrentUser, application_id: int, file_name: str, raw: bytes) -> int:
        content_type = storage.validate_file(file_name, raw)
        clean = storage.clean_file_name(file_name)
        key = storage.store(ENTITY, application_id, clean, raw)
        attachment = Attachment(
            entity_type=ENTITY,
            entity_id=application_id,
            category="Document",
            file_name=clean,
            content_type=content_type,
            file_size_bytes=len(raw),
            s3_key=key,
            is_active=True,
            created_by_user_id=actor.id,
        )
        self._db.add(attachment)
        self._db.flush()
        return int(attachment.id)

    def _log(self, application: LoanApplication, previous: str | None, status: str, actor: CurrentUser, remarks: str) -> None:
        self._db.add(StatusHistory(
            entity_type=ENTITY,
            entity_id=int(application.id),
            from_status=previous,
            to_status=status,
            changed_by_user_id=actor.id,
            changed_at=datetime.now(UTC).replace(tzinfo=None),
            remarks=remarks[:500],
        ))

    def _user_for_employee(self, employee_id: int) -> AppUser | None:
        return self._db.scalar(select(AppUser).where(AppUser.employee_id == employee_id, AppUser.is_active == True))  # noqa: E712

    def _notify_manager(self, application: LoanApplication, manager: Employee | None) -> None:
        if manager is None:
            self._notify_role(application, "HR", f"{application.application_no} has no active reporting manager.")
            return
        self._notify_user(application, self._user_for_employee(int(manager.id)), f"{application.application_no} is waiting for your recommendation.")

    def _notify_role(self, application: LoanApplication, role_code: str, message: str) -> None:
        from trishul_api.db.models import Role, UserRole
        users = self._db.scalars(
            select(AppUser)
            .join(UserRole, UserRole.app_user_id == AppUser.id)
            .join(Role, Role.id == UserRole.role_id)
            .where(Role.code == role_code, UserRole.is_active == True, AppUser.is_active == True)  # noqa: E712
        ).all()
        for user in users:
            self._notify_user(application, user, message)

    def _notify_user(self, application: LoanApplication, user: AppUser | None, message: str) -> None:
        if user is None:
            return
        self._db.add(Notification(
            channel="Email",
            recipient_user_id=int(user.id),
            recipient_address=user.username,
            entity_type=ENTITY,
            entity_id=int(application.id),
            payload=message,
            status="Queued",
        ))
