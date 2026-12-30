"""Populate FY 2025-26 appraisals and clear only generated FY 2026-27 results.

Uses existing cycles, employees, managers and department heads. Does not create
employee, payroll or attendance rows. Does not overwrite manual FY 2026-27 data.
Refuses every database except TrishulDev. Safe to run more than once.

    .venv\\Scripts\\python.exe -m scripts.seed_performance_fy
"""

from __future__ import annotations

import sys
from datetime import date, datetime
from pathlib import Path

from sqlalchemy import text

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "src"))

from scripts.apply_reporting_assignment_close import _engine  # noqa: E402
from trishul_api.modules.hr.performance.scoring import goal_score, rating_name, weighted_score

MARKER = "[DEV-SEED]"
PRIOR_NAME = "Annual Performance Appraisal 2025-26"
ANNUAL_NAME = "Annual Performance Appraisal 2026-27"
MIDYEAR_NAME = "Mid-Year Review 2026-27"

PRIOR_DUE = {
    "GOAL": date(2025, 4, 30),
    "CONFIRM": date(2025, 5, 15),
    "SELF": date(2025, 12, 31),
    "MANAGER": date(2026, 1, 15),
    "HOD": date(2026, 1, 31),
    "CALIBRATION": date(2026, 2, 10),
    "APPROVAL": date(2026, 2, 20),
    "LETTER": date(2026, 2, 28),
    "DEVELOPMENT": date(2026, 3, 15),
    "CLOSED": date(2026, 3, 31),
}

BANDS = [
    {"name": "Unsatisfactory", "minScore": 1.00, "maxScore": 1.49},
    {"name": "Needs Improvement", "minScore": 1.50, "maxScore": 2.49},
    {"name": "Meets Expectations", "minScore": 2.50, "maxScore": 3.49},
    {"name": "Exceeds Expectations", "minScore": 3.50, "maxScore": 4.49},
    {"name": "Outstanding", "minScore": 4.50, "maxScore": 5.00},
]
WEIGHTS = {"GOAL": 50, "QUALITY": 20, "PRODUCTIVITY": 15, "BEHAVIOUR": 10, "ATTENDANCE": 5}

PERSPECTIVES = (
    ("Financial Perspective", 30),
    ("Customer Perspective", 25),
    ("Internal Business Process Perspective", 25),
    ("Learning & Growth Perspective", 20),
)

GOALS = {
    "HR": (
        ("Control recruitment cost against budget", "Business Goals", "Financial Perspective", 30, 100, "%"),
        ("Improve candidate and employee experience", "Customer Satisfaction", "Customer Perspective", 25, 90, "%"),
        ("Complete employee documentation on time", "Compliance & Discipline", "Internal Business Process Perspective", 25, 100, "%"),
        ("Complete planned HR capability training", "Teamwork & Collaboration", "Learning & Growth Perspective", 20, 16, "hours"),
    ),
    "SALES": (
        ("Achieve annual sales revenue target", "Business Goals", "Financial Perspective", 30, 100, "%"),
        ("Increase retained customer accounts", "Customer Satisfaction", "Customer Perspective", 25, 24, "accounts"),
        ("Improve collection and order cycle time", "Productivity & Efficiency", "Internal Business Process Perspective", 25, 95, "%"),
        ("Complete product and negotiation training", "Teamwork & Collaboration", "Learning & Growth Perspective", 20, 16, "hours"),
    ),
    "ADMIN": (
        ("Keep administrative spend within budget", "Business Goals", "Financial Perspective", 30, 100, "%"),
        ("Improve internal customer service feedback", "Customer Satisfaction", "Customer Perspective", 25, 4.5, "score"),
        ("Complete statutory registers on time", "Compliance & Discipline", "Internal Business Process Perspective", 25, 100, "%"),
        ("Complete administration process training", "Teamwork & Collaboration", "Learning & Growth Perspective", 20, 12, "hours"),
    ),
    "Maintainance": (
        ("Keep maintenance cost within budget", "Business Goals", "Financial Perspective", 30, 100, "%"),
        ("Improve equipment uptime for users", "Customer Satisfaction", "Customer Perspective", 25, 95, "%"),
        ("Complete preventive maintenance schedule", "Compliance & Discipline", "Internal Business Process Perspective", 25, 100, "%"),
        ("Complete safety and technical training", "Teamwork & Collaboration", "Learning & Growth Perspective", 20, 16, "hours"),
    ),
    "Service": (
        ("Keep service delivery cost within budget", "Business Goals", "Financial Perspective", 30, 100, "%"),
        ("Improve first-time resolution", "Quality of Work", "Customer Perspective", 25, 90, "%"),
        ("Improve process compliance", "Compliance & Discipline", "Internal Business Process Perspective", 25, 100, "%"),
        ("Complete service skill training", "Teamwork & Collaboration", "Learning & Growth Perspective", 20, 16, "hours"),
    ),
    "Parts": (
        ("Keep inventory holding cost within plan", "Business Goals", "Financial Perspective", 30, 100, "%"),
        ("Improve parts availability for customers", "Customer Satisfaction", "Customer Perspective", 25, 96, "%"),
        ("Improve stock accuracy", "Quality of Work", "Internal Business Process Perspective", 25, 99, "%"),
        ("Complete stores and systems training", "Teamwork & Collaboration", "Learning & Growth Perspective", 20, 12, "hours"),
    ),
}

