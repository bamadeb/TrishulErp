"""Job titles and system access: a suggested role per designation, and a cleaner list.

- core.designation_access: the role the user form suggests for a job title, or "NoLogin". It grants nothing.
  No row means the role is chosen manually. Seeded with a first draft; existing rows are left alone.
- Seven designations copied from the role list are deactivated, unless an active employee holds one.
  They are not deleted: old records keep their title.
- Roles without a description get one. Descriptions already written are kept.

No user, user role or role permission is changed.
Applied by scripts/apply_job_title_access.py; alembic_version is not updated. Re-runnable.

Revision ID: 0106_job_title_access
Revises: 0105_team_lead_call_import
Created: 2026-12-29
"""

from alembic import op

revision = "0106_job_title_access"
down_revision = "0105_team_lead_call_import"
branch_labels = None
depends_on = None

UNUSED_TITLES = ("ACCOUNTS", "BACK_OFFICE", "BRAND_MANAGER", "INVENTORY", "MANAGEMENT", "PURCHASE", "WAREHOUSE")

SUGGESTED_ROLES = {
    "SERVICE_ENG": "SERVICE_ENGINEER",
    "SRSE": "SERVICE_ENGINEER",
    "JRSE": "SERVICE_ENGINEER",
    "ASSE": "SERVICE_ENGINEER",
    "TEAM_LEAD": "TEAM_LEAD",
    "TL": "TEAM_LEAD",
    "COORDINATOR": "COORDINATOR",
    "SALESPERSON": "SALESPERSON",
    "SALES_EXECUTIVE": "SALESPERSON",
    "JR_SALES_EXECUTIVE": "SALESPERSON",
    "SR_SALES_EXECUTIVE": "SALESPERSON",
    "SALES_TEAM_LEAD": "SALES_TEAM_LEAD",
    "SALES_MANAGER": "SALES_MANAGER",
    "STORE": "WAREHOUSE",
    "STORE_ASSISTANT": "WAREHOUSE",
    "POFF": "INVENTORY",
    "JR_PARTS_OFFICER": "INVENTORY",
    "SR_PARTS_OFFICER": "INVENTORY",
    "PARTS_ASSISTANT": "INVENTORY",
    "PARTS_CO_ORDINATOR": "INVENTORY",
    "SRSCO": "COORDINATOR",
    "SOFF": "SALESPERSON",
    "RM": "SALES_MANAGER",
    # Sensitive roles, confirmed by the user on 2026-12-29.
    "ACCOUNTS_EXECUTIVE": "ACCOUNTS",
    "SR_ACCOUNTS_EXECUTIV": "ACCOUNTS",  # the code is cut at 20 characters
    "HR": "HR",
    "DIRECTOR": "MANAGEMENT",
    "MANAGING_DIRECTOR": "MANAGEMENT",
}
NO_LOGIN = ("OBOY", "DRVR", "PEON", "WELD", "SWPR", "CTKR", "OPER", "OPERATOR_CUM_MECHANI")

ROLE_DESCRIPTIONS = {
    "ADMIN": "Full access to every module, brand and branch, including users and roles. Give to very few people",
    "MANAGEMENT": "Views information in every module, for every brand and branch",
    "ACCOUNTS": "Accounts, purchase and sales finance work. Sees every brand and branch",
    "BACK_OFFICE": "Office work for service calls",
    "TEAM_LEAD": "Leads service engineers: assigns their calls and follows up the team",
    "SERVICE_ENGINEER": "Works on the service calls assigned to them",
    "SALESPERSON": "Works on their own leads, deals and visits",
    "SALES_MANAGER": "Manages the sales team, its leads and deals, and sales settings",
    "BRAND_MANAGER": "Follows the pre-sales work of their brands",
    "WAREHOUSE": "Runs a store: receives, keeps and issues stock",
    "PURCHASE": "Purchase work: orders and suppliers",
    "HR": "HR work: employees, attendance, leave, payroll and recruitment",
    "HR_ADMIN": "HR work, and also manages users and roles",
}


