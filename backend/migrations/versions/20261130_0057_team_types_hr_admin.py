"""Allow HR and Admin teams (core.team.team_type).

Widens CK_core_team_team_type from Service / Sales / Back office to also allow HR and Admin. Re-runnable:
the check is dropped if present and created again with the full list.

Revision ID: 0057_team_types_hr_admin
Revises: 0056_leave_policy_cf
Created: 2026-11-30
"""

import sqlalchemy as sa
from alembic import op

revision = "0057_team_types_hr_admin"
down_revision = "0056_leave_policy_cf"
branch_labels = None
depends_on = None

_DROP = """
    IF OBJECT_ID(N'core.CK_core_team_team_type', N'C') IS NOT NULL
        ALTER TABLE core.team DROP CONSTRAINT CK_core_team_team_type;
"""

# Sets the column description, adding it if the database never had one.
_DESCRIBE = sa.text("""
    IF EXISTS (SELECT 1 FROM sys.fn_listextendedproperty(N'MS_Description', N'SCHEMA', N'core', N'TABLE',
               N'team', N'COLUMN', N'team_type'))
        EXEC sys.sp_updateextendedproperty N'MS_Description', :description,
            N'SCHEMA', N'core', N'TABLE', N'team', N'COLUMN', N'team_type';
    ELSE
        EXEC sys.sp_addextendedproperty N'MS_Description', :description,
            N'SCHEMA', N'core', N'TABLE', N'team', N'COLUMN', N'team_type';
""")


def upgrade() -> None:
    op.execute(_DROP)
    op.execute("""
        ALTER TABLE core.team ADD CONSTRAINT CK_core_team_team_type
            CHECK (team_type IN (N'Service', N'Sales', N'Back office', N'HR', N'Admin'));
    """)
    op.execute(_DESCRIBE.bindparams(description="Team type Allowed: Service, Sales, Back office, HR, Admin."))


def downgrade() -> None:
    # Fails while an HR or Admin team exists: move those teams to another type first.
    op.execute(_DROP)
    op.execute("""
        ALTER TABLE core.team ADD CONSTRAINT CK_core_team_team_type
            CHECK (team_type IN (N'Service', N'Sales', N'Back office'));
    """)
    op.execute(_DESCRIBE.bindparams(description="Team type Allowed: Service, Sales, Back office."))
