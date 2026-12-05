"""Pre-Sales phase 1: permissions, document numbers, lead sources and the constraints leads and activities need.

  * Permissions   pre.lead.view (own leads), pre.lead.view.team (every lead of the branches), pre.lead.manage,
                  pre.lead.assign, pre.activity.manage, pre.activity.view.team, pre.checkin.manage,
                  pre.master.manage -- given to the sales roles (pre.activity.view.assigned already exists)
  * Numbers       core.number_series LEAD per branch: <branch code>/LD/00001
  * Lead sources  one starter source per allowed source type (pre.lead_source was empty)
  * Constraints   a lost lead has a reason, a converted lead has its customer
  * Indexes       the lead and activity list screens

No new tables and no new columns: the pre schema already holds everything phase 1 needs.

Revision ID: 0069_presales_phase1
Revises: 0068_payslip_approval
Created: 2026-12-04
"""

from alembic import op

revision = "0069_presales_phase1"
down_revision = "0068_payslip_approval"
branch_labels = None
depends_on = None

_PERMISSIONS = (
    (
        "pre.lead.view",
        "View the leads assigned to or created by the user",
        ("SALESPERSON", "SALES_MANAGER", "ADMIN", "MANAGEMENT", "BRAND_MANAGER"),
    ),
    ("pre.lead.view.team", "View every lead of the branches the user works in", ("SALES_MANAGER", "ADMIN", "MANAGEMENT")),
    (
        "pre.lead.manage",
        "Capture and update leads, record contact, qualify or lose them",
        ("SALESPERSON", "SALES_MANAGER", "ADMIN"),
    ),
    ("pre.lead.assign", "Assign or reassign leads to salespeople", ("SALES_MANAGER", "ADMIN")),
    ("pre.activity.manage", "Plan and record own sales activities", ("SALESPERSON", "SALES_MANAGER", "ADMIN")),
    ("pre.activity.view.team", "View the sales activities of the team", ("SALES_MANAGER", "ADMIN", "MANAGEMENT")),
    ("pre.checkin.manage", "Check in and out of customer visits (location verified)", ("SALESPERSON", "SALES_MANAGER")),
    ("pre.master.manage", "Manage lead sources, campaigns and competitors", ("SALES_MANAGER", "ADMIN")),
)

_SOURCES = (
    ("REFERRAL", "Referral", "Referral"),
    ("WALKIN", "Walk-in", "Walk in"),
    ("CAMPAIGN", "Campaign", "Campaign"),
    ("SERVICE_ENG", "Service engineer", "Service engineer"),
    ("TATA_HITACHI", "TATA Hitachi", "TATA HITACHI"),
    ("WEBSITE", "Website", "Website"),
    ("OLD_CUSTOMER", "Old customer", "Old customer"),
    ("OTHER", "Other", "Other"),
)


