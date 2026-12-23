"""Create employee transfer tables and permission codes on TrishulDev.

Refuses every database except TrishulDev. Does not update alembic_version.

    .venv\\Scripts\\python.exe -m scripts.apply_employee_transfer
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

MIGRATION = BACKEND / "migrations" / "versions" / "20261223_0098_employee_transfer.py"


def main() -> None:
    spec = importlib.util.spec_from_file_location("migration_0098", MIGRATION)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    engine = _engine()
    with engine.begin() as connection:
        name = connection.execute(text("SELECT DB_NAME()")).scalar()
        print(f"database {name}", flush=True)
        if name != "TrishulDev":
            raise SystemExit("Refusing to change the schema because this is not TrishulDev.")
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
        tables = connection.execute(
            text("SELECT COUNT(*) FROM sys.tables WHERE schema_id = SCHEMA_ID(N'hr') AND name LIKE N'employee_transfer%'")
        ).scalar()
        print("transfer_tables", tables, flush=True)


if __name__ == "__main__":
    main()
