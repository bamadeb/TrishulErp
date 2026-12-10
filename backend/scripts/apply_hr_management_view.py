"""Register hr.management.view and grant it to current HR administrators.

alembic_version is not in step with this repo, so this runs the migration's own
upgrade() and leaves alembic_version alone. Idempotent. Refuses every database
except TrishulDev.

    uv run --no-sync python -m scripts.apply_hr_management_view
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

MIGRATION = BACKEND / "migrations" / "versions" / "20261212_0079_hr_management_view.py"


def main() -> None:
    spec = importlib.util.spec_from_file_location("migration_0079", MIGRATION)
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
        count = connection.execute(
            text("SELECT COUNT(*) FROM core.permission WHERE code = N'hr.management.view'")
        ).scalar()
        grants = connection.execute(
            text(
                """
                SELECT COUNT(*)
                FROM core.role_permission rp
                JOIN core.permission p ON p.id = rp.permission_id
                WHERE p.code = N'hr.management.view'
                """
            )
        ).scalar()
        print(f"permission rows {count}", flush=True)
        print(f"role grants {grants}", flush=True)


if __name__ == "__main__":
    main()
