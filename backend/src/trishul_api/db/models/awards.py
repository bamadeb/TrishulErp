"""Rewards and recognition. Winners stay linked to core.employee; there is no cash amount."""

import datetime as dt

import sqlalchemy as sa
from sqlalchemy.dialects import mssql
from sqlalchemy.orm import Mapped, mapped_column

from trishul_api.db.models.base import Base


class AwardCategory(Base):
    __tablename__ = "award_category"
    __table_args__ = {"schema": "hr"}

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    code: Mapped[str] = mapped_column(sa.NVARCHAR(40))
    name: Mapped[str] = mapped_column(sa.NVARCHAR(80))
    description: Mapped[str] = mapped_column(sa.NVARCHAR(200))
    frequency: Mapped[str] = mapped_column(sa.NVARCHAR(20))
    sort_order: Mapped[int] = mapped_column(sa.SmallInteger())
    is_active: Mapped[bool] = mapped_column(sa.Boolean())
    created_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0))
    created_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    updated_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    updated_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())


class AwardPolicy(Base):
    """One active row. A save inserts the next version and retires the previous row."""

    __tablename__ = "award_policy"
    __table_args__ = {"schema": "hr"}

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    version: Mapped[int] = mapped_column(sa.Integer())
    workflow: Mapped[str] = mapped_column(sa.NVARCHAR(200))
    allow_manager: Mapped[bool] = mapped_column(sa.Boolean())
    allow_hod: Mapped[bool] = mapped_column(sa.Boolean())
    allow_hr: Mapped[bool] = mapped_column(sa.Boolean())
    allow_employee: Mapped[bool] = mapped_column(sa.Boolean())
    evidence_required: Mapped[bool] = mapped_column(sa.Boolean())
    effective_on: Mapped[dt.date | None] = mapped_column(sa.Date())
    is_active: Mapped[bool] = mapped_column(sa.Boolean())
    created_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0))
    created_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())


class AwardNomination(Base):
    __tablename__ = "award_nomination"
    __table_args__ = {"schema": "hr"}

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    nomination_no: Mapped[str] = mapped_column(sa.NVARCHAR(30))
    employee_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.employee.id"))
    category_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("hr.award_category.id"))
    period_label: Mapped[str] = mapped_column(sa.NVARCHAR(30))
    fiscal_year: Mapped[str] = mapped_column(sa.NVARCHAR(20))
    achievement_title: Mapped[str] = mapped_column(sa.NVARCHAR(120))
    achievement: Mapped[str] = mapped_column(sa.NVARCHAR(2000))
    impact: Mapped[str | None] = mapped_column(sa.NVARCHAR(1000))
    evidence_note: Mapped[str | None] = mapped_column(sa.NVARCHAR(500))
    source: Mapped[str] = mapped_column(sa.NVARCHAR(20))
    nominated_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    nominated_on: Mapped[dt.date] = mapped_column(sa.Date())
    status: Mapped[str] = mapped_column(sa.NVARCHAR(30))
    current_step: Mapped[str] = mapped_column(sa.NVARCHAR(20))
    workflow: Mapped[str] = mapped_column(sa.NVARCHAR(200))
    manager_employee_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    hod_employee_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    attachment_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    certificate_no: Mapped[str | None] = mapped_column(sa.NVARCHAR(30))
    certificate_attachment_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    certificate_issued_on: Mapped[dt.date | None] = mapped_column(sa.Date())
    decision_note: Mapped[str | None] = mapped_column(sa.NVARCHAR(500))
    decided_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    decided_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    created_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0))
    created_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    updated_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    updated_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    is_active: Mapped[bool] = mapped_column(sa.Boolean())


class AwardNotice(Base):
    __tablename__ = "award_notice"
    __table_args__ = {"schema": "hr"}

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    nomination_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("hr.award_nomination.id"))
    scope: Mapped[str] = mapped_column(sa.NVARCHAR(20))
    title: Mapped[str] = mapped_column(sa.NVARCHAR(160))
    body: Mapped[str] = mapped_column(sa.NVARCHAR(1000))
    published_on: Mapped[dt.date] = mapped_column(sa.Date())
    expires_on: Mapped[dt.date | None] = mapped_column(sa.Date())
    is_active: Mapped[bool] = mapped_column(sa.Boolean())
    created_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0))
    created_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())


