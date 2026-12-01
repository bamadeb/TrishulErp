"""Accounting foundations (step 1.1): per-company accounts and GST set-up, standard account groups, permissions.

  * core.company              + accounting_start_date: documents dated on or after it post to the ledger; empty =
                                the company does not post yet.
  * acc.account_group         + company_id (NULL = a standard group shared by every company), sort_order;
                                code unique per company (was unique overall).
  * acc.cost_centre           + company_id (required); code unique per company.
  * acc.bank_account          + company_id (required), branch_id.
  * acc.gstin_registration    + registration_type (Regular / Composition / SEZ), effective_from, e_invoice_from.
  * acc.journal               journal_no unique per company (was unique overall); + accounting_period_id.
  * acc.gl_entry              ledger indexes by account, customer and supplier with date.
  * acc.company_account       new: the ledger each company uses for a posting role (debtors, sales, GRNI ...).
  * acc.tax_account           new: the ledger each company uses for a GST component and direction.
  * acc.item_category_account new: optional sales / purchase / stock / COGS ledgers per item category per company.
  * seed                      the five account classes and the standard (Tally-style) account groups.
  * permissions               acc.setup.manage, acc.coa.manage, acc.report.view (new) and acc.period.lock (exists)
                              for ADMIN and ACCOUNTS; acc.report.view also for MANAGEMENT.

The acc tables touched here were empty when this was written (no accounting was in use), so the new company
columns are NOT NULL. Re-runnable: every step checks before it changes anything.

Revision ID: 0059_acc_foundations
Revises: 0058_team_department
Created: 2026-12-01
"""

from alembic import op

revision = "0059_acc_foundations"
down_revision = "0058_team_department"
branch_labels = None
depends_on = None

_STD = """
    [created_at] DATETIME2(0) NOT NULL CONSTRAINT [DF_acc_{t}_created_at] DEFAULT (SYSUTCDATETIME()),
    [created_by_user_id] BIGINT NULL,
    [updated_at] DATETIME2(0) NULL,
    [updated_by_user_id] BIGINT NULL,
    [is_active] BIT NOT NULL CONSTRAINT [DF_acc_{t}_is_active] DEFAULT (1),
    [row_version] ROWVERSION NOT NULL"""

