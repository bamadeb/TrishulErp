"""Backup HR performance tables on TrishulDev before year-wise data changes.

Creates snapshot tables once. Refuses every database except TrishulDev.

    .venv\\Scripts\\python.exe -m scripts.backup_hr_performance
"""

from __future__ import annotations

import sys
from pathlib import Path

from sqlalchemy import text

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "src"))

from scripts.apply_reporting_assignment_close import _engine  # noqa: E402

TABLES = (
    "performance_cycle",
    "performance_cycle_stage",
    "performance_cycle_scope",
    "performance_cycle_employee",
    "performance_cycle_audit",
    "performance_goal",
    "performance_goal_assignment",
    "performance_goal_kpi",
    "performance_goal_history",
    "performance_goal_confirmation",
    "performance_self_review",
    "performance_manager_review",
    "performance_hod_review",
    "performance_calibration",
    "performance_approval",
    "performance_increment_recommendation",
    "performance_appraisal_letter",
    "performance_development_plan",
    "performance_workflow_history",
    "performance_rating_config",
)
SUFFIX = "bak_fy_20261223"


def main() -> None:
    engine = _engine()
    with engine.begin() as connection:
        name = connection.execute(text("SELECT DB_NAME()")).scalar()
        print(f"database {name}", flush=True)
        if name != "TrishulDev":
            raise SystemExit("Refusing to back up performance data because this is not TrishulDev.")
        for table in TABLES:
            backup = f"{table}_{SUFFIX}"
            exists = connection.execute(text("SELECT OBJECT_ID(:name, N'U')"), {"name": f"hr.{backup}"}).scalar()
            if exists:
                count = connection.execute(text(f"SELECT COUNT(*) FROM hr.[{backup}]")).scalar()
                print(f"kept {backup} {count}", flush=True)
                continue
            connection.execute(text(f"SELECT * INTO hr.[{backup}] FROM hr.[{table}]"))
            count = connection.execute(text(f"SELECT COUNT(*) FROM hr.[{backup}]")).scalar()
            print(f"backed up {backup} {count}", flush=True)


if __name__ == "__main__":
    main()
