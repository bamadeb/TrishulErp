"""Allow HR document categories on core.attachment.

Aadhaar, PAN, Educational and Experience can be stored with an employee document.
Existing categories stay valid.

Revision ID: 0091_employee_document_categories
Revises: 0090_employee_identity
Created: 2026-12-22
"""

from alembic import op

revision = "0091_employee_document_categories"
down_revision = "0090_employee_identity"
branch_labels = None
depends_on = None

SQL = r"""
IF EXISTS (
    SELECT 1 FROM sys.check_constraints
    WHERE name = N'CK_core_attachment_category' AND parent_object_id = OBJECT_ID(N'core.attachment')
)
    ALTER TABLE core.attachment DROP CONSTRAINT CK_core_attachment_category;
ALTER TABLE core.attachment ADD CONSTRAINT CK_core_attachment_category
    CHECK ([category] IN (
        N'Photo', N'Signature', N'Report PDF', N'Document', N'Invoice', N'Other',
        N'Aadhaar', N'PAN', N'Educational', N'Experience'
    ));
"""

DOWN = r"""
IF EXISTS (
    SELECT 1 FROM sys.check_constraints
    WHERE name = N'CK_core_attachment_category' AND parent_object_id = OBJECT_ID(N'core.attachment')
)
    ALTER TABLE core.attachment DROP CONSTRAINT CK_core_attachment_category;
ALTER TABLE core.attachment ADD CONSTRAINT CK_core_attachment_category
    CHECK ([category] IN (N'Photo', N'Signature', N'Report PDF', N'Document', N'Invoice', N'Other'));
"""


def upgrade() -> None:
    for statement in SQL.split(";"):
        if statement.strip():
            op.execute(statement)


def downgrade() -> None:
    for statement in DOWN.split(";"):
        if statement.strip():
            op.execute(statement)
