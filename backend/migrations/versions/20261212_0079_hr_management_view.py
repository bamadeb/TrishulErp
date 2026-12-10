"""Permission for the HR Management parent menu.

hr.management.view  open the HR Management heading. Child screens keep their own codes.

Granted to ADMIN, HR, and any role that already manages employees, so current
HR administrators keep the menu. Other roles receive it from Role Management.

This revision is applied by scripts/apply_hr_management_view.py. Do not run
alembic upgrade head; the live database has more than one head.

Revision ID: 0079_hr_management_view
Revises: 0078_award_committees
Created: 2026-12-12
"""

from alembic import op

revision = "0079_hr_management_view"
down_revision = "0078_award_committees"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        INSERT INTO [core].[permission] ([code], [module], [description])
        SELECT N'hr.management.view', N'HR Management', N'Allows access to the HR Management parent menu.'
        WHERE NOT EXISTS (
            SELECT 1 FROM [core].[permission] WHERE [code] = N'hr.management.view'
        );
        """
    )
    op.execute(
        """
        INSERT INTO [core].[role_permission] ([role_id], [permission_id])
        SELECT r.[id], p.[id]
        FROM [core].[role] r
        JOIN [core].[permission] p ON p.[code] = N'hr.management.view'
        WHERE r.[code] IN (N'ADMIN', N'HR')
          AND NOT EXISTS (
              SELECT 1 FROM [core].[role_permission] rp
              WHERE rp.[role_id] = r.[id] AND rp.[permission_id] = p.[id]
          );
        """
    )
    op.execute(
        """
        INSERT INTO [core].[role_permission] ([role_id], [permission_id])
        SELECT DISTINCT holder.[role_id], menu.[id]
        FROM [core].[role_permission] holder
        JOIN [core].[permission] managed ON managed.[id] = holder.[permission_id]
            AND managed.[code] = N'core.employee.manage'
        JOIN [core].[permission] menu ON menu.[code] = N'hr.management.view'
        WHERE NOT EXISTS (
            SELECT 1 FROM [core].[role_permission] rp
            WHERE rp.[role_id] = holder.[role_id] AND rp.[permission_id] = menu.[id]
        );
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DELETE rp FROM [core].[role_permission] rp
        JOIN [core].[permission] p ON p.[id] = rp.[permission_id]
        WHERE p.[code] = N'hr.management.view';
        DELETE FROM [core].[permission] WHERE [code] = N'hr.management.view';
        """
    )
