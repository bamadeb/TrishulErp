"""Inspect scorecard-related schema and counts on TrishulDev. Read only."""

from __future__ import annotations

import sys
from pathlib import Path

from sqlalchemy import text

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "src"))

from scripts.apply_reporting_assignment_close import _engine  # noqa: E402


def main() -> None:
    engine = _engine()
    with engine.connect() as connection:
        name = connection.execute(text("SELECT DB_NAME()")).scalar()
        print(f"database {name}", flush=True)
        if name != "TrishulDev":
            raise SystemExit("Refusing to read because this is not TrishulDev.")
        print("tables", flush=True)
        for row in connection.execute(
            text(
                """
                SELECT name FROM sys.tables
                WHERE schema_id = SCHEMA_ID(N'hr') AND name LIKE N'performance_%'
                ORDER BY name
                """
            )
        ):
            print(row.name, flush=True)
        for table in ("performance_goal_assignment", "performance_goal_kpi", "performance_rating_config"):
            print(f"columns {table}", flush=True)
            for row in connection.execute(
                text(
                    """
                    SELECT c.name FROM sys.columns c
                    WHERE c.object_id = OBJECT_ID(:name)
                    ORDER BY c.column_id
                    """
                ),
                {"name": f"hr.{table}"},
            ):
                print(row.name, flush=True)
        print("perspectives", flush=True)
        for row in connection.execute(
            text("SELECT code, name, weight FROM hr.performance_rating_config WHERE kind = N'perspective' ORDER BY sort_order")
        ).mappings():
            print(dict(row), flush=True)
        print("goal perspectives", flush=True)
        for row in connection.execute(
            text(
                """
                SELECT c.financial_year, ISNULL(a.perspective, N'Unassigned') AS perspective, COUNT(*) AS n,
                       SUM(CASE WHEN a.actual_value IS NOT NULL THEN 1 ELSE 0 END) AS with_actual
                FROM hr.performance_goal_assignment a
                JOIN hr.performance_cycle_employee m ON m.id = a.cycle_employee_id
                JOIN hr.performance_cycle c ON c.id = m.cycle_id
                GROUP BY c.financial_year, a.perspective
                """
            )
        ).mappings():
            print(dict(row), flush=True)
        print("kpi actuals", connection.execute(text("SELECT COUNT(*) FROM hr.performance_goal_kpi WHERE actual_value IS NOT NULL")).scalar(), flush=True)
        print("cycles", flush=True)
        for row in connection.execute(text("SELECT id, name, financial_year, status FROM hr.performance_cycle ORDER BY id")).mappings():
            print(dict(row), flush=True)


if __name__ == "__main__":
    main()
