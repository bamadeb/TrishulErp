"""Pre-Sales phase 4: finance applications and the booking advance.

  * sal.receipt.opportunity_id  a booking advance is received before the sales order exists, so an "Order advance"
                                receipt may point at the deal instead of an order (the order is filled in when the deal
                                becomes an order). The money stays in the receipt; pre.order_advance only links it.
  * CHECK                       an Order advance receipt belongs to an order or to a deal
  * pre.finance_application     one live application per deal and financer; a sanctioned application has its
                                sanctioned amount, a disbursed one its disbursed amount
  * pre.order_advance           one link per receipt
  * Permissions                 pre.finance.manage, pre.advance.manage; accounts staff may see every deal of their
                                branches (to take an advance) -- pre.opportunity.view.team
  * Numbers                     core.number_series FINANCE_APPLICATION per branch: <branch code>/FA/00001

Revision ID: 0071_presales_phase4
Revises: 0070_presales_phase2
Created: 2026-12-06
"""

from alembic import op

revision = "0071_presales_phase4"
down_revision = "0070_presales_phase2"
branch_labels = None
depends_on = None

_PERMISSIONS = (
    ("pre.finance.manage", "Record and update loan applications of a deal", ("SALESPERSON", "SALES_MANAGER", "ADMIN")),
    (
        "pre.advance.manage",
        "Take the booking advance of a deal (also needs sal.receipt.manage)",
        ("ACCOUNTS", "SALES_MANAGER", "ADMIN"),
    ),
    ("pre.opportunity.view.team", "View every deal of the branches the user works in", ("ACCOUNTS",)),
)


def upgrade() -> None:
    op.execute("""
        IF COL_LENGTH(N'sal.receipt', N'opportunity_id') IS NULL
        BEGIN
            ALTER TABLE [sal].[receipt] ADD [opportunity_id] BIGINT NULL;
            ALTER TABLE [sal].[receipt] ADD CONSTRAINT [FK_sal_receipt_opportunity_id]
                FOREIGN KEY ([opportunity_id]) REFERENCES [pre].[opportunity]([id]);
        END
    """)
    op.execute("""
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_sal_receipt_opportunity_id'
                       AND object_id = OBJECT_ID(N'sal.receipt'))
            CREATE INDEX [IX_sal_receipt_opportunity_id] ON [sal].[receipt] ([opportunity_id])
                WHERE [opportunity_id] IS NOT NULL;
    """)
    op.execute("""
        IF OBJECT_ID(N'[sal].[CK_sal_receipt_advance_link]', N'C') IS NULL
            ALTER TABLE [sal].[receipt] ADD CONSTRAINT [CK_sal_receipt_advance_link]
                CHECK ([receipt_type] <> N'Order advance' OR [sales_order_id] IS NOT NULL OR [opportunity_id] IS NOT NULL);
    """)
    op.execute("""
        IF OBJECT_ID(N'[pre].[CK_pre_finance_application_sanction]', N'C') IS NULL
            ALTER TABLE [pre].[finance_application] ADD CONSTRAINT [CK_pre_finance_application_sanction]
                CHECK ([status] NOT IN (N'Sanctioned', N'Disbursed') OR [sanctioned_amount] IS NOT NULL);
        IF OBJECT_ID(N'[pre].[CK_pre_finance_application_disbursed]', N'C') IS NULL
            ALTER TABLE [pre].[finance_application] ADD CONSTRAINT [CK_pre_finance_application_disbursed]
                CHECK ([status] <> N'Disbursed' OR [disbursed_amount] IS NOT NULL);
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'UX_pre_finance_application_live')
            CREATE UNIQUE NONCLUSTERED INDEX [UX_pre_finance_application_live]
                ON [pre].[finance_application] ([opportunity_id], [financer_id]) WHERE [status] <> N'Rejected';
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'UX_pre_order_advance_receipt')
            CREATE UNIQUE NONCLUSTERED INDEX [UX_pre_order_advance_receipt]
                ON [pre].[order_advance] ([receipt_id]) WHERE [receipt_id] IS NOT NULL;
    """)

    for code, description, roles in _PERMISSIONS:
        role_list = ", ".join(f"N'{r}'" for r in roles)
        op.execute(f"""
            IF NOT EXISTS (SELECT 1 FROM [core].[permission] WHERE [code] = N'{code}')
                INSERT INTO [core].[permission] ([code], [module], [description])
                VALUES (N'{code}', N'Presales', N'{description}');
            INSERT INTO [core].[role_permission] ([role_id], [permission_id])
            SELECT r.[id], p.[id] FROM [core].[role] r
            JOIN [core].[permission] p ON p.[code] = N'{code}'
            WHERE r.[code] IN ({role_list})
              AND NOT EXISTS (SELECT 1 FROM [core].[role_permission] rp
                              WHERE rp.[role_id] = r.[id] AND rp.[permission_id] = p.[id]);
        """)  # noqa: S608

    op.execute("""
        INSERT INTO [core].[number_series] ([company_id], [branch_id], [document_type], [prefix], [next_number], [padding])
        SELECT b.[company_id], b.[id], N'FINANCE_APPLICATION', b.[code] + N'/FA/', 1, 5
        FROM [core].[branch] b
        WHERE NOT EXISTS (SELECT 1 FROM [core].[number_series] s
                          WHERE s.[branch_id] = b.[id] AND s.[document_type] = N'FINANCE_APPLICATION');
    """)


def downgrade() -> None:
    op.execute("""
        DROP INDEX IF EXISTS [UX_pre_order_advance_receipt] ON [pre].[order_advance];
        DROP INDEX IF EXISTS [UX_pre_finance_application_live] ON [pre].[finance_application];
        IF OBJECT_ID(N'[pre].[CK_pre_finance_application_disbursed]', N'C') IS NOT NULL
            ALTER TABLE [pre].[finance_application] DROP CONSTRAINT [CK_pre_finance_application_disbursed];
        IF OBJECT_ID(N'[pre].[CK_pre_finance_application_sanction]', N'C') IS NOT NULL
            ALTER TABLE [pre].[finance_application] DROP CONSTRAINT [CK_pre_finance_application_sanction];
        IF OBJECT_ID(N'[sal].[CK_sal_receipt_advance_link]', N'C') IS NOT NULL
            ALTER TABLE [sal].[receipt] DROP CONSTRAINT [CK_sal_receipt_advance_link];
        DROP INDEX IF EXISTS [IX_sal_receipt_opportunity_id] ON [sal].[receipt];
        DELETE FROM [core].[number_series] WHERE [document_type] = N'FINANCE_APPLICATION';
        DELETE rp FROM [core].[role_permission] rp JOIN [core].[permission] p ON p.[id] = rp.[permission_id]
            WHERE p.[code] IN (N'pre.finance.manage', N'pre.advance.manage');
        DELETE FROM [core].[permission] WHERE [code] IN (N'pre.finance.manage', N'pre.advance.manage');
    """)
    # sal.receipt.opportunity_id is left in place (receipts may already use it) and pre.opportunity.view.team stays
    # with ACCOUNTS: removing either would orphan data or access that was legitimately granted.
