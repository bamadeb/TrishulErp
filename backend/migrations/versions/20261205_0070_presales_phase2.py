"""Pre-Sales phase 2: opportunities and the SOP pipeline.

  * Permissions   pre.opportunity.view (own deals), pre.opportunity.view.team (every deal of the branches),
                  pre.opportunity.manage, pre.opportunity.stage.override, pre.sop.manage
  * Numbers       core.number_series OPPORTUNITY per branch: <branch code>/OP/00001
  * Default SOP  seven stages from the first enquiry to the booking advance, each with its tasks. The wording and
                  the days are a STARTING POINT: the company edits them under Pre-sales > Pre-sales lists
                  (a brand can get its own SOP the same way).
  * Constraints   a lost deal has a reason, a won deal has its sales order
  * Indexes       the deal list and board

No new tables and no new columns.

Revision ID: 0070_presales_phase2
Revises: 0069_presales_phase1
Created: 2026-12-05
"""

from alembic import op

revision = "0070_presales_phase2"
down_revision = "0069_presales_phase1"
branch_labels = None
depends_on = None

_PERMISSIONS = (
    (
        "pre.opportunity.view",
        "View the deals the user owns or created",
        ("SALESPERSON", "SALES_MANAGER", "ADMIN", "MANAGEMENT", "BRAND_MANAGER"),
    ),
    (
        "pre.opportunity.view.team",
        "View every deal of the branches the user works in",
        ("SALES_MANAGER", "ADMIN", "MANAGEMENT"),
    ),
    (
        "pre.opportunity.manage",
        "Turn leads into deals, move them through the SOP, put on hold or lose them",
        ("SALESPERSON", "SALES_MANAGER", "ADMIN"),
    ),
    (
        "pre.opportunity.stage.override",
        "Move a deal to the next stage with mandatory tasks still open",
        ("SALES_MANAGER", "ADMIN"),
    ),
    ("pre.sop.manage", "Change the pre-sales SOP stages and tasks", ("SALES_MANAGER", "ADMIN")),
)

