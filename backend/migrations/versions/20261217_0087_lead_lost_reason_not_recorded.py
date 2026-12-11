"""Pre-Sales: the lost reason "Not recorded", for leads imported from the client's list as lost.

The client's lead list says Loss without saying why, and a lost lead needs a reason. Re-runnable.

Revision ID: 0087_lead_lost_reason
Revises: 0086_lead_list_fields
Created: 2026-12-17
"""

from alembic import op

revision = "0087_lead_lost_reason"
down_revision = "0086_lead_list_fields"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        INSERT INTO [core].[lookup_value] ([lookup_type_id], [code], [label], [sort_order])
        SELECT t.[id], N'NOT_RECORDED', N'Not recorded', 99
        FROM [core].[lookup_type] t
        WHERE t.[code] = N'LOST_REASON'
          AND NOT EXISTS (SELECT 1 FROM [core].[lookup_value] v
                          WHERE v.[lookup_type_id] = t.[id] AND v.[code] = N'NOT_RECORDED')
    """)


def downgrade() -> None:
    op.execute("""
        DELETE v FROM [core].[lookup_value] v
        JOIN [core].[lookup_type] t ON t.[id] = v.[lookup_type_id]
        WHERE t.[code] = N'LOST_REASON' AND v.[code] = N'NOT_RECORDED'
          AND NOT EXISTS (SELECT 1 FROM [pre].[lead] l WHERE l.[lost_reason_lookup_id] = v.[id])
          AND NOT EXISTS (SELECT 1 FROM [pre].[opportunity] o WHERE o.[lost_reason_lookup_id] = v.[id])
    """)