DEFAULT_GOALS = (
    ("Deliver assigned financial targets", "Business Goals", "Financial Perspective", 30, 100, "%"),
    ("Maintain stakeholder satisfaction", "Customer Satisfaction", "Customer Perspective", 25, 90, "%"),
    ("Complete required process tasks", "Compliance & Discipline", "Internal Business Process Perspective", 25, 100, "%"),
    ("Complete role development hours", "Teamwork & Collaboration", "Learning & Growth Perspective", 20, 12, "hours"),
)

KPIS = (
    ("On-time completion", 40, "%"),
    ("Quality / accuracy", 35, "%"),
    ("Stakeholder feedback", 25, "score"),
)

TRAINING = (
    ("Leadership Development Programme", "Leadership", "Skill gap in leading a small team."),
    ("Communication Skills", "Behavioural", "Skill gap in written and verbal updates."),
    ("Technical Skills Enhancement", "Technical", "Skill gap in role-specific technical work."),
    ("Safety & Compliance Training", "Compliance", "Skill gap in safety and policy compliance."),
    ("Advanced Excel Training", "Technical", "Skill gap in reporting and analysis."),
    ("Process Improvement Training", "Process", "Skill gap in process discipline."),
)

CATEGORY_PERSPECTIVE = {
    "Business Goals": "Financial Perspective",
    "Customer Satisfaction": "Customer Perspective",
    "Quality of Work": "Customer Perspective",
    "Productivity & Efficiency": "Internal Business Process Perspective",
    "Compliance & Discipline": "Internal Business Process Perspective",
    "Teamwork & Collaboration": "Learning & Growth Perspective",
}


def _scalar(connection, sql: str, params: dict | None = None):
    return connection.execute(text(sql), params or {}).scalar()


def _rows(connection, sql: str, params: dict | None = None):
    return connection.execute(text(sql), params or {}).mappings().all()


def _insert(connection, sql: str, params: dict) -> int:
    return int(connection.execute(text(sql), params).scalar())


def _user_id(connection) -> int:
    user_id = _scalar(connection, "SELECT TOP 1 id FROM core.app_user WHERE is_active = 1 ORDER BY id")
    if user_id is None:
        raise SystemExit("No active application user is available for CreatedBy.")
    return int(user_id)


def _cycle(connection, name: str) -> dict:
    row = _rows(
        connection,
        """
        SELECT id, name, cycle_type, financial_year, period_start, period_end, status
        FROM hr.performance_cycle WHERE name = :name
        """,
        {"name": name},
    )
    if not row:
        raise SystemExit(f"Required cycle is missing: {name}")
    return dict(row[0])


def _employees(connection):
    return _rows(
        connection,
        """
        SELECT e.id, e.employee_code, e.first_name, e.last_name, e.department_id, e.designation_id,
               e.reporting_manager_id, d.name AS department_name, d.head_employee_id
        FROM core.employee e
        LEFT JOIN hr.department d ON d.id = e.department_id
        WHERE e.status = N'Active'
        ORDER BY e.employee_code
        """,
    )


def _ensure_schema(connection) -> None:
    sql = (BACKEND.parent / "database" / "29_hr_performance_scorecard.sql").read_text(encoding="utf-8")
    connection.execute(text(sql))
    columns = {
        "category": "NVARCHAR(80) NULL",
        "start_on": "DATE NULL",
        "end_on": "DATE NULL",
        "hours": "DECIMAL(6, 1) NULL",
        "cost": "DECIMAL(12, 2) NULL",
        "attendance": "NVARCHAR(20) NULL",
        "feedback_score": "DECIMAL(4, 2) NULL",
    }
    for name, definition in columns.items():
        exists = _scalar(connection, "SELECT COL_LENGTH(N'hr.performance_development_plan', :name)", {"name": name})
        if exists is None:
            connection.execute(text(f"ALTER TABLE hr.performance_development_plan ADD {name} {definition}"))


