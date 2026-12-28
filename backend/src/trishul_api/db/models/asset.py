"""The asset register (migration 0094). Hand-written until the model generator is re-run; the generated Asset and
AssetAssignment classes stay untouched and get their new columns here.

hr.asset_category              kinds of asset, with the tag prefix, usual life and whether an AMC is usual
hr.asset.*                     company, branch, place, department, category, make, model, supplier, invoice, warranty,
                               life, replacement, condition, responsible employee, disposal, notes
hr.asset_assignment.*          who issued it, condition on issue, remarks
hr.asset_movement              each move between branches, places or departments
hr.asset_amc                   maintenance contracts; a renewal is a new row (0095)
hr.asset_maintenance           each service or repair, its cost and the next service due (0095)
hr.asset_verification(_line)   physical verification rounds at a branch and what each found (0096)
"""

import datetime as dt
from decimal import Decimal
from typing import Literal

import sqlalchemy as sa
from sqlalchemy.dialects import mssql
from sqlalchemy.orm import Mapped, mapped_column

from trishul_api.db.models.base import Audited, Base
from trishul_api.db.models.generated.hr import Asset, AssetAssignment

AssetStatusFull = Literal["In store", "Assigned", "Repair", "Retired", "Lost", "Disposed"]
ASSET_STATUSES: tuple[AssetStatusFull, ...] = ("In store", "Assigned", "Repair", "Retired", "Lost", "Disposed")
AssetCondition = Literal["Good", "Fair", "Poor", "Damaged"]
ASSET_CONDITIONS: tuple[AssetCondition, ...] = ("Good", "Fair", "Poor", "Damaged")

if "asset_category_id" not in Asset.__table__.c:
    for _column in (
        sa.Column("asset_category_id", sa.BigInteger(), sa.ForeignKey("hr.asset_category.id"), nullable=True),
        sa.Column("company_id", sa.BigInteger(), sa.ForeignKey("core.company.id"), nullable=True),
        sa.Column("branch_id", sa.BigInteger(), sa.ForeignKey("core.branch.id"), nullable=True),
        sa.Column("location_text", sa.NVARCHAR(120), nullable=True),
        sa.Column("department_id", sa.BigInteger(), sa.ForeignKey("hr.department.id"), nullable=True),
        sa.Column("make", sa.NVARCHAR(60), nullable=True),
        sa.Column("model", sa.NVARCHAR(80), nullable=True),
        sa.Column("supplier_id", sa.BigInteger(), sa.ForeignKey("core.supplier.id"), nullable=True),
        sa.Column("supplier_invoice_id", sa.BigInteger(), sa.ForeignKey("pur.supplier_invoice.id"), nullable=True),
        sa.Column("invoice_no", sa.NVARCHAR(40), nullable=True),
        sa.Column("warranty_end_date", sa.Date(), nullable=True),
        sa.Column("expected_life_months", sa.SmallInteger(), nullable=True),
        sa.Column("replacement_due_date", sa.Date(), nullable=True),
        sa.Column("condition", sa.NVARCHAR(20), nullable=True),
        sa.Column("responsible_employee_id", sa.BigInteger(), sa.ForeignKey("core.employee.id"), nullable=True),
        sa.Column("disposal_date", sa.Date(), nullable=True),
        sa.Column("disposal_value", sa.Numeric(18, 2), nullable=True),
        sa.Column("disposal_reason", sa.NVARCHAR(200), nullable=True),
        sa.Column("notes", sa.NVARCHAR(500), nullable=True),
    ):
        # Declarative adds the column to the table and the mapper together.
        setattr(Asset, _column.name, _column)
    # Since 0094 the old type lookup is optional: the category says what an asset is.
    Asset.__table__.c.asset_type_lookup_id.nullable = True  # type: ignore[attr-defined]