# Posting roles: which ledger a company uses for each kind of posting. Kept in step with
# trishul_api.modules.acc.roles.ACCOUNT_ROLES.
ACCOUNT_ROLES = (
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
_ROLES_SQL = ", ".join(f"N'{r}'" for r in ACCOUNT_ROLES)

# (code, name, class_type)
_CLASSES = (
    ("AST", "Assets", "Asset"),
    ("LIA", "Liabilities", "Liability"),
    ("EQT", "Equity", "Equity"),
    ("INC", "Income", "Income"),
    ("EXP", "Expenses", "Expense"),
)

# Standard groups shared by every company: (code, name, class code, parent code, sort order).
_GROUPS = (
    ("CAP", "Capital Account", "EQT", None, 10),
    ("RES", "Reserves & Surplus", "EQT", "CAP", 20),
    ("LOANS", "Loans (Liability)", "LIA", None, 30),
    ("SECLN", "Secured Loans", "LIA", "LOANS", 40),
    ("UNSLN", "Unsecured Loans", "LIA", "LOANS", 50),
    ("BANKOD", "Bank OD Accounts", "LIA", "LOANS", 60),
    ("CURLIA", "Current Liabilities", "LIA", None, 70),
    ("SCRED", "Sundry Creditors", "LIA", "CURLIA", 80),
    ("DUTIES", "Duties & Taxes", "LIA", "CURLIA", 90),
    ("PROV", "Provisions", "LIA", "CURLIA", 100),
    ("CUSTADV", "Advances from Customers", "LIA", "CURLIA", 110),
    ("SUSP", "Suspense Account", "LIA", None, 120),
    ("FIXED", "Fixed Assets", "AST", None, 130),
    ("INVEST", "Investments", "AST", None, 140),
    ("CURAST", "Current Assets", "AST", None, 150),
    ("STOCK", "Stock-in-Hand", "AST", "CURAST", 160),
    ("SDEBT", "Sundry Debtors", "AST", "CURAST", 170),
    ("CASH", "Cash-in-Hand", "AST", "CURAST", 180),
    ("BANK", "Bank Accounts", "AST", "CURAST", 190),
    ("LOANADV", "Loans & Advances (Asset)", "AST", "CURAST", 200),
    ("DEPOSIT", "Deposits (Asset)", "AST", "CURAST", 210),
    ("TAXCR", "Input Tax Credit", "AST", "CURAST", 220),
    ("SALES", "Sales Accounts", "INC", None, 230),
    ("DIRINC", "Direct Incomes", "INC", None, 240),
    ("INDINC", "Indirect Incomes", "INC", None, 250),
    ("PURCH", "Purchase Accounts", "EXP", None, 260),
    ("DIREXP", "Direct Expenses", "EXP", None, 270),
    ("INDEXP", "Indirect Expenses", "EXP", None, 280),
)

_PERMISSIONS = (
    (
        "acc.setup.manage",
        "Set up accounting: financial years, GST registrations, posting set-up, cost centres, bank accounts",
    ),
    ("acc.coa.manage", "Maintain the chart of accounts: account groups and ledgers"),
    ("acc.report.view", "View the accounting set-up, ledgers and accounting reports"),
)
# (permission, role codes)
_GRANTS = (
    ("acc.setup.manage", ("ADMIN", "ACCOUNTS")),
    ("acc.coa.manage", ("ADMIN", "ACCOUNTS")),
    ("acc.report.view", ("ADMIN", "ACCOUNTS", "MANAGEMENT")),
    ("acc.period.lock", ("ADMIN", "ACCOUNTS")),
)


def _std(table: str) -> str:
    return _STD.format(t=table)


def _add_column(table: str, column: str, ddl: str) -> None:
    op.execute(f"""
        IF COL_LENGTH(N'acc.{table}', N'{column}') IS NULL
            ALTER TABLE [acc].[{table}] ADD {ddl};
    """)


def _fk(table: str, name: str, column: str, ref: str) -> None:
    op.execute(f"""
        IF OBJECT_ID(N'[acc].[{name}]', N'F') IS NULL
            ALTER TABLE [acc].[{table}] ADD CONSTRAINT [{name}] FOREIGN KEY ([{column}]) REFERENCES {ref} ([id]);
    """)


def _index(table: str, name: str, ddl: str) -> None:
    op.execute(f"""
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'{name}' AND object_id = OBJECT_ID(N'acc.{table}'))
            {ddl};
    """)  # noqa: S608 - fixed text


def _drop_index(table: str, name: str) -> None:
    op.execute(f"""
        IF EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'{name}' AND object_id = OBJECT_ID(N'acc.{table}'))
            DROP INDEX [{name}] ON [acc].[{table}];
    """)  # noqa: S608 - fixed text


def _create_table(table: str, body: str) -> None:
    op.execute(f"""
        IF OBJECT_ID(N'acc.{table}', N'U') IS NULL
        BEGIN
            CREATE TABLE [acc].[{table}] ({body});
        END
    """)


def upgrade() -> None:
    # ------------------------------------------------------------ company: accounting start date
    op.execute("""
        IF COL_LENGTH(N'core.company', N'accounting_start_date') IS NULL
            ALTER TABLE [core].[company] ADD [accounting_start_date] DATE NULL;
    """)

    # ------------------------------------------------------------ account groups: standard or per company
    _add_column("account_group", "company_id", "[company_id] BIGINT NULL")
    _add_column(
        "account_group",
        "sort_order",
        "[sort_order] INT NOT NULL CONSTRAINT [DF_acc_account_group_sort_order] DEFAULT (0)",
    )
    _fk("account_group", "FK_acc_account_group_company_id", "company_id", "[core].[company]")
    _drop_index("account_group", "UX_acc_account_group_code")
    _index(
        "account_group",
        "UX_acc_account_group_k1",
        "CREATE UNIQUE NONCLUSTERED INDEX [UX_acc_account_group_k1] ON [acc].[account_group] ([company_id], [code])",
    )

    # ------------------------------------------------------------ cost centres per company
    _add_column("cost_centre", "company_id", "[company_id] BIGINT NOT NULL")
    _fk("cost_centre", "FK_acc_cost_centre_company_id", "company_id", "[core].[company]")
    _drop_index("cost_centre", "UX_acc_cost_centre_code")
    _index(
        "cost_centre",
        "UX_acc_cost_centre_k1",
        "CREATE UNIQUE NONCLUSTERED INDEX [UX_acc_cost_centre_k1] ON [acc].[cost_centre] ([company_id], [code])",
    )

    # ------------------------------------------------------------ bank accounts per company and branch
    _add_column("bank_account", "company_id", "[company_id] BIGINT NOT NULL")
    _add_column("bank_account", "branch_id", "[branch_id] BIGINT NULL")
    _fk("bank_account", "FK_acc_bank_account_company_id", "company_id", "[core].[company]")
    _fk("bank_account", "FK_acc_bank_account_branch_id", "branch_id", "[core].[branch]")
    _index(
        "bank_account",
        "IX_acc_bank_account_company_branch",
        "CREATE NONCLUSTERED INDEX [IX_acc_bank_account_company_branch] ON [acc].[bank_account] ([company_id], [branch_id])",
    )

    # ------------------------------------------------------------ GST registrations
    _add_column(
        "gstin_registration",
        "registration_type",
        "[registration_type] NVARCHAR(20) NOT NULL "
        "CONSTRAINT [DF_acc_gstin_registration_registration_type] DEFAULT (N'Regular') "
        "CONSTRAINT [CK_acc_gstin_registration_registration_type] "
        "CHECK ([registration_type] IN (N'Regular', N'Composition', N'SEZ'))",
    )
    _add_column("gstin_registration", "effective_from", "[effective_from] DATE NULL")
    _add_column("gstin_registration", "e_invoice_from", "[e_invoice_from] DATE NULL")

    # ------------------------------------------------------------ journals: numbered per company, in a period
    _drop_index("journal", "UX_acc_journal_journal_no")
    _index(
        "journal",
        "UX_acc_journal_k1",
        "CREATE UNIQUE NONCLUSTERED INDEX [UX_acc_journal_k1] ON [acc].[journal] ([company_id], [journal_no])",
    )
    _add_column("journal", "accounting_period_id", "[accounting_period_id] BIGINT NULL")
    _fk("journal", "FK_acc_journal_accounting_period_id", "accounting_period_id", "[acc].[accounting_period]")
    _index(
        "journal",
        "IX_acc_journal_source",
        "CREATE NONCLUSTERED INDEX [IX_acc_journal_source] ON [acc].[journal] "
        "([source_document_type], [source_document_id])",
    )

    # ------------------------------------------------------------ ledger lookups
    _index(
        "gl_entry",
        "IX_acc_gl_entry_account_date",
        "CREATE NONCLUSTERED INDEX [IX_acc_gl_entry_account_date] ON [acc].[gl_entry] ([gl_account_id], [entry_date]) "
        "INCLUDE ([debit], [credit], [principal_id], [branch_id])",
    )
    _index(
        "gl_entry",
        "IX_acc_gl_entry_customer_date",
        "CREATE NONCLUSTERED INDEX [IX_acc_gl_entry_customer_date] ON [acc].[gl_entry] ([customer_id], [entry_date]) "
        "INCLUDE ([debit], [credit], [gl_account_id]) WHERE [customer_id] IS NOT NULL",
    )
    _index(
        "gl_entry",
        "IX_acc_gl_entry_supplier_date",
        "CREATE NONCLUSTERED INDEX [IX_acc_gl_entry_supplier_date] ON [acc].[gl_entry] ([supplier_id], [entry_date]) "
        "INCLUDE ([debit], [credit], [gl_account_id]) WHERE [supplier_id] IS NOT NULL",
    )

    # ------------------------------------------------------------ default ledgers per company and role
    _create_table(
        "company_account",
        f"""
            [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_acc_company_account] PRIMARY KEY,
            [company_id] BIGINT NOT NULL,
            [account_role] NVARCHAR(30) NOT NULL
                CONSTRAINT [CK_acc_company_account_account_role] CHECK ([account_role] IN ({_ROLES_SQL})),
            [gl_account_id] BIGINT NOT NULL,
            {_std("company_account")},
            CONSTRAINT [FK_acc_company_account_company_id] FOREIGN KEY ([company_id]) REFERENCES [core].[company] ([id]),
            CONSTRAINT [FK_acc_company_account_gl_account_id]
                FOREIGN KEY ([gl_account_id]) REFERENCES [acc].[gl_account] ([id])
        """,
    )
    _index(
        "company_account",
        "UX_acc_company_account_k1",
        "CREATE UNIQUE NONCLUSTERED INDEX [UX_acc_company_account_k1] ON [acc].[company_account] "
        "([company_id], [account_role])",
    )
    _index(
        "company_account",
        "IX_acc_company_account_gl_account_id",
        "CREATE NONCLUSTERED INDEX [IX_acc_company_account_gl_account_id] ON [acc].[company_account] ([gl_account_id])",
    )

    # ------------------------------------------------------------ GST ledgers per company
    _create_table(
        "tax_account",
        f"""
            [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_acc_tax_account] PRIMARY KEY,
            [company_id] BIGINT NOT NULL,
            [tax_component] NVARCHAR(10) NOT NULL
                CONSTRAINT [CK_acc_tax_account_tax_component]
                    CHECK ([tax_component] IN (N'CGST', N'SGST', N'IGST', N'Cess')),
            [direction] NVARCHAR(20) NOT NULL
                CONSTRAINT [CK_acc_tax_account_direction]
                    CHECK ([direction] IN (N'Output', N'Input', N'Reverse charge')),
            [gl_account_id] BIGINT NOT NULL,
            {_std("tax_account")},
            CONSTRAINT [FK_acc_tax_account_company_id] FOREIGN KEY ([company_id]) REFERENCES [core].[company] ([id]),
            CONSTRAINT [FK_acc_tax_account_gl_account_id]
                FOREIGN KEY ([gl_account_id]) REFERENCES [acc].[gl_account] ([id])
        """,
    )
    _index(
        "tax_account",
        "UX_acc_tax_account_k1",
        "CREATE UNIQUE NONCLUSTERED INDEX [UX_acc_tax_account_k1] ON [acc].[tax_account] "
        "([company_id], [tax_component], [direction])",
    )
    _index(
        "tax_account",
        "IX_acc_tax_account_gl_account_id",
        "CREATE NONCLUSTERED INDEX [IX_acc_tax_account_gl_account_id] ON [acc].[tax_account] ([gl_account_id])",
    )

    # ------------------------------------------------------------ ledgers per item category (optional)
    _create_table(
        "item_category_account",
        f"""
            [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_acc_item_category_account] PRIMARY KEY,
            [company_id] BIGINT NOT NULL,
            [item_category_id] BIGINT NOT NULL,
            [sales_gl_account_id] BIGINT NULL,
            [purchase_gl_account_id] BIGINT NULL,
            [stock_gl_account_id] BIGINT NULL,
            [cogs_gl_account_id] BIGINT NULL,
            {_std("item_category_account")},
            CONSTRAINT [FK_acc_item_category_account_company_id]
                FOREIGN KEY ([company_id]) REFERENCES [core].[company] ([id]),
            CONSTRAINT [FK_acc_item_category_account_item_category_id]
                FOREIGN KEY ([item_category_id]) REFERENCES [core].[item_category] ([id]),
            CONSTRAINT [FK_acc_item_category_account_sales_gl_account_id]
                FOREIGN KEY ([sales_gl_account_id]) REFERENCES [acc].[gl_account] ([id]),
            CONSTRAINT [FK_acc_item_category_account_purchase_gl_account_id]
                FOREIGN KEY ([purchase_gl_account_id]) REFERENCES [acc].[gl_account] ([id]),
            CONSTRAINT [FK_acc_item_category_account_stock_gl_account_id]
                FOREIGN KEY ([stock_gl_account_id]) REFERENCES [acc].[gl_account] ([id]),
            CONSTRAINT [FK_acc_item_category_account_cogs_gl_account_id]
                FOREIGN KEY ([cogs_gl_account_id]) REFERENCES [acc].[gl_account] ([id])
        """,
    )
    _index(
        "item_category_account",
        "UX_acc_item_category_account_k1",
        "CREATE UNIQUE NONCLUSTERED INDEX [UX_acc_item_category_account_k1] ON [acc].[item_category_account] "
        "([company_id], [item_category_id])",
    )

    # ------------------------------------------------------------ seed: account classes and standard groups
    for code, name, class_type in _CLASSES:
        op.execute(f"""
            IF NOT EXISTS (SELECT 1 FROM [acc].[account_class] WHERE [code] = N'{code}')
                INSERT INTO [acc].[account_class] ([code], [name], [class_type])
                VALUES (N'{code}', N'{name}', N'{class_type}');
        """)  # noqa: S608 - fixed text
    for code, name, class_code, parent, sort in _GROUPS:
        name_sql = name.replace("'", "''")
        parent_sql = (
            f"(SELECT [id] FROM [acc].[account_group] WHERE [company_id] IS NULL AND [code] = N'{parent}')"  # noqa: S608 - fixed text
            if parent
            else "NULL"
        )
        op.execute(f"""
            IF NOT EXISTS (SELECT 1 FROM [acc].[account_group] WHERE [company_id] IS NULL AND [code] = N'{code}')
                INSERT INTO [acc].[account_group] ([code], [name], [account_class_id], [parent_group_id], [sort_order])
                SELECT N'{code}', N'{name_sql}', c.[id], {parent_sql}, {sort}
                FROM [acc].[account_class] c WHERE c.[code] = N'{class_code}';
        """)  # noqa: S608 - fixed text

    # ------------------------------------------------------------ permissions
    for code, description in _PERMISSIONS:
        op.execute(f"""
            IF NOT EXISTS (SELECT 1 FROM [core].[permission] WHERE [code] = N'{code}')
                INSERT INTO [core].[permission] ([code], [module], [description])
                VALUES (N'{code}', N'Accounts', N'{description}');
        """)  # noqa: S608 - fixed text
    for code, roles in _GRANTS:
        held = ", ".join(f"N'{r}'" for r in roles)
        op.execute(f"""
            INSERT INTO [core].[role_permission] ([role_id], [permission_id])
            SELECT r.[id], p.[id]
            FROM [core].[role] r
            JOIN [core].[permission] p ON p.[code] = N'{code}'
            WHERE r.[code] IN ({held})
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
    for table in ("item_category_account", "tax_account", "company_account"):
        op.execute(f"IF OBJECT_ID(N'acc.{table}', N'U') IS NOT NULL DROP TABLE [acc].[{table}];")
    # Standard groups and classes are left in place: ledgers may already point at them.
    _drop_index("gl_entry", "IX_acc_gl_entry_supplier_date")
    _drop_index("gl_entry", "IX_acc_gl_entry_customer_date")
    _drop_index("journal", "IX_acc_journal_source")
    op.execute("""
        IF OBJECT_ID(N'[acc].[FK_acc_journal_accounting_period_id]', N'F') IS NOT NULL
            ALTER TABLE [acc].[journal] DROP CONSTRAINT [FK_acc_journal_accounting_period_id];
        IF COL_LENGTH(N'acc.journal', N'accounting_period_id') IS NOT NULL
            ALTER TABLE [acc].[journal] DROP COLUMN [accounting_period_id];
    """)
    _drop_index("journal", "UX_acc_journal_k1")
    op.execute("CREATE UNIQUE NONCLUSTERED INDEX [UX_acc_journal_journal_no] ON [acc].[journal] ([journal_no]);")
    op.execute("""
        ALTER TABLE [acc].[gstin_registration] DROP CONSTRAINT [CK_acc_gstin_registration_registration_type],
            [DF_acc_gstin_registration_registration_type];
        ALTER TABLE [acc].[gstin_registration] DROP COLUMN [registration_type], [effective_from], [e_invoice_from];
    """)
    _drop_index("bank_account", "IX_acc_bank_account_company_branch")
    op.execute("""
        ALTER TABLE [acc].[bank_account] DROP CONSTRAINT [FK_acc_bank_account_company_id], [FK_acc_bank_account_branch_id];
        ALTER TABLE [acc].[bank_account] DROP COLUMN [company_id], [branch_id];
    """)
    _drop_index("cost_centre", "UX_acc_cost_centre_k1")
    op.execute("""
        ALTER TABLE [acc].[cost_centre] DROP CONSTRAINT [FK_acc_cost_centre_company_id];
        ALTER TABLE [acc].[cost_centre] DROP COLUMN [company_id];
        CREATE UNIQUE NONCLUSTERED INDEX [UX_acc_cost_centre_code] ON [acc].[cost_centre] ([code]);
    """)
    # Fails if a company has its own group: delete or rename those first.
    _drop_index("account_group", "UX_acc_account_group_k1")
    op.execute("""
        ALTER TABLE [acc].[account_group] DROP CONSTRAINT [FK_acc_account_group_company_id],
            [DF_acc_account_group_sort_order];
        ALTER TABLE [acc].[account_group] DROP COLUMN [company_id], [sort_order];
        CREATE UNIQUE NONCLUSTERED INDEX [UX_acc_account_group_code] ON [acc].[account_group] ([code]);
    """)
    op.execute("""
        IF COL_LENGTH(N'core.company', N'accounting_start_date') IS NOT NULL
            ALTER TABLE [core].[company] DROP COLUMN [accounting_start_date];
    """)
