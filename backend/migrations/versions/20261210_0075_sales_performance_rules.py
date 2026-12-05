"""Pre-Sales: configurable business rules behind the sales performance ratings.

  * pre.performance_rule   one row per measure of the lead-generation / deal-conversion sections, and one per section for
                           the overall rating. A measure scores 1 (at `floor_value` or worse) to 5 (at `target_value` or
                           better), in a straight line between; `weight` is how much it counts in its section.

Seeded with sensible defaults; edited by whoever holds pre.rating.manage (no new permission).

Revision ID: 0075_sales_perf_rules
Revises: 0074_presales_workflow
Created: 2026-12-10
"""

from alembic import op

revision = "0075_sales_perf_rules"
down_revision = "0074_presales_workflow"
branch_labels = None
depends_on = None

# (section, code, name, description, unit, weight, floor, target)
RULES = (
    ("LEAD", "LEADS_PER_MONTH", "Leads generated", "New leads per salesperson per month.", "count", 25, 0, 10),
    ("LEAD", "FOLLOW_UPS_PER_MONTH", "Follow-up activities",
     "Calls, meetings, emails, visits, demos and other tasks per salesperson per month.", "count", 25, 0, 40),
    ("LEAD", "TASK_COMPLETION_PCT", "Tasks completed", "Share of planned follow-up tasks that were finished.", "pct", 15, 30, 90),
    ("LEAD", "LEAD_QUALITY", "Lead quality", "Average star rating of the leads generated.", "stars", 20, 1, 4),
    ("LEAD", "QUALIFICATION_PCT", "Leads qualified", "Share of the leads generated that were qualified or converted.", "pct", 15, 5, 40),
    ("DEAL", "OPPS_PER_MONTH", "Opportunities created", "New opportunities per salesperson per month.", "count", 15, 0, 5),
    ("DEAL", "PROGRESSION_PCT", "Deal progression", "Share of the deals that moved on, got a quotation or were won.", "pct", 20, 10, 70),
    ("DEAL", "WIN_RATE_PCT", "Deals won", "Won out of the deals closed (won and lost).", "pct", 30, 10, 50),
    ("DEAL", "VALUE_WIN_PCT", "Value won", "Value of the deals won out of the value closed (won and lost).", "pct", 20, 10, 50),
    ("DEAL", "DEAL_QUALITY", "Deal quality", "Average star rating of the opportunities.", "stars", 15, 1, 4),
    ("OVERALL", "LEAD", "Lead generation and follow-up", "How much this section counts in the overall rating.", "weight", 40, None, None),
    ("OVERALL", "DEAL", "Opportunity and deal conversion", "How much this section counts in the overall rating.", "weight", 60, None, None),
)


def upgrade() -> None:
    op.execute("""
        IF OBJECT_ID(N'[pre].[performance_rule]', N'U') IS NULL
        BEGIN
            CREATE TABLE [pre].[performance_rule] (
                [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_pre_performance_rule] PRIMARY KEY,
                [section] NVARCHAR(10) NOT NULL,
                [code] NVARCHAR(30) NOT NULL,
                [name] NVARCHAR(80) NOT NULL,
                [description] NVARCHAR(300) NULL,
                [unit] NVARCHAR(10) NOT NULL,
                [weight] DECIMAL(5,2) NOT NULL,
                [floor_value] DECIMAL(12,2) NULL,
                [target_value] DECIMAL(12,2) NULL,
                [sort_order] INT NOT NULL CONSTRAINT [DF_pre_performance_rule_sort_order] DEFAULT (0),
                [created_at] DATETIME2(0) NOT NULL CONSTRAINT [DF_pre_performance_rule_created_at] DEFAULT (SYSUTCDATETIME()),
                [created_by_user_id] BIGINT NULL,
                [updated_at] DATETIME2(0) NULL,
                [updated_by_user_id] BIGINT NULL,
                [is_active] BIT NOT NULL CONSTRAINT [DF_pre_performance_rule_is_active] DEFAULT (1),
                [row_version] ROWVERSION NOT NULL,
                CONSTRAINT [CK_pre_performance_rule_section] CHECK ([section] IN (N'LEAD', N'DEAL', N'OVERALL')),
                CONSTRAINT [CK_pre_performance_rule_weight] CHECK ([weight] >= 0 AND [weight] <= 100),
                CONSTRAINT [CK_pre_performance_rule_range] CHECK ([floor_value] IS NULL OR [target_value] IS NULL OR [target_value] > [floor_value])
            );
            CREATE UNIQUE INDEX [UX_pre_performance_rule_k1] ON [pre].[performance_rule] ([section], [code]);
        END
    """)
    for order, (section, code, name, description, unit, weight, floor, target) in enumerate(RULES, start=1):
        floor_sql = "NULL" if floor is None else str(floor)
        target_sql = "NULL" if target is None else str(target)
        op.execute(f"""
            IF NOT EXISTS (SELECT 1 FROM [pre].[performance_rule] WHERE [section] = N'{section}' AND [code] = N'{code}')
                INSERT INTO [pre].[performance_rule]
                    ([section], [code], [name], [description], [unit], [weight], [floor_value], [target_value], [sort_order])
                VALUES (N'{section}', N'{code}', N'{name}', N'{description}', N'{unit}', {weight}, {floor_sql}, {target_sql}, {order});
        """)  # noqa: S608


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS [pre].[performance_rule];")
