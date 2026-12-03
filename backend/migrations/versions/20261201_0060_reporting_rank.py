"""Configurable designation seniority and an HR-override flag on reporting history.

A smaller hierarchy_rank is more senior. Equal ranks, including two people
with the same designation, may report to each other. Reporting to a more
junior rank is stored with is_hr_override. Existing rows are not changed.

Revision ID: 0060_reporting_rank
Revises: 0059_finalize_admin
Created: 2026-12-01
"""

from alembic import op

revision = "0060_reporting_rank"
down_revision = "0059_finalize_admin"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        IF COL_LENGTH(N'hr.designation', N'hierarchy_rank') IS NULL
            ALTER TABLE hr.designation ADD hierarchy_rank INT NULL;
        IF COL_LENGTH(N'hr.reporting_assignment', N'is_hr_override') IS NULL
            ALTER TABLE hr.reporting_assignment ADD is_hr_override BIT NOT NULL
                CONSTRAINT DF_hr_reporting_assignment_is_hr_override DEFAULT (0);
    """)


def downgrade() -> None:
    op.execute("""
        IF COL_LENGTH(N'hr.reporting_assignment', N'is_hr_override') IS NOT NULL
        BEGIN
            ALTER TABLE hr.reporting_assignment DROP CONSTRAINT DF_hr_reporting_assignment_is_hr_override;
            ALTER TABLE hr.reporting_assignment DROP COLUMN is_hr_override;
        END
        IF COL_LENGTH(N'hr.designation', N'hierarchy_rank') IS NOT NULL
            ALTER TABLE hr.designation DROP COLUMN hierarchy_rank;
    """)
