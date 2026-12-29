"""Access reviews: the job title and branch each login was last reviewed for.

core.access_review holds one row per login linked to an employee. A login whose employee now has another
job title or branch is offered for review. Seeded with today's titles and branches as the starting point,
so earlier changes are not reported. Existing rows are left alone.

No user, user role or role permission is changed.
Applied by scripts/apply_access_review.py; alembic_version is not updated. Re-runnable.

Revision ID: 0107_access_review
Revises: 0106_job_title_access
Created: 2026-12-29
"""

from alembic import op

revision = "0107_access_review"
down_revision = "0106_job_title_access"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        IF OBJECT_ID(N'core.access_review', N'U') IS NULL
            CREATE TABLE [core].[access_review] (
                [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_core_access_review] PRIMARY KEY,
                [app_user_id] BIGINT NOT NULL
                    CONSTRAINT [FK_core_access_review_app_user] REFERENCES [core].[app_user]([id]),
                [designation_id] BIGINT NULL
                    CONSTRAINT [FK_core_access_review_designation] REFERENCES [hr].[designation]([id]),
                [branch_id] BIGINT NULL
                    CONSTRAINT [FK_core_access_review_branch] REFERENCES [core].[branch]([id]),
                [kept_key] NVARCHAR(400) NULL,
                [reviewed_at] DATETIME2(0) NULL,
                [reviewed_by_user_id] BIGINT NULL,
                CONSTRAINT [UQ_core_access_review_app_user] UNIQUE ([app_user_id])
            );
        """
    )
    op.execute(
        """
        INSERT INTO [core].[access_review] ([app_user_id], [designation_id], [branch_id])
        SELECT u.[id], e.[designation_id], e.[branch_id]
        FROM [core].[app_user] u
        JOIN [core].[employee] e ON e.[id] = u.[employee_id]
        WHERE NOT EXISTS (SELECT 1 FROM [core].[access_review] r WHERE r.[app_user_id] = u.[id]);
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS [core].[access_review];")
