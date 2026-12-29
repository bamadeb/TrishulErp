"""HR: TA rates per company (client point 43).

  * hr.tada_rate   one row per company: own-bike and own-car rate per km. Until a company has a row, bike
                   trips use the 2.50 default and car trips have no rate (as before).

Today's single rate pair (the TA-RATE-BIKE / TA-RATE-CAR rows in hr.vehicle) is copied to every company, so
amounts do not change on the day this runs. The old rows are left in place and are no longer read.
Re-runnable.

Revision ID: 0092_tada_company_rates
Revises: 0091_machine_insurance_finance
Created: 2026-12-22
"""

from alembic import op

revision = "0092_tada_company_rates"
down_revision = "0091_machine_insurance_finance"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        IF OBJECT_ID(N'[hr].[tada_rate]', N'U') IS NULL
        CREATE TABLE [hr].[tada_rate] (
            [id] BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT [PK_hr_tada_rate] PRIMARY KEY,
            [company_id] BIGINT NOT NULL,
            [bike_per_km] DECIMAL(6, 2) NULL,
            [car_per_km] DECIMAL(6, 2) NULL,
            [created_at] DATETIME2(0) NOT NULL CONSTRAINT [DF_hr_tada_rate_created_at] DEFAULT (SYSUTCDATETIME()),
            [created_by_user_id] BIGINT NULL,
            [updated_at] DATETIME2(0) NULL,
            [updated_by_user_id] BIGINT NULL,
            [row_version] ROWVERSION NOT NULL,
            CONSTRAINT [FK_hr_tada_rate_company_id] FOREIGN KEY ([company_id]) REFERENCES [core].[company] ([id]),
            CONSTRAINT [UQ_hr_tada_rate_company] UNIQUE ([company_id]),
            CONSTRAINT [CK_hr_tada_rate_amounts]
                CHECK (([bike_per_km] IS NULL OR [bike_per_km] >= 0) AND ([car_per_km] IS NULL OR [car_per_km] >= 0))
        )
    """)
    op.execute("""
        INSERT INTO [hr].[tada_rate] ([company_id], [bike_per_km], [car_per_km])
        SELECT c.[id], bike.[rate_per_km], car.[rate_per_km]
        FROM [core].[company] c
        OUTER APPLY (SELECT TOP 1 v.[rate_per_km] FROM [hr].[vehicle] v
                     WHERE v.[registration_number] = N'TA-RATE-BIKE' ORDER BY v.[id]) bike
        OUTER APPLY (SELECT TOP 1 v.[rate_per_km] FROM [hr].[vehicle] v
                     WHERE v.[registration_number] = N'TA-RATE-CAR' ORDER BY v.[id]) car
        WHERE (bike.[rate_per_km] IS NOT NULL OR car.[rate_per_km] IS NOT NULL)
          AND NOT EXISTS (SELECT 1 FROM [hr].[tada_rate] t WHERE t.[company_id] = c.[id])
    """)


def downgrade() -> None:
    op.execute("IF OBJECT_ID(N'[hr].[tada_rate]', N'U') IS NOT NULL DROP TABLE [hr].[tada_rate]")
