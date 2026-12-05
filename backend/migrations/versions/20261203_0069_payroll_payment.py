"""Payroll payment batch and employee payment lines.

Revision ID: 0069_payroll_payment
Revises: 0068_payslip_approval
Created: 2026-12-03

This continues the HR payroll chain. It does not join the accounting migration head.
"""

from alembic import op

revision = "0069_payroll_payment"
down_revision = "0068_payslip_approval"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        IF OBJECT_ID(N'hr.payroll_payment_batch', N'U') IS NULL
        CREATE TABLE hr.payroll_payment_batch (
            id BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT PK_payroll_payment_batch PRIMARY KEY,
            payroll_run_id BIGINT NOT NULL,
            batch_key NVARCHAR(40) NOT NULL,
            method NVARCHAR(20) NOT NULL,
            file_type NVARCHAR(20) NOT NULL,
            status NVARCHAR(20) NOT NULL,
            file_name NVARCHAR(80) NULL,
            file_text NVARCHAR(MAX) NULL,
            employee_count INT NOT NULL CONSTRAINT DF_payroll_payment_batch_count DEFAULT (0),
            total_amount DECIMAL(18,2) NOT NULL CONSTRAINT DF_payroll_payment_batch_amount DEFAULT (0),
            created_at DATETIME2(0) NOT NULL,
            created_by_user_id BIGINT NULL,
            is_active BIT NOT NULL CONSTRAINT DF_payroll_payment_batch_active DEFAULT (1),
            CONSTRAINT FK_payroll_payment_batch_run FOREIGN KEY (payroll_run_id) REFERENCES hr.payroll_run(id)
        );
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'UX_payroll_payment_batch_key' AND object_id = OBJECT_ID(N'hr.payroll_payment_batch'))
            CREATE UNIQUE INDEX UX_payroll_payment_batch_key ON hr.payroll_payment_batch(batch_key);
        IF OBJECT_ID(N'hr.payroll_payment', N'U') IS NULL
        CREATE TABLE hr.payroll_payment (
            id BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT PK_payroll_payment PRIMARY KEY,
            batch_id BIGINT NULL,
            payroll_run_id BIGINT NOT NULL,
            payslip_id BIGINT NOT NULL,
            employee_id BIGINT NOT NULL,
            amount DECIMAL(18,2) NOT NULL,
            method NVARCHAR(20) NOT NULL,
            file_type NVARCHAR(20) NOT NULL,
            status NVARCHAR(20) NOT NULL,
            reference NVARCHAR(40) NULL,
            payment_date DATE NULL,
            reason NVARCHAR(500) NULL,
            created_at DATETIME2(0) NOT NULL,
            created_by_user_id BIGINT NULL,
            updated_at DATETIME2(0) NULL,
            updated_by_user_id BIGINT NULL,
            is_active BIT NOT NULL CONSTRAINT DF_payroll_payment_active DEFAULT (1),
            CONSTRAINT FK_payroll_payment_batch FOREIGN KEY (batch_id) REFERENCES hr.payroll_payment_batch(id),
            CONSTRAINT FK_payroll_payment_run FOREIGN KEY (payroll_run_id) REFERENCES hr.payroll_run(id),
            CONSTRAINT FK_payroll_payment_slip FOREIGN KEY (payslip_id) REFERENCES hr.payslip(id),
            CONSTRAINT FK_payroll_payment_employee FOREIGN KEY (employee_id) REFERENCES core.employee(id)
        );
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_payroll_payment_slip' AND object_id = OBJECT_ID(N'hr.payroll_payment'))
            CREATE INDEX IX_payroll_payment_slip ON hr.payroll_payment(payslip_id, status, id);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        IF OBJECT_ID(N'hr.payroll_payment', N'U') IS NOT NULL DROP TABLE hr.payroll_payment;
        IF OBJECT_ID(N'hr.payroll_payment_batch', N'U') IS NOT NULL DROP TABLE hr.payroll_payment_batch;
        """
    )
