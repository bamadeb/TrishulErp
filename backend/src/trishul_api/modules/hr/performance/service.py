"""Appraisal workflow stored on hr.performance_* and the existing employee record."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import ApiError, Forbidden, NotFound
from trishul_api.db.models import Notification
from trishul_api.modules.hr.performance.letter import appraisal_pdf
from trishul_api.modules.hr.performance.scoring import (
    STAGES,
    as_float,
    goal_score,
    next_stage,
    previous_stage,
    rating_name,
    weighted_score,
)

PERFORMANCE_PERMISSIONS = (
    "hr.performance.view",
    "hr.performance.manage",
    "hr.performance.self",
    "hr.performance.review",
    "hr.performance.approve",
    "hr.performance.configure",
)

_STAGE_DUE = (
    ("GOAL", 15),
    ("CONFIRM", 7),
    ("SELF", 14),
    ("MANAGER", 10),
    ("HOD", 7),
    ("CALIBRATION", 7),
    ("APPROVAL", 7),
    ("LETTER", 5),
    ("DEVELOPMENT", 30),
    ("CLOSED", 0),
)


def _camel(key: str) -> str:
    head, *rest = key.split("_")
    return head + "".join(part[:1].upper() + part[1:] for part in rest)


def _value(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat(sep=" ", timespec="seconds")
    if isinstance(value, date):
        return value.isoformat()
    return value


def _row(row: Any) -> dict[str, Any]:
    return {_camel(key): _value(value) for key, value in row._mapping.items()}


class PerformanceService:
    def __init__(self, db: Session) -> None:
        self._db = db

    def dashboard(self, actor: CurrentUser, filters: dict[str, Any]) -> dict[str, Any]:
        self._need_any(actor)
        cycle_id = filters.get("cycleId")
        department_id = filters.get("departmentId")
        where, params = self._member_filter(actor, cycle_id, department_id)
        counts = self._one(
            f"""
            SELECT COUNT(*) AS total_eligible,
              SUM(CASE WHEN m.stage NOT IN (N'GOAL') THEN 1 ELSE 0 END) AS goal_setting,
              SUM(CASE WHEN m.stage NOT IN (N'GOAL', N'CONFIRM', N'SELF') THEN 1 ELSE 0 END) AS self_done,
              SUM(CASE WHEN m.stage = N'MANAGER' THEN 1 ELSE 0 END) AS manager_pending,
              SUM(CASE WHEN m.stage = N'HOD' THEN 1 ELSE 0 END) AS hod_pending,
              SUM(CASE WHEN m.stage IN (N'LETTER', N'DEVELOPMENT', N'CLOSED') THEN 1 ELSE 0 END) AS final_approved
            FROM hr.performance_cycle_employee m
            JOIN core.employee e ON e.id = m.employee_id
            LEFT JOIN hr.department d ON d.id = e.department_id
            WHERE 1 = 1 {where}
            """,
            params,
        ) or {}
        pending = self._rows(
            f"""
            SELECT TOP 8 m.id, m.stage, m.status, m.due_on,
                   LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N''))) AS employee_name,
                   e.employee_code, d.name AS department_name
            FROM hr.performance_cycle_employee m
            JOIN core.employee e ON e.id = m.employee_id
            LEFT JOIN hr.department d ON d.id = e.department_id
            WHERE m.stage <> N'CLOSED' {where}
            ORDER BY m.due_on, m.id
            """,
            params,
        )
        return {
            "kpis": counts,
            "pending": pending,
            "cycles": self.cycles(actor)["items"],
            "departments": self._rows("SELECT id, name FROM hr.department WHERE is_active = 1 ORDER BY name"),
            "designations": self._rows("SELECT id, name, department_id FROM hr.designation WHERE is_active = 1 ORDER BY name"),
            "financialYears": self._financial_years(),
            "stages": list(STAGES),
        }

    def cycles(self, actor: CurrentUser) -> dict[str, Any]:
        self._need_any(actor)
        scope = self._scope(actor)
        items = self._rows(
            """
            SELECT c.*,
              (SELECT COUNT(*) FROM hr.performance_cycle_employee m WHERE m.cycle_id = c.id) AS eligible_count,
              (SELECT COUNT(*) FROM hr.performance_cycle_employee m WHERE m.cycle_id = c.id AND m.stage = N'CLOSED') AS completed_count,
              (SELECT COUNT(*) FROM hr.performance_cycle_employee m WHERE m.cycle_id = c.id AND m.stage NOT IN (N'GOAL', N'CLOSED')) AS started_count
            FROM hr.performance_cycle c
            WHERE :scope = N'all'
               OR (c.status <> N'Draft' AND EXISTS (
                    SELECT 1
                    FROM hr.performance_cycle_employee m
                    JOIN core.employee e ON e.id = m.employee_id
                    LEFT JOIN hr.department d ON d.id = e.department_id
                    WHERE m.cycle_id = c.id
                      AND (
                        (:scope = N'self' AND m.employee_id = :me)
                        OR (:scope = N'team' AND (m.employee_id = :me OR e.reporting_manager_id = :me OR d.head_employee_id = :me))
                      )
               ))
            ORDER BY c.id DESC
            """,
            {"scope": scope, "me": actor.employee_id or 0},
        )
        scopes = self._rows("SELECT cycle_id, department_id, designation_id, employee_id FROM hr.performance_cycle_scope")
        stages = self._rows("SELECT cycle_id, stage_code, due_on FROM hr.performance_cycle_stage")
        for item in items:
            own = [row for row in scopes if row["cycleId"] == item["id"]]
            item["departmentIds"] = [row["departmentId"] for row in own if row.get("departmentId")]
            item["designationIds"] = [row["designationId"] for row in own if row.get("designationId")]
            item["employeeIds"] = [row["employeeId"] for row in own if row.get("employeeId")]
            item["deadlines"] = {row["stageCode"]: row["dueOn"] for row in stages if row["cycleId"] == item["id"]}
            item["displayStatus"] = self._display_status(item)
        return {"items": items}

    def cycle_detail(self, actor: CurrentUser, cycle_id: int) -> dict[str, Any]:
        self._need_any(actor)
        row = next((item for item in self.cycles(actor)["items"] if item["id"] == cycle_id), None)
        if row is None:
            raise NotFound("Appraisal cycle not found.")
        row["audit"] = self._rows(
            "SELECT action, comments, created_at FROM hr.performance_cycle_audit WHERE cycle_id=:id ORDER BY id DESC",
            {"id": cycle_id},
        )
        return row

    def save_cycle(self, actor: CurrentUser, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.performance.manage")
        values, department_ids, designation_ids, employee_ids, deadlines = self._cycle_values(body, require_deadlines=False)
        values["user_id"] = actor.id
        cycle_id = body.get("id")
        if cycle_id:
            current = self._one("SELECT status FROM hr.performance_cycle WHERE id=:id", {"id": int(cycle_id)})
            if not current or current.get("status") != "Draft":
                raise ApiError("Only a draft cycle can be edited.")
            self._exec(
                """
                UPDATE hr.performance_cycle
                SET name=:name, cycle_type=:cycle_type, financial_year=:financial_year,
                    period_start=:period_start, period_end=:period_end, eligibility_note=:eligibility_note,
                    description=:description, selection_mode=:selection_mode, employment_status=:employment_status,
                    min_service_months=:min_service_months, exclude_probation=:exclude_probation, joining_before=:joining_before,
                    department_id=:department_id, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
                WHERE id=:id AND status=N'Draft'
                """,
                {**values, "id": int(cycle_id)},
            )
            cycle_id = int(cycle_id)
            action = "Updated"
        else:
            cycle_id = self._insert(
                """
                INSERT INTO hr.performance_cycle
                    (name, cycle_type, financial_year, period_start, period_end, eligibility_note, description,
                     selection_mode, employment_status, min_service_months, exclude_probation, joining_before, department_id, created_by_user_id)
                OUTPUT INSERTED.id
                VALUES (:name, :cycle_type, :financial_year, :period_start, :period_end, :eligibility_note, :description,
                        :selection_mode, :employment_status, :min_service_months, :exclude_probation, :joining_before, :department_id, :user_id)
                """,
                values,
            )
            action = "Created"
        self._store_scope(cycle_id, department_ids, designation_ids, employee_ids)
        self._store_deadlines(cycle_id, deadlines, values["period_end"])
        self._audit(cycle_id, actor, action, values["name"])
        self._db.commit()
        return {"id": int(cycle_id)}

    def eligibility(self, actor: CurrentUser, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.performance.manage", "hr.performance.view", "hr.performance.approve")
        values, department_ids, designation_ids, employee_ids, _deadlines = self._cycle_values(body, require_deadlines=False, require_selection=False)
        rules = {row["code"]: row["isActive"] for row in self._rows("SELECT code, is_active FROM hr.performance_rating_config WHERE kind=N'eligibility'")}
        people = self._rows(
            """
            SELECT e.id, e.employee_code, e.status, e.is_active, e.date_of_joining, e.date_of_exit,
                   e.department_id, e.designation_id, e.reporting_manager_id,
                   LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N''))) AS name,
                   d.name AS department_name, d.head_employee_id,
                   g.name AS designation_name,
                   LTRIM(RTRIM(mgr.first_name + N' ' + ISNULL(mgr.last_name, N''))) AS manager_name,
                   LTRIM(RTRIM(hod.first_name + N' ' + ISNULL(hod.last_name, N''))) AS hod_name
            FROM core.employee e
            LEFT JOIN hr.department d ON d.id = e.department_id
            LEFT JOIN hr.designation g ON g.id = e.designation_id
            LEFT JOIN core.employee mgr ON mgr.id = e.reporting_manager_id
            LEFT JOIN core.employee hod ON hod.id = d.head_employee_id
            """
        )
        assigned = set()
        if body.get("id"):
            assigned = {row["employeeId"] for row in self._rows("SELECT employee_id FROM hr.performance_cycle_employee WHERE cycle_id=:id", {"id": int(body["id"])})}
        eligible, excluded = [], []
        for person in people:
            reason = self._exclude_reason(person, values, department_ids, designation_ids, employee_ids, rules, assigned)
            card = {
                "id": person["id"],
                "employeeCode": person.get("employeeCode"),
                "name": person.get("name"),
                "departmentName": person.get("departmentName"),
                "designationName": person.get("designationName"),
                "dateOfJoining": person.get("dateOfJoining"),
                "managerName": person.get("managerName"),
                "hodName": person.get("hodName"),
                "flag": self._flag(person),
            }
            if reason:
                excluded.append({**card, "reason": reason})
            else:
                eligible.append(card)
        rows = eligible + excluded
        return {
            "eligible": eligible,
            "excluded": excluded,
            "totalCount": len(rows),
            "eligibleCount": len(eligible),
            "excludedCount": len(excluded),
            "missingManagerCount": sum(1 for row in rows if "reporting manager" in (row.get("flag") or "")),
            "missingHodCount": sum(1 for row in rows if "HOD" in (row.get("flag") or "")),
        }

    def publish_cycle(self, actor: CurrentUser, cycle_id: int) -> dict[str, Any]:
        self._need(actor, "hr.performance.manage")
        cycle = self.cycle_detail(actor, cycle_id)
        if cycle["status"] != "Draft":
            raise ApiError("Only a draft cycle can be published.")
        preview = self.eligibility(actor, cycle)
        if not preview["eligibleCount"]:
            raise ApiError("No eligible employee matches this cycle.")
        self._exec(
            "UPDATE hr.performance_cycle SET status=N'Published', updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
            {"id": cycle_id, "user_id": actor.id},
        )
        enrolled = self._enroll(actor, cycle_id, [int(row["id"]) for row in preview["eligible"]])
        self._audit(cycle_id, actor, "Published", f"{enrolled} employees assigned")
        self._db.commit()
        return {"id": cycle_id, "status": "Published", "enrolled": enrolled}

    def close_cycle(self, actor: CurrentUser, cycle_id: int) -> dict[str, Any]:
        self._need(actor, "hr.performance.manage")
        open_rows = self._one(
            "SELECT COUNT(*) AS total FROM hr.performance_cycle_employee WHERE cycle_id=:id AND stage <> N'CLOSED'",
            {"id": cycle_id},
        )
        if int((open_rows or {}).get("total") or 0):
            raise ApiError("Close every employee appraisal before closing the cycle.")
        self._exec(
            "UPDATE hr.performance_cycle SET status=N'Closed', updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
            {"id": cycle_id, "user_id": actor.id},
        )
        self._audit(cycle_id, actor, "Closed", "")
        self._db.commit()
        return {"id": cycle_id, "status": "Closed"}

    def employees(self, actor: CurrentUser, filters: dict[str, Any]) -> dict[str, Any]:
        self._need_any(actor)
        where, params = self._member_filter(actor, filters.get("cycleId"), filters.get("departmentId"))
        stage = filters.get("stage")
        search = f"%{str(filters.get('search')).strip()}%" if filters.get("search") else None
        page = max(int(filters.get("page") or 1), 1)
        limit = min(max(int(filters.get("pageSize") or 25), 1), 100)
        params.update({"stage": stage or None, "search": search, "offset": (page - 1) * limit, "limit": limit})
        extra = " AND (:stage IS NULL OR m.stage = :stage) AND (:search IS NULL OR e.first_name LIKE :search OR e.employee_code LIKE :search OR e.last_name LIKE :search)"
        items = self._rows(
            f"""
            SELECT m.*, LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N''))) AS employee_name,
                   e.employee_code, d.name AS department_name, g.name AS designation_name,
                   LTRIM(RTRIM(mgr.first_name + N' ' + ISNULL(mgr.last_name, N''))) AS manager_name
            FROM hr.performance_cycle_employee m
            JOIN core.employee e ON e.id = m.employee_id
            LEFT JOIN hr.department d ON d.id = e.department_id
            LEFT JOIN hr.designation g ON g.id = e.designation_id
            LEFT JOIN core.employee mgr ON mgr.id = e.reporting_manager_id
            WHERE 1 = 1 {where} {extra}
            ORDER BY m.id DESC OFFSET :offset ROWS FETCH NEXT :limit ROWS ONLY
            """,
            params,
        )
        total = self._one(
            f"""
            SELECT COUNT(*) AS total
            FROM hr.performance_cycle_employee m
            JOIN core.employee e ON e.id = m.employee_id
            LEFT JOIN hr.department d ON d.id = e.department_id
            WHERE 1 = 1 {where} {extra}
            """,
            params,
        )
        return {"items": items, "total": int((total or {}).get("total") or 0)}

    def goal_board(self, actor: CurrentUser, filters: dict[str, Any]) -> dict[str, Any]:
        self._need_any(actor)
        mine = str(filters.get("mine") or "").lower() in {"1", "true", "yes"}
        where, params = self._member_filter(actor, filters.get("cycleId"), filters.get("departmentId"))
        if mine:
            where += " AND m.employee_id = :mine"
            params["mine"] = actor.employee_id or 0
        search = f"%{str(filters.get('search')).strip()}%" if str(filters.get("search") or "").strip() else None
        status = str(filters.get("goalStatus") or "").strip() or None
        page = max(int(filters.get("page") or 1), 1)
        limit = min(max(int(filters.get("pageSize") or 10), 1), 50)
        params.update({"search": search, "goal_status": status, "offset": (page - 1) * limit, "limit": limit})
        base = f"""
            FROM hr.performance_cycle_employee m
            JOIN hr.performance_cycle c ON c.id = m.cycle_id AND c.status = N'Published'
            JOIN core.employee e ON e.id = m.employee_id
            LEFT JOIN hr.department d ON d.id = e.department_id
            LEFT JOIN hr.designation g ON g.id = e.designation_id
            WHERE 1 = 1 {where}
        """
        status_sql = """
            CASE
              WHEN m.stage = N'CONFIRM' THEN N'Pending'
              WHEN m.stage = N'GOAL' THEN N'Draft'
              ELSE N'Confirmed'
            END
        """
        summary = self._one(
            f"""
            SELECT COUNT(*) AS total_employees,
              SUM(CASE WHEN goal_count > 0 THEN 1 ELSE 0 END) AS goals_assigned,
              SUM(CASE WHEN stage = N'CONFIRM' THEN 1 ELSE 0 END) AS pending_confirmation,
              SUM(CASE WHEN stage NOT IN (N'GOAL', N'CONFIRM') THEN 1 ELSE 0 END) AS confirmed_goals
            FROM (
              SELECT m.stage,
                (SELECT COUNT(*) FROM hr.performance_goal_assignment a WHERE a.cycle_employee_id = m.id) AS goal_count
              {base}
            ) counted
            """,
            params,
        ) or {}
        items = self._rows(
            f"""
            SELECT m.id, m.stage, m.cycle_id, c.name AS cycle_name,
                   LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N''))) AS employee_name,
                   e.employee_code, d.name AS department_name, g.name AS designation_name,
                   (SELECT COUNT(*) FROM hr.performance_goal_assignment a WHERE a.cycle_employee_id = m.id) AS goal_count,
                   {status_sql} AS goal_status
            {base}
              AND (:search IS NULL OR e.first_name LIKE :search OR e.last_name LIKE :search OR e.employee_code LIKE :search)
              AND (:goal_status IS NULL OR {status_sql} = :goal_status)
            ORDER BY e.first_name, m.id
            OFFSET :offset ROWS FETCH NEXT :limit ROWS ONLY
            """,
            params,
        )
        total = self._one(
            f"""
            SELECT COUNT(*) AS total
            {base}
              AND (:search IS NULL OR e.first_name LIKE :search OR e.last_name LIKE :search OR e.employee_code LIKE :search)
              AND (:goal_status IS NULL OR {status_sql} = :goal_status)
            """,
            params,
        )
        return {"summary": summary, "items": items, "total": int((total or {}).get("total") or 0), "page": page, "pageSize": limit}

    def save_assigned_goal(self, actor: CurrentUser, member_id: int, body: dict[str, Any]) -> dict[str, Any]:
        member = self._member(actor, member_id)
        if member.get("cycleStatus") != "Published":
            raise ApiError("Goals can be assigned only on a published appraisal cycle.")
        if not actor.can("hr.performance.manage"):
            raise Forbidden("You do not have permission to assign goals.")
        if member["stage"] not in {"GOAL", "CONFIRM"} and not body.get("amend"):
            raise ApiError("Confirmed goals need an authorised amendment.")
        name = str(body.get("name") or "").strip()
        category = str(body.get("category") or "").strip()
        start = str(body.get("periodStart") or "")[:10]
        due = str(body.get("dueOn") or "")[:10]
        if not name or not category or not start or not due:
            raise ApiError("Enter the goal category, title and dates.")
        known = {row["name"] for row in self._rows("SELECT name FROM hr.performance_rating_config WHERE kind=N'category' AND is_active=1")}
        if category not in known:
            raise ApiError("Choose a goal category from Performance Settings.")
        cycle = self._require_cycle(int(member["cycleId"]))
        period_start = str(cycle.get("periodStart") or "")[:10]
        period_end = str(cycle.get("periodEnd") or "")[:10]
        if start < period_start or due > period_end or due < start:
            raise ApiError("Goal dates must fall inside the appraisal cycle.")
        kpis = body.get("kpis") or []
        if not kpis:
            raise ApiError("Add at least one KPI.")
        weight = sum(as_float(item.get("weightage")) for item in kpis)
        if abs(weight - 100) > 0.01:
            raise ApiError("KPI weightage must total 100%.")
        goal_id = int(body["id"]) if body.get("id") else None
        existing = self._rows(
            "SELECT id, name FROM hr.performance_goal_assignment WHERE cycle_employee_id=:member_id",
            {"member_id": member_id},
        )
        if any(str(row.get("name") or "").strip().lower() == name.lower() and int(row["id"]) != (goal_id or 0) for row in existing):
            raise ApiError("This goal is already assigned. Open it from the employee's goals and save to update it.")
        values = {
            "member_id": member_id,
            "name": name[:160],
            "category": category[:80],
            "description": str(body.get("description") or "")[:500] or None,
            "period_start": start,
            "due_on": due,
            "weightage": as_float(body.get("weightage")),
            "user_id": actor.id,
        }
        if not values["weightage"]:
            raise ApiError("Enter the goal weightage.")
        if goal_id:
            self._exec(
                """
                UPDATE hr.performance_goal_assignment
                SET name=:name, category_name=:category, description=:description, period_start=:period_start,
                    due_on=:due_on, weightage=:weightage
                WHERE id=:id AND cycle_employee_id=:member_id
                """,
                {**values, "id": int(goal_id)},
            )
            goal_id = int(goal_id)
            self._exec("DELETE FROM hr.performance_goal_kpi WHERE assignment_id=:id", {"id": goal_id})
            message = "Goal amended." if body.get("amend") else "Goal updated."
        else:
            goal_id = self._insert(
                """
                INSERT INTO hr.performance_goal_assignment
                    (cycle_employee_id, name, category_name, description, period_start, target_value, weightage, due_on, status, created_by_user_id)
                OUTPUT INSERTED.id
                VALUES (:member_id, :name, :category, :description, :period_start, 0, :weightage, :due_on, N'Assigned', :user_id)
                """,
                values,
            )
            message = "Goal assigned."
        for item in kpis:
            kpi_name = str(item.get("name") or "").strip()
            if not kpi_name:
                raise ApiError("Every KPI needs a name.")
            self._exec(
                """
                INSERT INTO hr.performance_goal_kpi
                    (assignment_id, name, description, measure_type, target_text, unit, weightage, frequency, created_by_user_id)
                VALUES (:assignment_id, :name, :description, :measure_type, :target_text, :unit, :weightage, :frequency, :user_id)
                """,
                {
                    "assignment_id": goal_id,
                    "name": kpi_name[:160],
                    "description": str(item.get("description") or "")[:500] or None,
                    "measure_type": str(item.get("measureType") or "")[:40] or None,
                    "target_text": str(item.get("targetText") or "")[:80] or None,
                    "unit": str(item.get("unit") or "")[:40] or None,
                    "weightage": as_float(item.get("weightage")),
                    "frequency": str(item.get("frequency") or "")[:40] or None,
                    "user_id": actor.id,
                },
            )
        self._exec(
            "INSERT INTO hr.performance_goal_history (assignment_id, message, created_by_user_id) VALUES (:id, :message, :user_id)",
            {"id": goal_id, "message": message, "user_id": actor.id},
        )
        if body.get("submit") and member["stage"] == "GOAL":
            total = self._one("SELECT SUM(weightage) AS total FROM hr.performance_goal_assignment WHERE cycle_employee_id=:id", {"id": member_id})
            if abs(as_float((total or {}).get("total")) - 100) > 0.01:
                raise ApiError("Goal weightage must total 100% before sending for confirmation.")
            self._move(member, "CONFIRM", actor, "Goals assigned")
        self._db.commit()
        return {"id": goal_id, "memberId": member_id}

    def detail(self, actor: CurrentUser, member_id: int) -> dict[str, Any]:
        member = self._member(actor, member_id)
        goals = self._rows("SELECT * FROM hr.performance_goal_assignment WHERE cycle_employee_id=:id ORDER BY id", {"id": member_id})
        kpis = self._rows(
            """
            SELECT k.* FROM hr.performance_goal_kpi k
            JOIN hr.performance_goal_assignment a ON a.id = k.assignment_id
            WHERE a.cycle_employee_id=:id ORDER BY k.id
            """,
            {"id": member_id},
        )
        for goal in goals:
            goal_key = int(goal["id"])
            goal["kpis"] = [row for row in kpis if int(row.get("assignmentId") or 0) == goal_key]
            for row in goal["kpis"]:
                row["weightage"] = float(row.get("weightage") or 0)
        score = self._score(member_id, goals)
        return {
            "employee": member,
            "goals": goals,
            "confirmation": self._one("SELECT TOP 1 * FROM hr.performance_goal_confirmation WHERE cycle_employee_id=:id ORDER BY id DESC", {"id": member_id}),
            "selfReview": self._one("SELECT * FROM hr.performance_self_review WHERE cycle_employee_id=:id", {"id": member_id}),
            "managerReview": self._one("SELECT * FROM hr.performance_manager_review WHERE cycle_employee_id=:id", {"id": member_id}),
            "hodReview": self._one("SELECT * FROM hr.performance_hod_review WHERE cycle_employee_id=:id", {"id": member_id}),
            "calibration": self._rows("SELECT * FROM hr.performance_calibration WHERE cycle_employee_id=:id ORDER BY id DESC", {"id": member_id}),
            "approvals": self._rows("SELECT * FROM hr.performance_approval WHERE cycle_employee_id=:id ORDER BY id DESC", {"id": member_id}),
            "increment": self._one("SELECT * FROM hr.performance_increment_recommendation WHERE cycle_employee_id=:id", {"id": member_id}),
            "letters": self._rows("SELECT id, status, published_at, created_at FROM hr.performance_appraisal_letter WHERE cycle_employee_id=:id ORDER BY id DESC", {"id": member_id}),
            "development": self._rows("SELECT * FROM hr.performance_development_plan WHERE cycle_employee_id=:id ORDER BY id DESC", {"id": member_id}),
            "history": self._rows("SELECT * FROM hr.performance_workflow_history WHERE cycle_employee_id=:id ORDER BY id DESC", {"id": member_id}),
            "score": score,
            "library": self._rows("SELECT id, name, category, default_weight FROM hr.performance_goal WHERE is_active = 1 AND is_library = 1 ORDER BY name"),
        }

    def save_goal_library(self, actor: CurrentUser, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.performance.manage", "hr.performance.configure")
        name = str(body.get("name") or "").strip()
        if not name:
            raise ApiError("Enter the goal name.")
        goal_id = self._insert(
            """
            INSERT INTO hr.performance_goal (name, category, department_id, description, default_weight, is_library, created_by_user_id)
            OUTPUT INSERTED.id
            VALUES (:name, :category, :department_id, :description, :weight, 1, :user_id)
            """,
            {
                "name": name[:160],
                "category": str(body.get("category") or "Library")[:20],
                "department_id": body.get("departmentId") or None,
                "description": str(body.get("description") or "")[:500] or None,
                "weight": as_float(body.get("defaultWeight")),
                "user_id": actor.id,
            },
        )
        self._db.commit()
        return {"id": goal_id}

    def save_goals(self, actor: CurrentUser, member_id: int, body: dict[str, Any]) -> dict[str, Any]:
        member = self._member(actor, member_id)
        self._assert_stage_actor(actor, member, "GOAL", manager=True)
        goals = body.get("goals") or []
        if not isinstance(goals, list) or not goals:
            raise ApiError("Add at least one goal.")
        weight = sum(as_float(item.get("weightage")) for item in goals)
        if body.get("submit") and abs(weight - 100) > 0.01:
            raise ApiError("Goal weightage must total 100%.")
        self._exec("DELETE FROM hr.performance_goal_kpi WHERE assignment_id IN (SELECT id FROM hr.performance_goal_assignment WHERE cycle_employee_id=:id)", {"id": member_id})
        self._exec("DELETE FROM hr.performance_goal_history WHERE assignment_id IN (SELECT id FROM hr.performance_goal_assignment WHERE cycle_employee_id=:id)", {"id": member_id})
        self._exec("DELETE FROM hr.performance_goal_assignment WHERE cycle_employee_id=:id", {"id": member_id})
        for item in goals:
            name = str(item.get("name") or "").strip()
            if not name:
                raise ApiError("Every goal needs a name.")
            assignment_id = self._insert(
                """
                INSERT INTO hr.performance_goal_assignment
                    (cycle_employee_id, goal_id, name, target_value, actual_value, weightage, due_on, status, created_by_user_id)
                OUTPUT INSERTED.id
                VALUES (:member_id, :goal_id, :name, :target_value, :actual_value, :weightage, :due_on, N'Assigned', :user_id)
                """,
                {
                    "member_id": member_id,
                    "goal_id": item.get("goalId") or None,
                    "name": name[:160],
                    "target_value": item.get("targetValue"),
                    "actual_value": item.get("actualValue"),
                    "weightage": as_float(item.get("weightage")),
                    "due_on": item.get("dueOn") or None,
                    "user_id": actor.id,
                },
            )
            self._exec(
                "INSERT INTO hr.performance_goal_history (assignment_id, message, created_by_user_id) VALUES (:id, :message, :user_id)",
                {"id": assignment_id, "message": "Goal assigned.", "user_id": actor.id},
            )
        if body.get("submit"):
            self._move(member, "CONFIRM", actor, "Goals assigned")
        self._db.commit()
        return {"id": member_id, "weightage": weight}

    def confirm_goals(self, actor: CurrentUser, member_id: int, body: dict[str, Any]) -> dict[str, Any]:
        member = self._member(actor, member_id)
        if member["employeeId"] != actor.employee_id and not actor.can("hr.performance.manage"):
            raise Forbidden("You can confirm only your own goals.")
        self._require_stage(member, "CONFIRM")
        decision = "Accepted" if body.get("accept") else "Change Requested"
        if decision == "Accepted":
            total = self._one("SELECT SUM(weightage) AS total FROM hr.performance_goal_assignment WHERE cycle_employee_id=:id", {"id": member_id})
            if abs(as_float((total or {}).get("total")) - 100) > 0.01:
                raise ApiError("Goal weightage must total 100% before confirmation.")
        self._exec(
            "INSERT INTO hr.performance_goal_confirmation (cycle_employee_id, decision, comments, created_by_user_id) VALUES (:id, :decision, :comments, :user_id)",
            {"id": member_id, "decision": decision, "comments": str(body.get("comments") or "")[:500] or None, "user_id": actor.id},
        )
        if decision == "Accepted":
            self._move(member, "SELF", actor, "Goals confirmed")
        else:
            self._move(member, "GOAL", actor, "Goal change requested", force=True)
        self._db.commit()
        return {"id": member_id, "decision": decision}

    def save_self(self, actor: CurrentUser, member_id: int, body: dict[str, Any]) -> dict[str, Any]:
        member = self._member(actor, member_id)
        if member["employeeId"] != actor.employee_id and not actor.can("hr.performance.manage"):
            raise Forbidden("You can complete only your own self assessment.")
        self._require_stage(member, "SELF")
        current = self._one("SELECT status FROM hr.performance_self_review WHERE cycle_employee_id=:id", {"id": member_id})
        if current and current["status"] == "Submitted":
            raise ApiError("This self assessment is submitted. It can be edited after it is sent back.")
        status = "Submitted" if body.get("submit") else "Draft"
        values = {
            "id": member_id,
            "goals_comment": str(body.get("goalsComment") or "")[:1000] or None,
            "competencies": str(body.get("competencies") or "")[:1000] or None,
            "achievements": str(body.get("achievements") or "")[:1000] or None,
            "challenges": str(body.get("challenges") or "")[:1000] or None,
            "overall_comments": str(body.get("overallComments") or "")[:1000] or None,
            "quality_score": body.get("qualityScore"),
            "productivity_score": body.get("productivityScore"),
            "behaviour_score": body.get("behaviourScore"),
            "attendance_score": body.get("attendanceScore"),
            "status": status,
            "user_id": actor.id,
        }
        for item in body.get("goals") or []:
            self._exec(
                """
                UPDATE hr.performance_goal_assignment
                SET actual_value=:actual, self_rating=:rating
                WHERE id=:goal_id AND cycle_employee_id=:id
                """,
                {"actual": item.get("actualValue"), "rating": item.get("selfRating"), "goal_id": item.get("id"), "id": member_id},
            )
        if current:
            self._exec(
                """
                UPDATE hr.performance_self_review
                SET goals_comment=:goals_comment, competencies=:competencies, achievements=:achievements,
                    challenges=:challenges, overall_comments=:overall_comments, quality_score=:quality_score,
                    productivity_score=:productivity_score, behaviour_score=:behaviour_score, attendance_score=:attendance_score,
                    status=:status, submitted_at=CASE WHEN :status=N'Submitted' THEN SYSUTCDATETIME() ELSE submitted_at END,
                    updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
                WHERE cycle_employee_id=:id
                """,
                values,
            )
        else:
            self._exec(
                """
                INSERT INTO hr.performance_self_review
                    (cycle_employee_id, goals_comment, competencies, achievements, challenges, overall_comments,
                     quality_score, productivity_score, behaviour_score, attendance_score, status, submitted_at, updated_by_user_id)
                VALUES (:id, :goals_comment, :competencies, :achievements, :challenges, :overall_comments,
                        :quality_score, :productivity_score, :behaviour_score, :attendance_score, :status,
                        CASE WHEN :status=N'Submitted' THEN SYSUTCDATETIME() ELSE NULL END, :user_id)
                """,
                values,
            )
        if status == "Submitted":
            self._move(member, "MANAGER", actor, "Self assessment submitted")
        self._db.commit()
        return {"id": member_id, "status": status}

    def calibrate(self, actor: CurrentUser, member_id: int, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.performance.manage")
        member = self._member(actor, member_id)
        self._require_stage(member, "CALIBRATION")
        original = as_float(body.get("originalRating") or member.get("finalScore"))
        adjusted = as_float(body.get("adjustedRating"))
        reason = str(body.get("reason") or "").strip()
        if adjusted != original and not reason:
            raise ApiError("Enter the reason for the rating adjustment.")
        self._exec(
            """
            INSERT INTO hr.performance_calibration
                (cycle_employee_id, original_rating, adjusted_rating, reason, potential, created_by_user_id)
            VALUES (:id, :original, :adjusted, :reason, :potential, :user_id)
            """,
            {
                "id": member_id,
                "original": original,
                "adjusted": adjusted,
                "reason": reason[:500] or None,
                "potential": str(body.get("potential") or "Medium")[:20],
                "user_id": actor.id,
            },
        )
        self._store_score(member_id, adjusted)
        if body.get("submit"):
            self._move(member, "APPROVAL", actor, "Calibration submitted")
        self._db.commit()
        return {"id": member_id}

    def approve(self, actor: CurrentUser, member_id: int, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.performance.approve")
        member = self._member(actor, member_id)
        self._require_stage(member, "APPROVAL")
        decision = str(body.get("decision") or "")
        if decision not in {"Approved", "Hold", "Sent Back", "Rejected"}:
            raise ApiError("Choose Approve, Hold, Send Back or Reject.")
        increment = body.get("incrementPercent")
        self._exec(
            """
            INSERT INTO hr.performance_approval (cycle_employee_id, decision, comments, increment_percent, created_by_user_id)
            VALUES (:id, :decision, :comments, :increment, :user_id)
            """,
            {"id": member_id, "decision": decision, "comments": str(body.get("comments") or "")[:500] or None, "increment": increment, "user_id": actor.id},
        )
        if decision == "Approved":
            if increment not in (None, ""):
                self._exec(
                    """
                    MERGE hr.performance_increment_recommendation AS target
                    USING (SELECT :id AS cycle_employee_id) AS source ON target.cycle_employee_id = source.cycle_employee_id
                    WHEN MATCHED THEN UPDATE SET increment_percent=:increment, status=N'Recommended',
                        payroll_note=N'Recommendation only. Payroll calculations are unchanged until payroll applies it.',
                        updated_at=SYSUTCDATETIME()
                    WHEN NOT MATCHED THEN INSERT (cycle_employee_id, increment_percent, status, payroll_note, created_by_user_id)
                        VALUES (:id, :increment, N'Recommended', N'Recommendation only. Payroll calculations are unchanged until payroll applies it.', :user_id);
                    """,
                    {"id": member_id, "increment": increment, "user_id": actor.id},
                )
                self._exec(
                    "UPDATE hr.performance_cycle_employee SET increment_percent=:increment WHERE id=:id",
                    {"id": member_id, "increment": increment},
                )
            self._move(member, "LETTER", actor, "Final approval")
        elif decision == "Sent Back":
            self._move(member, "CALIBRATION", actor, "Sent back from approval", force=True)
        else:
            self._history(member_id, member["stage"], decision, actor, str(body.get("comments") or ""))
        self._db.commit()
        return {"id": member_id, "decision": decision}

    def approve_bulk(self, actor: CurrentUser, body: dict[str, Any]) -> dict[str, Any]:
        ids = [int(item) for item in body.get("ids") or []]
        done = [self.approve(actor, item, body)["id"] for item in ids]
        return {"ids": done}

    def publish_letter(self, actor: CurrentUser, member_id: int) -> dict[str, Any]:
        self._need(actor, "hr.performance.manage")
        member = self._member(actor, member_id)
        self._require_stage(member, "LETTER")
        approved = self._one(
            "SELECT TOP 1 id FROM hr.performance_approval WHERE cycle_employee_id=:id AND decision=N'Approved' ORDER BY id DESC",
            {"id": member_id},
        )
        if approved is None:
            raise ApiError("Management approval is required before the letter is published.")
        body = (
            f"{member['employeeName']} ({member['employeeCode'] or ''}) has completed the {member.get('cycleName') or 'appraisal'} cycle. "
            f"Final rating: {member.get('finalRating') or 'Pending'}. Score: {member.get('finalScore') or '—'}. "
            f"Any increment of {member.get('incrementPercent') or 0}% is a recommendation and is not applied to payroll by this letter."
        )
        self._exec(
            """
            INSERT INTO hr.performance_appraisal_letter (cycle_employee_id, status, body, published_at, created_by_user_id)
            VALUES (:id, N'Published', :body, SYSUTCDATETIME(), :user_id)
            """,
            {"id": member_id, "body": body, "user_id": actor.id},
        )
        self._move(member, "DEVELOPMENT", actor, "Appraisal letter published")
        self._notify(member["employeeId"], member_id, "Your appraisal letter is published.")
        self._db.commit()
        return {"id": member_id, "status": "Published"}

    def letter_pdf(self, actor: CurrentUser, member_id: int) -> bytes:
        member = self._member(actor, member_id)
        if member["employeeId"] != actor.employee_id and not actor.can("hr.performance.manage", "hr.performance.view"):
            raise Forbidden("You can open only your published appraisal letter.")
        letter = self._one(
            "SELECT TOP 1 body, status FROM hr.performance_appraisal_letter WHERE cycle_employee_id=:id AND status=N'Published' ORDER BY id DESC",
            {"id": member_id},
        )
        if letter is None:
            raise NotFound("No published appraisal letter.")
        return appraisal_pdf([
            member.get("cycleName") or "Appraisal",
            member["employeeName"],
            member.get("departmentName") or "",
            member.get("designationName") or "",
            str(letter["body"]),
        ])

    def save_development(self, actor: CurrentUser, member_id: int, body: dict[str, Any]) -> dict[str, Any]:
        member = self._member(actor, member_id)
        self._assert_stage_actor(actor, member, "DEVELOPMENT", manager=True)
        plan_id = self._insert(
            """
            INSERT INTO hr.performance_development_plan
                (cycle_employee_id, skill_gap, training, trainer_employee_id, due_on, progress, status, created_by_user_id)
            OUTPUT INSERTED.id
            VALUES (:id, :skill_gap, :training, :trainer_id, :due_on, :progress, :status, :user_id)
            """,
            {
                "id": member_id,
                "skill_gap": str(body.get("skillGap") or "")[:300] or None,
                "training": str(body.get("training") or "")[:300] or None,
                "trainer_id": body.get("trainerEmployeeId") or None,
                "due_on": body.get("dueOn") or None,
                "progress": int(body.get("progress") or 0),
                "status": "Completed" if body.get("complete") else "Open",
                "user_id": actor.id,
            },
        )
        if body.get("completeCycle"):
            self._move(member, "CLOSED", actor, "Development plan closed")
        self._db.commit()
        return {"id": plan_id}

    def send_back(self, actor: CurrentUser, member_id: int, body: dict[str, Any]) -> dict[str, Any]:
        member = self._member(actor, member_id)
        if not actor.can("hr.performance.manage", "hr.performance.review", "hr.performance.approve"):
            raise Forbidden("You cannot send this appraisal back.")
        target = previous_stage(str(member["stage"]))
        if target is None:
            raise ApiError("This appraisal is already at the first stage.")
        if member["stage"] == "SELF":
            self._exec("UPDATE hr.performance_self_review SET status=N'Draft' WHERE cycle_employee_id=:id", {"id": member_id})
        self._move(member, target, actor, "Sent back", force=True, comments=str(body.get("comments") or ""))
        self._db.commit()
        return {"id": member_id, "stage": target}

    def reports(self, actor: CurrentUser, filters: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.performance.view", "hr.performance.manage")
        where, params = self._member_filter(actor, filters.get("cycleId"), filters.get("departmentId"))
        return {
            "byDepartment": self._rows(
                f"""
                SELECT ISNULL(d.name, N'Unassigned') AS label, COUNT(*) AS value,
                       AVG(m.final_score) AS average_score
                FROM hr.performance_cycle_employee m
                JOIN core.employee e ON e.id = m.employee_id
                LEFT JOIN hr.department d ON d.id = e.department_id
                WHERE 1 = 1 {where}
                GROUP BY d.name
                """,
                params,
            ),
            "byRating": self._rows(
                f"""
                SELECT ISNULL(m.final_rating, N'Unrated') AS label, COUNT(*) AS value
                FROM hr.performance_cycle_employee m
                JOIN core.employee e ON e.id = m.employee_id
                LEFT JOIN hr.department d ON d.id = e.department_id
                WHERE 1 = 1 {where}
                GROUP BY m.final_rating
                """,
                params,
            ),
            "byStage": self._rows(
                f"""
                SELECT m.stage AS label, COUNT(*) AS value
                FROM hr.performance_cycle_employee m
                JOIN core.employee e ON e.id = m.employee_id
                LEFT JOIN hr.department d ON d.id = e.department_id
                WHERE 1 = 1 {where}
                GROUP BY m.stage
                """,
                params,
            ),
        }

    def settings(self, actor: CurrentUser) -> dict[str, Any]:
        self._need(actor, "hr.performance.configure", "hr.performance.manage", "hr.performance.view")
        return {"items": self._rows(
            """
            SELECT c.*, category.name AS category_name
            FROM hr.performance_rating_config c
            LEFT JOIN hr.performance_rating_config category ON category.id = c.category_id
            ORDER BY c.kind, c.sort_order, c.name
            """
        )}

    def save_settings(self, actor: CurrentUser, body: dict[str, Any]) -> dict[str, Any]:
        self._need(actor, "hr.performance.configure")
        rows = body.get("items") or []
        touched_weight = False
        for item in rows:
            kind = str(item.get("kind") or "")[:20]
            if item.get("remove"):
                if kind in {"weight", "band", "workflow"}:
                    raise ApiError("This setting is used by the appraisal workflow and cannot be removed.")
                if item.get("id"):
                    linked = self._one(
                        "SELECT id FROM hr.performance_rating_config WHERE category_id=:id",
                        {"id": item.get("id")},
                    )
                    if linked:
                        raise ApiError("This category is used by a KPI. Move or remove that KPI first.")
                    self._exec("DELETE FROM hr.performance_rating_config WHERE id=:id", {"id": item.get("id")})
                continue
            name = str(item.get("name") or "").strip()
            if not name:
                raise ApiError("Name is required.")
            category_id = item.get("categoryId") or None
            if kind == "kpi":
                parent = self._one(
                    "SELECT id FROM hr.performance_rating_config WHERE id=:id AND kind=N'category' AND is_active=1",
                    {"id": category_id},
                ) if category_id else None
                if parent is None:
                    raise ApiError("Choose an active goal category for this KPI.")
                category_id = parent["id"]
            else:
                category_id = None
            payload = {
                "id": item.get("id"),
                "kind": kind,
                "code": self._setting_code(kind, name, item.get("code"), item.get("id")),
                "name": name[:80],
                "description": str(item.get("description") or "")[:300] or None,
                "frequency": str(item.get("frequency") or "")[:40] or None,
                "is_active": 1 if item.get("isActive", True) else 0,
                "category_id": category_id,
                "weight": item.get("weight"),
                "min_score": item.get("minScore"),
                "max_score": item.get("maxScore"),
                "sort_order": int(item.get("sortOrder") or 0),
                "user_id": actor.id,
            }
            if payload["id"]:
                self._exec(
                    """
                    UPDATE hr.performance_rating_config
                    SET name=:name, description=:description, frequency=:frequency, is_active=:is_active,
                        category_id=:category_id, weight=:weight, min_score=:min_score, max_score=:max_score,
                        updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
                    WHERE id=:id
                    """,
                    payload,
                )
            else:
                if not kind:
                    raise ApiError("Choose a settings section.")
                self._exec(
                    """
                    INSERT INTO hr.performance_rating_config
                        (kind, code, name, description, frequency, is_active, category_id, weight, min_score, max_score, sort_order, created_at, created_by_user_id)
                    VALUES
                        (:kind, :code, :name, :description, :frequency, :is_active, :category_id, :weight, :min_score, :max_score, :sort_order, SYSUTCDATETIME(), :user_id)
                    """,
                    payload,
                )
            touched_weight = touched_weight or kind == "weight"
        if touched_weight:
            stored = self._rows("SELECT weight FROM hr.performance_rating_config WHERE kind=N'weight' AND is_active=1")
            if stored and abs(sum(as_float(item.get("weight")) for item in stored) - 100) > 0.01:
                self._db.rollback()
                raise ApiError("Weightage must total 100%.")
        self._db.commit()
        return self.settings(actor)

    def _setting_code(self, kind: str, name: str, supplied: Any, current_id: Any) -> str:
        code = "".join(ch if ch.isalnum() else "_" for ch in str(supplied or name).upper()).strip("_")[:36] or "ITEM"
        candidate = code
        suffix = 2
        while True:
            found = self._one(
                "SELECT id FROM hr.performance_rating_config WHERE kind=:kind AND code=:code",
                {"kind": kind, "code": candidate},
            )
            if found is None or str(found["id"]) == str(current_id):
                return candidate
            candidate = f"{code}_{suffix}"
            suffix += 1

    def _save_review(self, member: dict[str, Any], body: dict[str, Any], table: str, nxt: str, message: str, hod: bool = False) -> dict[str, Any]:
        member_id = int(member["id"])
        status = "Submitted" if body.get("submit") else "Draft"
        recommendation = str(body.get("recommendation") or "")[:500] or None
        self._exec(
            f"""
            MERGE {table} AS target
            USING (SELECT :id AS cycle_employee_id) AS source ON target.cycle_employee_id = source.cycle_employee_id
            WHEN MATCHED THEN UPDATE SET rating=:rating, comments=:comments, status=:status,
                reviewer_employee_id=:reviewer, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id,
                submitted_at=CASE WHEN :status=N'Submitted' THEN SYSUTCDATETIME() ELSE submitted_at END
                {", recommendation=:recommendation" if hod else ", strengths=:strengths, improvements=:improvements"}
            WHEN NOT MATCHED THEN INSERT (cycle_employee_id, reviewer_employee_id, rating, comments, status, submitted_at, updated_by_user_id{", recommendation" if hod else ", strengths, improvements"})
                VALUES (:id, :reviewer, :rating, :comments, :status, CASE WHEN :status=N'Submitted' THEN SYSUTCDATETIME() ELSE NULL END, :user_id{", :recommendation" if hod else ", :strengths, :improvements"});
            """,
            {
                "id": member_id,
                "rating": body.get("rating"),
                "comments": str(body.get("comments") or "")[:1000] or None,
                "status": status,
                "reviewer": body.get("_reviewer"),
                "user_id": body.get("_user_id"),
                "strengths": str(body.get("strengths") or "")[:1000] or None,
                "improvements": str(body.get("improvements") or "")[:1000] or None,
                "recommendation": recommendation,
            },
        )
        for item in body.get("goals") or []:
            self._exec(
                "UPDATE hr.performance_goal_assignment SET manager_rating=:rating WHERE id=:goal_id AND cycle_employee_id=:id",
                {"rating": item.get("managerRating"), "goal_id": item.get("id"), "id": member_id},
            )
        if status == "Submitted":
            self._refresh_score(member_id)
            self._move(member, nxt, _Actor(body.get("_user_id"), body.get("_reviewer")), message)
        self._db.commit()
        return {"id": member_id, "status": status}

    def _refresh_score(self, member_id: int) -> None:
        goals = self._rows("SELECT * FROM hr.performance_goal_assignment WHERE cycle_employee_id=:id", {"id": member_id})
        self._store_score(member_id, self._score(member_id, goals)["score"])

    def _score(self, member_id: int, goals: list[dict[str, Any]]) -> dict[str, Any]:
        review = self._one("SELECT * FROM hr.performance_self_review WHERE cycle_employee_id=:id", {"id": member_id}) or {}
        config = self._rows("SELECT * FROM hr.performance_rating_config ORDER BY sort_order")
        weights = {row["code"]: as_float(row.get("weight")) for row in config if row["kind"] == "weight"}
        bands = [row for row in config if row["kind"] == "band"]
        parts = {
            "GOAL": goal_score(goals),
            "QUALITY": as_float(review.get("qualityScore"), 3),
            "PRODUCTIVITY": as_float(review.get("productivityScore"), 3),
            "BEHAVIOUR": as_float(review.get("behaviourScore"), 3),
            "ATTENDANCE": as_float(review.get("attendanceScore"), 3),
        }
        score = weighted_score(parts, weights or {"GOAL": 50, "QUALITY": 20, "PRODUCTIVITY": 15, "BEHAVIOUR": 10, "ATTENDANCE": 5})
        return {"parts": parts, "score": score, "rating": rating_name(score, bands)}

    def _store_score(self, member_id: int, score: float) -> None:
        bands = self._rows("SELECT * FROM hr.performance_rating_config WHERE kind=N'band' ORDER BY sort_order")
        self._exec(
            "UPDATE hr.performance_cycle_employee SET final_score=:score, final_rating=:rating, updated_at=SYSUTCDATETIME() WHERE id=:id",
            {"id": member_id, "score": score, "rating": rating_name(score, bands)},
        )

    def _save_review_entry(self, actor: CurrentUser, member: dict[str, Any], body: dict[str, Any], table: str, nxt: str, message: str, hod: bool = False) -> dict[str, Any]:
        body = {**body, "_reviewer": actor.employee_id, "_user_id": actor.id}
        return self._save_review(member, body, table, nxt, message, hod)

    def save_manager(self, actor: CurrentUser, member_id: int, body: dict[str, Any]) -> dict[str, Any]:  # noqa: F811
        member = self._member(actor, member_id)
        if body.get("sendBack"):
            return self.send_back(actor, member_id, body)
        self._assert_stage_actor(actor, member, "MANAGER", manager=True)
        return self._save_review_entry(actor, member, body, "hr.performance_manager_review", "HOD", "Manager review submitted")

    def save_hod(self, actor: CurrentUser, member_id: int, body: dict[str, Any]) -> dict[str, Any]:  # noqa: F811
        member = self._member(actor, member_id)
        if body.get("sendBack"):
            return self.send_back(actor, member_id, body)
        self._assert_stage_actor(actor, member, "HOD", hod=True)
        return self._save_review_entry(actor, member, body, "hr.performance_hod_review", "CALIBRATION", "HOD review submitted", hod=True)

    def _financial_years(self) -> list[str]:
        today = date.today()
        start = today.year if today.month >= 4 else today.year - 1
        window = [f"{year}-{str(year + 1)[-2:]}" for year in (start - 1, start, start + 1)]
        stored = [
            str(row.get("financialYear") or "").replace("FY ", "").strip()[:12]
            for row in self._rows(
                """
                SELECT financial_year FROM hr.performance_cycle
                UNION
                SELECT financial_year FROM hr.recruitment_plan WHERE is_active = 1
                """
            )
        ]
        years: list[str] = []
        for value in stored + window:
            if value and value not in years:
                years.append(value)
        return sorted(years)

    def _display_status(self, item: dict[str, Any]) -> str:
        status = str(item.get("status") or "Draft")
        if status == "Draft":
            return "Draft"
        if status == "Closed":
            return "Completed"
        eligible = int(item.get("eligibleCount") or 0)
        completed = int(item.get("completedCount") or 0)
        started = int(item.get("startedCount") or 0)
        if eligible and completed == eligible:
            return "Completed"
        if started:
            return "In Progress"
        return "Published"

    def _cycle_values(self, body: dict[str, Any], require_deadlines: bool = True, require_selection: bool = True) -> tuple[dict[str, Any], list[int], list[int], list[int], dict[str, Any]]:
        cycle_type = str(body.get("cycleType") or "").strip()
        allowed = {row["name"] for row in self._rows("SELECT name FROM hr.performance_rating_config WHERE kind=N'type' AND is_active=1")}
        if cycle_type not in allowed:
            raise ApiError("Choose an appraisal type from Performance Settings.")
        name = str(body.get("name") or "").strip()
        financial_year = str(body.get("financialYear") or "").strip()
        start = str(body.get("periodStart") or "")[:10]
        end = str(body.get("periodEnd") or "")[:10]
        if not name or not financial_year or not start or not end:
            raise ApiError("Enter the cycle name, financial year and period.")
        if end < start:
            raise ApiError("The appraisal period end must be on or after the start.")
        deadlines = body.get("deadlines") or {}
        required = ("GOAL", "CONFIRM", "SELF", "MANAGER", "HOD", "CALIBRATION", "APPROVAL", "LETTER")
        if require_deadlines:
            for code in required:
                due = str(deadlines.get(code) or "")[:10]
                if not due:
                    raise ApiError("Enter every appraisal deadline.")
                if due < start or due > end:
                    raise ApiError("Each deadline must fall inside the appraisal period.")
        department_ids = [int(value) for value in body.get("departmentIds") or [] if value]
        designation_ids = [int(value) for value in body.get("designationIds") or [] if value]
        employee_ids = [int(value) for value in body.get("employeeIds") or [] if value]
        selection = "Selected" if body.get("selectionMode") == "Selected" else "All"
        if require_selection and selection == "Selected" and not employee_ids:
            raise ApiError("Choose the employees for this cycle.")
        months = body.get("minServiceMonths")
        values = {
            "name": name[:120],
            "cycle_type": cycle_type[:40],
            "financial_year": financial_year[:12],
            "period_start": start,
            "period_end": end,
            "eligibility_note": str(body.get("description") or body.get("eligibilityNote") or "")[:500] or None,
            "description": str(body.get("description") or "")[:500] or None,
            "selection_mode": selection,
            "employment_status": str(body.get("employmentStatus") or "Active")[:30],
            "min_service_months": int(months) if months not in (None, "") else None,
            "exclude_probation": 1 if body.get("excludeProbation", True) else 0,
            "joining_before": str(body.get("joiningBefore") or "")[:10] or None,
            "department_id": department_ids[0] if department_ids else None,
            "user_id": body.get("_user_id") or None,
        }
        return values, department_ids, designation_ids, employee_ids, deadlines

    def _store_scope(self, cycle_id: int, department_ids: list[int], designation_ids: list[int], employee_ids: list[int]) -> None:
        self._exec("DELETE FROM hr.performance_cycle_scope WHERE cycle_id=:id", {"id": cycle_id})
        for department_id in department_ids:
            self._exec("INSERT INTO hr.performance_cycle_scope (cycle_id, department_id) VALUES (:cycle_id, :department_id)", {"cycle_id": cycle_id, "department_id": department_id})
        for designation_id in designation_ids:
            self._exec("INSERT INTO hr.performance_cycle_scope (cycle_id, designation_id) VALUES (:cycle_id, :designation_id)", {"cycle_id": cycle_id, "designation_id": designation_id})
        for employee_id in employee_ids:
            self._exec("INSERT INTO hr.performance_cycle_scope (cycle_id, employee_id) VALUES (:cycle_id, :employee_id)", {"cycle_id": cycle_id, "employee_id": employee_id})

    def _store_deadlines(self, cycle_id: int, deadlines: dict[str, Any], end: str) -> None:
        for code, _days in _STAGE_DUE:
            self._exec(
                """
                MERGE hr.performance_cycle_stage AS target
                USING (SELECT :cycle_id AS cycle_id, :code AS stage_code) AS source
                  ON target.cycle_id = source.cycle_id AND target.stage_code = source.stage_code
                WHEN MATCHED THEN UPDATE SET due_on=:due_on
                WHEN NOT MATCHED THEN INSERT (cycle_id, stage_code, due_on) VALUES (:cycle_id, :code, :due_on);
                """,
                {"cycle_id": cycle_id, "code": code, "due_on": str(deadlines.get(code) or end)[:10]},
            )

    def _audit(self, cycle_id: int, actor: CurrentUser, action: str, comments: str) -> None:
        self._exec(
            "INSERT INTO hr.performance_cycle_audit (cycle_id, action, comments, created_by_user_id) VALUES (:id, :action, :comments, :user_id)",
            {"id": cycle_id, "action": action, "comments": (comments or None), "user_id": actor.id},
        )

    def _exclude_reason(self, person: dict[str, Any], values: dict[str, Any], department_ids: list[int], designation_ids: list[int], employee_ids: list[int], rules: dict[str, Any], assigned: set[int]) -> str | None:
        active_rule = lambda code: rules.get(code, True) not in (False, 0)
        status = str(person.get("status") or "")
        if person.get("id") in assigned:
            return "Already assigned to this cycle"
        exit_on = str(person.get("dateOfExit") or "")[:10]
        if active_rule("RESIGNED") and (status == "Exited" or (exit_on and exit_on <= date.today().isoformat())):
            return "Resigned or exited"
        wanted = values["employment_status"] or "Active"
        if status != wanted or not person.get("isActive"):
            return f"Employment status is {status or 'inactive'}"
        if values["selection_mode"] == "Selected" and employee_ids and person["id"] not in employee_ids:
            return "Not in the selected employees"
        if department_ids and person.get("departmentId") not in department_ids:
            return "Outside the selected departments"
        if designation_ids and person.get("designationId") not in designation_ids:
            return "Outside the selected designations"
        joined = str(person.get("dateOfJoining") or "")[:10]
        if values.get("joining_before") and joined and joined > values["joining_before"]:
            return "Joined after the eligibility date"
        months = values.get("min_service_months")
        if values.get("exclude_probation") and active_rule("PROBATION"):
            months = months if months is not None else 6
        if months and joined:
            start = date.fromisoformat(values["period_start"])
            hire = date.fromisoformat(joined)
            served = (start.year - hire.year) * 12 + (start.month - hire.month)
            if served < int(months):
                return f"Service is under {months} months"
        return None

    def _flag(self, person: dict[str, Any]) -> str:
        missing = []
        if not person.get("reportingManagerId"):
            missing.append("no reporting manager")
        if not person.get("headEmployeeId"):
            missing.append("no HOD")
        return ", ".join(missing)

    def _enroll(self, actor: CurrentUser, cycle_id: int, employee_ids: list[int]) -> int:
        before = self._one("SELECT COUNT(*) AS total FROM hr.performance_cycle_employee WHERE cycle_id=:id", {"id": cycle_id})
        if employee_ids:
            statement = text(
                """
                INSERT INTO hr.performance_cycle_employee (cycle_id, employee_id, stage, status, due_on, created_by_user_id)
                SELECT :cycle_id, e.id, N'GOAL', N'Open', c.period_end, :user_id
                FROM core.employee e
                JOIN hr.performance_cycle c ON c.id = :cycle_id
                WHERE e.id IN :ids
                  AND NOT EXISTS (
                    SELECT 1 FROM hr.performance_cycle_employee x WHERE x.cycle_id = :cycle_id AND x.employee_id = e.id
                  )
                """
            ).bindparams(bindparam("ids", expanding=True))
            self._db.execute(statement, {"cycle_id": cycle_id, "ids": employee_ids, "user_id": actor.id})
        after = self._one("SELECT COUNT(*) AS total FROM hr.performance_cycle_employee WHERE cycle_id=:id", {"id": cycle_id})
        return int((after or {}).get("total") or 0) - int((before or {}).get("total") or 0)

    def _move(self, member: dict[str, Any], stage: str, actor: Any, action: str, force: bool = False, comments: str = "") -> None:
        current = str(member["stage"])
        if not force and next_stage(current) != stage and current != stage:
            raise ApiError(f"This appraisal is at {current}. The next stage is {next_stage(current)}.")
        self._exec(
            "UPDATE hr.performance_cycle_employee SET stage=:stage, status=N'Open', updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id WHERE id=:id",
            {"id": member["id"], "stage": stage, "user_id": getattr(actor, "id", None)},
        )
        self._history(int(member["id"]), stage, action, actor, comments)
        self._notify(member.get("employeeId"), int(member["id"]), f"Appraisal moved to {stage}.")

    def _history(self, member_id: int, stage: str, action: str, actor: Any, comments: str) -> None:
        self._exec(
            """
            INSERT INTO hr.performance_workflow_history (cycle_employee_id, stage, action, comments, created_by_user_id)
            VALUES (:id, :stage, :action, :comments, :user_id)
            """,
            {"id": member_id, "stage": stage, "action": action[:40], "comments": comments[:500] or None, "user_id": getattr(actor, "id", None)},
        )

    def _notify(self, employee_id: int | None, member_id: int, message: str) -> None:
        if not employee_id:
            return
        user_id = self._db.scalar(text("SELECT id FROM core.app_user WHERE employee_id=:id AND is_active=1"), {"id": employee_id})
        if user_id is None:
            return
        self._db.add(Notification(
            channel="Email",
            recipient_user_id=int(user_id),
            entity_type="performance.employee",
            entity_id=member_id,
            payload=message,
            status="Queued",
        ))

    def _member_filter(self, actor: CurrentUser, cycle_id: Any, department_id: Any) -> tuple[str, dict[str, Any]]:
        scope = self._scope(actor)
        where = " AND (:cycle_id IS NULL OR m.cycle_id = :cycle_id) AND (:department_id IS NULL OR e.department_id = :department_id)"
        if scope == "self":
            where += " AND m.employee_id = :me"
        elif scope == "team":
            where += " AND (m.employee_id = :me OR e.reporting_manager_id = :me OR d.head_employee_id = :me)"
        return where, {"cycle_id": cycle_id or None, "department_id": department_id or None, "me": actor.employee_id or 0}

    def _scope(self, actor: CurrentUser) -> str:
        if actor.can("hr.performance.manage", "hr.performance.view", "hr.performance.approve", "hr.performance.configure"):
            return "all"
        if actor.can("hr.performance.review"):
            return "team"
        if actor.can("hr.performance.self"):
            return "self"
        raise Forbidden("You do not have permission for performance management.")

    def _member(self, actor: CurrentUser, member_id: int) -> dict[str, Any]:
        self._need_any(actor)
        row = self._one(
            """
            SELECT m.*, c.name AS cycle_name, c.status AS cycle_status,
                   LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N''))) AS employee_name,
                   e.employee_code, e.department_id, e.reporting_manager_id, d.name AS department_name,
                   d.head_employee_id, g.name AS designation_name
            FROM hr.performance_cycle_employee m
            JOIN hr.performance_cycle c ON c.id = m.cycle_id
            JOIN core.employee e ON e.id = m.employee_id
            LEFT JOIN hr.department d ON d.id = e.department_id
            LEFT JOIN hr.designation g ON g.id = e.designation_id
            WHERE m.id = :id
            """,
            {"id": member_id},
        )
        if row is None:
            raise NotFound("Appraisal record not found.")
        scope = self._scope(actor)
        allowed = scope == "all" or row["employeeId"] == actor.employee_id or (
            scope == "team" and (row.get("reportingManagerId") == actor.employee_id or row.get("headEmployeeId") == actor.employee_id)
        )
        if not allowed:
            raise Forbidden("This appraisal is outside your reporting line.")
        return row

    def _assert_stage_actor(self, actor: CurrentUser, member: dict[str, Any], stage: str, manager: bool = False, hod: bool = False) -> None:
        self._require_stage(member, stage)
        if actor.can("hr.performance.manage"):
            return
        if manager and member.get("reportingManagerId") == actor.employee_id and actor.can("hr.performance.review"):
            return
        if hod and member.get("headEmployeeId") == actor.employee_id and actor.can("hr.performance.review"):
            return
        raise Forbidden("You cannot update this appraisal stage.")

    def _require_stage(self, member: dict[str, Any], stage: str) -> None:
        if member["stage"] != stage:
            raise ApiError(f"This appraisal is at {member['stage']}. Complete the current stage first.")

    def _require_cycle(self, cycle_id: int) -> dict[str, Any]:
        row = self._one("SELECT * FROM hr.performance_cycle WHERE id=:id", {"id": cycle_id})
        if row is None:
            raise NotFound("Appraisal cycle not found.")
        return row

    def _need_any(self, actor: CurrentUser) -> None:
        self._need(actor, *PERFORMANCE_PERMISSIONS)

    def _need(self, actor: CurrentUser, *codes: str) -> None:
        if not actor.can(*codes):
            raise Forbidden("You do not have permission for this action.")

    def _rows(self, sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        return [_row(row) for row in self._db.execute(text(sql), params or {})]

    def _one(self, sql: str, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
        rows = self._rows(sql, params)
        return rows[0] if rows else None

    def _exec(self, sql: str, params: dict[str, Any]) -> None:
        self._db.execute(text(sql), params)

    def _insert(self, sql: str, params: dict[str, Any]) -> int:
        value = self._db.execute(text(sql), params).scalar()
        if value is None:
            raise ApiError("The record was not saved.")
        return int(value)


class _Actor:
    def __init__(self, user_id: int | None, employee_id: int | None = None) -> None:
        self.id = user_id
        self.employee_id = employee_id
