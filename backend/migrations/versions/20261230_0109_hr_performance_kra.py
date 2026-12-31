"""KRA Master and KPI mapping for HR performance.

Revision ID: 0109_hr_performance_kra
Revises: 0108_can_take_service_calls
Created: 2026-12-30
"""

from pathlib import Path

from alembic import op

revision = "0109_hr_performance_kra"
down_revision = "0108_can_take_service_calls"
branch_labels = None
depends_on = None

SQL = (Path(__file__).resolve().parents[3] / "database" / "40_hr_performance_kra.sql").read_text(encoding="utf-8")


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
