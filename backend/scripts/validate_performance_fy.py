"""Validate FY 2025-26 completion and FY 2026-27 preservation on TrishulDev. Read only."""

from __future__ import annotations

import sys
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import Session

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "src"))

from scripts.apply_reporting_assignment_close import _engine  # noqa: E402
from trishul_api.auth.users import CurrentUser
from trishul_api.modules.hr.performance.scoring import goal_score, rating_name, weighted_score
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

        print("cycles", flush=True)
        for row in connection.execute(
            text(
                """
                SELECT c.id, c.name, c.cycle_type, c.financial_year, c.status,
                       (SELECT COUNT(*) FROM hr.performance_cycle_employee m WHERE m.cycle_id = c.id) AS eligible,
                       (SELECT COUNT(*) FROM hr.performance_cycle_employee m WHERE m.cycle_id = c.id AND m.stage = N'CLOSED') AS closed
                FROM hr.performance_cycle c
                ORDER BY c.id
                """
            )
        ).mappings():
            print(dict(row), flush=True)

        print("counts", flush=True)
        for label, sql in {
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
        }.items():
            print(label, connection.execute(text(sql)).scalar(), flush=True)

        incomplete = connection.execute(
            text(
                """
                SELECT COUNT(*)
                FROM hr.performance_cycle_employee m
                JOIN hr.performance_cycle c ON c.id = m.cycle_id
                WHERE c.name = N'Annual Performance Appraisal 2025-26'
                  AND (
                    m.stage <> N'CLOSED'
                    OR m.final_score IS NULL
                    OR NOT EXISTS (SELECT 1 FROM hr.performance_self_review s WHERE s.cycle_employee_id = m.id AND s.status = N'Submitted')
                    OR NOT EXISTS (SELECT 1 FROM hr.performance_manager_review r WHERE r.cycle_employee_id = m.id AND r.status = N'Submitted')
                    OR NOT EXISTS (SELECT 1 FROM hr.performance_hod_review h WHERE h.cycle_employee_id = m.id AND h.status = N'Submitted')
                    OR NOT EXISTS (SELECT 1 FROM hr.performance_calibration x WHERE x.cycle_employee_id = m.id)
                    OR NOT EXISTS (SELECT 1 FROM hr.performance_approval a WHERE a.cycle_employee_id = m.id AND a.decision = N'Approved')
                    OR NOT EXISTS (SELECT 1 FROM hr.performance_appraisal_letter l WHERE l.cycle_employee_id = m.id)
                  )
                """
            )
        ).scalar()
        print("fy2025 incomplete", incomplete, flush=True)

        generated_2627 = connection.execute(
            text(
                """
                SELECT
                  (SELECT COUNT(*) FROM hr.performance_self_review r JOIN hr.performance_cycle_employee m ON m.id = r.cycle_employee_id JOIN hr.performance_cycle c ON c.id = m.cycle_id WHERE c.financial_year = N'2026-27') AS self_reviews,
                  (SELECT COUNT(*) FROM hr.performance_manager_review r JOIN hr.performance_cycle_employee m ON m.id = r.cycle_employee_id JOIN hr.performance_cycle c ON c.id = m.cycle_id WHERE c.financial_year = N'2026-27') AS manager_reviews,
                  (SELECT COUNT(*) FROM hr.performance_hod_review r JOIN hr.performance_cycle_employee m ON m.id = r.cycle_employee_id JOIN hr.performance_cycle c ON c.id = m.cycle_id WHERE c.financial_year = N'2026-27') AS hod_reviews,
                  (SELECT COUNT(*) FROM hr.performance_approval r JOIN hr.performance_cycle_employee m ON m.id = r.cycle_employee_id JOIN hr.performance_cycle c ON c.id = m.cycle_id WHERE c.financial_year = N'2026-27') AS approvals,
                  (SELECT COUNT(*) FROM hr.performance_appraisal_letter r JOIN hr.performance_cycle_employee m ON m.id = r.cycle_employee_id JOIN hr.performance_cycle c ON c.id = m.cycle_id WHERE c.financial_year = N'2026-27') AS letters,
                  (SELECT COUNT(*) FROM hr.performance_cycle_employee m JOIN hr.performance_cycle c ON c.id = m.cycle_id WHERE c.financial_year = N'2026-27' AND m.final_score IS NOT NULL) AS scored
                """
            )
        ).mappings().one()
        print("fy2026 generated leftovers", dict(generated_2627), flush=True)

        print("fy2026 remaining goals", flush=True)
        for row in connection.execute(
            text(
                """
                SELECT e.employee_code, a.name, a.weightage, a.description
                FROM hr.performance_goal_assignment a
                JOIN hr.performance_cycle_employee m ON m.id = a.cycle_employee_id
                JOIN hr.performance_cycle c ON c.id = m.cycle_id
                JOIN core.employee e ON e.id = m.employee_id
                WHERE c.financial_year = N'2026-27'
                """
            )
        ).mappings():
            print(dict(row), flush=True)

        manager_mismatch = connection.execute(
            text(
                """
                SELECT COUNT(*)
                FROM hr.performance_manager_review r
                JOIN hr.performance_cycle_employee m ON m.id = r.cycle_employee_id
                JOIN hr.performance_cycle c ON c.id = m.cycle_id
                JOIN core.employee e ON e.id = m.employee_id
                WHERE c.name = N'Annual Performance Appraisal 2025-26'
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
                JOIN hr.performance_cycle c ON c.id = m.cycle_id
                JOIN core.employee e ON e.id = m.employee_id
                LEFT JOIN hr.department d ON d.id = e.department_id
                WHERE c.name = N'Annual Performance Appraisal 2025-26'
                  AND ISNULL(r.reviewer_employee_id, 0) <> ISNULL(d.head_employee_id, 0)
                """
            )
        ).scalar()
        print("hod mismatches", hod_mismatch, flush=True)

        weight_gaps = connection.execute(
            text(
                """
                SELECT COUNT(*) FROM (
                    SELECT a.cycle_employee_id, SUM(a.weightage) AS total
                    FROM hr.performance_goal_assignment a
                    JOIN hr.performance_cycle_employee m ON m.id = a.cycle_employee_id
                    JOIN hr.performance_cycle c ON c.id = m.cycle_id
                    WHERE c.name = N'Annual Performance Appraisal 2025-26'
                    GROUP BY a.cycle_employee_id
                    HAVING ABS(SUM(a.weightage) - 100) > 0.01
                ) gaps
                """
            )
        ).scalar()
        print("fy2025 goal weight gaps", weight_gaps, flush=True)

        perspective_weights = connection.execute(
            text("SELECT SUM(weight) FROM hr.performance_rating_config WHERE kind = N'perspective' AND is_active = 1")
        ).scalar()
        print("perspective weight total", perspective_weights, flush=True)

        print("fy2025 employee summary", flush=True)
        bands = [
            {"name": row.name, "minScore": float(row.min_score), "maxScore": float(row.max_score)}
            for row in connection.execute(text("SELECT name, min_score, max_score FROM hr.performance_rating_config WHERE kind = N'band'"))
        ]
        weights = {
            row.code: float(row.weight)
            for row in connection.execute(text("SELECT code, weight FROM hr.performance_rating_config WHERE kind = N'weight'"))
        }
        mismatches = 0
        members = connection.execute(
            text(
                """
                SELECT m.id, e.employee_code, e.first_name, e.last_name, d.name AS department_name,
                       m.final_score, m.final_rating, m.stage
                FROM hr.performance_cycle_employee m
                JOIN hr.performance_cycle c ON c.id = m.cycle_id
                JOIN core.employee e ON e.id = m.employee_id
                LEFT JOIN hr.department d ON d.id = e.department_id
                WHERE c.name = N'Annual Performance Appraisal 2025-26'
                ORDER BY e.employee_code
                """
            )
        ).mappings().all()
        for member in members:
            goals = [
                {
                    "weightage": float(row.weightage or 0),
                    "targetValue": row.target_value,
                    "actualValue": row.actual_value,
                    "selfRating": row.self_rating,
                    "managerRating": row.manager_rating,
                }
                for row in connection.execute(
                    text(
                        """
                        SELECT weightage, target_value, actual_value, self_rating, manager_rating
                        FROM hr.performance_goal_assignment WHERE cycle_employee_id = :id
                        """
                    ),
                    {"id": member["id"]},
                )
            ]
            review = connection.execute(
                text(
                    """
                    SELECT quality_score, productivity_score, behaviour_score, attendance_score
                    FROM hr.performance_self_review WHERE cycle_employee_id = :id
                    """
                ),
                {"id": member["id"]},
            ).mappings().first() or {}
            calibration = connection.execute(
                text("SELECT original_rating, adjusted_rating FROM hr.performance_calibration WHERE cycle_employee_id = :id"),
                {"id": member["id"]},
            ).mappings().first() or {}
            parts = {
                "GOAL": goal_score(goals),
                "QUALITY": float(review.get("quality_score") or 0),
                "PRODUCTIVITY": float(review.get("productivity_score") or 0),
                "BEHAVIOUR": float(review.get("behaviour_score") or 0),
                "ATTENDANCE": float(review.get("attendance_score") or 0),
            }
            original = weighted_score(parts, weights)
            calibrated = float(calibration.get("adjusted_rating") or 0)
            rating = rating_name(calibrated, bands)
            stored = float(member["final_score"] or 0)
            ok = abs(original - float(calibration.get("original_rating") or 0)) < 0.02 and abs(stored - calibrated) < 0.02 and member["final_rating"] == rating
            if not ok:
                mismatches += 1
            print(
                {
                    "code": member["employee_code"],
                    "name": f"{member['first_name']} {member['last_name'] or ''}".strip(),
                    "department": member["department_name"],
                    "score": stored,
                    "rating": member["final_rating"],
                    "stage": member["stage"],
                    "scoreMatch": ok,
                },
                flush=True,
            )
        print("score mismatches", mismatches, flush=True)

        print("scorecard", flush=True)
        for row in connection.execute(
            text(
                """
                SELECT a.perspective, COUNT(*) AS goals,
                       AVG(CASE WHEN a.target_value <> 0 THEN a.actual_value * 100.0 / a.target_value END) AS achievement
                FROM hr.performance_goal_assignment a
                JOIN hr.performance_cycle_employee m ON m.id = a.cycle_employee_id
                JOIN hr.performance_cycle c ON c.id = m.cycle_id
                WHERE c.name = N'Annual Performance Appraisal 2025-26'
                GROUP BY a.perspective
                """
            )
        ).mappings():
            print(dict(row), flush=True)

    with Session(engine) as session:
        service = PerformanceService(session)
        actor = _actor()
        cycles = {item["name"]: item for item in service.cycles(actor)["items"]}
        for name in (
            "Annual Performance Appraisal 2025-26",
            "Mid-Year Review 2026-27",
            "Annual Performance Appraisal 2026-27",
        ):
            item = cycles[name]
            print(
                "display",
                name,
                item.get("displayStatus"),
                item.get("eligibleCount"),
                item.get("completedCount"),
                flush=True,
            )
        prior = service.dashboard(actor, {"cycleId": cycles["Annual Performance Appraisal 2025-26"]["id"]})
        current = service.dashboard(actor, {"cycleId": cycles["Annual Performance Appraisal 2026-27"]["id"]})
        print(
            "dashboard 2025-26",
            {key: prior["kpis"].get(key) for key in (
                "totalEligible", "completedAppraisals", "pendingAppraisals", "approvedAppraisals", "averageScore",
            )},
            flush=True,
        )
        print("dashboard 2025-26 ratings", prior["kpis"].get("ratingDistribution"), flush=True)
        print("dashboard 2025-26 departments", prior["kpis"].get("departmentScores"), flush=True)
        print(
            "dashboard 2026-27",
            {key: current["kpis"].get(key) for key in (
                "totalEligible", "completedAppraisals", "pendingAppraisals", "yetToStart",
                "selfPending", "managerPending", "hodPending", "approvalPending",
            )},
            flush=True,
        )
        reports = service.reports(actor, {
            "cycleId": cycles["Annual Performance Appraisal 2025-26"]["id"],
            "departmentId": None,
            "designationId": None,
            "search": None,
        })
        print("report sections", {key: len(rows) for key, rows in reports.items()}, flush=True)


if __name__ == "__main__":
    main()
