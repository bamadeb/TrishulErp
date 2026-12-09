"""Accounting step 4.3: quick entries (saved voucher templates).

  * acc.voucher_template       per company: name, voucher type (Payment / Receipt / Contra / Journal), the usual
                               bank or cash account (and contra target), branch, mode, party, IGST flag, a fixed
                               contra amount, TDS % (payments), narration with {month} / {date} placeholders, and
                               for a journal whether it reverses on the 1st of the next month.
  * acc.voucher_template_line  ledger, Dr / Cr (journal), optional fixed amount, GST %, cost centre, customer /
                               supplier (journal debtors / creditors lines), line note.

Using a template only fills in the voucher or journal form; it is saved and approved like any other voucher.
Re-runnable.

Revision ID: 0081_acc_voucher_templates
Revises: 0080_acc_opening_balances
Created: 2026-12-09
"""

from alembic import op

revision = "0081_acc_voucher_templates"
down_revision = "0080_acc_opening_balances"
branch_labels = None
depends_on = None

_STD = """
    [created_at] DATETIME2(0) NOT NULL CONSTRAINT [DF_acc_{t}_created_at] DEFAULT (SYSUTCDATETIME()),
    [created_by_user_id] BIGINT NULL,
    [updated_at] DATETIME2(0) NULL,
    [updated_by_user_id] BIGINT NULL,
    [is_active] BIT NOT NULL CONSTRAINT [DF_acc_{t}_is_active] DEFAULT (1),
    [row_version] ROWVERSION NOT NULL"""


def upgrade() -> None:
    op.execute(f"""
        IF OBJECT_ID(N'acc.voucher_template', N'U') IS NULL
        CREATE TABLE [acc].[voucher_template] (
            [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_acc_voucher_template] PRIMARY KEY,
            [company_id] BIGINT NOT NULL,
            [name] NVARCHAR(100) NOT NULL,
            [voucher_type] NVARCHAR(20) NOT NULL
                CONSTRAINT [CK_acc_voucher_template_voucher_type]
                    CHECK ([voucher_type] IN (N'Payment', N'Receipt', N'Contra', N'Journal')),
            [bank_account_id] BIGINT NULL,
            [to_bank_account_id] BIGINT NULL,
            [branch_id] BIGINT NULL,
            [payment_mode] NVARCHAR(20) NULL,
            [party_name] NVARCHAR(150) NULL,
            [is_inter_state] BIT NOT NULL CONSTRAINT [DF_acc_voucher_template_is_inter_state] DEFAULT (0),
            [amount] DECIMAL(18,2) NULL,
            [tds_pct] DECIMAL(5,2) NOT NULL CONSTRAINT [DF_acc_voucher_template_tds_pct] DEFAULT (0),
            [reverse_next_month] BIT NOT NULL
                CONSTRAINT [DF_acc_voucher_template_reverse_next_month] DEFAULT (0),
            [narration] NVARCHAR(500) NULL,
            {_STD.format(t="voucher_template")},
            CONSTRAINT [CK_acc_voucher_template_amounts]
                CHECK (([amount] IS NULL OR [amount] > 0) AND [tds_pct] >= 0 AND [tds_pct] < 100),
            CONSTRAINT [FK_acc_voucher_template_company_id]
                FOREIGN KEY ([company_id]) REFERENCES [core].[company] ([id]),
            CONSTRAINT [FK_acc_voucher_template_bank_account_id]
                FOREIGN KEY ([bank_account_id]) REFERENCES [acc].[bank_account] ([id]),
            CONSTRAINT [FK_acc_voucher_template_to_bank_account_id]
                FOREIGN KEY ([to_bank_account_id]) REFERENCES [acc].[bank_account] ([id]),
            CONSTRAINT [FK_acc_voucher_template_branch_id] FOREIGN KEY ([branch_id]) REFERENCES [core].[branch] ([id])
        );
    """)
    op.execute("""
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'UX_acc_voucher_template_name'
                       AND object_id = OBJECT_ID(N'acc.voucher_template'))
            CREATE UNIQUE INDEX [UX_acc_voucher_template_name] ON [acc].[voucher_template] ([company_id], [name])
                WHERE [is_active] = 1;
    """)
    op.execute(f"""
        IF OBJECT_ID(N'acc.voucher_template_line', N'U') IS NULL
        CREATE TABLE [acc].[voucher_template_line] (
            [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_acc_voucher_template_line] PRIMARY KEY,
            [voucher_template_id] BIGINT NOT NULL,
            [line_no] SMALLINT NOT NULL,
            [gl_account_id] BIGINT NOT NULL,
            [entry_side] NVARCHAR(2) NULL
                CONSTRAINT [CK_acc_voucher_template_line_entry_side] CHECK ([entry_side] IN (N'Dr', N'Cr')),
            [amount] DECIMAL(18,2) NULL,
            [gst_pct] DECIMAL(5,2) NOT NULL CONSTRAINT [DF_acc_voucher_template_line_gst_pct] DEFAULT (0),
            [cost_centre_id] BIGINT NULL,
            [customer_id] BIGINT NULL,
            [supplier_id] BIGINT NULL,
            [narration] NVARCHAR(300) NULL,
            {_STD.format(t="voucher_template_line")},
            CONSTRAINT [CK_acc_voucher_template_line_amount]
                CHECK (([amount] IS NULL OR [amount] > 0) AND [gst_pct] >= 0 AND [gst_pct] <= 100),
            CONSTRAINT [FK_acc_voucher_template_line_template_id]
                FOREIGN KEY ([voucher_template_id]) REFERENCES [acc].[voucher_template] ([id]),
            CONSTRAINT [FK_acc_voucher_template_line_gl_account_id]
                FOREIGN KEY ([gl_account_id]) REFERENCES [acc].[gl_account] ([id]),
            CONSTRAINT [FK_acc_voucher_template_line_cost_centre_id]
                FOREIGN KEY ([cost_centre_id]) REFERENCES [acc].[cost_centre] ([id]),
            CONSTRAINT [FK_acc_voucher_template_line_customer_id]
                FOREIGN KEY ([customer_id]) REFERENCES [core].[customer] ([id]),
            CONSTRAINT [FK_acc_voucher_template_line_supplier_id]
                FOREIGN KEY ([supplier_id]) REFERENCES [core].[supplier] ([id])
        );
    """)
    op.execute("""
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_acc_voucher_template_line_template_id'
                       AND object_id = OBJECT_ID(N'acc.voucher_template_line'))
            CREATE INDEX [IX_acc_voucher_template_line_template_id]
                ON [acc].[voucher_template_line] ([voucher_template_id]);
    """)


def downgrade() -> None:
    op.execute("""
        IF OBJECT_ID(N'acc.voucher_template_line', N'U') IS NOT NULL DROP TABLE [acc].[voucher_template_line];
        IF OBJECT_ID(N'acc.voucher_template', N'U') IS NOT NULL DROP TABLE [acc].[voucher_template];
    """)
