"""Seed connected HR performance records on TrishulDev.

Uses existing active employees only. Does not create employee, payroll or
attendance rows. Does not overwrite an appraisal that already has goals.
Refuses every database except TrishulDev. Safe to run more than once.

    .venv\\Scripts\\python.exe -m scripts.seed_hr_performance
"""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

from sqlalchemy import text

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "src"))

from scripts.apply_reporting_assignment_close import _engine  # noqa: E402
from trishul_api.modules.hr.performance.scoring import rating_name, weighted_score

MARKER = "[DEV-SEED]"
ANNUAL_NAME = "Annual Performance Appraisal 2026-27"
MIDYEAR_NAME = "Mid-Year Review 2026-27"
PRIOR_NAME = "Annual Performance Appraisal 2025-26"

STAGE_DUE = {
    "GOAL": date(2026, 4, 30),
    "CONFIRM": date(2026, 5, 15),
    "SELF": date(2026, 12, 31),
    "MANAGER": date(2027, 1, 15),
    "HOD": date(2027, 1, 31),
    "CALIBRATION": date(2027, 2, 10),
    "APPROVAL": date(2027, 2, 20),
    "LETTER": date(2027, 2, 28),
    "DEVELOPMENT": date(2027, 3, 15),
    "CLOSED": date(2027, 3, 31),
}

PLAN = (
    "GOAL",
    "CONFIRM",
    "SELF",
    "MANAGER",
    "HOD",
    "CALIBRATION",
    "APPROVAL",
    "LETTER",
    "DEVELOPMENT",
    "CLOSED",
)

BANDS = [
    {"name": "Unsatisfactory", "minScore": 1.00, "maxScore": 1.49},
    {"name": "Needs Improvement", "minScore": 1.50, "maxScore": 2.49},
    {"name": "Meets Expectations", "minScore": 2.50, "maxScore": 3.49},
    {"name": "Exceeds Expectations", "minScore": 3.50, "maxScore": 4.49},
    {"name": "Outstanding", "minScore": 4.50, "maxScore": 5.00},
]

WEIGHTS = {"GOAL": 50, "QUALITY": 20, "PRODUCTIVITY": 15, "BEHAVIOUR": 10, "ATTENDANCE": 5}

GOALS = {
    "HR": (
        ("Reduce recruitment turnaround time", "Business Goals", 40, 30, "days"),
        ("Improve employee retention", "Teamwork & Collaboration", 35, 90, "%"),
        ("Complete employee documentation", "Compliance & Discipline", 25, 100, "%"),
    ),
    "SALES": (
        ("Achieve annual sales targets", "Business Goals", 40, 100, "%"),
        ("Increase customer acquisition", "Customer Satisfaction", 35, 24, "accounts"),
        ("Improve collection efficiency", "Productivity & Efficiency", 25, 95, "%"),
    ),
    "ADMIN": (
        ("Improve administrative turnaround", "Productivity & Efficiency", 40, 95, "%"),
        ("Complete statutory registers on time", "Compliance & Discipline", 35, 100, "%"),
        ("Improve internal service feedback", "Customer Satisfaction", 25, 4.5, "score"),
    ),
    "Maintainance": (
        ("Improve equipment availability", "Business Goals", 40, 95, "%"),
        ("Reduce breakdown frequency", "Quality of Work", 35, 8, "events"),
        ("Complete preventive maintenance", "Compliance & Discipline", 25, 100, "%"),
    ),
    "Service": (
        ("Improve first-time resolution", "Quality of Work", 40, 90, "%"),
        ("Reduce operational downtime", "Productivity & Efficiency", 35, 12, "hours"),
        ("Improve process compliance", "Compliance & Discipline", 25, 100, "%"),
    ),
    "Parts": (
        ("Improve parts availability", "Business Goals", 40, 96, "%"),
        ("Reduce order fulfilment time", "Productivity & Efficiency", 35, 3, "days"),
        ("Improve stock accuracy", "Quality of Work", 25, 99, "%"),
    ),
}

