from datetime import date
from typing import Literal

from pydantic import EmailStr, Field, computed_field

from trishul_api.common.schemas import MOBILE_PATTERN, ApiModel, InputModel, Page, PageQuery, RowVersion, UtcDateTime
from trishul_api.db.models.generated.core import EmployeeEmployeeType, EmployeeMobilePlatform, EmployeeStatus
from trishul_api.db.models.generated.hr import EmployeeProfileGender, EmploymentHistoryEventType

EmployeeStatusFilter = Literal["active", "inactive", "all"]
EmployeeLifecycle = Literal["all", "active", "employed", "probation", "notice", "exited", "archived"]


class EmployeeQuery(PageQuery):
    status: EmployeeStatusFilter = "active"
    lifecycle: EmployeeLifecycle | None = None
    branch_id: int | None = None
    department_id: int | None = None
    designation_id: int | None = None
    employee_type: EmployeeEmployeeType | None = None


class EmployeeCounts(ApiModel):
    """Totals for the overview cards. Confirmed and probation use the confirmation date."""

    all_employees: int
    active: int
    confirmed: int
    probation: int
    notice: int
    exited: int
    archived: int


class EmployeeListItem(ApiModel):
    id: int
    employee_code: str
    first_name: str
    last_name: str | None
    mobile: str | None
    email: str | None
    branch_id: int
    branch_name: str | None
    company_name: str | None = None
    department_id: int | None
    department: str | None
    designation_id: int | None
    designation: str | None
    grade: str | None = None
    employee_type: EmployeeEmployeeType
    status: EmployeeStatus
    is_active: bool
    date_of_joining: date | None = None
    confirmation_date: date | None = None
    reporting_manager_name: str | None = None
    gender: EmployeeProfileGender | None = None
    date_of_birth: date | None = None
    user_id: int | None = Field(description="The sign-in account linked to this employee, if any.")
    created_at: UtcDateTime

    @computed_field  # type: ignore[prop-decorator]
    @property
    def full_name(self) -> str:
        return " ".join(part for part in (self.first_name, self.last_name) if part)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def has_login(self) -> bool:
        return self.user_id is not None


class EmployeeDirectoryPage(Page[EmployeeListItem]):
    counts: EmployeeCounts


class EmployeeDetail(EmployeeListItem):
    company_id: int
    company_name: str | None
    reporting_manager_id: int | None
    reporting_manager_name: str | None
    date_of_joining: date | None
    date_of_exit: date | None
    mobile_platform: EmployeeMobilePlatform | None
    personal_email: str | None = None
    current_address: str | None = None
    permanent_address: str | None = None
    emergency_contact_name: str | None = None
    emergency_contact_phone: str | None = None
    photo: str | None = None
    aadhaar_masked: str | None = None
    pan_masked: str | None = None
    aadhaar_number: str | None = Field(None, description="Full Aadhaar. Returned only to employee managers.")
    pan_number: str | None = Field(None, description="Full PAN. Returned only to employee managers.")
    row_version: RowVersion


class EmployeeCreate(InputModel):
    employee_code: str | None = Field(
        None,
        max_length=20,
        description="Ignored. The server assigns the company sequence when the employee is saved.",
    )
    first_name: str = Field(min_length=1, max_length=60)
    last_name: str | None = Field(None, max_length=60)
    mobile: str = Field(pattern=MOBILE_PATTERN, description="Unique 10-digit mobile number.")
    email: EmailStr = Field(max_length=120, description="Work email.")
    company_id: int
    branch_id: int
    department_id: int | None = None
    designation_id: int
    reporting_manager_id: int | None = None
    employee_type: EmployeeEmployeeType
    status: EmployeeStatus
    date_of_joining: date
    date_of_exit: date | None = None
    mobile_platform: EmployeeMobilePlatform
    date_of_birth: date
    gender: EmployeeProfileGender
    personal_email: EmailStr | None = Field(None, max_length=120)
    current_address: str | None = Field(None, max_length=500)
    permanent_address: str | None = Field(None, max_length=500)
    emergency_contact_name: str | None = Field(None, max_length=100)
    emergency_contact_phone: str | None = Field(None, pattern=MOBILE_PATTERN)
    photo: str | None = Field(None, max_length=2_000_000, description="JPG or PNG data URL. Stored as core.attachment.")
    aadhaar_number: str = Field(min_length=12, max_length=14, description="12-digit Aadhaar number.")
    pan_number: str = Field(min_length=10, max_length=10, description="10-character PAN.")


class EmployeeUpdate(InputModel):
    """Only the fields sent are changed."""

    employee_code: str | None = Field(None, min_length=1, max_length=20)
    first_name: str | None = Field(None, min_length=1, max_length=60)
    last_name: str | None = Field(None, max_length=60)
    mobile: str | None = Field(None, pattern=MOBILE_PATTERN)
    email: EmailStr | None = Field(None, max_length=120)
    company_id: int | None = None
    branch_id: int | None = None
    department_id: int | None = None
    designation_id: int | None = None
    reporting_manager_id: int | None = None
    employee_type: EmployeeEmployeeType | None = None
    status: EmployeeStatus | None = None
    date_of_joining: date | None = None
    date_of_exit: date | None = None
    mobile_platform: EmployeeMobilePlatform | None = None
    date_of_birth: date | None = None
    gender: EmployeeProfileGender | None = None
    personal_email: EmailStr | None = Field(None, max_length=120)
    current_address: str | None = Field(None, max_length=500)
    permanent_address: str | None = Field(None, max_length=500)
    emergency_contact_name: str | None = Field(None, max_length=100)
    emergency_contact_phone: str | None = Field(None, pattern=MOBILE_PATTERN)
    photo: str | None = Field(None, max_length=2_000_000, description="JPG or PNG data URL. Stored as core.attachment.")
    aadhaar_number: str | None = Field(None, min_length=12, max_length=14)
    pan_number: str | None = Field(None, min_length=10, max_length=10)


class EmployeeCodePreview(ApiModel):
    company_id: int
    employee_code: str


class EmployeeUniquenessCheck(InputModel):
    """Live duplicate check for the employee form. Values are not stored."""

    mobile: str | None = None
    email: str | None = None
    aadhaar_number: str | None = Field(None, max_length=14)
    pan_number: str | None = Field(None, max_length=10)
    employee_id: int | None = Field(None, description="Current employee, excluded from the check.")


class EmployeeUniquenessResult(ApiModel):
    mobile_taken: bool = False
    email_taken: bool = False
    aadhaar_taken: bool = False
    pan_taken: bool = False


class CompanyOption(ApiModel):
    id: int
    name: str


class DepartmentOption(ApiModel):
    id: int
    code: str
    name: str


class DesignationOption(ApiModel):
    id: int
    code: str
    name: str
    department_id: int | None
    grade: str | None = None


class EmploymentEvent(ApiModel):
    """One row of hr.employment_history. Years in service are not stored; the screen calculates them."""

    id: int
    event_type: EmploymentHistoryEventType
    effective_date: date
    remarks: str | None = None


class EmploymentConfirm(InputModel):
    """Records one Confirmed event. Leave can be applied on or after this date."""

    effective_date: date
    remarks: str | None = Field(None, max_length=500)
