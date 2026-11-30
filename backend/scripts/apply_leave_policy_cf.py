"""Add carry_forward_max and pro_rata on hr.leave_policy_line (migration 0056).

Alembic_version is left alone (multi-head / missing revisions on TrishulDev). Uses the
migration login when TRISHUL_MIGRATION_DB_SECRET_ID is set. Idempotent; TrishulDev only.

    uv run --no-sync python scripts/apply_leave_policy_cf.py
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from sqlalchemy import text

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "src"))

from scripts.apply_reporting_assignment_close import _engine  # noqa: E402

MIGRATION = BACKEND / "migrations" / "versions" / "20261127_0056_leave_policy_carry_forward_max.py"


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
        if connection.execute(text("SELECT OBJECT_ID(N'hr.leave_policy_line', N'U')")).scalar() is None:
            raise SystemExit("hr.leave_policy_line does not exist.")
        cf = connection.execute(text("SELECT COL_LENGTH(N'hr.leave_policy_line', N'carry_forward_max')")).scalar()
        pr = connection.execute(text("SELECT COL_LENGTH(N'hr.leave_policy_line', N'pro_rata')")).scalar()
        if cf is not None and pr is not None:
            print("columns already present; refreshing seed values only", flush=True)
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
        print(
            "after",
            connection.execute(
                text(
                    """
                    SELECT COL_LENGTH(N'hr.leave_policy_line', N'carry_forward_max'),
                           COL_LENGTH(N'hr.leave_policy_line', N'pro_rata')
                    """
                )
            ).one(),
            flush=True,
        )
    engine.dispose()
    print("leave_policy_line carry_forward_max/pro_rata applied", flush=True)


if __name__ == "__main__":
    main()