DEFAULT_GOALS = (
    ("Deliver assigned work on time", "Productivity & Efficiency", 40, 95, "%"),
    ("Maintain quality of work", "Quality of Work", 35, 98, "%"),
    ("Complete required compliance tasks", "Compliance & Discipline", 25, 100, "%"),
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


def _scalar(connection, sql: str, params: dict | None = None):
    return connection.execute(text(sql), params or {}).scalar()


def _rows(connection, sql: str, params: dict | None = None):
    return connection.execute(text(sql), params or {}).mappings().all()


def _insert(connection, sql: str, params: dict) -> int:
    return int(connection.execute(text(sql), params).scalar())


def _ensure_training_columns(connection) -> None:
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


def _user_id(connection) -> int:
    user_id = _scalar(connection, "SELECT TOP 1 id FROM core.app_user WHERE is_active = 1 ORDER BY id")
    if user_id is None:
        raise SystemExit("No active application user is available for CreatedBy.")
    return int(user_id)


def _cycle_id(connection, name: str) -> int | None:
    value = _scalar(connection, "SELECT id FROM hr.performance_cycle WHERE name = :name", {"name": name})
    return int(value) if value is not None else None


def _ensure_cycle(connection, user_id: int, name: str, cycle_type: str, year: str, start: date, end: date, status: str, note: str) -> int:
    existing = _cycle_id(connection, name)
    if existing:
        return existing
    cycle_id = _insert(
        connection,
        """
        INSERT INTO hr.performance_cycle
            (name, cycle_type, financial_year, period_start, period_end, status, eligibility_note, description,
             selection_mode, employment_status, exclude_probation, created_by_user_id)
        OUTPUT INSERTED.id
        VALUES (:name, :cycle_type, :year, :start, :end, :status, :note, :note, N'All', N'Active', 1, :user_id)
        """,
        {
            "name": name,
            "cycle_type": cycle_type,
            "year": year,
            "start": start,
            "end": end,
            "status": status,
            "note": note,
            "user_id": user_id,
        },
    )
    connection.execute(
        text(
            """
            INSERT INTO hr.performance_cycle_audit (cycle_id, action, comments, created_by_user_id)
            VALUES (:id, N'Created', :note, :user_id)
            """
        ),
        {"id": cycle_id, "note": note, "user_id": user_id},
    )
    return cycle_id


def _ensure_stages(connection, cycle_id: int) -> None:
    for code, due in STAGE_DUE.items():
        exists = _scalar(
            connection,
            "SELECT id FROM hr.performance_cycle_stage WHERE cycle_id = :id AND stage_code = :code",
            {"id": cycle_id, "code": code},
        )
        if exists is None:
            connection.execute(
                text(
                    """
                    INSERT INTO hr.performance_cycle_stage (cycle_id, stage_code, due_on, status)
                    VALUES (:id, :code, :due, N'Open')
                    """
                ),
                {"id": cycle_id, "code": code, "due": due},
            )
        else:
            connection.execute(
                text("UPDATE hr.performance_cycle_stage SET due_on = :due WHERE id = :id"),
                {"due": due, "id": exists},
            )


def _ensure_library(connection, user_id: int) -> None:
    departments = {row["name"]: row["id"] for row in _rows(connection, "SELECT id, name FROM hr.department")}
    for department, goals in GOALS.items():
        department_id = departments.get(department)
        for name, category, weight, _target, _unit in goals:
            exists = _scalar(connection, "SELECT id FROM hr.performance_goal WHERE name = :name AND is_library = 1", {"name": name})
            if exists is None:
                connection.execute(
                    text(
                        """
                        INSERT INTO hr.performance_goal
                            (name, category, department_id, description, default_weight, is_library, created_by_user_id)
                        VALUES (:name, :category, :department_id, :description, :weight, 1, :user_id)
                        """
                    ),
                    {
                        "name": name,
                        "category": {
                            "Business Goals": "Business",
                            "Teamwork & Collaboration": "Teamwork",
                            "Compliance & Discipline": "Compliance",
                            "Customer Satisfaction": "Customer",
                            "Productivity & Efficiency": "Productivity",
                            "Quality of Work": "Quality",
                        }.get(category, "Library"),
                        "department_id": department_id,
                        "description": f"{MARKER} {name}",
                        "weight": weight,
                        "user_id": user_id,
                    },
                )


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
        {"cycle_id": cycle_id, "employee_id": employee_id, "due": STAGE_DUE["GOAL"], "user_id": user_id},
    )


