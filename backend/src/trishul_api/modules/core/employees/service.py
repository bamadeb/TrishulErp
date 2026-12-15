"""Employee master management (core.employee): list, view, add and update.

core.employee is a plain table (not Audited), so created_by_user_id / updated_by_user_id are set here.
Employee code and mobile are unique in the database; this checks them up front for clear errors and still
catches a concurrent duplicate on commit.
"""

from datetime import UTC, date, datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.concurrency import check_row_version
from trishul_api.common.errors import AlreadyExists, ApiError, NotFound
from trishul_api.db.models import (
    Attachment,
    Branch,
    Company,
    Department,
    Designation,
    Employee,
    EmployeeProfile,
    EmploymentHistory,
)
from trishul_api.modules.core.employees.codes import allocate_employee_code
from trishul_api.modules.core.employees.photos import data_url, decode_photo, read_photo, store_photo
from trishul_api.modules.core.employees.repository import EmployeeRepository
from trishul_api.modules.core.employees.schemas import (
    EmployeeCreate,
    EmployeeDetail,
    EmployeeUpdate,
    EmploymentConfirm,
    EmploymentEvent,
)

_DUPLICATE = "Another employee already has this code or mobile number."
# Fields copied straight from the request to the row (code and mobile are handled separately for uniqueness).
_PLAIN_FIELDS = (
    "first_name",
    "last_name",
    "company_id",
    "branch_id",
    "department_id",
    "designation_id",
    "reporting_manager_id",
    "employee_type",
    "status",
    "date_of_joining",
    "date_of_exit",
    "mobile_platform",
)
_PROFILE_FIELDS = (
    "date_of_birth",
    "gender",
    "personal_email",
    "current_address",
    "permanent_address",
    "emergency_contact_name",
    "emergency_contact_phone",
)


