"""Job titles: a "Can take service calls" setting instead of the fixed Service Engineer check.

hr.designation.can_take_service_calls decides whose name is offered as the engineer of a service call, a
machine or a contract. It is turned on for Service Engineer (the only title offered before) and, as decided
on 2026-12-29, for Sr., Jr. and Asst. Service Engineer. A title is matched by its code.
Re-running leaves settings changed since then alone.

Must be applied before the code that reads the column is deployed.
Applied by scripts/apply_can_take_service_calls.py; alembic_version is not updated. Re-runnable.

Revision ID: 0108_can_take_service_calls
Revises: 0107_access_review
Created: 2026-12-29
"""

from alembic import op

revision = "0108_can_take_service_calls"
down_revision = "0107_access_review"
branch_labels = None
depends_on = None


TITLES = ("SERVICE_ENG", "SRSE", "JRSE", "ASSE")


def upgrade() -> None:
    codes = ", ".join(f"N''{code}''" for code in TITLES)  # quotes doubled: inside the EXEC string
    # EXEC: the UPDATE must be compiled after the column exists. One batch, so it only runs with the ADD.
    op.execute(
        f"""
        IF COL_LENGTH(N'hr.designation', N'can_take_service_calls') IS NULL
        BEGIN
            ALTER TABLE [hr].[designation] ADD [can_take_service_calls] BIT NOT NULL
                CONSTRAINT [DF_hr_designation_can_take_service_calls] DEFAULT 0;
            EXEC(N'UPDATE [hr].[designation] SET [can_take_service_calls] = 1 WHERE [code] IN ({codes});');
        END
        """  # noqa: S608 - fixed text
    )


def downgrade() -> None:
    op.execute(
        """
        IF COL_LENGTH(N'hr.designation', N'can_take_service_calls') IS NOT NULL
        BEGIN
            ALTER TABLE [hr].[designation] DROP CONSTRAINT [DF_hr_designation_can_take_service_calls];
            ALTER TABLE [hr].[designation] DROP COLUMN [can_take_service_calls];
        END
        """
    )
