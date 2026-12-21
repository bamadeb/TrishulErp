"""Service: customer sites and where each machine works.

  * core.customer_site.site_type          Office / Site / Project. Sales' existing branches (billing and
                                          delivery addresses) become Office; service adds operating sites.
  * core.customer_site.location_set_*     who saved the site's GPS location, when, and how accurate it was
                                          (an engineer standing at the site, or the office).
  * core.machine_site_history             each move of a machine from one site to another, so the machine's
                                          past locations are kept when core.machine_unit.customer_site_id changes.

Re-runnable.

Revision ID: 0090_customer_sites
Revises: 0089_lead_customer
Created: 2026-12-21
"""

from alembic import op

revision = "0090_customer_sites"
down_revision = "0089_lead_customer"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        IF COL_LENGTH(N'core.customer_site', N'site_type') IS NULL
        ALTER TABLE [core].[customer_site] ADD [site_type] NVARCHAR(20) NOT NULL
            CONSTRAINT [DF_core_customer_site_site_type] DEFAULT (N'Office')
            CONSTRAINT [CK_core_customer_site_site_type] CHECK ([site_type] IN (N'Office', N'Site', N'Project'))
    """)
    op.execute("""
        IF COL_LENGTH(N'core.customer_site', N'location_set_at') IS NULL
        ALTER TABLE [core].[customer_site] ADD
            [location_set_at] DATETIME2(0) NULL,
            [location_set_by_user_id] BIGINT NULL,
            [location_accuracy_m] DECIMAL(7, 1) NULL
    """)
    op.execute("""
        IF OBJECT_ID(N'[core].[machine_site_history]', N'U') IS NULL
        CREATE TABLE [core].[machine_site_history] (
            [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_core_machine_site_history] PRIMARY KEY,
            [machine_unit_id] BIGINT NOT NULL,
            [customer_site_id] BIGINT NULL,
            [from_at] DATETIME2(0) NOT NULL,
            [to_at] DATETIME2(0) NULL,
            [source] NVARCHAR(20) NOT NULL,
            [reason] NVARCHAR(200) NULL,
            [service_call_id] BIGINT NULL,
            [created_at] DATETIME2(0) NOT NULL
                CONSTRAINT [DF_core_machine_site_history_created_at] DEFAULT (SYSUTCDATETIME()),
            [created_by_user_id] BIGINT NULL,
            [updated_at] DATETIME2(0) NULL,
            [updated_by_user_id] BIGINT NULL,
            CONSTRAINT [CK_core_machine_site_history_source] CHECK ([source] IN (N'Office', N'Engineer')),
            CONSTRAINT [FK_core_machine_site_history_machine_unit_id]
                FOREIGN KEY ([machine_unit_id]) REFERENCES [core].[machine_unit] ([id]),
            CONSTRAINT [FK_core_machine_site_history_customer_site_id]
                FOREIGN KEY ([customer_site_id]) REFERENCES [core].[customer_site] ([id]),
            CONSTRAINT [FK_core_machine_site_history_service_call_id]
                FOREIGN KEY ([service_call_id]) REFERENCES [svc].[service_call] ([id])
        )
    """)
    op.execute("""
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_core_machine_site_history_machine')
        CREATE INDEX [IX_core_machine_site_history_machine]
            ON [core].[machine_site_history] ([machine_unit_id], [from_at])
    """)
    op.execute("""
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_core_machine_unit_customer_site')
        CREATE INDEX [IX_core_machine_unit_customer_site]
            ON [core].[machine_unit] ([customer_site_id]) WHERE [customer_site_id] IS NOT NULL
    """)


def downgrade() -> None:
    op.execute("""
        IF EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_core_machine_unit_customer_site')
            DROP INDEX [IX_core_machine_unit_customer_site] ON [core].[machine_unit]
    """)
    op.execute(
        "IF OBJECT_ID(N'[core].[machine_site_history]', N'U') IS NOT NULL DROP TABLE [core].[machine_site_history]"
    )
    op.execute("""
        IF COL_LENGTH(N'core.customer_site', N'location_set_at') IS NOT NULL
        ALTER TABLE [core].[customer_site] DROP COLUMN [location_set_at], [location_set_by_user_id], [location_accuracy_m]
    """)
    op.execute("""
        IF COL_LENGTH(N'core.customer_site', N'site_type') IS NOT NULL
        BEGIN
            ALTER TABLE [core].[customer_site] DROP CONSTRAINT [CK_core_customer_site_site_type];
            ALTER TABLE [core].[customer_site] DROP CONSTRAINT [DF_core_customer_site_site_type];
            ALTER TABLE [core].[customer_site] DROP COLUMN [site_type];
        END
    """)
