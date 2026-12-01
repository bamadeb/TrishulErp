"""All Indian states and union territories with their GST state codes (core.state).

Only Odisha (21) was loaded, so a GSTIN, customer or supplier of any other state could not be recorded and
inter-state supplies (IGST) could not be told apart. Adds every state / UT the GST portal uses, matched by
gst_state_code: rows that exist (Odisha) are left as they are. Codes 25 (old Daman and Diu) and 28 (old Andhra
Pradesh) are retired by GSTN and not added; 97 is the portal's "Other Territory". Re-runnable.

Revision ID: 0060_gst_states
Revises: 0059_acc_foundations
Created: 2026-12-01
"""

from alembic import op

revision = "0060_gst_states"
down_revision = "0059_acc_foundations"
branch_labels = None
depends_on = None

# (GST state code, name, union territory)
STATES = (
    ("01", "Jammu and Kashmir", True),
    ("02", "Himachal Pradesh", False),
    ("03", "Punjab", False),
    ("04", "Chandigarh", True),
    ("05", "Uttarakhand", False),
    ("06", "Haryana", False),
    ("07", "Delhi", True),
    ("08", "Rajasthan", False),
    ("09", "Uttar Pradesh", False),
    ("10", "Bihar", False),
    ("11", "Sikkim", False),
    ("12", "Arunachal Pradesh", False),
    ("13", "Nagaland", False),
    ("14", "Manipur", False),
    ("15", "Mizoram", False),
    ("16", "Tripura", False),
    ("17", "Meghalaya", False),
    ("18", "Assam", False),
    ("19", "West Bengal", False),
    ("20", "Jharkhand", False),
    ("21", "Odisha", False),
    ("22", "Chhattisgarh", False),
    ("23", "Madhya Pradesh", False),
    ("24", "Gujarat", False),
    ("26", "Dadra and Nagar Haveli and Daman and Diu", True),
    ("27", "Maharashtra", False),
    ("29", "Karnataka", False),
    ("30", "Goa", False),
    ("31", "Lakshadweep", True),
    ("32", "Kerala", False),
    ("33", "Tamil Nadu", False),
    ("34", "Puducherry", True),
    ("35", "Andaman and Nicobar Islands", True),
    ("36", "Telangana", False),
    ("37", "Andhra Pradesh", False),
    ("38", "Ladakh", True),
    ("97", "Other Territory", True),
)


def upgrade() -> None:
    for code, name, union_territory in STATES:
        op.execute(f"""
            IF NOT EXISTS (SELECT 1 FROM [core].[state] WHERE [gst_state_code] = N'{code}')
                INSERT INTO [core].[state] ([gst_state_code], [name], [is_union_territory])
                VALUES (N'{code}', N'{name}', {1 if union_territory else 0});
        """)  # noqa: S608 - fixed text


def downgrade() -> None:
    # Reference data only: states may already be used by branches, customers, suppliers, invoices (place of
    # supply) and GSTINs, so they are left in place.
    pass
