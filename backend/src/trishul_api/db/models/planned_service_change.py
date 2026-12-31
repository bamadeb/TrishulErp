"""What happened to a planned service (svc.planned_service). Hand-written until the generator is re-run."""

import datetime as dt
from typing import Literal

import sqlalchemy as sa
from sqlalchemy.dialects import mssql
from sqlalchemy.orm import Mapped, mapped_column

from trishul_api.db.models.base import Base

PlannedServiceAction = Literal[
    "Created", "Moved", "Assigned", "Call raised", "Done", "Skipped", "Cancelled", "Reopened"
]


class PlannedServiceChange(Base):
    """One change of a planned service: rows are only added, never edited."""

    __tablename__ = "planned_service_change"
    __table_args__ = {"schema": "svc"}

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    planned_service_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("svc.planned_service.id"))
    action: Mapped[PlannedServiceAction] = mapped_column(sa.NVARCHAR(20))
    from_date: Mapped[dt.date | None] = mapped_column(sa.Date())
    to_date: Mapped[dt.date | None] = mapped_column(sa.Date())
    reason: Mapped[str | None] = mapped_column(sa.NVARCHAR(300))
    created_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0), server_default=sa.FetchedValue())
    created_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
