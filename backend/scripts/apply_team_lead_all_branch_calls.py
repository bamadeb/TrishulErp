"""Let Service Team Leads see every call in their branches (switches svc.call.view on for TEAM_LEAD).

alembic_version is not in step with this repo, so this runs the migration's own
upgrade() and leaves alembic_version alone. Idempotent. Refuses every database
except TrishulDev.

    uv run --no-sync python -m scripts.apply_team_lead_all_branch_calls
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

MIGRATION = BACKEND / "migrations" / "versions" / "20261230_0109_team_lead_all_branch_calls.py"


def main() -> None:
    spec = importlib.util.spec_from_file_location("migration_0109", MIGRATION)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    with _engine().begin() as connection:
        name = connection.execute(text("SELECT DB_NAME()")).scalar()
        print(f"database {name}", flush=True)
        if name != "TrishulDev":
            raise SystemExit("Refusing to change permissions because this is not TrishulDev.")
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
        roles = connection.scalars(
            text(
                """
                SELECT r.code
                FROM core.role_permission rp
                JOIN core.role r ON r.id = rp.role_id
                JOIN core.permission p ON p.id = rp.permission_id
                WHERE p.code = N'svc.call.view' AND rp.is_active = 1
                ORDER BY r.code
                """
            )
        ).all()
        print(f"svc.call.view held by {', '.join(roles)}", flush=True)


if __name__ == "__main__":
    main()
