# Hand-written until the model generator is re-run. Keep these columns in step with
# migration 0073_presales_performance.

"""Pre-sales tasks and ratings: task categories and types, rating criteria, assessments, ratings and their history."""

import datetime as dt
from decimal import Decimal
from typing import Literal

import sqlalchemy as sa
from sqlalchemy.dialects import mssql
from sqlalchemy.orm import Mapped, declared_attr, mapped_column

from trishul_api.db.models.base import Base

_SCHEMA = {"schema": "pre"}

RatingSubject = Literal["Lead", "Opportunity", "Activity"]
RatingSource = Literal["Calculated", "Manual", "Manual cleared"]


class _Standard:
    """created/updated/is_active/row_version, as on every Trishul table."""

    created_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0), server_default=sa.FetchedValue())
    created_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    updated_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    updated_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    is_active: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.FetchedValue())
    row_version: Mapped[bytes] = mapped_column(
        mssql.ROWVERSION(), server_default=sa.FetchedValue(), server_onupdate=sa.FetchedValue()
    )

    @declared_attr.directive
    def __mapper_args__(cls) -> dict[str, object]:
        return {"version_id_col": cls.__table__.c.row_version, "version_id_generator": False}  # type: ignore[attr-defined]


class TaskCategory(_Standard, Base):
    """Lead generation, opportunity development: what a task is for."""

    __tablename__ = "task_category"
    __table_args__ = _SCHEMA

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    code: Mapped[str] = mapped_column(sa.NVARCHAR(20))
    name: Mapped[str] = mapped_column(sa.NVARCHAR(80))
    sort_order: Mapped[int] = mapped_column(sa.Integer(), server_default=sa.FetchedValue())


class TaskType(_Standard, Base):
    """One kind of task ("Make customer calls"); contact types count as having reached the customer."""

    __tablename__ = "task_type"
    __table_args__ = _SCHEMA

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    task_category_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("pre.task_category.id"))
    code: Mapped[str] = mapped_column(sa.NVARCHAR(30))
    name: Mapped[str] = mapped_column(sa.NVARCHAR(120))
    is_customer_contact: Mapped[bool] = mapped_column(sa.Boolean(), server_default=sa.FetchedValue())
    sort_order: Mapped[int] = mapped_column(sa.Integer(), server_default=sa.FetchedValue())


class RatingCriterion(_Standard, Base):
    """A criterion of a rating and how much it counts (weights need not add to 100: they are relative)."""

    __tablename__ = "rating_criterion"
    __table_args__ = _SCHEMA

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    subject: Mapped[RatingSubject] = mapped_column(sa.NVARCHAR(20))
    code: Mapped[str] = mapped_column(sa.NVARCHAR(30))
    name: Mapped[str] = mapped_column(sa.NVARCHAR(80))
    description: Mapped[str | None] = mapped_column(sa.NVARCHAR(300))
    weight: Mapped[Decimal] = mapped_column(sa.Numeric(5, 2))
    sort_order: Mapped[int] = mapped_column(sa.Integer(), server_default=sa.FetchedValue())


class RatingAssessment(Base):
    """A person's answer, 1 to 5, for one criterion of one lead or deal. It beats the value worked out from the data."""

    __tablename__ = "rating_assessment"
    __table_args__ = _SCHEMA

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    subject: Mapped[str] = mapped_column(sa.NVARCHAR(20))
    entity_id: Mapped[int] = mapped_column(sa.BigInteger())
    rating_criterion_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("pre.rating_criterion.id"))
    score: Mapped[int] = mapped_column(sa.SmallInteger())
    remarks: Mapped[str | None] = mapped_column(sa.NVARCHAR(300))
    assessed_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    assessed_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0), server_default=sa.FetchedValue())


