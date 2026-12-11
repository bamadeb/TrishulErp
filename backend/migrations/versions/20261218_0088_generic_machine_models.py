"""Pre-Sales: one "any model" entry per product line, for leads that name a kind of machine, not a model.

The client's lead list says BHL, Wheel loader, Mini excavator: a kind of machine. A lead needs a model before it can be
qualified, so these four generic entries (Tata Hitachi) let it be qualified and become a deal; the salesperson can pick
the exact model later. They are ordinary machine models with the codes ANY-BHL, ANY-WL, ANY-MINI and ANY-EXC. Re-runnable.

Revision ID: 0088_generic_machine_models
Revises: 0087_lead_lost_reason
Created: 2026-12-18
"""

from alembic import op

revision = "0088_generic_machine_models"
down_revision = "0087_lead_lost_reason"
branch_labels = None
depends_on = None

_GENERIC = (
    ("ANY-BHL", "BHL (any backhoe loader)", "Backhoe loader"),
    ("ANY-WL", "Wheel loader (any)", "Wheel loader"),
    ("ANY-MINI", "Mini excavator (any)", "Mini excavator"),
    ("ANY-EXC", "Excavator (any)", "Excavator"),
)


def upgrade() -> None:
    for code, name, product_line in _GENERIC:
        op.execute(f"""
            INSERT INTO [core].[machine_model] ([model_code], [model_name], [product_line], [principal_id])
            SELECT N'{code}', N'{name}', N'{product_line}', p.[id]
            FROM [core].[principal] p
            WHERE p.[code] = N'TATA_HITACHI'
              AND NOT EXISTS (SELECT 1 FROM [core].[machine_model] m WHERE m.[model_code] = N'{code}')
        """)  # noqa: S608


def downgrade() -> None:
    op.execute("""
        DELETE m FROM [core].[machine_model] m
        WHERE m.[model_code] IN (N'ANY-BHL', N'ANY-WL', N'ANY-MINI', N'ANY-EXC')
          AND NOT EXISTS (SELECT 1 FROM [pre].[lead] l WHERE l.[interested_model_id] = m.[id])
          AND NOT EXISTS (SELECT 1 FROM [pre].[opportunity] o WHERE o.[machine_model_id] = m.[id])
          AND NOT EXISTS (SELECT 1 FROM [pre].[opportunity_item] i WHERE i.[machine_model_id] = m.[id])
    """)