class AwardNewsletter(Base):
    __tablename__ = "award_newsletter"
    __table_args__ = {"schema": "hr"}

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    nomination_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("hr.award_nomination.id"))
    title: Mapped[str] = mapped_column(sa.NVARCHAR(160))
    body: Mapped[str] = mapped_column(sa.NVARCHAR(2000))
    published_on: Mapped[dt.date] = mapped_column(sa.Date())
    is_active: Mapped[bool] = mapped_column(sa.Boolean())
    created_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0))
    created_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())


class AwardCommittee(Base):
    __tablename__ = "award_committee"
    __table_args__ = {"schema": "hr"}

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    code: Mapped[str] = mapped_column(sa.NVARCHAR(20))
    name: Mapped[str] = mapped_column(sa.NVARCHAR(120))
    description: Mapped[str] = mapped_column(sa.NVARCHAR(500))
    purpose: Mapped[str] = mapped_column(sa.NVARCHAR(200))
    effective_from: Mapped[dt.date] = mapped_column(sa.Date())
    effective_to: Mapped[dt.date | None] = mapped_column(sa.Date())
    status: Mapped[str] = mapped_column(sa.NVARCHAR(20))
    decision_rule: Mapped[str] = mapped_column(sa.NVARCHAR(20))
    outcome: Mapped[str] = mapped_column(sa.NVARCHAR(20))
    quorum: Mapped[int | None] = mapped_column(sa.Integer())
    min_approvals: Mapped[int | None] = mapped_column(sa.Integer())
    deadline_days: Mapped[int | None] = mapped_column(sa.Integer())
    allow_abstain: Mapped[bool] = mapped_column(sa.Boolean())
    tie_break: Mapped[str] = mapped_column(sa.NVARCHAR(20))
    reminder_days: Mapped[int | None] = mapped_column(sa.Integer())
    escalate_days: Mapped[int | None] = mapped_column(sa.Integer())
    is_active: Mapped[bool] = mapped_column(sa.Boolean())
    created_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0))
    created_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())
    updated_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
    updated_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())


class AwardCommitteeCategory(Base):
    __tablename__ = "award_committee_category"
    __table_args__ = {"schema": "hr"}

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    committee_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("hr.award_committee.id"))
    category_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("hr.award_category.id"))
    fiscal_year: Mapped[str | None] = mapped_column(sa.NVARCHAR(20))
    period_label: Mapped[str | None] = mapped_column(sa.NVARCHAR(30))


class AwardCommitteeMember(Base):
    __tablename__ = "award_committee_member"
    __table_args__ = {"schema": "hr"}

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    committee_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("hr.award_committee.id"))
    employee_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.employee.id"))
    role: Mapped[str] = mapped_column(sa.NVARCHAR(30))
    can_vote: Mapped[bool] = mapped_column(sa.Boolean())
    start_on: Mapped[dt.date] = mapped_column(sa.Date())
    end_on: Mapped[dt.date | None] = mapped_column(sa.Date())
    status: Mapped[str] = mapped_column(sa.NVARCHAR(20))
    replace_reason: Mapped[str | None] = mapped_column(sa.NVARCHAR(300))
    is_active: Mapped[bool] = mapped_column(sa.Boolean())
    created_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0))
    created_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())


class AwardCommitteeAssignment(Base):
    __tablename__ = "award_committee_assignment"
    __table_args__ = {"schema": "hr"}

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    nomination_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("hr.award_nomination.id"))
    committee_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("hr.award_committee.id"))
    rule_snapshot: Mapped[str] = mapped_column(sa.NVARCHAR(500))
    due_on: Mapped[dt.date | None] = mapped_column(sa.Date())
    status: Mapped[str] = mapped_column(sa.NVARCHAR(40))
    result: Mapped[str | None] = mapped_column(sa.NVARCHAR(30))
    created_at: Mapped[dt.datetime] = mapped_column(mssql.DATETIME2(0))
    created_by_user_id: Mapped[int | None] = mapped_column(sa.BigInteger())


class AwardCommitteeVote(Base):
    __tablename__ = "award_committee_vote"
    __table_args__ = {"schema": "hr"}

    id: Mapped[int] = mapped_column(sa.BigInteger(), primary_key=True)
    assignment_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("hr.award_committee_assignment.id"))
    employee_id: Mapped[int] = mapped_column(sa.BigInteger(), sa.ForeignKey("core.employee.id"))
    role_snapshot: Mapped[str] = mapped_column(sa.NVARCHAR(30))
    decision: Mapped[str] = mapped_column(sa.NVARCHAR(30))
    remarks: Mapped[str | None] = mapped_column(sa.NVARCHAR(500))
    decided_at: Mapped[dt.datetime | None] = mapped_column(mssql.DATETIME2(0))
