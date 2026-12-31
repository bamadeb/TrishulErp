"""Apply KRA Master schema on TrishulDev. Idempotent.

Does not insert KRAs, KPIs, employees, or scorecard rows.
Does not change existing KPI names or weightages.
Run only after approval.

    .venv\\Scripts\\python.exe -m scripts.apply_hr_performance_kra
"""

from __future__ import annotations

import sys
from pathlib import Path

from sqlalchemy import text

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "src"))
sys.path.insert(0, str(BACKEND))

from scripts.apply_reporting_assignment_close import _engine  # noqa: E402

SQL = (BACKEND.parent / "database" / "40_hr_performance_kra.sql").read_text(encoding="utf-8")


def main() -> None:
    engine = _engine()
    with engine.begin() as connection:
        name = connection.execute(text("SELECT DB_NAME()")).scalar()
        print(f"database {name}", flush=True)
        if name != "TrishulDev":
            raise SystemExit("Refusing to change the schema because this is not TrishulDev.")
        connection.execute(text(SQL))
        kra_table = connection.execute(text("SELECT OBJECT_ID(N'hr.performance_kra', N'U')")).scalar()
        kra_column = connection.execute(text("SELECT COL_LENGTH(N'hr.performance_rating_config', N'kra_id')")).scalar()
        kpis = connection.execute(
            text(
                """
                SELECT id, code, name, kra_id, weight
                FROM hr.performance_rating_config
                WHERE kind = N'kpi'
                ORDER BY id
                """
            )
        ).mappings()
        print(f"kra_table {kra_table} kra_id_column {kra_column}", flush=True)
        print("kpis", [dict(row) for row in kpis], flush=True)


if __name__ == "__main__":
    main()
