"""Pre-Sales phase 6: targets, tracking views and alerts.

  * Permissions   pre.target.manage (set sales targets), pre.tracking.view.team (where the team is, visit checks, travel)
  * Alert types   PRE_FOLLOW_UP_OVERDUE, PRE_DEAL_LATE, PRE_QUOTE_EXPIRING and the record types they are about
                  (pre.sales_activity, pre.opportunity, sal.quotation), added to the alert type checks
  * Alert rules   one rule of each type is created and left ACTIVE for the first company, telling the owner of the
                  record (recipient "Assigned engineer", which for these types means the salesperson) and the sales
                  managers. Change or switch them off under Administration > Alert rules.

No new tables: pre.sales_target and pre.pipeline_snapshot already exist.

Revision ID: 0072_presales_phase6
Revises: 0071_presales_phase4
Created: 2026-12-07
"""

from alembic import op

revision = "0072_presales_phase6"
down_revision = "0071_presales_phase4"
branch_labels = None
depends_on = None

_ALERT_TYPES_BEFORE = (
    "N'SVC_CALL_UNASSIGNED', N'SVC_SLA_DUE', N'SVC_STATUS_STALE', N'SVC_AWAITING_PARTS', N'SVC_CALL_REOPENED', "
    "N'MACHINE_COVERAGE_EXPIRY', N'SVC_PART_REQUEST', N'CMP_COMPLAINT_RAISED', N'CMP_COMPLAINT_UPDATED', N'INV_REORDER'"
)
_ALERT_TYPES_AFTER = _ALERT_TYPES_BEFORE + ", N'PRE_FOLLOW_UP_OVERDUE', N'PRE_DEAL_LATE', N'PRE_QUOTE_EXPIRING'"
_ENTITY_TYPES_BEFORE = (
    "N'svc.service_call', N'core.machine_unit', N'svc.service_contract', N'core.complaint', N'core.item'"
)
_ENTITY_TYPES_AFTER = _ENTITY_TYPES_BEFORE + ", N'pre.sales_activity', N'pre.opportunity', N'sal.quotation'"

_PERMISSIONS = (
    ("pre.target.manage", "Set the monthly sales targets of salespeople", ("SALES_MANAGER", "ADMIN")),
    (
        "pre.tracking.view.team",
        "See where the sales team is, check their visits and their travel",
        ("SALES_MANAGER", "ADMIN", "MANAGEMENT"),
    ),
)

# (code, name, description, alert type, severity, parameters)
_RULES = (
    (
        "PRE_FOLLOW_UP_OVERDUE",
        "Sales follow-up overdue",
        "A call or visit has a follow-up date that has passed and nobody followed up.",
        "PRE_FOLLOW_UP_OVERDUE",
        "Warning",
        '{"afterHours": 24}',
    ),
    (
        "PRE_DEAL_LATE",
        "Deal late for its SOP stage",
        "An open deal has stayed in its SOP stage longer than the stage allows.",
        "PRE_DEAL_LATE",
        "Warning",
        '{"graceDays": 0}',
    ),
    (
        "PRE_QUOTE_EXPIRING",
        "Quotation of a deal about to expire",
        "A sent quotation of an open deal expires soon without an answer.",
        "PRE_QUOTE_EXPIRING",
        "Info",
        '{"withinDays": 3}',
    ),
)


def _check(table: str, name: str, column: str, values: str) -> None:
    op.execute(f"""
        IF OBJECT_ID(N'[core].[{name}]', N'C') IS NOT NULL
            ALTER TABLE [core].[{table}] DROP CONSTRAINT [{name}];
    """)
    op.execute(f"ALTER TABLE [core].[{table}] ADD CONSTRAINT [{name}] CHECK ([{column}] IN ({values}));")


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

    _check("alert_rule", "CK_core_alert_rule_alert_type", "alert_type", _ALERT_TYPES_AFTER)
    _check("alert", "CK_core_alert_alert_type", "alert_type", _ALERT_TYPES_AFTER)
    _check("alert", "CK_core_alert_entity_type", "entity_type", _ENTITY_TYPES_AFTER)

    for code, name, description, alert_type, severity, parameters in _RULES:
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
            SELECT ar.[id], N'Assigned engineer' FROM [core].[alert_rule] ar
            WHERE ar.[code] = N'{code}'
              AND NOT EXISTS (SELECT 1 FROM [core].[alert_rule_recipient] x
                              WHERE x.[alert_rule_id] = ar.[id] AND x.[recipient_type] = N'Assigned engineer');
            INSERT INTO [core].[alert_rule_recipient] ([alert_rule_id], [recipient_type], [role_id])
            SELECT ar.[id], N'Role', r.[id] FROM [core].[alert_rule] ar
            JOIN [core].[role] r ON r.[code] = N'SALES_MANAGER'
            WHERE ar.[code] = N'{code}'
              AND NOT EXISTS (SELECT 1 FROM [core].[alert_rule_recipient] x
                              WHERE x.[alert_rule_id] = ar.[id] AND x.[role_id] = r.[id]);
        """)  # noqa: S608


def downgrade() -> None:
    types = "N'PRE_FOLLOW_UP_OVERDUE', N'PRE_DEAL_LATE', N'PRE_QUOTE_EXPIRING'"
    op.execute(f"""
        DELETE FROM [core].[alert_recipient] WHERE [alert_id] IN
            (SELECT [id] FROM [core].[alert] WHERE [alert_type] IN ({types}));
        DELETE FROM [core].[alert] WHERE [alert_type] IN ({types});
        DELETE FROM [core].[alert_rule_recipient] WHERE [alert_rule_id] IN
            (SELECT [id] FROM [core].[alert_rule] WHERE [alert_type] IN ({types}));
        DELETE FROM [core].[alert_rule] WHERE [alert_type] IN ({types});
    """)  # noqa: S608
    _check("alert", "CK_core_alert_entity_type", "entity_type", _ENTITY_TYPES_BEFORE)
    _check("alert", "CK_core_alert_alert_type", "alert_type", _ALERT_TYPES_BEFORE)
    _check("alert_rule", "CK_core_alert_rule_alert_type", "alert_type", _ALERT_TYPES_BEFORE)
    op.execute("""
        DELETE rp FROM [core].[role_permission] rp JOIN [core].[permission] p ON p.[id] = rp.[permission_id]
            WHERE p.[code] IN (N'pre.target.manage', N'pre.tracking.view.team');
        DELETE FROM [core].[permission] WHERE [code] IN (N'pre.target.manage', N'pre.tracking.view.team');
    """)
