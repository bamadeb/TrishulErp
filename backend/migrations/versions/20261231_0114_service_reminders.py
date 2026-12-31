"""Reminders of planned services: alert type SVC_SCHEDULE_DUE on entity svc.planned_service, with one rule.

The rule (Alert Master, code SVC_SCHEDULE_DUE) reminds 15 days before a service, on its date, and every 7 days while
it is overdue. It tells the planned engineer, and the Team Leads and ASC Managers who may see the machine's branch and
brand. It finds nothing until a service schedule is created. Admins can change or switch it off in Alert Master.

The CHECK constraints are rebuilt from the values the database already allows plus these, so values other migrations
added are kept whichever runs first. An older API ignores rules of a type it doesn't know. Needs 0113.

Applied by scripts/apply_service_scheduling.py after 0113; alembic_version is not updated. Re-runnable.

Revision ID: 0114_service_reminders
Revises: 0113_service_scheduling
Created: 2026-12-31
"""

import re
from collections.abc import Iterable

from alembic import op
from sqlalchemy import text

revision = "0114_service_reminders"
down_revision = "0113_service_scheduling"
branch_labels = None
depends_on = None

ALERT_TYPE = "SVC_SCHEDULE_DUE"
ENTITY_TYPE = "svc.planned_service"
PARAMETERS = '{"daysBefore": 15, "repeatDays": 7}'
ROLES = ("TEAM_LEAD", "ASC_MANAGER")
CONSTRAINTS = (
    ("alert_rule", "CK_core_alert_rule_alert_type", "alert_type", ALERT_TYPE),
    ("alert", "CK_core_alert_alert_type", "alert_type", ALERT_TYPE),
    ("alert", "CK_core_alert_entity_type", "entity_type", ENTITY_TYPE),
)


def _in(values: Iterable[str]) -> str:
    return ", ".join("N'" + v.replace("'", "''") + "'" for v in values)


def _allowed(name: str) -> list[str]:
    definition = (
        op.get_bind()
        .execute(text("SELECT definition FROM sys.check_constraints WHERE name = :name"), {"name": name})
        .scalar()
    )
    values = list(dict.fromkeys(re.findall(r"N'([^']*)'", definition or "")))
    if not values:
        raise RuntimeError(f"{name} was not found, so its allowed values are not known. Nothing was changed.")
    return values


def _constraints(add: bool) -> None:
    for table, name, column, value in CONSTRAINTS:
        values = [v for v in _allowed(name) if v != value] + ([value] if add else [])
        op.execute(f"ALTER TABLE [core].[{table}] DROP CONSTRAINT [{name}];")
        op.execute(f"ALTER TABLE [core].[{table}] ADD CONSTRAINT [{name}] CHECK ([{column}] IN ({_in(values)}));")


def upgrade() -> None:
    _constraints(add=True)
    op.execute(f"""
        INSERT INTO [core].[alert_rule]
            ([company_id], [code], [name], [description], [alert_type], [severity], [parameters],
             [reraise_policy], [is_active])
        SELECT c.[id], N'{ALERT_TYPE}', N'Planned service due',
               N'A service planned from a warranty or an ASC is due soon, due today or overdue.',
               N'{ALERT_TYPE}', N'Warning', N'{PARAMETERS}', N'After resolution', 1
        FROM [core].[company] c
        WHERE c.[id] = (SELECT MIN([id]) FROM [core].[company])
          AND NOT EXISTS (SELECT 1 FROM [core].[alert_rule] ar WHERE ar.[code] = N'{ALERT_TYPE}');
        INSERT INTO [core].[alert_rule_recipient] ([alert_rule_id], [recipient_type])
        SELECT ar.[id], N'Assigned engineer' FROM [core].[alert_rule] ar
        WHERE ar.[code] = N'{ALERT_TYPE}'
          AND NOT EXISTS (SELECT 1 FROM [core].[alert_rule_recipient] x WHERE x.[alert_rule_id] = ar.[id]);
        INSERT INTO [core].[alert_rule_recipient] ([alert_rule_id], [recipient_type], [role_id])
        SELECT ar.[id], N'Role', r.[id] FROM [core].[alert_rule] ar
        JOIN [core].[role] r ON r.[code] IN ({_in(ROLES)})
        WHERE ar.[code] = N'{ALERT_TYPE}'
          AND NOT EXISTS (SELECT 1 FROM [core].[alert_rule_recipient] x
                          WHERE x.[alert_rule_id] = ar.[id] AND x.[recipient_type] = N'Role');
    """)  # noqa: S608 (constants above)


def downgrade() -> None:
    op.execute(f"""
        DELETE x FROM [core].[alert_recipient] x JOIN [core].[alert] a ON a.[id] = x.[alert_id]
        WHERE a.[alert_type] = N'{ALERT_TYPE}';
        DELETE FROM [core].[alert] WHERE [alert_type] = N'{ALERT_TYPE}';
        DELETE x FROM [core].[alert_rule_recipient] x JOIN [core].[alert_rule] r ON r.[id] = x.[alert_rule_id]
        WHERE r.[alert_type] = N'{ALERT_TYPE}';
        DELETE FROM [core].[alert_rule] WHERE [alert_type] = N'{ALERT_TYPE}';
    """)  # noqa: S608 (constants above)
    _constraints(add=False)
