"""Employee approval status on the existing payslip.

Revision ID: 0068_payslip_approval
Revises: 0067_employee_bank_workflow
Created: 2026-12-02
"""

from alembic import op

revision = "0068_payslip_approval"
down_revision = "0067_employee_bank_workflow"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        IF COL_LENGTH(N'hr.payslip', N'approval_status') IS NULL
            ALTER TABLE hr.payslip ADD approval_status NVARCHAR(30) NULL;
        IF COL_LENGTH(N'hr.payslip', N'approval_note') IS NULL
            ALTER TABLE hr.payslip ADD approval_note NVARCHAR(500) NULL;
        """
    )
    op.execute(
        """
        UPDATE slip
        SET approval_status = N'Ready'
        FROM hr.payslip AS slip
        INNER JOIN hr.payroll_run AS run ON run.id = slip.payroll_run_id
        WHERE slip.approval_status IS NULL
          AND run.status IN (N'Processed', N'Approved', N'Paid', N'Locked');
        """
    )
    op.execute(
        """
        IF NOT EXISTS (
            SELECT 1 FROM sys.indexes
            WHERE name = N'IX_payslip_run_approval' AND object_id = OBJECT_ID(N'hr.payslip')
        )
            CREATE INDEX IX_payslip_run_approval
                ON hr.payslip (payroll_run_id, approval_status, employee_id);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        IF EXISTS (
            SELECT 1 FROM sys.indexes
            WHERE name = N'IX_payslip_run_approval' AND object_id = OBJECT_ID(N'hr.payslip')
        )
            DROP INDEX IX_payslip_run_approval ON hr.payslip;
        IF COL_LENGTH(N'hr.payslip', N'approval_note') IS NOT NULL
            ALTER TABLE hr.payslip DROP COLUMN approval_note;
        IF COL_LENGTH(N'hr.payslip', N'approval_status') IS NOT NULL
            ALTER TABLE hr.payslip DROP COLUMN approval_status;
        """
    )
