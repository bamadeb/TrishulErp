"""Asset register (client points 12.3 and 12.5), phase 3 of the Assets, Documents & Compliance module.

hr.asset and hr.asset_assignment exist since schema v3 and are extended in place: separation's full and final
settlement and hr.vehicle already read them.

  * hr.asset_category       kinds of asset (computers, furniture, ACs, water purifiers, workshop tools, vehicles,
                            machinery ...): tag prefix for new asset tags, usual life, whether an AMC is usual.
  * hr.asset (extended)     company, branch, where in it, department, category, make, model, supplier and invoice,
                            warranty end, expected life, replacement due, condition, the employee responsible,
                            disposal date / value / reason, notes. Status also Lost and Disposed. The old type
                            lookup becomes optional; existing rows get the category matching their type.
  * hr.asset_assignment     adds who issued the asset, its condition on issue and a remark.
  * hr.asset_movement       each move between branches, places or departments: the location history.
  * Permissions             hr.asset.view and hr.asset.manage, granted to ADMIN and MANAGEMENT.

Re-runnable: every statement checks first.

Revision ID: 0094_asset_register
Revises: 0093_document_compliance
Created: 2026-12-28
"""

from alembic import op

revision = "0094_asset_register"
down_revision = "0093_document_compliance"
branch_labels = None
depends_on = None

STATUSES_BEFORE = ("In store", "Assigned", "Repair", "Retired")
STATUSES_AFTER = (*STATUSES_BEFORE, "Lost", "Disposed")
CONDITIONS = ("Good", "Fair", "Poor", "Damaged")

# code, name, tag prefix, usual life (months), AMC usual, old ASSET_TYPE lookup code
CATEGORIES = (
    ("IT", "Computers and IT", "IT", 48, 0, "LAPTOP"),
    ("MOBILE", "Mobile phones", "MOB", 36, 0, "MOBILE_PHONE"),
    ("SIM", "SIM cards", "SIM", None, 0, "SIM_CARD"),
    ("FURNITURE", "Furniture", "FUR", 120, 0, None),
    ("AC", "Air conditioners", "AC", 96, 1, None),
    ("WATER_PURIFIER", "Water purifiers", "WP", 60, 1, None),
    ("WORKSHOP_TOOL", "Workshop tools", "TOOL", 84, 0, "TOOL_KIT"),
    ("VEHICLE", "Vehicles", "VEH", 120, 0, "VEHICLE"),
    ("MACHINERY", "Machinery and equipment", "MCH", 120, 1, None),
    ("OTHER", "Other", "AST", None, 0, None),
)

PERMISSIONS = (
    ("hr.asset.view", "See the asset register of the branches you work in"),
    ("hr.asset.manage", "Add, assign, move, repair and dispose of company assets; import the asset list"),
)


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"N'{v}'" for v in values)


def _sql(value: object) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, int):
        return str(value)
    return "N'" + str(value).replace("'", "''") + "'"


def _add_column(table: str, column: str, definition: str) -> None:
    op.execute(f"""
        IF COL_LENGTH(N'hr.{table}', N'{column}') IS NULL
        ALTER TABLE [hr].[{table}] ADD [{column}] {definition}
    """)


def _foreign_key(table: str, column: str, target: str) -> None:
    name = f"FK_hr_{table}_{column}"
    op.execute(f"""
        IF OBJECT_ID(N'[hr].[{name}]', N'F') IS NULL
        ALTER TABLE [hr].[{table}] ADD CONSTRAINT [{name}] FOREIGN KEY ([{column}]) REFERENCES {target} ([id])
    """)


def _status_check(values: tuple[str, ...]) -> None:
    op.execute("""
        IF OBJECT_ID(N'[hr].[CK_hr_asset_status]', N'C') IS NOT NULL
            ALTER TABLE [hr].[asset] DROP CONSTRAINT [CK_hr_asset_status];
    """)
    op.execute(f"ALTER TABLE [hr].[asset] ADD CONSTRAINT [CK_hr_asset_status] CHECK ([status] IN ({_in(values)}));")


