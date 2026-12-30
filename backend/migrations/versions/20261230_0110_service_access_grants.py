"""Service access, step 1: the Service Manager role and the permissions the API now asks for.

Only adds. Run it BEFORE the matching API goes live: that API asks for these codes, so without them engineers
could not set a call's site or attach documents. The API running today ignores them, so this step is safe on
its own. What a role loses comes in step 2 (0111_service_access_tighten), after the API is live.

A grant that was switched off in Roles is switched back on. Permissions of the Service Manager: everything the
Service Team Lead has today, plus the list below. Applied by scripts/apply_service_access.py; alembic_version is
not updated. Re-runnable.

Revision ID: 0110_service_access_grants
Revises: 0109_team_lead_branch_calls
Created: 2026-12-30
"""

from alembic import op

revision = "0110_service_access_grants"
down_revision = "0109_team_lead_branch_calls"
branch_labels = None
depends_on = None

ROLE = "SERVICE_MANAGER"

SITE = "svc.call.site.update"
DOCUMENTS = "svc.call.document.manage"
ON_BEHALF = "svc.report.submit_on_behalf"
PLANS = "svc.contract.plan.manage"
ADD_MACHINE = "core.machine.create"
COVER = "core.machine.cover.view"

NEW_PERMISSIONS = {
    SITE: ("Service", "Set a service call's site and place its machine there"),
    DOCUMENTS: ("Service", "Add, rename and remove a service call's documents"),
    ON_BEHALF: ("Service", "Write, sign and submit service reports for the engineers on a call"),
    PLANS: ("Service", "Add and change ASC plans and their prices"),
    ADD_MACHINE: ("Core", "Add a machine (changing one needs core.machine.manage)"),
    COVER: ("Core", "View a machine's insurance and loans"),
}

GRANTS = {
    "ADMIN": tuple(NEW_PERMISSIONS),
    "SERVICE_ENGINEER": (SITE, DOCUMENTS),
    "TEAM_LEAD": (SITE, DOCUMENTS, ON_BEHALF, ADD_MACHINE, COVER, "core.team.view"),
    "BACK_OFFICE": (SITE, DOCUMENTS, ADD_MACHINE, COVER),
    "MANAGEMENT": (COVER,),
    "COORDINATOR": (
        SITE,
        DOCUMENTS,
        "svc.call.create",
        "svc.call.import",
        "svc.call.import.view",
        "svc.call.view",
        "svc.contract.view",
        "core.customer.view",
        "core.machine.view",
    ),
    "ASC_MANAGER": ("svc.contract.manage", "core.customer.view", "core.machine.view", "core.alert.view"),
    # HOD and HR Admin keep seeing the roles once step 2 takes away changing them.
    "HOD": ("core.role.view",),
    "HR_ADMIN": ("core.role.view",),
    # Besides everything TEAM_LEAD has.
    ROLE: (
        SITE,
        DOCUMENTS,
        ON_BEHALF,
        PLANS,
        ADD_MACHINE,
        COVER,
        "svc.contract.manage",
        "svc.contract.import",
        "svc.contract.visit",
        "svc.config.manage",
        "svc.call.import.view",
        "core.machine.manage",
        "core.customer.manage",
        "core.team.view",
        "core.team.manage",
    ),
}


def _values(pairs: list[tuple[str, str]]) -> str:
    return ", ".join(f"(N'{role}', N'{code}')" for role, code in pairs)


def upgrade() -> None:
    for code, (module, description) in NEW_PERMISSIONS.items():
        text = description.replace("'", "''")
        op.execute(f"""
            IF NOT EXISTS (SELECT 1 FROM [core].[permission] WHERE [code] = N'{code}')
                INSERT INTO [core].[permission] ([code], [module], [description])
                VALUES (N'{code}', N'{module}', N'{text}');
        """)  # noqa: S608 - fixed text
    op.execute(f"""
        IF NOT EXISTS (SELECT 1 FROM [core].[role] WHERE [code] = N'{ROLE}')
            INSERT INTO [core].[role] ([code], [name], [description], [is_system])
            VALUES (N'{ROLE}', N'Service Manager',
                    N'Heads service: the Team Lead''s work, plus ASC contracts and plans, SLA, schedules and settings',
                    1);
    """)  # noqa: S608 - fixed text
    op.execute(f"""
        INSERT INTO [core].[role_permission] ([role_id], [permission_id])
        SELECT manager.[id], rp.[permission_id]
        FROM [core].[role_permission] rp
        JOIN [core].[role] lead ON lead.[id] = rp.[role_id] AND lead.[code] = N'TEAM_LEAD'
        JOIN [core].[role] manager ON manager.[code] = N'{ROLE}'
        WHERE rp.[is_active] = 1
          AND NOT EXISTS (SELECT 1 FROM [core].[role_permission] x
                          WHERE x.[role_id] = manager.[id] AND x.[permission_id] = rp.[permission_id]);
    """)  # noqa: S608 - fixed text
    wanted = _values([(role, code) for role, codes in GRANTS.items() for code in codes])
    op.execute(f"""
        UPDATE rp SET rp.[is_active] = 1, rp.[updated_at] = SYSUTCDATETIME()
        FROM (VALUES {wanted}) v([role_code], [permission_code])
        JOIN [core].[role] r ON r.[code] = v.[role_code]
        JOIN [core].[permission] p ON p.[code] = v.[permission_code]
        JOIN [core].[role_permission] rp ON rp.[role_id] = r.[id] AND rp.[permission_id] = p.[id]
        WHERE rp.[is_active] = 0;
    """)  # noqa: S608 - fixed text
    op.execute(f"""
        INSERT INTO [core].[role_permission] ([role_id], [permission_id])
        SELECT r.[id], p.[id]
        FROM (VALUES {wanted}) v([role_code], [permission_code])
        JOIN [core].[role] r ON r.[code] = v.[role_code]
        JOIN [core].[permission] p ON p.[code] = v.[permission_code]
        WHERE NOT EXISTS (SELECT 1 FROM [core].[role_permission] rp
                          WHERE rp.[role_id] = r.[id] AND rp.[permission_id] = p.[id]);
    """)  # noqa: S608 - fixed text


# Grants roles had before this step (HOD and HR Admin may have had core.role.view), so downgrade leaves them.
_KEEP_ON_DOWNGRADE = ("HOD", "HR_ADMIN", ROLE)


def downgrade() -> None:
    """Run the older API again first: the new one refuses these actions without the grants."""
    added = _values(
        [(role, code) for role, codes in GRANTS.items() if role not in _KEEP_ON_DOWNGRADE for code in codes]
    )
    new = ", ".join(f"N'{code}'" for code in NEW_PERMISSIONS)
    op.execute(f"""
        UPDATE rp SET rp.[is_active] = 0, rp.[updated_at] = SYSUTCDATETIME()
        FROM (VALUES {added}) v([role_code], [permission_code])
        JOIN [core].[role] r ON r.[code] = v.[role_code]
        JOIN [core].[permission] p ON p.[code] = v.[permission_code]
        JOIN [core].[role_permission] rp ON rp.[role_id] = r.[id] AND rp.[permission_id] = p.[id]
        WHERE rp.[is_active] = 1;
    """)  # noqa: S608 - fixed text
    op.execute(f"""
        UPDATE [core].[role] SET [is_active] = 0, [updated_at] = SYSUTCDATETIME() WHERE [code] = N'{ROLE}';
        UPDATE [core].[permission] SET [is_active] = 0, [updated_at] = SYSUTCDATETIME() WHERE [code] IN ({new});
    """)  # noqa: S608 - fixed text
