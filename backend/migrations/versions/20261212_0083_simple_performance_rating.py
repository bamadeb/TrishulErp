"""Pre-Sales: the simpler sales performance rating.

Replaces the ten star-scored measures, two sections and overall weights of migration 0075 with eight measures in three
groups worth 100 points (the weight), each earning its points times (actual / target), at most 100%. `section` now holds
the group: ACTIVITY, QUALITY or RESULTS; `floor_value` is no longer used. Ratings are worked out live from the rules and
the records, so no rating is stored or has to be converted.

Revision ID: 0083_simple_perf_rating
Revises: 0075_sales_perf_rules
Created: 2026-12-12
"""

from alembic import op

revision = "0083_simple_perf_rating"
down_revision = "0075_sales_perf_rules"
branch_labels = None
depends_on = None

# (group, code, name, description, unit, points, target)
RULES = (
    ("ACTIVITY", "LEADS_PER_MONTH", "Leads generated", "New leads per salesperson per month.", "count", 15, 10),
    ("ACTIVITY", "FOLLOW_UPS_PER_MONTH", "Follow-ups done",
     "Calls, meetings, emails, visits, demos and other tasks finished per salesperson per month.", "count", 15, 40),
    ("ACTIVITY", "TASK_COMPLETION_PCT", "Tasks completed", "Share of the planned tasks that were finished.", "pct", 10, 90),
    ("QUALITY", "QUALIFICATION_PCT", "Leads qualified", "Share of the leads generated that were qualified or converted.", "pct", 10, 40),
    ("QUALITY", "RATING_AVG", "Rating of leads and deals", "Average star rating of the leads and opportunities.", "stars", 10, 5),
    ("RESULTS", "OPPS_PER_MONTH", "Opportunities created", "New opportunities per salesperson per month.", "count", 10, 5),
    ("RESULTS", "WIN_RATE_PCT", "Deals won", "Won out of the deals closed (counted after 3 closed deals).", "pct", 15, 50),
    ("RESULTS", "VALUE_WIN_PCT", "Value won", "Value won out of the value closed (counted after 3 closed deals).", "pct", 15, 50),
)


def upgrade() -> None:
    op.execute("""
        IF EXISTS (SELECT 1 FROM sys.check_constraints WHERE name = N'CK_pre_performance_rule_section')
            ALTER TABLE [pre].[performance_rule] DROP CONSTRAINT [CK_pre_performance_rule_section];
        DELETE FROM [pre].[performance_rule] WHERE [section] IN (N'LEAD', N'DEAL', N'OVERALL');
        IF NOT EXISTS (SELECT 1 FROM sys.check_constraints WHERE name = N'CK_pre_performance_rule_group')
            ALTER TABLE [pre].[performance_rule] ADD CONSTRAINT [CK_pre_performance_rule_group]
                CHECK ([section] IN (N'ACTIVITY', N'QUALITY', N'RESULTS'));
    """)
    for order, (group, code, name, description, unit, weight, target) in enumerate(RULES, start=1):
        op.execute(f"""
            IF NOT EXISTS (SELECT 1 FROM [pre].[performance_rule] WHERE [section] = N'{group}' AND [code] = N'{code}')
                INSERT INTO [pre].[performance_rule]
                    ([section], [code], [name], [description], [unit], [weight], [floor_value], [target_value], [sort_order])
                VALUES (N'{group}', N'{code}', N'{name}', N'{description}', N'{unit}', {weight}, NULL, {target}, {order});
        """)  # noqa: S608


def downgrade() -> None:
    # The old rules were replaced, not kept: restore them with migration 0075's seed after dropping these rows.
    op.execute("""
        DELETE FROM [pre].[performance_rule] WHERE [section] IN (N'ACTIVITY', N'QUALITY', N'RESULTS');
        IF EXISTS (SELECT 1 FROM sys.check_constraints WHERE name = N'CK_pre_performance_rule_group')
            ALTER TABLE [pre].[performance_rule] DROP CONSTRAINT [CK_pre_performance_rule_group];
        IF NOT EXISTS (SELECT 1 FROM sys.check_constraints WHERE name = N'CK_pre_performance_rule_section')
            ALTER TABLE [pre].[performance_rule] ADD CONSTRAINT [CK_pre_performance_rule_section]
                CHECK ([section] IN (N'LEAD', N'DEAL', N'OVERALL'));
    """)
