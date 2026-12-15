"""Company-wise employee code sequence. One row per company; the number only moves inside the employee insert transaction."""

import datetime as dt

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from trishul_api.db.models.base import Base


class EmployeeCodeSequence(Base):
    __tablename__ = "employee_code_sequence"
    __table_args__ = {"schema": "core"}

    company_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.company.id"), primary_key=True)
    employee_code_prefix: Mapped[str] = mapped_column(sa.NVARCHAR(2))
    last_sequence_number: Mapped[int] = mapped_column(sa.Integer(), server_default=sa.text("0"))
    created_at: Mapped[dt.datetime] = mapped_column(sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP"))
    updated_at: Mapped[dt.datetime | None] = mapped_column(sa.DateTime())
