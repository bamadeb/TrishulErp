"""Add KPI direction on goal assignments.

Revision ID: 0104_hr_performance_kpi_direction
Revises: 0103_hr_performance_category_department
Created: 2026-12-23
"""

from pathlib import Path

from alembic import op

revision = "0104_hr_performance_kpi_direction"
down_revision = "0103_hr_performance_category_department"
branch_labels = None
depends_on = None

SQL = (Path(__file__).resolve().parents[3] / "database" / "34_hr_performance_kpi_direction.sql").read_text(encoding="utf-8")


def upgrade() -> None:
    for batch in SQL.split("GO"):
        statement = batch.strip()
        if statement:
            op.execute(statement)


def downgrade() -> None:
    op.execute(
        """
        IF COL_LENGTH(N'hr.performance_goal_kpi', N'direction') IS NOT NULL
            ALTER TABLE hr.performance_goal_kpi DROP COLUMN direction;
        """
    )