def upgrade() -> None:
    for code, description, roles in _PERMISSIONS:
        role_list = ", ".join(f"N'{r}'" for r in roles)
        op.execute(f"""
            IF NOT EXISTS (SELECT 1 FROM [core].[permission] WHERE [code] = N'{code}')
                INSERT INTO [core].[permission] ([code], [module], [description])
                VALUES (N'{code}', N'Presales', N'{description}');
            INSERT INTO [core].[role_permission] ([role_id], [permission_id])
            SELECT r.[id], p.[id] FROM [core].[role] r
            JOIN [core].[permission] p ON p.[code] = N'{code}'
            WHERE r.[code] IN ({role_list})
              AND NOT EXISTS (SELECT 1 FROM [core].[role_permission] rp
                              WHERE rp.[role_id] = r.[id] AND rp.[permission_id] = p.[id]);
        """)  # noqa: S608

    op.execute("""
        INSERT INTO [core].[number_series] ([company_id], [branch_id], [document_type], [prefix], [next_number], [padding])
        SELECT b.[company_id], b.[id], N'LEAD', b.[code] + N'/LD/', 1, 5
        FROM [core].[branch] b
        WHERE NOT EXISTS (SELECT 1 FROM [core].[number_series] s
                          WHERE s.[branch_id] = b.[id] AND s.[document_type] = N'LEAD');
    """)

    for code, name, source_type in _SOURCES:
        op.execute(f"""
            IF NOT EXISTS (SELECT 1 FROM [pre].[lead_source] WHERE [code] = N'{code}')
                INSERT INTO [pre].[lead_source] ([code], [name], [source_type])
                VALUES (N'{code}', N'{name}', N'{source_type}');
        """)  # noqa: S608

    op.execute("""
        IF OBJECT_ID(N'[pre].[CK_pre_lead_lost_reason]', N'C') IS NULL
            ALTER TABLE [pre].[lead] ADD CONSTRAINT [CK_pre_lead_lost_reason]
                CHECK ([status] <> N'Lost' OR [lost_reason_lookup_id] IS NOT NULL);
        IF OBJECT_ID(N'[pre].[CK_pre_lead_converted_customer]', N'C') IS NULL
            ALTER TABLE [pre].[lead] ADD CONSTRAINT [CK_pre_lead_converted_customer]
                CHECK ([status] <> N'Converted' OR [converted_customer_id] IS NOT NULL);
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_pre_lead_status_assignee')
            CREATE NONCLUSTERED INDEX [IX_pre_lead_status_assignee] ON [pre].[lead] ([status], [assigned_to_employee_id]);
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_pre_lead_phone')
            CREATE NONCLUSTERED INDEX [IX_pre_lead_phone] ON [pre].[lead] ([phone]);
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_pre_sales_activity_employee_planned')
            CREATE NONCLUSTERED INDEX [IX_pre_sales_activity_employee_planned] ON [pre].[sales_activity] ([employee_id], [planned_at]);
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_pre_sales_activity_follow_up')
            CREATE NONCLUSTERED INDEX [IX_pre_sales_activity_follow_up] ON [pre].[sales_activity] ([next_follow_up_at])
                WHERE [next_follow_up_at] IS NOT NULL;
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_pre_location_check_employee_captured')
            CREATE NONCLUSTERED INDEX [IX_pre_location_check_employee_captured] ON [pre].[location_check] ([employee_id], [captured_at]);
    """)


def downgrade() -> None:
    op.execute("""
        DROP INDEX IF EXISTS [IX_pre_location_check_employee_captured] ON [pre].[location_check];
        DROP INDEX IF EXISTS [IX_pre_sales_activity_follow_up] ON [pre].[sales_activity];
        DROP INDEX IF EXISTS [IX_pre_sales_activity_employee_planned] ON [pre].[sales_activity];
        DROP INDEX IF EXISTS [IX_pre_lead_phone] ON [pre].[lead];
        DROP INDEX IF EXISTS [IX_pre_lead_status_assignee] ON [pre].[lead];
        IF OBJECT_ID(N'[pre].[CK_pre_lead_converted_customer]', N'C') IS NOT NULL
            ALTER TABLE [pre].[lead] DROP CONSTRAINT [CK_pre_lead_converted_customer];
        IF OBJECT_ID(N'[pre].[CK_pre_lead_lost_reason]', N'C') IS NOT NULL
            ALTER TABLE [pre].[lead] DROP CONSTRAINT [CK_pre_lead_lost_reason];
        DELETE FROM [pre].[lead_source] WHERE [code] IN
            (N'REFERRAL', N'WALKIN', N'CAMPAIGN', N'SERVICE_ENG', N'TATA_HITACHI', N'WEBSITE', N'OLD_CUSTOMER', N'OTHER')
            AND NOT EXISTS (SELECT 1 FROM [pre].[lead] l WHERE l.[lead_source_id] = [pre].[lead_source].[id]);
        DELETE FROM [core].[number_series] WHERE [document_type] = N'LEAD';
        DELETE rp FROM [core].[role_permission] rp JOIN [core].[permission] p ON p.[id] = rp.[permission_id]
            WHERE p.[code] IN (N'pre.lead.view', N'pre.lead.view.team', N'pre.lead.manage', N'pre.lead.assign',
                               N'pre.activity.manage', N'pre.activity.view.team', N'pre.checkin.manage', N'pre.master.manage');
        DELETE FROM [core].[permission] WHERE [code] IN (N'pre.lead.view', N'pre.lead.view.team', N'pre.lead.manage',
            N'pre.lead.assign', N'pre.activity.manage', N'pre.activity.view.team', N'pre.checkin.manage', N'pre.master.manage');
    """)
