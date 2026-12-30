"""Allow individual employee exclusion on an appraisal cycle.

Revision ID: 0101_hr_performance_cycle_exclusion
Revises: 0100_hr_performance_scorecard_module
Created: 2026-12-23
"""

from pathlib import Path

from alembic import op

revision = "0101_hr_performance_cycle_exclusion"
down_revision = "0100_hr_performance_scorecard_module"
branch_labels = None
depends_on = None

SQL = (Path(__file__).resolve().parents[3] / "database" / "31_hr_performance_cycle_exclusion.sql").read_text(encoding="utf-8")


def upgrade() -> None:
    op.execute(SQL)


def downgrade() -> None:
    op.execute(
        """
        IF COL_LENGTH(N'hr.performance_cycle_scope', N'is_excluded') IS NOT NULL
        BEGIN
            ALTER TABLE hr.performance_cycle_scope DROP CONSTRAINT DF_performance_cycle_scope_excluded;
            ALTER TABLE hr.performance_cycle_scope DROP COLUMN is_excluded;
        END
        """
    )
