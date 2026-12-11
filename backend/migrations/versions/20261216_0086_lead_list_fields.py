"""Pre-Sales: the fields of the client's lead list (Lead FY26-27) and dated feedback on a lead.

  * pre.lead_source   + source types Indiamart, Tele calling, Expo, Demo; starter sources Indiamart, Tele Calling,
                      THCM (type TATA HITACHI), Expo, Demo
  * pre.lead          + lead_date (the day the enquiry came in; existing leads take their created date),
                      location_text (town or area as the client writes it), requirement_note (the tele-calling
                      remark, "Requirement of BHL in Dushera"), expected_purchase_note ("OCT/NOV", "after Durga Puja")
  * pre.lead_feedback the salesperson's dated remarks on a lead, one row each, in the order they were made

Re-runnable. Billed stays the Converted status; nothing about statuses changes.

Revision ID: 0086_lead_list_fields
Revises: 0085_regions_coastal_west
Created: 2026-12-16
"""

from alembic import op

revision = "0086_lead_list_fields"
down_revision = "0085_regions_coastal_west"
branch_labels = None
depends_on = None

_OLD_TYPES = (
    "Referral",
    "Walk in",
    "Campaign",
    "Service engineer",
    "TATA HITACHI",
    "Website",
    "Old customer",
    "Other",
)
_NEW_TYPES = ("Indiamart", "Tele calling", "Expo", "Demo")
_SOURCES = (
    ("INDIAMART", "Indiamart", "Indiamart"),
    ("TELE_CALLING", "Tele calling", "Tele calling"),
    ("THCM", "THCM", "TATA HITACHI"),
    ("EXPO", "Expo", "Expo"),
    ("DEMO", "Demo", "Demo"),
)


def _in(values: tuple[str, ...]) -> str:
    return ", ".join("N'" + v + "'" for v in values)


def upgrade() -> None:
    op.execute("""
        IF OBJECT_ID(N'[pre].[CK_pre_lead_source_source_type]', N'C') IS NOT NULL
            ALTER TABLE [pre].[lead_source] DROP CONSTRAINT [CK_pre_lead_source_source_type];
    """)
    op.execute(f"""
        ALTER TABLE [pre].[lead_source] ADD CONSTRAINT [CK_pre_lead_source_source_type]
            CHECK ([source_type] IN ({_in(_OLD_TYPES + _NEW_TYPES)}));
    """)
    for code, name, source_type in _SOURCES:
        op.execute(f"""
            IF NOT EXISTS (SELECT 1 FROM [pre].[lead_source] WHERE [code] = N'{code}')
                INSERT INTO [pre].[lead_source] ([code], [name], [source_type])
                VALUES (N'{code}', N'{name}', N'{source_type}');
        """)  # noqa: S608

    for column, ddl in (
        ("lead_date", "DATE NULL"),
        ("location_text", "NVARCHAR(200) NULL"),
        ("requirement_note", "NVARCHAR(300) NULL"),
        ("expected_purchase_note", "NVARCHAR(60) NULL"),
    ):
        op.execute(f"""
            IF COL_LENGTH(N'pre.lead', N'{column}') IS NULL
            ALTER TABLE [pre].[lead] ADD [{column}] {ddl}
        """)
    op.execute("UPDATE [pre].[lead] SET [lead_date] = CAST([created_at] AS DATE) WHERE [lead_date] IS NULL")

    op.execute("""
        IF OBJECT_ID(N'[pre].[lead_feedback]', N'U') IS NULL
        CREATE TABLE [pre].[lead_feedback] (
            [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_pre_lead_feedback] PRIMARY KEY,
            [lead_id] BIGINT NOT NULL CONSTRAINT [FK_pre_lead_feedback_lead] FOREIGN KEY REFERENCES [pre].[lead]([id]),
            [sequence_no] SMALLINT NOT NULL,
            [feedback_date] DATE NOT NULL,
            [feedback_text] NVARCHAR(500) NOT NULL,
            [created_at] DATETIME2(0) NOT NULL CONSTRAINT [DF_pre_lead_feedback_created_at] DEFAULT (SYSUTCDATETIME()),
            [created_by_user_id] BIGINT NULL,
            [updated_at] DATETIME2(0) NULL,
            [updated_by_user_id] BIGINT NULL,
            [is_active] BIT NOT NULL CONSTRAINT [DF_pre_lead_feedback_is_active] DEFAULT (1),
            [row_version] ROWVERSION NOT NULL
        )
    """)
    op.execute("""
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_pre_lead_feedback_lead')
        CREATE INDEX [IX_pre_lead_feedback_lead] ON [pre].[lead_feedback] ([lead_id], [feedback_date])
    """)
    op.execute("""
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_pre_lead_lead_date')
        CREATE INDEX [IX_pre_lead_lead_date] ON [pre].[lead] ([lead_date])
    """)


def downgrade() -> None:
    op.execute("IF OBJECT_ID(N'[pre].[lead_feedback]', N'U') IS NOT NULL DROP TABLE [pre].[lead_feedback]")
    op.execute("""
        IF EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_pre_lead_lead_date')
            DROP INDEX [IX_pre_lead_lead_date] ON [pre].[lead]
    """)
    for column in ("expected_purchase_note", "requirement_note", "location_text", "lead_date"):
        op.execute(f"""
            IF COL_LENGTH(N'pre.lead', N'{column}') IS NOT NULL ALTER TABLE [pre].[lead] DROP COLUMN [{column}]
        """)
    # Sources are kept: leads may point at them.
