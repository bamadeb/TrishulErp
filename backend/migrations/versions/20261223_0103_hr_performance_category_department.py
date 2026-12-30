"""Add applicable department on goal categories.

Revision ID: 0103_hr_performance_category_department
Revises: 0102_hr_performance_scorecard_perspective
Created: 2026-12-23
"""

from pathlib import Path

from alembic import op

revision = "0103_hr_performance_category_department"
down_revision = "0102_hr_performance_scorecard_perspective"
branch_labels = None
depends_on = None

SQL = (Path(__file__).resolve().parents[3] / "database" / "33_hr_performance_category_department.sql").read_text(encoding="utf-8")


def upgrade() -> None:
    op.execute(SQL)


def downgrade() -> None:
    op.execute(
        """
        IF EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name = N'FK_performance_rating_config_department')
            ALTER TABLE hr.performance_rating_config DROP CONSTRAINT FK_performance_rating_config_department;
        IF COL_LENGTH(N'hr.performance_rating_config', N'department_id') IS NOT NULL
            ALTER TABLE hr.performance_rating_config DROP COLUMN department_id;
        """
    )
