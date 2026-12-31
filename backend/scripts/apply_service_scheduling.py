"""Prepare the database for service scheduling (migrations 0113 and 0114). Shows the result; saves only with --apply.

    uv run --no-sync python -m scripts.apply_service_scheduling --database TrishulTest            # dry run
    uv run --no-sync python -m scripts.apply_service_scheduling --database TrishulTest --apply

--database must be the database the settings connect to, so it is never changed by mistake: TrishulDev is shared
with the live Karma app. A dry run also locks the tables until it is rolled back. alembic_version is not in step
with this repo, so this runs the migrations' own upgrade() and leaves alembic_version alone.
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
from pathlib import Path
from types import ModuleType

from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from sqlalchemy import Connection, text

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "src"))

from scripts.apply_reporting_assignment_close import _engine  # noqa: E402

VERSIONS = BACKEND / "migrations" / "versions"
MIGRATIONS = ("20261230_0113_service_scheduling", "20261231_0114_service_reminders")

STATE = text("""
    SELECT (SELECT COUNT(*) FROM sys.columns WHERE [object_id] = OBJECT_ID(N'svc.planned_service')) AS [columns],
           (SELECT COUNT(*) FROM sys.indexes
            WHERE [object_id] = OBJECT_ID(N'svc.planned_service') AND [name] LIKE N'UX[_]%') AS unique_indexes,
           (SELECT COUNT(*) FROM [svc].[planned_service]) AS [rows],
           (SELECT COUNT(*) FROM [core].[role_permission] rp
            JOIN [core].[permission] p ON p.[id] = rp.[permission_id]
            WHERE p.[code] LIKE N'svc.schedule.%') AS grants,
           (SELECT COUNT(*) FROM [core].[alert_rule] WHERE [code] = N'SVC_SCHEDULE_DUE') AS reminder_rules
""")


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, VERSIONS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _state(connection: Connection) -> str:
    return ", ".join(f"{name} {value}" for name, value in connection.execute(STATE).mappings().one().items())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--database", required=True, help="the database you mean to change")
    parser.add_argument("--apply", action="store_true", help="save the change")
    options = parser.parse_args()
    migrations = [_load(name) for name in MIGRATIONS]

    with _engine().connect() as connection, connection.begin() as transaction:
        name = connection.execute(text("SELECT DB_NAME()")).scalar()
        print(f"database {name}", flush=True)
        if name != options.database:
            raise SystemExit(f"Nothing changed: the settings connect to {name}, not {options.database}.")
        print(f"before: {_state(connection)}")
        with Operations.context(MigrationContext.configure(connection)):
            for migration in migrations:
                migration.upgrade()
        print(f"after: {_state(connection)}")
        if options.apply:
            transaction.commit()
            print("saved")
        else:
            transaction.rollback()
            print("dry run: nothing saved")


if __name__ == "__main__":
    main()
