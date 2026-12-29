"""The last access review of a login (core.app_user). Hand-written until the generator is re-run."""

import datetime as dt

import sqlalchemy as sa
from sqlalchemy.dialects import mssql
from sqlalchemy.orm import Mapped, mapped_column

from trishul_api.db.models.base import Audited, Base


class AccessReview(Audited, Base):
    """The job title and branch a login's roles were last reviewed for. It grants nothing.

    The employee's title or branch differing from this row is what asks for a new review, so every way
    of changing them (employee form, transfer, rehire) is noticed.
    """

    __tablename__ = "access_review"
    __table_args__ = {"schema": "core"}

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    app_user_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.app_user.id"), unique=True)
    designation_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("hr.designation.id"))
    branch_id: Mapped[int | None] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.branch.id"))
    kept_key: Mapped[str | None] = mapped_column(sa.NVARCHAR(400))
    """The suggestion and roles that differed when someone marked them as intended."""
    reviewed_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    """Null for the starting point written by the migration."""
    reviewed_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
