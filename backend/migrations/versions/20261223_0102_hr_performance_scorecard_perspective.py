"""Add description, department, and status on scorecard perspectives.

Revision ID: 0102_hr_performance_scorecard_perspective
Revises: 0101_hr_performance_cycle_exclusion
Created: 2026-12-23
"""

from pathlib import Path

from alembic import op

revision = "0102_hr_performance_scorecard_perspective"
down_revision = "0101_hr_performance_cycle_exclusion"
branch_labels = None
depends_on = None

SQL = (Path(__file__).resolve().parents[3] / "database" / "32_hr_performance_scorecard_perspective.sql").read_text(encoding="utf-8")


def upgrade() -> None:
    op.execute(SQL)


def downgrade() -> None:
    op.execute(
        """
        IF EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'UQ_performance_scorecard_perspective_name' AND object_id = OBJECT_ID(N'hr.performance_scorecard_perspective'))
            DROP INDEX UQ_performance_scorecard_perspective_name ON hr.performance_scorecard_perspective;
        IF EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name = N'FK_performance_scorecard_perspective_department')
            ALTER TABLE hr.performance_scorecard_perspective DROP CONSTRAINT FK_performance_scorecard_perspective_department;
        IF COL_LENGTH(N'hr.performance_scorecard_perspective', N'status') IS NOT NULL
        BEGIN
            ALTER TABLE hr.performance_scorecard_perspective DROP CONSTRAINT DF_performance_scorecard_perspective_status;
            ALTER TABLE hr.performance_scorecard_perspective DROP COLUMN status;
        END
        IF COL_LENGTH(N'hr.performance_scorecard_perspective', N'department_id') IS NOT NULL
            ALTER TABLE hr.performance_scorecard_perspective DROP COLUMN department_id;
        IF COL_LENGTH(N'hr.performance_scorecard_perspective', N'description') IS NOT NULL
            ALTER TABLE hr.performance_scorecard_perspective DROP COLUMN description;
        """
    )
