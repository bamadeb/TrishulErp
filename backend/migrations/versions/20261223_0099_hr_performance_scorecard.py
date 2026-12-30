"""Balanced scorecard fields for HR performance.

Revision ID: 0099_hr_performance_scorecard
Revises: 0098_employee_transfer
Created: 2026-12-23
"""

from pathlib import Path

from alembic import op

revision = "0099_hr_performance_scorecard"
down_revision = "0098_employee_transfer"
branch_labels = None
depends_on = None

SQL = (Path(__file__).resolve().parents[3] / "database" / "29_hr_performance_scorecard.sql").read_text(encoding="utf-8")


def upgrade() -> None:
    op.execute(SQL)


def downgrade() -> None:
    op.execute(
        """
        DELETE FROM hr.performance_rating_config WHERE kind = N'perspective';
        """
    )
