"""Adds the "Can take service calls" setting to job titles, turned on for the four Service Engineer titles.

Runs migration 0108's own upgrade() and leaves alembic_version alone. Idempotent. Refuses every database
except TrishulDev. The first run rolls back unless exactly the employees with those titles are offered.

    uv run --no-sync python -m scripts.apply_can_take_service_calls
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

MIGRATION = BACKEND / "migrations" / "versions" / "20261229_0108_can_take_service_calls.py"
ENGINEERS = """
    SELECT e.id FROM core.employee e JOIN hr.designation d ON d.id = e.designation_id
    WHERE e.is_active = 1 AND {condition} ORDER BY e.id
"""


def main() -> None:
    spec = importlib.util.spec_from_file_location("migration_0108", MIGRATION)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    with _engine().begin() as connection:
        name = connection.execute(text("SELECT DB_NAME()")).scalar()
        print(f"database {name}", flush=True)
        if name != "TrishulDev":
            raise SystemExit("Refusing to change job titles because this is not TrishulDev.")
        column = text("SELECT COL_LENGTH(N'hr.designation', N'can_take_service_calls')")
        first_run = connection.scalar(column) is None
        codes = ", ".join(f"N'{code}'" for code in migration.TITLES)
        expected = connection.scalars(text(ENGINEERS.format(condition=f"d.code IN ({codes})"))).all()
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
        after = connection.scalars(text(ENGINEERS.format(condition="d.can_take_service_calls = 1"))).all()
        if first_run and after != expected:
            raise SystemExit("The engineer list is not the expected one; everything was rolled back.")
        print(f"engineers offered: {len(after)}, with the four titles: {len(expected)}")
        titles = connection.scalars(text("SELECT name FROM hr.designation WHERE can_take_service_calls = 1")).all()
        print(f"titles that can take service calls: {', '.join(titles)}")


if __name__ == "__main__":
    main()
