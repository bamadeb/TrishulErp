"""Pre-Sales phase 8: tasks, ratings and performance.

  * pre.task_category / pre.task_type   what a salesperson's tasks are: lead generation and opportunity development, with
                                        editable task types (seeded from the business's own lists)
  * pre.sales_activity                  + task_type_id, priority, title; activity_type also allows 'Task' (work with no
                                        call, visit or message, e.g. market research); status is derived, not stored
  * pre.rating_criterion                configurable criteria and weights for Lead, Opportunity and Activity ratings
  * pre.rating_assessment               a person's answer (1-5) for a criterion of one lead or deal
  * pre.entity_rating                   the current rating of a lead or deal: calculated stars, an optional manual override
                                        with its reason, and the stars in force
  * pre.rating_history                  every change of a rating: calculated or manual, who, when, why
  * pre.performance_rating              a salesperson's monthly activity-performance rating (separate from lead and deal
                                        quality)
  * Permissions                         pre.rating.manage (criteria and weights, manual override), pre.performance.view

Revision ID: 0073_presales_performance
Revises: 0072_presales_phase6
Created: 2026-12-08
"""

from alembic import op

revision = "0073_presales_performance"
down_revision = "0072_presales_phase6"
branch_labels = None
depends_on = None

_STD = """
    [created_at] DATETIME2(0) NOT NULL CONSTRAINT [DF_pre_{t}_created_at] DEFAULT (SYSUTCDATETIME()),
    [created_by_user_id] BIGINT NULL,
    [updated_at] DATETIME2(0) NULL,
    [updated_by_user_id] BIGINT NULL,
    [is_active] BIT NOT NULL CONSTRAINT [DF_pre_{t}_is_active] DEFAULT (1),
    [row_version] ROWVERSION NOT NULL"""

_CATEGORIES = (
    ("LEAD_GEN", "Lead generation", 1),
    ("OPP_DEV", "Opportunity development", 2),
)

# (category, code, name, counts as contact with the customer)
_TASK_TYPES = (
    ("LEAD_GEN", "IDENTIFY_PROSPECTS", "Identify potential customers", False),
    ("LEAD_GEN", "MARKET_RESEARCH", "Conduct market research", False),
    ("LEAD_GEN", "CUSTOMER_CALL", "Make customer calls", True),
    ("LEAD_GEN", "SCHEDULE_MEETING", "Schedule customer meetings", True),
    ("LEAD_GEN", "PRODUCT_PRESENTATION", "Conduct product presentations", True),
    ("LEAD_GEN", "COLLECT_REQUIREMENTS", "Collect customer requirements", True),
    ("LEAD_GEN", "LEAD_FOLLOW_UP", "Follow up with potential customers", True),
    ("OPP_DEV", "QUALIFY_LEAD", "Qualify generated leads", False),
    ("OPP_DEV", "UNDERSTAND_REQUIREMENTS", "Understand customer requirements", True),
    ("OPP_DEV", "IDENTIFY_PRODUCTS", "Identify potential products or services", False),
    ("OPP_DEV", "CHECK_AVAILABILITY", "Check product availability with Inventory", False),
    ("OPP_DEV", "PREPARE_QUOTATION", "Prepare and submit quotations", False),
    ("OPP_DEV", "NEGOTIATE_PRICE", "Conduct price negotiations", True),
    ("OPP_DEV", "QUOTATION_FOLLOW_UP", "Follow up on quotations", True),
    ("OPP_DEV", "CONVERT_TO_ORDER", "Convert qualified opportunities into sales orders", False),
)

