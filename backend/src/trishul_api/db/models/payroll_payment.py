"""Payroll payment batches and employee payment lines. Amounts are copied from the payslip."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.dialects import mssql
from sqlalchemy.orm import Mapped, mapped_column

from trishul_api.db.models.base import Base


class PayrollPaymentBatch(Base):
    """One generated bank file or manual payment preparation for a payroll run."""

    __tablename__ = "payroll_payment_batch"
    __table_args__ = {"schema": "hr"}

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    payroll_run_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("hr.payroll_run.id"))
    batch_key: Mapped[str] = mapped_column(sa.NVARCHAR(40))
    method: Mapped[str] = mapped_column(sa.NVARCHAR(20))
    file_type: Mapped[str] = mapped_column(sa.NVARCHAR(20))
    status: Mapped[str] = mapped_column(sa.NVARCHAR(20))
    file_name: Mapped[str | None] = mapped_column(sa.NVARCHAR(80))
    file_text: Mapped[str | None] = mapped_column(sa.UnicodeText())
    employee_count: Mapped[int] = mapped_column(sa.Integer(), default=0)
    total_amount: Mapped[Decimal] = mapped_column(sa.Numeric(18, 2), default=0)
    created_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0))
    created_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    is_active: Mapped[bool] = mapped_column(sa.Boolean(), default=True)


class PayrollPayment(Base):
    """One employee payment attempt. A later success does not change the payslip amount."""

    __tablename__ = "payroll_payment"
    __table_args__ = {"schema": "hr"}

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    batch_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("hr.payroll_payment_batch.id"))
    payroll_run_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("hr.payroll_run.id"))
    payslip_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("hr.payslip.id"))
    employee_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.employee.id"))
    amount: Mapped[Decimal] = mapped_column(sa.Numeric(18, 2))
    method: Mapped[str] = mapped_column(sa.NVARCHAR(20))
    file_type: Mapped[str] = mapped_column(sa.NVARCHAR(20))
    status: Mapped[str] = mapped_column(sa.NVARCHAR(20))
    reference: Mapped[str | None] = mapped_column(sa.NVARCHAR(40))
    payment_date: Mapped[dt.date | None] = mapped_column(sa.Date())
    reason: Mapped[str | None] = mapped_column(sa.NVARCHAR(500))
    created_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0))
    created_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    updated_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    updated_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    is_active: Mapped[bool] = mapped_column(sa.Boolean(), default=True)
