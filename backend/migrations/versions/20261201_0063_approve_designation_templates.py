"""Approve the designation salary templates already created.

Amounts stay as saved. Employee salary structures are not changed.

Revision ID: 0063_approve_designation_templates
Revises: 0062_designation_template_grades
Created: 2026-12-01
"""

from alembic import op

revision = "0063_approve_designation_templates"
down_revision = "0062_designation_template_grades"
branch_labels = None
depends_on = None

_GRADES = "N'E1', N'E2', N'E3', N'E4', N'E5', N'G1', N'G2', N'G3', N'G4', N'G5', N'G6'"


def upgrade() -> None:
    op.execute(f"""
        UPDATE t
        SET approval_status = N'Approved',
            description = LEFT(
                N'Approved salary template for ' + d.name
                + CASE WHEN d.grade IN ({_GRADES}) THEN N', grade ' + d.grade ELSE N'' END
                + N'. Employee salaries stay on their own structure.',
                400
            )
        FROM hr.salary_template t
        JOIN hr.designation d ON d.id = t.designation_id
        WHERE t.approval_status = N'Pending HR approval';

        UPDATE hr.salary_template
        SET approval_status = N'Approved'
        WHERE approval_status = N'Pending HR approval';
    """)


def downgrade() -> None:
    op.execute(f"""
        UPDATE t
        SET approval_status = N'Pending HR approval',
            description = LEFT(
                N'Pending salary template for ' + d.name
                + CASE WHEN d.grade IN ({_GRADES}) THEN N', grade ' + d.grade ELSE N'' END
                + N'. Amounts stay blank until HR approval. Employee salaries can differ.',
                400
            )
        FROM hr.salary_template t
        JOIN hr.designation d ON d.id = t.designation_id
        WHERE t.code LIKE N'PD%'
          AND t.approval_status = N'Approved'
          AND t.description LIKE N'Approved salary template for %'
          AND NOT EXISTS (
                SELECT 1 FROM hr.salary_template_line line
                WHERE line.salary_template_id = t.id AND line.monthly_amount IS NOT NULL
          );
    """)
