"""Service Team Lead can take service calls (appears in the assign-engineer list).

hr.designation.can_take_service_calls decides whose name is offered as the engineer of a service call,
machine or contract (see 0108). Service calls are assigned to team leads too, but the "Service Team Lead"
designation (code TEAM_LEAD) had the flag off, so a team lead never appeared in the assign list and a call
could not be given to one. Turn it on for that designation. Idempotent and re-runnable.

Revision ID: 0116_team_lead_takes_calls
Revises: 0115_team_lead_trips
Created: 2027-01-02
"""

from alembic import op

revision = "0116_team_lead_takes_calls"
down_revision = "0115_team_lead_trips"
branch_labels = None
depends_on = None

_DESIGNATION_CODE = "TEAM_LEAD"


def upgrade() -> None:
    op.execute(
        f"""
        UPDATE [hr].[designation]
        SET [can_take_service_calls] = 1
        WHERE [code] = N'{_DESIGNATION_CODE}' AND [can_take_service_calls] = 0;
        """  # noqa: S608 - fixed text
    )


def downgrade() -> None:
    op.execute(
        f"""
        UPDATE [hr].[designation]
        SET [can_take_service_calls] = 0
        WHERE [code] = N'{_DESIGNATION_CODE}';
        """  # noqa: S608 - fixed text
    )
