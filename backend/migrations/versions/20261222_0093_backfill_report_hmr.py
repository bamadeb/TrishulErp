"""Service: hour-meter readings from service reports already submitted (client points 68 + 69).

From now on a submitted service report adds its HMR reading to core.machine_meter_reading and, if it is the
latest, to the machine (core.machine_unit.current_hmr), which drives the maintenance schedule. This copies the
readings of reports submitted before that, timed at the report's submission, and then sets each machine's
current HMR from its latest reading. No schema change. Re-runnable: a call's reading is added only once.

Revision ID: 0093_backfill_report_hmr
Revises: 0092_tada_company_rates
Created: 2026-12-22
"""

from alembic import op

revision = "0093_backfill_report_hmr"
down_revision = "0092_tada_company_rates"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        INSERT INTO [core].[machine_meter_reading]
            ([machine_unit_id], [reading_hmr], [reading_at], [source], [service_call_id],
             [recorded_by_user_id], [created_by_user_id])
        SELECT c.[machine_unit_id], r.[hmr_reading], r.[submitted_at], N'Service report', c.[id],
               r.[created_by_user_id], r.[created_by_user_id]
        FROM [svc].[service_report] r
        JOIN [svc].[service_visit] v ON v.[id] = r.[service_visit_id]
        JOIN [svc].[service_call] c ON c.[id] = v.[service_call_id]
        WHERE r.[submitted_at] IS NOT NULL
          AND r.[hmr_reading] IS NOT NULL
          AND c.[machine_unit_id] IS NOT NULL
          AND NOT EXISTS (
              SELECT 1 FROM [core].[machine_meter_reading] m
              WHERE m.[service_call_id] = c.[id] AND m.[reading_hmr] = r.[hmr_reading] AND m.[is_active] = 1
          )
    """)
    op.execute("""
        WITH latest AS (
            SELECT [machine_unit_id], [reading_hmr], [reading_at],
                   ROW_NUMBER() OVER (PARTITION BY [machine_unit_id] ORDER BY [reading_at] DESC, [id] DESC) AS rn
            FROM [core].[machine_meter_reading]
            WHERE [is_active] = 1
        )
        UPDATE u
        SET u.[current_hmr] = l.[reading_hmr], u.[hmr_updated_at] = l.[reading_at]
        FROM [core].[machine_unit] u
        JOIN latest l ON l.[machine_unit_id] = u.[id] AND l.rn = 1
        WHERE u.[hmr_updated_at] IS NULL OR u.[hmr_updated_at] < l.[reading_at]
    """)


def downgrade() -> None:
    # The readings are real data once copied; nothing to undo.
    pass
