"""Salary structure approval fields. Existing rows stay Approved and their amounts are unchanged.

Revision ID: 0064_salary_structure_workflow
Revises: 0063_approve_designation_templates
Created: 2026-12-02
"""

from alembic import op

revision = "0064_salary_structure_workflow"
down_revision = "0063_approve_designation_templates"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        IF COL_LENGTH(N'hr.salary_structure', N'approval_status') IS NULL
            ALTER TABLE hr.salary_structure ADD approval_status NVARCHAR(30) NOT NULL
                CONSTRAINT DF_hr_salary_structure_approval_status DEFAULT (N'Approved');
    """)
    op.execute("""
        IF COL_LENGTH(N'hr.salary_structure', N'workflow_note') IS NULL
            ALTER TABLE hr.salary_structure ADD workflow_note NVARCHAR(400) NULL;
    """)
    op.execute("""
        IF COL_LENGTH(N'hr.salary_structure', N'submitted_by_user_id') IS NULL
            ALTER TABLE hr.salary_structure ADD submitted_by_user_id BIGINT NULL;
    """)
    op.execute("""
        IF COL_LENGTH(N'hr.salary_structure', N'submitted_at') IS NULL
            ALTER TABLE hr.salary_structure ADD submitted_at DATETIME2(0) NULL;
    """)
    op.execute("""
        IF COL_LENGTH(N'hr.salary_structure', N'decided_by_user_id') IS NULL
            ALTER TABLE hr.salary_structure ADD decided_by_user_id BIGINT NULL;
    """)
    op.execute("""
        IF COL_LENGTH(N'hr.salary_structure', N'decided_at') IS NULL
            ALTER TABLE hr.salary_structure ADD decided_at DATETIME2(0) NULL;
    """)


def downgrade() -> None:
    op.execute("""
        IF COL_LENGTH(N'hr.salary_structure', N'decided_at') IS NOT NULL
            ALTER TABLE hr.salary_structure DROP COLUMN decided_at;
        IF COL_LENGTH(N'hr.salary_structure', N'decided_by_user_id') IS NOT NULL
            ALTER TABLE hr.salary_structure DROP COLUMN decided_by_user_id;
        IF COL_LENGTH(N'hr.salary_structure', N'submitted_at') IS NOT NULL
            ALTER TABLE hr.salary_structure DROP COLUMN submitted_at;
        IF COL_LENGTH(N'hr.salary_structure', N'submitted_by_user_id') IS NOT NULL
            ALTER TABLE hr.salary_structure DROP COLUMN submitted_by_user_id;
        IF COL_LENGTH(N'hr.salary_structure', N'workflow_note') IS NOT NULL
            ALTER TABLE hr.salary_structure DROP COLUMN workflow_note;
        IF COL_LENGTH(N'hr.salary_structure', N'approval_status') IS NOT NULL
        BEGIN
            ALTER TABLE hr.salary_structure DROP CONSTRAINT DF_hr_salary_structure_approval_status;
            ALTER TABLE hr.salary_structure DROP COLUMN approval_status;
        END
    """)
