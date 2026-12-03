"""Employee salary structure requests and responses. JSON is camelCase."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal, Self

from pydantic import Field, field_validator, model_validator

from trishul_api.common.schemas import ApiModel, InputModel, PageQuery, RowVersion
from trishul_api.db.models.generated.hr import (
    SalaryComponentCalculationBasis,
    SalaryComponentCalculationType,
)
from trishul_api.modules.hr.payroll.schemas import ComponentType

StructureFilter = Literal["all", "assigned", "unassigned"]
StructureApproval = Literal["all", "pending"]


class SalaryStructureQuery(PageQuery):
    """Employees, with the current salary structure when one is saved."""

    assignment: StructureFilter = "all"
    approval: StructureApproval = "all"


class SalaryStructureSummary(ApiModel):
    employees: int
    assigned: int
    unassigned: int
    active: int


class SalaryStructureListItem(ApiModel):
    employee_id: int
    employee_code: str
    full_name: str
    department: str | None
    designation: str | None
    status: str
    structure_id: int | None
    effective_from: date | None
    effective_to: date | None
    annual_ctc: Decimal | None
    monthly_gross: Decimal | None
    grade: str | None = None
    approval_status: str | None = None
    salary_template_name: str | None = None
    display_status: str = "Not assigned"
    row_version: RowVersion | None

    @model_validator(mode="after")
    def fill_display_status(self) -> Self:
        self.display_status = structure_display_status(
            self.structure_id, self.approval_status, self.effective_from, self.effective_to
        )
        return self


class SalaryStructureLineItem(ApiModel):
    salary_component_id: int
    code: str
    name: str
    component_type: ComponentType
    calculation_method: SalaryComponentCalculationType
    calculation_basis: SalaryComponentCalculationBasis | None
    included: bool
    monthly_amount: Decimal | None
    percentage: Decimal | None
    formula: str | None
    include_in_gross: bool = True
    include_in_net_pay: bool


class SalaryStructureDetail(ApiModel):
    employee_id: int
    employee_code: str
    full_name: str
    department: str | None
    designation: str | None
    designation_id: int | None = None
    grade: str | None = None
    structure_id: int | None
    effective_from: date | None
    effective_to: date | None
    annual_ctc: Decimal | None
    monthly_gross: Decimal | None
    row_version: RowVersion | None
    salary_template_id: int | None = None
    salary_template_name: str | None = None
    approval_status: str | None = None
    display_status: str = "Not assigned"
    workflow_note: str | None = None
    created_by: str | None = None
    created_at: datetime | None = None
    submitted_by: str | None = None
    submitted_at: datetime | None = None
    decided_by: str | None = None
    decided_at: datetime | None = None
    can_decide: bool = False
    lines: list[SalaryStructureLineItem]
    history: list["SalaryStructureHistoryItem"] = Field(default_factory=list)

    @model_validator(mode="after")
    def fill_display_status(self) -> Self:
        self.display_status = structure_display_status(
            self.structure_id, self.approval_status, self.effective_from, self.effective_to
        )
        return self


class SalaryStructureLineWrite(InputModel):
    salary_component_id: int = Field(gt=0)
    included: bool = True
    monthly_amount: Decimal | None = Field(None, ge=0, max_digits=18, decimal_places=2)
    percentage: Decimal | None = Field(None, ge=0, le=100, max_digits=5, decimal_places=2)
    formula: str | None = Field(None, max_length=300)

    @field_validator("formula")
    @classmethod
    def blank_formula(cls, value: str | None) -> str | None:
        if value is None:
            return None
        text = value.strip()
        return text or None


class SalaryStructureHistoryItem(ApiModel):
    structure_id: int
    effective_from: date
    effective_to: date | None
    monthly_gross: Decimal
    annual_ctc: Decimal
    approval_status: str
    created_at: datetime | None = None


class SalaryWorkflowWrite(InputModel):
    action: Literal["submit", "approve", "reject", "return"]
    note: str | None = Field(None, max_length=400)


class SalaryStructureWrite(InputModel):
    effective_from: date
    effective_to: date | None = None
    annual_ctc: Decimal = Field(ge=0, max_digits=18, decimal_places=2)
    monthly_gross: Decimal = Field(ge=0, max_digits=18, decimal_places=2)
    lines: list[SalaryStructureLineWrite]
    salary_template_id: int | None = Field(None, gt=0)
    apply_template: bool = False

    @model_validator(mode="after")
    def dates_in_order(self) -> "SalaryStructureWrite":
        if self.effective_to is not None and self.effective_to <= self.effective_from:
            raise ValueError("Effective to must be later than effective from.")
        return self


def structure_display_status(
    structure_id: int | None, approval_status: str | None, effective_from: date | None, effective_to: date | None
) -> str:
    """Approved structures show as Active once their effective date has arrived."""
    if structure_id is None:
        return "Not assigned"
    status = approval_status or "Draft"
    if status != "Approved" or effective_from is None:
        return status
    today = date.today()
    if effective_from <= today and (effective_to is None or effective_to >= today):
        return "Active"
    return "Approved"