# (subject, code, name, description, weight)
_CRITERIA = (
    ("Lead", "INTEREST", "Customer interest", "How keen the customer is: from the outcome of the last contact.", 12.5),
    (
        "Lead",
        "CLARITY",
        "Requirement clarity",
        "How well the need is known: brand, model, quantity and application.",
        12.5,
    ),
    ("Lead", "VALUE", "Estimated business value", "How big the enquiry is (units wanted).", 12.5),
    ("Lead", "TIMELINE", "Purchase timeline", "How soon the customer expects to buy.", 12.5),
    ("Lead", "BUDGET", "Budget availability", "Whether the customer has the money (assess by hand).", 12.5),
    (
        "Lead",
        "DECISION_MAKER",
        "Decision-maker involvement",
        "Whether the decision-maker is engaged (assess by hand).",
        12.5,
    ),
    ("Lead", "FOLLOW_UP", "Follow-up progress", "How regularly the lead is being followed up.", 12.5),
    ("Lead", "PROBABILITY", "Probability of conversion", "How far the lead has progressed.", 12.5),
    (
        "Opportunity",
        "INTEREST",
        "Customer interest",
        "How keen the customer is: from the outcome of the last contact.",
        12.5,
    ),
    ("Opportunity", "CLARITY", "Requirement clarity", "Machine, quantity, contact and payment mode known.", 12.5),
    ("Opportunity", "VALUE", "Estimated business value", "The value of the deal against the usual size of deals.", 12.5),
    ("Opportunity", "TIMELINE", "Purchase timeline", "How soon the deal is expected to close.", 12.5),
    ("Opportunity", "BUDGET", "Budget availability", "Advance received or loan sanctioned, else assess by hand.", 12.5),
    ("Opportunity", "DECISION_MAKER", "Decision-maker involvement", "Assess by hand.", 12.5),
    ("Opportunity", "FOLLOW_UP", "Follow-up progress", "SOP progress and how recent the last activity is.", 12.5),
    (
        "Opportunity",
        "PROBABILITY",
        "Probability of conversion",
        "The chance of winning entered on the deal, else the stage.",
        12.5,
    ),
    ("Activity", "COMPLETION", "Tasks completed", "Share of the tasks due in the month that were finished.", 30),
    ("Activity", "ON_TIME", "Done on time", "Share of finished tasks done on or before their planned time.", 20),
    ("Activity", "VERIFIED", "Visits verified", "Share of visits checked in at the customer with a real location.", 20),
    ("Activity", "FOLLOW_UP_DISCIPLINE", "Follow-ups kept", "Share of follow-ups not left overdue.", 20),
    ("Activity", "OUTCOMES", "Outcomes recorded", "Share of finished tasks with an outcome recorded.", 10),
)

_PERMISSIONS = (
    (
        "pre.rating.manage",
        "Set the rating criteria and weights; override a lead or deal rating with a reason",
        ("SALES_MANAGER", "ADMIN"),
    ),
    (
        "pre.performance.view",
        "See the salesperson performance dashboard of the team",
        ("SALES_MANAGER", "ADMIN", "MANAGEMENT"),
    ),
)


def _std(table: str) -> str:
    return _STD.format(t=table)


