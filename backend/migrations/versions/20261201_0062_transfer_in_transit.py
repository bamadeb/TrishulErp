"""Transfers between branches travel: dispatched now, received (or found short) at the other branch later.

A transfer within one branch still moves the stock at once (Received). Between branches it is Dispatched:
the stock leaves the sending location and is in transit until the receiving branch records what arrived;
anything not received is a shortage. A dispatched transfer can be cancelled: the same batches go back.

  * inv.stock_transfer       + received_by_user_id, receipt_remarks; cancelled_at, cancelled_by_user_id,
                               cancel_reason
  * inv.stock_transfer_line  + receipt_remarks (why a line arrived short)
  * inv.serial_batch.status  + 'In transit' (on a dispatched transfer), 'Missing' (sent but not received)
  * inv.movement_type        + TRANSFER_RETURN (In): a cancelled transfer's stock back where it was taken

Re-runnable.

Revision ID: 0062_transfer_in_transit
Revises: 0061_adjustment_approval
Created: 2026-12-01
"""

from alembic import op

revision = "0062_transfer_in_transit"
down_revision = "0061_adjustment_approval"
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.execute("""
        IF COL_LENGTH(N'inv.stock_transfer', N'received_by_user_id') IS NULL
        BEGIN
            ALTER TABLE [inv].[stock_transfer] ADD [received_by_user_id] BIGINT NULL;
            ALTER TABLE [inv].[stock_transfer] ADD [receipt_remarks] NVARCHAR(300) NULL;
            ALTER TABLE [inv].[stock_transfer] ADD [cancelled_at] DATETIME2(0) NULL;
            ALTER TABLE [inv].[stock_transfer] ADD [cancelled_by_user_id] BIGINT NULL;
            ALTER TABLE [inv].[stock_transfer] ADD [cancel_reason] NVARCHAR(300) NULL;
            ALTER TABLE [inv].[stock_transfer] ADD CONSTRAINT [FK_inv_stock_transfer_received_by_user_id]
                FOREIGN KEY ([received_by_user_id]) REFERENCES [core].[app_user]([id]);
            ALTER TABLE [inv].[stock_transfer] ADD CONSTRAINT [FK_inv_stock_transfer_cancelled_by_user_id]
                FOREIGN KEY ([cancelled_by_user_id]) REFERENCES [core].[app_user]([id]);
        END
    """)
    op.execute("""
        IF COL_LENGTH(N'inv.stock_transfer_line', N'receipt_remarks') IS NULL
            ALTER TABLE [inv].[stock_transfer_line] ADD [receipt_remarks] NVARCHAR(200) NULL;
    """)
    op.execute("""
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_inv_stock_transfer_status'
                       AND object_id = OBJECT_ID(N'inv.stock_transfer'))
            CREATE INDEX [IX_inv_stock_transfer_status] ON [inv].[stock_transfer] ([status], [to_location_id]);
    """)
    op.execute("""
        IF OBJECT_ID(N'[inv].[CK_inv_serial_batch_status]', N'C') IS NOT NULL
            ALTER TABLE [inv].[serial_batch] DROP CONSTRAINT [CK_inv_serial_batch_status];
        ALTER TABLE [inv].[serial_batch] ADD CONSTRAINT [CK_inv_serial_batch_status]
            CHECK ([status] IN (N'In stock', N'Reserved', N'Issued', N'Sold', N'Returned', N'Scrapped',
                                N'In transit', N'Missing'));
    """)
    op.execute("""
        IF NOT EXISTS (SELECT 1 FROM [inv].[movement_type] WHERE [code] = N'TRANSFER_RETURN')
            INSERT INTO [inv].[movement_type] ([code], [name], [direction])
            VALUES (N'TRANSFER_RETURN', N'Transfer cancelled (back to origin)', N'In');
    """)


def downgrade() -> None:
    # Fails while serial numbers are In transit or Missing: receive or cancel those transfers first.
    op.execute("""
        DELETE FROM [inv].[movement_type] WHERE [code] = N'TRANSFER_RETURN'
            AND NOT EXISTS (SELECT 1 FROM [inv].[stock_move] m WHERE m.[movement_type_id] = [inv].[movement_type].[id]);
    """)
    op.execute("""
        ALTER TABLE [inv].[serial_batch] DROP CONSTRAINT [CK_inv_serial_batch_status];
        ALTER TABLE [inv].[serial_batch] ADD CONSTRAINT [CK_inv_serial_batch_status]
            CHECK ([status] IN (N'In stock', N'Reserved', N'Issued', N'Sold', N'Returned', N'Scrapped'));
    """)
    op.execute("""
        IF EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_inv_stock_transfer_status'
                   AND object_id = OBJECT_ID(N'inv.stock_transfer'))
            DROP INDEX [IX_inv_stock_transfer_status] ON [inv].[stock_transfer];
    """)
    op.execute("""
        IF COL_LENGTH(N'inv.stock_transfer_line', N'receipt_remarks') IS NOT NULL
            ALTER TABLE [inv].[stock_transfer_line] DROP COLUMN [receipt_remarks];
    """)
    op.execute("""
        IF COL_LENGTH(N'inv.stock_transfer', N'received_by_user_id') IS NOT NULL
        BEGIN
            ALTER TABLE [inv].[stock_transfer] DROP CONSTRAINT [FK_inv_stock_transfer_received_by_user_id];
            ALTER TABLE [inv].[stock_transfer] DROP CONSTRAINT [FK_inv_stock_transfer_cancelled_by_user_id];
            ALTER TABLE [inv].[stock_transfer] DROP COLUMN [received_by_user_id], [receipt_remarks], [cancelled_at],
                [cancelled_by_user_id], [cancel_reason];
        END
    """)
