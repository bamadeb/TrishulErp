"""Loan and salary-advance applications. A disbursed loan is still hr.employee_loan."""

import datetime as dt
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.dialects import mssql
from sqlalchemy.orm import Mapped, mapped_column

from trishul_api.db.models.base import Base


class LoanApplication(Base):
    """An employee request waiting on the reporting manager, then the management committee."""

    __tablename__ = "loan_application"
    __table_args__ = {"schema": "hr"}

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    application_no: Mapped[str] = mapped_column(sa.NVARCHAR(30))
    employee_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.employee.id"))
    manager_employee_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.employee.id"))
    request_type: Mapped[str] = mapped_column(sa.NVARCHAR(30))
    purpose: Mapped[str] = mapped_column(sa.NVARCHAR(80))
    amount: Mapped[Decimal] = mapped_column(sa.Numeric(18, 2))
    request_date: Mapped[dt.date] = mapped_column(sa.Date())
    needed_on: Mapped[dt.date | None] = mapped_column(sa.Date())
    installments: Mapped[int | None] = mapped_column(sa.SmallInteger())
    remarks: Mapped[str | None] = mapped_column(sa.NVARCHAR(500))
    status: Mapped[str] = mapped_column(sa.NVARCHAR(30))
    recommendation: Mapped[str | None] = mapped_column(sa.NVARCHAR(40))
    recommendation_note: Mapped[str | None] = mapped_column(sa.NVARCHAR(500))
    recommended_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    recommended_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    committee_note: Mapped[str | None] = mapped_column(sa.NVARCHAR(500))
    decided_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    decided_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    employee_loan_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("hr.employee_loan.id"))
    disbursement_reference: Mapped[str | None] = mapped_column(sa.NVARCHAR(80))
    disbursed_on: Mapped[dt.date | None] = mapped_column(sa.Date())
    attachment_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.attachment.id"))
    created_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0), server_default=sa.FetchedValue())
    created_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    updated_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    updated_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    is_active: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.FetchedValue())
