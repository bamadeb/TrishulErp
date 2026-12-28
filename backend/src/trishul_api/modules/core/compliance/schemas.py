import datetime as dt
from typing import Literal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, PageQuery, RowVersion, UtcDateTime
from trishul_api.db.models.company_document import DocumentAppliesTo, DocumentGroup, PremisesTenure

BranchType = Literal["Head office", "Warehouse", "Branch", "Service point"]
TargetKind = Literal["Company", "Region", "Branch", "Principal"]
GapState = Literal["Missing", "Expired", "Not yet valid"]
ExemptionStatus = Literal["Pending", "Approved", "Rejected", "Withdrawn"]


# ---------------------------------------------------------------- rules


class DocumentRequirementOut(ApiModel):
    """A rule: which documents must exist, and where."""

    id: int
    code: str | None = Field(description="Set on the rules the system created.")
    document_type_id: int
    document_type_name: str
    document_group: DocumentGroup
    applies_to: DocumentAppliesTo
    company_id: int | None
    company_name: str | None
    region_id: int | None
    region_name: str | None
    branch_type: BranchType | None
    premises_tenure: PremisesTenure | None
    principal_id: int | None
    principal_name: str | None
    per_outlet: bool
    responsible_employee_id: int | None
    responsible_name: str | None
    notes: str | None
    scope_text: str = Field(description="Who the rule reaches, in words: e.g. Rented branches of Trishul.")
    target_count: int = Field(description="Targets the rule reaches today.")
    covered_count: int
    gap_count: int = Field(description="Targets missing the document, or holding only an expired or future one.")
    exempt_count: int
    is_active: bool
    row_version: RowVersion


class DocumentRequirementIn(InputModel):
    """Who must hold documents of a type. Branch filters apply to branch documents and to per-outlet brand rules."""

    document_type_id: int = Field(gt=0)
    company_id: int | None = Field(None, gt=0, description="Blank: every company.")
    region_id: int | None = Field(None, gt=0, description="Blank: every region.")
    branch_type: BranchType | None = Field(None, description="Blank: every kind of branch.")
    premises_tenure: PremisesTenure | None = Field(None, description="Blank: whatever the premises.")
    principal_id: int | None = Field(None, gt=0, description="Brand documents: blank = every brand dealt in.")
    per_outlet: bool = Field(False, description="Brand documents: one for every outlet dealing in the brand.")
    responsible_employee_id: int | None = Field(None, gt=0)
    notes: str | None = Field(None, max_length=300)
    is_active: bool = True


# ---------------------------------------------------------------- gaps


class ComplianceGapQuery(PageQuery):
    """Filters of the missing-documents list. Search looks in the document type and the target's name."""

    state: GapState | None = None
    document_type_id: int | None = Field(None, gt=0)
    document_requirement_id: int | None = Field(None, gt=0)
    branch_id: int | None = Field(None, gt=0)
    mine: bool = Field(False, description="Only gaps of rules I am responsible for.")


class ComplianceGap(ApiModel):
    """A required document a target does not hold (or holds only expired, or not yet valid)."""

    document_requirement_id: int
    document_type_id: int
    document_type_name: str
    document_group: DocumentGroup
    applies_to: DocumentAppliesTo
    target_key: str = Field(description="Names the target in exemption requests: e.g. B:12.")
    target_kind: TargetKind
    target_label: str
    company_id: int | None
    company_name: str | None
    region_id: int | None
    branch_id: int | None
    principal_id: int | None
    state: GapState
    document_id: int | None = Field(description="The expired or not-yet-valid document, when there is one.")
    document_expiry: dt.date | None
    responsible_employee_id: int | None
    responsible_name: str | None
    exemption_id: int | None = Field(description="A pending exemption request for this gap.")
    can_upload: bool = Field(description="The user may add the document here.")


# ---------------------------------------------------------------- dashboard


class ComplianceCounts(ApiModel):
    available: int = Field(description="Current documents: Active or Due for renewal.")
    due_for_renewal: int
    expired: int = Field(description="Expired documents that nothing has replaced.")
    upcoming: int
    missing: int = Field(description="Required documents not held at all.")
    required_expired: int = Field(description="Required documents held only expired.")
    not_yet_valid: int
    exempt: int
    pending_exemptions: int


class ComplianceBranchRow(ApiModel):
    branch_id: int
    branch_name: str
    premises_tenure: PremisesTenure | None
    available: int
    due_for_renewal: int
    expired: int
    gaps: int


class ComplianceGroupRow(ApiModel):
    document_group: DocumentGroup
    available: int
    due_for_renewal: int
    expired: int
    gaps: int


class ComplianceTask(ApiModel):
    """Something for the signed-in user to do: a document to renew, or one to add."""

    kind: Literal["Renew", "Replace", "Add"]
    title: str
    detail: str
    due_date: dt.date | None
    document_id: int | None
    document_requirement_id: int | None
    target_key: str | None


class ComplianceSummary(ApiModel):
    counts: ComplianceCounts
    branches: list[ComplianceBranchRow] = Field(description="Branches the user works in, worst first.")
    groups: list[ComplianceGroupRow]
    my_tasks: list[ComplianceTask] = Field(description="Up to 20, most urgent first.")
    branches_without_premises: int = Field(
        description="Active branches whose premises tenure is not recorded, so rental rules cannot check them."
    )


# ---------------------------------------------------------------- exemptions


class ExemptionQuery(PageQuery):
    status: ExemptionStatus | None = None
    document_requirement_id: int | None = Field(None, gt=0)


class ExemptionOut(ApiModel):
    id: int
    document_requirement_id: int
    document_type_name: str
    target_key: str
    target_label: str
    reason: str
    status: ExemptionStatus
    valid_until: dt.date | None
    requested_by_name: str | None
    requested_at: UtcDateTime
    decided_by_name: str | None
    decided_at: UtcDateTime | None
    decision_note: str | None
    can_decide: bool
    can_withdraw: bool
    row_version: RowVersion


class ExemptionRequest(InputModel):
    """Say that a required document does not apply to one target, and why."""

    document_requirement_id: int = Field(gt=0)
    target_key: str = Field(min_length=3, max_length=60, description="As the missing-documents list gives it.")
    reason: str = Field(min_length=5, max_length=300)
    valid_until: dt.date | None = Field(None, description="Blank: until withdrawn.")


class ExemptionDecision(InputModel):
    note: str | None = Field(None, max_length=300, description="Required when rejecting.")
