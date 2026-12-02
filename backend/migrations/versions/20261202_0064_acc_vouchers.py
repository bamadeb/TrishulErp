"""Accounting vouchers (step 3.1): payment, receipt and contra vouchers with approval.

  * acc.voucher       header: company, branch, type (Payment / Receipt / Contra), number, date, the bank or cash
                      account money leaves or arrives in (and, for a contra, the other account), amount, TDS,
                      status (Pending approval / Posted / Rejected / Cancelled), who approved, the journal.
  * acc.voucher_line  Payment / Receipt lines: the ledger, taxable amount, GST % and the CGST / SGST / IGST it
                      gives, cost centre, narration. A contra has no lines.
  * permissions       acc.voucher.manage (enter and cancel vouchers), acc.voucher.approve (approve or reject a
                      voucher above the limit someone else entered): ADMIN, ACCOUNTS.

Re-runnable.

Revision ID: 0064_acc_vouchers
Revises: 0063_returns_batches_landed_cost
Created: 2026-12-02
"""

from alembic import op

revision = "0064_acc_vouchers"
down_revision = "0063_returns_batches_landed_cost"
branch_labels = None
depends_on = None

_STD = """
    [created_at] DATETIME2(0) NOT NULL CONSTRAINT [DF_acc_{t}_created_at] DEFAULT (SYSUTCDATETIME()),
    [created_by_user_id] BIGINT NULL,
    [updated_at] DATETIME2(0) NULL,
    [updated_by_user_id] BIGINT NULL,
    [is_active] BIT NOT NULL CONSTRAINT [DF_acc_{t}_is_active] DEFAULT (1),
    [row_version] ROWVERSION NOT NULL"""

_PERMISSIONS = (
    ("acc.voucher.manage", "Enter payment, receipt and contra vouchers, and cancel them"),
    ("acc.voucher.approve", "Approve or reject vouchers above the approval limit entered by someone else"),
)


