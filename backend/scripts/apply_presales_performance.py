# ruff: noqa: E501
"""Pre-Sales phase 8 (task categories and types, rating criteria, ratings and their history, new activity columns):
migration 0073_presales_performance, applied directly.

alembic_version is not in step with this repo, so `alembic upgrade head` cannot run. This runs the migration's own
upgrade() in one transaction and leaves alembic_version alone, like the other apply_* scripts. It is idempotent and
refuses every database except TrishulDev.

    uv run --no-sync python -m scripts.apply_presales_performance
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

MIGRATION = BACKEND / "migrations" / "versions" / "20261208_0073_presales_performance.py"


def main() -> None:
    spec = importlib.util.spec_from_file_location("migration_0073", MIGRATION)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    engine = _engine()
    with engine.begin() as connection:
        name = connection.execute(text("SELECT DB_NAME()")).scalar()
        print(f"database {name}", flush=True)
        if name != "TrishulDev":
            raise SystemExit("Refusing to change the schema because this is not TrishulDev.")
        if (
            connection.execute(
                text("SELECT COUNT(*) FROM core.permission WHERE code = N'pre.tracking.view.team'")
            ).scalar()
            == 0
        ):
            raise SystemExit("Apply phase 6 first: scripts.apply_presales_phase6.")
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
        for label, sql in (
            ("task categories", "SELECT COUNT(*) FROM pre.task_category"),
            ("task types", "SELECT COUNT(*) FROM pre.task_type"),
            ("rating criteria", "SELECT COUNT(*) FROM pre.rating_criterion"),
            (
                "activity columns",
                "SELECT COUNT(*) FROM sys.columns WHERE object_id = OBJECT_ID(N'pre.sales_activity') AND name IN (N'task_type_id', N'priority', N'title')",
            ),
        ):
            print(label, connection.execute(text(sql)).scalar())


if __name__ == "__main__":
    main()
