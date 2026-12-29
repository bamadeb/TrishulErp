"""Service Team Leads import service calls.

Grants svc.call.import (Import calls on the service call list, and its import log) to TEAM_LEAD. The
import stays within the user's own branches.

Applied by scripts/apply_team_lead_call_import.py; alembic_version is not updated.

Revision ID: 0105_team_lead_call_import
Revises: 0104_asset_verification
Created: 2026-12-29
"""

from alembic import op

revision = "0105_team_lead_call_import"
down_revision = "0104_asset_verification"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        INSERT INTO [core].[role_permission] ([role_id], [permission_id])
        SELECT r.[id], p.[id]
        FROM [core].[role] r
        JOIN [core].[permission] p ON p.[code] = N'svc.call.import'
        WHERE r.[code] = N'TEAM_LEAD'
          AND NOT EXISTS (
              SELECT 1 FROM [core].[role_permission] rp
              WHERE rp.[role_id] = r.[id] AND rp.[permission_id] = p.[id]
          );
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DELETE rp FROM [core].[role_permission] rp
        JOIN [core].[role] r ON r.[id] = rp.[role_id] AND r.[code] = N'TEAM_LEAD'
        JOIN [core].[permission] p ON p.[id] = rp.[permission_id] AND p.[code] = N'svc.call.import';
        """
    )
