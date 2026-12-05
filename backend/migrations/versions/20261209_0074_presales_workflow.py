"""Pre-Sales phase 9: several machine lines on a deal, a record of sending and of customer acceptance of a quotation.

  * pre.opportunity_item     the machines a deal is about, one line each (model, quantity, expected price); existing
                             deals get one line from their model and quantity. The deal keeps the first line's model
                             and quantity in its own columns, so nothing that reads them changes.
  * sal.quotation            + sent_at / sent_by / sent_via / sent_to (it was sent to the customer) and
                             accepted_on / accepted_by_name / acceptance_mode / customer_reference (how the customer
                             accepted: by mail, on the phone, with a purchase order ...)

Revision ID: 0074_presales_workflow
Revises: 0073_presales_performance
Created: 2026-12-09
"""

from alembic import op

revision = "0074_presales_workflow"
down_revision = "0073_presales_performance"
branch_labels = None
depends_on = None

SENT_VIA = ("Email", "WhatsApp", "Hand delivery", "Courier", "Portal", "Other")
ACCEPTANCE_MODES = ("Email", "WhatsApp", "Phone", "Signed copy", "Purchase order", "In person", "Other")


def _in(values: tuple[str, ...]) -> str:
    return ", ".join("N'" + v + "'" for v in values)


def upgrade() -> None:
    op.execute("""
        IF OBJECT_ID(N'[pre].[opportunity_item]', N'U') IS NULL
        CREATE TABLE [pre].[opportunity_item] (
            [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_pre_opportunity_item] PRIMARY KEY,
            [opportunity_id] BIGINT NOT NULL CONSTRAINT [FK_pre_opportunity_item_opportunity] FOREIGN KEY REFERENCES [pre].[opportunity]([id]),
            [line_no] SMALLINT NOT NULL,
            [machine_model_id] BIGINT NOT NULL CONSTRAINT [FK_pre_opportunity_item_model] FOREIGN KEY REFERENCES [core].[machine_model]([id]),
            [quantity] INT NOT NULL CONSTRAINT [CK_pre_opportunity_item_quantity] CHECK ([quantity] BETWEEN 1 AND 999),
            [expected_unit_price] DECIMAL(18,2) NULL CONSTRAINT [CK_pre_opportunity_item_price] CHECK ([expected_unit_price] IS NULL OR [expected_unit_price] >= 0),
            [remarks] NVARCHAR(300) NULL,
            [created_at] DATETIME2(0) NOT NULL CONSTRAINT [DF_pre_opportunity_item_created_at] DEFAULT (SYSUTCDATETIME()),
            [created_by_user_id] BIGINT NULL,
            [updated_at] DATETIME2(0) NULL,
            [updated_by_user_id] BIGINT NULL,
            [is_active] BIT NOT NULL CONSTRAINT [DF_pre_opportunity_item_is_active] DEFAULT (1),
            [row_version] ROWVERSION NOT NULL
        )
    """)
    op.execute("""
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'UX_pre_opportunity_item_line')
        CREATE UNIQUE INDEX [UX_pre_opportunity_item_line] ON [pre].[opportunity_item] ([opportunity_id], [line_no])
    """)
    op.execute("""
        INSERT INTO [pre].[opportunity_item] ([opportunity_id], [line_no], [machine_model_id], [quantity], [created_by_user_id])
        SELECT o.[id], 1, o.[machine_model_id], o.[quantity], o.[created_by_user_id]
        FROM [pre].[opportunity] o
        WHERE o.[machine_model_id] IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM [pre].[opportunity_item] i WHERE i.[opportunity_id] = o.[id])
    """)

    for column, ddl in (
        ("sent_at", "DATETIME2(0) NULL"),
        ("sent_by_user_id", "BIGINT NULL CONSTRAINT [FK_sal_quotation_sent_by] FOREIGN KEY REFERENCES [core].[app_user]([id])"),
        ("sent_via", "NVARCHAR(30) NULL"),
        ("sent_to", "NVARCHAR(150) NULL"),
        ("accepted_on", "DATE NULL"),
        ("accepted_by_name", "NVARCHAR(100) NULL"),
        ("acceptance_mode", "NVARCHAR(30) NULL"),
        ("customer_reference", "NVARCHAR(60) NULL"),
    ):
        op.execute(f"""
            IF COL_LENGTH(N'sal.quotation', N'{column}') IS NULL
            ALTER TABLE [sal].[quotation] ADD [{column}] {ddl}
        """)
    op.execute(f"""
        IF OBJECT_ID(N'[sal].[CK_sal_quotation_sent_via]', N'C') IS NULL
        ALTER TABLE [sal].[quotation] ADD CONSTRAINT [CK_sal_quotation_sent_via]
            CHECK ([sent_via] IS NULL OR [sent_via] IN ({_in(SENT_VIA)}))
    """)
    op.execute(f"""
        IF OBJECT_ID(N'[sal].[CK_sal_quotation_acceptance_mode]', N'C') IS NULL
        ALTER TABLE [sal].[quotation] ADD CONSTRAINT [CK_sal_quotation_acceptance_mode]
            CHECK ([acceptance_mode] IS NULL OR [acceptance_mode] IN ({_in(ACCEPTANCE_MODES)}))
    """)


def downgrade() -> None:
    op.execute("IF OBJECT_ID(N'[sal].[CK_sal_quotation_acceptance_mode]', N'C') IS NOT NULL ALTER TABLE [sal].[quotation] DROP CONSTRAINT [CK_sal_quotation_acceptance_mode]")
    op.execute("IF OBJECT_ID(N'[sal].[CK_sal_quotation_sent_via]', N'C') IS NOT NULL ALTER TABLE [sal].[quotation] DROP CONSTRAINT [CK_sal_quotation_sent_via]")
    op.execute("IF OBJECT_ID(N'[sal].[FK_sal_quotation_sent_by]', N'F') IS NOT NULL ALTER TABLE [sal].[quotation] DROP CONSTRAINT [FK_sal_quotation_sent_by]")
    for column in ("customer_reference", "acceptance_mode", "accepted_by_name", "accepted_on", "sent_to", "sent_via", "sent_by_user_id", "sent_at"):
        op.execute(f"IF COL_LENGTH(N'sal.quotation', N'{column}') IS NOT NULL ALTER TABLE [sal].[quotation] DROP COLUMN [{column}]")
    op.execute("IF OBJECT_ID(N'[pre].[opportunity_item]', N'U') IS NOT NULL DROP TABLE [pre].[opportunity_item]")
