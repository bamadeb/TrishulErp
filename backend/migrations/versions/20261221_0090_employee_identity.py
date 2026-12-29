"""Encrypted Aadhaar and PAN on hr.employee_profile.

Existing pan stays the PAN column and is widened so ciphertext fits.
aadhaar_number stores the encrypted Aadhaar. Hashes support duplicate checks.
Existing employee rows are left unchanged.

Revision ID: 0090_employee_identity
Revises: 0089_hr_performance, 0093_backfill_report_hmr
Created: 2026-12-21
"""

from alembic import op

revision = "0090_employee_identity"
down_revision = ("0089_hr_performance", "0093_backfill_report_hmr")
branch_labels = None
depends_on = None

SQL = r"""
IF COL_LENGTH(N'hr.employee_profile', N'aadhaar_number') IS NULL
    ALTER TABLE hr.employee_profile ADD aadhaar_number NVARCHAR(200) NULL;
IF COL_LENGTH(N'hr.employee_profile', N'aadhaar_hash') IS NULL
    ALTER TABLE hr.employee_profile ADD aadhaar_hash CHAR(64) NULL;
IF COL_LENGTH(N'hr.employee_profile', N'pan_hash') IS NULL
    ALTER TABLE hr.employee_profile ADD pan_hash CHAR(64) NULL;
IF COL_LENGTH(N'hr.employee_profile', N'pan') IS NOT NULL
    ALTER TABLE hr.employee_profile ALTER COLUMN pan NVARCHAR(200) NULL;
IF NOT EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE name = N'UQ_employee_profile_aadhaar_hash' AND object_id = OBJECT_ID(N'hr.employee_profile')
)
    CREATE UNIQUE INDEX UQ_employee_profile_aadhaar_hash
        ON hr.employee_profile (aadhaar_hash)
        WHERE aadhaar_hash IS NOT NULL;
IF NOT EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE name = N'UQ_employee_profile_pan_hash' AND object_id = OBJECT_ID(N'hr.employee_profile')
)
    CREATE UNIQUE INDEX UQ_employee_profile_pan_hash
        ON hr.employee_profile (pan_hash)
        WHERE pan_hash IS NOT NULL;
"""

DOWN = r"""
IF EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE name = N'UQ_employee_profile_pan_hash' AND object_id = OBJECT_ID(N'hr.employee_profile')
)
    DROP INDEX UQ_employee_profile_pan_hash ON hr.employee_profile;
IF EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE name = N'UQ_employee_profile_aadhaar_hash' AND object_id = OBJECT_ID(N'hr.employee_profile')
)
    DROP INDEX UQ_employee_profile_aadhaar_hash ON hr.employee_profile;
IF COL_LENGTH(N'hr.employee_profile', N'pan_hash') IS NOT NULL
    ALTER TABLE hr.employee_profile DROP COLUMN pan_hash;
IF COL_LENGTH(N'hr.employee_profile', N'aadhaar_hash') IS NOT NULL
    ALTER TABLE hr.employee_profile DROP COLUMN aadhaar_hash;
IF COL_LENGTH(N'hr.employee_profile', N'aadhaar_number') IS NOT NULL
    ALTER TABLE hr.employee_profile DROP COLUMN aadhaar_number;
"""


def upgrade() -> None:
    # SQL Server compiles a batch before it runs, so the index cannot be created
    # in the same batch that adds the hash columns.
    for statement in SQL.split(";"):
        if statement.strip():
            op.execute(statement)


def downgrade() -> None:
    for statement in DOWN.split(";"):
        if statement.strip():
            op.execute(statement)
