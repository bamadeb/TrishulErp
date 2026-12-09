"""Accounting step 4.1: journal vouchers (manual journals) with approval.

  * acc.voucher       voucher_type may be 'Journal'; bank_account_id is NULL for a journal (no bank or cash
                      account); reverse_on (a month-end accrual is reversed on this date) and reversal_journal_id.
  * acc.voucher_line  entry_side 'Dr' / 'Cr' (journal lines; NULL on payment / receipt lines), customer_id and
                      supplier_id (a debtors / creditors line names its customer or supplier).
  * permission        acc.journal.auto_ledgers: use ledgers that take automatic postings (stock, GRNI, cost of
                      goods sold, sales, retained earnings ...) on a journal: ADMIN only (give it to others in
                      Roles).

Constraints are found by name (the RDS login cannot read constraint text). Re-runnable. Downgrade leaves
bank_account_id nullable (journal vouchers may exist).

Revision ID: 0079_acc_journal_vouchers
Revises: 0078_acc_cash_reconciliation
Created: 2026-12-09
"""

from alembic import op

revision = "0079_acc_journal_vouchers"
down_revision = "0078_acc_cash_reconciliation"
branch_labels = None
depends_on = None

_PERMISSION = (
    "acc.journal.auto_ledgers",
    "Use ledgers that take automatic postings (stock, GRNI, cost of goods sold, sales ...) on a journal voucher",
)


def _add_column(table: str, column: str, definition: str) -> None:
    op.execute(f"""
        IF COL_LENGTH(N'acc.{table}', N'{column}') IS NULL
            ALTER TABLE [acc].[{table}] ADD [{column}] {definition};
    """)


def _add_constraint(table: str, name: str, definition: str) -> None:
    op.execute(f"""
        IF OBJECT_ID(N'acc.{name}') IS NULL
            ALTER TABLE [acc].[{table}] ADD CONSTRAINT [{name}] {definition};
    """)


def upgrade() -> None:
    op.execute("""
        IF OBJECT_ID(N'acc.CK_acc_voucher_voucher_type') IS NOT NULL
            ALTER TABLE [acc].[voucher] DROP CONSTRAINT [CK_acc_voucher_voucher_type];
        ALTER TABLE [acc].[voucher] ADD CONSTRAINT [CK_acc_voucher_voucher_type]
            CHECK ([voucher_type] IN (N'Payment', N'Receipt', N'Contra', N'Journal'));
    """)
    op.execute("""
        IF EXISTS (SELECT 1 FROM sys.columns WHERE object_id = OBJECT_ID(N'acc.voucher')
                   AND name = N'bank_account_id' AND is_nullable = 0)
        BEGIN
            IF OBJECT_ID(N'acc.FK_acc_voucher_bank_account_id') IS NOT NULL
                ALTER TABLE [acc].[voucher] DROP CONSTRAINT [FK_acc_voucher_bank_account_id];
            ALTER TABLE [acc].[voucher] ALTER COLUMN [bank_account_id] BIGINT NULL;
        END
    """)
    _add_constraint(
        "voucher",
        "FK_acc_voucher_bank_account_id",
        "FOREIGN KEY ([bank_account_id]) REFERENCES [acc].[bank_account] ([id])",
    )
    _add_constraint(
        "voucher",
        "CK_acc_voucher_bank_account",
        "CHECK ([voucher_type] = N'Journal' OR [bank_account_id] IS NOT NULL)",
    )
    _add_column("voucher", "reverse_on", "DATE NULL")
    _add_column("voucher", "reversal_journal_id", "BIGINT NULL")
    _add_constraint(
        "voucher",
        "FK_acc_voucher_reversal_journal_id",
        "FOREIGN KEY ([reversal_journal_id]) REFERENCES [acc].[journal] ([id])",
    )
    _add_column("voucher_line", "entry_side", "NVARCHAR(2) NULL")
    _add_constraint(
        "voucher_line",
        "CK_acc_voucher_line_entry_side",
        "CHECK ([entry_side] IS NULL OR [entry_side] IN (N'Dr', N'Cr'))",
    )
    _add_column("voucher_line", "customer_id", "BIGINT NULL")
    _add_column("voucher_line", "supplier_id", "BIGINT NULL")
    _add_constraint(
        "voucher_line",
        "FK_acc_voucher_line_customer_id",
        "FOREIGN KEY ([customer_id]) REFERENCES [core].[customer] ([id])",
    )
    _add_constraint(
        "voucher_line",
        "FK_acc_voucher_line_supplier_id",
        "FOREIGN KEY ([supplier_id]) REFERENCES [core].[supplier] ([id])",
    )
    code, description = _PERMISSION
    op.execute(f"""
        IF NOT EXISTS (SELECT 1 FROM [core].[permission] WHERE [code] = N'{code}')
            INSERT INTO [core].[permission] ([code], [module], [description])
            VALUES (N'{code}', N'Accounts', N'{description}');
    """)  # noqa: S608 - fixed text
    op.execute(f"""
        INSERT INTO [core].[role_permission] ([role_id], [permission_id])
        SELECT r.[id], p.[id]
        FROM [core].[role] r
        JOIN [core].[permission] p ON p.[code] = N'{code}'
        WHERE r.[code] = N'ADMIN'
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
    for table, name in (
        ("voucher_line", "FK_acc_voucher_line_supplier_id"),
        ("voucher_line", "FK_acc_voucher_line_customer_id"),
        ("voucher_line", "CK_acc_voucher_line_entry_side"),
        ("voucher", "FK_acc_voucher_reversal_journal_id"),
        ("voucher", "CK_acc_voucher_bank_account"),
    ):
        op.execute(f"IF OBJECT_ID(N'acc.{name}') IS NOT NULL ALTER TABLE [acc].[{table}] DROP CONSTRAINT [{name}];")
    for table, column in (
        ("voucher_line", "supplier_id"),
        ("voucher_line", "customer_id"),
        ("voucher_line", "entry_side"),
        ("voucher", "reversal_journal_id"),
        ("voucher", "reverse_on"),
    ):
        op.execute(
            f"IF COL_LENGTH(N'acc.{table}', N'{column}') IS NOT NULL ALTER TABLE [acc].[{table}] DROP COLUMN [{column}];"
        )
    op.execute("""
        IF OBJECT_ID(N'acc.CK_acc_voucher_voucher_type') IS NOT NULL
            ALTER TABLE [acc].[voucher] DROP CONSTRAINT [CK_acc_voucher_voucher_type];
        ALTER TABLE [acc].[voucher] ADD CONSTRAINT [CK_acc_voucher_voucher_type]
            CHECK ([voucher_type] IN (N'Payment', N'Receipt', N'Contra'));
    """)
