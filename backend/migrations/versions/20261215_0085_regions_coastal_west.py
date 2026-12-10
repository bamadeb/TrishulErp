"""Regions: two fixed regions, Coastal and West, each a dealer grouping of warehouses and the branches they supply.

core.region and core.branch.region_id already exist (0023) and hold three sample regions. This makes them the dealer
tier:

    core.region.warehouse_id   becomes nullable: a region has many warehouses, so the column is no longer used
    COASTAL, WEST              keep their ids and codes, lose the "SAMPLE:" names
    SOUTH                      deactivated (never deleted); its branches fall under their supplying warehouse's region
    core.branch.region_id      set from the supplying warehouse for every branch that has one

The warehouse is the single source of truth: a warehouse's own region_id is left as it is (Bhubaneswar is Coastal,
Jharsuguda and Barbil are West), and a branch takes the region of the warehouse that supplies it. This is the temporary
mapping; the client's final one is a few warehouse moves on PUT /core/warehouses/{id}/region, with no migration. The
head office keeps the region it has. Re-running is safe: it only realigns branches with their warehouse.

Revision ID: 0085_regions_coastal_west
Revises: 0084_sales_team_lead_role
Created: 2026-12-15
"""

from alembic import op

revision = "0085_regions_coastal_west"
down_revision = "0084_sales_team_lead_role"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        IF EXISTS (SELECT 1 FROM sys.columns WHERE object_id = OBJECT_ID(N'[core].[region]')
                   AND name = N'warehouse_id' AND is_nullable = 0)
            ALTER TABLE [core].[region] ALTER COLUMN [warehouse_id] BIGINT NULL;
    """)
    op.execute("""
        UPDATE [core].[region] SET [name] = N'Coastal Region', [warehouse_id] = NULL WHERE [code] = N'COASTAL';
        UPDATE [core].[region] SET [name] = N'Western Region', [warehouse_id] = NULL WHERE [code] = N'WEST';
        UPDATE [core].[region] SET [warehouse_id] = NULL WHERE [code] = N'SOUTH';
    """)
    # A warehouse still in SOUTH, or in no region, goes to Coastal (none today).
    op.execute("""
        UPDATE w SET w.[region_id] = (SELECT [id] FROM [core].[region] WHERE [code] = N'COASTAL')
        FROM [core].[branch] w
        WHERE w.[branch_type] = N'Warehouse'
          AND (w.[region_id] IS NULL OR w.[region_id] = (SELECT [id] FROM [core].[region] WHERE [code] = N'SOUTH'));
    """)
    # Every branch takes its supplying warehouse's region.
    op.execute("""
        UPDATE b SET b.[region_id] = w.[region_id]
        FROM [core].[branch] b
        JOIN [core].[branch] w ON w.[id] = b.[parent_warehouse_id] AND w.[branch_type] = N'Warehouse'
        WHERE b.[branch_type] <> N'Warehouse' AND ISNULL(b.[region_id], 0) <> ISNULL(w.[region_id], 0);
    """)
    op.execute("""
        UPDATE [core].[region] SET [is_active] = 0
        WHERE [code] = N'SOUTH'
          AND NOT EXISTS (SELECT 1 FROM [core].[branch] WHERE [region_id] = [core].[region].[id]);
    """)


def downgrade() -> None:
    """Brings SOUTH back and the sample names; branches stay where they are (the old split is not recoverable)."""
    op.execute("""
        UPDATE [core].[region] SET [is_active] = 1 WHERE [code] = N'SOUTH';
        UPDATE [core].[region] SET [name] = N'SAMPLE: Coastal and north-east' WHERE [code] = N'COASTAL';
        UPDATE [core].[region] SET [name] = N'SAMPLE: Western and central' WHERE [code] = N'WEST';
    """)
