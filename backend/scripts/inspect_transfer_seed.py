"""Confirm sample transfer rows on TrishulDev. Does not change data."""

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
        rows = connection.execute(
            text(
                """
                SELECT t.transfer_no, e.employee_code, e.first_name, e.last_name,
                       t.transfer_type, t.status, t.stage, t.effective_date
                FROM hr.employee_transfer t
                JOIN core.employee e ON e.id = t.employee_id
                ORDER BY t.transfer_no
                """
            )
        ).all()
        print("transfers", len(rows), flush=True)
        for row in rows:
            print(
                row.transfer_no,
                row.employee_code,
                row.first_name,
                row.last_name or "",
                row.transfer_type,
                row.status,
                row.stage,
                row.effective_date,
                flush=True,
            )


if __name__ == "__main__":
    main()
