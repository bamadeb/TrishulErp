"""Add exit-reason, rehire eligibility, and rehire-request tables on TrishulDev.

Refuses every database except TrishulDev. Does not update alembic_version.

    .venv\\Scripts\\python.exe -m scripts.apply_former_employees
"""

from __future__ import annotations

import sys
from pathlib import Path

from sqlalchemy import text

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "src"))

from scripts.apply_reporting_assignment_close import _engine  # noqa: E402

SQL = (BACKEND.parent / "database" / "23_former_employees.sql").read_text(encoding="utf-8")
WORKFLOW = (BACKEND.parent / "database" / "24_rehire_workflow.sql").read_text(encoding="utf-8")
PENDING = (BACKEND.parent / "database" / "25_rehire_pending_with.sql").read_text(encoding="utf-8")
APPROVER = (BACKEND.parent / "database" / "26_rehire_approver_user.sql").read_text(encoding="utf-8")
REPAIR = (BACKEND.parent / "database" / "27_rehire_activation_repair.sql").read_text(encoding="utf-8")


def main() -> None:
    engine = _engine()
    with engine.begin() as connection:
        name = connection.execute(text("SELECT DB_NAME()")).scalar()
        print(f"database {name}", flush=True)
        if name != "TrishulDev":
            raise SystemExit("Refusing to change the schema because this is not TrishulDev.")
        connection.execute(text(SQL))
        connection.execute(text(WORKFLOW))
        connection.execute(text(PENDING))
        connection.execute(text(APPROVER))
        connection.execute(text(REPAIR))
        reasons = connection.execute(text("SELECT code, default_rehire_eligible FROM hr.exit_reason ORDER BY id")).all()
        print("exit_reasons", [(row[0], bool(row[1])) for row in reasons], flush=True)
        pending = connection.execute(text("SELECT COUNT(*) FROM hr.rehire_request")).scalar()
        print("rehire_requests", pending, flush=True)


if __name__ == "__main__":
    main()
