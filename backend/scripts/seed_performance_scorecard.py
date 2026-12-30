"""Create scorecard masters and calculate results from existing appraisal records.

Does not change FY 2025-26 actuals, ratings or approvals.
Does not copy FY 2025-26 actuals into FY 2026-27.
Refuses every database except TrishulDev.

    .venv\\Scripts\\python.exe -m scripts.seed_performance_scorecard
"""

from __future__ import annotations

import sys
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import Session

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "src"))

from scripts.apply_reporting_assignment_close import _engine  # noqa: E402
from trishul_api.auth.users import CurrentUser
from trishul_api.modules.hr.performance.service import PerformanceService


def _actor() -> CurrentUser:
    return CurrentUser(
        id=1,
        employee_id=None,
        username="scorecard",
        display_name="Scorecard",
        email=None,
        default_branch_id=None,
        roles=frozenset({"HR"}),
        permissions=frozenset({
            "hr.performance.view",
            "hr.performance.manage",
            "hr.performance.configure",
        }),
        branch_ids=None,
        principal_ids=None,
    )


def main() -> None:
    engine = _engine()
    with engine.connect() as connection:
        name = connection.execute(text("SELECT DB_NAME()")).scalar()
        print(f"database {name}", flush=True)
        if name != "TrishulDev":
            raise SystemExit("Refusing to seed scorecards because this is not TrishulDev.")
        cycles = connection.execute(text("SELECT id, name, financial_year, status FROM hr.performance_cycle ORDER BY id")).mappings().all()
        members = connection.execute(
            text(
                """
                SELECT m.id, c.financial_year
                FROM hr.performance_cycle_employee m
                JOIN hr.performance_cycle c ON c.id = m.cycle_id
                """
            )
        ).mappings().all()

    with Session(engine) as session:
        service = PerformanceService(session)
        actor = _actor()
        for cycle in cycles:
            scorecard_id = service._ensure_scorecard(int(cycle["id"]), actor.id)
            print(f"scorecard {scorecard_id} cycle {cycle['id']} {cycle['name']}", flush=True)
        session.commit()
        calculated = 0
        skipped = 0
        for member in members:
            if member["financial_year"] == "2026-27":
                skipped += 1
                continue
            service._store_scorecard(int(member["id"]), actor.id, "Calculated from stored appraisal records")
            calculated += 1
        session.commit()
        print(f"calculated {calculated} skipped current-year {skipped}", flush=True)


if __name__ == "__main__":
    main()
