"""Give the HR role the payroll permissions used by the dashboard.

These are ordinary role_permission rows. Salary approval still accepts any role
that holds hr.salary_component.manage or core.employee.manage, so HR and Admin
can be separated later by removing a grant. Re-runnable. A downgrade does not
remove the grants, because several of them were created by earlier migrations.

Revision ID: 0065_hr_payroll_access
Revises: 0064_salary_structure_workflow
Created: 2026-12-02
"""

from alembic import op

revision = "0065_hr_payroll_access"
down_revision = "0064_salary_structure_workflow"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        INSERT INTO [core].[role_permission] ([role_id], [permission_id])
        SELECT r.[id], p.[id]
        FROM [core].[role] r
        JOIN [core].[permission] p ON p.[code] IN (
            N'hr.salary_component.view',
            N'hr.salary_component.manage',
            N'core.employee.view',
            N'core.employee.manage',
            N'hr.attendance.view.team',
            N'hr.attendance.manage',
            N'hr.attendance.finalize'
        )
        WHERE r.[code] = N'HR'
          AND NOT EXISTS (
              SELECT 1 FROM [core].[role_permission] rp
              WHERE rp.[role_id] = r.[id] AND rp.[permission_id] = p.[id]
          );
        """
    )


def downgrade() -> None:
    pass
