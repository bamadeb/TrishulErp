"""Allow Aadhaar, PAN, Educational and Experience on core.attachment.

Refuses every database except TrishulDev. Does not update alembic_version.

    .venv\\Scripts\\python.exe scripts/apply_employee_document_categories.py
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

MIGRATION = BACKEND / "migrations" / "versions" / "20261222_0091_employee_document_categories.py"


def main() -> None:
    spec = importlib.util.spec_from_file_location("migration_0091", MIGRATION)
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
        definition = connection.execute(
            text(
                "SELECT definition FROM sys.check_constraints "
                "WHERE name = 'CK_core_attachment_category'"
            )
        ).scalar()
        print(definition, flush=True)


if __name__ == "__main__":
    main()
