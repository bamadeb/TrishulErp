"""Asset life cycle (client point 12.5), phase 4 of the Assets, Documents & Compliance module.

  * hr.asset_amc            annual maintenance contracts: vendor (a supplier, or a name), contract number, from / to,
                            cost, visits included, what it covers. A renewal is a new row, so the history is kept.
  * hr.asset_maintenance    each service or repair: date, kind (Preventive, Breakdown, AMC visit, Inspection), vendor,
                            cost, days out of use, what was done, when the next service is due, the AMC it fell under.
  * Alerts                  ASSET_WARRANTY_EXPIRY, ASSET_AMC_EXPIRY, ASSET_SERVICE_DUE and ASSET_REPLACEMENT_DUE on
                            entity hr.asset, to the asset's responsible person (and ADMIN): one rule each is seeded for
                            the first company. The CHECK constraints are rebuilt from the values the database already
                            allows plus these, so values other migrations added are kept whichever runs first.

Re-runnable: every statement checks first.

Revision ID: 0103_asset_lifecycle
Revises: 0102_asset_register
Created: 2026-12-28
"""

import re
from collections.abc import Iterable

from alembic import op
from sqlalchemy import text

revision = "0103_asset_lifecycle"
down_revision = "0102_asset_register"
branch_labels = None
depends_on = None

MAINTENANCE_TYPES = ("Preventive", "Breakdown", "AMC visit", "Inspection")
_ALERT_TYPES = ("ASSET_WARRANTY_EXPIRY", "ASSET_AMC_EXPIRY", "ASSET_SERVICE_DUE", "ASSET_REPLACEMENT_DUE")
_ENTITY_TYPES = ("hr.asset",)

# code, name, description, alert type, severity, parameters
_ALERT_RULES = (
    (
        "ASSET_WARRANTY_EXPIRY",
        "Asset warranty ending",
        "An asset's warranty ends soon.",
        "ASSET_WARRANTY_EXPIRY",
        "Info",
        '{"daysBefore": 30}',
    ),
    (
        "ASSET_AMC_EXPIRY",
        "Asset AMC ending",
        "An asset's maintenance contract ends soon and has not been renewed.",
        "ASSET_AMC_EXPIRY",
        "Warning",
        '{"daysBefore": 30}',
    ),
    (
        "ASSET_SERVICE_DUE",
        "Asset service due",
        "An asset's next service is due (or overdue).",
        "ASSET_SERVICE_DUE",
        "Info",
        '{"daysBefore": 7}',
    ),
    (
        "ASSET_REPLACEMENT_DUE",
        "Asset due for replacement",
        "An asset reaches the end of its expected life.",
        "ASSET_REPLACEMENT_DUE",
        "Info",
        '{"daysBefore": 90}',
    ),
)


def _in(values: Iterable[str]) -> str:
    return ", ".join("N'" + v.replace("'", "''") + "'" for v in values)


def _allowed(name: str) -> list[str]:
    definition = (
        op.get_bind()
        .execute(text("SELECT definition FROM sys.check_constraints WHERE name = :name"), {"name": name})
        .scalar()
    )
    return list(dict.fromkeys(re.findall(r"N'([^']*)'", definition or "")))


def _set_values(table: str, name: str, column: str, values: list[str]) -> None:
    op.execute(f"""
        IF OBJECT_ID(N'[core].[{name}]', N'C') IS NOT NULL
            ALTER TABLE [core].[{table}] DROP CONSTRAINT [{name}];
    """)
    op.execute(f"ALTER TABLE [core].[{table}] ADD CONSTRAINT [{name}] CHECK ([{column}] IN ({_in(values)}));")


