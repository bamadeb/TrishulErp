# ruff: noqa: E501
"""Pre-Sales phase 6 (target and tracking permissions, the three pre-sales alert types and their starter rules):
migration 0072_presales_phase6, applied directly.

alembic_version is not in step with this repo, so `alembic upgrade head` cannot run. This runs the migration's own
upgrade() in one transaction and leaves alembic_version alone, like the other apply_* scripts. It is idempotent and
refuses every database except TrishulDev.

    uv run --no-sync python -m scripts.apply_presales_phase6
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

MIGRATION = BACKEND / "migrations" / "versions" / "20261207_0072_presales_phase6.py"


def main() -> None:
    spec = importlib.util.spec_from_file_location("migration_0072", MIGRATION)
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
            connection.execute(text("SELECT COUNT(*) FROM core.permission WHERE code = N'pre.advance.manage'")).scalar()
            == 0
        ):
            raise SystemExit("Apply phase 4 first: scripts.apply_presales_phase4.")
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
        for label, sql in (
            ("pre permissions", "SELECT COUNT(*) FROM core.permission WHERE code LIKE N'pre.%'"),
            ("pre alert rules", "SELECT COUNT(*) FROM core.alert_rule WHERE alert_type LIKE N'PRE[_]%'"),
            (
                "pre alert rule recipients",
                "SELECT COUNT(*) FROM core.alert_rule_recipient x JOIN core.alert_rule r ON r.id = x.alert_rule_id WHERE r.alert_type LIKE N'PRE[_]%'",
            ),
        ):
            print(label, connection.execute(text(sql)).scalar())


if __name__ == "__main__":
    main()
