"""Store per-year carry-forward max and FIXED pro-rata flag on leave policy lines.

Entitlement rules belong on the policy line, not on leave_type. Existing leave_type.carry_forward_max
values are copied into matching policy lines once, then leave balances continue to use the policy.

Revision ID: 0056_leave_policy_cf
Revises: 0055_batch_scan
Created: 2026-11-27
"""

from alembic import op

revision = "0056_leave_policy_cf"
down_revision = "0055_batch_scan"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        IF COL_LENGTH(N'hr.leave_policy_line', N'carry_forward_max') IS NULL
            ALTER TABLE hr.leave_policy_line ADD carry_forward_max NUMERIC(6, 1) NULL;
    """)
    op.execute("""
        IF COL_LENGTH(N'hr.leave_policy_line', N'pro_rata') IS NULL
            ALTER TABLE hr.leave_policy_line ADD pro_rata BIT NOT NULL
                CONSTRAINT DF_hr_leave_policy_line_pro_rata DEFAULT 1;
    """)
    # Seed carry-forward max from the leave type where the policy line already allows carry-forward.
    op.execute("""
        UPDATE line
        SET carry_forward_max = type.carry_forward_max
        FROM hr.leave_policy_line AS line
        INNER JOIN hr.leave_type AS type ON type.id = line.leave_type_id
        WHERE line.carry_forward = 1
          AND line.carry_forward_max IS NULL
          AND type.carry_forward_max IS NOT NULL;
    """)
    # Casual leave stays pro-rata; annual/company FIXED lines with carry-forward default to full entitlement.
    op.execute("""
        UPDATE line
        SET pro_rata = 0
        FROM hr.leave_policy_line AS line
        INNER JOIN hr.leave_type AS type ON type.id = line.leave_type_id
        WHERE line.calculation_method = N'FIXED'
          AND type.code IN (N'AL', N'EL');
    """)


def downgrade() -> None:
    op.execute("""
        IF COL_LENGTH(N'hr.leave_policy_line', N'pro_rata') IS NOT NULL
        BEGIN
            DECLARE @df sysname;
            SELECT @df = dc.name
            FROM sys.default_constraints AS dc
            INNER JOIN sys.columns AS c ON c.default_object_id = dc.object_id
            INNER JOIN sys.tables AS t ON t.object_id = c.object_id
            INNER JOIN sys.schemas AS s ON s.schema_id = t.schema_id
            WHERE s.name = N'hr' AND t.name = N'leave_policy_line' AND c.name = N'pro_rata';
            IF @df IS NOT NULL EXEC(N'ALTER TABLE hr.leave_policy_line DROP CONSTRAINT [' + @df + N']');
            ALTER TABLE hr.leave_policy_line DROP COLUMN pro_rata;
        END
    """)
    op.execute("""
        IF COL_LENGTH(N'hr.leave_policy_line', N'carry_forward_max') IS NOT NULL
            ALTER TABLE hr.leave_policy_line DROP COLUMN carry_forward_max;
    """)
