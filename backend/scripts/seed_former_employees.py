"""Insert six sample former employees on TrishulDev.

Refuses every other database. Idempotent. Does not print personal contact values.

    .venv\\Scripts\\python.exe -m scripts.seed_former_employees
"""

from __future__ import annotations

import sys
from pathlib import Path

from sqlalchemy import text

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "src"))

from scripts.apply_reporting_assignment_close import _engine  # noqa: E402

SQL = (BACKEND.parent / "database" / "21_seed_former_employees.sql").read_text(encoding="utf-8")
VERIFY = """
SELECT e.employee_code,
       e.first_name + N' ' + ISNULL(e.last_name, N'') AS employee_name,
       d.name AS department_name,
       g.name AS designation_name,
       e.date_of_joining,
       e.date_of_exit AS last_working_date,
       e.status,
       e.is_active,
       h.event_type AS exit_reason,
       CAST(h.created_at AS DATE) AS exit_recorded_on,
       h.remarks
FROM core.employee e
JOIN hr.employment_history h
  ON h.employee_id = e.id
 AND h.is_active = 1
 AND h.event_type IN (N'Resigned', N'Terminated', N'Retired')
LEFT JOIN hr.department d ON d.id = e.department_id
LEFT JOIN hr.designation g ON g.id = e.designation_id
WHERE e.employee_code IN (N'TT0101', N'TT0102', N'TT0103', N'TT0104', N'TT0105', N'TT0106')
ORDER BY e.employee_code
"""


def main() -> None:
    engine = _engine()
    with engine.begin() as connection:
        name = connection.execute(text("SELECT DB_NAME()")).scalar()
        print(f"database {name}", flush=True)
        if name != "TrishulDev":
            raise SystemExit("Refusing to insert sample former employees because this is not TrishulDev.")
        schema = (BACKEND.parent / "database" / "23_former_employees.sql").read_text(encoding="utf-8")
        connection.execute(text(schema))
        connection.execute(text(SQL))
        rows = connection.execute(text(VERIFY)).mappings().all()
        print("verified_rows", len(rows), flush=True)
        for row in rows:
            print(
                row["employee_code"],
                row["employee_name"],
                row["department_name"],
                row["designation_name"],
                row["date_of_joining"],
                row["last_working_date"],
                row["status"],
                "inactive" if not row["is_active"] else "active",
                row["exit_reason"],
                row["exit_recorded_on"],
                flush=True,
            )
        counts = connection.execute(
            text(
                """
                SELECT h.event_type, COUNT(*) AS n
                FROM core.employee e
                JOIN hr.employment_history h
                  ON h.employee_id = e.id
                 AND h.is_active = 1
                 AND h.event_type IN (N'Resigned', N'Terminated', N'Retired')
                WHERE e.employee_code IN (N'TT0101', N'TT0102', N'TT0103', N'TT0104', N'TT0105', N'TT0106')
                  AND e.status = N'Exited'
                  AND e.is_active = 0
                GROUP BY h.event_type
                ORDER BY h.event_type
                """
            )
        ).all()
        print("counts", {row[0]: row[1] for row in counts}, "total", sum(row[1] for row in counts), flush=True)


if __name__ == "__main__":
    main()
