import datetime as dt
from typing import Literal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, PageQuery, RowVersion, UtcDateTime
from trishul_api.db.models.company_document import DocumentAppliesTo, DocumentGroup

DocumentStatus = Literal["Active", "Due for renewal", "Expired", "Upcoming", "Superseded"]
DOCUMENT_STATUSES: tuple[DocumentStatus, ...] = ("Active", "Due for renewal", "Expired", "Upcoming", "Superseded")


# ---------------------------------------------------------------- document types


class DocumentTypeOut(ApiModel):
    """A kind of company document."""

    id: int
    code: str
    name: str
    document_group: DocumentGroup
    applies_to: DocumentAppliesTo = Field(description="What a document of this type belongs to.")
    has_expiry: bool
    default_validity_months: int | None
    reminder_days: int = Field(description="Days before expiry the document is due for renewal.")
    is_confidential: bool = Field(description="New documents of this type are confidential.")
    description: str | None
    document_count: int = Field(description="Live documents of this type (renewed ones not counted).")
    is_active: bool
    row_version: RowVersion


class DocumentTypeIn(InputModel):
    code: str = Field(min_length=1, max_length=30, pattern=r"^[A-Za-z0-9_]+$")
    name: str = Field(min_length=1, max_length=120)
    document_group: DocumentGroup
    applies_to: DocumentAppliesTo
    has_expiry: bool = True
    default_validity_months: int | None = Field(None, ge=1, le=600)
    reminder_days: int = Field(30, ge=0, le=365)
    is_confidential: bool = False
    description: str | None = Field(None, max_length=300)
    is_active: bool = True


# ---------------------------------------------------------------- documents


class CompanyDocumentQuery(PageQuery):
    """Filters of the company document register. Search looks in the title, number and issuer."""

    document_type_id: int | None = Field(None, gt=0)
    document_group: DocumentGroup | None = None
    company_id: int | None = Field(None, gt=0)
    region_id: int | None = Field(None, gt=0)
    branch_id: int | None = Field(None, gt=0)
    principal_id: int | None = Field(None, gt=0)
    status: DocumentStatus | None = None
    expires_within_days: int | None = Field(
        None, ge=0, le=3650, description="Only documents expiring between today and this many days from now."
    )
    include_superseded: bool = Field(False, description="Also list documents that have been renewed.")


class CompanyDocumentListItem(ApiModel):
    id: int
    document_type_id: int
    document_type_name: str
    document_group: DocumentGroup
    applies_to: DocumentAppliesTo
    title: str
    document_number: str | None
    owner_label: str = Field(
        description="Who the document belongs to, in words: a branch, region, brand, asset or company."
    )
    company_name: str | None
    branch_id: int | None
    branch_name: str | None
    issue_date: dt.date | None
    expiry_date: dt.date | None
    renewal_due_date: dt.date | None = Field(
        description="The date it is due for renewal: as entered, else expiry less the type's reminder days."
    )
    status: DocumentStatus
    days_left: int | None = Field(
        description="Days from today to the expiry date; negative once expired; none without expiry."
    )
    responsible_employee_id: int | None
    responsible_name: str | None
    is_confidential: bool
    file_count: int
    row_version: RowVersion


class DocumentVersion(ApiModel):
    """One document in a renewal chain."""

    id: int
    title: str
    document_number: str | None
    valid_from: dt.date | None
    expiry_date: dt.date | None
    status: DocumentStatus
    file_count: int


class CompanyDocumentDetail(CompanyDocumentListItem):
    company_id: int
    region_id: int | None
    region_name: str | None
    principal_id: int | None
    principal_name: str | None
    asset_id: int | None
    asset_label: str | None
    issuer: str | None
    valid_from: dt.date | None
    entered_renewal_due_date: dt.date | None = Field(
        description="The renewal-due date as entered (renewalDueDate is worked out when this is blank)."
    )
    supersedes_document_id: int | None
    superseded_by_document_id: int | None
    remarks: str | None
    created_at: UtcDateTime
    can_edit: bool
    history: list[DocumentVersion] = Field(
        description="Every version of this document, newest first, this one included."
    )


