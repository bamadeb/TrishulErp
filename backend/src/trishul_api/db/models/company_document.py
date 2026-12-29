"""Company documents and branch premises (migration 0100). Hand-written until the model generator is re-run; the
generated Branch class stays untouched.

core.document_type             kinds of company document (rental agreement, trade licence, bank sanction letter ...)
core.company_document          one document of the company, a region, a branch, a brand or an asset; a renewal is a
                               new row pointing at the one it replaces (supersedes_document_id)
core.branch.premises_*         whether the branch premises are owned, rented, leased or shared, and the lease dates
core.document_requirement      which documents must exist, and for which company / region / branch / brand (0101)
core.document_exemption        "not applicable here" for one rule and one target, requested and decided (0101)
"""

import datetime as dt
from typing import Literal

import sqlalchemy as sa
from sqlalchemy.dialects import mssql
from sqlalchemy.orm import Mapped, mapped_column

from trishul_api.db.models.base import Audited, Base
from trishul_api.db.models.generated.core import Branch

DocumentGroup = Literal[
    "Legal", "Statutory", "Licence", "Property", "Dealership", "Insurance", "Bank", "Vehicle", "Other"
]
DOCUMENT_GROUPS: tuple[DocumentGroup, ...] = (
    "Legal",
    "Statutory",
    "Licence",
    "Property",
    "Dealership",
    "Insurance",
    "Bank",
    "Vehicle",
    "Other",
)
DocumentAppliesTo = Literal["Company", "Region", "Branch", "Principal", "Asset"]
DOCUMENT_APPLIES_TO: tuple[DocumentAppliesTo, ...] = ("Company", "Region", "Branch", "Principal", "Asset")
PremisesTenure = Literal["Owned", "Rented", "Leased", "Shared"]
PREMISES_TENURES: tuple[PremisesTenure, ...] = ("Owned", "Rented", "Leased", "Shared")

if "premises_tenure" not in Branch.__table__.c:
    Branch.premises_tenure = sa.Column("premises_tenure", sa.NVARCHAR(20), nullable=True)
    Branch.premises_owner_name = sa.Column("premises_owner_name", sa.NVARCHAR(120), nullable=True)
    Branch.lease_start = sa.Column("lease_start", sa.Date(), nullable=True)
    Branch.lease_end = sa.Column("lease_end", sa.Date(), nullable=True)


class DocumentType(Audited, Base):
    """A kind of company document and what it belongs to."""

    __tablename__ = "document_type"
    __table_args__ = {"schema": "core"}

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    code: Mapped[str] = mapped_column(sa.NVARCHAR(30))
    name: Mapped[str] = mapped_column(sa.NVARCHAR(120))
    document_group: Mapped[str] = mapped_column(sa.NVARCHAR(20))
    applies_to: Mapped[str] = mapped_column(sa.NVARCHAR(20))
    has_expiry: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.text("1"))
    default_validity_months: Mapped[int | None] = mapped_column(sa.SmallInteger())
    reminder_days: Mapped[int] = mapped_column(sa.SmallInteger(), server_default=sa.text("30"))
    is_confidential: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.text("0"))
    description: Mapped[str | None] = mapped_column(sa.NVARCHAR(300))
    created_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0), server_default=sa.FetchedValue())
    created_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    updated_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    updated_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    is_active: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.FetchedValue())
    row_version: Mapped[bytes] = mapped_column(
        mssql.ROWVERSION(), server_default=sa.FetchedValue(), server_onupdate=sa.FetchedValue()
    )

    __mapper_args__ = {"version_id_col": row_version, "version_id_generator": False}


