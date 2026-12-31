"""Service scheduling from Warranty and ASC: svc.planned_service holds the schedule, protected from duplicates.

svc.planned_service (until now only the services marked Done or Skipped on a machine) gets what a schedule needs:
where the service comes from, its visit number in the ASC, engineer and branch, the date first planned, and a mark
for services a person changed, which the generator leaves alone. Two filtered unique indexes stop duplicates:
one live row per machine and model service step, and one per ASC, machine and visit number. "Live" is active and
not Cancelled, so a service can be planned again after it was cancelled or reopened.

  * svc.planned_service_change     what happened to a planned service: moved, assigned, skipped ... with the reason
  * core.machine_unit.warranty_type  Standard or Extended; empty until the warranty phase fills it
  * svc.schedule.view / .manage    Admin, Service Manager, ASC Manager and Team Lead manage; engineers and
                                   Management view

Only adds: rows already in svc.planned_service keep their meaning (source 'Model'). If two live rows exist for the
same machine and step, creating the index fails and nothing is changed. Independent of 0110-0112; the Service
Manager's grants need the role from 0110 (when 0110 runs later it copies them from the Team Lead).
Must be applied before the API that maps the new columns goes live.

Applied by scripts/apply_service_scheduling.py; alembic_version is not updated. Re-runnable.

Revision ID: 0113_service_scheduling
Revises: 0112_designation_duties
Created: 2026-12-30
"""

from alembic import op

revision = "0113_service_scheduling"
down_revision = "0112_designation_duties"
branch_labels = None
depends_on = None

VIEW, MANAGE = "svc.schedule.view", "svc.schedule.manage"
PERMISSIONS = {
    VIEW: "View the service schedule (planned warranty and ASC services)",
    MANAGE: "Create, reschedule, assign and skip planned services",
}
MANAGERS = ("ADMIN", "SERVICE_MANAGER", "ASC_MANAGER", "TEAM_LEAD")
VIEWERS = ("SERVICE_ENGINEER", "MANAGEMENT")
GRANTS = [(role, code) for role in MANAGERS for code in (VIEW, MANAGE)] + [(role, VIEW) for role in VIEWERS]

COLUMNS = {
    "source": "NVARCHAR(20) NOT NULL CONSTRAINT [DF_svc_planned_service_source] DEFAULT N'Model'",
    "period_no": "SMALLINT NULL",
    "original_due_date": "DATE NULL",
    "branch_id": "BIGINT NULL CONSTRAINT [FK_svc_planned_service_branch_id] REFERENCES [core].[branch]([id])",
    "engineer_employee_id": (
        "BIGINT NULL CONSTRAINT [FK_svc_planned_service_engineer_employee_id] REFERENCES [core].[employee]([id])"
    ),
    "reschedule_reason": "NVARCHAR(300) NULL",
    "changed_by_hand": "BIT NOT NULL CONSTRAINT [DF_svc_planned_service_changed_by_hand] DEFAULT 0",
}

STATUSES = "N'Upcoming', N'Due', N'Overdue', N'Call raised', N'Done', N'Skipped'"
CHECKS = {
    "CK_svc_planned_service_source_name": "[source] IN (N'Model', N'Warranty', N'ASC')",
    "CK_svc_planned_service_asc_visit": (
        "[source] <> N'ASC' OR ([service_contract_id] IS NOT NULL AND [period_no] IS NOT NULL AND [period_no] > 0)"
    ),
}

# name: (columns, filter). tests/test_service_scheduling.py builds the same indexes from this.
UNIQUE_INDEXES = {
    "UX_svc_planned_service_machine_step": (
        "[machine_unit_id], [schedule_template_id]",
        "[schedule_template_id] IS NOT NULL AND [is_active] = 1 AND [status] <> N'Cancelled'",
    ),
    "UX_svc_planned_service_contract_visit": (
        "[service_contract_id], [machine_unit_id], [period_no]",
        "[service_contract_id] IS NOT NULL AND [period_no] IS NOT NULL AND [is_active] = 1"
        " AND [status] <> N'Cancelled'",
    ),
}
INDEXES = {"branch_id": "[branch_id]", "engineer_employee_id": "[engineer_employee_id]"}


