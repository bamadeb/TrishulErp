"""Persist goal publish, confirmation, and revision status.

Revision ID: 0105_hr_performance_goal_publish
Revises: 0104_hr_performance_kpi_direction
Created: 2026-12-24
"""

from pathlib import Path

from alembic import op

revision = "0105_hr_performance_goal_publish"
down_revision = "0104_hr_performance_kpi_direction"
branch_labels = None
depends_on = None

SQL = (Path(__file__).resolve().parents[3] / "database" / "35_hr_performance_goal_publish.sql").read_text(encoding="utf-8")


def upgrade() -> None:
    current: list[str] = []
    batches: list[str] = []
    for line in SQL.splitlines():
        if line.strip() == "GO":
            batches.append("\n".join(current))
            current = []
        else:
            current.append(line)
    if current:
        batches.append("\n".join(current))
    for statement in batches:
        statement = statement.strip()
        if statement:
            op.execute(statement)


def downgrade() -> None:
    op.execute("SELECT 1")
