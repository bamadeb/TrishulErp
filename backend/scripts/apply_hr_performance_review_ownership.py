"""Add manager evaluation columns on TrishulDev. Idempotent.

Does not change submitted employee assessments, goals, or ratings.

    .venv\\Scripts\\python.exe -m scripts.apply_hr_performance_review_ownership
"""

from __future__ import annotations

import sys
from pathlib import Path

from sqlalchemy import text

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "src"))

from scripts.apply_reporting_assignment_close import _engine  # noqa: E402

SQL = (BACKEND.parent / "database" / "37_hr_performance_review_ownership.sql").read_text(encoding="utf-8")


def main() -> None:
    engine = _engine()
    with engine.begin() as connection:
        name = connection.execute(text("SELECT DB_NAME()")).scalar()
        print(f"database {name}", flush=True)
        if name != "TrishulDev":
            raise SystemExit("Refusing to change the schema because this is not TrishulDev.")
        connection.execute(text(SQL))
        print("manager review ownership columns applied", flush=True)


if __name__ == "__main__":
    main()