def upgrade() -> None:
    for column, definition in COLUMNS.items():
        op.execute(f"""
            IF COL_LENGTH(N'svc.planned_service', N'{column}') IS NULL
                ALTER TABLE [svc].[planned_service] ADD [{column}] {definition};
        """)
    _status_check(f"{STATUSES}, N'Cancelled'")
    for name, rule in CHECKS.items():
        op.execute(f"""
            IF OBJECT_ID(N'svc.{name}', N'C') IS NULL
                ALTER TABLE [svc].[planned_service] ADD CONSTRAINT [{name}] CHECK ({rule});
        """)
    for name, (columns, where) in UNIQUE_INDEXES.items():
        op.execute(f"""
            IF NOT EXISTS (SELECT 1 FROM sys.indexes
                           WHERE [name] = N'{name}' AND [object_id] = OBJECT_ID(N'svc.planned_service'))
                CREATE UNIQUE NONCLUSTERED INDEX [{name}] ON [svc].[planned_service] ({columns}) WHERE {where};
        """)  # noqa: S608 - fixed text
    for suffix, columns in INDEXES.items():
        name = f"IX_svc_planned_service_{suffix}"
        op.execute(f"""
            IF NOT EXISTS (SELECT 1 FROM sys.indexes
                           WHERE [name] = N'{name}' AND [object_id] = OBJECT_ID(N'svc.planned_service'))
                CREATE NONCLUSTERED INDEX [{name}] ON [svc].[planned_service] ({columns});
        """)  # noqa: S608 - fixed text

    op.execute("""
        IF OBJECT_ID(N'svc.planned_service_change', N'U') IS NULL
        BEGIN
            CREATE TABLE [svc].[planned_service_change] (
                [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_svc_planned_service_change] PRIMARY KEY,
                [planned_service_id] BIGINT NOT NULL
                    CONSTRAINT [FK_svc_planned_service_change_planned_service] REFERENCES [svc].[planned_service]([id]),
                [action] NVARCHAR(20) NOT NULL
                    CONSTRAINT [CK_svc_planned_service_change_action] CHECK ([action] IN
                        (N'Created', N'Moved', N'Assigned', N'Call raised', N'Done', N'Skipped', N'Cancelled', N'Reopened')),
                [from_date] DATE NULL,
                [to_date] DATE NULL,
                [reason] NVARCHAR(300) NULL,
                [created_at] DATETIME2(0) NOT NULL
                    CONSTRAINT [DF_svc_planned_service_change_created_at] DEFAULT SYSUTCDATETIME(),
                [created_by_user_id] BIGINT NULL
            );
            CREATE NONCLUSTERED INDEX [IX_svc_planned_service_change_planned_service]
                ON [svc].[planned_service_change] ([planned_service_id], [created_at]);
        END
    """)
    op.execute("""
        IF COL_LENGTH(N'core.machine_unit', N'warranty_type') IS NULL
            ALTER TABLE [core].[machine_unit] ADD [warranty_type] NVARCHAR(20) NULL
                CONSTRAINT [CK_core_machine_unit_warranty_type] CHECK ([warranty_type] IN (N'Standard', N'Extended'));
    """)
    _grant()


def _status_check(statuses: str) -> None:
    op.execute("""
        IF OBJECT_ID(N'svc.CK_svc_planned_service_status', N'C') IS NOT NULL
            ALTER TABLE [svc].[planned_service] DROP CONSTRAINT [CK_svc_planned_service_status];
    """)
    op.execute(f"""
        ALTER TABLE [svc].[planned_service] WITH CHECK
            ADD CONSTRAINT [CK_svc_planned_service_status] CHECK ([status] IN ({statuses}));
    """)


def _grant() -> None:
    for code, description in PERMISSIONS.items():
        op.execute(f"""
            IF NOT EXISTS (SELECT 1 FROM [core].[permission] WHERE [code] = N'{code}')
                INSERT INTO [core].[permission] ([code], [module], [description])
                VALUES (N'{code}', N'Service', N'{description}');
        """)  # noqa: S608 - fixed text
    wanted = ", ".join(f"(N'{role}', N'{code}')" for role, code in GRANTS)
    op.execute(f"""
        INSERT INTO [core].[role_permission] ([role_id], [permission_id])
        SELECT r.[id], p.[id]
        FROM (VALUES {wanted}) v([role_code], [permission_code])
        JOIN [core].[role] r ON r.[code] = v.[role_code]
        JOIN [core].[permission] p ON p.[code] = v.[permission_code]
        WHERE NOT EXISTS (SELECT 1 FROM [core].[role_permission] rp
                          WHERE rp.[role_id] = r.[id] AND rp.[permission_id] = p.[id]);
    """)  # noqa: S608 - fixed text


def downgrade() -> None:
    """Run the older API again first. Refuses while ASC visits or cancelled rows exist, which the old table
    can't hold: delete those first. Drops the change history and every warranty type."""
    codes = ", ".join(f"N'{code}'" for code in PERMISSIONS)
    op.execute("""
        IF EXISTS (SELECT 1 FROM [svc].[planned_service] WHERE [source] = N'ASC' OR [status] = N'Cancelled')
            THROW 50000, N'svc.planned_service holds ASC visits or cancelled services: remove them first.', 1;
    """)
    op.execute(f"""
        DELETE rp FROM [core].[role_permission] rp
        JOIN [core].[permission] p ON p.[id] = rp.[permission_id] WHERE p.[code] IN ({codes});
        DELETE FROM [core].[permission] WHERE [code] IN ({codes});
    """)  # noqa: S608 - fixed text
    op.execute("DROP TABLE IF EXISTS [svc].[planned_service_change];")
    op.execute("""
        IF COL_LENGTH(N'core.machine_unit', N'warranty_type') IS NOT NULL
        BEGIN
            ALTER TABLE [core].[machine_unit] DROP CONSTRAINT [CK_core_machine_unit_warranty_type];
            ALTER TABLE [core].[machine_unit] DROP COLUMN [warranty_type];
        END
    """)
    for name in [*UNIQUE_INDEXES, *(f"IX_svc_planned_service_{suffix}" for suffix in INDEXES)]:
        op.execute(f"DROP INDEX IF EXISTS [{name}] ON [svc].[planned_service];")
    constraints = [
        *CHECKS,
        "DF_svc_planned_service_source",
        "DF_svc_planned_service_changed_by_hand",
        "FK_svc_planned_service_branch_id",
        "FK_svc_planned_service_engineer_employee_id",
    ]
    for name in constraints:
        op.execute(f"ALTER TABLE [svc].[planned_service] DROP CONSTRAINT IF EXISTS [{name}];")
    for column in COLUMNS:
        op.execute(f"ALTER TABLE [svc].[planned_service] DROP COLUMN IF EXISTS [{column}];")
    _status_check(STATUSES)
