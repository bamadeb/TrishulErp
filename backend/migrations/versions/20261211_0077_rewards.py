"""Rewards and recognition: categories, nominations, notices and newsletters.

Revision ID: 0077_rewards
Revises: 0076_loan_application
Created: 2026-12-07
"""

from alembic import op

revision = "0077_rewards"
down_revision = "0076_loan_application"
branch_labels = None
depends_on = None

AWARDS_SQL = """
IF OBJECT_ID(N'hr.award_category', N'U') IS NULL
CREATE TABLE hr.award_category (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_award_category PRIMARY KEY,
    code NVARCHAR(40) NOT NULL,
    name NVARCHAR(80) NOT NULL,
    description NVARCHAR(200) NOT NULL,
    frequency NVARCHAR(20) NOT NULL,
    sort_order SMALLINT NOT NULL,
    is_active BIT NOT NULL CONSTRAINT DF_award_category_active DEFAULT 1,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_award_category_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL,
    updated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL,
    CONSTRAINT UQ_award_category_code UNIQUE (code)
);
IF OBJECT_ID(N'hr.award_policy', N'U') IS NULL
CREATE TABLE hr.award_policy (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_award_policy PRIMARY KEY,
    version INT NOT NULL,
    workflow NVARCHAR(200) NOT NULL,
    allow_manager BIT NOT NULL,
    allow_hod BIT NOT NULL,
    allow_hr BIT NOT NULL,
    allow_employee BIT NOT NULL,
    evidence_required BIT NOT NULL,
    effective_on DATE NULL,
    is_active BIT NOT NULL CONSTRAINT DF_award_policy_active DEFAULT 1,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_award_policy_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL
);
IF OBJECT_ID(N'hr.award_nomination', N'U') IS NULL
CREATE TABLE hr.award_nomination (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_award_nomination PRIMARY KEY,
    nomination_no NVARCHAR(30) NOT NULL,
    employee_id BIGINT NOT NULL CONSTRAINT FK_award_nomination_employee REFERENCES core.employee (id),
    category_id BIGINT NOT NULL CONSTRAINT FK_award_nomination_category REFERENCES hr.award_category (id),
    period_label NVARCHAR(30) NOT NULL,
    fiscal_year NVARCHAR(20) NOT NULL,
    achievement_title NVARCHAR(120) NOT NULL,
    achievement NVARCHAR(2000) NOT NULL,
    impact NVARCHAR(1000) NULL,
    evidence_note NVARCHAR(500) NULL,
    source NVARCHAR(20) NOT NULL,
    nominated_by_user_id BIGINT NULL,
    nominated_on DATE NOT NULL,
    status NVARCHAR(30) NOT NULL,
    current_step NVARCHAR(20) NOT NULL,
    workflow NVARCHAR(200) NOT NULL,
    manager_employee_id BIGINT NULL,
    hod_employee_id BIGINT NULL,
    attachment_id BIGINT NULL,
    certificate_no NVARCHAR(30) NULL,
    certificate_attachment_id BIGINT NULL,
    certificate_issued_on DATE NULL,
    decision_note NVARCHAR(500) NULL,
    decided_by_user_id BIGINT NULL,
    decided_at DATETIME2(0) NULL,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_award_nomination_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL,
    updated_at DATETIME2(0) NULL,
    updated_by_user_id BIGINT NULL,
    is_active BIT NOT NULL CONSTRAINT DF_award_nomination_active DEFAULT 1
);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_award_nomination_employee' AND object_id = OBJECT_ID(N'hr.award_nomination'))
    CREATE INDEX IX_award_nomination_employee ON hr.award_nomination (employee_id, category_id, period_label);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_award_nomination_status' AND object_id = OBJECT_ID(N'hr.award_nomination'))
    CREATE INDEX IX_award_nomination_status ON hr.award_nomination (fiscal_year, status);
IF OBJECT_ID(N'hr.award_notice', N'U') IS NULL
CREATE TABLE hr.award_notice (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_award_notice PRIMARY KEY,
    nomination_id BIGINT NOT NULL CONSTRAINT FK_award_notice_nomination REFERENCES hr.award_nomination (id),
    scope NVARCHAR(20) NOT NULL,
    title NVARCHAR(160) NOT NULL,
    body NVARCHAR(1000) NOT NULL,
    published_on DATE NOT NULL,
    expires_on DATE NULL,
    is_active BIT NOT NULL CONSTRAINT DF_award_notice_active DEFAULT 1,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_award_notice_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL
);
IF OBJECT_ID(N'hr.award_newsletter', N'U') IS NULL
CREATE TABLE hr.award_newsletter (
    id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_award_newsletter PRIMARY KEY,
    nomination_id BIGINT NOT NULL CONSTRAINT FK_award_newsletter_nomination REFERENCES hr.award_nomination (id),
    title NVARCHAR(160) NOT NULL,
    body NVARCHAR(2000) NOT NULL,
    published_on DATE NOT NULL,
    is_active BIT NOT NULL CONSTRAINT DF_award_newsletter_active DEFAULT 1,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_award_newsletter_created DEFAULT SYSUTCDATETIME(),
    created_by_user_id BIGINT NULL
);
"""


def upgrade() -> None:
    op.execute(AWARDS_SQL)


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS hr.award_newsletter;
        DROP TABLE IF EXISTS hr.award_notice;
        DROP TABLE IF EXISTS hr.award_nomination;
        DROP TABLE IF EXISTS hr.award_policy;
        DROP TABLE IF EXISTS hr.award_category;
        """
    )
