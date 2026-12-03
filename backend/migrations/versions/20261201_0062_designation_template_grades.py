"""Classify designation templates by the grade already stored on the designation.

Descriptions name that designation. Amounts stay blank. No designation or grade is created.

Revision ID: 0062_designation_template_grades
Revises: 0061_salary_template_reference
Created: 2026-12-01
"""

from alembic import op

revision = "0062_designation_template_grades"
down_revision = "0061_salary_template_reference"
branch_labels = None
depends_on = None

_GRADES = "N'E1', N'E2', N'E3', N'E4', N'E5', N'G1', N'G2', N'G3', N'G4', N'G5', N'G6'"


def upgrade() -> None:
    op.execute(f"""
        INSERT INTO hr.salary_template (
            code, name, description, template_type, department_id, designation_id,
            effective_from, is_active, approval_status
        )
        SELECT
            LEFT(N'PD' + CAST(d.id AS NVARCHAR(18)), 20),
            LEFT(d.name + N' salary template', 80),
            LEFT(
                N'Pending salary template for ' + d.name
                + CASE WHEN d.grade IN ({_GRADES}) THEN N', grade ' + d.grade ELSE N'' END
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
        WHERE (d.is_active = 1 OR EXISTS (SELECT 1 FROM core.employee e WHERE e.designation_id = d.id))
          AND NOT EXISTS (SELECT 1 FROM hr.salary_template t WHERE t.designation_id = d.id)
          AND NOT EXISTS (
                SELECT 1 FROM hr.salary_template_designation link WHERE link.designation_id = d.id
          )
          AND NOT EXISTS (
                SELECT 1 FROM hr.salary_template t WHERE t.code = LEFT(N'PD' + CAST(d.id AS NVARCHAR(18)), 20)
          );

        INSERT INTO hr.salary_template_designation (salary_template_id, designation_id)
        SELECT t.id, t.designation_id
        FROM hr.salary_template t
        WHERE t.designation_id IS NOT NULL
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

        UPDATE t
        SET description = LEFT(
            CASE
                WHEN t.approval_status = N'Approved' THEN
                    N'Approved salary template for ' + d.name
                    + CASE WHEN d.grade IN ({_GRADES}) THEN N', grade ' + d.grade ELSE N'' END
                    + N'. Employee salaries stay on their own structure.'
                ELSE
                    N'Pending salary template for ' + d.name
                    + CASE WHEN d.grade IN ({_GRADES}) THEN N', grade ' + d.grade ELSE N'' END
                    + N'. Amounts stay blank until HR approval. Employee salaries can differ.'
            END,
            400
        )
        FROM hr.salary_template t
        JOIN hr.designation d ON d.id = t.designation_id
        WHERE t.description = N'Same components as the HR/Admin reference. Amounts stay blank until HR approves them.'
           OR t.description LIKE N'Monthly masters from the Trishul Tread%';

        INSERT INTO hr.salary_template_grade (salary_template_id, grade)
        SELECT t.id, d.grade
        FROM hr.salary_template t
        JOIN hr.designation d ON d.id = t.designation_id
        WHERE d.grade IN ({_GRADES})
          AND NOT EXISTS (
                SELECT 1 FROM hr.salary_template_grade g
                WHERE g.salary_template_id = t.id AND g.grade = d.grade
          );
    """)


def downgrade() -> None:
    op.execute(f"""
        DELETE g
        FROM hr.salary_template_grade g
        JOIN hr.salary_template t ON t.id = g.salary_template_id
        JOIN hr.designation d ON d.id = t.designation_id AND d.grade = g.grade
        WHERE d.grade IN ({_GRADES});
        UPDATE hr.salary_template
        SET description = N'Same components as the HR/Admin reference. Amounts stay blank until HR approves them.'
        WHERE approval_status = N'Pending HR approval'
          AND description LIKE N'Pending salary template for %';
    """)
