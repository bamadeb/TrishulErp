"""Employee bank details. HR starts a data drive; the employee submits; HR decides. No payment is sent."""

from __future__ import annotations

import json
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.concurrency import check_row_version
from trishul_api.common.errors import ApiError, NotFound
from trishul_api.common.schemas import Page
from trishul_api.db.models import (
    AppUser,
    Attachment,
    Department,
    Designation,
    Employee,
    EmployeeProfile,
    Notification,
    StatusHistory,
)
from trishul_api.modules.core.documents import storage
from trishul_api.modules.hr.payroll.bank_schemas import (
    BankDecisionWrite,
    BankDetailsWrite,
    BankListItem,
    BankListQuery,
    BankMine,
    BankReminderResult,
    BankReview,
    BankSummary,
)

_EDITABLE = {"Pending Initiation", "Pending Employee Action", "Draft", "Returned for Correction", "Rejected"}
_ENTITY = "hr.employee_profile"
TEST_DATA_REMARK = "TEST DATA. Approved using dummy test data – not a real bank verification."


def is_test_bank(remarks: str | None) -> bool:
    """True when the row was seeded as fictional bank data and is not a real verification."""
    return (remarks or "").startswith("TEST DATA")


def payroll_bank_ready(status: str, remarks: str | None, environment: str) -> bool:
    """Approved details can be used for payroll readiness. Test rows only count in development."""
    if status != "Approved":
        return False
    if is_test_bank(remarks) and environment != "dev":
        return False
    return True


def assert_bank_transfer_allowed(remarks: str | None) -> None:
    """TEST DATA accounts are never written to a bank payment file or sent as a transfer."""
    if is_test_bank(remarks):
        raise ApiError("TEST DATA bank details cannot be used for a bank transfer or a payment file.")


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _mask(account: str | None) -> str | None:
    if not account:
        return None
    tail = account[-4:]
    return f"{'*' * 6}{tail}"


def _name(employee: Employee) -> str:
    return f"{employee.first_name} {employee.last_name or ''}".strip()


def _status(profile: EmployeeProfile | None) -> str:
    if profile is not None and profile.bank_status:
        return profile.bank_status
    if profile is not None and profile.bank_account_no and profile.bank_name and profile.ifsc:
        return "Approved"
    return "Pending Initiation"


