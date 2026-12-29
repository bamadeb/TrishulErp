"""Employee transfer requests, approvals, and permissions.

Revision ID: 0098_employee_transfer
Revises: 0097_rehire_activation_repair
Created: 2026-12-23
"""

from pathlib import Path

from alembic import op

revision = "0098_employee_transfer"
down_revision = "0097_rehire_activation_repair"
branch_labels = None
depends_on = None

SQL = (Path(__file__).resolve().parents[3] / "database" / "28_employee_transfer.sql").read_text(encoding="utf-8")


def upgrade() -> None:
    op.execute(SQL)


def downgrade() -> None:
    op.execute("DELETE rp FROM core.role_permission rp JOIN core.permission p ON p.id = rp.permission_id WHERE p.code LIKE N'hr.transfer.%'")
    op.execute("DELETE FROM core.permission WHERE code LIKE N'hr.transfer.%'")
    op.execute("DROP TABLE IF EXISTS hr.employee_transfer_approval")
    op.execute("DROP TABLE IF EXISTS hr.employee_transfer")