if "issued_by_user_id" not in AssetAssignment.__table__.c:
    for _column in (
        sa.Column("issued_by_user_id", sa.BigInteger(), sa.ForeignKey("core.app_user.id"), nullable=True),
        sa.Column("condition_on_issue", sa.NVARCHAR(200), nullable=True),
        sa.Column("remarks", sa.NVARCHAR(300), nullable=True),
    ):
        setattr(AssetAssignment, _column.name, _column)


class AssetCategory(Audited, Base):
    """A kind of asset."""

    __tablename__ = "asset_category"
    __table_args__ = {"schema": "hr"}

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    code: Mapped[str] = mapped_column(sa.NVARCHAR(30))
    name: Mapped[str] = mapped_column(sa.NVARCHAR(80))
    tag_prefix: Mapped[str] = mapped_column(sa.NVARCHAR(10))
    default_life_months: Mapped[int | None] = mapped_column(sa.SmallInteger())
    amc_expected: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.text("0"))
    description: Mapped[str | None] = mapped_column(sa.NVARCHAR(200))
    created_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0), server_default=sa.FetchedValue())
    created_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    updated_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    updated_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    is_active: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.FetchedValue())
    row_version: Mapped[bytes] = mapped_column(
        mssql.ROWVERSION(), server_default=sa.FetchedValue(), server_onupdate=sa.FetchedValue()
    )

    __mapper_args__ = {"version_id_col": row_version, "version_id_generator": False}


class AssetMovement(Audited, Base):
    """One move of an asset: where it was, where it went, why and who moved it."""

    __tablename__ = "asset_movement"
    __table_args__ = {"schema": "hr"}

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    asset_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("hr.asset.id"))
    moved_on: Mapped[dt.date] = mapped_column(sa.Date())
    from_branch_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.branch.id"))
    to_branch_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.branch.id"))
    from_location_text: Mapped[str | None] = mapped_column(sa.NVARCHAR(120))
    to_location_text: Mapped[str | None] = mapped_column(sa.NVARCHAR(120))
    from_department_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("hr.department.id"))
    to_department_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("hr.department.id"))
    reason: Mapped[str | None] = mapped_column(sa.NVARCHAR(200))
    moved_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.app_user.id"))
    created_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0), server_default=sa.FetchedValue())
    created_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    updated_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    updated_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    is_active: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.FetchedValue())
    row_version: Mapped[bytes] = mapped_column(
        mssql.ROWVERSION(), server_default=sa.FetchedValue(), server_onupdate=sa.FetchedValue()
    )

    __mapper_args__ = {"version_id_col": row_version, "version_id_generator": False}


MaintenanceType = Literal["Preventive", "Breakdown", "AMC visit", "Inspection"]
MAINTENANCE_TYPES: tuple[MaintenanceType, ...] = ("Preventive", "Breakdown", "AMC visit", "Inspection")


class AssetAmc(Audited, Base):
    """One maintenance contract on an asset."""

    __tablename__ = "asset_amc"
    __table_args__ = {"schema": "hr"}

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    asset_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("hr.asset.id"))
    supplier_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.supplier.id"))
    vendor_name: Mapped[str | None] = mapped_column(sa.NVARCHAR(120))
    contract_no: Mapped[str | None] = mapped_column(sa.NVARCHAR(60))
    start_date: Mapped[dt.date | None] = mapped_column(sa.Date())
    end_date: Mapped[dt.date] = mapped_column(sa.Date())
    cost: Mapped[Decimal | None] = mapped_column(sa.Numeric(18, 2))
    visits_included: Mapped[int | None] = mapped_column(sa.SmallInteger())
    coverage: Mapped[str | None] = mapped_column(sa.NVARCHAR(200))
    remarks: Mapped[str | None] = mapped_column(sa.NVARCHAR(300))
    created_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0), server_default=sa.FetchedValue())
    created_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    updated_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    updated_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    is_active: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.FetchedValue())
    row_version: Mapped[bytes] = mapped_column(
        mssql.ROWVERSION(), server_default=sa.FetchedValue(), server_onupdate=sa.FetchedValue()
    )

    __mapper_args__ = {"version_id_col": row_version, "version_id_generator": False}