def _alert_constraints(add: bool) -> None:
    def change(values: list[str], extra: Iterable[str]) -> list[str]:
        return [*values, *(v for v in extra if v not in values)] if add else [v for v in values if v not in extra]

    for table, name in (("alert_rule", "CK_core_alert_rule_alert_type"), ("alert", "CK_core_alert_alert_type")):
        _set_values(table, name, "alert_type", change(_allowed(name), _ALERT_TYPES))
    name = "CK_core_alert_entity_type"
    _set_values("alert", name, "entity_type", change(_allowed(name), _ENTITY_TYPES))


def upgrade() -> None:
    op.execute("""
        IF OBJECT_ID(N'[hr].[asset_amc]', N'U') IS NULL
        CREATE TABLE [hr].[asset_amc] (
            [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_hr_asset_amc] PRIMARY KEY,
            [asset_id] BIGINT NOT NULL,
            [supplier_id] BIGINT NULL,
            [vendor_name] NVARCHAR(120) NULL,
            [contract_no] NVARCHAR(60) NULL,
            [start_date] DATE NULL,
            [end_date] DATE NOT NULL,
            [cost] DECIMAL(18,2) NULL,
            [visits_included] SMALLINT NULL,
            [coverage] NVARCHAR(200) NULL,
            [remarks] NVARCHAR(300) NULL,
            [created_at] DATETIME2(0) NOT NULL CONSTRAINT [DF_hr_asset_amc_created_at] DEFAULT (SYSUTCDATETIME()),
            [created_by_user_id] BIGINT NULL,
            [updated_at] DATETIME2(0) NULL,
            [updated_by_user_id] BIGINT NULL,
            [is_active] BIT NOT NULL CONSTRAINT [DF_hr_asset_amc_is_active] DEFAULT (1),
            [row_version] ROWVERSION NOT NULL,
            CONSTRAINT [FK_hr_asset_amc_asset] FOREIGN KEY ([asset_id]) REFERENCES [hr].[asset] ([id]),
            CONSTRAINT [FK_hr_asset_amc_supplier] FOREIGN KEY ([supplier_id]) REFERENCES [core].[supplier] ([id]),
            CONSTRAINT [CK_hr_asset_amc_values] CHECK (
                ([start_date] IS NULL OR [start_date] <= [end_date])
                AND ([cost] IS NULL OR [cost] >= 0)
                AND ([visits_included] IS NULL OR [visits_included] BETWEEN 0 AND 365))
        )
    """)
    op.execute("""
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_hr_asset_amc_asset')
        CREATE INDEX [IX_hr_asset_amc_asset] ON [hr].[asset_amc] ([asset_id], [end_date]) WHERE [is_active] = 1
    """)
    op.execute(f"""
        IF OBJECT_ID(N'[hr].[asset_maintenance]', N'U') IS NULL
        CREATE TABLE [hr].[asset_maintenance] (
            [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_hr_asset_maintenance] PRIMARY KEY,
            [asset_id] BIGINT NOT NULL,
            [maintenance_date] DATE NOT NULL,
            [maintenance_type] NVARCHAR(20) NOT NULL,
            [supplier_id] BIGINT NULL,
            [vendor_name] NVARCHAR(120) NULL,
            [cost] DECIMAL(18,2) NULL,
            [downtime_days] SMALLINT NULL,
            [description] NVARCHAR(500) NOT NULL,
            [next_due_date] DATE NULL,
            [asset_amc_id] BIGINT NULL,
            [created_at] DATETIME2(0) NOT NULL CONSTRAINT [DF_hr_asset_maintenance_created_at] DEFAULT (SYSUTCDATETIME()),
            [created_by_user_id] BIGINT NULL,
            [updated_at] DATETIME2(0) NULL,
            [updated_by_user_id] BIGINT NULL,
            [is_active] BIT NOT NULL CONSTRAINT [DF_hr_asset_maintenance_is_active] DEFAULT (1),
            [row_version] ROWVERSION NOT NULL,
            CONSTRAINT [FK_hr_asset_maintenance_asset] FOREIGN KEY ([asset_id]) REFERENCES [hr].[asset] ([id]),
            CONSTRAINT [FK_hr_asset_maintenance_supplier] FOREIGN KEY ([supplier_id]) REFERENCES [core].[supplier] ([id]),
            CONSTRAINT [FK_hr_asset_maintenance_amc] FOREIGN KEY ([asset_amc_id]) REFERENCES [hr].[asset_amc] ([id]),
            CONSTRAINT [CK_hr_asset_maintenance_type] CHECK ([maintenance_type] IN ({_in(MAINTENANCE_TYPES)})),
            CONSTRAINT [CK_hr_asset_maintenance_values] CHECK (
                ([cost] IS NULL OR [cost] >= 0)
                AND ([downtime_days] IS NULL OR [downtime_days] BETWEEN 0 AND 3650)
                AND ([next_due_date] IS NULL OR [next_due_date] >= [maintenance_date]))
        )
    """)
    op.execute("""
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_hr_asset_maintenance_asset')
        CREATE INDEX [IX_hr_asset_maintenance_asset] ON [hr].[asset_maintenance] ([asset_id], [maintenance_date])
            WHERE [is_active] = 1
    """)

    _alert_constraints(add=True)
    for code, name, description, alert_type, severity, parameters in _ALERT_RULES:
        name, description = (v.replace("'", "''") for v in (name, description))  # "an asset's ..."
        op.execute(f"""
            INSERT INTO [core].[alert_rule]
                ([company_id], [code], [name], [description], [alert_type], [severity], [parameters],
                 [reraise_policy], [is_active])
            SELECT c.[id], N'{code}', N'{name}', N'{description}', N'{alert_type}', N'{severity}',
                   N'{parameters}', N'Never', 1
            FROM [core].[company] c
            WHERE c.[id] = (SELECT MIN([id]) FROM [core].[company])
              AND NOT EXISTS (SELECT 1 FROM [core].[alert_rule] ar WHERE ar.[code] = N'{code}');
            INSERT INTO [core].[alert_rule_recipient] ([alert_rule_id], [recipient_type])
            SELECT ar.[id], N'Responsible person' FROM [core].[alert_rule] ar
            WHERE ar.[code] = N'{code}'
              AND NOT EXISTS (SELECT 1 FROM [core].[alert_rule_recipient] x
                              WHERE x.[alert_rule_id] = ar.[id] AND x.[recipient_type] = N'Responsible person');
            INSERT INTO [core].[alert_rule_recipient] ([alert_rule_id], [recipient_type], [role_id])
            SELECT ar.[id], N'Role', r.[id] FROM [core].[alert_rule] ar
            JOIN [core].[role] r ON r.[code] = N'ADMIN'
            WHERE ar.[code] = N'{code}'
              AND NOT EXISTS (SELECT 1 FROM [core].[alert_rule_recipient] x
                              WHERE x.[alert_rule_id] = ar.[id] AND x.[role_id] = r.[id]);
        """)  # noqa: S608 (constants above)


def downgrade() -> None:
    types = _in(_ALERT_TYPES)
    op.execute(f"""
        DELETE x FROM [core].[alert_recipient] x JOIN [core].[alert] a ON a.[id] = x.[alert_id]
        WHERE a.[alert_type] IN ({types});
        DELETE FROM [core].[alert] WHERE [alert_type] IN ({types});
        DELETE x FROM [core].[alert_rule_recipient] x JOIN [core].[alert_rule] r ON r.[id] = x.[alert_rule_id]
        WHERE r.[alert_type] IN ({types});
        DELETE FROM [core].[alert_rule] WHERE [alert_type] IN ({types});
    """)  # noqa: S608 (constants above)
    _alert_constraints(add=False)
    op.execute("IF OBJECT_ID(N'[hr].[asset_maintenance]', N'U') IS NOT NULL DROP TABLE [hr].[asset_maintenance]")
    op.execute("IF OBJECT_ID(N'[hr].[asset_amc]', N'U') IS NOT NULL DROP TABLE [hr].[asset_amc]")
