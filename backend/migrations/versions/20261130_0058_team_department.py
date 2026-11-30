"""Teams belong to a department (hr.department, Organization Management) instead of a fixed team type.

Adds core.team.department_id and fills it from the old team type by department code (Service -> SERVICE,
Sales -> SALES, HR -> HR, Admin -> ADMIN; Back office has no department and stays empty). team_type is no
longer used by the application: it gets a default so new rows need not set it, and is kept for now so the
previous release still works if it has to be rolled back. Re-runnable.

Revision ID: 0058_team_department
Revises: 0057_team_types_hr_admin
Created: 2026-11-30
"""

from alembic import op

revision = "0058_team_department"
down_revision = "0057_team_types_hr_admin"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        IF COL_LENGTH(N'core.team', N'department_id') IS NULL
            ALTER TABLE core.team ADD department_id BIGINT NULL
                CONSTRAINT FK_core_team_department_id FOREIGN KEY REFERENCES hr.department (id);
    """)
    op.execute("""
        IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_core_team_department_id'
                       AND object_id = OBJECT_ID(N'core.team'))
            CREATE INDEX IX_core_team_department_id ON core.team (department_id);
    """)
    op.execute("""
        IF OBJECT_ID(N'core.DF_core_team_team_type', N'D') IS NULL
            ALTER TABLE core.team ADD CONSTRAINT DF_core_team_team_type DEFAULT (N'Service') FOR team_type;
    """)
    op.execute("""
        UPDATE team
        SET department_id = department.id
        FROM core.team AS team
        INNER JOIN hr.department AS department
            ON department.code = CASE team.team_type
                WHEN N'Service' THEN N'SERVICE'
                WHEN N'Sales' THEN N'SALES'
                WHEN N'HR' THEN N'HR'
                WHEN N'Admin' THEN N'ADMIN'
            END
        WHERE team.department_id IS NULL;
    """)


def downgrade() -> None:
    op.execute("""
        IF OBJECT_ID(N'core.DF_core_team_team_type', N'D') IS NOT NULL
            ALTER TABLE core.team DROP CONSTRAINT DF_core_team_team_type;
    """)
    op.execute("""
        IF EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_core_team_department_id'
                   AND object_id = OBJECT_ID(N'core.team'))
            DROP INDEX IX_core_team_department_id ON core.team;
    """)
    op.execute("""
        IF COL_LENGTH(N'core.team', N'department_id') IS NOT NULL
        BEGIN
            ALTER TABLE core.team DROP CONSTRAINT FK_core_team_department_id;
            ALTER TABLE core.team DROP COLUMN department_id;
        END
    """)
