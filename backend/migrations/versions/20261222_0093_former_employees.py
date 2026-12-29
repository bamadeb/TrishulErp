"""Exit-reason master, rehire eligibility, and rehire requests.

Revision ID: 0093_former_employees
Revises: 0092_employee_unique_email
Created: 2026-12-22
"""

from pathlib import Path

from alembic import op

revision = "0093_former_employees"
down_revision = "0092_employee_unique_email"
branch_labels = None
depends_on = None

SQL = (Path(__file__).resolve().parents[3] / "database" / "23_former_employees.sql").read_text(encoding="utf-8")


def upgrade() -> None:
    op.execute(SQL)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS UX_hr_rehire_request_pending ON hr.rehire_request")
    op.execute("DROP TABLE IF EXISTS hr.rehire_request")
