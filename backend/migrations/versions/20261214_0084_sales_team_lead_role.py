"""Pre-Sales: the Sales Team Lead role and designation.

A team lead works like a salesperson (leads, deals, activities, check-ins, trips, finance applications) and also
sees and assigns the team's work: team leads, deals and activities, where the team is, the team's trips and the
performance ratings. Not given, so they stay with the Sales manager: pre-sales lists, the sales SOP, targets, rating
rules, overriding a deal's stage, advances, and adjusting a trip's distance. Permissions can be changed in Roles.
The designation "Sales Team Lead" (code SALES_TEAM_LEAD) is added to the HR list too, without a grade, department or
hierarchy rank: set those in Designations. Re-runnable; a grant switched off in Roles is switched back on.

Revision ID: 0084_sales_team_lead_role
Revises: 0083_simple_perf_rating
Created: 2026-12-14
"""

from alembic import op

revision = "0084_sales_team_lead_role"
down_revision = "0083_simple_perf_rating"
branch_labels = None
depends_on = None

_ROLE = "SALES_TEAM_LEAD"
_PERMISSIONS = (
    "pre.activity.manage",
    "pre.activity.view.assigned",
    "pre.activity.view.team",
    "pre.checkin.manage",
    "pre.finance.manage",
    "pre.lead.assign",
    "pre.lead.manage",
    "pre.lead.view",
    "pre.lead.view.team",
    "pre.opportunity.manage",
    "pre.opportunity.view",
    "pre.opportunity.view.team",
    "pre.performance.view",
    "pre.tracking.view.team",
    "trk.trip.manage",
    "trk.trip.view.team",
)


def upgrade() -> None:
    op.execute(f"""
        IF NOT EXISTS (SELECT 1 FROM [core].[role] WHERE [code] = N'{_ROLE}')
            INSERT INTO [core].[role] ([code], [name], [description], [is_system])
            VALUES (N'{_ROLE}', N'Sales Team Lead',
                    N'Leads a sales team: the salesperson work, plus the team''s leads, deals, activities, trips and ratings', 1);
    """)  # noqa: S608 - fixed text
    op.execute(f"""
        IF NOT EXISTS (SELECT 1 FROM [hr].[designation] WHERE [code] = N'{_ROLE}')
            INSERT INTO [hr].[designation] ([code], [name]) VALUES (N'{_ROLE}', N'Sales Team Lead');
    """)  # noqa: S608 - fixed text
    values = ", ".join(f"(N'{_ROLE}', N'{code}')" for code in _PERMISSIONS)
    op.execute(f"""
        UPDATE rp SET rp.[is_active] = 1, rp.[updated_at] = SYSUTCDATETIME()
        FROM [core].[role_permission] rp
        JOIN [core].[role] r ON r.[id] = rp.[role_id]
        JOIN [core].[permission] p ON p.[id] = rp.[permission_id]
        WHERE r.[code] = N'{_ROLE}' AND rp.[is_active] = 0
          AND p.[code] IN ({", ".join(f"N'{c}'" for c in _PERMISSIONS)});
    """)  # noqa: S608 - fixed text
    op.execute(f"""
        INSERT INTO [core].[role_permission] ([role_id], [permission_id])
        SELECT r.[id], p.[id]
        FROM (VALUES {values}) v([role_code], [permission_code])
        JOIN [core].[role] r ON r.[code] = v.[role_code]
        JOIN [core].[permission] p ON p.[code] = v.[permission_code]
        WHERE NOT EXISTS (SELECT 1 FROM [core].[role_permission] rp
                          WHERE rp.[role_id] = r.[id] AND rp.[permission_id] = p.[id]);
    """)  # noqa: S608 - fixed text


def downgrade() -> None:
    """Users given the role lose it; the designation goes only if no employee holds it."""
    op.execute(f"""
        DELETE FROM [hr].[designation]
        WHERE [code] = N'{_ROLE}'
          AND NOT EXISTS (SELECT 1 FROM [core].[employee] e WHERE e.[designation_id] = [hr].[designation].[id]);
    """)  # noqa: S608 - fixed text
    op.execute(f"""
        DELETE ur FROM [core].[user_role] ur
        JOIN [core].[role] r ON r.[id] = ur.[role_id]
        WHERE r.[code] = N'{_ROLE}';
        DELETE rp FROM [core].[role_permission] rp
        JOIN [core].[role] r ON r.[id] = rp.[role_id]
        WHERE r.[code] = N'{_ROLE}';
        DELETE FROM [core].[role] WHERE [code] = N'{_ROLE}';
    """)  # noqa: S608 - fixed text