def _score_parts(index: int) -> dict[str, float]:
    bases = (4.7, 4.1, 3.3, 2.2, 1.3, 3.8, 4.4, 2.8, 3.6, 4.9)
    goal = bases[index % len(bases)]
    return {
        "GOAL": goal,
        "QUALITY": min(5.0, round(goal - 0.1, 2)),
        "PRODUCTIVITY": min(5.0, round(goal + 0.05, 2)),
        "BEHAVIOUR": min(5.0, round(goal - 0.2, 2)),
        "ATTENDANCE": min(5.0, round(goal + 0.1, 2)),
    }


def _factor(index: int) -> float:
    return 0.72 + (index % 5) * 0.06


def _manual_workflow(connection, member_id: int) -> bool:
    checks = (
        "SELECT COUNT(*) FROM hr.performance_self_review WHERE cycle_employee_id = :id AND CHARINDEX(:marker, ISNULL(overall_comments, N'')) <> 1",
        "SELECT COUNT(*) FROM hr.performance_manager_review WHERE cycle_employee_id = :id AND CHARINDEX(:marker, ISNULL(comments, N'')) <> 1",
        "SELECT COUNT(*) FROM hr.performance_hod_review WHERE cycle_employee_id = :id AND CHARINDEX(:marker, ISNULL(comments, N'')) <> 1",
        "SELECT COUNT(*) FROM hr.performance_approval WHERE cycle_employee_id = :id AND CHARINDEX(:marker, ISNULL(comments, N'')) <> 1",
        "SELECT COUNT(*) FROM hr.performance_appraisal_letter WHERE cycle_employee_id = :id AND CHARINDEX(:marker, ISNULL(body, N'')) <> 1",
        "SELECT COUNT(*) FROM hr.performance_goal_assignment WHERE cycle_employee_id = :id AND (description IS NULL OR CHARINDEX(:marker, description) <> 1)",
    )
    return any(int(_scalar(connection, sql, {"id": member_id, "marker": MARKER}) or 0) for sql in checks)


def _delete_seed_children(connection, member_id: int) -> None:
    connection.execute(
        text(
            """
            DELETE k FROM hr.performance_goal_kpi k
            JOIN hr.performance_goal_assignment a ON a.id = k.assignment_id
            WHERE a.cycle_employee_id = :id AND CHARINDEX(:marker, ISNULL(a.description, N'')) = 1
            """
        ),
        {"id": member_id, "marker": MARKER},
    )
    connection.execute(
        text(
            """
            DELETE h FROM hr.performance_goal_history h
            JOIN hr.performance_goal_assignment a ON a.id = h.assignment_id
            WHERE a.cycle_employee_id = :id AND CHARINDEX(:marker, ISNULL(a.description, N'')) = 1
            """
        ),
        {"id": member_id, "marker": MARKER},
    )
    connection.execute(
        text(
            """
            DELETE FROM hr.performance_goal_assignment
            WHERE cycle_employee_id = :id AND CHARINDEX(:marker, ISNULL(description, N'')) = 1
            """
        ),
        {"id": member_id, "marker": MARKER},
    )
    deletes = (
        "DELETE FROM hr.performance_goal_confirmation WHERE cycle_employee_id = :id AND CHARINDEX(:marker, ISNULL(comments, N'')) = 1",
        "DELETE FROM hr.performance_self_review WHERE cycle_employee_id = :id AND CHARINDEX(:marker, ISNULL(overall_comments, N'')) = 1",
        "DELETE FROM hr.performance_manager_review WHERE cycle_employee_id = :id AND CHARINDEX(:marker, ISNULL(comments, N'')) = 1",
        "DELETE FROM hr.performance_hod_review WHERE cycle_employee_id = :id AND CHARINDEX(:marker, ISNULL(comments, N'')) = 1",
        "DELETE FROM hr.performance_calibration WHERE cycle_employee_id = :id AND CHARINDEX(:marker, ISNULL(reason, N'')) = 1",
        "DELETE FROM hr.performance_approval WHERE cycle_employee_id = :id AND CHARINDEX(:marker, ISNULL(comments, N'')) = 1",
        "DELETE FROM hr.performance_increment_recommendation WHERE cycle_employee_id = :id AND CHARINDEX(:marker, ISNULL(payroll_note, N'')) = 1",
        "DELETE FROM hr.performance_appraisal_letter WHERE cycle_employee_id = :id AND CHARINDEX(:marker, ISNULL(body, N'')) = 1",
        "DELETE FROM hr.performance_development_plan WHERE cycle_employee_id = :id AND CHARINDEX(:marker, ISNULL(skill_gap, N'')) = 1",
        "DELETE FROM hr.performance_workflow_history WHERE cycle_employee_id = :id AND CHARINDEX(:marker, ISNULL(comments, N'')) = 1",
    )
    for sql in deletes:
        connection.execute(text(sql), {"id": member_id, "marker": MARKER})


