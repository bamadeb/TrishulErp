"""Inventory gap closure: migrations 0061_adjustment_approval, 0062_transfer_in_transit and
0063_returns_batches_landed_cost, applied directly.

The database's alembic_version table is not in step with this repo (it names revisions from other branches),
so `alembic upgrade heads` cannot run. This runs each migration's own upgrade() in one transaction and leaves
alembic_version alone, like the other apply_* scripts. Each step is skipped when its first column already
exists; every database except TrishulDev is refused.

    uv run --no-sync python -m scripts.apply_inventory_gaps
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

VERSIONS = BACKEND / "migrations" / "versions"
STEPS = (
    ("20261201_0061_adjustment_approval.py", "inv.stock_adjustment", "decided_at"),
    ("20261201_0062_transfer_in_transit.py", "inv.stock_transfer", "received_by_user_id"),
    ("20261201_0063_returns_batches_landed_cost.py", "inv.stock_lot", "batch_no"),
)


def _load(file_name: str):  # noqa: ANN202 - a migration module
    spec = importlib.util.spec_from_file_location(file_name.removesuffix(".py"), VERSIONS / file_name)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main() -> None:
    engine = _engine()
    with engine.begin() as connection:
        name = connection.execute(text("SELECT DB_NAME()")).scalar()
        print(f"database {name}", flush=True)
        if name != "TrishulDev":
            raise SystemExit("Refusing to change the schema because this is not TrishulDev.")
        if connection.execute(text("SELECT COL_LENGTH(N'inv.serial_batch', N'stock_lot_id')")).scalar() is None:
            raise SystemExit("Apply 0056 first: scripts.apply_inventory_completion.")
        for file_name, table, column in STEPS:
            if connection.execute(text(f"SELECT COL_LENGTH(N'{table}', N'{column}')")).scalar() is not None:
                print(f"{file_name}: {table}.{column} already exists; skipped.")
                continue
            with Operations.context(MigrationContext.configure(connection)):
                _load(file_name).upgrade()
            print(f"{file_name}: applied.", flush=True)
        checks = {
            "approval limit": "SELECT setting_value FROM core.system_setting "
            "WHERE setting_key = N'INV_ADJUSTMENT_APPROVAL_LIMIT' AND company_id IS NULL",
            "TRANSFER_RETURN movement": "SELECT COUNT(*) FROM inv.movement_type WHERE code = N'TRANSFER_RETURN'",
            "credit note series": "SELECT COUNT(*) FROM core.number_series WHERE document_type = N'SALES_CREDIT_NOTE'",
            "cost_layer gone": "SELECT CASE WHEN OBJECT_ID(N'inv.cost_layer') IS NULL THEN 1 ELSE 0 END",
            "grn.other_charges": "SELECT COL_LENGTH(N'pur.grn', N'other_charges')",
        }
        for label, sql in checks.items():
            print(f"{label}: {connection.execute(text(sql)).scalar()}")
        grants = connection.execute(
            text("""
                SELECT p.code, STRING_AGG(r.code, ', ') WITHIN GROUP (ORDER BY r.code)
                FROM core.permission p
                LEFT JOIN core.role_permission rp ON rp.permission_id = p.id
                LEFT JOIN core.role r ON r.id = rp.role_id
                WHERE p.code IN (N'inv.adjustment.approve', N'sal.credit_note.manage')
                GROUP BY p.code ORDER BY p.code
            """)
        ).all()
        for code, roles in grants:
            print(f"{code}: {roles or '(no roles)'}")
    engine.dispose()


if __name__ == "__main__":
    main()
