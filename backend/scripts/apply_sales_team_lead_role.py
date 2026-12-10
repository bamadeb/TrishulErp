"""Add the Sales Team Lead role and designation: migration 0084_sales_team_lead_role, applied directly.

alembic_version is not in step with this repo, so this runs the migration's own upgrade() and leaves alembic_version
alone, like the other apply_* scripts. Idempotent. Refuses every database except TrishulDev.

    uv run --no-sync python -m scripts.apply_sales_team_lead_role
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

MIGRATION = BACKEND / "migrations" / "versions" / "20261214_0084_sales_team_lead_role.py"


def main() -> None:
    spec = importlib.util.spec_from_file_location("migration_0084", MIGRATION)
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
        granted = connection.execute(
            text(
                "SELECT COUNT(*) FROM core.role_permission rp JOIN core.role r ON r.id = rp.role_id "
                "WHERE r.code = N'SALES_TEAM_LEAD' AND rp.is_active = 1"
            )
        ).scalar()
        print(f"SALES_TEAM_LEAD permissions {granted} of {len(migration._PERMISSIONS)}")
        designation = connection.execute(
            text("SELECT id, name FROM hr.designation WHERE code = N'SALES_TEAM_LEAD'")
        ).first()
        print(f"designation {tuple(designation) if designation else None}")


if __name__ == "__main__":
    main()