def _reset_open_member(connection, member_id: int, user_id: int) -> None:
    remaining_reviews = _scalar(
        connection,
        """
        SELECT
            (SELECT COUNT(*) FROM hr.performance_self_review WHERE cycle_employee_id = :id)
          + (SELECT COUNT(*) FROM hr.performance_manager_review WHERE cycle_employee_id = :id)
          + (SELECT COUNT(*) FROM hr.performance_hod_review WHERE cycle_employee_id = :id)
          + (SELECT COUNT(*) FROM hr.performance_approval WHERE cycle_employee_id = :id)
        """,
        {"id": member_id},
    )
    if int(remaining_reviews or 0):
        return
    connection.execute(
        text(
            """
            UPDATE hr.performance_cycle_employee
            SET stage = N'GOAL', status = N'Open', due_on = :due,
                final_score = NULL, final_rating = NULL, increment_percent = NULL,
                updated_at = SYSUTCDATETIME(), updated_by_user_id = :user_id
            WHERE id = :id
            """
        ),
        {"id": member_id, "due": date(2026, 4, 30), "user_id": user_id},
    )


def _clear_generated_2026(connection, cycle_id: int, user_id: int) -> tuple[int, int]:
    cleared = 0
    preserved = 0
    members = _rows(
        connection,
        "SELECT id FROM hr.performance_cycle_employee WHERE cycle_id = :id",
        {"id": cycle_id},
    )
    for member in members:
        member_id = int(member["id"])
        if _manual_workflow(connection, member_id):
            _delete_seed_children(connection, member_id)
            _reset_open_member(connection, member_id, user_id)
            preserved += 1
            continue
        _delete_seed_children(connection, member_id)
        _reset_open_member(connection, member_id, user_id)
        cleared += 1
    return cleared, preserved


def _enroll(connection, cycle_id: int, employee_id: int, user_id: int) -> int:
    existing = _scalar(
        connection,
        "SELECT id FROM hr.performance_cycle_employee WHERE cycle_id = :cycle_id AND employee_id = :employee_id",
        {"cycle_id": cycle_id, "employee_id": employee_id},
    )
    if existing:
        return int(existing)
    return _insert(
        connection,
        """
        INSERT INTO hr.performance_cycle_employee
            (cycle_id, employee_id, stage, status, due_on, created_by_user_id)
        OUTPUT INSERTED.id
        VALUES (:cycle_id, :employee_id, N'GOAL', N'Open', :due, :user_id)
        """,
        {"cycle_id": cycle_id, "employee_id": employee_id, "due": PRIOR_DUE["GOAL"], "user_id": user_id},
    )


def _history(connection, member_id: int, stage: str, action: str, user_id: int, when: date) -> None:
    exists = _scalar(
        connection,
        """
        SELECT id FROM hr.performance_workflow_history
        WHERE cycle_employee_id = :id AND stage = :stage AND action = :action
          AND CHARINDEX(:marker, ISNULL(comments, N'')) = 1
        """,
        {"id": member_id, "stage": stage, "action": action, "marker": MARKER},
    )
    if exists:
        return
    connection.execute(
        text(
            """
            INSERT INTO hr.performance_workflow_history
                (cycle_employee_id, stage, action, comments, created_at, created_by_user_id)
            VALUES (:id, :stage, :action, :comments, :created_at, :user_id)
            """
        ),
        {
            "id": member_id,
            "stage": stage,
            "action": action,
            "comments": MARKER,
            "created_at": datetime(when.year, when.month, when.day, 10, 0, 0),
            "user_id": user_id,
        },
    )


