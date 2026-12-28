"""Physical verification of assets (client point 12.4), phase 5 of the Assets, Documents & Compliance module.

  * hr.asset_verification         a verification round at one branch: who started it, when, and when it was closed.
                                  Starting it lists every asset in use at the branch (expected = 1).
  * hr.asset_verification_line    one asset in a round: Found, Damaged, Not found, or Moved (found at this branch but
                                  registered at another: added while scanning, expected = 0); who checked it, when,
                                  where (GPS) and a note. Lines still unchecked at closing become Not found.
  * Permission                    hr.asset.verify (run rounds and scan), granted to ADMIN and MANAGEMENT.

Assets carry QR labels of their asset tag (printed from the register); scanning or typing the tag checks it.

Re-runnable: every statement checks first.

Revision ID: 0096_asset_verification
Revises: 0095_asset_lifecycle
Created: 2026-12-28
"""

from alembic import op

revision = "0096_asset_verification"
down_revision = "0095_asset_lifecycle"
branch_labels = None
depends_on = None

RESULTS = ("Found", "Damaged", "Not found", "Moved")
PERMISSION = ("hr.asset.verify", "Run physical verification rounds of assets and scan their QR labels")


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"N'{v}'" for v in values)


def upgrade() -> None:
    op.execute("""
        IF OBJECT_ID(N'[hr].[asset_verification]', N'U') IS NULL
        CREATE TABLE [hr].[asset_verification] (
            [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_hr_asset_verification] PRIMARY KEY,
            [branch_id] BIGINT NOT NULL,
            [title] NVARCHAR(120) NOT NULL,
            [status] NVARCHAR(20) NOT NULL CONSTRAINT [DF_hr_asset_verification_status] DEFAULT (N'Open'),
            [started_at] DATETIME2(0) NOT NULL,
            [started_by_user_id] BIGINT NOT NULL,
            [closed_at] DATETIME2(0) NULL,
            [closed_by_user_id] BIGINT NULL,
            [notes] NVARCHAR(500) NULL,
            [created_at] DATETIME2(0) NOT NULL CONSTRAINT [DF_hr_asset_verification_created_at] DEFAULT (SYSUTCDATETIME()),
            [created_by_user_id] BIGINT NULL,
            [updated_at] DATETIME2(0) NULL,
            [updated_by_user_id] BIGINT NULL,
            [is_active] BIT NOT NULL CONSTRAINT [DF_hr_asset_verification_is_active] DEFAULT (1),
            [row_version] ROWVERSION NOT NULL,
            CONSTRAINT [FK_hr_asset_verification_branch] FOREIGN KEY ([branch_id]) REFERENCES [core].[branch] ([id]),
            CONSTRAINT [FK_hr_asset_verification_started_by] FOREIGN KEY ([started_by_user_id])
                REFERENCES [core].[app_user] ([id]),
            CONSTRAINT [FK_hr_asset_verification_closed_by] FOREIGN KEY ([closed_by_user_id])
                REFERENCES [core].[app_user] ([id]),
            CONSTRAINT [CK_hr_asset_verification_status] CHECK ([status] IN (N'Open', N'Closed'))
        )
    """)
    # One open round per branch at a time.
    op.execute("""
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'UX_hr_asset_verification_open')
        CREATE UNIQUE INDEX [UX_hr_asset_verification_open] ON [hr].[asset_verification] ([branch_id])
            WHERE [status] = N'Open' AND [is_active] = 1
    """)
    op.execute(f"""
        IF OBJECT_ID(N'[hr].[asset_verification_line]', N'U') IS NULL
        CREATE TABLE [hr].[asset_verification_line] (
            [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_hr_asset_verification_line] PRIMARY KEY,
            [asset_verification_id] BIGINT NOT NULL,
            [asset_id] BIGINT NOT NULL,
            [expected] BIT NOT NULL CONSTRAINT [DF_hr_asset_verification_line_expected] DEFAULT (1),
            [result] NVARCHAR(20) NULL,
            [checked_at] DATETIME2(0) NULL,
            [checked_by_user_id] BIGINT NULL,
            [latitude] DECIMAL(9,6) NULL,
            [longitude] DECIMAL(9,6) NULL,
            [note] NVARCHAR(200) NULL,
            [created_at] DATETIME2(0) NOT NULL
                CONSTRAINT [DF_hr_asset_verification_line_created_at] DEFAULT (SYSUTCDATETIME()),
            [created_by_user_id] BIGINT NULL,
            [updated_at] DATETIME2(0) NULL,
            [updated_by_user_id] BIGINT NULL,
            [row_version] ROWVERSION NOT NULL,
            CONSTRAINT [FK_hr_asset_verification_line_round] FOREIGN KEY ([asset_verification_id])
                REFERENCES [hr].[asset_verification] ([id]),
            CONSTRAINT [FK_hr_asset_verification_line_asset] FOREIGN KEY ([asset_id]) REFERENCES [hr].[asset] ([id]),
            CONSTRAINT [FK_hr_asset_verification_line_checked_by] FOREIGN KEY ([checked_by_user_id])
                REFERENCES [core].[app_user] ([id]),
            CONSTRAINT [UQ_hr_asset_verification_line_asset] UNIQUE ([asset_verification_id], [asset_id]),
            CONSTRAINT [CK_hr_asset_verification_line_result] CHECK ([result] IS NULL OR [result] IN ({_in(RESULTS)}))
        )
    """)
    code, description = PERMISSION
    op.execute(f"""
        IF NOT EXISTS (SELECT 1 FROM [core].[permission] WHERE [code] = N'{code}')
            INSERT INTO [core].[permission] ([code], [module], [description]) VALUES (N'{code}', N'HR', N'{description}');
        INSERT INTO [core].[role_permission] ([role_id], [permission_id])
        SELECT r.[id], p.[id] FROM [core].[role] r
        JOIN [core].[permission] p ON p.[code] = N'{code}'
        WHERE r.[code] IN (N'ADMIN', N'MANAGEMENT')
          AND NOT EXISTS (SELECT 1 FROM [core].[role_permission] rp
                          WHERE rp.[role_id] = r.[id] AND rp.[permission_id] = p.[id]);
    """)  # noqa: S608 (constants above)


def downgrade() -> None:
    code, _ = PERMISSION
    op.execute(f"""
        DELETE rp FROM [core].[role_permission] rp JOIN [core].[permission] p ON p.[id] = rp.[permission_id]
        WHERE p.[code] = N'{code}';
        DELETE FROM [core].[permission] WHERE [code] = N'{code}';
    """)  # noqa: S608 (constants above)
    op.execute(
        "IF OBJECT_ID(N'[hr].[asset_verification_line]', N'U') IS NOT NULL DROP TABLE [hr].[asset_verification_line]"
    )
    op.execute("IF OBJECT_ID(N'[hr].[asset_verification]', N'U') IS NOT NULL DROP TABLE [hr].[asset_verification]")