def upgrade() -> None:
    op.execute(f"""
        IF OBJECT_ID(N'[pre].[task_category]', N'U') IS NULL
        BEGIN
            CREATE TABLE [pre].[task_category] (
                [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_pre_task_category] PRIMARY KEY,
                [code] NVARCHAR(20) NOT NULL,
                [name] NVARCHAR(80) NOT NULL,
                [sort_order] INT NOT NULL CONSTRAINT [DF_pre_task_category_sort_order] DEFAULT (0),
                {_std("task_category")}
            );
            CREATE UNIQUE INDEX [UX_pre_task_category_code] ON [pre].[task_category] ([code]);
        END
    """)
    op.execute(f"""
        IF OBJECT_ID(N'[pre].[task_type]', N'U') IS NULL
        BEGIN
            CREATE TABLE [pre].[task_type] (
                [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_pre_task_type] PRIMARY KEY,
                [task_category_id] BIGINT NOT NULL,
                [code] NVARCHAR(30) NOT NULL,
                [name] NVARCHAR(120) NOT NULL,
                [is_customer_contact] BIT NOT NULL CONSTRAINT [DF_pre_task_type_contact] DEFAULT (0),
                [sort_order] INT NOT NULL CONSTRAINT [DF_pre_task_type_sort_order] DEFAULT (0),
                {_std("task_type")},
                CONSTRAINT [FK_pre_task_type_category] FOREIGN KEY ([task_category_id]) REFERENCES [pre].[task_category] ([id])
            );
            CREATE UNIQUE INDEX [UX_pre_task_type_code] ON [pre].[task_type] ([code]);
            CREATE INDEX [IX_pre_task_type_category] ON [pre].[task_type] ([task_category_id]);
        END
    """)
    op.execute(f"""
        IF OBJECT_ID(N'[pre].[rating_criterion]', N'U') IS NULL
        BEGIN
            CREATE TABLE [pre].[rating_criterion] (
                [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_pre_rating_criterion] PRIMARY KEY,
                [subject] NVARCHAR(20) NOT NULL,
                [code] NVARCHAR(30) NOT NULL,
                [name] NVARCHAR(80) NOT NULL,
                [description] NVARCHAR(300) NULL,
                [weight] DECIMAL(5,2) NOT NULL,
                [sort_order] INT NOT NULL CONSTRAINT [DF_pre_rating_criterion_sort_order] DEFAULT (0),
                {_std("rating_criterion")},
                CONSTRAINT [CK_pre_rating_criterion_subject] CHECK ([subject] IN (N'Lead', N'Opportunity', N'Activity')),
                CONSTRAINT [CK_pre_rating_criterion_weight] CHECK ([weight] >= 0 AND [weight] <= 100)
            );
            CREATE UNIQUE INDEX [UX_pre_rating_criterion_k1] ON [pre].[rating_criterion] ([subject], [code]);
        END
    """)
    op.execute("""
        IF OBJECT_ID(N'[pre].[rating_assessment]', N'U') IS NULL
        BEGIN
            CREATE TABLE [pre].[rating_assessment] (
                [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_pre_rating_assessment] PRIMARY KEY,
                [subject] NVARCHAR(20) NOT NULL,
                [entity_id] BIGINT NOT NULL,
                [rating_criterion_id] BIGINT NOT NULL,
                [score] TINYINT NOT NULL,
                [remarks] NVARCHAR(300) NULL,
                [assessed_by_user_id] BIGINT NULL,
                [assessed_at] DATETIME2(0) NOT NULL CONSTRAINT [DF_pre_rating_assessment_at] DEFAULT (SYSUTCDATETIME()),
                CONSTRAINT [CK_pre_rating_assessment_subject] CHECK ([subject] IN (N'Lead', N'Opportunity')),
                CONSTRAINT [CK_pre_rating_assessment_score] CHECK ([score] BETWEEN 1 AND 5),
                CONSTRAINT [FK_pre_rating_assessment_criterion]
                    FOREIGN KEY ([rating_criterion_id]) REFERENCES [pre].[rating_criterion] ([id])
            );
            CREATE UNIQUE INDEX [UX_pre_rating_assessment_k1]
                ON [pre].[rating_assessment] ([subject], [entity_id], [rating_criterion_id]);
        END
    """)
    op.execute("""
        IF OBJECT_ID(N'[pre].[entity_rating]', N'U') IS NULL
        BEGIN
            CREATE TABLE [pre].[entity_rating] (
                [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_pre_entity_rating] PRIMARY KEY,
                [subject] NVARCHAR(20) NOT NULL,
                [entity_id] BIGINT NOT NULL,
                [employee_id] BIGINT NULL,
                [calculated_score] DECIMAL(4,2) NULL,
                [calculated_stars] TINYINT NULL,
                [criteria_used] SMALLINT NOT NULL CONSTRAINT [DF_pre_entity_rating_used] DEFAULT (0),
                [criteria_total] SMALLINT NOT NULL CONSTRAINT [DF_pre_entity_rating_total] DEFAULT (0),
                [manual_stars] TINYINT NULL,
                [manual_reason] NVARCHAR(300) NULL,
                [manual_by_user_id] BIGINT NULL,
                [manual_at] DATETIME2(0) NULL,
                [stars] TINYINT NULL,
                [calculated_at] DATETIME2(0) NOT NULL CONSTRAINT [DF_pre_entity_rating_at] DEFAULT (SYSUTCDATETIME()),
                [row_version] ROWVERSION NOT NULL,
                CONSTRAINT [CK_pre_entity_rating_subject] CHECK ([subject] IN (N'Lead', N'Opportunity')),
                CONSTRAINT [CK_pre_entity_rating_stars] CHECK (
                    ([stars] IS NULL OR [stars] BETWEEN 1 AND 5)
                    AND ([calculated_stars] IS NULL OR [calculated_stars] BETWEEN 1 AND 5)
                    AND ([manual_stars] IS NULL OR [manual_stars] BETWEEN 1 AND 5)),
                CONSTRAINT [CK_pre_entity_rating_manual] CHECK ([manual_stars] IS NULL OR [manual_reason] IS NOT NULL)
            );
            CREATE UNIQUE INDEX [UX_pre_entity_rating_k1] ON [pre].[entity_rating] ([subject], [entity_id]);
            CREATE INDEX [IX_pre_entity_rating_employee] ON [pre].[entity_rating] ([employee_id], [subject], [stars]);
        END
    """)
    op.execute("""
        IF OBJECT_ID(N'[pre].[performance_rating]', N'U') IS NULL
        BEGIN
            CREATE TABLE [pre].[performance_rating] (
                [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_pre_performance_rating] PRIMARY KEY,
                [employee_id] BIGINT NOT NULL,
                [period_month] DATE NOT NULL,
                [score] DECIMAL(4,2) NULL,
                [stars] TINYINT NULL,
                [breakdown] NVARCHAR(1000) NULL,
                [calculated_at] DATETIME2(0) NOT NULL CONSTRAINT [DF_pre_performance_rating_at] DEFAULT (SYSUTCDATETIME()),
                [row_version] ROWVERSION NOT NULL,
                CONSTRAINT [CK_pre_performance_rating_stars] CHECK ([stars] IS NULL OR [stars] BETWEEN 1 AND 5),
                CONSTRAINT [FK_pre_performance_rating_employee] FOREIGN KEY ([employee_id]) REFERENCES [core].[employee] ([id])
            );
            CREATE UNIQUE INDEX [UX_pre_performance_rating_k1] ON [pre].[performance_rating] ([employee_id], [period_month]);
        END
    """)
    op.execute("""
        IF OBJECT_ID(N'[pre].[rating_history]', N'U') IS NULL
        BEGIN
            CREATE TABLE [pre].[rating_history] (
                [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_pre_rating_history] PRIMARY KEY,
                [subject] NVARCHAR(20) NOT NULL,
                [entity_id] BIGINT NOT NULL,
                [employee_id] BIGINT NULL,
                [old_stars] TINYINT NULL,
                [new_stars] TINYINT NULL,
                [old_score] DECIMAL(4,2) NULL,
                [new_score] DECIMAL(4,2) NULL,
                [source] NVARCHAR(20) NOT NULL,
                [reason] NVARCHAR(300) NULL,
                [changed_by_user_id] BIGINT NULL,
                [changed_at] DATETIME2(0) NOT NULL CONSTRAINT [DF_pre_rating_history_at] DEFAULT (SYSUTCDATETIME()),
                CONSTRAINT [CK_pre_rating_history_subject] CHECK ([subject] IN (N'Lead', N'Opportunity', N'Performance')),
                CONSTRAINT [CK_pre_rating_history_source] CHECK ([source] IN (N'Calculated', N'Manual', N'Manual cleared'))
            );
            CREATE INDEX [IX_pre_rating_history_entity] ON [pre].[rating_history] ([subject], [entity_id], [changed_at]);
        END
    """)

    op.execute("""
        IF COL_LENGTH(N'pre.sales_activity', N'task_type_id') IS NULL
            ALTER TABLE [pre].[sales_activity] ADD [task_type_id] BIGINT NULL;
    """)
    op.execute("""
        IF COL_LENGTH(N'pre.sales_activity', N'priority') IS NULL
            ALTER TABLE [pre].[sales_activity] ADD [priority] NVARCHAR(10) NOT NULL
                CONSTRAINT [DF_pre_sales_activity_priority] DEFAULT (N'Normal');
    """)
    op.execute("""
        IF COL_LENGTH(N'pre.sales_activity', N'title') IS NULL
            ALTER TABLE [pre].[sales_activity] ADD [title] NVARCHAR(200) NULL;
    """)
    op.execute("""
        IF OBJECT_ID(N'[pre].[FK_pre_sales_activity_task_type_id]', N'F') IS NULL
            ALTER TABLE [pre].[sales_activity] ADD CONSTRAINT [FK_pre_sales_activity_task_type_id]
                FOREIGN KEY ([task_type_id]) REFERENCES [pre].[task_type]([id]);
    """)
    op.execute("""
        IF OBJECT_ID(N'[pre].[CK_pre_sales_activity_priority]', N'C') IS NULL
            ALTER TABLE [pre].[sales_activity] ADD CONSTRAINT [CK_pre_sales_activity_priority]
                CHECK ([priority] IN (N'Low', N'Normal', N'High'));
    """)
    op.execute("""
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_pre_sales_activity_task_type_id'
                       AND object_id = OBJECT_ID(N'pre.sales_activity'))
            CREATE INDEX [IX_pre_sales_activity_task_type_id] ON [pre].[sales_activity] ([task_type_id])
                WHERE [task_type_id] IS NOT NULL;
    """)
    op.execute("""
        IF OBJECT_ID(N'[pre].[CK_pre_sales_activity_activity_type]', N'C') IS NOT NULL
            ALTER TABLE [pre].[sales_activity] DROP CONSTRAINT [CK_pre_sales_activity_activity_type];
        ALTER TABLE [pre].[sales_activity] ADD CONSTRAINT [CK_pre_sales_activity_activity_type]
            CHECK ([activity_type] IN (N'Call', N'Visit', N'Demo', N'Meeting', N'WhatsApp', N'Email', N'Task'));
    """)

    for code, name, order in _CATEGORIES:
        op.execute(f"""
            IF NOT EXISTS (SELECT 1 FROM [pre].[task_category] WHERE [code] = N'{code}')
                INSERT INTO [pre].[task_category] ([code], [name], [sort_order]) VALUES (N'{code}', N'{name}', {order});
        """)  # noqa: S608
    for order, (category, code, name, contact) in enumerate(_TASK_TYPES, start=1):
        op.execute(f"""
            IF NOT EXISTS (SELECT 1 FROM [pre].[task_type] WHERE [code] = N'{code}')
                INSERT INTO [pre].[task_type] ([task_category_id], [code], [name], [is_customer_contact], [sort_order])
                SELECT c.[id], N'{code}', N'{name}', {int(contact)}, {order}
                FROM [pre].[task_category] c WHERE c.[code] = N'{category}';
        """)  # noqa: S608
    for order, (subject, code, name, description, weight) in enumerate(_CRITERIA, start=1):
        op.execute(f"""
            IF NOT EXISTS (SELECT 1 FROM [pre].[rating_criterion] WHERE [subject] = N'{subject}' AND [code] = N'{code}')
                INSERT INTO [pre].[rating_criterion] ([subject], [code], [name], [description], [weight], [sort_order])
                VALUES (N'{subject}', N'{code}', N'{name}', N'{description}', {weight}, {order});
        """)  # noqa: S608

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


