"""Grant Finalize Attendance to the Administrator role.

hr.attendance.finalize already exists and is held by HR. The Attendance
Finalization screen is opened by administrators, so they need the same
permission to see Finalize & Lock Attendance. Re-runnable.

Revision ID: 0059_finalize_admin
Revises: 0058_team_department
Created: 2026-12-01
"""

from alembic import op

revision = "0059_finalize_admin"
down_revision = "0058_team_department"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        INSERT INTO [core].[role_permission] ([role_id], [permission_id])
        SELECT r.[id], p.[id]
        FROM [core].[role] r
        JOIN [core].[permission] p ON p.[code] = N'hr.attendance.finalize'
        WHERE r.[code] = N'ADMIN'
          AND NOT EXISTS (
              SELECT 1 FROM [core].[role_permission] rp
              WHERE rp.[role_id] = r.[id] AND rp.[permission_id] = p.[id]
          );
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DELETE rp
        FROM [core].[role_permission] rp
        JOIN [core].[role] r ON r.[id] = rp.[role_id]
        JOIN [core].[permission] p ON p.[id] = rp.[permission_id]
        WHERE r.[code] = N'ADMIN' AND p.[code] = N'hr.attendance.finalize';
        """
    )
