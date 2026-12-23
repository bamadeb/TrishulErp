"""Employee transfer requests. The live posting stays on core.employee until completion."""

import datetime as dt
from typing import Literal

import sqlalchemy as sa
from sqlalchemy.dialects import mssql
from sqlalchemy.orm import Mapped, mapped_column

from trishul_api.db.models.base import Base

TransferType = Literal["Inter-Department", "Inter-Location", "Inter-Plant", "Inter-Company"]
TransferStatus = Literal["Draft", "Pending", "Approved", "Rejected", "Completed"]
TransferStage = Literal["Draft", "HodApproval", "HrApproval", "Scheduled", "Completed"]
TransferApprovalStatus = Literal["Waiting", "Pending", "Approved", "Rejected", "Sent Back", "Cancelled"]
TransferApproverRole = Literal["HOD", "HR"]


class EmployeeTransfer(Base):
    """One proposed change of department, location, plant, or company for an existing employee."""

    __tablename__ = "employee_transfer"
    __table_args__ = {"schema": "hr"}

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    transfer_no: Mapped[str] = mapped_column(sa.NVARCHAR(30))
    employee_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.employee.id"))
    transfer_type: Mapped[TransferType] = mapped_column(sa.NVARCHAR(30))
    from_company_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.company.id"))
    to_company_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.company.id"))
    from_branch_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.branch.id"))
    to_branch_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.branch.id"))
    from_department_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("hr.department.id"))
    to_department_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("hr.department.id"))
    from_designation_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("hr.designation.id"))
    to_designation_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("hr.designation.id"))
    from_manager_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.employee.id"))
    to_manager_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.employee.id"))
    effective_date: Mapped[dt.date] = mapped_column(sa.Date())
    reason: Mapped[str | None] = mapped_column(sa.NVARCHAR(200))
    remarks: Mapped[str | None] = mapped_column(sa.NVARCHAR(500))
    status: Mapped[TransferStatus] = mapped_column(sa.NVARCHAR(20), server_default=sa.text("'Draft'"))
    stage: Mapped[TransferStage] = mapped_column(sa.NVARCHAR(30), server_default=sa.text("'Draft'"))
    hod_employee_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.employee.id"))
    initiated_by_user_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.app_user.id"))
    requested_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0), server_default=sa.FetchedValue())
    decided_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    decided_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    decision_remarks: Mapped[str | None] = mapped_column(sa.NVARCHAR(500))
    completed_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    order_no: Mapped[str | None] = mapped_column(sa.NVARCHAR(30))
    created_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0), server_default=sa.FetchedValue())
    created_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    updated_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    updated_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    is_active: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.FetchedValue())


class EmployeeTransferApproval(Base):
    """One HOD or HR decision row for a transfer request."""

    __tablename__ = "employee_transfer_approval"
    __table_args__ = {"schema": "hr"}

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    transfer_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("hr.employee_transfer.id"))
    stage: Mapped[Literal["HodApproval", "HrApproval"]] = mapped_column(sa.NVARCHAR(30))
    approver_employee_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.employee.id"))
    approver_user_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.app_user.id"))
    approver_role: Mapped[TransferApproverRole] = mapped_column(sa.NVARCHAR(20))
    status: Mapped[TransferApprovalStatus] = mapped_column(sa.NVARCHAR(20))
    decided_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    decided_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    remarks: Mapped[str | None] = mapped_column(sa.NVARCHAR(500))
    created_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0), server_default=sa.FetchedValue())
    created_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    updated_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    updated_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    is_active: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.FetchedValue())
