"""HR/Admin payslip reference template, and blank templates for other designations.

Amounts come from the Oct 2026 Trishul Tread payslip masters:
Basic 31160, HRA 3500, Conveyance 2000, Special Allowance 1500,
Other Allowance 9540, PF 3000. No employee, bank, or identity data is copied.
Other designations keep the same components with blank amounts until HR approves them.

Revision ID: 0061_salary_template_reference
Revises: 0060_reporting_rank
Created: 2026-12-01
"""

from alembic import op

revision = "0061_salary_template_reference"
down_revision = "0060_reporting_rank"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        IF COL_LENGTH(N'hr.salary_template', N'approval_status') IS NULL
            ALTER TABLE hr.salary_template ADD approval_status NVARCHAR(30) NOT NULL
                CONSTRAINT DF_hr_salary_template_approval_status DEFAULT (N'Approved');
    """)
    op.execute("""
        IF NOT EXISTS (
            SELECT 1 FROM sys.check_constraints WHERE [name] = N'CK_hr_salary_template_approval_status'
        )
            ALTER TABLE hr.salary_template ADD CONSTRAINT CK_hr_salary_template_approval_status
                CHECK (approval_status IN (N'Approved', N'Pending HR approval'));
    """)
    op.execute("""
        DECLARE @hr BIGINT;
        SELECT TOP 1 @hr = id
        FROM hr.department
        WHERE is_active = 1
          AND (
                code IN (N'HR', N'ADMIN')
                OR name IN (N'HR', N'Human Resources', N'Admin & HR', N'Admin and HR', N'Admin')
              )
        ORDER BY CASE
            WHEN code = N'HR' OR name IN (N'HR', N'Human Resources') THEN 0
            WHEN name LIKE N'%HR%' THEN 1
            ELSE 2
        END, id;

        DECLARE @manager BIGINT;
        SELECT TOP 1 @manager = id
        FROM hr.designation
        WHERE is_active = 1 AND name = N'Manager'
        ORDER BY CASE
            WHEN department_id = @hr THEN 0
            WHEN department_id IS NULL THEN 1
            ELSE 2
        END, id;

        IF NOT EXISTS (SELECT 1 FROM hr.salary_template WHERE code = N'HR-ADMIN')
            INSERT INTO hr.salary_template (
                code, name, description, template_type, department_id, designation_id,
                effective_from, is_active, approval_status
            )
            VALUES (
                N'HR-ADMIN',
                N'HR / Admin reference',
                N'Monthly masters from the Trishul Tread Pvt. Ltd. payslip structure for HR/Admin. Basic 31160, HRA 3500, Conveyance 2000, Special Allowance 1500, Other Allowance 9540, PF 3000. No employee or bank details are stored on this template.',
                N'Monthly',
                @hr,
                @manager,
                CAST(N'2026-10-01' AS DATE),
                1,
                N'Approved'
            );

        DECLARE @template BIGINT = (SELECT id FROM hr.salary_template WHERE code = N'HR-ADMIN');

        INSERT INTO hr.salary_template_line (salary_template_id, salary_component_id, monthly_amount, display_order, is_active)
        SELECT @template, c.id, v.amount, v.display_order, 1
        FROM (VALUES
            (N'BASIC', CAST(31160.00 AS DECIMAL(18, 2)), 10),
            (N'HRA', CAST(3500.00 AS DECIMAL(18, 2)), 20),
            (N'CONV', CAST(2000.00 AS DECIMAL(18, 2)), 30),
            (N'SPL', CAST(1500.00 AS DECIMAL(18, 2)), 40),
            (N'OTH_ALLOW', CAST(9540.00 AS DECIMAL(18, 2)), 50),
            (N'PF', CAST(3000.00 AS DECIMAL(18, 2)), 70)
        ) v(code, amount, display_order)
        JOIN hr.salary_component c ON c.code = v.code AND c.is_active = 1
        WHERE @template IS NOT NULL
          AND NOT EXISTS (
                SELECT 1 FROM hr.salary_template_line line
                WHERE line.salary_template_id = @template AND line.salary_component_id = c.id
          );

        IF @manager IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM hr.salary_template_designation
            WHERE salary_template_id = @template AND designation_id = @manager
        )
            INSERT INTO hr.salary_template_designation (salary_template_id, designation_id)
            VALUES (@template, @manager);

        INSERT INTO hr.salary_template (
            code, name, description, template_type, department_id, designation_id,
            effective_from, is_active, approval_status
        )
        SELECT
            LEFT(N'PD' + CAST(d.id AS NVARCHAR(18)), 20),
            LEFT(d.name + N' salary template', 80),
            LEFT(
                N'Pending salary template for ' + d.name
                + CASE
                    WHEN d.grade IN (N'E1', N'E2', N'E3', N'E4', N'E5', N'G1', N'G2', N'G3', N'G4', N'G5', N'G6')
                    THEN N', grade ' + d.grade ELSE N''
                  END
                + N'. Amounts stay blank until HR approval. Employee salaries can differ.',
                400
            ),
            N'Monthly',
            d.department_id,
            d.id,
            CAST(N'2026-10-01' AS DATE),
            1,
            N'Pending HR approval'
        FROM hr.designation d
        WHERE d.is_active = 1
          AND (@manager IS NULL OR d.id <> @manager)
          AND NOT EXISTS (SELECT 1 FROM hr.salary_template t WHERE t.designation_id = d.id)
          AND NOT EXISTS (
                SELECT 1 FROM hr.salary_template t WHERE t.code = LEFT(N'PD' + CAST(d.id AS NVARCHAR(18)), 20)
          );

        INSERT INTO hr.salary_template_designation (salary_template_id, designation_id)
        SELECT t.id, t.designation_id
        FROM hr.salary_template t
        WHERE t.approval_status = N'Pending HR approval'
          AND t.designation_id IS NOT NULL
          AND NOT EXISTS (
                SELECT 1 FROM hr.salary_template_designation link
                WHERE link.salary_template_id = t.id AND link.designation_id = t.designation_id
          );

        INSERT INTO hr.salary_template_line (salary_template_id, salary_component_id, monthly_amount, display_order, is_active)
        SELECT t.id, c.id, NULL, c.display_order, 1
        FROM hr.salary_template t
        JOIN hr.salary_component c ON c.code IN (N'BASIC', N'HRA', N'CONV', N'SPL', N'OTH_ALLOW', N'PF') AND c.is_active = 1
        WHERE t.approval_status = N'Pending HR approval'
          AND NOT EXISTS (
                SELECT 1 FROM hr.salary_template_line line
                WHERE line.salary_template_id = t.id AND line.salary_component_id = c.id
          );
    """)


def downgrade() -> None:
    op.execute("""
        DELETE line
        FROM hr.salary_template_line line
        JOIN hr.salary_template t ON t.id = line.salary_template_id
        WHERE t.code = N'HR-ADMIN' OR t.approval_status = N'Pending HR approval';
        DELETE link
        FROM hr.salary_template_designation link
        JOIN hr.salary_template t ON t.id = link.salary_template_id
        WHERE t.code = N'HR-ADMIN' OR t.approval_status = N'Pending HR approval';
        DELETE FROM hr.salary_template
        WHERE code = N'HR-ADMIN' OR approval_status = N'Pending HR approval';
        IF EXISTS (SELECT 1 FROM sys.check_constraints WHERE [name] = N'CK_hr_salary_template_approval_status')
            ALTER TABLE hr.salary_template DROP CONSTRAINT CK_hr_salary_template_approval_status;
        IF COL_LENGTH(N'hr.salary_template', N'approval_status') IS NOT NULL
        BEGIN
            ALTER TABLE hr.salary_template DROP CONSTRAINT DF_hr_salary_template_approval_status;
            ALTER TABLE hr.salary_template DROP COLUMN approval_status;
        END
    """)
