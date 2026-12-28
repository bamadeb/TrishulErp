"""Document compliance (client point 12.2), phase 2 of the Assets, Documents & Compliance module.

  * core.document_requirement   which documents must exist: a document type, narrowed by company, region, branch type,
                                premises tenure (a rented branch needs a rental agreement) or brand; a brand rule can
                                ask for one document per outlet that deals in the brand (core.branch_principal). Each
                                rule names the person responsible for getting the documents.
  * core.document_exemption     "not applicable here" for one rule and one target (a branch, region, brand, outlet or
                                company), with a reason. Requested by a document manager, approved or rejected by a
                                compliance administrator; it may lapse on a date.
  * Missing documents are worked out, not stored: required minus live, unexpired documents minus approved exemptions.
  * Alerts                      DOC_EXPIRY (a document due for renewal or expired) and DOC_MISSING (a required document
                                missing, expired or not yet valid); entity types core.company_document and
                                core.document_requirement; recipient "Responsible person" (the employee named on the
                                document or the rule). One rule of each, for the first company, is seeded.
  * Permissions                 core.compliance.view (dashboard, missing documents) and core.compliance.configure
                                (rules, exemption decisions), granted to ADMIN and MANAGEMENT.
  * Seed rules                  rented branches need a rental agreement; leased branches need a lease deed.

Re-runnable: every statement checks first.

Revision ID: 0093_document_compliance
Revises: 0092_company_documents
Created: 2026-12-28
"""

import re
from collections.abc import Iterable

from alembic import op
from sqlalchemy import text

revision = "0093_document_compliance"
down_revision = "0092_company_documents"
branch_labels = None
depends_on = None

# What this migration adds to the alert CHECK constraints. The constraints are rebuilt from the values the database
# already allows plus these (and on downgrade, without them), so values other migrations added (e.g. 0099's sales
# alerts) are kept whichever runs first.
_ALERT_TYPES = ("DOC_EXPIRY", "DOC_MISSING")
_ENTITY_TYPES = ("core.company_document", "core.document_requirement")
_RECIPIENT = "Responsible person"
# Recipient types that name a role or a user; every other type takes its people from the record.
_TARGETED = ("Role", "User")

_PERMISSIONS = (
    ("core.compliance.view", "See the compliance dashboard and the missing documents"),
    ("core.compliance.configure", "Set the document rules and approve or reject exemptions"),
)

# rule code, document type code, premises tenure, notes
_REQUIREMENTS = (
    ("RENTED_BRANCH_RENTAL", "RENTAL_AGREEMENT", "Rented", "A branch on rented premises keeps its rental agreement."),
    ("LEASED_BRANCH_LEASE", "LEASE_DEED", "Leased", "A branch on leased premises keeps its lease deed."),
)

# code, name, description, alert type, severity
_ALERT_RULES = (
    (
        "DOC_EXPIRY",
        "Company document due for renewal or expired",
        "A company document reaches its renewal-due date or expires.",
        "DOC_EXPIRY",
        "Warning",
    ),
    (
        "DOC_MISSING",
        "Required company document missing",
        "A document the rules require is missing, expired or not yet valid.",
        "DOC_MISSING",
        "Warning",
    ),
)


def _allowed(name: str) -> list[str]:
    """The values a CHECK ([col] IN (...)) constraint allows now, in their order; empty if it does not exist."""
    definition = (
        op.get_bind()
        .execute(text("SELECT definition FROM sys.check_constraints WHERE name = :name"), {"name": name})
        .scalar()
    )
    return list(dict.fromkeys(re.findall(r"N'([^']*)'", definition or "")))


def _in(values: Iterable[str]) -> str:
    return ", ".join("N'" + v.replace("'", "''") + "'" for v in values)


