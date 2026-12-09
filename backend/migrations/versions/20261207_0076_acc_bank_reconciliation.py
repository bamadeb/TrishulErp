"""Bank reconciliation (step 3.4).

  * acc.bank_match            one row per match: statement line(s) <-> ledger entries of the bank ledger that net to
                              the same amount (1:1, many:1, 1:many). Type Auto / Manual / Voucher (a voucher made
                              from a statement line) / Pair (a ledger entry and its reversal, or a bank debit and the
                              credit that undoes it). settled_date = the latest date on either side: at a date on or
                              after it both sides count as reconciled.
  * acc.bank_statement_line   gains bank_match_id.
  * acc.bank_txn              (created empty in the original schema) holds one row per matched ledger entry: gains
                              gl_entry_id (unique) and bank_match_id.
  * acc.bank_reconciliation   a closed reconciliation: account, as-of date, statement and book balance and the
                              uncleared items in between. Closing sets bank_account.last_reconciled_date /
                              reconciled_balance; matches settled on or before it can't be undone until reopened.

acc.bank_txn and acc.bank_statement_line hold no matched rows on RDS (checked 2026-12-07). Re-runnable.

Revision ID: 0076_acc_bank_reconciliation
Revises: 0066_acc_bank_statements
Created: 2026-12-07
"""

from alembic import op

revision = "0076_acc_bank_reconciliation"
down_revision = "0066_acc_bank_statements"
branch_labels = None
depends_on = None


def _std(table: str) -> str:
    return f"""
    [created_at] DATETIME2(0) NOT NULL CONSTRAINT [DF_acc_{table}_created_at] DEFAULT (SYSUTCDATETIME()),
    [created_by_user_id] BIGINT NULL,
    [updated_at] DATETIME2(0) NULL,
    [updated_by_user_id] BIGINT NULL,
    [is_active] BIT NOT NULL CONSTRAINT [DF_acc_{table}_is_active] DEFAULT (1),
    [row_version] ROWVERSION NOT NULL"""