class CompanyDocumentIn(InputModel):
    """A new document. Who it belongs to follows its type: a branch for a Branch type, a region for a Region type,
    a brand (and optionally the branch it is for) for a Principal type, an asset for an Asset type. The company
    comes from the branch when there is one, and must be given otherwise."""

    document_type_id: int = Field(gt=0)
    company_id: int | None = Field(None, gt=0)
    region_id: int | None = Field(None, gt=0)
    branch_id: int | None = Field(None, gt=0)
    principal_id: int | None = Field(None, gt=0)
    asset_id: int | None = Field(None, gt=0)
    title: str = Field(min_length=1, max_length=200)
    document_number: str | None = Field(None, max_length=60)
    issuer: str | None = Field(None, max_length=120)
    issue_date: dt.date | None = None
    valid_from: dt.date | None = None
    expiry_date: dt.date | None = Field(None, description="Required when the type expires.")
    renewal_due_date: dt.date | None = Field(None, description="Blank: expiry less the type's reminder days.")
    responsible_employee_id: int | None = Field(None, gt=0)
    is_confidential: bool | None = Field(None, description="Blank: as the document type says.")
    remarks: str | None = Field(None, max_length=500)


class CompanyDocumentUpdate(InputModel):
    """Correct a document. Its type and who it belongs to stay; renew it to replace it with a new version."""

    title: str = Field(min_length=1, max_length=200)
    document_number: str | None = Field(None, max_length=60)
    issuer: str | None = Field(None, max_length=120)
    issue_date: dt.date | None = None
    valid_from: dt.date | None = None
    expiry_date: dt.date | None = None
    renewal_due_date: dt.date | None = None
    responsible_employee_id: int | None = Field(None, gt=0)
    is_confidential: bool
    remarks: str | None = Field(None, max_length=500)


class CompanyDocumentRenewal(InputModel):
    """The new version of a document: same type and owner, new number and dates. The old one becomes Superseded."""

    title: str | None = Field(None, min_length=1, max_length=200, description="Blank: the old title.")
    document_number: str | None = Field(None, max_length=60)
    issuer: str | None = Field(None, max_length=120)
    issue_date: dt.date | None = None
    valid_from: dt.date | None = None
    expiry_date: dt.date | None = None
    renewal_due_date: dt.date | None = None
    responsible_employee_id: int | None = Field(None, gt=0, description="Blank: the old document's.")
    remarks: str | None = Field(None, max_length=500)


class CompanyDocumentRemoved(ApiModel):
    """What removing a document left current."""

    restored_document_id: int | None = Field(
        description="The version the removed renewal had replaced, current again; none when it renewed nothing."
    )


# ---------------------------------------------------------------- form options


class CompanyDocumentOption(ApiModel):
    id: int
    name: str


class CompanyDocumentBranchOption(ApiModel):
    id: int
    name: str
    branch_type: str
    company_id: int
    region_id: int | None
    premises_tenure: str | None


class CompanyDocumentEmployeeOption(ApiModel):
    id: int
    name: str
    branch_id: int | None


class CompanyDocumentFormOptions(ApiModel):
    """Dropdown values for the document register and form: only what the user may see."""

    document_types: list[DocumentTypeOut]
    companies: list[CompanyDocumentOption]
    regions: list[CompanyDocumentOption]
    branches: list[CompanyDocumentBranchOption]
    principals: list[CompanyDocumentOption]
    assets: list[CompanyDocumentOption] = Field(description="Assets in use, for asset documents (vehicle RC ...).")
    employees: list[CompanyDocumentEmployeeOption]
    can_manage: bool
    can_see_confidential: bool
