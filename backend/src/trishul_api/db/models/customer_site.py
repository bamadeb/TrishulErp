"""Customer sites and machine moves (migration 0090). Hand-written until the model generator is re-run; the
generated CustomerSite class stays untouched.

core.customer_site.site_type          Office / Site / Project
core.customer_site.location_set_*     who saved the site's GPS location, when, and how accurate it was
core.machine_site_history             each move of a machine between a customer's sites
"""

import datetime as dt
from typing import Literal

import sqlalchemy as sa
from sqlalchemy.dialects import mssql
from sqlalchemy.orm import Mapped, mapped_column

from trishul_api.db.models.base import Base
from trishul_api.db.models.generated.core import CustomerSite

SiteType = Literal["Office", "Site", "Project"]
SITE_TYPES: tuple[SiteType, ...] = ("Office", "Site", "Project")
SiteMoveSource = Literal["Office", "Engineer"]

if "site_type" not in CustomerSite.__table__.c:
    CustomerSite.site_type = sa.Column("site_type", sa.NVARCHAR(20), nullable=False, server_default=sa.text("'Office'"))
    CustomerSite.location_set_at = sa.Column("location_set_at", mssql.DATETIME2(0), nullable=True)
    CustomerSite.location_set_by_user_id = sa.Column("location_set_by_user_id", sa.BigInteger(), nullable=True)
    CustomerSite.location_accuracy_m = sa.Column("location_accuracy_m", sa.Numeric(7, 1), nullable=True)


class MachineSiteHistory(Base):
    """One stay of a machine at a site: from when, until when (open = where it is now), who moved it."""

    __tablename__ = "machine_site_history"
    __table_args__ = {"schema": "core"}

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    machine_unit_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.machine_unit.id"))
    customer_site_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.customer_site.id"))
    from_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0))
    to_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    source: Mapped[str] = mapped_column(sa.NVARCHAR(20))
    reason: Mapped[str | None] = mapped_column(sa.NVARCHAR(200))
    service_call_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("svc.service_call.id"))
    created_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0), server_default=sa.FetchedValue())
    created_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    updated_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    updated_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())


__all__ = ["SITE_TYPES", "MachineSiteHistory", "SiteMoveSource", "SiteType"]
