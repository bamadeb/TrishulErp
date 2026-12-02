"""Bank statement import (step 3.3).

  * acc.bank_account            gains statement_format: the column map (JSON) used for that account's statement files.
  * acc.bank_statement_line     (created empty in the original schema) gains value_date and line_no (order in the file).
  * acc.bank_statement_import   one row per imported file: the account, the file (int.file_import), the period, the
                                opening and closing balance read from it, rows read / added / duplicates skipped /
                                unreadable rows, how many running-balance breaks were found, and its status
                                (Imported / Removed).
  * permission                  acc.bank.reconcile (import bank statements and reconcile them): ADMIN, ACCOUNTS.

acc.bank_statement_line is empty on RDS (checked 2026-12-02). Re-runnable.

Revision ID: 0066_acc_bank_statements
Revises: 0065_acc_cheques
Created: 2026-12-02
"""

from alembic import op

revision = "0066_acc_bank_statements"
down_revision = "0065_acc_cheques"
branch_labels = None
depends_on = None

_PERMISSION = ("acc.bank.reconcile", "Import bank statements and reconcile bank accounts")
_STD = """
    [created_at] DATETIME2(0) NOT NULL CONSTRAINT [DF_acc_bank_statement_import_created_at] DEFAULT (SYSUTCDATETIME()),
    [created_by_user_id] BIGINT NULL,
    [updated_at] DATETIME2(0) NULL,
    [updated_by_user_id] BIGINT NULL,
    [is_active] BIT NOT NULL CONSTRAINT [DF_acc_bank_statement_import_is_active] DEFAULT (1),
    [row_version] ROWVERSION NOT NULL"""


def upgrade() -> None:
    op.execute("""
        IF COL_LENGTH(N'acc.bank_account', N'statement_format') IS NULL
            ALTER TABLE [acc].[bank_account] ADD [statement_format] NVARCHAR(1000) NULL;
    """)
    op.execute("""
        IF COL_LENGTH(N'acc.bank_statement_line', N'value_date') IS NULL
            ALTER TABLE [acc].[bank_statement_line] ADD [value_date] DATE NULL;
        IF COL_LENGTH(N'acc.bank_statement_line', N'line_no') IS NULL
            ALTER TABLE [acc].[bank_statement_line] ADD [line_no] INT NULL;
    """)
    op.execute(f"""
        IF OBJECT_ID(N'acc.bank_statement_import', N'U') IS NULL
        CREATE TABLE [acc].[bank_statement_import] (
            [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_acc_bank_statement_import] PRIMARY KEY,
            [company_id] BIGINT NOT NULL,
            [bank_account_id] BIGINT NOT NULL,
            [file_import_id] BIGINT NOT NULL,
            [period_from] DATE NULL,
            [period_to] DATE NULL,
            [opening_balance] DECIMAL(18,2) NULL,
            [closing_balance] DECIMAL(18,2) NULL,
            [rows_read] INT NOT NULL CONSTRAINT [DF_acc_bank_statement_import_rows_read] DEFAULT (0),
            [lines_added] INT NOT NULL CONSTRAINT [DF_acc_bank_statement_import_lines_added] DEFAULT (0),
            [duplicates] INT NOT NULL CONSTRAINT [DF_acc_bank_statement_import_duplicates] DEFAULT (0),
            [unreadable] INT NOT NULL CONSTRAINT [DF_acc_bank_statement_import_unreadable] DEFAULT (0),
            [balance_breaks] INT NOT NULL CONSTRAINT [DF_acc_bank_statement_import_balance_breaks] DEFAULT (0),
            [notes] NVARCHAR(2000) NULL,
            [status] NVARCHAR(20) NOT NULL
                CONSTRAINT [CK_acc_bank_statement_import_status] CHECK ([status] IN (N'Imported', N'Removed')),
            {_STD},
            CONSTRAINT [FK_acc_bank_statement_import_company_id] FOREIGN KEY ([company_id])
                REFERENCES [core].[company] ([id]),
            CONSTRAINT [FK_acc_bank_statement_import_bank_account_id] FOREIGN KEY ([bank_account_id])
                REFERENCES [acc].[bank_account] ([id]),
            CONSTRAINT [FK_acc_bank_statement_import_file_import_id] FOREIGN KEY ([file_import_id])
                REFERENCES [int].[file_import] ([id])
        );
    """)
    op.execute("""
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_acc_bank_statement_import_account'
                       AND object_id = OBJECT_ID(N'acc.bank_statement_import'))
            CREATE INDEX [IX_acc_bank_statement_import_account]
                ON [acc].[bank_statement_import] ([bank_account_id], [status]);
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_acc_bank_statement_line_account_date'
                       AND object_id = OBJECT_ID(N'acc.bank_statement_line'))
            CREATE INDEX [IX_acc_bank_statement_line_account_date]
                ON [acc].[bank_statement_line] ([bank_account_id], [statement_date]);
    """)
    code, description = _PERMISSION
    op.execute(f"""
        IF NOT EXISTS (SELECT 1 FROM [core].[permission] WHERE [code] = N'{code}')
            INSERT INTO [core].[permission] ([code], [module], [description])
            VALUES (N'{code}', N'Accounts', N'{description}');
        INSERT INTO [core].[role_permission] ([role_id], [permission_id])
        SELECT r.[id], p.[id]
        FROM [core].[role] r
        JOIN [core].[permission] p ON p.[code] = N'{code}'
        WHERE r.[code] IN (N'ADMIN', N'ACCOUNTS')
          AND NOT EXISTS (SELECT 1 FROM [core].[role_permission] rp
                          WHERE rp.[role_id] = r.[id] AND rp.[permission_id] = p.[id]);
    """)  # noqa: S608 - fixed text


def downgrade() -> None:
    code = _PERMISSION[0]
    op.execute(f"""
        DELETE rp FROM [core].[role_permission] rp
        JOIN [core].[permission] p ON p.[id] = rp.[permission_id] WHERE p.[code] = N'{code}';
        DELETE FROM [core].[permission] WHERE [code] = N'{code}';
    """)  # noqa: S608 - fixed text
    op.execute("""
        DROP INDEX IF EXISTS [IX_acc_bank_statement_line_account_date] ON [acc].[bank_statement_line];
        IF OBJECT_ID(N'acc.bank_statement_import', N'U') IS NOT NULL DROP TABLE [acc].[bank_statement_import];
        IF COL_LENGTH(N'acc.bank_statement_line', N'line_no') IS NOT NULL
            ALTER TABLE [acc].[bank_statement_line] DROP COLUMN [line_no];
        IF COL_LENGTH(N'acc.bank_statement_line', N'value_date') IS NOT NULL
            ALTER TABLE [acc].[bank_statement_line] DROP COLUMN [value_date];
        IF COL_LENGTH(N'acc.bank_account', N'statement_format') IS NOT NULL
            ALTER TABLE [acc].[bank_account] DROP COLUMN [statement_format];
    """)
