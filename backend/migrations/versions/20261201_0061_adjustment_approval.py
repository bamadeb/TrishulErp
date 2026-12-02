"""Stock adjustments wait for approval unless the user may approve them or the value is within the limit.

  * inv.stock_adjustment       + decided_at, decided_by_user_id, decision_remarks: who approved or rejected
                                 a waiting adjustment, when and why (posted_at / posted_by_user_id stay the
                                 moment and user the stock actually moved).
  * inv.stock_adjustment_line  + serial_data: for a line still waiting, the serial numbers to add or the
                                 serial ids to remove (JSON); cleared once the line is posted.
  * permission                 inv.adjustment.approve: approve or reject waiting adjustments and post one's
                               own at once; ADMIN and INVENTORY.
  * core.system_setting        INV_ADJUSTMENT_APPROVAL_LIMIT (global, rupees, default 0): an adjustment
                               worth no more than this posts at once even without the permission; 0 = all
                               wait.

The status values (Pending approval, Rejected) are already allowed by CK_inv_stock_adjustment_status.
Re-runnable.

Revision ID: 0061_adjustment_approval
Revises: 0060_gst_states, 0059_finalize_admin (merges the two)
Created: 2026-12-01
"""

from alembic import op

revision = "0061_adjustment_approval"
down_revision = ("0060_gst_states", "0059_finalize_admin")
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        IF COL_LENGTH(N'inv.stock_adjustment', N'decided_at') IS NULL
        BEGIN
            ALTER TABLE [inv].[stock_adjustment] ADD [decided_at] DATETIME2(0) NULL;
            ALTER TABLE [inv].[stock_adjustment] ADD [decided_by_user_id] BIGINT NULL;
            ALTER TABLE [inv].[stock_adjustment] ADD [decision_remarks] NVARCHAR(300) NULL;
            ALTER TABLE [inv].[stock_adjustment] ADD CONSTRAINT [FK_inv_stock_adjustment_decided_by_user_id]
                FOREIGN KEY ([decided_by_user_id]) REFERENCES [core].[app_user]([id]);
        END
    """)
    op.execute("""
        IF COL_LENGTH(N'inv.stock_adjustment_line', N'serial_data') IS NULL
            ALTER TABLE [inv].[stock_adjustment_line] ADD [serial_data] NVARCHAR(MAX) NULL;
    """)
    op.execute("""
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_inv_stock_adjustment_status'
                       AND object_id = OBJECT_ID(N'inv.stock_adjustment'))
            CREATE INDEX [IX_inv_stock_adjustment_status] ON [inv].[stock_adjustment] ([status], [location_id]);
    """)
    op.execute("""
        IF NOT EXISTS (SELECT 1 FROM [core].[permission] WHERE [code] = N'inv.adjustment.approve')
            INSERT INTO [core].[permission] ([code], [module], [description])
            VALUES (N'inv.adjustment.approve', N'Inventory',
                    N'Approve or reject waiting stock adjustments; own adjustments post at once');
    """)
    op.execute("""
        INSERT INTO [core].[role_permission] ([role_id], [permission_id])
        SELECT r.[id], p.[id]
        FROM [core].[role] r
        JOIN [core].[permission] p ON p.[code] = N'inv.adjustment.approve'
        WHERE r.[code] IN (N'ADMIN', N'INVENTORY')
          AND NOT EXISTS (SELECT 1 FROM [core].[role_permission] rp
                          WHERE rp.[role_id] = r.[id] AND rp.[permission_id] = p.[id]);
    """)
    op.execute("""
        IF NOT EXISTS (SELECT 1 FROM [core].[system_setting]
                       WHERE [setting_key] = N'INV_ADJUSTMENT_APPROVAL_LIMIT' AND [company_id] IS NULL)
            INSERT INTO [core].[system_setting] ([company_id], [setting_key], [setting_value], [data_type], [description])
            VALUES (NULL, N'INV_ADJUSTMENT_APPROVAL_LIMIT', N'0', N'Number',
                    N'A stock adjustment worth no more than this (rupees) posts without approval; 0 = all need approval');
    """)


def downgrade() -> None:
    op.execute("""
        DELETE FROM [core].[system_setting]
        WHERE [setting_key] = N'INV_ADJUSTMENT_APPROVAL_LIMIT' AND [company_id] IS NULL;
        DELETE rp FROM [core].[role_permission] rp
        JOIN [core].[permission] p ON p.[id] = rp.[permission_id]
        WHERE p.[code] = N'inv.adjustment.approve';
        DELETE FROM [core].[permission] WHERE [code] = N'inv.adjustment.approve';
    """)
    op.execute("""
        IF EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_inv_stock_adjustment_status'
                   AND object_id = OBJECT_ID(N'inv.stock_adjustment'))
            DROP INDEX [IX_inv_stock_adjustment_status] ON [inv].[stock_adjustment];
    """)
    op.execute("""
        IF COL_LENGTH(N'inv.stock_adjustment_line', N'serial_data') IS NOT NULL
            ALTER TABLE [inv].[stock_adjustment_line] DROP COLUMN [serial_data];
    """)
    op.execute("""
        IF COL_LENGTH(N'inv.stock_adjustment', N'decided_at') IS NOT NULL
        BEGIN
            ALTER TABLE [inv].[stock_adjustment] DROP CONSTRAINT [FK_inv_stock_adjustment_decided_by_user_id];
            ALTER TABLE [inv].[stock_adjustment] DROP COLUMN [decided_at], [decided_by_user_id], [decision_remarks];
        END
    """)
