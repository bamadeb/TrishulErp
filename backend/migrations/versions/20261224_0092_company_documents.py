"""Company documents (client point 12.1), phase 1 of the Assets, Documents & Compliance module.

  * core.document_type      master of the kinds of company document: group, what it belongs to (company, region,
                            branch, brand or asset), whether it expires, default validity, reminder days, confidential.
  * core.company_document   one document: its type, who it belongs to (company always; region, branch, brand or asset
                            as the type says), number, issuer, issue / valid-from / expiry / renewal-due dates, the
                            employee responsible, and the document it renews (supersedes_document_id), so a renewal
                            is a new row and the history is kept. Files are core.attachment rows with entity_type
                            'core.company_document' (the common document module).
  * core.branch premises    premises_tenure (Owned / Rented / Leased / Shared), owner name, lease start and end:
                            what the missing-document rules of phase 2 ask about (a rented branch needs a rental
                            agreement).
  * Permissions             core.company_document.view / .manage / .confidential, granted to ADMIN and MANAGEMENT.
  * Seed                    the usual document types, editable afterwards.

Re-runnable: every statement checks first.

Revision ID: 0092_company_documents
Revises: 0091_machine_insurance_finance
Created: 2026-12-24
"""

from alembic import op

revision = "0092_company_documents"
down_revision = "0091_machine_insurance_finance"
branch_labels = None
depends_on = None

GROUPS = ("Legal", "Statutory", "Licence", "Property", "Dealership", "Insurance", "Bank", "Vehicle", "Other")
APPLIES_TO = ("Company", "Region", "Branch", "Principal", "Asset")
TENURES = ("Owned", "Rented", "Leased", "Shared")

PERMISSIONS = (
    (
        "core.company_document.view",
        "See company documents (agreements, licences, policies) of the branches you work in",
    ),
    ("core.company_document.manage", "Add, renew, correct and remove company documents and document types"),
    ("core.company_document.confidential", "See and manage company documents marked confidential"),
)

# code, name, group, applies to, has expiry, default validity (months), reminder days, confidential
DOCUMENT_TYPES = (
    ("INCORPORATION", "Certificate of incorporation", "Legal", "Company", 0, None, 30, 0),
    ("MOA_AOA", "Memorandum and articles of association", "Legal", "Company", 0, None, 30, 0),
    ("COMPANY_PAN", "Company PAN", "Statutory", "Company", 0, None, 30, 0),
    ("GST_REGISTRATION", "GST registration certificate", "Statutory", "Branch", 0, None, 30, 0),
    ("MSME_UDYAM", "MSME / Udyam registration", "Statutory", "Company", 0, None, 30, 0),
    ("TRADE_LICENCE", "Trade licence", "Licence", "Branch", 1, 12, 45, 0),
    ("SHOP_ESTABLISHMENT", "Shop and establishment registration", "Licence", "Branch", 1, 60, 45, 0),
    ("FIRE_NOC", "Fire NOC", "Licence", "Branch", 1, 12, 45, 0),
    ("POLLUTION_CONSENT", "Pollution control consent", "Licence", "Branch", 1, 60, 60, 0),
    ("RENTAL_AGREEMENT", "Rental agreement", "Property", "Branch", 1, 11, 60, 0),
    ("LEASE_DEED", "Lease deed", "Property", "Branch", 1, 60, 90, 0),
    ("PROPERTY_TITLE", "Property title deed", "Property", "Branch", 0, None, 30, 1),
    ("PROPERTY_TAX", "Property tax receipt", "Property", "Branch", 1, 12, 30, 0),
    ("DEALERSHIP_AGREEMENT", "Dealership agreement", "Dealership", "Principal", 1, 36, 90, 1),
    ("OEM_AUTHORISATION", "OEM authorisation letter", "Dealership", "Principal", 1, 12, 60, 0),
    ("PROPERTY_INSURANCE", "Fire and burglary insurance", "Insurance", "Branch", 1, 12, 30, 0),
    ("STOCK_INSURANCE", "Stock insurance", "Insurance", "Branch", 1, 12, 30, 0),
    ("BANK_SANCTION", "Bank sanction letter", "Bank", "Company", 1, 12, 60, 1),
    ("VEHICLE_RC", "Vehicle registration certificate", "Vehicle", "Asset", 1, 180, 60, 0),
    ("VEHICLE_INSURANCE", "Vehicle insurance", "Vehicle", "Asset", 1, 12, 30, 0),
    ("VEHICLE_PUC", "Pollution under control certificate", "Vehicle", "Asset", 1, 6, 15, 0),
    ("LEGAL_CASE", "Legal case or notice", "Legal", "Company", 0, None, 30, 1),
)


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"N'{v}'" for v in values)


def _sql(value: object) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, int):
        return str(value)
    return "N'" + str(value).replace("'", "''") + "'"