class CompanyDocument(Audited, Base):
    """One company document. Its files are core.attachment rows (entity_type core.company_document)."""

    __tablename__ = "company_document"
    __table_args__ = {"schema": "core"}

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    document_type_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.document_type.id"))
    company_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.company.id"))
    region_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.region.id"))
    branch_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.branch.id"))
    principal_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.principal.id"))
    asset_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("hr.asset.id"))
    title: Mapped[str] = mapped_column(sa.NVARCHAR(200))
    document_number: Mapped[str | None] = mapped_column(sa.NVARCHAR(60))
    issuer: Mapped[str | None] = mapped_column(sa.NVARCHAR(120))
    issue_date: Mapped[dt.date | None] = mapped_column(sa.Date())
    valid_from: Mapped[dt.date | None] = mapped_column(sa.Date())
    expiry_date: Mapped[dt.date | None] = mapped_column(sa.Date())
    renewal_due_date: Mapped[dt.date | None] = mapped_column(sa.Date())
    responsible_employee_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.employee.id"))
    supersedes_document_id: Mapped[int | None] = mapped_column(
        sa.BigInteger(), sa.ForeignKey("core.company_document.id")
    )
    is_confidential: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.text("0"))
    remarks: Mapped[str | None] = mapped_column(sa.NVARCHAR(500))
    created_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0), server_default=sa.FetchedValue())
    created_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    updated_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    updated_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    is_active: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.FetchedValue())
    row_version: Mapped[bytes] = mapped_column(
        mssql.ROWVERSION(), server_default=sa.FetchedValue(), server_onupdate=sa.FetchedValue()
    )

    __mapper_args__ = {"version_id_col": row_version, "version_id_generator": False}


class DocumentRequirement(Audited, Base):
    """A rule: every target it covers must hold a live, unexpired document of its type."""

    __tablename__ = "document_requirement"
    __table_args__ = {"schema": "core"}

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    code: Mapped[str | None] = mapped_column(sa.NVARCHAR(40))
    document_type_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.document_type.id"))
    company_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.company.id"))
    region_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.region.id"))
    branch_type: Mapped[str | None] = mapped_column(sa.NVARCHAR(30))
    premises_tenure: Mapped[str | None] = mapped_column(sa.NVARCHAR(20))
    principal_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.principal.id"))
    per_outlet: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.text("0"))
    responsible_employee_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.employee.id"))
    notes: Mapped[str | None] = mapped_column(sa.NVARCHAR(300))
    created_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0), server_default=sa.FetchedValue())
    created_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    updated_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    updated_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    is_active: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.FetchedValue())
    row_version: Mapped[bytes] = mapped_column(
        mssql.ROWVERSION(), server_default=sa.FetchedValue(), server_onupdate=sa.FetchedValue()
    )

    __mapper_args__ = {"version_id_col": row_version, "version_id_generator": False}


ExemptionStatus = Literal["Pending", "Approved", "Rejected", "Withdrawn"]


class DocumentExemption(Audited, Base):
    """A rule waived for one target (target_key, e.g. "B:12" for branch 12, "P:5:B:12" for brand 5 at branch 12)."""

    __tablename__ = "document_exemption"
    __table_args__ = {"schema": "core"}

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    document_requirement_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.document_requirement.id"))
    target_key: Mapped[str] = mapped_column(sa.NVARCHAR(60))
    company_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.company.id"))
    region_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.region.id"))
    branch_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.branch.id"))
    principal_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.principal.id"))
    reason: Mapped[str] = mapped_column(sa.NVARCHAR(300))
    status: Mapped[str] = mapped_column(sa.NVARCHAR(20), server_default=sa.text("'Pending'"))
    valid_until: Mapped[dt.date | None] = mapped_column(sa.Date())
    requested_by_user_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.app_user.id"))
    requested_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0))
    decided_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.app_user.id"))
    decided_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    decision_note: Mapped[str | None] = mapped_column(sa.NVARCHAR(300))
    created_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0), server_default=sa.FetchedValue())
    created_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    updated_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    updated_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    is_active: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.FetchedValue())
    row_version: Mapped[bytes] = mapped_column(
        mssql.ROWVERSION(), server_default=sa.FetchedValue(), server_onupdate=sa.FetchedValue()
    )

    __mapper_args__ = {"version_id_col": row_version, "version_id_generator": False}


__all__ = [
    "DOCUMENT_APPLIES_TO",
    "DOCUMENT_GROUPS",
    "PREMISES_TENURES",
    "CompanyDocument",
    "DocumentAppliesTo",
    "DocumentExemption",
    "DocumentGroup",
    "DocumentRequirement",
    "DocumentType",
    "ExemptionStatus",
    "PremisesTenure",
]
