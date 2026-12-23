"""Add the unique work-email index on TrishulDev.

alembic_version is not updated. Idempotent. Refuses every database except TrishulDev.
Does not print email addresses.

    .venv\\Scripts\\python.exe -m scripts.apply_employee_unique_email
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

MIGRATION = BACKEND / "migrations" / "versions" / "20261222_0092_employee_unique_email.py"


def main() -> None:
    spec = importlib.util.spec_from_file_location("migration_0092", MIGRATION)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    engine = _engine()
    with engine.begin() as connection:
        name = connection.execute(text("SELECT DB_NAME()")).scalar()
        print(f"database {name}", flush=True)
        if name != "TrishulDev":
            raise SystemExit("Refusing to change the schema because this is not TrishulDev.")
        duplicates = connection.execute(
            text(
                """
                SELECT e.employee_code
                FROM core.employee e
                INNER JOIN (
                    SELECT LOWER(LTRIM(RTRIM(email))) AS e
                    FROM core.employee
                    WHERE email IS NOT NULL AND LTRIM(RTRIM(email)) <> ''
                    GROUP BY LOWER(LTRIM(RTRIM(email)))
                    HAVING COUNT(*) > 1
                ) d ON LOWER(LTRIM(RTRIM(e.email))) = d.e
                ORDER BY e.employee_code
                """
            )
        ).scalars().all()
        if duplicates:
            print("duplicate_email_codes", list(duplicates), flush=True)
            raise SystemExit("Unique email index was not created because duplicate work emails already exist.")
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
        index = connection.execute(
            text(
                """
                SELECT name, filter_definition
                FROM sys.indexes
                WHERE name = N'UX_core_employee_email' AND object_id = OBJECT_ID(N'core.employee')
                """
            )
        ).one_or_none()
        print("index", None if index is None else (index[0], index[1]), flush=True)


if __name__ == "__main__":
    main()
