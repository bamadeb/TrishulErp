"""Service access, step 2: take away what the Service roles should not be able to do in the API.

Run it only AFTER 0110_service_access_grants, and once the API that asks for the new codes is live.

* Service Team Lead: views ASC contracts and machines and may still add a machine, but no longer changes them.
  The web screens already hid this; now the API refuses it too, on web and mobile alike.
* HOD and HR Admin: no longer change roles, which let them give themselves any permission. They still manage
  logins, and can see the roles.

Applied by scripts/apply_service_access.py --tighten; alembic_version is not updated. Re-runnable.

Revision ID: 0111_service_access_tighten
Revises: 0110_service_access_grants
Created: 2026-12-30
"""

from alembic import op

revision = "0111_service_access_tighten"
down_revision = "0110_service_access_grants"
branch_labels = None
depends_on = None

REMOVED = (
    ("TEAM_LEAD", "svc.contract.manage"),
    ("TEAM_LEAD", "core.machine.manage"),
    ("HOD", "core.role.manage"),
    ("HR_ADMIN", "core.role.manage"),
)


def _set_active(active: int) -> None:
    values = ", ".join(f"(N'{role}', N'{code}')" for role, code in REMOVED)
    op.execute(f"""
        UPDATE rp SET rp.[is_active] = {active}, rp.[updated_at] = SYSUTCDATETIME()
        FROM (VALUES {values}) v([role_code], [permission_code])
        JOIN [core].[role] r ON r.[code] = v.[role_code]
        JOIN [core].[permission] p ON p.[code] = v.[permission_code]
        JOIN [core].[role_permission] rp ON rp.[role_id] = r.[id] AND rp.[permission_id] = p.[id]
        WHERE rp.[is_active] <> {active};
    """)  # noqa: S608 - fixed text


def upgrade() -> None:
    _set_active(0)


def downgrade() -> None:
    _set_active(1)