def _assign_prior_goals(connection, member_id: int, department: str | None, index: int, user_id: int) -> list[dict]:
    existing = _rows(
        connection,
        """
        SELECT id, name, description, weightage, target_value, actual_value, self_rating, manager_rating, perspective
        FROM hr.performance_goal_assignment WHERE cycle_employee_id = :id
        """,
        {"id": member_id},
    )
    if existing and any(MARKER not in str(row.get("description") or "") for row in existing):
        return [
            {
                "id": int(row["id"]),
                "weightage": float(row["weightage"] or 0),
                "targetValue": row["target_value"],
                "actualValue": row["actual_value"],
                "selfRating": row["self_rating"],
                "managerRating": row["manager_rating"],
            }
            for row in existing
        ]
    if existing:
        connection.execute(
            text(
                """
                DELETE k FROM hr.performance_goal_kpi k
                JOIN hr.performance_goal_assignment a ON a.id = k.assignment_id
                WHERE a.cycle_employee_id = :id
                """
            ),
            {"id": member_id},
        )
        connection.execute(
            text(
                """
                DELETE h FROM hr.performance_goal_history h
                JOIN hr.performance_goal_assignment a ON a.id = h.assignment_id
                WHERE a.cycle_employee_id = :id
                """
            ),
            {"id": member_id},
        )
        connection.execute(text("DELETE FROM hr.performance_goal_assignment WHERE cycle_employee_id = :id"), {"id": member_id})

    templates = GOALS.get(department or "", DEFAULT_GOALS)
    assigned = []
    parts = _score_parts(index)
    factor = _factor(index)
    for name, category, perspective, weight, target, unit in templates:
        actual = round(float(target) * factor, 2)
        goal_id = _insert(
            connection,
            """
            INSERT INTO hr.performance_goal_assignment
                (cycle_employee_id, name, category_name, perspective, description, period_start, target_value, actual_value,
                 weightage, due_on, status, self_rating, manager_rating, created_by_user_id)
            OUTPUT INSERTED.id
            VALUES (:member_id, :name, :category, :perspective, :description, :start, :target, :actual, :weight, :due,
                    N'Completed', :self_rating, :manager_rating, :user_id)
            """,
            {
                "member_id": member_id,
                "name": name,
                "category": category,
                "perspective": perspective,
                "description": f"{MARKER} {name}",
                "start": date(2025, 4, 1),
                "target": target,
                "actual": actual,
                "weight": weight,
                "due": date(2026, 3, 15),
                "self_rating": parts["GOAL"],
                "manager_rating": parts["GOAL"],
                "user_id": user_id,
            },
        )
        connection.execute(
            text(
                """
                INSERT INTO hr.performance_goal_history (assignment_id, message, created_by_user_id)
                VALUES (:id, :message, :user_id)
                """
            ),
            {"id": goal_id, "message": f"{MARKER} Goal assigned for FY 2025-26.", "user_id": user_id},
        )
        for kpi_name, kpi_weight, kpi_unit in KPIS:
            kpi_target = 100 if kpi_unit == "%" else float(target)
            kpi_actual = round(kpi_target * factor, 2)
            achievement = round(kpi_actual * 100.0 / kpi_target, 2) if kpi_target else None
            connection.execute(
                text(
                    """
                    INSERT INTO hr.performance_goal_kpi
                        (assignment_id, name, description, measure_type, target_text, unit, weightage, frequency,
                         actual_value, achievement_percent, created_by_user_id)
                    VALUES (:assignment_id, :name, :description, N'Percent', :target, :unit, :weight, N'Quarterly',
                            :actual, :achievement, :user_id)
                    """
                ),
                {
                    "assignment_id": goal_id,
                    "name": f"{name}: {kpi_name}",
                    "description": f"{MARKER} {kpi_name}",
                    "target": str(kpi_target),
                    "unit": kpi_unit if kpi_name != "Stakeholder feedback" else unit,
                    "weight": kpi_weight,
                    "actual": kpi_actual,
                    "achievement": achievement,
                    "user_id": user_id,
                },
            )
        assigned.append(
            {
                "id": goal_id,
                "weightage": weight,
                "targetValue": target,
                "actualValue": actual,
                "selfRating": parts["GOAL"],
                "managerRating": parts["GOAL"],
            }
        )
    return assigned


