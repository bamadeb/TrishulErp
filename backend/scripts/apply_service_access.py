"""Apply the Service access permissions (migrations 0110 and 0111). Shows the change; saves only with --apply.

    uv run --no-sync python -m scripts.apply_service_access                      # step 1, dry run
    uv run --no-sync python -m scripts.apply_service_access --apply              # step 1: add
    uv run --no-sync python -m scripts.apply_service_access --tighten            # step 2, dry run
    uv run --no-sync python -m scripts.apply_service_access --tighten --apply    # step 2: remove

Step 1 goes in before the new API, step 2 after it. alembic_version is not in step with this repo, so this runs
the migrations' own upgrade() and leaves alembic_version alone. Refuses every database except TrishulDev.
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

VERSIONS = BACKEND / "migrations" / "versions"
STEP_1 = "20261230_0110_service_access_grants.py"
STEP_2 = "20261230_0111_service_access_tighten.py"


def _grants(connection: Connection) -> set[tuple[str, str]]:
    rows = connection.execute(
        text(
            """
            SELECT r.code, p.code
            FROM core.role_permission rp
            JOIN core.role r ON r.id = rp.role_id AND r.is_active = 1
            JOIN core.permission p ON p.id = rp.permission_id AND p.is_active = 1
            WHERE rp.is_active = 1
            """
        )
    )
    return {(role, code) for role, code in rows}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tighten", action="store_true", help="step 2: remove, once the new API is live")
    parser.add_argument("--apply", action="store_true", help="save the change")
    options = parser.parse_args()
    path = VERSIONS / (STEP_2 if options.tighten else STEP_1)
    spec = importlib.util.spec_from_file_location("service_access", path)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    with _engine().connect() as connection, connection.begin() as transaction:
        name = connection.execute(text("SELECT DB_NAME()")).scalar()
        print(f"database {name}", flush=True)
        if name != "TrishulDev":
            raise SystemExit("Refusing to change permissions because this is not TrishulDev.")
        before = _grants(connection)
        if options.tighten and ("SERVICE_ENGINEER", "svc.call.site.update") not in before:
            raise SystemExit("Run step 1 first.")
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
        after = _grants(connection)
        for sign, rows in (("+", after - before), ("-", before - after)):
            for role, code in sorted(rows):
                print(f"  {sign} {role}: {code}")
        if options.apply:
            transaction.commit()
            print("saved")
        else:
            transaction.rollback()
            print("dry run: nothing saved")


if __name__ == "__main__":
    main()