def downgrade() -> None:
    op.execute("""
        DROP INDEX IF EXISTS [IX_pre_sales_activity_task_type_id] ON [pre].[sales_activity];
        IF OBJECT_ID(N'[pre].[CK_pre_sales_activity_priority]', N'C') IS NOT NULL
            ALTER TABLE [pre].[sales_activity] DROP CONSTRAINT [CK_pre_sales_activity_priority];
        IF OBJECT_ID(N'[pre].[FK_pre_sales_activity_task_type_id]', N'F') IS NOT NULL
            ALTER TABLE [pre].[sales_activity] DROP CONSTRAINT [FK_pre_sales_activity_task_type_id];
        DELETE FROM [pre].[sales_activity] WHERE [activity_type] = N'Task';
        IF OBJECT_ID(N'[pre].[CK_pre_sales_activity_activity_type]', N'C') IS NOT NULL
            ALTER TABLE [pre].[sales_activity] DROP CONSTRAINT [CK_pre_sales_activity_activity_type];
        ALTER TABLE [pre].[sales_activity] ADD CONSTRAINT [CK_pre_sales_activity_activity_type]
            CHECK ([activity_type] IN (N'Call', N'Visit', N'Demo', N'Meeting', N'WhatsApp', N'Email'));
        IF COL_LENGTH(N'pre.sales_activity', N'title') IS NOT NULL
        BEGIN
            ALTER TABLE [pre].[sales_activity] DROP CONSTRAINT [DF_pre_sales_activity_priority];
            ALTER TABLE [pre].[sales_activity] DROP COLUMN [title], [priority], [task_type_id];
        END
        DROP TABLE IF EXISTS [pre].[rating_history];
        DROP TABLE IF EXISTS [pre].[performance_rating];
        DROP TABLE IF EXISTS [pre].[entity_rating];
        DROP TABLE IF EXISTS [pre].[rating_assessment];
        DROP TABLE IF EXISTS [pre].[rating_criterion];
        DROP TABLE IF EXISTS [pre].[task_type];
        DROP TABLE IF EXISTS [pre].[task_category];
        DELETE rp FROM [core].[role_permission] rp JOIN [core].[permission] p ON p.[id] = rp.[permission_id]
            WHERE p.[code] IN (N'pre.rating.manage', N'pre.performance.view');
        DELETE FROM [core].[permission] WHERE [code] IN (N'pre.rating.manage', N'pre.performance.view');
    """)