def _complete_member(connection, member_id: int, employee: dict, index: int, user_id: int) -> None:
    goals = _assign_prior_goals(connection, member_id, employee["department_name"], index, user_id)
    parts = _score_parts(index)
    parts["GOAL"] = goal_score(goals)
    original = weighted_score(parts, WEIGHTS)
    change = index % 3
    if change == 1:
        calibrated = min(5.0, round(original + 0.2, 2))
        reason = f"{MARKER} Raised after calibration because peer scores in the department were higher."
    elif change == 2:
        calibrated = max(1.0, round(original - 0.2, 2))
        reason = f"{MARKER} Lowered after calibration to align with the department distribution."
    else:
        calibrated = original
        reason = f"{MARKER} Rating retained after calibration."
    rating = rating_name(calibrated, BANDS)
    increment = 8 if calibrated >= 4.5 else 6 if calibrated >= 3.5 else 4 if calibrated >= 2.5 else 0
    manager_id = employee["reporting_manager_id"]
    hod_id = employee["head_employee_id"]

    if _scalar(connection, "SELECT id FROM hr.performance_goal_confirmation WHERE cycle_employee_id = :id", {"id": member_id}) is None:
        connection.execute(
            text(
                """
                INSERT INTO hr.performance_goal_confirmation (cycle_employee_id, decision, comments, created_at, created_by_user_id)
                VALUES (:id, N'Accepted', :comments, :created_at, :user_id)
                """
            ),
            {
                "id": member_id,
                "comments": f"{MARKER} Goals confirmed for FY 2025-26.",
                "created_at": datetime(2025, 5, 12, 10, 0, 0),
                "user_id": user_id,
            },
        )
    _history(connection, member_id, "CONFIRM", "Goals confirmed", user_id, PRIOR_DUE["CONFIRM"])

    if _scalar(connection, "SELECT id FROM hr.performance_self_review WHERE cycle_employee_id = :id", {"id": member_id}) is None:
        connection.execute(
            text(
                """
                INSERT INTO hr.performance_self_review
                    (cycle_employee_id, goals_comment, competencies, achievements, challenges, overall_comments,
                     quality_score, productivity_score, behaviour_score, attendance_score, status, submitted_at, updated_by_user_id)
                VALUES (:id, :goals, :competencies, :achievements, :challenges, :comments,
                        :quality, :productivity, :behaviour, :attendance, N'Submitted', :submitted_at, :user_id)
                """
            ),
            {
                "id": member_id,
                "goals": f"{MARKER} Goal and KPI achievement recorded against FY 2025-26 targets.",
                "competencies": "Communication, ownership and time management.",
                "achievements": f"{MARKER} Completed the main FY 2025-26 deliverables for the current role.",
                "challenges": "Balancing urgent field or office requests with planned work.",
                "comments": f"{MARKER} Self assessment for FY 2025-26.",
                "quality": parts["QUALITY"],
                "productivity": parts["PRODUCTIVITY"],
                "behaviour": parts["BEHAVIOUR"],
                "attendance": parts["ATTENDANCE"],
                "submitted_at": datetime(2025, 12, 20, 10, 0, 0),
                "user_id": user_id,
            },
        )
    _history(connection, member_id, "SELF", "Self assessment submitted", user_id, PRIOR_DUE["SELF"])

    if _scalar(connection, "SELECT id FROM hr.performance_manager_review WHERE cycle_employee_id = :id", {"id": member_id}) is None:
        connection.execute(
            text(
                """
                INSERT INTO hr.performance_manager_review
                    (cycle_employee_id, reviewer_employee_id, rating, strengths, improvements, comments, status, submitted_at, updated_by_user_id)
                VALUES (:id, :reviewer, :rating, :strengths, :improvements, :comments, N'Submitted', :submitted_at, :user_id)
                """
            ),
            {
                "id": member_id,
                "reviewer": manager_id,
                "rating": parts["GOAL"],
                "strengths": "Reliable delivery and cooperation with the team.",
                "improvements": "Tighten follow-up on open actions.",
                "comments": f"{MARKER} Manager review using the mapped reporting manager.",
                "submitted_at": datetime(2026, 1, 12, 10, 0, 0),
                "user_id": user_id,
            },
        )
    _history(connection, member_id, "MANAGER", "Manager review submitted", user_id, PRIOR_DUE["MANAGER"])

    if _scalar(connection, "SELECT id FROM hr.performance_hod_review WHERE cycle_employee_id = :id", {"id": member_id}) is None:
        connection.execute(
            text(
                """
                INSERT INTO hr.performance_hod_review
                    (cycle_employee_id, reviewer_employee_id, rating, recommendation, comments, status, submitted_at, updated_by_user_id)
                VALUES (:id, :reviewer, :rating, :recommendation, :comments, N'Submitted', :submitted_at, :user_id)
                """
            ),
            {
                "id": member_id,
                "reviewer": hod_id,
                "rating": parts["QUALITY"],
                "recommendation": "Continue in role with the recorded development plan.",
                "comments": f"{MARKER} HOD review using the department head mapping.",
                "submitted_at": datetime(2026, 1, 28, 10, 0, 0),
                "user_id": user_id,
            },
        )
    _history(connection, member_id, "HOD", "HOD review submitted", user_id, PRIOR_DUE["HOD"])

    if _scalar(connection, "SELECT id FROM hr.performance_calibration WHERE cycle_employee_id = :id", {"id": member_id}) is None:
        connection.execute(
            text(
                """
                INSERT INTO hr.performance_calibration
                    (cycle_employee_id, original_rating, adjusted_rating, reason, potential, created_at, created_by_user_id)
                VALUES (:id, :original, :adjusted, :reason, :potential, :created_at, :user_id)
                """
            ),
            {
                "id": member_id,
                "original": original,
                "adjusted": calibrated,
                "reason": reason,
                "potential": ("High", "Medium", "Low")[index % 3],
                "created_at": datetime(2026, 2, 8, 10, 0, 0),
                "user_id": user_id,
            },
        )
    else:
        connection.execute(
            text(
                """
                UPDATE hr.performance_calibration
                SET original_rating = :original, adjusted_rating = :adjusted, reason = :reason
                WHERE cycle_employee_id = :id AND CHARINDEX(:marker, ISNULL(reason, N'')) = 1
                """
            ),
            {"id": member_id, "original": original, "adjusted": calibrated, "reason": reason, "marker": MARKER},
        )
    _history(connection, member_id, "CALIBRATION", "Calibration submitted", user_id, PRIOR_DUE["CALIBRATION"])

    if _scalar(connection, "SELECT id FROM hr.performance_approval WHERE cycle_employee_id = :id", {"id": member_id}) is None:
        connection.execute(
            text(
                """
                INSERT INTO hr.performance_approval
                    (cycle_employee_id, decision, comments, increment_percent, created_at, created_by_user_id)
                VALUES (:id, N'Approved', :comments, :increment, :created_at, :user_id)
                """
            ),
            {
                "id": member_id,
                "comments": f"{MARKER} HR final approval for FY 2025-26. Increment is a recommendation only.",
                "increment": increment,
                "created_at": datetime(2026, 2, 18, 10, 0, 0),
                "user_id": user_id,
            },
        )
    else:
        connection.execute(
            text(
                """
                UPDATE hr.performance_approval
                SET decision = N'Approved', increment_percent = :increment
                WHERE cycle_employee_id = :id AND CHARINDEX(:marker, ISNULL(comments, N'')) = 1
                """
            ),
            {"id": member_id, "increment": increment, "marker": MARKER},
        )
    if _scalar(connection, "SELECT id FROM hr.performance_increment_recommendation WHERE cycle_employee_id = :id", {"id": member_id}) is None:
        connection.execute(
            text(
                """
                INSERT INTO hr.performance_increment_recommendation
                    (cycle_employee_id, increment_percent, status, payroll_note, created_by_user_id)
                VALUES (:id, :increment, N'Recommended',
                        N'[DEV-SEED] Recommendation only. Payroll calculations are unchanged.', :user_id)
                """
            ),
            {"id": member_id, "increment": increment, "user_id": user_id},
        )
    _history(connection, member_id, "APPROVAL", "Approved", user_id, PRIOR_DUE["APPROVAL"])

    body = (
        f"{MARKER} Historical appraisal record for FY 2025-26. "
        f"{employee['first_name']} ({employee['employee_code']}) completed the cycle with rating {rating} and score {calibrated}. "
        f"This record stores the approved rating. No signed copy is stored with this row. "
        f"Recommended increment {increment}% is not applied to payroll."
    )
    letter_id = _scalar(connection, "SELECT id FROM hr.performance_appraisal_letter WHERE cycle_employee_id = :id", {"id": member_id})
    if letter_id is None:
        connection.execute(
            text(
                """
                INSERT INTO hr.performance_appraisal_letter
                    (cycle_employee_id, status, body, published_at, created_at, created_by_user_id)
                VALUES (:id, N'Published', :body, :published_at, :published_at, :user_id)
                """
            ),
            {
                "id": member_id,
                "body": body,
                "published_at": datetime(2026, 2, 26, 10, 0, 0),
                "user_id": user_id,
            },
        )
    else:
        connection.execute(
            text(
                """
                UPDATE hr.performance_appraisal_letter
                SET body = :body, status = N'Published'
                WHERE id = :id AND CHARINDEX(:marker, ISNULL(body, N'')) = 1
                """
            ),
            {"id": letter_id, "body": body, "marker": MARKER},
        )
    _history(connection, member_id, "LETTER", "Appraisal letter recorded", user_id, PRIOR_DUE["LETTER"])

    if _scalar(connection, "SELECT id FROM hr.performance_development_plan WHERE cycle_employee_id = :id", {"id": member_id}) is None:
        programme, category, gap = TRAINING[index % len(TRAINING)]
        connection.execute(
            text(
                """
                INSERT INTO hr.performance_development_plan
                    (cycle_employee_id, skill_gap, training, trainer_employee_id, due_on, progress, status,
                     category, start_on, end_on, hours, cost, attendance, feedback_score, created_by_user_id)
                VALUES (:id, :gap, :training, :trainer, :due, 100, N'Completed',
                        :category, :start_on, :end_on, :hours, :cost, N'Present', 4.2, :user_id)
                """
            ),
            {
                "id": member_id,
                "gap": f"{MARKER} {gap}",
                "training": programme,
                "trainer": manager_id or hod_id,
                "due": date(2026, 3, 15),
                "category": category,
                "start_on": date(2026, 1, 12),
                "end_on": date(2026, 2, 20),
                "hours": 8 + (index % 3) * 4,
                "cost": 2500 + (index % 5) * 500,
                "user_id": user_id,
            },
        )
    _history(connection, member_id, "CLOSED", "Appraisal closed", user_id, PRIOR_DUE["CLOSED"])

    connection.execute(
        text(
            """
            UPDATE hr.performance_cycle_employee
            SET stage = N'CLOSED', status = N'Closed', due_on = :due,
                final_score = :score, final_rating = :rating, increment_percent = :increment,
                updated_at = SYSUTCDATETIME(), updated_by_user_id = :user_id
            WHERE id = :id
            """
        ),
        {
            "id": member_id,
            "due": PRIOR_DUE["CLOSED"],
            "score": calibrated,
            "rating": rating,
            "increment": increment,
            "user_id": user_id,
        },
    )


