"""Balanced Scorecard master, results and KPI achievement fields.

Revision ID: 0100_hr_performance_scorecard_module
Revises: 0099_hr_performance_scorecard
Created: 2026-12-23
"""

from pathlib import Path

from alembic import op

revision = "0100_hr_performance_scorecard_module"
down_revision = "0099_hr_performance_scorecard"
branch_labels = None
depends_on = None

SQL = (Path(__file__).resolve().parents[3] / "database" / "30_hr_performance_scorecard_module.sql").read_text(encoding="utf-8")


def upgrade() -> None:
    op.execute(SQL)


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS hr.performance_scorecard_history;
        DROP TABLE IF EXISTS hr.performance_scorecard_result;
        DROP TABLE IF EXISTS hr.performance_scorecard_perspective;
        DROP TABLE IF EXISTS hr.performance_scorecard;
        """
    )
