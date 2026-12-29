"""Sales alerts from the service plan (client points 70 + 71).

  * core.customer.date_of_birth   the customer's (owner's) birthday, kept on the customer form
  * Alert types   SAL_LOAN_ENDING      a machine's loan ends soon: a chance for sales to offer a new machine
                  CUSTOMER_OCCASION    a customer's birthday or a machine's purchase anniversary is coming
                  and the record type core.customer (birthdays), added to the alert type checks
  * Alert rules   one rule of each type, ACTIVE for the first company, telling the customer's salesperson
                  (recipient "Assigned engineer", which for these types means the salesperson) and the sales
                  managers. Change or switch them off under Administration > Alert rules.

Revision ID: 0099_sales_occasion_alerts
Revises: 0098_employee_transfer
Created: 2026-12-24
"""

from alembic import op

revision = "0099_sales_occasion_alerts"
down_revision = "0098_employee_transfer"
branch_labels = None
depends_on = None

_ALERT_TYPES_BEFORE = (
    "N'SVC_CALL_UNASSIGNED', N'SVC_SLA_DUE', N'SVC_STATUS_STALE', N'SVC_AWAITING_PARTS', N'SVC_CALL_REOPENED', "
    "N'MACHINE_COVERAGE_EXPIRY', N'SVC_PART_REQUEST', N'CMP_COMPLAINT_RAISED', N'CMP_COMPLAINT_UPDATED', "
    "N'INV_REORDER', N'PRE_FOLLOW_UP_OVERDUE', N'PRE_DEAL_LATE', N'PRE_QUOTE_EXPIRING'"
)
_ALERT_TYPES_AFTER = _ALERT_TYPES_BEFORE + ", N'SAL_LOAN_ENDING', N'CUSTOMER_OCCASION'"
_ENTITY_TYPES_BEFORE = (
    "N'svc.service_call', N'core.machine_unit', N'svc.service_contract', N'core.complaint', N'core.item', "
    "N'pre.sales_activity', N'pre.opportunity', N'sal.quotation'"
)
_ENTITY_TYPES_AFTER = _ENTITY_TYPES_BEFORE + ", N'core.customer'"

# (code, name, description, alert type, severity, parameters)
_RULES = (
    (
        "SAL_LOAN_ENDING",
        "Machine loan ending (sales opportunity)",
        "A customer machine''s loan ends soon: a chance to offer a new machine.",
        "SAL_LOAN_ENDING",
        "Info",
        '{"daysBefore": 60}',
    ),
    (
        "CUSTOMER_OCCASION",
        "Customer birthday or machine purchase anniversary",
        "A customer''s birthday or a machine''s purchase anniversary is coming up.",
        "CUSTOMER_OCCASION",
        "Info",
        '{"daysBefore": 1, "occasions": ["Birthday", "Purchase anniversary"]}',
    ),
)


def _check(table: str, name: str, column: str, values: str) -> None:
    op.execute(f"""
        IF OBJECT_ID(N'[core].[{name}]', N'C') IS NOT NULL
            ALTER TABLE [core].[{table}] DROP CONSTRAINT [{name}];
    """)
    op.execute(f"ALTER TABLE [core].[{table}] ADD CONSTRAINT [{name}] CHECK ([{column}] IN ({values}));")


def upgrade() -> None:
    op.execute("""
        IF COL_LENGTH(N'core.customer', N'date_of_birth') IS NULL
            ALTER TABLE [core].[customer] ADD [date_of_birth] DATE NULL;
    """)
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
    types = "N'SAL_LOAN_ENDING', N'CUSTOMER_OCCASION'"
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
        IF COL_LENGTH(N'core.customer', N'date_of_birth') IS NOT NULL
            ALTER TABLE [core].[customer] DROP COLUMN [date_of_birth];
    """)
