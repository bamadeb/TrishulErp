"""Company employee-code prefix and sequence.

Applied by scripts/apply_employee_code_sequence.py against TrishulDev only.
Do not run alembic upgrade head. Existing employee codes are not rewritten.

Revision ID: 0084_employee_code_sequence
Revises: 0080_recruitment
Created: 2026-12-14
"""

from alembic import op

revision = "0084_employee_code_sequence"
down_revision = "0080_recruitment"
branch_labels = None
depends_on = None

SQL = r"""
IF COL_LENGTH(N'core.company', N'employee_code_prefix') IS NULL
    ALTER TABLE core.company ADD employee_code_prefix NVARCHAR(2) NULL;

IF OBJECT_ID(N'core.employee_code_sequence', N'U') IS NULL
CREATE TABLE core.employee_code_sequence (
    company_id BIGINT NOT NULL CONSTRAINT PK_employee_code_sequence PRIMARY KEY
        CONSTRAINT FK_employee_code_sequence_company REFERENCES core.company (id),
    employee_code_prefix NVARCHAR(2) NOT NULL,
    last_sequence_number INT NOT NULL CONSTRAINT DF_employee_code_sequence_last DEFAULT 0,
    created_at DATETIME2(0) NOT NULL CONSTRAINT DF_employee_code_sequence_created DEFAULT SYSUTCDATETIME(),
    updated_at DATETIME2(0) NULL
);

IF NOT EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE name = N'UQ_employee_code' AND object_id = OBJECT_ID(N'core.employee')
)
AND NOT EXISTS (
    SELECT employee_code FROM core.employee GROUP BY employee_code HAVING COUNT(*) > 1
)
CREATE UNIQUE INDEX UQ_employee_code ON core.employee (employee_code);

UPDATE core.company
SET employee_code_prefix = N'TT'
WHERE employee_code_prefix IS NULL
  AND is_active = 1
  AND code = N'TRISHUL'
  AND NOT EXISTS (
      SELECT 1 FROM core.company other
      WHERE other.employee_code_prefix = N'TT' AND other.id <> core.company.id
  );
"""


def upgrade() -> None:
    op.execute(SQL)


def downgrade() -> None:
    op.execute(
        """
        DROP INDEX IF EXISTS UQ_employee_code ON core.employee;
        DROP TABLE IF EXISTS core.employee_code_sequence;
        IF COL_LENGTH(N'core.company', N'employee_code_prefix') IS NOT NULL
            ALTER TABLE core.company DROP COLUMN employee_code_prefix;
        """
    )