def upgrade() -> None:
    op.execute("""
        IF OBJECT_ID(N'[hr].[asset_category]', N'U') IS NULL
        CREATE TABLE [hr].[asset_category] (
            [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_hr_asset_category] PRIMARY KEY,
            [code] NVARCHAR(30) NOT NULL,
            [name] NVARCHAR(80) NOT NULL,
            [tag_prefix] NVARCHAR(10) NOT NULL,
            [default_life_months] SMALLINT NULL,
            [amc_expected] BIT NOT NULL CONSTRAINT [DF_hr_asset_category_amc_expected] DEFAULT (0),
            [description] NVARCHAR(200) NULL,
            [created_at] DATETIME2(0) NOT NULL CONSTRAINT [DF_hr_asset_category_created_at] DEFAULT (SYSUTCDATETIME()),
            [created_by_user_id] BIGINT NULL,
            [updated_at] DATETIME2(0) NULL,
            [updated_by_user_id] BIGINT NULL,
            [is_active] BIT NOT NULL CONSTRAINT [DF_hr_asset_category_is_active] DEFAULT (1),
            [row_version] ROWVERSION NOT NULL,
            CONSTRAINT [UQ_hr_asset_category_code] UNIQUE ([code]),
            CONSTRAINT [CK_hr_asset_category_life] CHECK (
                [default_life_months] IS NULL OR [default_life_months] BETWEEN 1 AND 600)
        )
    """)
    rows = ",\n            ".join("(" + ", ".join(_sql(v) for v in row[:5]) + ")" for row in CATEGORIES)
    op.execute(f"""
        INSERT INTO [hr].[asset_category] ([code], [name], [tag_prefix], [default_life_months], [amc_expected])
        SELECT v.[code], v.[name], v.[prefix], v.[life], v.[amc]
        FROM (VALUES
            {rows}
        ) v([code], [name], [prefix], [life], [amc])
        WHERE NOT EXISTS (SELECT 1 FROM [hr].[asset_category] c WHERE c.[code] = v.[code]);
    """)  # noqa: S608 (constants above)

    # ------------------------------------------------------------------ hr.asset
    op.execute("""
        IF EXISTS (SELECT 1 FROM sys.columns WHERE object_id = OBJECT_ID(N'hr.asset')
                   AND name = N'asset_type_lookup_id' AND is_nullable = 0)
        ALTER TABLE [hr].[asset] ALTER COLUMN [asset_type_lookup_id] BIGINT NULL
    """)
    for column, definition in (
        ("asset_category_id", "BIGINT NULL"),
        ("company_id", "BIGINT NULL"),
        ("branch_id", "BIGINT NULL"),
        ("location_text", "NVARCHAR(120) NULL"),
        ("department_id", "BIGINT NULL"),
        ("make", "NVARCHAR(60) NULL"),
        ("model", "NVARCHAR(80) NULL"),
        ("supplier_id", "BIGINT NULL"),
        ("supplier_invoice_id", "BIGINT NULL"),
        ("invoice_no", "NVARCHAR(40) NULL"),
        ("warranty_end_date", "DATE NULL"),
        ("expected_life_months", "SMALLINT NULL"),
        ("replacement_due_date", "DATE NULL"),
        ("condition", "NVARCHAR(20) NULL"),
        ("responsible_employee_id", "BIGINT NULL"),
        ("disposal_date", "DATE NULL"),
        ("disposal_value", "DECIMAL(18,2) NULL"),
        ("disposal_reason", "NVARCHAR(200) NULL"),
        ("notes", "NVARCHAR(500) NULL"),
    ):
        _add_column("asset", column, definition)
    for column, target in (
        ("asset_category_id", "[hr].[asset_category]"),
        ("company_id", "[core].[company]"),
        ("branch_id", "[core].[branch]"),
        ("department_id", "[hr].[department]"),
        ("supplier_id", "[core].[supplier]"),
        ("supplier_invoice_id", "[pur].[supplier_invoice]"),
        ("responsible_employee_id", "[core].[employee]"),
    ):
        _foreign_key("asset", column, target)
    _status_check(STATUSES_AFTER)
    op.execute(f"""
        IF OBJECT_ID(N'[hr].[CK_hr_asset_details]', N'C') IS NULL
        EXEC(N'ALTER TABLE [hr].[asset] ADD CONSTRAINT [CK_hr_asset_details] CHECK (
            ([condition] IS NULL OR [condition] IN ({_in(CONDITIONS).replace("'", "''")}))
            AND ([expected_life_months] IS NULL OR [expected_life_months] BETWEEN 1 AND 600)
            AND ([purchase_value] IS NULL OR [purchase_value] >= 0)
            AND ([disposal_value] IS NULL OR [disposal_value] >= 0))')
    """)
    for name, columns in (
        ("IX_hr_asset_branch", "[branch_id], [status]"),
        ("IX_hr_asset_category", "[asset_category_id]"),
        ("IX_hr_asset_warranty", "[warranty_end_date]"),
    ):
        op.execute(f"""
            IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'{name}')
            CREATE INDEX [{name}] ON [hr].[asset] ({columns}) WHERE [is_active] = 1
        """)  # noqa: S608 (constants above)
    # Existing assets take the category of their old type.
    for code, *_rest, lookup in CATEGORIES:
        if lookup is None:
            continue
        op.execute(f"""
            UPDATE a SET a.[asset_category_id] = c.[id]
            FROM [hr].[asset] a
            JOIN [core].[lookup_value] v ON v.[id] = a.[asset_type_lookup_id]
            JOIN [hr].[asset_category] c ON c.[code] = N'{code}'
            WHERE a.[asset_category_id] IS NULL AND v.[code] = N'{lookup}';
        """)  # noqa: S608 (constants above)
    op.execute("""
        UPDATE a SET a.[asset_category_id] = c.[id]
        FROM [hr].[asset] a JOIN [hr].[asset_category] c ON c.[code] = N'OTHER'
        WHERE a.[asset_category_id] IS NULL;
    """)

    # ------------------------------------------------------------------ hr.asset_assignment
    _add_column("asset_assignment", "issued_by_user_id", "BIGINT NULL")
    _add_column("asset_assignment", "condition_on_issue", "NVARCHAR(200) NULL")
    _add_column("asset_assignment", "remarks", "NVARCHAR(300) NULL")
    _foreign_key("asset_assignment", "issued_by_user_id", "[core].[app_user]")
    op.execute("""
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_hr_asset_assignment_open')
        CREATE INDEX [IX_hr_asset_assignment_open] ON [hr].[asset_assignment] ([asset_id], [employee_id])
            WHERE [returned_on] IS NULL AND [is_active] = 1
    """)

    # ------------------------------------------------------------------ hr.asset_movement
    op.execute("""
        IF OBJECT_ID(N'[hr].[asset_movement]', N'U') IS NULL
        CREATE TABLE [hr].[asset_movement] (
            [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_hr_asset_movement] PRIMARY KEY,
            [asset_id] BIGINT NOT NULL,
            [moved_on] DATE NOT NULL,
            [from_branch_id] BIGINT NULL,
            [to_branch_id] BIGINT NULL,
            [from_location_text] NVARCHAR(120) NULL,
            [to_location_text] NVARCHAR(120) NULL,
            [from_department_id] BIGINT NULL,
            [to_department_id] BIGINT NULL,
            [reason] NVARCHAR(200) NULL,
            [moved_by_user_id] BIGINT NULL,
            [created_at] DATETIME2(0) NOT NULL CONSTRAINT [DF_hr_asset_movement_created_at] DEFAULT (SYSUTCDATETIME()),
            [created_by_user_id] BIGINT NULL,
            [updated_at] DATETIME2(0) NULL,
            [updated_by_user_id] BIGINT NULL,
            [is_active] BIT NOT NULL CONSTRAINT [DF_hr_asset_movement_is_active] DEFAULT (1),
            [row_version] ROWVERSION NOT NULL,
            CONSTRAINT [FK_hr_asset_movement_asset] FOREIGN KEY ([asset_id]) REFERENCES [hr].[asset] ([id]),
            CONSTRAINT [FK_hr_asset_movement_from_branch] FOREIGN KEY ([from_branch_id]) REFERENCES [core].[branch] ([id]),
            CONSTRAINT [FK_hr_asset_movement_to_branch] FOREIGN KEY ([to_branch_id]) REFERENCES [core].[branch] ([id]),
            CONSTRAINT [FK_hr_asset_movement_from_department] FOREIGN KEY ([from_department_id])
                REFERENCES [hr].[department] ([id]),
            CONSTRAINT [FK_hr_asset_movement_to_department] FOREIGN KEY ([to_department_id])
                REFERENCES [hr].[department] ([id]),
            CONSTRAINT [FK_hr_asset_movement_moved_by] FOREIGN KEY ([moved_by_user_id]) REFERENCES [core].[app_user] ([id])
        )
    """)
    op.execute("""
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_hr_asset_movement_asset')
        CREATE INDEX [IX_hr_asset_movement_asset] ON [hr].[asset_movement] ([asset_id], [moved_on])
    """)

    # ------------------------------------------------------------------ permissions
    for code, description in PERMISSIONS:
        op.execute(f"""
            IF NOT EXISTS (SELECT 1 FROM [core].[permission] WHERE [code] = N'{code}')
                INSERT INTO [core].[permission] ([code], [module], [description])
                VALUES (N'{code}', N'HR', N'{description}');
            INSERT INTO [core].[role_permission] ([role_id], [permission_id])
            SELECT r.[id], p.[id] FROM [core].[role] r
            JOIN [core].[permission] p ON p.[code] = N'{code}'
            WHERE r.[code] IN (N'ADMIN', N'MANAGEMENT')
              AND NOT EXISTS (SELECT 1 FROM [core].[role_permission] rp
                              WHERE rp.[role_id] = r.[id] AND rp.[permission_id] = p.[id]);
        """)  # noqa: S608 (constants above)


