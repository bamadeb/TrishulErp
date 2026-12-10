"""Employee loan and salary-advance applications. Disbursed balances stay on hr.employee_loan.

Revision ID: 0076_loan_application
Revises: 0075_sales_performance_rules
Created: 2026-12-07
"""

from alembic import op

revision = "0076_loan_application"
down_revision = "0075_sales_performance_rules"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        IF OBJECT_ID(N'hr.loan_application', N'U') IS NULL
        CREATE TABLE hr.loan_application (
            id BIGINT IDENTITY(1, 1) NOT NULL CONSTRAINT PK_loan_application PRIMARY KEY,
            application_no NVARCHAR(30) NOT NULL,
            employee_id BIGINT NOT NULL CONSTRAINT FK_loan_application_employee REFERENCES core.employee (id),
            manager_employee_id BIGINT NULL CONSTRAINT FK_loan_application_manager REFERENCES core.employee (id),
            request_type NVARCHAR(30) NOT NULL,
            purpose NVARCHAR(80) NOT NULL,
            amount DECIMAL(18, 2) NOT NULL,
            request_date DATE NOT NULL,
            needed_on DATE NULL,
            installments SMALLINT NULL,
            remarks NVARCHAR(500) NULL,
            status NVARCHAR(30) NOT NULL,
            recommendation NVARCHAR(40) NULL,
            recommendation_note NVARCHAR(500) NULL,
            recommended_by_user_id BIGINT NULL,
            recommended_at DATETIME2(0) NULL,
            committee_note NVARCHAR(500) NULL,
            decided_by_user_id BIGINT NULL,
            decided_at DATETIME2(0) NULL,
            employee_loan_id BIGINT NULL CONSTRAINT FK_loan_application_loan REFERENCES hr.employee_loan (id),
            disbursement_reference NVARCHAR(80) NULL,
            disbursed_on DATE NULL,
            attachment_id BIGINT NULL CONSTRAINT FK_loan_application_attachment REFERENCES core.attachment (id),
            created_at DATETIME2(0) NOT NULL CONSTRAINT DF_loan_application_created DEFAULT SYSUTCDATETIME(),
            created_by_user_id BIGINT NULL,
            updated_at DATETIME2(0) NULL,
            updated_by_user_id BIGINT NULL,
            is_active BIT NOT NULL CONSTRAINT DF_loan_application_active DEFAULT 1
        );
        IF NOT EXISTS (
            SELECT 1 FROM sys.indexes
            WHERE name = N'IX_loan_application_manager' AND object_id = OBJECT_ID(N'hr.loan_application')
        )
            CREATE INDEX IX_loan_application_manager
                ON hr.loan_application (manager_employee_id, status, request_date);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        IF OBJECT_ID(N'hr.loan_application', N'U') IS NOT NULL
            DROP TABLE hr.loan_application;
        """
    )
