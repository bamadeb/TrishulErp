"""Sales managers start trips: trk.trip.manage for SALES_MANAGER.

The mobile app's Pre-Sales visit trips (module PRE) need trk.trip.manage, as engineers' service trips do.
SALESPERSON had it; SALES_MANAGER (who also visits customers) did not. A row switched off in Roles is
switched back on. Re-runnable.

Revision ID: 0082_sales_manager_trips
Revises: 0081_acc_voucher_templates
Created: 2026-12-09
"""

from alembic import op

revision = "0082_sales_manager_trips"
down_revision = "0081_acc_voucher_templates"
branch_labels = None
depends_on = None

_ROLE = "SALES_MANAGER"
_PERMISSION = "trk.trip.manage"


def upgrade() -> None:
    op.execute(f"""
        UPDATE rp SET rp.[is_active] = 1, rp.[updated_at] = SYSUTCDATETIME()
        FROM [core].[role_permission] rp
        JOIN [core].[role] r ON r.[id] = rp.[role_id]
        JOIN [core].[permission] p ON p.[id] = rp.[permission_id]
        WHERE r.[code] = N'{_ROLE}' AND p.[code] = N'{_PERMISSION}' AND rp.[is_active] = 0;
    """)  # noqa: S608 - fixed text
    op.execute(f"""
        INSERT INTO [core].[role_permission] ([role_id], [permission_id])
        SELECT r.[id], p.[id]
        FROM [core].[role] r
        JOIN [core].[permission] p ON p.[code] = N'{_PERMISSION}'
        WHERE r.[code] = N'{_ROLE}'
          AND NOT EXISTS (SELECT 1 FROM [core].[role_permission] rp
                          WHERE rp.[role_id] = r.[id] AND rp.[permission_id] = p.[id]);
    """)  # noqa: S608 - fixed text


def downgrade() -> None:
    op.execute(f"""
        DELETE rp FROM [core].[role_permission] rp
        JOIN [core].[role] r ON r.[id] = rp.[role_id]
        JOIN [core].[permission] p ON p.[id] = rp.[permission_id]
        WHERE r.[code] = N'{_ROLE}' AND p.[code] = N'{_PERMISSION}';
    """)
