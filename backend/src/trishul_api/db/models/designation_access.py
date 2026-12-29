"""The role suggested for a job title (hr.designation). Hand-written until the generator is re-run."""

import datetime as dt
from typing import Literal

import sqlalchemy as sa
from sqlalchemy.dialects import mssql
from sqlalchemy.orm import Mapped, mapped_column

from trishul_api.db.models.base import Audited, Base

DesignationAccessKind = Literal["Role", "NoLogin"]


class DesignationAccess(Audited, Base):
    """What the user form suggests for a job title. It grants nothing; no row means "choose manually"."""

    __tablename__ = "designation_access"
    __table_args__ = {"schema": "core"}

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    designation_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("hr.designation.id"), unique=True)
    access: Mapped[DesignationAccessKind] = mapped_column(sa.NVARCHAR(10))
    role_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.role.id"))
    created_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0), server_default=sa.FetchedValue())
    created_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    updated_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    updated_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
