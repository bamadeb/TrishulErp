"""Insurance and finance on a machine (migration 0091). Hand-written until the model generator is re-run."""

import datetime as dt
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.dialects import mssql
from sqlalchemy.orm import Mapped, mapped_column

from trishul_api.db.models.base import Base


class MachineInsurance(Base):
    """One insurance policy on a machine; a renewal is a new row."""

    __tablename__ = "machine_insurance"
    __table_args__ = {"schema": "core"}

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    machine_unit_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.machine_unit.id"))
    insurer_name: Mapped[str] = mapped_column(sa.NVARCHAR(120))
    policy_number: Mapped[str | None] = mapped_column(sa.NVARCHAR(60))
    cover_type: Mapped[str | None] = mapped_column(sa.NVARCHAR(60))
    start_date: Mapped[dt.date | None] = mapped_column(sa.Date())
    end_date: Mapped[dt.date] = mapped_column(sa.Date())
    insured_value: Mapped[Decimal | None] = mapped_column(sa.Numeric(18, 2))
    premium: Mapped[Decimal | None] = mapped_column(sa.Numeric(18, 2))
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


class MachineFinance(Base):
    """One loan on a machine, from a bank / NBFC in pre.financer."""

    __tablename__ = "machine_finance"
    __table_args__ = {"schema": "core"}

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    machine_unit_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.machine_unit.id"))
    financer_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("pre.financer.id"))
    loan_account_no: Mapped[str | None] = mapped_column(sa.NVARCHAR(60))
    loan_amount: Mapped[Decimal | None] = mapped_column(sa.Numeric(18, 2))
    emi_amount: Mapped[Decimal | None] = mapped_column(sa.Numeric(18, 2))
    start_date: Mapped[dt.date | None] = mapped_column(sa.Date())
    end_date: Mapped[dt.date] = mapped_column(sa.Date())
    closed_on: Mapped[dt.date | None] = mapped_column(sa.Date())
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


__all__ = ["MachineFinance", "MachineInsurance"]
