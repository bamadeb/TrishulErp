"""Suggested role per job title, seven unused titles deactivated, role descriptions filled in.

Runs migration 0106's own upgrade() and leaves alembic_version alone. Idempotent. Refuses every database
except TrishulDev, and rolls back if any user role or role permission would change.

    uv run --no-sync python -m scripts.apply_job_title_access
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from sqlalchemy import Connection, text

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "src"))

from scripts.apply_reporting_assignment_close import _engine  # noqa: E402

MIGRATION = BACKEND / "migrations" / "versions" / "20261229_0106_job_title_access.py"


def _access(connection: Connection) -> tuple[list[tuple[object, ...]], list[tuple[object, ...]]]:
    """Every user role and role permission, to prove the change leaves access as it was."""
    users = connection.execute(
        text("SELECT app_user_id, role_id, branch_id, is_active FROM core.user_role ORDER BY id")
    ).all()
    grants = connection.execute(
        text("SELECT role_id, permission_id, is_active FROM core.role_permission ORDER BY id")
    ).all()
    return [tuple(row) for row in users], [tuple(row) for row in grants]


def main() -> None:
    spec = importlib.util.spec_from_file_location("migration_0106", MIGRATION)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    with _engine().begin() as connection:
        name = connection.execute(text("SELECT DB_NAME()")).scalar()
        print(f"database {name}", flush=True)
        if name != "TrishulDev":
            raise SystemExit("Refusing to change job titles because this is not TrishulDev.")
        before = _access(connection)
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
        if _access(connection) != before:
            raise SystemExit("User roles or role permissions changed; everything was rolled back.")
        print(f"access unchanged: {len(before[0])} user roles, {len(before[1])} role permissions")
        for title, access, role in connection.execute(
            text(
                """
                SELECT d.name, a.access, r.name FROM core.designation_access a
                JOIN hr.designation d ON d.id = a.designation_id
                LEFT JOIN core.role r ON r.id = a.role_id ORDER BY r.name, d.name
                """
            )
        ):
            print(f"  {title}: {role or access}")
        inactive = connection.scalars(text("SELECT name FROM hr.designation WHERE is_active = 0 ORDER BY name")).all()
        print(f"inactive titles: {', '.join(inactive)}")
        blank = connection.scalar(text("SELECT COUNT(*) FROM core.role WHERE description IS NULL"))
        print(f"roles without a description: {blank}")


if __name__ == "__main__":
    main()