def upgrade() -> None:
    op.execute(f"""
        IF OBJECT_ID(N'acc.voucher', N'U') IS NULL
        CREATE TABLE [acc].[voucher] (
            [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_acc_voucher] PRIMARY KEY,
            [company_id] BIGINT NOT NULL,
            [branch_id] BIGINT NULL,
            [voucher_type] NVARCHAR(20) NOT NULL
                CONSTRAINT [CK_acc_voucher_voucher_type] CHECK ([voucher_type] IN (N'Payment', N'Receipt', N'Contra')),
            [voucher_no] NVARCHAR(30) NOT NULL,
            [voucher_date] DATE NOT NULL,
            [bank_account_id] BIGINT NOT NULL,
            [to_bank_account_id] BIGINT NULL,
            [payment_mode] NVARCHAR(20) NULL,
            [reference_no] NVARCHAR(60) NULL,
            [party_name] NVARCHAR(150) NULL,
            [is_inter_state] BIT NOT NULL CONSTRAINT [DF_acc_voucher_is_inter_state] DEFAULT (0),
            [amount] DECIMAL(18,2) NOT NULL,
            [tds_amount] DECIMAL(18,2) NOT NULL CONSTRAINT [DF_acc_voucher_tds_amount] DEFAULT (0),
            [narration] NVARCHAR(500) NULL,
            [status] NVARCHAR(20) NOT NULL
                CONSTRAINT [CK_acc_voucher_status]
                    CHECK ([status] IN (N'Pending approval', N'Posted', N'Rejected', N'Cancelled')),
            [approved_by_user_id] BIGINT NULL,
            [approved_at] DATETIME2(0) NULL,
            [decision_remarks] NVARCHAR(300) NULL,
            [cancelled_by_user_id] BIGINT NULL,
            [cancelled_at] DATETIME2(0) NULL,
            [cancel_reason] NVARCHAR(300) NULL,
            [journal_id] BIGINT NULL,
            {_STD.format(t="voucher")},
            CONSTRAINT [UQ_acc_voucher_no] UNIQUE ([company_id], [voucher_no]),
            CONSTRAINT [CK_acc_voucher_amount] CHECK ([amount] > 0 AND [tds_amount] >= 0),
            CONSTRAINT [FK_acc_voucher_company_id] FOREIGN KEY ([company_id]) REFERENCES [core].[company] ([id]),
            CONSTRAINT [FK_acc_voucher_branch_id] FOREIGN KEY ([branch_id]) REFERENCES [core].[branch] ([id]),
            CONSTRAINT [FK_acc_voucher_bank_account_id]
                FOREIGN KEY ([bank_account_id]) REFERENCES [acc].[bank_account] ([id]),
            CONSTRAINT [FK_acc_voucher_to_bank_account_id]
                FOREIGN KEY ([to_bank_account_id]) REFERENCES [acc].[bank_account] ([id]),
            CONSTRAINT [FK_acc_voucher_approved_by_user_id]
                FOREIGN KEY ([approved_by_user_id]) REFERENCES [core].[app_user] ([id]),
            CONSTRAINT [FK_acc_voucher_cancelled_by_user_id]
                FOREIGN KEY ([cancelled_by_user_id]) REFERENCES [core].[app_user] ([id]),
            CONSTRAINT [FK_acc_voucher_journal_id] FOREIGN KEY ([journal_id]) REFERENCES [acc].[journal] ([id])
        );
    """)
    op.execute("""
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_acc_voucher_company_date'
                       AND object_id = OBJECT_ID(N'acc.voucher'))
            CREATE INDEX [IX_acc_voucher_company_date] ON [acc].[voucher] ([company_id], [voucher_date], [status]);
    """)
    op.execute(f"""
        IF OBJECT_ID(N'acc.voucher_line', N'U') IS NULL
        CREATE TABLE [acc].[voucher_line] (
            [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_acc_voucher_line] PRIMARY KEY,
            [voucher_id] BIGINT NOT NULL,
            [line_no] SMALLINT NOT NULL,
            [gl_account_id] BIGINT NOT NULL,
            [amount] DECIMAL(18,2) NOT NULL,
            [gst_pct] DECIMAL(5,2) NOT NULL CONSTRAINT [DF_acc_voucher_line_gst_pct] DEFAULT (0),
            [cgst] DECIMAL(18,2) NOT NULL CONSTRAINT [DF_acc_voucher_line_cgst] DEFAULT (0),
            [sgst] DECIMAL(18,2) NOT NULL CONSTRAINT [DF_acc_voucher_line_sgst] DEFAULT (0),
            [igst] DECIMAL(18,2) NOT NULL CONSTRAINT [DF_acc_voucher_line_igst] DEFAULT (0),
            [cost_centre_id] BIGINT NULL,
            [narration] NVARCHAR(300) NULL,
            {_STD.format(t="voucher_line")},
            CONSTRAINT [CK_acc_voucher_line_amount] CHECK ([amount] > 0 AND [gst_pct] >= 0 AND [gst_pct] <= 100),
            CONSTRAINT [FK_acc_voucher_line_voucher_id] FOREIGN KEY ([voucher_id]) REFERENCES [acc].[voucher] ([id]),
            CONSTRAINT [FK_acc_voucher_line_gl_account_id]
                FOREIGN KEY ([gl_account_id]) REFERENCES [acc].[gl_account] ([id]),
            CONSTRAINT [FK_acc_voucher_line_cost_centre_id]
                FOREIGN KEY ([cost_centre_id]) REFERENCES [acc].[cost_centre] ([id])
        );
    """)
    op.execute("""
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_acc_voucher_line_voucher_id'
                       AND object_id = OBJECT_ID(N'acc.voucher_line'))
            CREATE INDEX [IX_acc_voucher_line_voucher_id] ON [acc].[voucher_line] ([voucher_id]);
    """)
    for code, description in _PERMISSIONS:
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
            WHERE r.[code] IN (N'ADMIN', N'ACCOUNTS')
              AND NOT EXISTS (SELECT 1 FROM [core].[role_permission] rp
                              WHERE rp.[role_id] = r.[id] AND rp.[permission_id] = p.[id]);
        """)  # noqa: S608 - fixed text


def downgrade() -> None:
    codes = ", ".join(f"N'{c}'" for c, _ in _PERMISSIONS)
    op.execute(f"""
        DELETE rp FROM [core].[role_permission] rp
        JOIN [core].[permission] p ON p.[id] = rp.[permission_id] WHERE p.[code] IN ({codes});
        DELETE FROM [core].[permission] WHERE [code] IN ({codes});
    """)  # noqa: S608 - fixed text
    op.execute("IF OBJECT_ID(N'acc.voucher_line', N'U') IS NOT NULL DROP TABLE [acc].[voucher_line];")
    op.execute("IF OBJECT_ID(N'acc.voucher', N'U') IS NOT NULL DROP TABLE [acc].[voucher];")
