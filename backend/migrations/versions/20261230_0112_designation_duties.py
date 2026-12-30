"""Duties per job title: hr.designation_duty.

One new, empty table. No existing table or row is changed and nothing is seeded: HR writes the duties in
Organization Management > Designations. Independent of 0110 and 0111 (Service access); it may be applied first.
Apply it before the API that reads the table goes live.

Applied by scripts/apply_designation_duties.py; alembic_version is not updated. Re-runnable.

Revision ID: 0112_designation_duties
Revises: 0111_service_access_tighten
Created: 2026-12-30
"""

from alembic import op

revision = "0112_designation_duties"
down_revision = "0111_service_access_tighten"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        IF OBJECT_ID(N'hr.designation_duty', N'U') IS NULL
            CREATE TABLE [hr].[designation_duty] (
                [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_hr_designation_duty] PRIMARY KEY,
                [designation_id] BIGINT NOT NULL
                    CONSTRAINT [FK_hr_designation_duty_designation] REFERENCES [hr].[designation]([id]),
                [sort_order] INT NOT NULL,
                [duty] NVARCHAR(500) NOT NULL,
                [created_at] DATETIME2(0) NOT NULL
                    CONSTRAINT [DF_hr_designation_duty_created_at] DEFAULT SYSUTCDATETIME(),
                [created_by_user_id] BIGINT NULL,
                CONSTRAINT [UQ_hr_designation_duty_position] UNIQUE ([designation_id], [sort_order])
            );
        """
    )


def downgrade() -> None:
    """Drops the table and every duty written in it."""
    op.execute("DROP TABLE IF EXISTS [hr].[designation_duty];")
