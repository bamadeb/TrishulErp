"""The work of a job title (hr.designation). Hand-written until the generator is re-run."""

import datetime as dt

import sqlalchemy as sa
from sqlalchemy.dialects import mssql
from sqlalchemy.orm import Mapped, mapped_column

from trishul_api.db.models.base import Audited, Base


class DesignationDuty(Audited, Base):
    """One duty of a job title. It only informs: it grants no access and assigns no work."""

    __tablename__ = "designation_duty"
    __table_args__ = (sa.UniqueConstraint("designation_id", "sort_order"), {"schema": "hr"})

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    designation_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("hr.designation.id"))
    sort_order: Mapped[int] = mapped_column(sa.Integer())
    duty: Mapped[str] = mapped_column(sa.NVARCHAR(500))
    created_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0), server_default=sa.FetchedValue())
    created_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
