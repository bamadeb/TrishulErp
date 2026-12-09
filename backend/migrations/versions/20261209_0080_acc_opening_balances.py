"""Accounting step 4.2: opening balances at go-live.

  * acc.opening_balance  + branch_id (the branch an old bill belongs to: allocations and ageing are per branch)
                         + remarks; an index on (company_id, is_active).

A row without a party is a ledger balance; a row with a customer or supplier is an old bill (debit = owed to us,
credit = owed by us). The rows post together as one Opening journal (journal_id is set on each row). Re-runnable.

Revision ID: 0080_acc_opening_balances
Revises: 0079_acc_journal_vouchers
Created: 2026-12-09
"""

from alembic import op

revision = "0080_acc_opening_balances"
down_revision = "0079_acc_journal_vouchers"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        IF COL_LENGTH(N'acc.opening_balance', N'branch_id') IS NULL
            ALTER TABLE [acc].[opening_balance] ADD [branch_id] BIGINT NULL;
    """)
    op.execute("""
        IF COL_LENGTH(N'acc.opening_balance', N'remarks') IS NULL
            ALTER TABLE [acc].[opening_balance] ADD [remarks] NVARCHAR(200) NULL;
    """)
    op.execute("""
        IF OBJECT_ID(N'acc.FK_acc_opening_balance_branch_id') IS NULL
            ALTER TABLE [acc].[opening_balance] ADD CONSTRAINT [FK_acc_opening_balance_branch_id]
                FOREIGN KEY ([branch_id]) REFERENCES [core].[branch] ([id]);
    """)
    op.execute("""
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_acc_opening_balance_company'
                       AND object_id = OBJECT_ID(N'acc.opening_balance'))
            CREATE INDEX [IX_acc_opening_balance_company] ON [acc].[opening_balance] ([company_id], [is_active]);
    """)


def downgrade() -> None:
    op.execute("""
        IF EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_acc_opening_balance_company'
                   AND object_id = OBJECT_ID(N'acc.opening_balance'))
            DROP INDEX [IX_acc_opening_balance_company] ON [acc].[opening_balance];
        IF OBJECT_ID(N'acc.FK_acc_opening_balance_branch_id') IS NOT NULL
            ALTER TABLE [acc].[opening_balance] DROP CONSTRAINT [FK_acc_opening_balance_branch_id];
        IF COL_LENGTH(N'acc.opening_balance', N'remarks') IS NOT NULL
            ALTER TABLE [acc].[opening_balance] DROP COLUMN [remarks];
        IF COL_LENGTH(N'acc.opening_balance', N'branch_id') IS NOT NULL
            ALTER TABLE [acc].[opening_balance] DROP COLUMN [branch_id];
    """)