class BankDetailsService:
    def __init__(self, db: Session) -> None:
        self._db = db

    def mine(self, actor: CurrentUser) -> BankMine:
        employee = self._own(actor)
        profile = self._profile(int(employee.id))
        proof = self._proof(profile)
        status = _status(profile)
        return BankMine(
            employee_id=int(employee.id),
            employee_code=employee.employee_code,
            full_name=_name(employee),
            department=self._label(Department, employee.department_id),
            designation=self._label(Designation, employee.designation_id),
            status=status,  # type: ignore[arg-type]
            account_holder_name=profile.bank_account_holder if profile else None,
            bank_name=profile.bank_name if profile else None,
            bank_branch=profile.bank_branch if profile else None,
            account_number=profile.bank_account_no if profile else None,
            ifsc=profile.ifsc if profile else None,
            account_type=profile.bank_account_type if profile else None,
            remarks=profile.bank_remarks if profile else None,
            proof_file_name=proof.file_name if proof is not None else None,
            payroll_eligible=_ready(status, profile.bank_remarks if profile else None),
            can_edit=status in _EDITABLE,
            test_data=is_test_bank(profile.bank_remarks) if profile else False,
            row_version=_version(profile),
        )

    def save(self, actor: CurrentUser, data: BankDetailsWrite, expected: bytes | None, submit: bool) -> BankMine:
        employee = self._own(actor)
        profile = self._ensure(employee, actor, expected)
        status = _status(profile)
        if status not in _EDITABLE:
            raise ApiError("These bank details are with HR and cannot be edited.")
        if submit and not data.confirmed:
            raise ApiError("Confirm that the account details are correct before submitting.")
        previous = profile.bank_status
        profile.bank_account_holder = data.account_holder_name
        profile.bank_name = data.bank_name
        profile.bank_branch = data.bank_branch
        profile.bank_account_no = data.account_number
        profile.ifsc = data.ifsc
        profile.bank_account_type = data.account_type
        profile.updated_by_user_id = actor.id
        if submit:
            profile.bank_status = "To Be Reviewed"
            profile.bank_submitted_at = _now()
            profile.bank_remarks = None
            self._history(profile, previous, "To Be Reviewed", actor.id, "Submitted")
        else:
            profile.bank_status = "Draft"
            self._history(profile, previous, "Draft", actor.id, "Draft saved")
        self._db.commit()
        return self.mine(actor)

    def upload_proof(self, actor: CurrentUser, file_name: str, raw: bytes) -> BankMine:
        employee = self._own(actor)
        profile = self._profile(int(employee.id)) or self._blank(employee, actor)
        if _status(profile) not in _EDITABLE:
            raise ApiError("These bank details are with HR and cannot be edited.")
        content_type = storage.validate_file(file_name, raw)
        if content_type not in {"application/pdf", "image/jpeg", "image/png"}:
            raise ApiError("Upload a PDF, JPG or PNG of the cancelled cheque or bank proof.")
        clean = storage.clean_file_name(file_name)
        key = storage.store(_ENTITY, int(profile.id), clean, raw)
        attachment = Attachment(
            entity_type=_ENTITY,
            entity_id=int(profile.id),
            category="Document",
            file_name=clean,
            content_type=content_type,
            file_size_bytes=len(raw),
            s3_key=key,
            created_by_user_id=actor.id,
            is_active=True,
        )
        self._db.add(attachment)
        self._db.flush()
        profile.bank_proof_attachment_id = int(attachment.id)
        profile.updated_by_user_id = actor.id
        self._db.commit()
        return self.mine(actor)

    def summary(self) -> BankSummary:
        rows = self._rows()
        counts = {name: 0 for name in (
            "Pending Initiation",
            "Pending Employee Action",
            "Draft",
            "To Be Reviewed",
            "Returned for Correction",
            "Approved",
            "Rejected",
        )}
        for _employee, profile in rows:
            counts[_status(profile)] = counts.get(_status(profile), 0) + 1
        return BankSummary(
            employees=len(rows),
            pending_initiation=counts["Pending Initiation"],
            pending_employee_action=counts["Pending Employee Action"] + counts["Draft"] + counts["Returned for Correction"],
            to_be_reviewed=counts["To Be Reviewed"],
            approved=counts["Approved"],
            rejected=counts["Rejected"],
        )

    def list_details(self, query: BankListQuery) -> Page[BankListItem]:
        matched = []
        for employee, profile in self._rows():
            status = _status(profile)
            if query.status is not None and status != query.status:
                if not (query.status == "Pending Employee Action" and status in {"Draft", "Returned for Correction"}):
                    continue
            if query.department_id is not None and employee.department_id != query.department_id:
                continue
            if query.search:
                term = query.search.strip().lower()
                haystack = " ".join(
                    part.lower()
                    for part in (employee.employee_code, _name(employee), self._label(Department, employee.department_id) or "")
                    if part
                )
                if term not in haystack:
                    continue
            matched.append((employee, profile, status))
        start = (query.page - 1) * query.page_size
        page = matched[start : start + query.page_size]
        return Page(
            items=[
                BankListItem(
                    employee_id=int(employee.id),
                    employee_code=employee.employee_code,
                    full_name=_name(employee),
                    department=self._label(Department, employee.department_id),
                    designation=self._label(Designation, employee.designation_id),
                    bank_name=profile.bank_name if profile else None,
                    account_number_masked=_mask(profile.bank_account_no) if profile else None,
                    ifsc=profile.ifsc if profile else None,
                    account_type=profile.bank_account_type if profile else None,
                    submitted_at=profile.bank_submitted_at if profile else None,
                    status=status,  # type: ignore[arg-type]
                    test_data=is_test_bank(profile.bank_remarks) if profile else False,
                )
                for employee, profile, status in page
            ],
            total=len(matched),
            page=query.page,
            page_size=query.page_size,
        )

    def review(self, employee_id: int, actor: CurrentUser) -> BankReview:
        employee, profile = self._pair(employee_id)
        status = _status(profile)
        proof = self._proof(profile)
        return BankReview(
            employee_id=int(employee.id),
            employee_code=employee.employee_code,
            full_name=_name(employee),
            department=self._label(Department, employee.department_id),
            designation=self._label(Designation, employee.designation_id),
            status=status,  # type: ignore[arg-type]
            account_holder_name=profile.bank_account_holder if profile else None,
            bank_name=profile.bank_name if profile else None,
            bank_branch=profile.bank_branch if profile else None,
            account_number_masked=_mask(profile.bank_account_no) if profile else None,
            ifsc=profile.ifsc if profile else None,
            account_type=profile.bank_account_type if profile else None,
            remarks=profile.bank_remarks if profile else None,
            proof_file_name=proof.file_name if proof is not None else None,
            submitted_at=profile.bank_submitted_at if profile else None,
            payroll_eligible=_ready(status, profile.bank_remarks if profile else None),
            can_decide=status == "To Be Reviewed" and actor.can("hr.salary_component.manage", "core.employee.manage"),
            test_data=is_test_bank(profile.bank_remarks) if profile else False,
        )

    def proof(self, employee_id: int, actor: CurrentUser) -> tuple[str, str, bytes]:
        if actor.employee_id != employee_id and not actor.can(
            "hr.salary_component.view", "hr.salary_component.manage", "core.employee.view", "core.employee.manage"
        ):
            raise NotFound("Bank proof was not found.")
        _employee, profile = self._pair(employee_id)
        attachment = self._proof(profile)
        if attachment is None:
            raise NotFound("Bank proof was not found.")
        raw = storage.read(attachment.s3_key)
        if raw is None:
            raise NotFound("Bank proof was not found.")
        return attachment.file_name, attachment.content_type or "application/octet-stream", raw

    def initiate(self, actor: CurrentUser) -> BankSummary:
        started = 0
        for employee, profile in self._rows():
            if _status(profile) != "Pending Initiation":
                continue
            profile = profile or self._blank(employee, actor)
            profile.bank_status = "Pending Employee Action"
            profile.bank_initiated_at = _now()
            profile.updated_by_user_id = actor.id
            self._history(profile, None, "Pending Employee Action", actor.id, "Data drive started")
            self._notify(employee, "Please submit your bank details for payroll.")
            started += 1
        if started == 0:
            raise ApiError("Every employee already has a bank-details request.")
        self._db.commit()
        return self.summary()

    def decide(self, employee_id: int, actor: CurrentUser, data: BankDecisionWrite) -> BankReview:
        _employee, profile = self._pair(employee_id)
        if profile is None or profile.bank_status != "To Be Reviewed":
            raise ApiError("These bank details are not waiting for review.")
        remarks = (data.remarks or "").strip() or None
        if data.action != "approve" and remarks is None:
            raise ApiError("Enter the reason.", errors={"remarks": ["Remarks are required."]})
        previous = profile.bank_status
        if data.action == "approve":
            profile.bank_status = "Approved"
        elif data.action == "reject":
            profile.bank_status = "Rejected"
        else:
            profile.bank_status = "Returned for Correction"
        profile.bank_remarks = remarks
        profile.bank_decided_at = _now()
        profile.bank_decided_by_user_id = actor.id
        profile.updated_by_user_id = actor.id
        self._history(profile, previous, profile.bank_status, actor.id, remarks)
        self._db.commit()
        return self.review(employee_id, actor)

    def remind(self, actor: CurrentUser) -> BankReminderResult:
        queued = 0
        for employee, profile in self._rows():
            if _status(profile) not in {"Pending Employee Action", "Draft", "Returned for Correction"}:
                continue
            self._notify(employee, "Reminder: submit your bank details so payroll can use them.")
            queued += 1
        if queued:
            self._db.commit()
        return BankReminderResult(queued=queued)

    def _own(self, actor: CurrentUser) -> Employee:
        if actor.employee_id is None:
            raise ApiError("Your login is not linked to an employee.")
        employee = self._db.get(Employee, actor.employee_id)
        if employee is None or not employee.is_active:
            raise NotFound("Employee not found.")
        return employee

    def _profile(self, employee_id: int) -> EmployeeProfile | None:
        return self._db.scalar(select(EmployeeProfile).where(EmployeeProfile.employee_id == employee_id))

    def _ensure(self, employee: Employee, actor: CurrentUser, expected: bytes | None) -> EmployeeProfile:
        profile = self._profile(int(employee.id))
        if profile is None:
            if expected is not None:
                raise ApiError("Reload the bank details before saving.")
            return self._blank(employee, actor)
        if expected is None:
            raise ApiError("Reload the bank details before saving.")
        check_row_version(profile.row_version, expected)
        return profile

    def _blank(self, employee: Employee, actor: CurrentUser) -> EmployeeProfile:
        profile = EmployeeProfile(
            employee_id=int(employee.id),
            tax_regime="New",
            is_pf_applicable=False,
            is_esi_applicable=False,
            created_by_user_id=actor.id,
            is_active=True,
        )
        self._db.add(profile)
        self._db.flush()
        return profile

    def _pair(self, employee_id: int) -> tuple[Employee, EmployeeProfile | None]:
        employee = self._db.scalar(
            select(Employee).where(Employee.id == employee_id, Employee.is_active == True)  # noqa: E712
        )
        if employee is None:
            raise NotFound("Employee not found.")
        return employee, self._profile(employee_id)

    def _rows(self) -> list[tuple[Employee, EmployeeProfile | None]]:
        employees = self._db.scalars(
            select(Employee).where(Employee.is_active == True).order_by(Employee.employee_code)  # noqa: E712
        ).all()
        profiles = {
            int(row.employee_id): row
            for row in self._db.scalars(select(EmployeeProfile)).all()
        }
        return [(employee, profiles.get(int(employee.id))) for employee in employees]

    def _label(self, model: type[Department] | type[Designation], row_id: int | None) -> str | None:
        if row_id is None:
            return None
        return self._db.scalar(select(model.name).where(model.id == row_id))

    def _proof(self, profile: EmployeeProfile | None) -> Attachment | None:
        if profile is None or profile.bank_proof_attachment_id is None:
            return None
        return self._db.get(Attachment, profile.bank_proof_attachment_id)

    def _history(
        self, profile: EmployeeProfile, previous: str | None, status: str, user_id: int, remarks: str | None
    ) -> None:
        self._db.add(
            StatusHistory(
                entity_type=_ENTITY,
                entity_id=int(profile.id),
                from_status=previous,
                to_status=status,
                changed_by_user_id=user_id,
                changed_at=_now(),
                remarks=(remarks or "")[:500] or None,
            )
        )

    def _notify(self, employee: Employee, message: str) -> None:
        recipient = self._db.scalar(select(AppUser.id).where(AppUser.employee_id == employee.id, AppUser.is_active == True))  # noqa: E712
        if recipient is None:
            return
        self._db.add(
            Notification(
                channel="Push",
                recipient_user_id=int(recipient),
                entity_type=_ENTITY,
                entity_id=int(employee.id),
                payload=json.dumps({"message": message}, separators=(",", ":")),
                status="Queued",
            )
        )


def _ready(status: str, remarks: str | None) -> bool:
    from trishul_api.config import get_settings

    return payroll_bank_ready(status, remarks, get_settings().environment)


def _version(profile: EmployeeProfile | None) -> str | None:
    if profile is None or profile.row_version is None:
        return None
    import base64

    return base64.b64encode(profile.row_version).decode("ascii")
