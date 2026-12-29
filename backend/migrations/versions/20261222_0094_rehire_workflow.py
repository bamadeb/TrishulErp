"""Rehire workflow stages and department HOD assignment.

Revision ID: 0094_rehire_workflow
Revises: 0093_former_employees
Created: 2026-12-22
"""

from pathlib import Path

from alembic import op

revision = "0094_rehire_workflow"
down_revision = "0093_former_employees"
branch_labels = None
depends_on = None

SQL = (Path(__file__).resolve().parents[3] / "database" / "24_rehire_workflow.sql").read_text(encoding="utf-8")


def upgrade() -> None:
    op.execute(SQL)


def downgrade() -> None:
    op.execute("ALTER TABLE hr.rehire_request DROP CONSTRAINT IF EXISTS CK_hr_rehire_request_stage")
    op.execute("ALTER TABLE hr.rehire_request DROP CONSTRAINT IF EXISTS FK_hr_rehire_request_hod_employee_id")