class AssetMaintenance(Audited, Base):
    """One service or repair of an asset."""

    __tablename__ = "asset_maintenance"
    __table_args__ = {"schema": "hr"}

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    asset_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("hr.asset.id"))
    maintenance_date: Mapped[dt.date] = mapped_column(sa.Date())
    maintenance_type: Mapped[str] = mapped_column(sa.NVARCHAR(20))
    supplier_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.supplier.id"))
    vendor_name: Mapped[str | None] = mapped_column(sa.NVARCHAR(120))
    cost: Mapped[Decimal | None] = mapped_column(sa.Numeric(18, 2))
    downtime_days: Mapped[int | None] = mapped_column(sa.SmallInteger())
    description: Mapped[str] = mapped_column(sa.NVARCHAR(500))
    next_due_date: Mapped[dt.date | None] = mapped_column(sa.Date())
    asset_amc_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("hr.asset_amc.id"))
    created_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0), server_default=sa.FetchedValue())
    created_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    updated_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    updated_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    is_active: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.FetchedValue())
    row_version: Mapped[bytes] = mapped_column(
        mssql.ROWVERSION(), server_default=sa.FetchedValue(), server_onupdate=sa.FetchedValue()
    )

    __mapper_args__ = {"version_id_col": row_version, "version_id_generator": False}


VerificationResult = Literal["Found", "Damaged", "Not found", "Moved"]
VERIFICATION_RESULTS: tuple[VerificationResult, ...] = ("Found", "Damaged", "Not found", "Moved")


class AssetVerification(Audited, Base):
    """A physical verification round at one branch."""

    __tablename__ = "asset_verification"
    __table_args__ = {"schema": "hr"}

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    branch_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.branch.id"))
    title: Mapped[str] = mapped_column(sa.NVARCHAR(120))
    status: Mapped[str] = mapped_column(sa.NVARCHAR(20), server_default=sa.text("'Open'"))
    started_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0))
    started_by_user_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.app_user.id"))
    closed_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    closed_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.app_user.id"))
    notes: Mapped[str | None] = mapped_column(sa.NVARCHAR(500))
    created_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0), server_default=sa.FetchedValue())
    created_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    updated_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    updated_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    is_active: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.FetchedValue())
    row_version: Mapped[bytes] = mapped_column(
        mssql.ROWVERSION(), server_default=sa.FetchedValue(), server_onupdate=sa.FetchedValue()
    )

    __mapper_args__ = {"version_id_col": row_version, "version_id_generator": False}


class AssetVerificationLine(Base):
    """One asset in a verification round and what was found."""

    __tablename__ = "asset_verification_line"
    __table_args__ = {"schema": "hr"}

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    asset_verification_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("hr.asset_verification.id"))
    asset_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("hr.asset.id"))
    expected: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.text("1"))
    result: Mapped[str | None] = mapped_column(sa.NVARCHAR(20))
    checked_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    checked_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.app_user.id"))
    latitude: Mapped[Decimal | None] = mapped_column(sa.Numeric(9, 6))
    longitude: Mapped[Decimal | None] = mapped_column(sa.Numeric(9, 6))
    note: Mapped[str | None] = mapped_column(sa.NVARCHAR(200))
    created_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0), server_default=sa.FetchedValue())
    created_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    updated_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    updated_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    row_version: Mapped[bytes] = mapped_column(
        mssql.ROWVERSION(), server_default=sa.FetchedValue(), server_onupdate=sa.FetchedValue()
    )

    __mapper_args__ = {"version_id_col": row_version, "version_id_generator": False}


__all__ = [
    "ASSET_CONDITIONS",
    "ASSET_STATUSES",
    "MAINTENANCE_TYPES",
    "VERIFICATION_RESULTS",
    "AssetAmc",
    "AssetCategory",
    "AssetCondition",
    "AssetMaintenance",
    "AssetMovement",
    "AssetStatusFull",
    "AssetVerification",
    "AssetVerificationLine",
    "MaintenanceType",
    "VerificationResult",
]
