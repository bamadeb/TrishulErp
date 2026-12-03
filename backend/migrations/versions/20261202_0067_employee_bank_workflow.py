"""Bank-detail workflow columns on the existing employee profile.

Revision ID: 0067_employee_bank_workflow
Revises: 0065_hr_payroll_access
Created: 2026-12-02
"""

from alembic import op

revision = "0067_employee_bank_workflow"
down_revision = "0065_hr_payroll_access"
branch_labels = None
depends_on = None

_COLUMNS = (
    ("bank_account_holder", "NVARCHAR(120) NULL"),
    ("bank_branch", "NVARCHAR(120) NULL"),
    ("bank_account_type", "NVARCHAR(30) NULL"),
    ("bank_status", "NVARCHAR(30) NULL"),
    ("bank_remarks", "NVARCHAR(500) NULL"),
    ("bank_proof_attachment_id", "BIGINT NULL"),
    ("bank_initiated_at", "DATETIME2(0) NULL"),
    ("bank_submitted_at", "DATETIME2(0) NULL"),
    ("bank_decided_at", "DATETIME2(0) NULL"),
    ("bank_decided_by_user_id", "BIGINT NULL"),
)


def upgrade() -> None:
    for name, definition in _COLUMNS:
        op.execute(
            f"""
            IF COL_LENGTH(N'hr.employee_profile', N'{name}') IS NULL
                ALTER TABLE hr.employee_profile ADD {name} {definition};
            """
        )


def downgrade() -> None:
    for name, _definition in reversed(_COLUMNS):
        op.execute(
            f"""
            IF COL_LENGTH(N'hr.employee_profile', N'{name}') IS NOT NULL
                ALTER TABLE hr.employee_profile DROP COLUMN {name};
            """
        )
