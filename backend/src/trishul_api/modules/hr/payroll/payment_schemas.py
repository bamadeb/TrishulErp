"""Bank payment requests and responses. JSON is camelCase. Amounts come from the payslip."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel

PaymentMethod = Literal["Bank File", "Manual"]
FileType = Literal["NPCI / NEFT"]
PaymentStatus = Literal["Draft", "Pending", "Processing", "Success", "Failed", "Returned", "Eligible", "Ready for Payment", "Excluded"]
PaymentTab = Literal["processing", "history", "failed", "reconciliation"]


class PaymentQuery(ApiModel):
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=50, alias="pageSize")
    search: str = ""
    department: str = ""
    status: str = ""
    tab: PaymentTab = "processing"
    sort: Literal["employeeCode", "fullName", "netPay", "status"] = "employeeCode"
    direction: Literal["asc", "desc"] = "asc"

    def normalized_page_size(self) -> int:
        return self.page_size if self.page_size in {25, 50, 100} else 50


class PaymentSummary(ApiModel):
    total_employees: int
    eligible: int
    excluded: int
    total_payable: Decimal
    paid_amount: Decimal = Decimal("0")
    processing_amount: Decimal = Decimal("0")
    failed_amount: Decimal = Decimal("0")


class PaymentRow(ApiModel):
    payslip_id: int
    employee_id: int
    employee_code: str
    full_name: str
    department: str | None
    account_masked: str | None
    ifsc: str | None
    net_pay: Decimal
    status: str
    status_label: str
    eligible: bool
    exclusion: str | None
    reference: str | None
    payment_id: int | None


class PaymentPage(ApiModel):
    run_id: int | None
    period_month: date
    period_start: date
    period_end: date
    run_status: str
    workflow_stage: int
    can_pay: bool
    simulation: bool = False
    latest_batch_key: str | None
    latest_file_name: str | None
    prepared_batch_key: str | None = None
    prepared_count: int = 0
    batches: list[PaymentBatchView] = Field(default_factory=list)
    summary: PaymentSummary
    departments: list[str]
    total: int
    page: int
    page_size: int
    items: list[PaymentRow]


class PaymentMilestone(ApiModel):
    label: str
    state: Literal["done", "current", "pending"]
    at: datetime | None = None


class PaymentBatchView(ApiModel):
    batch_key: str
    display_id: str
    file_name: str | None
    method: str
    file_type: str
    status: str
    status_label: str
    employee_count: int
    total_amount: Decimal
    created_at: datetime
    released_at: datetime | None = None
    substage: int
    milestones: list[PaymentMilestone]


class PaymentLine(ApiModel):
    code: str
    name: str
    amount: Decimal


class PaymentHistoryItem(ApiModel):
    changed_at: datetime
    status: str
    method: str
    reference: str | None
    amount: Decimal
    reason: str | None


class PaymentDetail(ApiModel):
    row: PaymentRow
    account_holder: str | None
    bank_name: str | None
    bank_status: str | None
    gross: Decimal
    deductions: Decimal
    lines: list[PaymentLine]
    history: list[PaymentHistoryItem]


class PaymentPrepareIn(InputModel):
    employee_ids: list[int] = Field(default_factory=list, alias="employeeIds")
    method: PaymentMethod = "Bank File"
    file_type: FileType = Field(default="NPCI / NEFT", alias="fileType")
    all_eligible: bool = Field(default=False, alias="allEligible")
    batch_key: str | None = Field(default=None, alias="batchKey")


class PaymentActionResult(ApiModel):
    run_id: int
    run_status: str
    batch_key: str | None = None
    file_name: str | None = None
    changed: int
    skipped: int
    total_amount: Decimal
    workflow_stage: int = 0
    message: str


class PaymentConfirmResult(ApiModel):
    run_id: int
    run_status: str
    workflow_stage: int = 5
    success: int
    failed: int
    returned: int = 0
    skipped: int
    message: str