class EntityRating(Base):
    """The rating of a lead or deal: worked out from the criteria, optionally overridden by a manager (with a reason)."""

    __tablename__ = "entity_rating"
    __table_args__ = _SCHEMA

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    subject: Mapped[str] = mapped_column(sa.NVARCHAR(20))
    entity_id: Mapped[int] = mapped_column(sa.BigInteger())
    employee_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    calculated_score: Mapped[Decimal | None] = mapped_column(sa.Numeric(4, 2))
    calculated_stars: Mapped[int | None] = mapped_column(sa.SmallInteger())
    criteria_used: Mapped[int] = mapped_column(sa.SmallInteger(), server_default=sa.FetchedValue())
    criteria_total: Mapped[int] = mapped_column(sa.SmallInteger(), server_default=sa.FetchedValue())
    manual_stars: Mapped[int | None] = mapped_column(sa.SmallInteger())
    manual_reason: Mapped[str | None] = mapped_column(sa.NVARCHAR(300))
    manual_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    manual_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    stars: Mapped[int | None] = mapped_column(sa.SmallInteger())
    calculated_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0), server_default=sa.FetchedValue())
    row_version: Mapped[bytes] = mapped_column(
        mssql.ROWVERSION(), server_default=sa.FetchedValue(), server_onupdate=sa.FetchedValue()
    )

    __mapper_args__ = {"version_id_col": row_version, "version_id_generator": False}


class PerformanceRating(Base):
    """A salesperson's activity-performance rating for one month."""

    __tablename__ = "performance_rating"
    __table_args__ = _SCHEMA

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    employee_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.employee.id"))
    period_month: Mapped[dt.date] = mapped_column(sa.Date())
    score: Mapped[Decimal | None] = mapped_column(sa.Numeric(4, 2))
    stars: Mapped[int | None] = mapped_column(sa.SmallInteger())
    breakdown: Mapped[str | None] = mapped_column(sa.NVARCHAR(1000))
    calculated_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0), server_default=sa.FetchedValue())
    row_version: Mapped[bytes] = mapped_column(
        mssql.ROWVERSION(), server_default=sa.FetchedValue(), server_onupdate=sa.FetchedValue()
    )

    __mapper_args__ = {"version_id_col": row_version, "version_id_generator": False}


class RatingHistory(Base):
    """Every change of a rating, who made it and why."""

    __tablename__ = "rating_history"
    __table_args__ = _SCHEMA

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    subject: Mapped[str] = mapped_column(sa.NVARCHAR(20))
    entity_id: Mapped[int] = mapped_column(sa.BigInteger())
    employee_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    old_stars: Mapped[int | None] = mapped_column(sa.SmallInteger())
    new_stars: Mapped[int | None] = mapped_column(sa.SmallInteger())
    old_score: Mapped[Decimal | None] = mapped_column(sa.Numeric(4, 2))
    new_score: Mapped[Decimal | None] = mapped_column(sa.Numeric(4, 2))
    source: Mapped[RatingSource] = mapped_column(sa.NVARCHAR(20))
    reason: Mapped[str | None] = mapped_column(sa.NVARCHAR(300))
    changed_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    changed_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0), server_default=sa.FetchedValue())


class PerformanceRule(_Standard, Base):
    """A business rule behind the sales performance ratings (migration 0075).

    A measure scores 1 at `floor_value` (or worse) up to 5 at `target_value` (or better); `weight` is relative in its
    section. Section OVERALL has one row per section whose weight decides how much it counts in the overall rating.
    """

    __tablename__ = "performance_rule"
    __table_args__ = _SCHEMA

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    section: Mapped[str] = mapped_column(sa.NVARCHAR(10))
    code: Mapped[str] = mapped_column(sa.NVARCHAR(30))
    name: Mapped[str] = mapped_column(sa.NVARCHAR(80))
    description: Mapped[str | None] = mapped_column(sa.NVARCHAR(300))
    unit: Mapped[str] = mapped_column(sa.NVARCHAR(10))
    weight: Mapped[Decimal] = mapped_column(sa.Numeric(5, 2))
    floor_value: Mapped[Decimal | None] = mapped_column(sa.Numeric(12, 2))
    target_value: Mapped[Decimal | None] = mapped_column(sa.Numeric(12, 2))
    sort_order: Mapped[int] = mapped_column(sa.Integer(), server_default=sa.FetchedValue())
