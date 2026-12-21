"""Service: insurance and finance on each machine (client point 68).

  * core.machine_insurance   one row per policy (renewals add a row, so the history is kept): insurer,
                             policy number, cover, from / to dates, insured value, premium.
  * core.machine_finance     one row per loan on the machine: financer (pre.financer, the banks / NBFCs
                             Pre-Sales already keeps), loan account, amount, EMI, first / last EMI date,
                             and the date it was closed if paid off early.

The "to" dates drive the expiry alerts (point 69) and, later, the finance-ending lead to sales (point 70).
Re-runnable.

Revision ID: 0091_machine_insurance_finance
Revises: 0090_customer_sites
Created: 2026-12-21
"""

from alembic import op

revision = "0091_machine_insurance_finance"
down_revision = "0090_customer_sites"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        IF OBJECT_ID(N'[core].[machine_insurance]', N'U') IS NULL
        CREATE TABLE [core].[machine_insurance] (
            [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_core_machine_insurance] PRIMARY KEY,
            [machine_unit_id] BIGINT NOT NULL,
            [insurer_name] NVARCHAR(120) NOT NULL,
            [policy_number] NVARCHAR(60) NULL,
            [cover_type] NVARCHAR(60) NULL,
            [start_date] DATE NULL,
            [end_date] DATE NOT NULL,
            [insured_value] DECIMAL(18, 2) NULL,
            [premium] DECIMAL(18, 2) NULL,
            [remarks] NVARCHAR(500) NULL,
            [created_at] DATETIME2(0) NOT NULL
                CONSTRAINT [DF_core_machine_insurance_created_at] DEFAULT (SYSUTCDATETIME()),
            [created_by_user_id] BIGINT NULL,
            [updated_at] DATETIME2(0) NULL,
            [updated_by_user_id] BIGINT NULL,
            [is_active] BIT NOT NULL CONSTRAINT [DF_core_machine_insurance_is_active] DEFAULT (1),
            [row_version] ROWVERSION NOT NULL,
            CONSTRAINT [FK_core_machine_insurance_machine_unit_id]
                FOREIGN KEY ([machine_unit_id]) REFERENCES [core].[machine_unit] ([id]),
            CONSTRAINT [CK_core_machine_insurance_dates]
                CHECK ([start_date] IS NULL OR [start_date] <= [end_date]),
            CONSTRAINT [CK_core_machine_insurance_amounts]
                CHECK (([insured_value] IS NULL OR [insured_value] >= 0) AND ([premium] IS NULL OR [premium] >= 0))
        )
    """)
    op.execute("""
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_core_machine_insurance_machine')
        CREATE INDEX [IX_core_machine_insurance_machine]
            ON [core].[machine_insurance] ([machine_unit_id], [end_date])
    """)
    op.execute("""
        IF OBJECT_ID(N'[core].[machine_finance]', N'U') IS NULL
        CREATE TABLE [core].[machine_finance] (
            [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_core_machine_finance] PRIMARY KEY,
            [machine_unit_id] BIGINT NOT NULL,
            [financer_id] BIGINT NOT NULL,
            [loan_account_no] NVARCHAR(60) NULL,
            [loan_amount] DECIMAL(18, 2) NULL,
            [emi_amount] DECIMAL(18, 2) NULL,
            [start_date] DATE NULL,
            [end_date] DATE NOT NULL,
            [closed_on] DATE NULL,
            [remarks] NVARCHAR(500) NULL,
            [created_at] DATETIME2(0) NOT NULL
                CONSTRAINT [DF_core_machine_finance_created_at] DEFAULT (SYSUTCDATETIME()),
            [created_by_user_id] BIGINT NULL,
            [updated_at] DATETIME2(0) NULL,
            [updated_by_user_id] BIGINT NULL,
            [is_active] BIT NOT NULL CONSTRAINT [DF_core_machine_finance_is_active] DEFAULT (1),
            [row_version] ROWVERSION NOT NULL,
            CONSTRAINT [FK_core_machine_finance_machine_unit_id]
                FOREIGN KEY ([machine_unit_id]) REFERENCES [core].[machine_unit] ([id]),
            CONSTRAINT [FK_core_machine_finance_financer_id]
                FOREIGN KEY ([financer_id]) REFERENCES [pre].[financer] ([id]),
            CONSTRAINT [CK_core_machine_finance_dates]
                CHECK ([start_date] IS NULL OR [start_date] <= [end_date]),
            CONSTRAINT [CK_core_machine_finance_amounts]
                CHECK (([loan_amount] IS NULL OR [loan_amount] >= 0) AND ([emi_amount] IS NULL OR [emi_amount] >= 0))
        )
    """)
    op.execute("""
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_core_machine_finance_machine')
        CREATE INDEX [IX_core_machine_finance_machine]
            ON [core].[machine_finance] ([machine_unit_id], [end_date])
    """)


def downgrade() -> None:
    op.execute("IF OBJECT_ID(N'[core].[machine_finance]', N'U') IS NOT NULL DROP TABLE [core].[machine_finance]")
    op.execute("IF OBJECT_ID(N'[core].[machine_insurance]', N'U') IS NOT NULL DROP TABLE [core].[machine_insurance]")
