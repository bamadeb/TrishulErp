"""Customer sales returns (G4), batch / expiry tracking (G5), cost_layer removed (G6), landed cost (G7).

G4  Sales credit notes against an invoice: a sales return puts the goods back into stock in the batches they
    were sold from; a price adjustment or discount only credits the customer. Both reduce the balance.
      * sal.credit_note       + remarks
      * sal.credit_note_line  + bin_id (rack the returned goods go into), gst_pct
      * permission            sal.credit_note.manage: ADMIN, ACCOUNTS
      * number series         SALES_CREDIT_NOTE <first 6 of BRANCH>/CN/ per active branch (GST: 16 characters)
G5  Batch-tracked items (core.item.is_batch_tracked) carry the manufacturer's batch and expiry on each stock
    batch; stock goes out earliest expiry first and expired stock is not sold or issued.
      * inv.stock_lot         + batch_no, mfg_date, expiry_date (+ index for the expiry report)
G6  inv.cost_layer was never written (batches carry their own cost in inv.stock_lot). It is dropped, and
    inv.v_stock_ageing (the OPS_STOCK_AGED_180 indicator) now reads the batches, aged from the GRN date.
G7  Freight and other charges on a receipt are spread over its lines by value: the batch costs the landed
    cost; the GRN line keeps the supplier's price for invoice matching.
      * pur.grn               + other_charges

Re-runnable.

Revision ID: 0063_returns_batches_landed_cost
Revises: 0062_transfer_in_transit
Created: 2026-12-01
"""

from alembic import op

revision = "0063_returns_batches_landed_cost"
down_revision = "0062_transfer_in_transit"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ---- G4: sales credit notes
    op.execute("""
        IF COL_LENGTH(N'sal.credit_note', N'remarks') IS NULL
            ALTER TABLE [sal].[credit_note] ADD [remarks] NVARCHAR(300) NULL;
    """)
    op.execute("""
        IF COL_LENGTH(N'sal.credit_note_line', N'bin_id') IS NULL
        BEGIN
            ALTER TABLE [sal].[credit_note_line] ADD [bin_id] BIGINT NULL;
            ALTER TABLE [sal].[credit_note_line] ADD [gst_pct] DECIMAL(5,2) NULL;
            ALTER TABLE [sal].[credit_note_line] ADD CONSTRAINT [FK_sal_credit_note_line_bin_id]
                FOREIGN KEY ([bin_id]) REFERENCES [inv].[bin]([id]);
        END
    """)
    op.execute("""
        IF NOT EXISTS (SELECT 1 FROM [core].[permission] WHERE [code] = N'sal.credit_note.manage')
            INSERT INTO [core].[permission] ([code], [module], [description])
            VALUES (N'sal.credit_note.manage', N'Sales',
                    N'Issue credit notes to customers: sales returns (goods back into stock), price adjustments, discounts');
    """)
    op.execute("""
        INSERT INTO [core].[role_permission] ([role_id], [permission_id])
        SELECT r.[id], p.[id]
        FROM [core].[role] r
        JOIN [core].[permission] p ON p.[code] = N'sal.credit_note.manage'
        WHERE r.[code] IN (N'ADMIN', N'ACCOUNTS')
          AND NOT EXISTS (SELECT 1 FROM [core].[role_permission] rp
                          WHERE rp.[role_id] = r.[id] AND rp.[permission_id] = p.[id]);
    """)
    op.execute("""
        INSERT INTO [core].[number_series]
            ([company_id], [document_type], [branch_id], [principal_id], [fiscal_year_id],
             [prefix], [next_number], [padding], [suffix])
        SELECT b.[company_id], N'SALES_CREDIT_NOTE', b.[id], NULL, NULL, LEFT(b.[code], 6) + N'/CN/', 1, 5, NULL
        FROM [core].[branch] b
        WHERE b.[is_active] = 1
          AND NOT EXISTS (SELECT 1 FROM [core].[number_series] ns
                          WHERE ns.[document_type] = N'SALES_CREDIT_NOTE' AND ns.[branch_id] = b.[id]
                            AND ns.[principal_id] IS NULL AND ns.[fiscal_year_id] IS NULL);
    """)

    # ---- G5: batch number and expiry on stock batches
    op.execute("""
        IF COL_LENGTH(N'inv.stock_lot', N'batch_no') IS NULL
        BEGIN
            ALTER TABLE [inv].[stock_lot] ADD [batch_no] NVARCHAR(40) NULL;
            ALTER TABLE [inv].[stock_lot] ADD [mfg_date] DATE NULL;
            ALTER TABLE [inv].[stock_lot] ADD [expiry_date] DATE NULL;
        END
    """)
    op.execute("""
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_inv_stock_lot_expiry'
                       AND object_id = OBJECT_ID(N'inv.stock_lot'))
            CREATE INDEX [IX_inv_stock_lot_expiry] ON [inv].[stock_lot] ([expiry_date], [item_id])
                WHERE [expiry_date] IS NOT NULL;
    """)

    # ---- G7: freight and other charges on a GRN
    op.execute("""
        IF COL_LENGTH(N'pur.grn', N'other_charges') IS NULL
            ALTER TABLE [pur].[grn] ADD [other_charges] DECIMAL(18,2) NOT NULL
                CONSTRAINT [DF_pur_grn_other_charges] DEFAULT (0);
    """)

    # ---- G6: the ageing view reads the batches; cost_layer goes
    op.execute("""
        CREATE OR ALTER VIEW [inv].[v_stock_ageing]
        AS
        SELECT lb.[item_id], i.[item_code], i.[description] AS [item_description], i.[principal_id],
               lb.[location_id], l.[branch_id] AS [warehouse_id],
               CAST(sl.[grn_date] AS DATETIME2(0)) AS [received_at], lb.[qty_on_hand] AS [qty_remaining],
               sl.[unit_cost], CAST(lb.[qty_on_hand] * sl.[unit_cost] AS DECIMAL(18,2)) AS [stock_value],
               DATEDIFF(DAY, sl.[grn_date], CAST(SYSUTCDATETIME() AS DATE)) AS [age_days],
               CASE WHEN DATEDIFF(DAY, sl.[grn_date], CAST(SYSUTCDATETIME() AS DATE)) <= 90  THEN N'0-90'
                    WHEN DATEDIFF(DAY, sl.[grn_date], CAST(SYSUTCDATETIME() AS DATE)) <= 180 THEN N'91-180'
                    WHEN DATEDIFF(DAY, sl.[grn_date], CAST(SYSUTCDATETIME() AS DATE)) <= 365 THEN N'181-365'
                    ELSE N'365+' END AS [age_bucket],
               COALESCE(r.[qty_reserved], 0) AS [qty_reserved_at_location]
        FROM [inv].[lot_balance] lb
        JOIN [inv].[stock_lot] sl ON sl.[id] = lb.[stock_lot_id]
        JOIN [core].[item] i ON i.[id] = lb.[item_id]
        JOIN [core].[location] l ON l.[id] = lb.[location_id]
        OUTER APPLY (SELECT SUM(sb.[qty_reserved]) AS [qty_reserved] FROM [inv].[stock_balance] sb
                     WHERE sb.[item_id] = lb.[item_id] AND sb.[location_id] = lb.[location_id]) r
        WHERE lb.[qty_on_hand] > 0;
    """)
    op.execute("""
        IF OBJECT_ID(N'[inv].[cost_layer]', N'U') IS NOT NULL
            DROP TABLE [inv].[cost_layer];
    """)


