"""Recognition committees. Members and rules are snapshotted onto each nomination.

Revision ID: 0078_award_committees
Revises: 0077_rewards
Created: 2026-12-07
"""

from alembic import op

revision = "0078_award_committees"
down_revision = "0077_rewards"
branch_labels = None
depends_on = None

COMMITTEE_SQL = """
IF OBJECT_ID(N'hr.award_committee', N'U') IS NULL
CREATE TABLE hr.award_committee (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_award_committee PRIMARY KEY,
    code NVARCHAR(20) NOT NULL,
    name NVARCHAR(120) NOT NULL,
    description NVARCHAR(500) NOT NULL,
    purpose NVARCHAR(200) NOT NULL,
    effective_from DATE NOT NULL,
    effective_to DATE NULL,
    status NVARCHAR(20) NOT NULL,
    decision_rule NVARCHAR(20) NOT NULL,
    outcome NVARCHAR(20) NOT NULL,
    quorum INT NULL,
    min_approvals INT NULL,
    deadline_days INT NULL,
    allow_abstain BIT NOT NULL CONSTRAINT DF_award_committee_abstain DEFAULT 0,
    tie_break NVARCHAR(20) NOT NULL,
    reminder_days INT NULL,
    escalate_days INT NULL,
    is_active BIT NOT NULL CONSTRAINT DF_award_committee_active DEFAULT 1,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_award_committee_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL,
    updated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL,
    CONSTRAINT UQ_award_committee_code UNIQUE (code)
);
IF OBJECT_ID(N'hr.award_committee_category', N'U') IS NULL
CREATE TABLE hr.award_committee_category (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_award_committee_category PRIMARY KEY,
    committee_id BIGINT NOT NULL CONSTRAINT FK_award_committee_category_committee REFERENCES hr.award_committee (id),
    category_id BIGINT NOT NULL CONSTRAINT FK_award_committee_category_category REFERENCES hr.award_category (id),
    fiscal_year NVARCHAR(20) NULL,
    period_label NVARCHAR(30) NULL
);
IF OBJECT_ID(N'hr.award_committee_member', N'U') IS NULL
CREATE TABLE hr.award_committee_member (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_award_committee_member PRIMARY KEY,
    committee_id BIGINT NOT NULL CONSTRAINT FK_award_committee_member_committee REFERENCES hr.award_committee (id),
    employee_id BIGINT NOT NULL CONSTRAINT FK_award_committee_member_employee REFERENCES core.employee (id),
    role NVARCHAR(30) NOT NULL,
    can_vote BIT NOT NULL,
    start_on DATE NOT NULL,
    end_on DATE NULL,
    status NVARCHAR(20) NOT NULL,
    replace_reason NVARCHAR(300) NULL,
    is_active BIT NOT NULL CONSTRAINT DF_award_committee_member_active DEFAULT 1,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_award_committee_member_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL
);
IF OBJECT_ID(N'hr.award_committee_assignment', N'U') IS NULL
CREATE TABLE hr.award_committee_assignment (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_award_committee_assignment PRIMARY KEY,
    nomination_id BIGINT NOT NULL CONSTRAINT FK_award_committee_assignment_nomination REFERENCES hr.award_nomination (id),
    committee_id BIGINT NOT NULL CONSTRAINT FK_award_committee_assignment_committee REFERENCES hr.award_committee (id),
    rule_snapshot NVARCHAR(500) NOT NULL,
    due_on DATE NULL,
    status NVARCHAR(40) NOT NULL,
    result NVARCHAR(30) NULL,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_award_committee_assignment_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL
);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_award_committee_assignment_nomination' AND object_id = OBJECT_ID(N'hr.award_committee_assignment'))
    CREATE INDEX IX_award_committee_assignment_nomination ON hr.award_committee_assignment (nomination_id);
IF OBJECT_ID(N'hr.award_committee_vote', N'U') IS NULL
CREATE TABLE hr.award_committee_vote (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_award_committee_vote PRIMARY KEY,
    assignment_id BIGINT NOT NULL CONSTRAINT FK_award_committee_vote_assignment REFERENCES hr.award_committee_assignment (id),
    employee_id BIGINT NOT NULL CONSTRAINT FK_award_committee_vote_employee REFERENCES core.employee (id),
    role_snapshot NVARCHAR(30) NOT NULL,
    decision NVARCHAR(30) NOT NULL,
    remarks NVARCHAR(500) NULL,
    decided_at DATETIME2(0) NULL
);
"""


def upgrade() -> None:
    op.execute(COMMITTEE_SQL)


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS hr.award_committee_vote;
        DROP TABLE IF EXISTS hr.award_committee_assignment;
        DROP TABLE IF EXISTS hr.award_committee_member;
        DROP TABLE IF EXISTS hr.award_committee_category;
        DROP TABLE IF EXISTS hr.award_committee;
        """
    )