def upgrade() -> None:
    op.execute(f"""
        IF OBJECT_ID(N'acc.bank_match', N'U') IS NULL
        CREATE TABLE [acc].[bank_match] (
            [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_acc_bank_match] PRIMARY KEY,
            [company_id] BIGINT NOT NULL,
            [bank_account_id] BIGINT NOT NULL,
            [match_type] NVARCHAR(20) NOT NULL
                CONSTRAINT [CK_acc_bank_match_match_type] CHECK ([match_type] IN (N'Auto', N'Manual', N'Voucher', N'Pair')),
            [settled_date] DATE NOT NULL,
            [amount] DECIMAL(18,2) NOT NULL,
            [note] NVARCHAR(300) NULL,
            {_std("bank_match")},
            CONSTRAINT [FK_acc_bank_match_company_id] FOREIGN KEY ([company_id]) REFERENCES [core].[company] ([id]),
            CONSTRAINT [FK_acc_bank_match_bank_account_id] FOREIGN KEY ([bank_account_id])
                REFERENCES [acc].[bank_account] ([id])
        );
    """)
    op.execute("""
        IF COL_LENGTH(N'acc.bank_statement_line', N'bank_match_id') IS NULL
            ALTER TABLE [acc].[bank_statement_line] ADD [bank_match_id] BIGINT NULL
                CONSTRAINT [FK_acc_bank_statement_line_bank_match_id] REFERENCES [acc].[bank_match] ([id]);
        IF COL_LENGTH(N'acc.bank_txn', N'gl_entry_id') IS NULL
            ALTER TABLE [acc].[bank_txn] ADD [gl_entry_id] BIGINT NULL
                CONSTRAINT [FK_acc_bank_txn_gl_entry_id] REFERENCES [acc].[gl_entry] ([id]);
        IF COL_LENGTH(N'acc.bank_txn', N'bank_match_id') IS NULL
            ALTER TABLE [acc].[bank_txn] ADD [bank_match_id] BIGINT NULL
                CONSTRAINT [FK_acc_bank_txn_bank_match_id] REFERENCES [acc].[bank_match] ([id]);
    """)
    op.execute(f"""
        IF OBJECT_ID(N'acc.bank_reconciliation', N'U') IS NULL
        CREATE TABLE [acc].[bank_reconciliation] (
            [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_acc_bank_reconciliation] PRIMARY KEY,
            [company_id] BIGINT NOT NULL,
            [bank_account_id] BIGINT NOT NULL,
            [as_of_date] DATE NOT NULL,
            [statement_balance] DECIMAL(18,2) NOT NULL,
            [book_balance] DECIMAL(18,2) NOT NULL,
            [uncleared_deposits] DECIMAL(18,2) NOT NULL,
            [uncleared_payments] DECIMAL(18,2) NOT NULL,
            [previous_date] DATE NULL,
            [status] NVARCHAR(20) NOT NULL
                CONSTRAINT [CK_acc_bank_reconciliation_status] CHECK ([status] IN (N'Closed', N'Reopened')),
            [notes] NVARCHAR(500) NULL,
            [reopened_by_user_id] BIGINT NULL,
            [reopened_at] DATETIME2(0) NULL,
            [reopen_reason] NVARCHAR(300) NULL,
            {_std("bank_reconciliation")},
            CONSTRAINT [FK_acc_bank_reconciliation_company_id] FOREIGN KEY ([company_id])
                REFERENCES [core].[company] ([id]),
            CONSTRAINT [FK_acc_bank_reconciliation_bank_account_id] FOREIGN KEY ([bank_account_id])
                REFERENCES [acc].[bank_account] ([id])
        );
    """)
    op.execute("""
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'UX_acc_bank_txn_gl_entry'
                       AND object_id = OBJECT_ID(N'acc.bank_txn'))
            CREATE UNIQUE INDEX [UX_acc_bank_txn_gl_entry] ON [acc].[bank_txn] ([gl_entry_id])
                WHERE [gl_entry_id] IS NOT NULL;
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_acc_bank_txn_match'
                       AND object_id = OBJECT_ID(N'acc.bank_txn'))
            CREATE INDEX [IX_acc_bank_txn_match] ON [acc].[bank_txn] ([bank_match_id]);
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_acc_bank_statement_line_match'
                       AND object_id = OBJECT_ID(N'acc.bank_statement_line'))
            CREATE INDEX [IX_acc_bank_statement_line_match] ON [acc].[bank_statement_line] ([bank_match_id]);
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_acc_bank_match_account'
                       AND object_id = OBJECT_ID(N'acc.bank_match'))
            CREATE INDEX [IX_acc_bank_match_account] ON [acc].[bank_match] ([bank_account_id], [settled_date]);
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_acc_bank_reconciliation_account'
                       AND object_id = OBJECT_ID(N'acc.bank_reconciliation'))
            CREATE INDEX [IX_acc_bank_reconciliation_account]
                ON [acc].[bank_reconciliation] ([bank_account_id], [as_of_date]);
    """)


def downgrade() -> None:
    op.execute("""
        DROP INDEX IF EXISTS [IX_acc_bank_statement_line_match] ON [acc].[bank_statement_line];
        DROP INDEX IF EXISTS [IX_acc_bank_txn_match] ON [acc].[bank_txn];
        DROP INDEX IF EXISTS [UX_acc_bank_txn_gl_entry] ON [acc].[bank_txn];
        IF OBJECT_ID(N'acc.bank_reconciliation', N'U') IS NOT NULL DROP TABLE [acc].[bank_reconciliation];
        IF COL_LENGTH(N'acc.bank_txn', N'bank_match_id') IS NOT NULL
        BEGIN
            ALTER TABLE [acc].[bank_txn] DROP CONSTRAINT [FK_acc_bank_txn_bank_match_id];
            ALTER TABLE [acc].[bank_txn] DROP COLUMN [bank_match_id];
        END
        IF COL_LENGTH(N'acc.bank_txn', N'gl_entry_id') IS NOT NULL
        BEGIN
            ALTER TABLE [acc].[bank_txn] DROP CONSTRAINT [FK_acc_bank_txn_gl_entry_id];
            ALTER TABLE [acc].[bank_txn] DROP COLUMN [gl_entry_id];
        END
        IF COL_LENGTH(N'acc.bank_statement_line', N'bank_match_id') IS NOT NULL
        BEGIN
            ALTER TABLE [acc].[bank_statement_line] DROP CONSTRAINT [FK_acc_bank_statement_line_bank_match_id];
            ALTER TABLE [acc].[bank_statement_line] DROP COLUMN [bank_match_id];
        END
        IF OBJECT_ID(N'acc.bank_match', N'U') IS NOT NULL DROP TABLE [acc].[bank_match];
    """)