def _has_protected_goals(connection, member_id: int) -> bool:
    rows = _rows(
        connection,
        "SELECT description FROM hr.performance_goal_assignment WHERE cycle_employee_id = :id",
        {"id": member_id},
    )
    if not rows:
        return False
    return any(MARKER not in str(row["description"] or "") for row in rows)


def _already_seeded(connection, member_id: int) -> bool:
    return (
        _scalar(
            connection,
            """
            SELECT TOP 1 id FROM hr.performance_goal_assignment
            WHERE cycle_employee_id = :id AND CHARINDEX(:marker, description) = 1
            """,
            {"id": member_id, "marker": MARKER},
        )
        is not None
    )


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


def _assign_goals(connection, member_id: int, department: str | None, index: int, user_id: int) -> list[dict]:
    templates = GOALS.get(department or "", DEFAULT_GOALS)
    assigned = []
    parts = _score_parts(index)
    for name, category, weight, target, unit in templates:
        actual = round(float(target) * (0.72 + (index % 5) * 0.06), 2)
        if unit == "events" or unit == "hours" or unit == "days":
            actual = round(float(target) * (1.15 - (index % 4) * 0.08), 2)
        goal_id = _insert(
            connection,
            """
            INSERT INTO hr.performance_goal_assignment
                (cycle_employee_id, name, category_name, description, period_start, target_value, actual_value,
                 weightage, due_on, status, self_rating, manager_rating, created_by_user_id)
            OUTPUT INSERTED.id
            VALUES (:member_id, :name, :category, :description, :start, :target, :actual, :weight, :due,
                    N'Assigned', :self_rating, :manager_rating, :user_id)
            """,
            {
                "member_id": member_id,
                "name": name,
                "category": category,
                "description": f"{MARKER} {name}",
                "start": date(2026, 4, 1),
                "target": target,
                "actual": actual,
                "weight": weight,
                "due": date(2027, 3, 15),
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
            {"id": goal_id, "message": f"{MARKER} Goal assigned.", "user_id": user_id},
        )
        for kpi_name, kpi_weight, kpi_unit in KPIS:
            connection.execute(
                text(
                    """
                    INSERT INTO hr.performance_goal_kpi
                        (assignment_id, name, description, measure_type, target_text, unit, weightage, frequency, created_by_user_id)
                    VALUES (:assignment_id, :name, :description, N'Percent', :target, :unit, :weight, N'Quarterly', :user_id)
                    """
                ),
                {
                    "assignment_id": goal_id,
                    "name": f"{name}: {kpi_name}",
                    "description": f"{MARKER} {kpi_name}",
                    "target": str(target),
                    "unit": kpi_unit if kpi_name != "Stakeholder feedback" else unit,
                    "weight": kpi_weight,
                    "user_id": user_id,
                },
            )
        assigned.append({"id": goal_id, "weightage": weight, "target": target, "actual": actual})
    return assigned


def _history(connection, member_id: int, stage: str, action: str, user_id: int) -> None:
    connection.execute(
        text(
            """
            INSERT INTO hr.performance_workflow_history (cycle_employee_id, stage, action, comments, created_by_user_id)
            VALUES (:id, :stage, :action, :comments, :user_id)
            """
        ),
        {"id": member_id, "stage": stage, "action": action, "comments": MARKER, "user_id": user_id},
    )


def _advance(connection, member_id: int, employee: dict, stage: str, index: int, user_id: int) -> None:
    parts = _score_parts(index)
    score = weighted_score(parts, WEIGHTS)
    rating = rating_name(score, BANDS)
    manager_id = employee["reporting_manager_id"]
    hod_id = employee["head_employee_id"]
    order = list(PLAN)
    reached = order.index(stage)

    if reached > order.index("CONFIRM"):
        connection.execute(
            text(
                """
                INSERT INTO hr.performance_goal_confirmation (cycle_employee_id, decision, comments, created_by_user_id)
                VALUES (:id, N'Accepted', :comments, :user_id)
                """
            ),
            {"id": member_id, "comments": f"{MARKER} Goals confirmed.", "user_id": user_id},
        )
        _history(connection, member_id, "CONFIRM", "Goals confirmed", user_id)

    if reached >= order.index("SELF"):
        submitted = stage != "SELF"
        connection.execute(
            text(
                """
                INSERT INTO hr.performance_self_review
                    (cycle_employee_id, goals_comment, competencies, achievements, challenges, overall_comments,
                     quality_score, productivity_score, behaviour_score, attendance_score, status, submitted_at, updated_by_user_id)
                VALUES (:id, :goals, :competencies, :achievements, :challenges, :comments,
                        :quality, :productivity, :behaviour, :attendance, :status,
                        CASE WHEN :status = N'Submitted' THEN SYSUTCDATETIME() ELSE NULL END, :user_id)
                """
            ),
            {
                "id": member_id,
                "goals": f"{MARKER} Goal achievement recorded against assigned targets.",
                "competencies": "Communication, ownership and time management.",
                "achievements": f"{MARKER} Completed the main cycle deliverables for the current role.",
                "challenges": "Balancing urgent field or office requests with planned work.",
                "comments": f"{MARKER} Self assessment for development review.",
                "quality": parts["QUALITY"],
                "productivity": parts["PRODUCTIVITY"],
                "behaviour": parts["BEHAVIOUR"],
                "attendance": parts["ATTENDANCE"],
                "status": "Submitted" if submitted else "Draft",
                "user_id": user_id,
            },
        )
        if submitted:
            _history(connection, member_id, "SELF", "Self assessment submitted", user_id)

    if reached >= order.index("MANAGER"):
        submitted = stage != "MANAGER"
        connection.execute(
            text(
                """
                INSERT INTO hr.performance_manager_review
                    (cycle_employee_id, reviewer_employee_id, rating, strengths, improvements, comments, status, submitted_at, updated_by_user_id)
                VALUES (:id, :reviewer, :rating, :strengths, :improvements, :comments, :status,
                        CASE WHEN :status = N'Submitted' THEN SYSUTCDATETIME() ELSE NULL END, :user_id)
                """
            ),
            {
                "id": member_id,
                "reviewer": manager_id,
                "rating": parts["GOAL"],
                "strengths": "Reliable delivery and cooperation with the team.",
                "improvements": "Tighten follow-up on open actions.",
                "comments": f"{MARKER} Manager review using the mapped reporting manager.",
                "status": "Submitted" if submitted else "Draft",
                "user_id": user_id,
            },
        )
        if submitted:
            _history(connection, member_id, "MANAGER", "Manager review submitted", user_id)

    if reached >= order.index("HOD"):
        submitted = stage != "HOD"
        connection.execute(
            text(
                """
                INSERT INTO hr.performance_hod_review
                    (cycle_employee_id, reviewer_employee_id, rating, recommendation, comments, status, submitted_at, updated_by_user_id)
                VALUES (:id, :reviewer, :rating, :recommendation, :comments, :status,
                        CASE WHEN :status = N'Submitted' THEN SYSUTCDATETIME() ELSE NULL END, :user_id)
                """
            ),
            {
                "id": member_id,
                "reviewer": hod_id,
                "rating": parts["QUALITY"],
                "recommendation": "Continue in role with the recorded development plan.",
                "comments": f"{MARKER} HOD review using the department head mapping.",
                "status": "Submitted" if submitted else "Draft",
                "user_id": user_id,
            },
        )
        if submitted:
            _history(connection, member_id, "HOD", "HOD review submitted", user_id)

    calibrated = score
    if reached >= order.index("CALIBRATION"):
        change = index % 3
        if change == 1:
            calibrated = min(5.0, round(score + 0.2, 2))
            reason = f"{MARKER} Raised after calibration because peer scores in the department were higher."
        elif change == 2:
            calibrated = max(1.0, round(score - 0.2, 2))
            reason = f"{MARKER} Lowered after calibration to align with the department distribution."
        else:
            reason = f"{MARKER} Rating retained after calibration."
        connection.execute(
            text(
                """
                INSERT INTO hr.performance_calibration
                    (cycle_employee_id, original_rating, adjusted_rating, reason, potential, created_by_user_id)
                VALUES (:id, :original, :adjusted, :reason, :potential, :user_id)
                """
            ),
            {
                "id": member_id,
                "original": score,
                "adjusted": calibrated,
                "reason": reason,
                "potential": ("High", "Medium", "Low")[index % 3],
                "user_id": user_id,
            },
        )
        if stage != "CALIBRATION":
            _history(connection, member_id, "CALIBRATION", "Calibration submitted", user_id)
        score = calibrated
        rating = rating_name(score, BANDS)

    if reached >= order.index("APPROVAL") or stage == "APPROVAL":
        if stage == "APPROVAL":
            decision = (None, "Rejected", "Hold")[index % 3]
        else:
            decision = "Approved"
        if decision:
            increment = 8 if score >= 4.5 else 6 if score >= 3.5 else 4 if score >= 2.5 else 0
            connection.execute(
                text(
                    """
                    INSERT INTO hr.performance_approval
                        (cycle_employee_id, decision, comments, increment_percent, created_by_user_id)
                    VALUES (:id, :decision, :comments, :increment, :user_id)
                    """
                ),
                {
                    "id": member_id,
                    "decision": decision,
                    "comments": f"{MARKER} Final approval sample. Increment is a recommendation only.",
                    "increment": increment if decision == "Approved" else None,
                    "user_id": user_id,
                },
            )
            if decision == "Approved":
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
                connection.execute(
                    text("UPDATE hr.performance_cycle_employee SET increment_percent = :increment WHERE id = :id"),
                    {"increment": increment, "id": member_id},
                )
            _history(connection, member_id, "APPROVAL", decision, user_id)

    if reached >= order.index("DEVELOPMENT"):
        ctc = _scalar(
            connection,
            """
            SELECT TOP 1 annual_ctc FROM hr.salary_structure
            WHERE employee_id = :id AND approval_status = N'Approved'
            ORDER BY effective_from DESC
            """,
            {"id": employee["id"]},
        )
        increment = _scalar(connection, "SELECT increment_percent FROM hr.performance_cycle_employee WHERE id = :id", {"id": member_id}) or 0
        previous = float(ctc) if ctc is not None else None
        revised = round(previous * (1 + float(increment) / 100), 2) if previous is not None else None
        body = (
            f"{MARKER} Sample appraisal letter for development review. "
            f"{employee['first_name']} ({employee['employee_code']}) completed the cycle with rating {rating} and score {score}. "
            f"Recommended increment {increment}% is not applied to payroll."
        )
        if previous is not None:
            body += f" Previous CTC {previous:.2f}; recommended revised CTC {revised:.2f}."
        connection.execute(
            text(
                """
                INSERT INTO hr.performance_appraisal_letter (cycle_employee_id, status, body, published_at, created_by_user_id)
                VALUES (:id, N'Published', :body, SYSUTCDATETIME(), :user_id)
                """
            ),
            {"id": member_id, "body": body, "user_id": user_id},
        )
        _history(connection, member_id, "LETTER", "Appraisal letter published", user_id)

    if reached >= order.index("DEVELOPMENT"):
        programme, category, gap = TRAINING[index % len(TRAINING)]
        trainer = manager_id or hod_id
        connection.execute(
            text(
                """
                INSERT INTO hr.performance_development_plan
                    (cycle_employee_id, skill_gap, training, trainer_employee_id, due_on, progress, status,
                     category, start_on, end_on, hours, cost, attendance, feedback_score, created_by_user_id)
                VALUES (:id, :gap, :training, :trainer, :due, :progress, :status,
                        :category, :start_on, :end_on, :hours, :cost, :attendance, :feedback, :user_id)
                """
            ),
            {
                "id": member_id,
                "gap": f"{MARKER} {gap}",
                "training": programme,
                "trainer": trainer,
                "due": date(2027, 3, 15),
                "progress": 100 if stage == "CLOSED" else 40 + (index % 4) * 15,
                "status": "Completed" if stage == "CLOSED" else "Open",
                "category": category,
                "start_on": date(2027, 1, 12),
                "end_on": date(2027, 2, 20),
                "hours": 8 + (index % 3) * 4,
                "cost": 2500 + (index % 5) * 500,
                "attendance": "Present" if stage == "CLOSED" else "Scheduled",
                "feedback": 4.2 if stage == "CLOSED" else None,
                "user_id": user_id,
            },
        )

    status = "Closed" if stage == "CLOSED" else "Rejected" if stage == "APPROVAL" and index % 3 == 1 else "Open"
    connection.execute(
        text(
            """
            UPDATE hr.performance_cycle_employee
            SET stage = :stage, status = :status, due_on = :due,
                final_score = :score, final_rating = :rating,
                updated_at = SYSUTCDATETIME(), updated_by_user_id = :user_id
            WHERE id = :id
            """
        ),
        {
            "stage": stage,
            "status": status,
            "due": STAGE_DUE[stage],
            "score": score if reached >= order.index("MANAGER") else None,
            "rating": rating if reached >= order.index("MANAGER") else None,
            "user_id": user_id,
            "id": member_id,
        },
    )


def _seed_cycle_members(connection, cycle_id: int, employees: list, user_id: int, closed: bool = False) -> tuple[int, int]:
    seeded = 0
    skipped = 0
    for index, employee in enumerate(employees):
        member_id = _enroll(connection, cycle_id, int(employee["id"]), user_id)
        if _has_protected_goals(connection, member_id) or _already_seeded(connection, member_id):
            skipped += 1
            continue
        _assign_goals(connection, member_id, employee["department_name"], index, user_id)
        stage = "CLOSED" if closed else PLAN[index % len(PLAN)]
        if stage == "GOAL":
            connection.execute(
                text("UPDATE hr.performance_cycle_employee SET due_on = :due WHERE id = :id"),
                {"due": STAGE_DUE["GOAL"], "id": member_id},
            )
            _history(connection, member_id, "GOAL", "Goals assigned", user_id)
        else:
            _advance(connection, member_id, employee, stage, index, user_id)
        seeded += 1
    return seeded, skipped


def main() -> None:
    engine = _engine()
    with engine.begin() as connection:
        name = _scalar(connection, "SELECT DB_NAME()")
        print(f"database {name}", flush=True)
        if name != "TrishulDev":
            raise SystemExit("Refusing to seed performance data because this is not TrishulDev.")
        raise SystemExit("Use scripts.seed_performance_fy. FY 2026-27 must stay open for manual entry.")
        _ensure_training_columns(connection)
        user_id = _user_id(connection)
        _ensure_library(connection, user_id)

        annual_id = _cycle_id(connection, ANNUAL_NAME)
        if annual_id is None:
            annual_id = _ensure_cycle(
                connection,
                user_id,
                ANNUAL_NAME,
                "Annual",
                "2026-27",
                date(2026, 4, 1),
                date(2027, 3, 31),
                "Published",
                f"{MARKER} Annual cycle",
            )
        _ensure_stages(connection, annual_id)

        mid_id = _ensure_cycle(
            connection,
            user_id,
            MIDYEAR_NAME,
            "Half-Yearly",
            "2026-27",
            date(2026, 4, 1),
            date(2026, 9, 30),
            "Draft",
            f"{MARKER} Mid-year draft cycle",
        )
        _ensure_stages(connection, mid_id)

        prior_id = _ensure_cycle(
            connection,
            user_id,
            PRIOR_NAME,
            "Annual",
            "2025-26",
            date(2025, 4, 1),
            date(2026, 3, 31),
            "Closed",
            f"{MARKER} Closed prior-year cycle",
        )
        _ensure_stages(connection, prior_id)

        employees = _employees(connection)
        seeded, skipped = _seed_cycle_members(connection, annual_id, employees, user_id)
        prior_seeded, prior_skipped = _seed_cycle_members(connection, prior_id, employees[:8], user_id, closed=True)
        connection.execute(
            text(
                """
                INSERT INTO hr.performance_cycle_audit (cycle_id, action, comments, created_by_user_id)
                VALUES (:id, N'Seeded', :comments, :user_id)
                """
            ),
            {
                "id": annual_id,
                "comments": f"{MARKER} Seeded {seeded} appraisals; skipped {skipped} existing records.",
                "user_id": user_id,
            },
        )
        print(f"annual cycle {annual_id} seeded {seeded} skipped {skipped}", flush=True)
        print(f"mid-year cycle {mid_id} draft", flush=True)
        print(f"prior cycle {prior_id} seeded {prior_seeded} skipped {prior_skipped}", flush=True)
        print(f"active employees used {len(employees)}", flush=True)


if __name__ == "__main__":
    main()
