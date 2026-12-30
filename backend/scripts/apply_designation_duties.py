"""Add the table for duties per job title (migration 0112). Shows the result; saves only with --apply.

    uv run --no-sync python -m scripts.apply_designation_duties            # dry run
    uv run --no-sync python -m scripts.apply_designation_duties --apply

alembic_version is not in step with this repo, so this runs the migration's own upgrade() and leaves
alembic_version alone. Refuses every database except TrishulDev.
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
from pathlib import Path

from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from sqlalchemy import Connection, text

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "src"))

from scripts.apply_reporting_assignment_close import _engine  # noqa: E402

MIGRATION = BACKEND / "migrations" / "versions" / "20261230_0112_designation_duties.py"


def _exists(connection: Connection) -> bool:
    return connection.execute(text("SELECT OBJECT_ID(N'hr.designation_duty', N'U')")).scalar() is not None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="save the change")
    options = parser.parse_args()
    spec = importlib.util.spec_from_file_location("designation_duties", MIGRATION)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    with _engine().connect() as connection, connection.begin() as transaction:
        name = connection.execute(text("SELECT DB_NAME()")).scalar()
        print(f"database {name}", flush=True)
        if name != "TrishulDev":
            raise SystemExit("Refusing to change the tables because this is not TrishulDev.")
        print(f"hr.designation_duty before: {'exists' if _exists(connection) else 'missing'}")
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
        print(f"hr.designation_duty after: {'exists' if _exists(connection) else 'missing'}")
        if options.apply:
            transaction.commit()
            print("saved")
        else:
            transaction.rollback()
            print("dry run: nothing saved")


if __name__ == "__main__":
    main()
