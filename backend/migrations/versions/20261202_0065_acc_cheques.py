"""Accounting cheque / PDC register (step 3.2).

  * acc.cheque        (created empty in the original schema) gains: company_id, branch_id, party_name (voucher
                      cheques), source_document_type / source_document_id (the receipt, supplier payment or voucher
                      the cheque belongs to), bounce_date, bank_charges + charges_journal_id (bank charges on a
                      bounce), remarks. cheque_no widens to 40 (same as a receipt's reference). Status gains
                      'Issued' (our cheque handed to the payee, not yet cleared).
  * acc.voucher       gains cheque_id.
  * permission        acc.cheque.manage (enter PDCs; deposit, clear, bounce, bank or cancel cheques): ADMIN, ACCOUNTS.

acc.cheque is empty on RDS (checked 2026-12-02), so company_id is added NOT NULL. Re-runnable.

Revision ID: 0065_acc_cheques
Revises: 0064_acc_vouchers
Created: 2026-12-02
"""

from alembic import op

revision = "0065_acc_cheques"
down_revision = "0064_acc_vouchers"
branch_labels = None
depends_on = None

_STATUSES = "N'PDC', N'In hand', N'Deposited', N'Issued', N'Cleared', N'Bounced', N'Cancelled'"
_OLD_STATUSES = "N'PDC', N'In hand', N'Deposited', N'Cleared', N'Bounced', N'Cancelled'"
_PERMISSION = ("acc.cheque.manage", "Enter post-dated cheques; deposit, clear, bounce, bank or cancel cheques")

_COLUMNS = (
    ("company_id", "BIGINT NOT NULL"),
    ("branch_id", "BIGINT NULL"),
    ("party_name", "NVARCHAR(150) NULL"),
    ("source_document_type", "NVARCHAR(40) NULL"),
    ("source_document_id", "BIGINT NULL"),
    ("bounce_date", "DATE NULL"),
    ("bank_charges", "DECIMAL(18,2) NOT NULL CONSTRAINT [DF_acc_cheque_bank_charges] DEFAULT (0)"),
    ("charges_journal_id", "BIGINT NULL"),
    ("remarks", "NVARCHAR(300) NULL"),
)
_FKS = (
    ("FK_acc_cheque_company_id", "company_id", "[core].[company]"),
    ("FK_acc_cheque_branch_id", "branch_id", "[core].[branch]"),
    ("FK_acc_cheque_charges_journal_id", "charges_journal_id", "[acc].[journal]"),
)


def upgrade() -> None:
    for column, definition in _COLUMNS:
        op.execute(f"""
            IF COL_LENGTH(N'acc.cheque', N'{column}') IS NULL
                ALTER TABLE [acc].[cheque] ADD [{column}] {definition};
        """)
    for name, column, target in _FKS:
        op.execute(f"""
            IF OBJECT_ID(N'acc.{name}', N'F') IS NULL
                ALTER TABLE [acc].[cheque] ADD CONSTRAINT [{name}] FOREIGN KEY ([{column}]) REFERENCES {target} ([id]);
        """)
    op.execute("ALTER TABLE [acc].[cheque] ALTER COLUMN [cheque_no] NVARCHAR(40) NOT NULL;")
    op.execute(f"""
        IF OBJECT_ID(N'acc.CK_acc_cheque_status', N'C') IS NOT NULL
            ALTER TABLE [acc].[cheque] DROP CONSTRAINT [CK_acc_cheque_status];
        ALTER TABLE [acc].[cheque] ADD CONSTRAINT [CK_acc_cheque_status] CHECK ([status] IN ({_STATUSES}));
    """)
    op.execute("""
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_acc_cheque_company_status'
                       AND object_id = OBJECT_ID(N'acc.cheque'))
            CREATE INDEX [IX_acc_cheque_company_status] ON [acc].[cheque] ([company_id], [status], [cheque_date]);
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_acc_cheque_source'
                       AND object_id = OBJECT_ID(N'acc.cheque'))
            CREATE INDEX [IX_acc_cheque_source] ON [acc].[cheque] ([source_document_type], [source_document_id]);
    """)
    op.execute("""
        IF COL_LENGTH(N'acc.voucher', N'cheque_id') IS NULL
            ALTER TABLE [acc].[voucher] ADD [cheque_id] BIGINT NULL
                CONSTRAINT [FK_acc_voucher_cheque_id] FOREIGN KEY REFERENCES [acc].[cheque] ([id]);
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
        IF COL_LENGTH(N'acc.voucher', N'cheque_id') IS NOT NULL
        BEGIN
            ALTER TABLE [acc].[voucher] DROP CONSTRAINT [FK_acc_voucher_cheque_id];
            ALTER TABLE [acc].[voucher] DROP COLUMN [cheque_id];
        END
        DROP INDEX IF EXISTS [IX_acc_cheque_source] ON [acc].[cheque];
        DROP INDEX IF EXISTS [IX_acc_cheque_company_status] ON [acc].[cheque];
    """)
    op.execute(f"""
        ALTER TABLE [acc].[cheque] DROP CONSTRAINT [CK_acc_cheque_status];
        ALTER TABLE [acc].[cheque] ADD CONSTRAINT [CK_acc_cheque_status] CHECK ([status] IN ({_OLD_STATUSES}));
    """)
    for name, _column, _target in _FKS:
        op.execute(f"ALTER TABLE [acc].[cheque] DROP CONSTRAINT IF EXISTS [{name}];")
    op.execute("ALTER TABLE [acc].[cheque] DROP CONSTRAINT IF EXISTS [DF_acc_cheque_bank_charges];")
    columns = ", ".join(f"[{c}]" for c, _ in _COLUMNS)
    op.execute(f"ALTER TABLE [acc].[cheque] DROP COLUMN {columns};")
