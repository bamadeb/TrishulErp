"""Service Team Leads see every service call in their branches, assigned and unassigned.

Switches svc.call.view back on for TEAM_LEAD. 0014_team_call_visibility had switched it off, which left
them the calls of the teams they lead plus unassigned calls. Calls stay within the user's own branches and
brands. svc.call.view.team is kept, so downgrade returns to the team rule.

Applied by scripts/apply_team_lead_all_branch_calls.py; alembic_version is not updated.

Revision ID: 0109_team_lead_branch_calls
Revises: 0108_can_take_service_calls
Created: 2026-12-30
"""

import sqlalchemy as sa
from alembic import op

revision = "0109_team_lead_branch_calls"
down_revision = "0108_can_take_service_calls"
branch_labels = None
depends_on = None


_SET_ACTIVE = sa.text("""
    UPDATE rp SET rp.[is_active] = :active, rp.[updated_at] = SYSUTCDATETIME()
    FROM [core].[role_permission] rp
    JOIN [core].[role] r ON r.[id] = rp.[role_id] AND r.[code] = N'TEAM_LEAD'
    JOIN [core].[permission] p ON p.[id] = rp.[permission_id] AND p.[code] = N'svc.call.view'
    WHERE rp.[is_active] <> :active;
""")


def upgrade() -> None:
    op.execute(
        """
        INSERT INTO [core].[role_permission] ([role_id], [permission_id])
        SELECT r.[id], p.[id]
        FROM [core].[role] r
        JOIN [core].[permission] p ON p.[code] = N'svc.call.view'
        WHERE r.[code] = N'TEAM_LEAD'
          AND NOT EXISTS (
              SELECT 1 FROM [core].[role_permission] rp
              WHERE rp.[role_id] = r.[id] AND rp.[permission_id] = p.[id]
          );
        """
    )
    op.execute(_SET_ACTIVE.bindparams(active=True))


def downgrade() -> None:
    op.execute(_SET_ACTIVE.bindparams(active=False))