def _check(table: str, name: str, definition: str) -> None:
    op.execute(f"""
        IF OBJECT_ID(N'[core].[{name}]', N'C') IS NOT NULL
            ALTER TABLE [core].[{table}] DROP CONSTRAINT [{name}];
    """)
    op.execute(f"ALTER TABLE [core].[{table}] ADD CONSTRAINT [{name}] CHECK ({definition});")


def _set_values(table: str, name: str, column: str, values: list[str]) -> None:
    _check(table, name, f"[{column}] IN ({_in(values)})")


def _recipient_target(recipient_types: list[str]) -> str:
    dynamic = [t for t in recipient_types if t not in _TARGETED]
    return (
        "([recipient_type] = N'Role' AND [role_id] IS NOT NULL AND [app_user_id] IS NULL) "
        "OR ([recipient_type] = N'User' AND [app_user_id] IS NOT NULL AND [role_id] IS NULL) "
        f"OR ([recipient_type] IN ({_in(dynamic)}) AND [role_id] IS NULL AND [app_user_id] IS NULL)"
    )


def _alert_constraints(add: bool) -> None:
    def change(values: list[str], extra: Iterable[str]) -> list[str]:
        return [*values, *(v for v in extra if v not in values)] if add else [v for v in values if v not in extra]

    for table, name in (("alert_rule", "CK_core_alert_rule_alert_type"), ("alert", "CK_core_alert_alert_type")):
        _set_values(table, name, "alert_type", change(_allowed(name), _ALERT_TYPES))
    name = "CK_core_alert_entity_type"
    _set_values("alert", name, "entity_type", change(_allowed(name), _ENTITY_TYPES))
    name = "CK_core_alert_rule_recipient_recipient_type"
    recipients = change(_allowed(name), (_RECIPIENT,))
    _set_values("alert_rule_recipient", name, "recipient_type", recipients)
    _check("alert_rule_recipient", "CK_core_alert_rule_recipient_target", _recipient_target(recipients))


