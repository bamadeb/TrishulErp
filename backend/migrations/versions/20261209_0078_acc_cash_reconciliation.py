"""Branch cash reconciliation (step 3.5).

  * acc.company_account       posting role CASH_DIFFERENCE (the "Cash Short / Excess" ledger) allowed.
  * acc.cash_reconciliation   (created empty in the original schema; one row per branch and day, collector NULL)
                              gains the day's book figures (opening_amount, cash_in_amount, cash_out_amount; the
                              existing expected_amount is the closing book balance and deposited_amount the cash
                              sent to a bank), denominations (the note-by-note count, JSON), counted_by_user_id
                              (who entered the current count; the approver must be someone else), decision_note
                              and journal_id (the difference journal, posted on approval).

acc.cash_reconciliation holds no rows on RDS (checked 2026-12-09). Re-runnable.

Revision ID: 0078_acc_cash_reconciliation
Revises: 0076_acc_bank_reconciliation
Created: 2026-12-09
"""

from alembic import op

revision = "0078_acc_cash_reconciliation"
down_revision = "0076_acc_bank_reconciliation"
branch_labels = None
depends_on = None

_BASE_ROLES = (
    "DEBTORS",
    "CREDITORS",
    "SALES",
    "SERVICE_INCOME",
    "OTHER_CHARGES_INCOME",
    "PURCHASES",
    "FREIGHT_INWARD",
    "STOCK",
    "GRNI",
    "COGS",
    "STOCK_ADJUSTMENT",
    "ROUND_OFF",
    "DISCOUNT",
    "CUSTOMER_ADVANCE",
    "SUPPLIER_ADVANCE",
    "BANK_CHARGES",
    "TDS_PAYABLE",
    "TDS_RECEIVABLE",
    "RETAINED_EARNINGS",
    "OPENING_DIFFERENCE",
)
#: The roles the check allows after this migration; kept in step with trishul_api.db.models.accounting.ACCOUNT_ROLES.
ACCOUNT_ROLES = (*_BASE_ROLES, "CASH_DIFFERENCE")
_CHECK = "CK_acc_company_account_account_role"


def _role_check(roles: tuple[str, ...]) -> str:
    values = ", ".join(f"N'{r}'" for r in roles)
    return f"""
        IF OBJECT_ID(N'acc.{_CHECK}', N'C') IS NOT NULL
            ALTER TABLE [acc].[company_account] DROP CONSTRAINT [{_CHECK}];
        ALTER TABLE [acc].[company_account] WITH CHECK ADD CONSTRAINT [{_CHECK}]
            CHECK ([account_role] IN ({values}));
    """


_COLUMNS = (
    ("opening_amount", "DECIMAL(18,2) NULL"),
    ("cash_in_amount", "DECIMAL(18,2) NULL"),
    ("cash_out_amount", "DECIMAL(18,2) NULL"),
    ("denominations", "NVARCHAR(400) NULL"),
    ("decision_note", "NVARCHAR(300) NULL"),
)


def upgrade() -> None:
    op.execute(_role_check(ACCOUNT_ROLES))
    for name, kind in _COLUMNS:
        op.execute(f"""
            IF COL_LENGTH(N'acc.cash_reconciliation', N'{name}') IS NULL
                ALTER TABLE [acc].[cash_reconciliation] ADD [{name}] {kind};
        """)
    op.execute("""
        IF COL_LENGTH(N'acc.cash_reconciliation', N'journal_id') IS NULL
            ALTER TABLE [acc].[cash_reconciliation] ADD [journal_id] BIGINT NULL
                CONSTRAINT [FK_acc_cash_reconciliation_journal_id] REFERENCES [acc].[journal] ([id]);
        IF COL_LENGTH(N'acc.cash_reconciliation', N'counted_by_user_id') IS NULL
            ALTER TABLE [acc].[cash_reconciliation] ADD [counted_by_user_id] BIGINT NULL
                CONSTRAINT [FK_acc_cash_reconciliation_counted_by_user_id] REFERENCES [core].[app_user] ([id]);
    """)


def downgrade() -> None:
    op.execute("""
        IF COL_LENGTH(N'acc.cash_reconciliation', N'counted_by_user_id') IS NOT NULL
        BEGIN
            ALTER TABLE [acc].[cash_reconciliation] DROP CONSTRAINT [FK_acc_cash_reconciliation_counted_by_user_id];
            ALTER TABLE [acc].[cash_reconciliation] DROP COLUMN [counted_by_user_id];
        END
        IF COL_LENGTH(N'acc.cash_reconciliation', N'journal_id') IS NOT NULL
        BEGIN
            ALTER TABLE [acc].[cash_reconciliation] DROP CONSTRAINT [FK_acc_cash_reconciliation_journal_id];
            ALTER TABLE [acc].[cash_reconciliation] DROP COLUMN [journal_id];
        END
    """)
    for name, _ in _COLUMNS:
        op.execute(f"""
            IF COL_LENGTH(N'acc.cash_reconciliation', N'{name}') IS NOT NULL
                ALTER TABLE [acc].[cash_reconciliation] DROP COLUMN [{name}];
        """)
    op.execute("DELETE FROM [acc].[company_account] WHERE [account_role] = N'CASH_DIFFERENCE';")
    op.execute(_role_check(_BASE_ROLES))
