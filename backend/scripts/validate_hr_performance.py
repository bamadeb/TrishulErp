"""Validate seeded HR performance records on TrishulDev. Read only."""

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
            "hr.performance.self",
            "hr.performance.review",
            "hr.performance.approve",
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

        checks = {
            "cycles": "SELECT COUNT(*) FROM hr.performance_cycle",
            "members": "SELECT COUNT(*) FROM hr.performance_cycle_employee",
            "goals": "SELECT COUNT(*) FROM hr.performance_goal_assignment",
            "kpis": "SELECT COUNT(*) FROM hr.performance_goal_kpi",
            "self": "SELECT COUNT(*) FROM hr.performance_self_review",
            "manager": "SELECT COUNT(*) FROM hr.performance_manager_review",
            "hod": "SELECT COUNT(*) FROM hr.performance_hod_review",
            "calibration": "SELECT COUNT(*) FROM hr.performance_calibration",
            "approval": "SELECT COUNT(*) FROM hr.performance_approval",
            "letters": "SELECT COUNT(*) FROM hr.performance_appraisal_letter",
            "training": "SELECT COUNT(*) FROM hr.performance_development_plan",
            "library": "SELECT COUNT(*) FROM hr.performance_goal",
        }
        for label, sql in checks.items():
            print(label, connection.execute(text(sql)).scalar(), flush=True)

        print("stages", flush=True)
        for row in connection.execute(
            text(
                """
                SELECT c.name, m.stage, COUNT(*) AS n
                FROM hr.performance_cycle_employee m
                JOIN hr.performance_cycle c ON c.id = m.cycle_id
                GROUP BY c.name, m.stage
                ORDER BY c.name, m.stage
                """
            )
        ).mappings():
            print(dict(row), flush=True)

        bad_employees = connection.execute(
            text(
                """
                SELECT COUNT(*) FROM hr.performance_cycle_employee m
                WHERE NOT EXISTS (SELECT 1 FROM core.employee e WHERE e.id = m.employee_id)
                """
            )
        ).scalar()
        print("orphan members", bad_employees, flush=True)

        weight_gaps = connection.execute(
            text(
                """
                SELECT COUNT(*) FROM (
                    SELECT cycle_employee_id, SUM(weightage) AS total
                    FROM hr.performance_goal_assignment
                    WHERE CHARINDEX(N'[DEV-SEED]', description) = 1
                    GROUP BY cycle_employee_id
                    HAVING ABS(SUM(weightage) - 100) > 0.01
                ) gaps
                """
            )
        ).scalar()
        print("seed goal weight gaps", weight_gaps, flush=True)

        kpi_gaps = connection.execute(
            text(
                """
                SELECT COUNT(*) FROM (
                    SELECT assignment_id, SUM(weightage) AS total
                    FROM hr.performance_goal_kpi
                    WHERE CHARINDEX(N'[DEV-SEED]', description) = 1
                    GROUP BY assignment_id
                    HAVING ABS(SUM(weightage) - 100) > 0.01
                ) gaps
                """
            )
        ).scalar()
        print("seed kpi weight gaps", kpi_gaps, flush=True)

        manager_mismatch = connection.execute(
            text(
                """
                SELECT COUNT(*)
                FROM hr.performance_manager_review r
                JOIN hr.performance_cycle_employee m ON m.id = r.cycle_employee_id
                JOIN core.employee e ON e.id = m.employee_id
                WHERE CHARINDEX(N'[DEV-SEED]', r.comments) = 1
                  AND ISNULL(r.reviewer_employee_id, 0) <> ISNULL(e.reporting_manager_id, 0)
                """
            )
        ).scalar()
        print("manager mismatches", manager_mismatch, flush=True)

        hod_mismatch = connection.execute(
            text(
                """
                SELECT COUNT(*)
                FROM hr.performance_hod_review r
                JOIN hr.performance_cycle_employee m ON m.id = r.cycle_employee_id
                JOIN core.employee e ON e.id = m.employee_id
                LEFT JOIN hr.department d ON d.id = e.department_id
                WHERE CHARINDEX(N'[DEV-SEED]', r.comments) = 1
                  AND ISNULL(r.reviewer_employee_id, 0) <> ISNULL(d.head_employee_id, 0)
                """
            )
        ).scalar()
        print("hod mismatches", hod_mismatch, flush=True)

        letters_without_approval = connection.execute(
            text(
                """
                SELECT COUNT(*)
                FROM hr.performance_appraisal_letter l
                WHERE CHARINDEX(N'[DEV-SEED]', l.body) = 1
                  AND NOT EXISTS (
                    SELECT 1 FROM hr.performance_approval a
                    WHERE a.cycle_employee_id = l.cycle_employee_id AND a.decision = N'Approved'
                  )
                """
            )
        ).scalar()
        print("letters without approval", letters_without_approval, flush=True)

        calibration_missing_reason = connection.execute(
            text(
                """
                SELECT COUNT(*) FROM hr.performance_calibration
                WHERE original_rating <> adjusted_rating AND (reason IS NULL OR LTRIM(RTRIM(reason)) = N'')
                """
            )
        ).scalar()
        print("calibration missing reason", calibration_missing_reason, flush=True)

        protected = connection.execute(
            text(
                """
                SELECT e.employee_code, a.name, a.weightage
                FROM hr.performance_goal_assignment a
                JOIN hr.performance_cycle_employee m ON m.id = a.cycle_employee_id
                JOIN core.employee e ON e.id = m.employee_id
                WHERE a.description IS NULL OR CHARINDEX(N'[DEV-SEED]', a.description) <> 1
                """
            )
        ).mappings().all()
        print("protected goals", [dict(row) for row in protected], flush=True)

        codes = connection.execute(
            text(
                """
                SELECT e.employee_code
                FROM hr.performance_cycle_employee m
                JOIN core.employee e ON e.id = m.employee_id
                JOIN hr.performance_cycle c ON c.id = m.cycle_id
                WHERE c.name = N'Annual Performance Appraisal 2026-27'
                ORDER BY e.employee_code
                """
            )
        ).scalars().all()
        print("annual employee codes", ", ".join(codes), flush=True)

    with Session(engine) as session:
        service = PerformanceService(session)
        actor = _actor()
        dashboard = service.dashboard(actor, {"cycleId": None, "departmentId": None})
        print("dashboard kpis", {key: dashboard["kpis"].get(key) for key in (
            "totalEligible", "employeesEvaluated", "selfPending", "managerPending", "hodPending",
            "approvalPending", "averageScore", "goalAchievement", "completionPercent",
        )}, flush=True)
        print("rating distribution", dashboard["kpis"].get("ratingDistribution"), flush=True)
        reports = service.reports(actor, {"cycleId": None, "departmentId": None, "designationId": None, "search": None})
        print("report sections", {key: len(rows) for key, rows in reports.items()}, flush=True)
        employees = service.employees(actor, {"cycleId": None, "departmentId": None, "stage": "MANAGER", "page": 1, "pageSize": 25})
        print("manager stage rows", employees["total"], flush=True)
        settings = service.settings(actor)
        print("settings", len(settings["items"]), flush=True)


if __name__ == "__main__":
    main()