class EmployeeService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._repo = EmployeeRepository(db)

    def get(self, employee_id: int) -> EmployeeDetail:
        self._require(employee_id)
        return self._detail(employee_id)

    def create(self, actor: CurrentUser, data: EmployeeCreate) -> EmployeeDetail:
        if data.mobile:
            self._check_unique_mobile(data.mobile, None)
        self._check_references(data, employee_id=None)
        code = allocate_employee_code(self._db, data.company_id)

        employee = Employee(
            employee_code=code,
            mobile=data.mobile,
            email=str(data.email) if data.email else None,
            created_by_user_id=actor.id,
            **{field: getattr(data, field) for field in _PLAIN_FIELDS},
        )
        self._repo.add(employee)
        self._repo.flush()
        self._write_profile(employee.id, data, actor, create=True)
        self._store_photo(employee.id, data.photo, actor)
        self._sync_leave_accounts(employee.id, actor.id)
        new_id = self._save(employee)
        return self._detail(new_id)

    def update(
        self, actor: CurrentUser, employee_id: int, expected_row_version: bytes, data: EmployeeUpdate
    ) -> EmployeeDetail:
        employee = self._require(employee_id)
        check_row_version(employee.row_version, expected_row_version)
        changed = data.model_fields_set

        if "employee_code" in changed and data.employee_code and data.employee_code.strip() != employee.employee_code:
            raise ApiError("Employee codes are assigned by the company and cannot be changed.")
        if "mobile" in changed:
            if data.mobile:
                self._check_unique_mobile(data.mobile, employee.id)
            employee.mobile = data.mobile
        if "email" in changed:
            employee.email = str(data.email) if data.email else None
        self._check_references(data, employee_id=employee.id)
        previous_designation = employee.designation_id
        for field in _PLAIN_FIELDS:
            if field in changed:
                setattr(employee, field, getattr(data, field))
        if "designation_id" in changed and employee.designation_id != previous_designation:
            self._record_designation(employee.id, previous_designation, employee.designation_id, actor)

        self._write_profile(employee.id, data, actor, create=False)
        if "photo" in changed and data.photo:
            self._store_photo(employee.id, data.photo, actor)
        self._touch(employee, actor)
        self._save(employee)
        return self._detail(employee_id)

    def deactivate(self, actor: CurrentUser, employee_id: int) -> EmployeeDetail:
        employee = self._require(employee_id)
        if employee.is_active:
            if self._repo.active_login_exists(employee.id):
                raise ApiError("This employee has an active sign-in account. Deactivate the user first.")
            employee.is_active = False
            self._touch(employee, actor)
            self._db.commit()
        return self._detail(employee_id)

    def employment_history(self, employee_id: int) -> list[EmploymentEvent]:
        self._require(employee_id)
        return self._repo.employment_history(employee_id)

    def confirm(self, actor: CurrentUser, employee_id: int, data: EmploymentConfirm) -> EmploymentEvent:
        self._require(employee_id)
        existing = self._repo.confirmation_date(employee_id)
        if existing is not None:
            raise AlreadyExists(f"This employee is already confirmed on {existing.isoformat()}.")
        remarks = (data.remarks or "").strip() or None
        row = EmploymentHistory(
            employee_id=employee_id,
            event_type="Confirmed",
            effective_date=data.effective_date,
            remarks=remarks,
            created_by_user_id=actor.id,
            is_active=True,
        )
        self._repo.add(row)
        self._repo.flush()
        self._sync_leave_accounts(employee_id, actor.id)
        self._db.commit()
        self._db.refresh(row)
        return EmploymentEvent(
            id=row.id,
            event_type=row.event_type,
            effective_date=row.effective_date,
            remarks=row.remarks,
        )

    def activate(self, actor: CurrentUser, employee_id: int) -> EmployeeDetail:
        employee = self._require(employee_id)
        if not employee.is_active:
            employee.is_active = True
            self._touch(employee, actor)
            self._db.commit()
        return self._detail(employee_id)

    # ------------------------------------------------------------------ helpers

    def _sync_leave_accounts(self, employee_id: int, actor_user_id: int) -> None:
        """Assign matching leave policy and initialise balances when the employee is eligible."""
        from trishul_api.modules.hr.leave.employee_leave_init import sync_employee_leave_accounts

        sync_employee_leave_accounts(self._db, employee_id, actor_user_id=actor_user_id)

    def _require(self, employee_id: int) -> Employee:
        employee = self._repo.get(employee_id)
        if employee is None:
            raise NotFound("Employee not found.")
        return employee

    def _detail(self, employee_id: int) -> EmployeeDetail:
        row = dict(self._repo.detail_row(employee_id))
        row["photo"] = self._photo_url(employee_id)
        return EmployeeDetail.model_validate(row)

    def _store_photo(self, employee_id: int, photo: str | None, actor: CurrentUser) -> None:
        if not photo:
            return
        raw, content_type = decode_photo(photo)
        key = store_photo(employee_id, raw)
        self._repo.retire_photos(employee_id)
        self._repo.add(
            Attachment(
                entity_type="core.employee",
                entity_id=employee_id,
                category="Photo",
                file_name="photo.jpg",
                content_type=content_type,
                file_size_bytes=len(raw),
                s3_key=key,
                created_by_user_id=actor.id,
                is_active=True,
                verification_status="Not required",
            )
        )

    def _photo_url(self, employee_id: int) -> str | None:
        photo = self._repo.latest_photo(employee_id)
        if photo is None:
            return None
        raw = read_photo(photo.s3_key)
        if raw is None:
            return None
        return data_url(photo.content_type or "image/jpeg", raw)

    def _save(self, employee: Employee) -> int:
        try:
            self._repo.flush()
            employee_id = employee.id
            self._db.commit()
        except IntegrityError as error:
            self._db.rollback()
            raise AlreadyExists(_DUPLICATE) from error
        return employee_id

    def _check_unique_code(self, code: str, employee_id: int | None) -> None:
        owner = self._repo.code_owner(code)
        if owner is not None and owner != employee_id:
            raise AlreadyExists(f"Employee code '{code}' is already in use.")

    def _check_unique_mobile(self, mobile: str, employee_id: int | None) -> None:
        owner = self._repo.mobile_owner(mobile)
        if owner is not None and owner != employee_id:
            raise AlreadyExists(f"Mobile number '{mobile}' is already used by another employee.")

    def _check_references(self, data: EmployeeCreate | EmployeeUpdate, *, employee_id: int | None) -> None:
        changed = data.model_fields_set
        errors: dict[str, list[str]] = {}
        checks = (
            ("company_id", "companyId", Company),
            ("branch_id", "branchId", Branch),
            ("department_id", "departmentId", Department),
            ("designation_id", "designationId", Designation),
        )
        for field, key, model in checks:
            value = getattr(data, field)
            if field in changed and value is not None and self._repo.missing(model, [value]):
                errors[key] = [f"Unknown or inactive {field[:-3].replace('_', ' ')} {value}"]

        manager_id = data.reporting_manager_id
        if "reporting_manager_id" in changed and manager_id is not None:
            if manager_id == employee_id:
                errors["reportingManagerId"] = ["An employee cannot report to themselves."]
            elif self._repo.missing(Employee, [manager_id]):
                errors["reportingManagerId"] = [f"Unknown or inactive employee {manager_id}"]
        if errors:
            raise ApiError("Some of the selected references don't exist.", errors=errors)

    @staticmethod
    def _touch(employee: Employee, actor: CurrentUser) -> None:
        employee.updated_at = datetime.now(UTC).replace(tzinfo=None)
        employee.updated_by_user_id = actor.id

    def _record_designation(
        self, employee_id: int, previous_id: int | None, next_id: int | None, actor: CurrentUser
    ) -> None:
        """Keep the previous designation on hr.employment_history. Salary rows are left as saved."""
        previous_grade = self._repo.designation_grade(previous_id) or "none"
        next_grade = self._repo.designation_grade(next_id) or "none"
        self._repo.add(
            EmploymentHistory(
                employee_id=employee_id,
                event_type="Promoted",
                effective_date=date.today(),
                from_designation_id=previous_id,
                to_designation_id=next_id,
                remarks=f"Grade {previous_grade} to {next_grade}.",
                created_by_user_id=actor.id,
                is_active=True,
            )
        )

    def _write_profile(
        self, employee_id: int, data: EmployeeCreate | EmployeeUpdate, actor: CurrentUser, *, create: bool
    ) -> None:
        """Personal details live on hr.employee_profile, one row per employee."""
        changed = data.model_fields_set
        sent = [field for field in _PROFILE_FIELDS if field in changed]
        if not create and not sent:
            return
        profile = self._repo.profile(employee_id)
        if profile is None:
            profile = EmployeeProfile(employee_id=employee_id, created_by_user_id=actor.id)
            self._repo.add(profile)
        for field in sent:
            value = getattr(data, field)
            if field == "personal_email":
                value = str(value) if value else None
            setattr(profile, field, value)
        if not create:
            profile.updated_at = datetime.now(UTC).replace(tzinfo=None)
            profile.updated_by_user_id = actor.id
