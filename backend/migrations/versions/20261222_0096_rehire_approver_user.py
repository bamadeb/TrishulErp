"""Store the assigned approver login on rehire approval rows.

Revision ID: 0096_rehire_approver_user
Revises: 0095_rehire_pending_with
Created: 2026-12-22
"""

from pathlib import Path

from alembic import op

revision = "0096_rehire_approver_user"
down_revision = "0095_rehire_pending_with"
branch_labels = None
depends_on = None

SQL = (Path(__file__).resolve().parents[3] / "database" / "26_rehire_approver_user.sql").read_text(encoding="utf-8")


def upgrade() -> None:
    op.execute(SQL)


def downgrade() -> None:
    op.execute("ALTER TABLE hr.rehire_approval DROP CONSTRAINT IF EXISTS FK_hr_rehire_approval_approver_user_id")
    op.execute("ALTER TABLE hr.rehire_approval DROP COLUMN IF EXISTS approver_user_id")
