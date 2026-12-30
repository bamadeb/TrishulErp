"""Apply department-wise Performance Settings masters on TrishulDev. Idempotent.

Does not create employees, assign goals, or invent ratings.

    .venv\\Scripts\\python.exe -m scripts.apply_hr_performance_department_masters
"""

from __future__ import annotations

import sys
from pathlib import Path

from sqlalchemy import text

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "src"))
sys.path.insert(0, str(BACKEND))

from scripts.apply_reporting_assignment_close import _engine  # noqa: E402

SQL = (BACKEND.parent / "database" / "39_hr_performance_department_masters.sql").read_text(encoding="utf-8")


def main() -> None:
    engine = _engine()
    with engine.begin() as connection:
        name = connection.execute(text("SELECT DB_NAME()")).scalar()
        print(f"database {name}", flush=True)
        if name != "TrishulDev":
            raise SystemExit("Refusing to change the schema because this is not TrishulDev.")
        connection.execute(text(SQL))
        weights = connection.execute(
            text(
                """
                SELECT code, name, weight
                FROM hr.performance_rating_config
                WHERE kind = N'weight'
                ORDER BY sort_order
                """
            )
        ).mappings()
        print("weights", [dict(row) for row in weights], flush=True)
        kpis = connection.execute(
            text(
                """
                SELECT id, name, department_id, category_id
                FROM hr.performance_rating_config
                WHERE kind = N'kpi'
                ORDER BY id
                """
            )
        ).mappings()
        print("kpis", [dict(row) for row in kpis], flush=True)
        connection.execute(
            text(
                """
                INSERT INTO hr.performance_cycle_weight (cycle_id, cycle_employee_id, code, name, weight)
                SELECT m.cycle_id, m.id, w.code, w.name, w.weight
                FROM hr.performance_cycle_employee m
                JOIN hr.performance_cycle c ON c.id = m.cycle_id AND c.status = N'Published'
                JOIN hr.performance_rating_config w ON w.kind = N'weight' AND w.is_active = 1
                WHERE NOT EXISTS (
                    SELECT 1 FROM hr.performance_cycle_weight s
                    WHERE s.cycle_id = m.cycle_id AND s.cycle_employee_id = m.id AND s.code = w.code
                )
                """
            )
        )
        snapped = connection.execute(text("SELECT COUNT(*) FROM hr.performance_cycle_weight")).scalar()
        print(f"cycle weight snapshots {snapped}", flush=True)


if __name__ == "__main__":
    main()