def upgrade() -> None:
    op.execute("""
        IF OBJECT_ID(N'[core].[document_requirement]', N'U') IS NULL
        CREATE TABLE [core].[document_requirement] (
            [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_core_document_requirement] PRIMARY KEY,
            [code] NVARCHAR(40) NULL,
            [document_type_id] BIGINT NOT NULL,
            [company_id] BIGINT NULL,
            [region_id] BIGINT NULL,
            [branch_type] NVARCHAR(30) NULL,
            [premises_tenure] NVARCHAR(20) NULL,
            [principal_id] BIGINT NULL,
            [per_outlet] BIT NOT NULL CONSTRAINT [DF_core_document_requirement_per_outlet] DEFAULT (0),
            [responsible_employee_id] BIGINT NULL,
            [notes] NVARCHAR(300) NULL,
            [created_at] DATETIME2(0) NOT NULL
                CONSTRAINT [DF_core_document_requirement_created_at] DEFAULT (SYSUTCDATETIME()),
            [created_by_user_id] BIGINT NULL,
            [updated_at] DATETIME2(0) NULL,
            [updated_by_user_id] BIGINT NULL,
            [is_active] BIT NOT NULL CONSTRAINT [DF_core_document_requirement_is_active] DEFAULT (1),
            [row_version] ROWVERSION NOT NULL,
            CONSTRAINT [FK_core_document_requirement_type] FOREIGN KEY ([document_type_id])
                REFERENCES [core].[document_type] ([id]),
            CONSTRAINT [FK_core_document_requirement_company] FOREIGN KEY ([company_id])
                REFERENCES [core].[company] ([id]),
            CONSTRAINT [FK_core_document_requirement_region] FOREIGN KEY ([region_id])
                REFERENCES [core].[region] ([id]),
            CONSTRAINT [FK_core_document_requirement_principal] FOREIGN KEY ([principal_id])
                REFERENCES [core].[principal] ([id]),
            CONSTRAINT [FK_core_document_requirement_responsible] FOREIGN KEY ([responsible_employee_id])
                REFERENCES [core].[employee] ([id]),
            CONSTRAINT [CK_core_document_requirement_branch_type] CHECK (
                [branch_type] IS NULL OR [branch_type] IN (N'Head office', N'Warehouse', N'Branch', N'Service point')),
            CONSTRAINT [CK_core_document_requirement_tenure] CHECK (
                [premises_tenure] IS NULL OR [premises_tenure] IN (N'Owned', N'Rented', N'Leased', N'Shared'))
        )
    """)
    op.execute("""
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'UX_core_document_requirement_code')
        CREATE UNIQUE INDEX [UX_core_document_requirement_code] ON [core].[document_requirement] ([code])
            WHERE [code] IS NOT NULL
    """)
    op.execute("""
        IF OBJECT_ID(N'[core].[document_exemption]', N'U') IS NULL
        CREATE TABLE [core].[document_exemption] (
            [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_core_document_exemption] PRIMARY KEY,
            [document_requirement_id] BIGINT NOT NULL,
            [target_key] NVARCHAR(60) NOT NULL,
            [company_id] BIGINT NULL,
            [region_id] BIGINT NULL,
            [branch_id] BIGINT NULL,
            [principal_id] BIGINT NULL,
            [reason] NVARCHAR(300) NOT NULL,
            [status] NVARCHAR(20) NOT NULL CONSTRAINT [DF_core_document_exemption_status] DEFAULT (N'Pending'),
            [valid_until] DATE NULL,
            [requested_by_user_id] BIGINT NOT NULL,
            [requested_at] DATETIME2(0) NOT NULL,
            [decided_by_user_id] BIGINT NULL,
            [decided_at] DATETIME2(0) NULL,
            [decision_note] NVARCHAR(300) NULL,
            [created_at] DATETIME2(0) NOT NULL
                CONSTRAINT [DF_core_document_exemption_created_at] DEFAULT (SYSUTCDATETIME()),
            [created_by_user_id] BIGINT NULL,
            [updated_at] DATETIME2(0) NULL,
            [updated_by_user_id] BIGINT NULL,
            [is_active] BIT NOT NULL CONSTRAINT [DF_core_document_exemption_is_active] DEFAULT (1),
            [row_version] ROWVERSION NOT NULL,
            CONSTRAINT [FK_core_document_exemption_requirement] FOREIGN KEY ([document_requirement_id])
                REFERENCES [core].[document_requirement] ([id]),
            CONSTRAINT [FK_core_document_exemption_company] FOREIGN KEY ([company_id]) REFERENCES [core].[company] ([id]),
            CONSTRAINT [FK_core_document_exemption_region] FOREIGN KEY ([region_id]) REFERENCES [core].[region] ([id]),
            CONSTRAINT [FK_core_document_exemption_branch] FOREIGN KEY ([branch_id]) REFERENCES [core].[branch] ([id]),
            CONSTRAINT [FK_core_document_exemption_principal] FOREIGN KEY ([principal_id])
                REFERENCES [core].[principal] ([id]),
            CONSTRAINT [FK_core_document_exemption_requested_by] FOREIGN KEY ([requested_by_user_id])
                REFERENCES [core].[app_user] ([id]),
            CONSTRAINT [FK_core_document_exemption_decided_by] FOREIGN KEY ([decided_by_user_id])
                REFERENCES [core].[app_user] ([id]),
            CONSTRAINT [CK_core_document_exemption_status] CHECK (
                [status] IN (N'Pending', N'Approved', N'Rejected', N'Withdrawn'))
        )
    """)
    # One pending or approved exemption per rule and target.
    op.execute("""
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'UX_core_document_exemption_live')
        CREATE UNIQUE INDEX [UX_core_document_exemption_live]
            ON [core].[document_exemption] ([document_requirement_id], [target_key])
            WHERE [is_active] = 1 AND [status] IN (N'Pending', N'Approved')
    """)

    # ------------------------------------------------------------------ alerts
    _alert_constraints(add=True)

    # ------------------------------------------------------------------ permissions
    for code, description in _PERMISSIONS:
        op.execute(f"""
            IF NOT EXISTS (SELECT 1 FROM [core].[permission] WHERE [code] = N'{code}')
                INSERT INTO [core].[permission] ([code], [module], [description])
                VALUES (N'{code}', N'Core', N'{description}');
            INSERT INTO [core].[role_permission] ([role_id], [permission_id])
            SELECT r.[id], p.[id] FROM [core].[role] r
            JOIN [core].[permission] p ON p.[code] = N'{code}'
            WHERE r.[code] IN (N'ADMIN', N'MANAGEMENT')
              AND NOT EXISTS (SELECT 1 FROM [core].[role_permission] rp
                              WHERE rp.[role_id] = r.[id] AND rp.[permission_id] = p.[id]);
        """)  # noqa: S608 (constants above)

    # ------------------------------------------------------------------ seed rules
    for code, type_code, tenure, notes in _REQUIREMENTS:
        op.execute(f"""
            INSERT INTO [core].[document_requirement]
                ([code], [document_type_id], [branch_type], [premises_tenure], [notes])
            SELECT N'{code}', t.[id], NULL, N'{tenure}', N'{notes}'
            FROM [core].[document_type] t
            WHERE t.[code] = N'{type_code}'
              AND NOT EXISTS (SELECT 1 FROM [core].[document_requirement] r WHERE r.[code] = N'{code}');
        """)  # noqa: S608 (constants above)

    # ------------------------------------------------------------------ seed alert rules (first company)
    for code, name, description, alert_type, severity in _ALERT_RULES:
        op.execute(f"""
            INSERT INTO [core].[alert_rule]
                ([company_id], [code], [name], [description], [alert_type], [severity], [parameters],
                 [reraise_policy], [is_active])
            SELECT c.[id], N'{code}', N'{name}', N'{description}', N'{alert_type}', N'{severity}',
                   N'{{}}', N'Never', 1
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
    codes = ", ".join(f"N'{c}'" for c, *_ in _ALERT_RULES)
    op.execute(f"""
        DELETE x FROM [core].[alert_recipient] x JOIN [core].[alert] a ON a.[id] = x.[alert_id]
        WHERE a.[alert_type] IN (N'DOC_EXPIRY', N'DOC_MISSING');
        DELETE FROM [core].[alert] WHERE [alert_type] IN (N'DOC_EXPIRY', N'DOC_MISSING');
        DELETE x FROM [core].[alert_rule_recipient] x JOIN [core].[alert_rule] r ON r.[id] = x.[alert_rule_id]
        WHERE r.[alert_type] IN (N'DOC_EXPIRY', N'DOC_MISSING');
        DELETE FROM [core].[alert_rule] WHERE [alert_type] IN (N'DOC_EXPIRY', N'DOC_MISSING') OR [code] IN ({codes});
        DELETE FROM [core].[alert_rule_recipient] WHERE [recipient_type] = N'Responsible person';
    """)  # noqa: S608 (constants above)
    _alert_constraints(add=False)
    codes = ", ".join(f"N'{c}'" for c, _ in _PERMISSIONS)
    op.execute(f"""
        DELETE rp FROM [core].[role_permission] rp JOIN [core].[permission] p ON p.[id] = rp.[permission_id]
        WHERE p.[code] IN ({codes});
        DELETE FROM [core].[permission] WHERE [code] IN ({codes});
    """)  # noqa: S608 (constants above)
    op.execute("IF OBJECT_ID(N'[core].[document_exemption]', N'U') IS NOT NULL DROP TABLE [core].[document_exemption]")
    op.execute(
        "IF OBJECT_ID(N'[core].[document_requirement]', N'U') IS NOT NULL DROP TABLE [core].[document_requirement]"
    )
