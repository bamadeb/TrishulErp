"""Add encrypted Aadhaar and PAN columns on TrishulDev.

alembic_version is not updated. Idempotent. Refuses every database except TrishulDev.

    uv run --no-sync python -m scripts.apply_employee_identity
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

MIGRATION = BACKEND / "migrations" / "versions" / "20261221_0090_employee_identity.py"


def main() -> None:
    spec = importlib.util.spec_from_file_location("migration_0090", MIGRATION)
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
        columns = connection.execute(
            text(
                """
                SELECT COLUMN_NAME, CHARACTER_MAXIMUM_LENGTH
                FROM INFORMATION_SCHEMA.COLUMNS
                WHERE TABLE_SCHEMA = 'hr' AND TABLE_NAME = 'employee_profile'
                  AND COLUMN_NAME IN ('pan', 'aadhaar_number', 'aadhaar_hash', 'pan_hash')
                ORDER BY COLUMN_NAME
                """
            )
        ).all()
        print("columns", [(row[0], row[1]) for row in columns], flush=True)


if __name__ == "__main__":
    main()
