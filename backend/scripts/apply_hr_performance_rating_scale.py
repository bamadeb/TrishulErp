"""Restore official rating-scale bands on TrishulDev. Idempotent.

Does not change employee assessments, goals, or manager ratings.

    .venv\\Scripts\\python.exe -m scripts.apply_hr_performance_rating_scale
"""

from __future__ import annotations

import sys
from pathlib import Path

from sqlalchemy import text

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "src"))
sys.path.insert(0, str(BACKEND))

from scripts.apply_reporting_assignment_close import _engine  # noqa: E402

SQL = (BACKEND.parent / "database" / "38_hr_performance_rating_scale.sql").read_text(encoding="utf-8")


def main() -> None:
    engine = _engine()
    with engine.begin() as connection:
        name = connection.execute(text("SELECT DB_NAME()")).scalar()
        print(f"database {name}", flush=True)
        if name != "TrishulDev":
            raise SystemExit("Refusing to change the schema because this is not TrishulDev.")
        connection.execute(text(SQL))
        bands = connection.execute(
            text("SELECT code, name, min_score, max_score FROM hr.performance_rating_config WHERE kind = N'band' ORDER BY sort_order")
        ).mappings()
        for row in bands:
            print(dict(row), flush=True)


if __name__ == "__main__":
    main()