# (code, name, expected days, [(task, requires document, mandatory)])
_SOP = (
    (
        "ENQUIRY",
        "Enquiry and requirement",
        2,
        [
            ("Customer requirement captured (application, model, quantity)", False, True),
            ("Customer contact and address details collected", False, True),
            ("Budget and purchase timeline confirmed", False, False),
        ],
    ),
    (
        "SITE",
        "Site visit and needs analysis",
        5,
        [
            ("Site visited and location verified", False, True),
            ("Site photos attached to the deal", True, True),
            ("Application and working conditions assessed", False, False),
        ],
    ),
    (
        "DEMO",
        "Demo and product presentation",
        7,
        [
            ("Brochure and specifications shared", False, True),
            ("Demo or reference visit arranged", False, False),
            ("Customer feedback recorded", False, True),
        ],
    ),
    (
        "QUOTE",
        "Quotation",
        3,
        [
            ("Quotation prepared and approved", False, True),
            ("Quotation sent to the customer", False, True),
            ("Follow-up on the quotation done", False, False),
        ],
    ),
    (
        "NEGOTIATE",
        "Negotiation and decision",
        10,
        [
            ("Price and terms negotiated", False, True),
            ("Competitor offer recorded", False, False),
            ("Customer confirms intent to buy", False, True),
        ],
    ),
    (
        "FINANCE",
        "Finance and documents",
        14,
        [
            ("Customer KYC documents collected", True, True),
            ("Payment mode confirmed (cash or financed)", False, True),
            ("Loan application submitted (if financed)", False, False),
        ],
    ),
    (
        "ADVANCE",
        "Booking advance",
        7,
        [
            ("Booking advance received", False, True),
            ("Advance receipt issued to the customer", False, True),
        ],
    ),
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
        SELECT b.[company_id], b.[id], N'OPPORTUNITY', b.[code] + N'/OP/', 1, 5
        FROM [core].[branch] b
        WHERE NOT EXISTS (SELECT 1 FROM [core].[number_series] s
                          WHERE s.[branch_id] = b.[id] AND s.[document_type] = N'OPPORTUNITY');
    """)

    # The default SOP is seeded only while the company has no SOP at all, so a later run never adds the
    # starter stages back after the company has made its own.
    op.execute("""
        IF OBJECT_ID(N'tempdb..#sop_seeded') IS NOT NULL DROP TABLE #sop_seeded;
        SELECT CAST(CASE WHEN EXISTS (SELECT 1 FROM [pre].[sop_stage]) THEN 1 ELSE 0 END AS BIT) AS [had_sop]
        INTO #sop_seeded;
    """)
    for sequence, (code, name, days, items) in enumerate(_SOP, start=1):
        op.execute(f"""
            IF EXISTS (SELECT 1 FROM #sop_seeded WHERE [had_sop] = 0)
                INSERT INTO [pre].[sop_stage] ([principal_id], [sequence], [code], [name], [expected_days], [is_mandatory])
                VALUES (NULL, {sequence}, N'{code}', N'{name}', {days}, 1);
        """)  # noqa: S608
        for item_no, (text, needs_document, mandatory) in enumerate(items, start=1):
            op.execute(f"""
                IF EXISTS (SELECT 1 FROM #sop_seeded WHERE [had_sop] = 0)
                    INSERT INTO [pre].[sop_checklist_item]
                        ([sop_stage_id], [sequence], [item_text], [requires_attachment], [is_mandatory])
                    SELECT s.[id], {item_no}, N'{text}', {int(needs_document)}, {int(mandatory)}
                    FROM [pre].[sop_stage] s WHERE s.[principal_id] IS NULL AND s.[code] = N'{code}';
            """)  # noqa: S608
    op.execute("DROP TABLE #sop_seeded;")

    op.execute("""
        IF OBJECT_ID(N'[pre].[CK_pre_opportunity_lost_reason]', N'C') IS NULL
            ALTER TABLE [pre].[opportunity] ADD CONSTRAINT [CK_pre_opportunity_lost_reason]
                CHECK ([status] <> N'Lost' OR [lost_reason_lookup_id] IS NOT NULL);
        IF OBJECT_ID(N'[pre].[CK_pre_opportunity_won_order]', N'C') IS NULL
            ALTER TABLE [pre].[opportunity] ADD CONSTRAINT [CK_pre_opportunity_won_order]
                CHECK ([status] <> N'Won' OR [won_sales_order_id] IS NOT NULL);
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_pre_opportunity_status_stage')
            CREATE NONCLUSTERED INDEX [IX_pre_opportunity_status_stage]
                ON [pre].[opportunity] ([status], [current_sop_stage_id], [salesperson_employee_id]);
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_pre_sales_activity_opportunity_open')
            CREATE NONCLUSTERED INDEX [IX_pre_sales_activity_opportunity_open]
                ON [pre].[sales_activity] ([opportunity_id], [ended_at]) WHERE [opportunity_id] IS NOT NULL;
    """)


def downgrade() -> None:
    op.execute("""
        DROP INDEX IF EXISTS [IX_pre_sales_activity_opportunity_open] ON [pre].[sales_activity];
        DROP INDEX IF EXISTS [IX_pre_opportunity_status_stage] ON [pre].[opportunity];
        IF OBJECT_ID(N'[pre].[CK_pre_opportunity_won_order]', N'C') IS NOT NULL
            ALTER TABLE [pre].[opportunity] DROP CONSTRAINT [CK_pre_opportunity_won_order];
        IF OBJECT_ID(N'[pre].[CK_pre_opportunity_lost_reason]', N'C') IS NOT NULL
            ALTER TABLE [pre].[opportunity] DROP CONSTRAINT [CK_pre_opportunity_lost_reason];
        DELETE FROM [core].[number_series] WHERE [document_type] = N'OPPORTUNITY';
        DELETE rp FROM [core].[role_permission] rp JOIN [core].[permission] p ON p.[id] = rp.[permission_id]
            WHERE p.[code] IN (N'pre.opportunity.view', N'pre.opportunity.view.team', N'pre.opportunity.manage',
                               N'pre.opportunity.stage.override', N'pre.sop.manage');
        DELETE FROM [core].[permission] WHERE [code] IN (N'pre.opportunity.view', N'pre.opportunity.view.team',
            N'pre.opportunity.manage', N'pre.opportunity.stage.override', N'pre.sop.manage');
    """)
    # The starter SOP is left in place: deals may already point at it.
