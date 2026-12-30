"""Inspect appraisal cycles and year-wise record counts on TrishulDev. Read only."""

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

        print("cycles", flush=True)
        for row in connection.execute(
            text(
                """
                SELECT c.id, c.name, c.cycle_type, c.financial_year, c.period_start, c.period_end, c.status,
                       (SELECT COUNT(*) FROM hr.performance_cycle_employee m WHERE m.cycle_id = c.id) AS eligible,
                       (SELECT COUNT(*) FROM hr.performance_cycle_employee m WHERE m.cycle_id = c.id AND m.stage = N'CLOSED') AS closed
                FROM hr.performance_cycle c
                ORDER BY c.id
                """
            )
        ).mappings():
            print(dict(row), flush=True)

        print("members by cycle and stage", flush=True)
        for row in connection.execute(
            text(
                """
                SELECT c.financial_year, c.name, m.stage, COUNT(*) AS n,
                       SUM(CASE WHEN m.final_score IS NOT NULL THEN 1 ELSE 0 END) AS scored
                FROM hr.performance_cycle_employee m
                JOIN hr.performance_cycle c ON c.id = m.cycle_id
                GROUP BY c.financial_year, c.name, m.stage
                ORDER BY c.financial_year, m.stage
                """
            )
        ).mappings():
            print(dict(row), flush=True)

        print("2026-27 non-seed goals", flush=True)
        for row in connection.execute(
            text(
                """
                SELECT e.employee_code, a.name, a.weightage, a.description
                FROM hr.performance_goal_assignment a
                JOIN hr.performance_cycle_employee m ON m.id = a.cycle_employee_id
                JOIN hr.performance_cycle c ON c.id = m.cycle_id
                JOIN core.employee e ON e.id = m.employee_id
                WHERE c.financial_year = N'2026-27'
                  AND (a.description IS NULL OR CHARINDEX(N'[DEV-SEED]', a.description) <> 1)
                """
            )
        ).mappings():
            print(dict(row), flush=True)

        print("2026-27 seed vs non-seed reviews", flush=True)
        for label, sql in {
            "self_seed": "SELECT COUNT(*) FROM hr.performance_self_review r JOIN hr.performance_cycle_employee m ON m.id = r.cycle_employee_id JOIN hr.performance_cycle c ON c.id = m.cycle_id WHERE c.financial_year = N'2026-27' AND CHARINDEX(N'[DEV-SEED]', ISNULL(r.overall_comments, N'')) = 1",
            "self_other": "SELECT COUNT(*) FROM hr.performance_self_review r JOIN hr.performance_cycle_employee m ON m.id = r.cycle_employee_id JOIN hr.performance_cycle c ON c.id = m.cycle_id WHERE c.financial_year = N'2026-27' AND CHARINDEX(N'[DEV-SEED]', ISNULL(r.overall_comments, N'')) <> 1",
            "manager_seed": "SELECT COUNT(*) FROM hr.performance_manager_review r JOIN hr.performance_cycle_employee m ON m.id = r.cycle_employee_id JOIN hr.performance_cycle c ON c.id = m.cycle_id WHERE c.financial_year = N'2026-27' AND CHARINDEX(N'[DEV-SEED]', ISNULL(r.comments, N'')) = 1",
            "manager_other": "SELECT COUNT(*) FROM hr.performance_manager_review r JOIN hr.performance_cycle_employee m ON m.id = r.cycle_employee_id JOIN hr.performance_cycle c ON c.id = m.cycle_id WHERE c.financial_year = N'2026-27' AND CHARINDEX(N'[DEV-SEED]', ISNULL(r.comments, N'')) <> 1",
            "letters_seed": "SELECT COUNT(*) FROM hr.performance_appraisal_letter l JOIN hr.performance_cycle_employee m ON m.id = l.cycle_employee_id JOIN hr.performance_cycle c ON c.id = m.cycle_id WHERE c.financial_year = N'2026-27' AND CHARINDEX(N'[DEV-SEED]', l.body) = 1",
            "letters_other": "SELECT COUNT(*) FROM hr.performance_appraisal_letter l JOIN hr.performance_cycle_employee m ON m.id = l.cycle_employee_id JOIN hr.performance_cycle c ON c.id = m.cycle_id WHERE c.financial_year = N'2026-27' AND CHARINDEX(N'[DEV-SEED]', l.body) <> 1",
        }.items():
            print(label, connection.execute(text(sql)).scalar(), flush=True)

        print("active employees", connection.execute(text("SELECT COUNT(*) FROM core.employee WHERE status = N'Active'")).scalar(), flush=True)
        print("rating config kinds", flush=True)
        for row in connection.execute(text("SELECT kind, COUNT(*) AS n FROM hr.performance_rating_config GROUP BY kind ORDER BY kind")).mappings():
            print(dict(row), flush=True)

        print("goal assignment columns", flush=True)
        for row in connection.execute(
            text("SELECT c.name FROM sys.columns c WHERE c.object_id = OBJECT_ID(N'hr.performance_goal_assignment') ORDER BY c.column_id")
        ):
            print(row.name, flush=True)


if __name__ == "__main__":
    main()
