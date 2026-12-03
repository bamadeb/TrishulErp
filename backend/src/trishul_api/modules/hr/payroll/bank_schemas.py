"""Employee bank-detail requests. JSON is camelCase. Account numbers stay masked for HR."""

from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator

from trishul_api.common.schemas import ApiModel, InputModel, PageQuery

BankStatus = Literal[
    "Pending Initiation",
    "Pending Employee Action",
    "Draft",
    "To Be Reviewed",
    "Returned for Correction",
    "Approved",
    "Rejected",
]
BankAccountType = Literal["Savings", "Current", "Salary"]
BankDecision = Literal["approve", "reject", "return"]
IFSC = r"^[A-Z]{4}0[A-Z0-9]{6}$"


class BankDetailsWrite(InputModel):
    account_holder_name: str = Field(min_length=1, max_length=120)
    bank_name: str = Field(min_length=1, max_length=100)
    bank_branch: str = Field(min_length=1, max_length=120)
    account_number: str = Field(min_length=6, max_length=30, pattern=r"^\d{6,30}$")
    confirm_account_number: str = Field(min_length=6, max_length=30)
    ifsc: str = Field(min_length=11, max_length=11)
    account_type: BankAccountType
    confirmed: bool = False

    @field_validator("ifsc")
    @classmethod
    def ifsc_format(cls, value: str) -> str:
        import re

        text = value.upper()
        if re.fullmatch(IFSC, text) is None:
            raise ValueError("Enter an 11-character IFSC. This check does not prove who owns the account.")
        return text

    @model_validator(mode="after")
    def accounts_match(self) -> "BankDetailsWrite":
        if self.confirm_account_number != self.account_number:
            raise ValueError("Account number and confirmation do not match.")
        return self


class BankDecisionWrite(InputModel):
    action: BankDecision
    remarks: str | None = Field(None, max_length=500)


class BankMine(ApiModel):
    employee_id: int
    employee_code: str
    full_name: str
    department: str | None
    designation: str | None
    status: BankStatus
    account_holder_name: str | None
    bank_name: str | None
    bank_branch: str | None
    account_number: str | None
    ifsc: str | None
    account_type: str | None
    remarks: str | None
    proof_file_name: str | None
    payroll_eligible: bool
    can_edit: bool
    test_data: bool = False
    row_version: str | None


class BankListItem(ApiModel):
    employee_id: int
    employee_code: str
    full_name: str
    department: str | None
    designation: str | None
    bank_name: str | None
    account_number_masked: str | None
    ifsc: str | None
    account_type: str | None
    submitted_at: datetime | None
    status: BankStatus
    test_data: bool = False


class BankSummary(ApiModel):
    employees: int
    pending_initiation: int
    pending_employee_action: int
    to_be_reviewed: int
    approved: int
    rejected: int


class BankReview(ApiModel):
    employee_id: int
    employee_code: str
    full_name: str
    department: str | None
    designation: str | None
    status: BankStatus
    account_holder_name: str | None
    bank_name: str | None
    bank_branch: str | None
    account_number_masked: str | None
    ifsc: str | None
    account_type: str | None
    remarks: str | None
    proof_file_name: str | None
    submitted_at: datetime | None
    payroll_eligible: bool
    can_decide: bool
    test_data: bool = False


class BankListQuery(PageQuery):
    department_id: int | None = Field(None, gt=0)
    status: BankStatus | None = None


class BankReminderResult(ApiModel):
    queued: int
