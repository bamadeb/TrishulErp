from datetime import date, datetime
from typing import Literal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, PageQuery

TransferType = Literal["Inter-Department", "Inter-Location", "Inter-Plant", "Inter-Company"]
TransferStatus = Literal["Draft", "Pending", "Approved", "Rejected", "Completed"]
TransferStage = Literal["Draft", "HodApproval", "HrApproval", "Scheduled", "Completed"]
TransferDisplayStatus = Literal[
    "Draft",
    "Pending HOD",
    "HR Verification",
    "Approved",
    "Scheduled",
    "Completed",
    "Rejected",
]


class TransferQuery(PageQuery):
    status: str | None = None
    transfer_type: TransferType | None = None
    department_id: int | None = None
    branch_id: int | None = None
    financial_year: str | None = None
    from_date: date | None = None
    to_date: date | None = None
    pending_only: bool = False
    history_only: bool = False


class TransferWrite(InputModel):
    employee_id: int
    transfer_type: TransferType
    to_company_id: int | None = None
    to_branch_id: int | None = None
    to_department_id: int | None = None
    to_designation_id: int | None = None
    to_manager_id: int | None = None
    effective_date: date
    reason: str | None = Field(None, max_length=200)
    remarks: str | None = Field(None, max_length=500)
    submit: bool = False


class TransferDecision(InputModel):
    remarks: str | None = Field(None, max_length=500)


class TransferEmployee(ApiModel):
    id: int
    employee_code: str
    full_name: str
    company_id: int
    company: str | None = None
    branch_id: int
    branch: str | None = None
    department_id: int | None = None
    department: str | None = None
    designation_id: int | None = None
    designation: str | None = None
    reporting_manager_id: int | None = None
    reporting_manager: str | None = None
    date_of_joining: date | None = None
    status: str


class TransferChoice(ApiModel):
    id: int
    name: str
    department_id: int | None = None


class TransferApprovalItem(ApiModel):
    stage: Literal["HodApproval", "HrApproval"]
    approver_employee_id: int | None = None
    approver_name: str | None = None
    approver_role: Literal["HOD", "HR"]
    status: str
    decided_at: datetime | None = None
    remarks: str | None = None


class TransferRow(ApiModel):
    id: int
    transfer_no: str
    employee_id: int
    employee_code: str
    employee_name: str
    transfer_type: TransferType
    from_department: str | None = None
    to_department: str | None = None
    from_branch: str | None = None
    to_branch: str | None = None
    from_designation: str | None = None
    to_designation: str | None = None
    effective_date: date
    status: TransferStatus
    stage: TransferStage
    display_status: TransferDisplayStatus
    requested_at: datetime
    order_no: str | None = None
    can_decide: bool = False


class TransferDetail(TransferRow):
    from_company_id: int | None = None
    to_company_id: int | None = None
    from_company: str | None = None
    to_company: str | None = None
    from_branch_id: int | None = None
    to_branch_id: int | None = None
    from_department_id: int | None = None
    to_department_id: int | None = None
    from_designation_id: int | None = None
    to_designation_id: int | None = None
    from_manager_id: int | None = None
    to_manager_id: int | None = None
    from_manager: str | None = None
    to_manager: str | None = None
    reason: str | None = None
    remarks: str | None = None
    decision_remarks: str | None = None
    initiated_by: str | None = None
    hod_name: str | None = None
    completed_at: datetime | None = None
    employee: TransferEmployee
    approval_history: list[TransferApprovalItem]


class TransferPage(ApiModel):
    items: list[TransferRow]
    total: int
    page: int
    page_size: int
    counts: dict[str, int]


class TransferDashboard(ApiModel):
    financial_year: str
    financial_years: list[str]
    total: int
    pending: int
    approved: int
    rejected: int
    scheduled: int
    completed_this_month: int
    trend: list[dict[str, int | str]]
    by_type: list[dict[str, int | str]]


class TransferLookups(ApiModel):
    employees: list[TransferEmployee]
    companies: list[TransferChoice]
    branches: list[TransferChoice]
    departments: list[TransferChoice]
    designations: list[TransferChoice]
    managers: list[TransferChoice]


class TransferReport(ApiModel):
    total: int
    by_status: list[dict[str, int | str]]
    by_type: list[dict[str, int | str]]
    by_department: list[dict[str, int | str]]
    items: list[TransferRow]