def _tag_existing_perspectives(connection) -> None:
    rows = _rows(
        connection,
        """
        SELECT a.id, a.category_name
        FROM hr.performance_goal_assignment a
        JOIN hr.performance_cycle_employee m ON m.id = a.cycle_employee_id
        JOIN hr.performance_cycle c ON c.id = m.cycle_id
        WHERE c.name = :name AND a.perspective IS NULL
        """,
        {"name": PRIOR_NAME},
    )
    for row in rows:
        perspective = CATEGORY_PERSPECTIVE.get(str(row["category_name"] or ""), "Internal Business Process Perspective")
        connection.execute(
            text("UPDATE hr.performance_goal_assignment SET perspective = :perspective WHERE id = :id"),
            {"perspective": perspective, "id": row["id"]},
        )


def main() -> None:
    engine = _engine()
    with engine.begin() as connection:
        name = _scalar(connection, "SELECT DB_NAME()")
        print(f"database {name}", flush=True)
        if name != "TrishulDev":
            raise SystemExit("Refusing to seed performance data because this is not TrishulDev.")
        _ensure_schema(connection)
        user_id = _user_id(connection)

        prior = _cycle(connection, PRIOR_NAME)
        annual = _cycle(connection, ANNUAL_NAME)
        mid = _cycle(connection, MIDYEAR_NAME)
        if prior["financial_year"] != "2025-26" or annual["financial_year"] != "2026-27":
            raise SystemExit("Existing cycle financial years do not match the expected records.")

        connection.execute(
            text(
                """
                UPDATE hr.performance_cycle
                SET status = N'Closed', period_start = :start, period_end = :end, cycle_type = N'Annual',
                    updated_at = SYSUTCDATETIME(), updated_by_user_id = :user_id
                WHERE id = :id
                """
            ),
            {"id": prior["id"], "start": date(2025, 4, 1), "end": date(2026, 3, 31), "user_id": user_id},
        )

        cleared, preserved = _clear_generated_2026(connection, int(annual["id"]), user_id)
        employees = _employees(connection)
        completed = 0
        skipped = 0
        for index, employee in enumerate(employees):
            member_id = _enroll(connection, int(prior["id"]), int(employee["id"]), user_id)
            manual = _scalar(
                connection,
                """
                SELECT COUNT(*) FROM hr.performance_goal_assignment
                WHERE cycle_employee_id = :id AND (description IS NULL OR CHARINDEX(:marker, description) <> 1)
                """,
                {"id": member_id, "marker": MARKER},
            )
            if int(manual or 0):
                skipped += 1
                continue
            _complete_member(connection, member_id, dict(employee), index, user_id)
            completed += 1
        _tag_existing_perspectives(connection)

        connection.execute(
            text(
                """
                INSERT INTO hr.performance_cycle_audit (cycle_id, action, comments, created_by_user_id)
                VALUES (:id, N'Seeded', :comments, :user_id)
                """
            ),
            {
                "id": prior["id"],
                "comments": f"{MARKER} Completed FY 2025-26 for {completed} employees; skipped {skipped} manual records.",
                "user_id": user_id,
            },
        )
        connection.execute(
            text(
                """
                INSERT INTO hr.performance_cycle_audit (cycle_id, action, comments, created_by_user_id)
                VALUES (:id, N'Cleared', :comments, :user_id)
                """
            ),
            {
                "id": annual["id"],
                "comments": f"{MARKER} Removed generated FY 2026-27 results for {cleared} members; preserved {preserved} manual members.",
                "user_id": user_id,
            },
        )
        print(f"prior cycle {prior['id']} completed {completed} skipped {skipped}", flush=True)
        print(f"annual cycle {annual['id']} cleared {cleared} preserved {preserved}", flush=True)
        print(f"mid-year cycle {mid['id']} unchanged", flush=True)
        print(f"active employees used {len(employees)}", flush=True)


if __name__ == "__main__":
    main()