def upgrade() -> None:
    op.execute(f"""
        IF OBJECT_ID(N'[core].[document_type]', N'U') IS NULL
        CREATE TABLE [core].[document_type] (
            [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_core_document_type] PRIMARY KEY,
            [code] NVARCHAR(30) NOT NULL,
            [name] NVARCHAR(120) NOT NULL,
            [document_group] NVARCHAR(20) NOT NULL,
            [applies_to] NVARCHAR(20) NOT NULL,
            [has_expiry] BIT NOT NULL CONSTRAINT [DF_core_document_type_has_expiry] DEFAULT (1),
            [default_validity_months] SMALLINT NULL,
            [reminder_days] SMALLINT NOT NULL CONSTRAINT [DF_core_document_type_reminder_days] DEFAULT (30),
            [is_confidential] BIT NOT NULL CONSTRAINT [DF_core_document_type_is_confidential] DEFAULT (0),
            [description] NVARCHAR(300) NULL,
            [created_at] DATETIME2(0) NOT NULL CONSTRAINT [DF_core_document_type_created_at] DEFAULT (SYSUTCDATETIME()),
            [created_by_user_id] BIGINT NULL,
            [updated_at] DATETIME2(0) NULL,
            [updated_by_user_id] BIGINT NULL,
            [is_active] BIT NOT NULL CONSTRAINT [DF_core_document_type_is_active] DEFAULT (1),
            [row_version] ROWVERSION NOT NULL,
            CONSTRAINT [UQ_core_document_type_code] UNIQUE ([code]),
            CONSTRAINT [CK_core_document_type_group] CHECK ([document_group] IN ({_in(GROUPS)})),
            CONSTRAINT [CK_core_document_type_applies_to] CHECK ([applies_to] IN ({_in(APPLIES_TO)})),
            CONSTRAINT [CK_core_document_type_numbers] CHECK (
                ([default_validity_months] IS NULL OR [default_validity_months] BETWEEN 1 AND 600)
                AND [reminder_days] BETWEEN 0 AND 365)
        )
    """)
    op.execute("""
        IF OBJECT_ID(N'[core].[company_document]', N'U') IS NULL
        CREATE TABLE [core].[company_document] (
            [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_core_company_document] PRIMARY KEY,
            [document_type_id] BIGINT NOT NULL,
            [company_id] BIGINT NOT NULL,
            [region_id] BIGINT NULL,
            [branch_id] BIGINT NULL,
            [principal_id] BIGINT NULL,
            [asset_id] BIGINT NULL,
            [title] NVARCHAR(200) NOT NULL,
            [document_number] NVARCHAR(60) NULL,
            [issuer] NVARCHAR(120) NULL,
            [issue_date] DATE NULL,
            [valid_from] DATE NULL,
            [expiry_date] DATE NULL,
            [renewal_due_date] DATE NULL,
            [responsible_employee_id] BIGINT NULL,
            [supersedes_document_id] BIGINT NULL,
            [is_confidential] BIT NOT NULL CONSTRAINT [DF_core_company_document_is_confidential] DEFAULT (0),
            [remarks] NVARCHAR(500) NULL,
            [created_at] DATETIME2(0) NOT NULL CONSTRAINT [DF_core_company_document_created_at] DEFAULT (SYSUTCDATETIME()),
            [created_by_user_id] BIGINT NULL,
            [updated_at] DATETIME2(0) NULL,
            [updated_by_user_id] BIGINT NULL,
            [is_active] BIT NOT NULL CONSTRAINT [DF_core_company_document_is_active] DEFAULT (1),
            [row_version] ROWVERSION NOT NULL,
            CONSTRAINT [FK_core_company_document_type] FOREIGN KEY ([document_type_id]) REFERENCES [core].[document_type] ([id]),
            CONSTRAINT [FK_core_company_document_company] FOREIGN KEY ([company_id]) REFERENCES [core].[company] ([id]),
            CONSTRAINT [FK_core_company_document_region] FOREIGN KEY ([region_id]) REFERENCES [core].[region] ([id]),
            CONSTRAINT [FK_core_company_document_branch] FOREIGN KEY ([branch_id]) REFERENCES [core].[branch] ([id]),
            CONSTRAINT [FK_core_company_document_principal] FOREIGN KEY ([principal_id]) REFERENCES [core].[principal] ([id]),
            CONSTRAINT [FK_core_company_document_asset] FOREIGN KEY ([asset_id]) REFERENCES [hr].[asset] ([id]),
            CONSTRAINT [FK_core_company_document_responsible] FOREIGN KEY ([responsible_employee_id]) REFERENCES [core].[employee] ([id]),
            CONSTRAINT [FK_core_company_document_supersedes] FOREIGN KEY ([supersedes_document_id]) REFERENCES [core].[company_document] ([id]),
            CONSTRAINT [CK_core_company_document_dates] CHECK (
                ([valid_from] IS NULL OR [expiry_date] IS NULL OR [valid_from] <= [expiry_date])
                AND ([issue_date] IS NULL OR [expiry_date] IS NULL OR [issue_date] <= [expiry_date])
                AND ([renewal_due_date] IS NULL OR [expiry_date] IS NULL OR [renewal_due_date] <= [expiry_date]))
        )
    """)
    for name, columns in (
        ("IX_core_company_document_branch", "[branch_id], [document_type_id], [expiry_date]"),
        ("IX_core_company_document_company", "[company_id], [document_type_id], [expiry_date]"),
        ("IX_core_company_document_expiry", "[expiry_date]"),
    ):
        op.execute(f"""
            IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'{name}')
            CREATE INDEX [{name}] ON [core].[company_document] ({columns}) WHERE [is_active] = 1
        """)  # noqa: S608 (constants above)
    # A document is renewed once: the renewal that replaces it is unique among live rows.
    op.execute("""
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'UX_core_company_document_supersedes')
        CREATE UNIQUE INDEX [UX_core_company_document_supersedes] ON [core].[company_document] ([supersedes_document_id])
            WHERE [supersedes_document_id] IS NOT NULL AND [is_active] = 1
    """)

    # ------------------------------------------------------------------ branch premises
    for column, definition in (
        ("premises_tenure", "NVARCHAR(20) NULL"),
        ("premises_owner_name", "NVARCHAR(120) NULL"),
        ("lease_start", "DATE NULL"),
        ("lease_end", "DATE NULL"),
    ):
        op.execute(f"""
            IF COL_LENGTH(N'core.branch', N'{column}') IS NULL
            ALTER TABLE [core].[branch] ADD [{column}] {definition}
        """)
    op.execute(f"""
        IF NOT EXISTS (SELECT 1 FROM sys.check_constraints WHERE name = N'CK_core_branch_premises')
        EXEC(N'ALTER TABLE [core].[branch] ADD CONSTRAINT [CK_core_branch_premises] CHECK (
            ([premises_tenure] IS NULL OR [premises_tenure] IN ({_in(TENURES).replace("'", "''")}))
            AND ([lease_start] IS NULL OR [lease_end] IS NULL OR [lease_start] <= [lease_end]))')
    """)  # noqa: S608 (constants above)

    # ------------------------------------------------------------------ permissions
    values = ",\n            ".join(f"({_sql(code)}, {_sql(text)})" for code, text in PERMISSIONS)
    op.execute(f"""
        INSERT INTO [core].[permission] ([code], [module], [description])
        SELECT v.[code], N'Core', v.[description]
        FROM (VALUES
            {values}
        ) v([code], [description])
        WHERE NOT EXISTS (SELECT 1 FROM [core].[permission] p WHERE p.[code] = v.[code]);
    """)  # noqa: S608 (constants above)
    codes = ", ".join(_sql(code) for code, _ in PERMISSIONS)
    op.execute(f"""
        INSERT INTO [core].[role_permission] ([role_id], [permission_id])
        SELECT r.[id], p.[id]
        FROM [core].[role] r
        JOIN [core].[permission] p ON p.[code] IN ({codes})
        WHERE r.[code] IN (N'ADMIN', N'MANAGEMENT')
          AND NOT EXISTS (
            SELECT 1 FROM [core].[role_permission] rp
            WHERE rp.[role_id] = r.[id] AND rp.[permission_id] = p.[id]);
    """)  # noqa: S608 (constants above)

    # ------------------------------------------------------------------ seed document types
    rows = ",\n            ".join("(" + ", ".join(_sql(v) for v in row) + ")" for row in DOCUMENT_TYPES)
    op.execute(f"""
        INSERT INTO [core].[document_type]
            ([code], [name], [document_group], [applies_to], [has_expiry], [default_validity_months],
             [reminder_days], [is_confidential])
        SELECT v.[code], v.[name], v.[grp], v.[applies_to], v.[has_expiry], v.[validity], v.[reminder], v.[confidential]
        FROM (VALUES
            {rows}
        ) v([code], [name], [grp], [applies_to], [has_expiry], [validity], [reminder], [confidential])
        WHERE NOT EXISTS (SELECT 1 FROM [core].[document_type] t WHERE t.[code] = v.[code]);
    """)  # noqa: S608 (constants above)


def downgrade() -> None:
    codes = ", ".join(_sql(code) for code, _ in PERMISSIONS)
    op.execute(f"""
        DELETE rp FROM [core].[role_permission] rp
        JOIN [core].[permission] p ON p.[id] = rp.[permission_id]
        WHERE p.[code] IN ({codes});
        DELETE FROM [core].[permission] WHERE [code] IN ({codes});
    """)  # noqa: S608 (constants above)
    op.execute("""
        IF EXISTS (SELECT 1 FROM sys.check_constraints WHERE name = N'CK_core_branch_premises')
        ALTER TABLE [core].[branch] DROP CONSTRAINT [CK_core_branch_premises]
    """)
    for column in ("lease_end", "lease_start", "premises_owner_name", "premises_tenure"):
        op.execute(f"""
            IF COL_LENGTH(N'core.branch', N'{column}') IS NOT NULL
            ALTER TABLE [core].[branch] DROP COLUMN [{column}]
        """)
    op.execute("IF OBJECT_ID(N'[core].[company_document]', N'U') IS NOT NULL DROP TABLE [core].[company_document]")
    op.execute("IF OBJECT_ID(N'[core].[document_type]', N'U') IS NOT NULL DROP TABLE [core].[document_type]")
