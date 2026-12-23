"""Repair approved rehire requests that did not finish employee activation.

Revision ID: 0097_rehire_activation_repair
Revises: 0096_rehire_approver_user
Created: 2026-12-22
"""

from pathlib import Path

from alembic import op

revision = "0097_rehire_activation_repair"
down_revision = "0096_rehire_approver_user"
branch_labels = None
depends_on = None

SQL = (Path(__file__).resolve().parents[3] / "database" / "27_rehire_activation_repair.sql").read_text(encoding="utf-8")


def upgrade() -> None:
    op.execute(SQL)


def downgrade() -> None:
    pass