def upgrade() -> None:
    op.execute(
        """
        IF OBJECT_ID(N'core.designation_access', N'U') IS NULL
            CREATE TABLE [core].[designation_access] (
                [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_core_designation_access] PRIMARY KEY,
                [designation_id] BIGINT NOT NULL
                    CONSTRAINT [FK_core_designation_access_designation] REFERENCES [hr].[designation]([id]),
                [access] NVARCHAR(10) NOT NULL,
                [role_id] BIGINT NULL CONSTRAINT [FK_core_designation_access_role] REFERENCES [core].[role]([id]),
                [created_at] DATETIME2(0) NOT NULL
                    CONSTRAINT [DF_core_designation_access_created_at] DEFAULT SYSUTCDATETIME(),
                [created_by_user_id] BIGINT NULL,
                [updated_at] DATETIME2(0) NULL,
                [updated_by_user_id] BIGINT NULL,
                CONSTRAINT [UQ_core_designation_access_designation] UNIQUE ([designation_id]),
                CONSTRAINT [CK_core_designation_access] CHECK (
                    ([access] = N'Role' AND [role_id] IS NOT NULL) OR ([access] = N'NoLogin' AND [role_id] IS NULL)
                )
            );
        """
    )
    pairs = ", ".join(f"(N'{title}', N'{role}')" for title, role in SUGGESTED_ROLES.items())
    op.execute(f"""
        INSERT INTO [core].[designation_access] ([designation_id], [access], [role_id])
        SELECT d.[id], N'Role', r.[id]
        FROM (VALUES {pairs}) v([title], [role])
        JOIN [hr].[designation] d ON d.[code] = v.[title]
        JOIN [core].[role] r ON r.[code] = v.[role]
        WHERE NOT EXISTS (SELECT 1 FROM [core].[designation_access] a WHERE a.[designation_id] = d.[id]);
    """)  # noqa: S608 - fixed text
    op.execute(f"""
        INSERT INTO [core].[designation_access] ([designation_id], [access])
        SELECT d.[id], N'NoLogin' FROM [hr].[designation] d
        WHERE d.[code] IN ({_codes(NO_LOGIN)})
          AND NOT EXISTS (SELECT 1 FROM [core].[designation_access] a WHERE a.[designation_id] = d.[id]);
    """)  # noqa: S608 - fixed text
    op.execute(f"""
        UPDATE d SET d.[is_active] = 0, d.[updated_at] = SYSUTCDATETIME()
        FROM [hr].[designation] d
        WHERE d.[code] IN ({_codes(UNUSED_TITLES)}) AND d.[is_active] = 1
          AND NOT EXISTS (SELECT 1 FROM [core].[employee] e WHERE e.[designation_id] = d.[id] AND e.[is_active] = 1);
    """)  # noqa: S608 - fixed text
    texts = ", ".join(f"(N'{code}', N'{text}')" for code, text in ROLE_DESCRIPTIONS.items())
    op.execute(f"""
        UPDATE r SET r.[description] = v.[text], r.[updated_at] = SYSUTCDATETIME()
        FROM [core].[role] r
        JOIN (VALUES {texts}) v([code], [text]) ON v.[code] = r.[code]
        WHERE NULLIF(LTRIM(r.[description]), N'') IS NULL;
    """)  # noqa: S608 - fixed text


def downgrade() -> None:
    """Drops the suggestions and brings the seven titles back. Role descriptions stay: they only explain."""
    op.execute(f"""
        UPDATE [hr].[designation] SET [is_active] = 1, [updated_at] = SYSUTCDATETIME()
        WHERE [code] IN ({_codes(UNUSED_TITLES)});
    """)  # noqa: S608 - fixed text
    op.execute("DROP TABLE IF EXISTS [core].[designation_access];")


def _codes(codes: tuple[str, ...]) -> str:
    return ", ".join(f"N'{code}'" for code in codes)
