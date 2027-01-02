"""Team leads start their own trips: trk.trip.manage for TEAM_LEAD.

Service calls are assigned to team leads too, so a team lead visits customers and runs trips just as a
service engineer does. SERVICE_ENGINEER has trk.trip.manage; TEAM_LEAD had only trk.trip.view.team
(reviewing the team's trips), so the mobile "My Trips" tile and "Start Trip" were hidden for them and
the /trk/trips/mine and trip start/stop APIs refused them. This grants trk.trip.manage to TEAM_LEAD.
A row switched off in Roles is switched back on. Re-runnable.

Revision ID: 0115_team_lead_trips
Revises: 0114_service_reminders
Created: 2027-01-02
"""

from alembic import op

revision = "0115_team_lead_trips"
down_revision = "0114_service_reminders"
branch_labels = None
depends_on = None

_ROLE = "TEAM_LEAD"
_PERMISSION = "trk.trip.manage"


def upgrade() -> None:
    op.execute(f"""
        UPDATE rp SET rp.[is_active] = 1, rp.[updated_at] = SYSUTCDATETIME()
        FROM [core].[role_permission] rp
        JOIN [core].[role] r ON r.[id] = rp.[role_id]
        JOIN [core].[permission] p ON p.[id] = rp.[permission_id]
        WHERE r.[code] = N'{_ROLE}' AND p.[code] = N'{_PERMISSION}' AND rp.[is_active] = 0;
    """)  # noqa: S608 - fixed text
    op.execute(f"""
        INSERT INTO [core].[role_permission] ([role_id], [permission_id])
        SELECT r.[id], p.[id]
        FROM [core].[role] r
        JOIN [core].[permission] p ON p.[code] = N'{_PERMISSION}'
        WHERE r.[code] = N'{_ROLE}'
          AND NOT EXISTS (SELECT 1 FROM [core].[role_permission] rp
                          WHERE rp.[role_id] = r.[id] AND rp.[permission_id] = p.[id]);
    """)  # noqa: S608 - fixed text


def downgrade() -> None:
    op.execute(f"""
        DELETE rp FROM [core].[role_permission] rp
        JOIN [core].[role] r ON r.[id] = rp.[role_id]
        JOIN [core].[permission] p ON p.[id] = rp.[permission_id]
        WHERE r.[code] = N'{_ROLE}' AND p.[code] = N'{_PERMISSION}';
    """)  # noqa: S608 - fixed text
