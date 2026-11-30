"""Inventory completion (serial numbers, reservations, stock issues, defective returns, delivery challans,
movement classes, reorder alerts): migration 0056_inventory_completion, applied directly.

The database's alembic_version table is not in step with this repo (it names revisions from other branches),
so `alembic upgrade heads` cannot run. This runs the migration's own upgrade() in one transaction and leaves
alembic_version alone, like the other apply_* scripts. It does nothing if inv.serial_batch.stock_lot_id already
exists, and refuses every database except TrishulDev.

    uv run --no-sync python -m scripts.apply_inventory_completion
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from sqlalchemy import text

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "src"))

from scripts.apply_reporting_assignment_close import _engine  # noqa: E402

MIGRATION = BACKEND / "migrations" / "versions" / "20261130_0056_inventory_completion.py"


def main() -> None:
    spec = importlib.util.spec_from_file_location("migration_0056", MIGRATION)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    engine = _engine()
    with engine.begin() as connection:
        name = connection.execute(text("SELECT DB_NAME()")).scalar()
        print(f"database {name}", flush=True)
        if name != "TrishulDev":
            raise SystemExit("Refusing to change the schema because this is not TrishulDev.")
        if connection.execute(text("SELECT OBJECT_ID(N'inv.stock_count_bin')")).scalar() is None:
            raise SystemExit("Apply 0054 first: scripts.apply_stock_counts.")
        if connection.execute(text("SELECT COL_LENGTH(N'inv.serial_batch', N'stock_lot_id')")).scalar() is not None:
            print("inv.serial_batch.stock_lot_id already exists; nothing to do.")
            return
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
        print(
            "movement classes:",
            connection.execute(text("SELECT code FROM inv.movement_class ORDER BY code")).scalars().all(),
        )
        print(
            "series added:",
            connection.execute(
                text("""
                    SELECT document_type, COUNT(*) FROM core.number_series
                    WHERE document_type IN (N'STOCK_ISSUE', N'DEFECTIVE_RETURN', N'DELIVERY_CHALLAN')
                    GROUP BY document_type ORDER BY document_type
                """)
            ).all(),
        )
        grants = connection.execute(
            text("""
                SELECT p.code, STRING_AGG(r.code, ', ') WITHIN GROUP (ORDER BY r.code)
                FROM core.permission p
                LEFT JOIN core.role_permission rp ON rp.permission_id = p.id
                LEFT JOIN core.role r ON r.id = rp.role_id
                WHERE p.code IN (N'inv.reservation.manage', N'inv.stock.issue', N'inv.defective.manage')
                GROUP BY p.code ORDER BY p.code
            """)
        ).all()
        for code, roles in grants:
            print(f"{code}: {roles or '(no roles)'}")
    engine.dispose()


if __name__ == "__main__":
    main()