def downgrade() -> None:
    op.execute("""
        IF OBJECT_ID(N'[inv].[cost_layer]', N'U') IS NULL
        CREATE TABLE [inv].[cost_layer] (
            [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_inv_cost_layer] PRIMARY KEY,
            [item_id] BIGINT NOT NULL CONSTRAINT [FK_inv_cost_layer_item_id] REFERENCES [core].[item]([id]),
            [location_id] BIGINT NOT NULL CONSTRAINT [FK_inv_cost_layer_location_id] REFERENCES [core].[location]([id]),
            [stock_move_id] BIGINT NOT NULL CONSTRAINT [FK_inv_cost_layer_stock_move_id] REFERENCES [inv].[stock_move]([id]),
            [received_at] DATETIME2(0) NOT NULL,
            [qty_received] DECIMAL(18,3) NOT NULL,
            [qty_remaining] DECIMAL(18,3) NOT NULL,
            [unit_cost] DECIMAL(18,4) NOT NULL,
            [created_at] DATETIME2(0) NOT NULL CONSTRAINT [DF_inv_cost_layer_created_at] DEFAULT (SYSUTCDATETIME()),
            [created_by_user_id] BIGINT NULL,
            [updated_at] DATETIME2(0) NULL,
            [updated_by_user_id] BIGINT NULL,
            [is_active] BIT NOT NULL CONSTRAINT [DF_inv_cost_layer_is_active] DEFAULT (1),
            [row_version] ROWVERSION NOT NULL
        );
    """)
    op.execute("""
        IF COL_LENGTH(N'pur.grn', N'other_charges') IS NOT NULL
        BEGIN
            ALTER TABLE [pur].[grn] DROP CONSTRAINT [DF_pur_grn_other_charges];
            ALTER TABLE [pur].[grn] DROP COLUMN [other_charges];
        END
    """)
    op.execute("""
        IF EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_inv_stock_lot_expiry'
                   AND object_id = OBJECT_ID(N'inv.stock_lot'))
            DROP INDEX [IX_inv_stock_lot_expiry] ON [inv].[stock_lot];
        IF COL_LENGTH(N'inv.stock_lot', N'batch_no') IS NOT NULL
            ALTER TABLE [inv].[stock_lot] DROP COLUMN [batch_no], [mfg_date], [expiry_date];
    """)
    op.execute("""
        DELETE FROM [core].[number_series] WHERE [document_type] = N'SALES_CREDIT_NOTE'
            AND NOT EXISTS (SELECT 1 FROM [sal].[credit_note]);
        DELETE rp FROM [core].[role_permission] rp
        JOIN [core].[permission] p ON p.[id] = rp.[permission_id]
        WHERE p.[code] = N'sal.credit_note.manage';
        DELETE FROM [core].[permission] WHERE [code] = N'sal.credit_note.manage';
    """)
    op.execute("""
        IF COL_LENGTH(N'sal.credit_note_line', N'bin_id') IS NOT NULL
        BEGIN
            ALTER TABLE [sal].[credit_note_line] DROP CONSTRAINT [FK_sal_credit_note_line_bin_id];
            ALTER TABLE [sal].[credit_note_line] DROP COLUMN [bin_id], [gst_pct];
        END
        IF COL_LENGTH(N'sal.credit_note', N'remarks') IS NOT NULL
            ALTER TABLE [sal].[credit_note] DROP COLUMN [remarks];
    """)
