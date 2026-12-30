"""Validate Balanced Scorecard integration on TrishulDev. Read only."""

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
        username="validator",
        display_name="Validator",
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
            raise SystemExit("Refusing to read because this is not TrishulDev.")
        print("scorecards", flush=True)
        for row in connection.execute(
            text(
                """
                SELECT s.id, s.cycle_id, s.name, s.status, c.financial_year,
                       (SELECT SUM(weight) FROM hr.performance_scorecard_perspective p WHERE p.scorecard_id = s.id) AS weight_total
                FROM hr.performance_scorecard s
                JOIN hr.performance_cycle c ON c.id = s.cycle_id
                ORDER BY s.id
                """
            )
        ).mappings():
            print(dict(row), flush=True)
        print("results by year", flush=True)
        for row in connection.execute(
            text(
                """
                SELECT c.financial_year, COUNT(*) AS n, AVG(r.overall_score) AS average_score
                FROM hr.performance_scorecard_result r
                JOIN hr.performance_cycle_employee m ON m.id = r.cycle_employee_id
                JOIN hr.performance_cycle c ON c.id = m.cycle_id
                GROUP BY c.financial_year
                """
            )
        ).mappings():
            print(dict(row), flush=True)
        print("fy2025 closed", connection.execute(text(
            "SELECT COUNT(*) FROM hr.performance_cycle_employee m JOIN hr.performance_cycle c ON c.id = m.cycle_id WHERE c.id = 6 AND m.stage = N'CLOSED' AND m.final_score IS NOT NULL"
        )).scalar(), flush=True)
        print("fy2026 results", connection.execute(text(
            "SELECT COUNT(*) FROM hr.performance_scorecard_result r JOIN hr.performance_cycle_employee m ON m.id = r.cycle_employee_id WHERE m.cycle_id = 2"
        )).scalar(), flush=True)
        print("fy2026 actual goals", connection.execute(text(
            """
            SELECT COUNT(*) FROM hr.performance_goal_assignment a
            JOIN hr.performance_cycle_employee m ON m.id = a.cycle_employee_id
            WHERE m.cycle_id = 2 AND a.actual_value IS NOT NULL
            """
        )).scalar(), flush=True)
        print("kpi actuals", connection.execute(text("SELECT COUNT(*) FROM hr.performance_goal_kpi WHERE actual_value IS NOT NULL")).scalar(), flush=True)
        print("history", connection.execute(text("SELECT COUNT(*) FROM hr.performance_scorecard_history")).scalar(), flush=True)

    with Session(engine) as session:
        service = PerformanceService(session)
        actor = _actor()
        cards = service.scorecards(actor, {"cycleId": 6})
        print("api scorecards 2025", len(cards["items"]), cards["items"][0]["perspectives"] if cards["items"] else [], flush=True)
        kpis = service.kpi_board(actor, {"cycleId": 6, "departmentId": None, "designationId": None, "search": None})
        print("api kpis 2025", kpis["total"], flush=True)
        dashboard = service.dashboard(actor, {"cycleId": 6, "departmentId": None})
        print("dashboard scorecard", {
            "averageScorecard": dashboard["kpis"].get("averageScorecard"),
            "kpiAchievement": dashboard["kpis"].get("kpiAchievement"),
            "objectiveCompletion": dashboard["kpis"].get("objectiveCompletion"),
            "perspectives": dashboard["kpis"].get("balancedScorecard"),
        }, flush=True)
        reports = service.reports(actor, {"cycleId": 6, "departmentId": None, "designationId": None, "search": None})
        print("report scorecard rows", len(reports.get("employeeScorecard") or []), len(reports.get("departmentScorecard") or []), flush=True)
        employees = service.employees(actor, {"cycleId": 6, "departmentId": None, "stage": None, "page": 1, "pageSize": 5})
        first = (employees.get("items") or [{}])[0]
        print("employee scorecard fields", {key: first.get(key) for key in ("employeeCode", "overallScore", "scorecardStatus", "financialScore")}, flush=True)
        if first.get("id"):
            detail = service.detail(actor, int(first["id"]))
            card = detail.get("scorecard") or {}
            print("detail scorecard", {key: card.get(key) for key in ("overallScore", "rating", "status", "kpiAchievement", "objectiveAchievement")}, flush=True)
        current = service.dashboard(actor, {"cycleId": 2, "departmentId": None})
        print("dashboard 2026 averageScorecard", current["kpis"].get("averageScorecard"), flush=True)


if __name__ == "__main__":
    main()