def downgrade() -> None:
    codes = ", ".join(f"N'{c}'" for c, _ in PERMISSIONS)
    op.execute(f"""
        DELETE rp FROM [core].[role_permission] rp JOIN [core].[permission] p ON p.[id] = rp.[permission_id]
        WHERE p.[code] IN ({codes});
        DELETE FROM [core].[permission] WHERE [code] IN ({codes});
    """)  # noqa: S608 (constants above)
    op.execute("IF OBJECT_ID(N'[hr].[asset_movement]', N'U') IS NOT NULL DROP TABLE [hr].[asset_movement]")
    op.execute("""
        IF EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_hr_asset_assignment_open')
        DROP INDEX [IX_hr_asset_assignment_open] ON [hr].[asset_assignment]
    """)
    for name in ("FK_hr_asset_assignment_issued_by_user_id",):
        op.execute(
            f"IF OBJECT_ID(N'[hr].[{name}]', N'F') IS NOT NULL ALTER TABLE [hr].[asset_assignment] DROP CONSTRAINT [{name}]"
        )
    for column in ("remarks", "condition_on_issue", "issued_by_user_id"):
        op.execute(
            f"IF COL_LENGTH(N'hr.asset_assignment', N'{column}') IS NOT NULL ALTER TABLE [hr].[asset_assignment] DROP COLUMN [{column}]"
        )
    for name in ("IX_hr_asset_branch", "IX_hr_asset_category", "IX_hr_asset_warranty"):
        op.execute(f"IF EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'{name}') DROP INDEX [{name}] ON [hr].[asset]")  # noqa: S608
    op.execute(
        "IF OBJECT_ID(N'[hr].[CK_hr_asset_details]', N'C') IS NOT NULL ALTER TABLE [hr].[asset] DROP CONSTRAINT [CK_hr_asset_details]"
    )
    for column in (
        "asset_category_id",
        "company_id",
        "branch_id",
        "department_id",
        "supplier_id",
        "supplier_invoice_id",
        "responsible_employee_id",
    ):
        name = f"FK_hr_asset_{column}"
        op.execute(
            f"IF OBJECT_ID(N'[hr].[{name}]', N'F') IS NOT NULL ALTER TABLE [hr].[asset] DROP CONSTRAINT [{name}]"
        )
    # Lost and Disposed assets go back to Retired so the old status rule holds.
    op.execute("UPDATE [hr].[asset] SET [status] = N'Retired' WHERE [status] IN (N'Lost', N'Disposed')")
    _status_check(STATUSES_BEFORE)
    for column in (
        "notes",
        "disposal_reason",
        "disposal_value",
        "disposal_date",
        "responsible_employee_id",
        "condition",
        "replacement_due_date",
        "expected_life_months",
        "warranty_end_date",
        "invoice_no",
        "supplier_invoice_id",
        "supplier_id",
        "model",
        "make",
        "department_id",
        "location_text",
        "branch_id",
        "company_id",
        "asset_category_id",
    ):
        op.execute(
            f"IF COL_LENGTH(N'hr.asset', N'{column}') IS NOT NULL ALTER TABLE [hr].[asset] DROP COLUMN [{column}]"
        )
    op.execute("IF OBJECT_ID(N'[hr].[asset_category]', N'U') IS NOT NULL DROP TABLE [hr].[asset_category]")
    # asset_type_lookup_id stays nullable: rows added meanwhile may have none.
