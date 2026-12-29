"""Unique work email on core.employee.

Blank and NULL emails stay allowed. Comparison follows the database collation,
which is case-insensitive on TrishulDev.

Revision ID: 0092_employee_unique_email
Revises: 0091_employee_document_categories
Created: 2026-12-22
"""

from alembic import op

revision = "0092_employee_unique_email"
down_revision = "0091_employee_document_categories"
branch_labels = None
depends_on = None

SQL = r"""
IF NOT EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE name = N'UX_core_employee_email' AND object_id = OBJECT_ID(N'core.employee')
)
    CREATE UNIQUE NONCLUSTERED INDEX UX_core_employee_email
        ON core.employee (email)
        WHERE email IS NOT NULL AND email <> N'';
"""

DOWN = r"""
IF EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE name = N'UX_core_employee_email' AND object_id = OBJECT_ID(N'core.employee')
)
    DROP INDEX UX_core_employee_email ON core.employee;
"""


def upgrade() -> None:
    op.execute(SQL)


def downgrade() -> None:
    op.execute(DOWN)
