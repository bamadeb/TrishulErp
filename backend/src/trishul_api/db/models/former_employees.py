"""Exit-reason master, rehire eligibility, and rehire requests.

The generated employment_history class stays untouched. These columns and tables
come from database/23_former_employees.sql.
"""

import datetime as dt
from decimal import Decimal
from typing import Literal

import sqlalchemy as sa
from sqlalchemy.dialects import mssql
from sqlalchemy.orm import Mapped, mapped_column

from trishul_api.db.models.base import Base
from trishul_api.db.models.generated.hr import EmploymentHistory

ExitReasonCode = Literal["Resigned", "Terminated", "Retired"]
RehireRequestStatus = Literal["Pending", "Approved", "Rejected"]
RehireStage = Literal["HodApproval", "HrApproval", "Completed"]
RehireApprovalStatus = Literal["Waiting", "Pending", "Approved", "Rejected", "Cancelled"]
RehireApproverRole = Literal["HOD", "HR"]

if "exit_reason_id" not in EmploymentHistory.__table__.c:
    EmploymentHistory.exit_reason_id = sa.Column(  # type: ignore[attr-defined]
        "exit_reason_id", sa.BigInteger(), sa.ForeignKey("hr.exit_reason.id"), nullable=True
    )
    EmploymentHistory.rehire_eligible = sa.Column(  # type: ignore[attr-defined]
        "rehire_eligible", sa.Boolean(), nullable=True
    )


class ExitReason(Base):
    """Resigned, Terminated, and Retired."""

    __tablename__ = "exit_reason"
    __table_args__ = {"schema": "hr"}

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    code: Mapped[ExitReasonCode] = mapped_column(sa.NVARCHAR(30))
    name: Mapped[str] = mapped_column(sa.NVARCHAR(60))
    default_rehire_eligible: Mapped[bool] = mapped_column(sa.Boolean())
    created_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0), server_default=sa.FetchedValue())
    created_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    updated_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    updated_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    is_active: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.FetchedValue())
    row_version: Mapped[bytes] = mapped_column(
        mssql.ROWVERSION(), server_default=sa.FetchedValue(), server_onupdate=sa.FetchedValue()
    )


class RehireRequest(Base):
    """A pending, approved, or rejected request to bring a former employee back."""

    __tablename__ = "rehire_request"
    __table_args__ = {"schema": "hr"}

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    employee_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.employee.id"))
    exit_history_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("hr.employment_history.id"))
    proposed_joining_date: Mapped[dt.date] = mapped_column(sa.Date())
    department_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("hr.department.id"))
    designation_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("hr.designation.id"))
    reporting_manager_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.employee.id"))
    annual_ctc: Mapped[Decimal] = mapped_column(sa.Numeric(18, 2))
    monthly_gross: Mapped[Decimal] = mapped_column(sa.Numeric(18, 2))
    status: Mapped[RehireRequestStatus] = mapped_column(sa.NVARCHAR(20), server_default=sa.text("'Pending'"))
    stage: Mapped[RehireStage] = mapped_column(sa.NVARCHAR(30), server_default=sa.text("'HodApproval'"))
    hod_employee_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.employee.id"))
    hr_approver_employee_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.employee.id"))
    hod_decided_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    hod_decided_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    hod_remarks: Mapped[str | None] = mapped_column(sa.NVARCHAR(500))
    initiated_by_user_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.app_user.id"))
    requested_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0), server_default=sa.FetchedValue())
    decided_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    decided_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    decision_remarks: Mapped[str | None] = mapped_column(sa.NVARCHAR(500))
    created_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0), server_default=sa.FetchedValue())
    created_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    updated_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    updated_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    is_active: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.FetchedValue())
    row_version: Mapped[bytes] = mapped_column(
        mssql.ROWVERSION(), server_default=sa.FetchedValue(), server_onupdate=sa.FetchedValue()
    )


class RehireApproval(Base):
    """One HOD or HR decision row for a rehire request."""

    __tablename__ = "rehire_approval"
    __table_args__ = {"schema": "hr"}

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    rehire_request_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("hr.rehire_request.id"))
    stage: Mapped[Literal["HodApproval", "HrApproval"]] = mapped_column(sa.NVARCHAR(30))
    approver_employee_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.employee.id"))
    approver_user_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.app_user.id"))
    approver_role: Mapped[RehireApproverRole] = mapped_column(sa.NVARCHAR(20))
    status: Mapped[RehireApprovalStatus] = mapped_column(sa.NVARCHAR(20))
    decided_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    decided_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    remarks: Mapped[str | None] = mapped_column(sa.NVARCHAR(500))
    created_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0), server_default=sa.FetchedValue())
    created_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    updated_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    updated_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    is_active: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.FetchedValue())
    row_version: Mapped[bytes] = mapped_column(
        mssql.ROWVERSION(), server_default=sa.FetchedValue(), server_onupdate=sa.FetchedValue()
    )
