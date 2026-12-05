"""Pre-Sales phase 1 (permissions, LEAD number series, lead sources, constraints, indexes): migration
0069_presales_phase1, applied directly.

alembic_version is not in step with this repo, so `alembic upgrade head` cannot run. This runs the migration's own
upgrade() in one transaction and leaves alembic_version alone, like the other apply_* scripts. It is idempotent
(every statement is guarded) and refuses every database except TrishulDev.

    uv run --no-sync python -m scripts.apply_presales_phase1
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

MIGRATION = BACKEND / "migrations" / "versions" / "20261204_0069_presales_phase1.py"


def main() -> None:
    spec = importlib.util.spec_from_file_location("migration_0069", MIGRATION)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    engine = _engine()
    with engine.begin() as connection:
        name = connection.execute(text("SELECT DB_NAME()")).scalar()
        print(f"database {name}", flush=True)
        if name != "TrishulDev":
            raise SystemExit("Refusing to change the schema because this is not TrishulDev.")
        if connection.execute(text("SELECT OBJECT_ID(N'pre.lead')")).scalar() is None:
            raise SystemExit("pre.lead does not exist; run database/06_phase5_presales.sql first.")
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
        for label, sql in (
            ("pre permissions", "SELECT COUNT(*) FROM core.permission WHERE code LIKE N'pre.%'"),
            ("LEAD series", "SELECT COUNT(*) FROM core.number_series WHERE document_type = N'LEAD'"),
            ("lead sources", "SELECT COUNT(*) FROM pre.lead_source"),
            (
                "pre.lead checks",
                "SELECT COUNT(*) FROM sys.check_constraints WHERE parent_object_id = OBJECT_ID(N'pre.lead')",
            ),
        ):
            print(label, connection.execute(text(sql)).scalar())


if __name__ == "__main__":
    main()
