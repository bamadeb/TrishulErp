"""Designation Goal Template tables.

Revision ID: 0111_hr_performance_goal_template
Revises: 0110_hr_performance_kpa
Created: 2026-12-30
"""

from pathlib import Path

from alembic import op

revision = "0111_hr_performance_goal_template"
down_revision = "0110_hr_performance_kpa"
branch_labels = None
depends_on = None

SQL = (Path(__file__).resolve().parents[3] / "database" / "42_hr_performance_goal_template.sql").read_text(encoding="utf-8")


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
