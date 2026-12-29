"""Rehire Pending With approver and approval history.

Revision ID: 0095_rehire_pending_with
Revises: 0094_rehire_workflow
Created: 2026-12-22
"""

from pathlib import Path

from alembic import op

revision = "0095_rehire_pending_with"
down_revision = "0094_rehire_workflow"
branch_labels = None
depends_on = None

SQL = (Path(__file__).resolve().parents[3] / "database" / "25_rehire_pending_with.sql").read_text(encoding="utf-8")


def upgrade() -> None:
    op.execute(SQL)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS hr.rehire_approval")
    op.execute("ALTER TABLE hr.rehire_request DROP CONSTRAINT IF EXISTS FK_hr_rehire_request_hr_approver_employee_id")
