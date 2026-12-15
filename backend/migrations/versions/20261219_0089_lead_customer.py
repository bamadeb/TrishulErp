"""Pre-Sales: a lead for an existing customer.

  * pre.lead.customer_id   the existing customer the enquiry is from (a repeat buyer, a customer asking for another
                           machine). Blank for a new prospect. Converting the lead uses this customer.

Re-runnable.

Revision ID: 0089_lead_customer
Revises: 0088_generic_machine_models
Created: 2026-12-19
"""

from alembic import op

revision = "0089_lead_customer"
down_revision = "0088_generic_machine_models"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        IF COL_LENGTH(N'pre.lead', N'customer_id') IS NULL
        ALTER TABLE [pre].[lead] ADD [customer_id] BIGINT NULL
            CONSTRAINT [FK_pre_lead_customer] FOREIGN KEY REFERENCES [core].[customer]([id])
    """)
    op.execute("""
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_pre_lead_customer')
        CREATE INDEX [IX_pre_lead_customer] ON [pre].[lead] ([customer_id]) WHERE [customer_id] IS NOT NULL
    """)


def downgrade() -> None:
    op.execute("""
        IF EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_pre_lead_customer')
            DROP INDEX [IX_pre_lead_customer] ON [pre].[lead]
    """)
    op.execute("""
        IF OBJECT_ID(N'[pre].[FK_pre_lead_customer]', N'F') IS NOT NULL
            ALTER TABLE [pre].[lead] DROP CONSTRAINT [FK_pre_lead_customer]
    """)
    op.execute("""
        IF COL_LENGTH(N'pre.lead', N'customer_id') IS NOT NULL ALTER TABLE [pre].[lead] DROP COLUMN [customer_id]
    """)
