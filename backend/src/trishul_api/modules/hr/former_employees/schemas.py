from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, Page

ExitReasonCode = Literal["Resigned", "Terminated", "Retired"]
RehireStatus = Literal["Pending", "Approved", "Rejected"]
RehireStage = Literal["HodApproval", "HrApproval", "Completed"]


class FormerEmployeeQuery(ApiModel):
    page: int = Field(1, ge=1)
    page_size: int = Field(10, ge=1, le=200)
    sort: str | None = Field(None, max_length=40)
    search: str | None = Field(None, max_length=100)
    exit_reason: ExitReasonCode | None = None
    department_id: int | None = None
    exit_year: int | None = Field(None, ge=1990, le=2100)


class FormerEmployeeCounts(ApiModel):
    total: int
    resigned: int
    terminated: int
    retired: int


class FormerEmployeeRow(ApiModel):
    id: int
    employee_code: str
    full_name: str
    department_id: int | None
    department: str | None
    designation_id: int | None
    designation: str | None
    date_of_joining: date | None
    last_working_date: date | None
    exit_reason: str | None
    rehire_eligible: bool
    rehire_status: str
    status: str
    rehire_request_id: int | None = None
    exit_history_id: int | None


class FormerEmployeePage(Page[FormerEmployeeRow]):
    counts: FormerEmployeeCounts
    departments: list["DepartmentChoice"]
    exit_years: list[int]


class DepartmentChoice(ApiModel):
    id: int
    name: str


class ExitHistoryItem(ApiModel):
    id: int
    event_type: str
    effective_date: date
    remarks: str | None = None
    rehire_eligible: bool | None = None


class EmployeeDocumentItem(ApiModel):
    id: int
    file_name: str


class FormerEmployeeDetail(FormerEmployeeRow):
    exit_recorded_on: date | None = None
    remarks: str | None = None
    reporting_manager_name: str | None = None
    history: list[ExitHistoryItem]
    documents: list[EmployeeDocumentItem]


class ManagerChoice(ApiModel):
    id: int
    employee_code: str
    full_name: str


class DepartmentHod(ApiModel):
    department_id: int
    department: str
    hod_employee_id: int | None = None
    hod_employee_code: str | None = None
    hod_name: str | None = None


class RehireInitiate(InputModel):
    proposed_joining_date: date
    department_id: int
    designation_id: int
    reporting_manager_id: int | None = None
    annual_ctc: Decimal = Field(gt=0)
    monthly_gross: Decimal = Field(gt=0)


class RehireDecision(InputModel):
    remarks: str | None = Field(None, max_length=500)


class RehireApprovalItem(ApiModel):
    stage: Literal["HodApproval", "HrApproval"]
    approver_employee_id: int | None = None
    approver_user_id: int | None = None
    approver_name: str | None = None
    approver_role: Literal["HOD", "HR"]
    status: Literal["Waiting", "Pending", "Approved", "Rejected", "Cancelled"]
    decided_at: datetime | None = None
    remarks: str | None = None


class RehireRequestRow(ApiModel):
    id: int
    employee_id: int
    employee_code: str
    full_name: str
    previous_exit_reason: str | None
    request_date: date
    proposed_joining_date: date
    department: str | None
    designation: str | None
    initiated_by: str | None
    status: RehireStatus
    stage: RehireStage
    department_id: int
    hod_employee_id: int | None = None
    hod_name: str | None = None
    hr_approver_employee_id: int | None = None
    hr_approver_user_id: int | None = None
    hr_approver_name: str | None = None
    pending_with: str
    pending_with_employee_id: int | None = None
    pending_with_role: Literal["HOD", "HR"] | None = None
    previous_department: str | None = None
    can_decide: bool = False
    activated: bool = False
    annual_ctc: Decimal
    monthly_gross: Decimal


class RehireRequestDetail(RehireRequestRow):
    reporting_manager_name: str | None = None
    documents: list[EmployeeDocumentItem]
    previous_designation: str | None = None
    last_working_date: date | None = None
    hod_remarks: str | None = None
    decision_remarks: str | None = None
    approval_history: list[RehireApprovalItem] = []


class RehireRequestPage(Page[RehireRequestRow]):
    pass


FormerEmployeePage.model_rebuild()
