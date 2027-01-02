"""Performance appraisal cycles, reviews and letters.

The previous source file was emptied during a disk-full write. This module
reloads the last compiled service and adds the ESS mine-goals lookup.
"""

from __future__ import annotations

import marshal
from pathlib import Path
from typing import Any

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import ApiError, Forbidden, NotFound
from trishul_api.modules.core.documents import storage
from trishul_api.modules.hr.performance.masters import (
    applicable_masters,
    enrich_assigned_goals,
    save_settings as save_department_settings,
    settings as department_settings,
    snapshot_cycle_weights,
    validate_assigned_goal,
    department_approver,
)
from trishul_api.modules.hr.performance.scoring import (
    goal_score,
    manager_weighted_score,
    rating_choices,
    rating_name,
    weighted_score,
)

_PYC_CANDIDATES = (
    Path(__file__).resolve().parent / "service.recovered.pyc",
    Path(__file__).resolve().parent / "__pycache__" / "service.cpython-313.pyc",
)


def _load_recovered() -> None:
    for path in _PYC_CANDIDATES:
        if path.exists() and path.stat().st_size > 1000:
            exec(marshal.loads(path.read_bytes()[16:]), globals())
            return
    raise ImportError("Recovered performance service bytecode is missing.")


_load_recovered()


def mine_goals(self: Any, actor: CurrentUser) -> dict[str, Any]:
    """Return the signed-in employee's published goals. Drafts stay hidden."""
    self._need_any(actor)
    employee_id = actor.employee_id
    if not employee_id:
        raise Forbidden("Your login is not linked to an employee record.")
    row = self._one(
        """
        SELECT TOP 1 m.id
        FROM hr.performance_cycle_employee m
        JOIN hr.performance_cycle c ON c.id = m.cycle_id
        WHERE m.employee_id = :employee_id AND c.status = N'Published'
        ORDER BY c.id DESC, m.id DESC
        """,
        {"employee_id": employee_id},
    )
    if not row:
        return {
            "employeeId": employee_id,
            "memberId": None,
            "cycleName": None,
            "stage": None,
            "goalStatus": None,
            "goals": [],
            "confirmation": None,
            "canConfirm": False,
            "goalsVisible": False,
        }
    detail = self.detail(actor, int(row["id"]))
    employee = detail.get("employee") or {}
    if int(employee.get("employeeId") or 0) != int(employee_id):
        raise Forbidden("You can view only your own goals.")
    status = str(detail.get("goalStatus") or employee.get("goalStatus") or "")
    goals = list(detail.get("goals") or [])
    if status == "Draft":
        goals = []
        status = ""
    stage = str(employee.get("stage") or "")
    return {
        "employeeId": employee_id,
        "memberId": int(row["id"]),
        "employeeCode": employee.get("employeeCode"),
        "employeeName": employee.get("employeeName"),
        "cycleId": employee.get("cycleId"),
        "cycleName": employee.get("cycleName"),
        "stage": stage or None,
        "goalStatus": status or None,
        "goals": goals,
        "confirmation": detail.get("confirmation"),
        "canConfirm": status == "Pending Confirmation" and stage == "CONFIRM",
        "goalsVisible": bool(goals),
    }


def _employee_id(actor: CurrentUser) -> int:
    if not actor.employee_id:
        raise Forbidden("Your login is not linked to an employee record.")
    return int(actor.employee_id)


def _member_for_cycle(self: Any, actor: CurrentUser, cycle_id: int | None) -> dict[str, Any] | None:
    employee_id = _employee_id(actor)
    if cycle_id:
        return self._one(
            """
            SELECT TOP 1 m.id
            FROM hr.performance_cycle_employee m
            JOIN hr.performance_cycle c ON c.id = m.cycle_id
            WHERE m.employee_id = :employee_id AND m.cycle_id = :cycle_id
            """,
            {"employee_id": employee_id, "cycle_id": cycle_id},
        )
    return self._one(
        """
        SELECT TOP 1 m.id
        FROM hr.performance_cycle_employee m
        JOIN hr.performance_cycle c ON c.id = m.cycle_id
        WHERE m.employee_id = :employee_id AND c.status = N'Published'
        ORDER BY c.id DESC, m.id DESC
        """,
        {"employee_id": employee_id},
    )


def mine_cycles(self: Any, actor: CurrentUser) -> dict[str, Any]:
    self._need_any(actor)
    employee_id = _employee_id(actor)
    rows = self._rows(
        """
        SELECT m.id, m.cycle_id, m.stage, m.goal_status, m.final_score, m.final_rating, m.status,
               c.name AS cycle_name, c.financial_year, c.status AS cycle_status,
               c.period_start, c.period_end
        FROM hr.performance_cycle_employee m
        JOIN hr.performance_cycle c ON c.id = m.cycle_id
        WHERE m.employee_id = :employee_id
        ORDER BY c.period_start DESC, m.id DESC
        """,
        {"employee_id": employee_id},
    )
    return {"employeeId": employee_id, "items": rows}


def _reporting_manager(self: Any, employee_id: int, manager_id: int | None = None) -> dict[str, Any]:
    row = self._one(
        """
        SELECT COALESCE(:manager_id, e.reporting_manager_id) AS reporting_manager_id,
               mgr.employee_code AS reporting_manager_code,
               LTRIM(RTRIM(mgr.first_name + N' ' + ISNULL(mgr.last_name, N''))) AS reporting_manager_name
        FROM core.employee e
        LEFT JOIN core.employee mgr ON mgr.id = COALESCE(:manager_id, e.reporting_manager_id)
        WHERE e.id = :employee_id
        """,
        {"employee_id": employee_id, "manager_id": manager_id},
    ) or {}
    name = str(row.get("reportingManagerName") or "").strip() or None
    return {
        "reportingManagerId": row.get("reportingManagerId") or manager_id,
        "reportingManagerCode": row.get("reportingManagerCode"),
        "reportingManagerName": name,
    }


def mine_self(self: Any, actor: CurrentUser, cycle_id: int | None = None) -> dict[str, Any]:
    """Return the signed-in employee's confirmed goals for self assessment."""
    self._need_any(actor)
    employee_id = _employee_id(actor)
    cycles = mine_cycles(self, actor)["items"]
    row = _member_for_cycle(self, actor, cycle_id)
    manager = _reporting_manager(self, employee_id)
    empty = {
        "employeeId": employee_id,
        "memberId": None,
        "cycleId": cycle_id,
        "cycleName": None,
        "stage": None,
        "goalStatus": None,
        "goals": [],
        "selfReview": None,
        "cycles": cycles,
        "canAssess": False,
        "canEdit": False,
        "submitted": False,
        "reportingManagerId": manager.get("reportingManagerId"),
        "reportingManagerCode": manager.get("reportingManagerCode"),
        "reportingManagerName": manager.get("reportingManagerName"),
        "message": "Confirm your goals before starting the self assessment.",
    }
    if not row:
        empty["message"] = "No appraisal cycle is assigned to you."
        return empty
    detail = self.detail(actor, int(row["id"]))
    employee = detail.get("employee") or {}
    if int(employee.get("employeeId") or 0) != employee_id:
        raise Forbidden("You can view only your own self assessment.")
    status = str(detail.get("goalStatus") or employee.get("goalStatus") or "")
    stage = str(employee.get("stage") or "")
    confirmed = status == "Confirmed" or stage not in {"GOAL", "CONFIRM"}
    goals = list(detail.get("goals") or []) if confirmed else []
    review = detail.get("selfReview") or None
    submitted = str((review or {}).get("status") or "") == "Submitted"
    can_assess = confirmed and bool(goals)
    can_edit = can_assess and stage == "SELF" and not submitted
    manager_id = employee.get("reportingManagerId") or manager.get("reportingManagerId")
    manager = _reporting_manager(self, employee_id, int(manager_id) if manager_id else None)
    manager_name = manager.get("reportingManagerName")
    message = ""
    if not confirmed:
        message = "Confirm your goals before starting the self assessment."
    elif submitted:
        message = (
            f"Self assessment submitted. It is now with {manager_name}."
            if manager_name
            else "Self assessment submitted. It is now with your reporting manager."
        )
    elif stage != "SELF":
        message = "Self assessment is closed for this cycle."
    return {
        "employeeId": employee_id,
        "memberId": int(row["id"]),
        "employeeCode": employee.get("employeeCode"),
        "employeeName": employee.get("employeeName"),
        "cycleId": employee.get("cycleId"),
        "cycleName": employee.get("cycleName"),
        "stage": stage or None,
        "goalStatus": status or None,
        "goals": goals,
        "selfReview": review,
        "cycles": cycles,
        "canAssess": can_assess,
        "canEdit": can_edit,
        "submitted": submitted,
        "reportingManagerId": manager.get("reportingManagerId"),
        "reportingManagerCode": manager.get("reportingManagerCode"),
        "reportingManagerName": manager_name,
        "message": message,
    }


def save_mine_self(self: Any, actor: CurrentUser, body: dict[str, Any]) -> dict[str, Any]:
    payload = mine_self(self, actor, int(body["cycleId"]) if body.get("cycleId") else None)
    if not payload.get("memberId"):
        raise ApiError(str(payload.get("message") or "No appraisal cycle is assigned to you."))
    if not payload.get("canAssess"):
        raise ApiError("Self assessment is available only after you confirm your goals.")
    if not payload.get("canEdit"):
        raise ApiError(str(payload.get("message") or "This self assessment cannot be edited."))
    if body.get("submit"):
        for goal in payload.get("goals") or []:
            for kpi in goal.get("kpis") or []:
                match = next(
                    (
                        item
                        for item in (body.get("goals") or [])
                        if int(item.get("id") or 0) == int(goal.get("id") or 0)
                    ),
                    {},
                )
                kpi_match = next(
                    (
                        item
                        for item in (match.get("kpis") or [])
                        if int(item.get("id") or 0) == int(kpi.get("id") or 0)
                    ),
                    {},
                )
                if kpi_match.get("actualValue") in (None, ""):
                    raise ApiError("Enter the actual achievement for every KPI before submitting.")
    return self.save_self(actor, int(payload["memberId"]), body)


def mine_history(self: Any, actor: CurrentUser) -> dict[str, Any]:
    self._need_any(actor)
    employee_id = _employee_id(actor)
    rows = self._rows(
        """
        SELECT m.id, m.cycle_id, m.stage, m.goal_status, m.status, m.final_score, m.final_rating,
               c.name AS cycle_name, c.financial_year, c.status AS cycle_status,
               c.period_start, c.period_end,
               s.status AS self_status, s.submitted_at,
               mr.status AS manager_status, mr.rating AS manager_rating
        FROM hr.performance_cycle_employee m
        JOIN hr.performance_cycle c ON c.id = m.cycle_id
        LEFT JOIN hr.performance_self_review s ON s.cycle_employee_id = m.id
        LEFT JOIN hr.performance_manager_review mr ON mr.cycle_employee_id = m.id
        WHERE m.employee_id = :employee_id
        ORDER BY c.period_start DESC, m.id DESC
        """,
        {"employee_id": employee_id},
    )
    return {"employeeId": employee_id, "items": rows}


def _own_kpi(self: Any, actor: CurrentUser, kpi_id: int) -> dict[str, Any]:
    employee_id = _employee_id(actor)
    row = self._one(
        """
        SELECT k.id, k.evidence, m.id AS member_id, m.employee_id, m.stage, m.goal_status
        FROM hr.performance_goal_kpi k
        JOIN hr.performance_goal_assignment a ON a.id = k.assignment_id
        JOIN hr.performance_cycle_employee m ON m.id = a.cycle_employee_id
        WHERE k.id = :id
        """,
        {"id": kpi_id},
    )
    if not row:
        raise NotFound("KPI not found.")
    if int(row.get("employeeId") or 0) != employee_id:
        raise Forbidden("You can update only your own KPI evidence.")
    return row


def upload_mine_evidence(self: Any, actor: CurrentUser, kpi_id: int, file_name: str, raw: bytes) -> dict[str, Any]:
    self._need_any(actor)
    row = _own_kpi(self, actor, kpi_id)
    if str(row.get("goalStatus") or "") != "Confirmed" or str(row.get("stage") or "") != "SELF":
        raise ApiError("Evidence can be uploaded only during your self assessment.")
    review = self._one(
        "SELECT status FROM hr.performance_self_review WHERE cycle_employee_id=:id",
        {"id": row.get("memberId")},
    )
    if review and str(review.get("status") or "") == "Submitted":
        raise ApiError("This self assessment is submitted. Evidence cannot be changed.")
    storage.validate_file(file_name, raw)
    key = storage.store("hr.performance_goal_kpi", kpi_id, file_name, raw)
    evidence = f"file:{key}|{storage.clean_file_name(file_name)}"[:500]
    self._exec(
        "UPDATE hr.performance_goal_kpi SET evidence=:evidence WHERE id=:id",
        {"evidence": evidence, "id": kpi_id},
    )
    self._db.commit()
    return {"id": kpi_id, "evidence": evidence, "fileName": storage.clean_file_name(file_name)}


def download_mine_evidence(self: Any, actor: CurrentUser, kpi_id: int) -> tuple[bytes, str]:
    self._need_any(actor)
    row = _own_kpi(self, actor, kpi_id)
    evidence = str(row.get("evidence") or "")
    if not evidence.startswith("file:") or "|" not in evidence:
        raise NotFound("No evidence file is stored for this KPI.")
    key, name = evidence[5:].split("|", 1)
    raw = storage.read(key)
    if raw is None:
        raise NotFound("The evidence file is no longer available.")
    return raw, name or "evidence"


_STAGE_LABELS = {
    "GOAL": "Goal Setting",
    "CONFIRM": "Goal Confirmation",
    "SELF": "Self Assessment",
    "MANAGER": "Manager Review",
    "HOD": "HOD Review",
    "CALIBRATION": "Rating Calibration",
    "APPROVAL": "Final Approval",
    "LETTER": "Appraisal Letter",
    "DEVELOPMENT": "Training & Development",
    "CLOSED": "Closed",
}
_COMPETENCY_KEYS = (
    ("QUALITY", "qualityScore"),
    ("PRODUCTIVITY", "productivityScore"),
    ("BEHAVIOUR", "behaviourScore"),
    ("ATTENDANCE", "attendanceScore"),
)


def _present(value: Any) -> bool:
    return value not in (None, "")


def _employee_name(self: Any, employee_id: Any) -> str | None:
    if not employee_id:
        return None
    row = self._one(
        """
        SELECT LTRIM(RTRIM(first_name + N' ' + ISNULL(last_name, N''))) AS name
        FROM core.employee
        WHERE id = :id
        """,
        {"id": int(employee_id)},
    )
    name = str((row or {}).get("name") or "").strip()
    return name or None


_TRACKER_STAGE_LABELS = {
    **_STAGE_LABELS,
    "CALIBRATION": "HR Review",
    "LETTER": "Appraisal Published",
    "DEVELOPMENT": "Appraisal Published",
    "CLOSED": "Appraisal Published",
}


def _permission_employee_names(self: Any, code: str) -> list[str]:
    cache = getattr(self, "_tracker_perm_cache", None)
    if cache is None:
        cache = {}
        self._tracker_perm_cache = cache
    if code in cache:
        return list(cache[code])
    rows = self._rows(
        """
        SELECT DISTINCT LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N''))) AS name
        FROM core.app_user u
        JOIN core.user_role ur ON ur.app_user_id = u.id
        JOIN core.role_permission rp ON rp.role_id = ur.role_id
        JOIN core.permission p ON p.id = rp.permission_id
        JOIN core.employee e ON e.id = u.employee_id
        WHERE p.code = :code
        ORDER BY name
        """,
        {"code": code},
    )
    names = [str(row.get("name") or "").strip() for row in rows if str(row.get("name") or "").strip()]
    cache[code] = names
    return list(names)


def _pending_approvers(self: Any, member: dict[str, Any]) -> list[str]:
    """Resolve the current pending approver from existing stage assignments."""
    stage = str(member.get("stage") or "")
    employee_name = str(member.get("employeeName") or "").strip()
    manager_name = str(member.get("managerName") or "").strip() or _employee_name(self, member.get("reportingManagerId"))
    hod_name = str(member.get("hodName") or "").strip() or _employee_name(self, member.get("headEmployeeId"))
    if stage == "GOAL":
        return _permission_employee_names(self, "hr.performance.manage") or ["HR"]
    if stage in {"CONFIRM", "SELF"}:
        return [employee_name] if employee_name else []
    if stage == "MANAGER":
        override = department_approver(self, member.get("departmentId"), "MANAGER")
        if override and override.get("employeeName"):
            return [str(override["employeeName"])]
        return [manager_name] if manager_name else ["Assigned Reporting Manager"]
    if stage == "HOD":
        override = department_approver(self, member.get("departmentId"), "HOD")
        if override and override.get("employeeName"):
            return [str(override["employeeName"])]
        return [hod_name] if hod_name else ["HOD"]
    if stage in {"CALIBRATION", "LETTER", "DEVELOPMENT"}:
        return _permission_employee_names(self, "hr.performance.manage") or ["HR"]
    if stage == "APPROVAL":
        return _permission_employee_names(self, "hr.performance.approve") or ["Approver"]
    return []


def _pending_with_label(names: list[str]) -> str | None:
    return ", ".join(names) if names else None


def _workflow_status(stage: str) -> str:
    if stage == "CLOSED":
        return "Completed"
    if stage in {"LETTER", "DEVELOPMENT"}:
        return "Published"
    return "Pending"


def _parse_stamp(value: Any):
    from datetime import datetime

    if value is None or value == "":
        return None
    if hasattr(value, "date"):
        return value
    text = str(value).replace("T", " ")[:19]
    try:
        return datetime.strptime(text, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        try:
            return datetime.strptime(text[:10], "%Y-%m-%d")
        except ValueError:
            return None


def _days_pending(stage: str, submitted_at: Any) -> int:
    from datetime import datetime, timezone

    if stage == "CLOSED":
        return 0
    stamp = _parse_stamp(submitted_at)
    if stamp is None:
        return 0
    today = datetime.now(timezone.utc).date()
    start = stamp.date() if hasattr(stamp, "date") else today
    return max(0, (today - start).days)


def _rating_rules(self: Any) -> tuple[dict[str, float], list[dict[str, Any]]]:
    rows = self._rows("SELECT * FROM hr.performance_rating_config ORDER BY sort_order")
    weights = {
        str(row.get("code")): float(row["weight"])
        for row in rows
        if str(row.get("kind") or "") == "weight" and row.get("weight") is not None
    }
    bands = [row for row in rows if str(row.get("kind") or "") == "band"]
    return weights, bands


def _goal_inputs_present(goals: list[dict[str, Any]], use_manager: bool = False) -> bool:
    for row in goals:
        if _present(row.get("actualValue")):
            return True
        if use_manager and _present(row.get("managerRating")):
            return True
        if _present(row.get("selfRating")):
            return True
    return False


def _honest_score(self: Any, member_id: int, goals: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Score only from persisted ratings. Missing values are not replaced with defaults."""
    goals = goals if goals is not None else self._rows(
        "SELECT * FROM hr.performance_goal_assignment WHERE cycle_employee_id=:id ORDER BY id",
        {"id": member_id},
    )
    review = self._one(
        "SELECT * FROM hr.performance_self_review WHERE cycle_employee_id=:id",
        {"id": member_id},
    ) or {}
    manager = self._one(
        "SELECT * FROM hr.performance_manager_review WHERE cycle_employee_id=:id",
        {"id": member_id},
    ) or {}
    hod = self._one(
        "SELECT * FROM hr.performance_hod_review WHERE cycle_employee_id=:id",
        {"id": member_id},
    ) or {}
    calibration = self._one(
        "SELECT TOP 1 * FROM hr.performance_calibration WHERE cycle_employee_id=:id ORDER BY id DESC",
        {"id": member_id},
    ) or {}
    weights, bands = _rating_rules(self)
    manager_submitted = str(manager.get("status") or "") == "Submitted"
    parts: dict[str, float] = {}
    if _goal_inputs_present(goals, use_manager=manager_submitted):
        parts["GOAL"] = goal_score(goals)
    for code, key in _COMPETENCY_KEYS:
        if _present(manager.get(key)):
            parts[code] = float(manager[key])
        elif _present(review.get(key)):
            parts[code] = float(review[key])
    score = None
    if _present(calibration.get("adjustedRating")) and float(calibration["adjustedRating"]) > 0:
        score = round(float(calibration["adjustedRating"]), 2)
    elif str(hod.get("status") or "") == "Submitted" and _present(hod.get("rating")):
        score = round(float(hod["rating"]), 2)
    elif weights and parts and all(code in parts for code in weights):
        score = weighted_score(parts, weights)
    elif manager_submitted and _present(manager.get("rating")):
        score = round(float(manager["rating"]), 2)
    rating = rating_name(score, bands) if score is not None and bands else "Unrated"
    return {
        "parts": parts,
        "score": score,
        "rating": rating,
        "calculated": score is not None,
        "rulesConfigured": bool(weights and bands),
    }


def _workflow_display(self: Any, detail: dict[str, Any]) -> dict[str, Any]:
    employee = detail.get("employee") or {}
    stage = str(employee.get("stage") or "")
    self_review = detail.get("selfReview") or {}
    manager_review = detail.get("managerReview") or {}
    scorecard = detail.get("scorecard") or {}
    manager_submitted = str(manager_review.get("status") or "") == "Submitted"
    manager_rating = manager_review.get("rating") if manager_submitted and _present(manager_review.get("rating")) else None
    manager_name = _employee_name(self, employee.get("reportingManagerId"))
    pending = _pending_with_label(_pending_approvers(self, employee))
    honest = detail.get("score") or {}
    self_score = None
    if honest.get("rulesConfigured") and _goal_inputs_present(detail.get("goals") or []):
        self_score = (honest.get("parts") or {}).get("GOAL")
    return {
        "selfAssessmentStatus": str(self_review.get("status") or "Not started"),
        "selfAssessmentScore": self_score,
        "kpiAchievement": scorecard.get("kpiAchievement"),
        "managerRatingStatus": "Submitted" if manager_submitted else "Unrated",
        "managerScore": manager_rating,
        "stage": stage or None,
        "stageLabel": _STAGE_LABELS.get(stage, stage or "—"),
        "pendingWith": pending,
        "reportingManagerName": manager_name,
    }


_recovered_detail = PerformanceService.detail
_recovered_score = PerformanceService._score
_recovered_save_self = PerformanceService.save_self


def _review_access(actor: CurrentUser, payload: dict[str, Any]) -> dict[str, Any]:
    employee = payload.get("employee") or {}
    stage = str(employee.get("stage") or "")
    actor_id = int(actor.employee_id or 0)
    employee_id = int(employee.get("employeeId") or 0)
    manager_id = int(employee.get("reportingManagerId") or 0)
    hod_id = int(employee.get("headEmployeeId") or 0)
    manage = actor.can("hr.performance.manage")
    review = actor.can("hr.performance.review")
    approve = actor.can("hr.performance.approve")
    self_review = payload.get("selfReview") or {}
    manager_review = payload.get("managerReview") or {}
    hod_review = payload.get("hodReview") or {}
    self_open = str(self_review.get("status") or "") != "Submitted"
    manager_open = str(manager_review.get("status") or "") != "Submitted"
    hod_open = str(hod_review.get("status") or "") != "Submitted"
    return {
        "canEditSelf": stage == "SELF" and self_open and actor_id == employee_id,
        "canEditManager": stage == "MANAGER" and manager_open and (manage or (review and actor_id == manager_id)),
        "canEditHod": stage == "HOD" and hod_open and (manage or (review and actor_id == hod_id)),
        "canEditCalibration": stage == "CALIBRATION" and manage,
        "canEditApproval": stage == "APPROVAL" and approve,
        "assignedManagerId": manager_id or None,
        "assignedHodId": hod_id or None,
    }


def detail(self: Any, actor: CurrentUser, member_id: int) -> dict[str, Any]:
    payload = _recovered_detail(self, actor, member_id)
    payload["score"] = _honest_score(self, member_id)
    payload["workflow"] = _workflow_display(self, payload)
    payload["access"] = _review_access(actor, payload)
    _weights, bands = _rating_rules(self)
    payload["ratingScale"] = bands
    payload["ratingChoices"] = rating_choices(bands)
    payload["managerScore"] = manager_weighted_score(list(payload.get("goals") or []))
    payload["goals"] = enrich_assigned_goals(self, list(payload.get("goals") or []))
    employee = payload.get("employee") or {}
    member_id = int(employee.get("id") or member_id)
    try:
        payload["applicableMasters"] = applicable_masters(
            self,
            actor,
            member_id=member_id,
        )
    except Exception:
        payload["applicableMasters"] = {"categories": [], "kpis": [], "competencies": [], "weights": []}
    try:
        from trishul_api.modules.hr.performance.goal_template import schema_ready

        if schema_ready(self):
            payload["goalTemplateSnapshots"] = self._rows(
                """
                SELECT s.assignment_id, s.template_id, s.template_code, s.template_version,
                       s.kra_id, s.kpa_id, s.library_kpi_id, s.kpi_code, s.kpi_name, s.weight,
                       s.measure_type, s.direction, s.tracking_mechanism, s.target_definition
                FROM hr.performance_goal_template_snapshot s
                JOIN hr.performance_goal_assignment a ON a.id = s.assignment_id
                WHERE a.cycle_employee_id=:id
                ORDER BY s.id
                """,
                {"id": member_id},
            )
        else:
            payload["goalTemplateSnapshots"] = []
    except Exception:
        payload["goalTemplateSnapshots"] = []
    return payload


def score(self: Any, member_id: int, goals: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return _honest_score(self, member_id, goals)


def save_self(self: Any, actor: CurrentUser, member_id: int, body: dict[str, Any]) -> dict[str, Any]:
    member = self._member(actor, member_id)
    if int(member.get("employeeId") or 0) != int(actor.employee_id or 0) and not actor.can("hr.performance.manage"):
        raise Forbidden("You can complete only your own self assessment.")
    if self._goal_status_of(member) != "Confirmed":
        raise ApiError("Self assessment is available only after you confirm your goals.")
    review = self._one(
        "SELECT status FROM hr.performance_self_review WHERE cycle_employee_id=:id",
        {"id": member_id},
    )
    if review and str(review.get("status") or "") == "Submitted":
        raise ApiError("This self assessment is submitted. Employee values cannot be changed.")
    if str(member.get("stage") or "") != "SELF":
        raise ApiError("Self assessment is closed for this cycle.")
    result = _recovered_save_self(self, actor, member_id, body)
    if body.get("submit"):
        manager_id = member.get("reportingManagerId")
        if manager_id:
            self._notify(
                int(manager_id),
                member_id,
                f"Self assessment submitted by {member.get('employeeName') or 'an employee'}.",
            )
    return result


PerformanceService.mine_goals = mine_goals
PerformanceService.mine_cycles = mine_cycles
PerformanceService.mine_self = mine_self
PerformanceService.save_mine_self = save_mine_self
PerformanceService.mine_history = mine_history
PerformanceService.upload_mine_evidence = upload_mine_evidence
PerformanceService.download_mine_evidence = download_mine_evidence
PerformanceService.save_self = save_self
def _assert_assigned_reviewer(actor: CurrentUser, member: dict[str, Any], stage: str) -> None:
    if str(member.get("stage") or "") != stage:
        raise ApiError(f"This appraisal is at {member.get('stage')}. Complete the current stage first.")
    actor_id = int(actor.employee_id or 0)
    if actor.can("hr.performance.manage"):
        return
    if stage == "MANAGER":
        if not actor.can("hr.performance.review") or actor_id != int(member.get("reportingManagerId") or 0):
            raise Forbidden("Only the assigned reporting manager can complete this review.")
        return
    if stage == "HOD":
        if not actor.can("hr.performance.review") or actor_id != int(member.get("headEmployeeId") or 0):
            raise Forbidden("Only the assigned HOD can complete this review.")
        return
    raise Forbidden("You cannot update this appraisal stage.")


_MANAGER_RECOMMENDATIONS = ("Recommend", "Recommend with Improvement", "Not Recommend")
_MANAGER_ASSESSMENT = (
    ("qualityScore", "Quality rating"),
    ("productivityScore", "Productivity rating"),
    ("behaviourScore", "Behaviour rating"),
    ("attendanceScore", "Attendance and discipline rating"),
)


def _blank(value: Any) -> bool:
    return value is None or str(value).strip() == ""


def _member_goals(self: Any, member_id: int) -> list[dict[str, Any]]:
    goals = self._rows(
        "SELECT * FROM hr.performance_goal_assignment WHERE cycle_employee_id=:id ORDER BY id",
        {"id": member_id},
    )
    kpis = self._rows(
        """
        SELECT k.* FROM hr.performance_goal_kpi k
        JOIN hr.performance_goal_assignment a ON a.id = k.assignment_id
        WHERE a.cycle_employee_id=:id ORDER BY k.id
        """,
        {"id": member_id},
    )
    grouped: dict[int, list[dict[str, Any]]] = {}
    for kpi in kpis:
        grouped.setdefault(int(kpi.get("assignmentId") or 0), []).append(kpi)
    for goal in goals:
        goal["kpis"] = grouped.get(int(goal.get("id") or 0), [])
    return goals


def _assert_scale_rating(value: Any, choices: list[dict[str, Any]], label: str) -> None:
    if _blank(value):
        return
    allowed = {float(item["value"]) for item in choices}
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ApiError(f"{label} must use the configured rating scale.") from exc
    if not any(abs(number - item) < 0.001 for item in allowed):
        raise ApiError(f"{label} must use the configured rating scale.")


def _optional_rating(value: Any) -> float | None:
    if _blank(value):
        return None
    return float(value)


def _save_manager_kpis(self: Any, member_id: int, goals: list[dict[str, Any]]) -> None:
    for goal in goals:
        for kpi in goal.get("kpis") or []:
            if not kpi.get("id"):
                continue
            self._exec(
                """
                UPDATE hr.performance_goal_kpi
                SET manager_rating=:rating, manager_comment=:comment
                WHERE id=:kpi_id
                  AND assignment_id IN (
                      SELECT id FROM hr.performance_goal_assignment WHERE cycle_employee_id=:id
                  )
                """,
                {
                    "rating": None if _blank(kpi.get("managerRating")) else kpi.get("managerRating"),
                    "comment": None if _blank(kpi.get("managerComment")) else kpi.get("managerComment"),
                    "kpi_id": kpi.get("id"),
                    "id": member_id,
                },
            )
        if goal.get("id") and not (goal.get("kpis") or []):
            self._exec(
                """
                UPDATE hr.performance_goal_assignment
                SET manager_rating=:rating
                WHERE id=:goal_id AND cycle_employee_id=:id
                """,
                {
                    "rating": None if _blank(goal.get("managerRating")) else goal.get("managerRating"),
                    "goal_id": goal.get("id"),
                    "id": member_id,
                },
            )


def _store_goal_manager_scores(self: Any, member_id: int, goals: list[dict[str, Any]]) -> None:
    for goal in goals:
        if not goal.get("id"):
            continue
        score = manager_weighted_score([{**goal, "weightage": goal.get("weightage") or 0}])
        self._exec(
            """
            UPDATE hr.performance_goal_assignment
            SET manager_rating=:rating
            WHERE id=:goal_id AND cycle_employee_id=:id
            """,
            {"rating": score, "goal_id": goal.get("id"), "id": member_id},
        )


def _validate_manager_payload(
    body: dict[str, Any],
    goals: list[dict[str, Any]],
    choices: list[dict[str, Any]],
    submit: bool,
) -> None:
    if not choices:
        raise ApiError("Configure the rating scale in Performance Settings before saving a manager review.")
    for goal in goals:
        kpis = list(goal.get("kpis") or [])
        if kpis:
            for kpi in kpis:
                _assert_scale_rating(kpi.get("managerRating"), choices, f"Manager KPI rating for {kpi.get('name') or 'KPI'}")
                if submit and _blank(kpi.get("managerRating")):
                    raise ApiError(f"Enter the manager KPI rating for {kpi.get('name') or 'each KPI'}.")
        else:
            _assert_scale_rating(goal.get("managerRating"), choices, f"Manager rating for {goal.get('name') or 'goal'}")
            if submit and _blank(goal.get("managerRating")):
                raise ApiError(f"Enter the manager rating for {goal.get('name') or 'each goal'}.")
    for key, label in _MANAGER_ASSESSMENT:
        _assert_scale_rating(body.get(key), choices, label)
    recommendation = str(body.get("recommendation") or "").strip()
    if recommendation and recommendation not in _MANAGER_RECOMMENDATIONS:
        raise ApiError("Choose Recommend, Recommend with Improvement, or Not Recommend.")
    if not submit:
        return
    required = (
        ("achievements", "Enter achievements before submitting."),
        ("competencies", "Enter competencies before submitting."),
        ("strengths", "Enter strengths before submitting."),
        ("improvements", "Enter improvements before submitting."),
        ("comments", "Enter manager comments before submitting."),
    )
    for key, message in required:
        if _blank(body.get(key)):
            raise ApiError(message)
    if recommendation not in _MANAGER_RECOMMENDATIONS:
        raise ApiError("Choose a manager recommendation before submitting.")


def save_manager(self: Any, actor: CurrentUser, member_id: int, body: dict[str, Any]) -> dict[str, Any]:
    member = self._member(actor, member_id)
    _assert_assigned_reviewer(actor, member, "MANAGER")
    existing = self._one(
        "SELECT status FROM hr.performance_manager_review WHERE cycle_employee_id=:id",
        {"id": member_id},
    )
    if existing and str(existing.get("status") or "") == "Submitted":
        raise ApiError("This manager review is submitted. It can be edited after it is sent back.")
    submit = bool(body.get("submit"))
    _weights, bands = _rating_rules(self)
    choices = rating_choices(bands)
    payload_goals = list(body.get("goals") or [])
    _validate_manager_payload(body, payload_goals, choices, submit)
    _save_manager_kpis(self, member_id, payload_goals)
    stored_goals = _member_goals(self, member_id)
    score = manager_weighted_score(stored_goals)
    if submit and score is None:
        raise ApiError("Rate every KPI so the overall manager score can be calculated from the configured weightages.")
    _store_goal_manager_scores(self, member_id, stored_goals)
    status = "Submitted" if submit else "Draft"
    self._exec(
        """
        MERGE hr.performance_manager_review AS target
        USING (SELECT :id AS cycle_employee_id) AS source
            ON target.cycle_employee_id = source.cycle_employee_id
        WHEN MATCHED THEN UPDATE SET
            reviewer_employee_id=:reviewer, rating=:rating, comments=:comments,
            strengths=:strengths, improvements=:improvements, achievements=:achievements,
            challenges=:challenges, competencies=:competencies, quality_score=:quality,
            productivity_score=:productivity, behaviour_score=:behaviour,
            attendance_score=:attendance, recommendation=:recommendation, status=:status,
            submitted_at=CASE WHEN :status=N'Submitted' THEN SYSUTCDATETIME() ELSE submitted_at END,
            updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
        WHEN NOT MATCHED THEN INSERT (
            cycle_employee_id, reviewer_employee_id, rating, comments, strengths, improvements,
            achievements, challenges, competencies, quality_score, productivity_score,
            behaviour_score, attendance_score, recommendation, status, submitted_at, updated_by_user_id
        ) VALUES (
            :id, :reviewer, :rating, :comments, :strengths, :improvements,
            :achievements, :challenges, :competencies, :quality, :productivity,
            :behaviour, :attendance, :recommendation, :status,
            CASE WHEN :status=N'Submitted' THEN SYSUTCDATETIME() ELSE NULL END, :user_id
        );
        """,
        {
            "id": member_id,
            "reviewer": actor.employee_id,
            "rating": score,
            "comments": None if _blank(body.get("comments")) else body.get("comments"),
            "strengths": None if _blank(body.get("strengths")) else body.get("strengths"),
            "improvements": None if _blank(body.get("improvements")) else body.get("improvements"),
            "achievements": None if _blank(body.get("achievements")) else body.get("achievements"),
            "challenges": None if _blank(body.get("challenges")) else body.get("challenges"),
            "competencies": None if _blank(body.get("competencies")) else body.get("competencies"),
            "quality": _optional_rating(body.get("qualityScore")),
            "productivity": _optional_rating(body.get("productivityScore")),
            "behaviour": _optional_rating(body.get("behaviourScore")),
            "attendance": _optional_rating(body.get("attendanceScore")),
            "recommendation": None if _blank(body.get("recommendation")) else str(body.get("recommendation")).strip(),
            "status": status,
            "user_id": actor.id,
        },
    )
    self._history(member_id, "MANAGER", "Manager review submitted" if submit else "Manager review saved", actor, "")
    if submit:
        self._move(member, "HOD", actor, "Manager review submitted", False, "")
        hod_id = member.get("headEmployeeId")
        if hod_id:
            self._notify(int(hod_id), member_id, f"Manager review submitted for {member.get('employeeName') or 'an employee'}.")
    self._db.commit()
    return self.detail(actor, member_id)


def save_hod(self: Any, actor: CurrentUser, member_id: int, body: dict[str, Any]) -> dict[str, Any]:
    member = self._member(actor, member_id)
    _assert_assigned_reviewer(actor, member, "HOD")
    existing = self._one(
        "SELECT status FROM hr.performance_hod_review WHERE cycle_employee_id=:id",
        {"id": member_id},
    )
    if existing and str(existing.get("status") or "") == "Submitted":
        raise ApiError("This HOD review is submitted. It can be edited after it is sent back.")
    submit = bool(body.get("submit"))
    if submit and body.get("rating") in (None, "") and body.get("recommendedRating") in (None, ""):
        raise ApiError("Enter the recommended rating before submitting.")
    status = "Submitted" if submit else "Draft"
    rating = body.get("rating") if body.get("rating") not in (None, "") else body.get("recommendedRating")
    self._exec(
        """
        MERGE hr.performance_hod_review AS target
        USING (SELECT :id AS cycle_employee_id) AS source
            ON target.cycle_employee_id = source.cycle_employee_id
        WHEN MATCHED THEN UPDATE SET
            reviewer_employee_id=:reviewer, rating=:rating, comments=:comments,
            recommendation=:recommendation, status=:status,
            submitted_at=CASE WHEN :status=N'Submitted' THEN SYSUTCDATETIME() ELSE submitted_at END,
            updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
        WHEN NOT MATCHED THEN INSERT (
            cycle_employee_id, reviewer_employee_id, rating, recommendation, comments,
            status, submitted_at, updated_by_user_id
        ) VALUES (
            :id, :reviewer, :rating, :recommendation, :comments, :status,
            CASE WHEN :status=N'Submitted' THEN SYSUTCDATETIME() ELSE NULL END, :user_id
        );
        """,
        {
            "id": member_id,
            "reviewer": actor.employee_id,
            "rating": rating,
            "comments": body.get("comments"),
            "recommendation": body.get("recommendation"),
            "status": status,
            "user_id": actor.id,
        },
    )
    self._history(member_id, "HOD", "HOD review submitted" if submit else "HOD review saved", actor, "")
    if submit:
        self._move(member, "CALIBRATION", actor, "HOD review submitted", False, "")
    self._db.commit()
    return self.detail(actor, member_id)


def download_review_evidence(self: Any, actor: CurrentUser, member_id: int, kpi_id: int) -> tuple[bytes, str]:
    self._member(actor, member_id)
    row = self._one(
        """
        SELECT k.evidence
        FROM hr.performance_goal_kpi k
        JOIN hr.performance_goal_assignment a ON a.id = k.assignment_id
        WHERE k.id=:kpi_id AND a.cycle_employee_id=:id
        """,
        {"kpi_id": kpi_id, "id": member_id},
    )
    evidence = str((row or {}).get("evidence") or "")
    if not evidence.startswith("file:") or "|" not in evidence:
        raise NotFound("No evidence file is stored for this KPI.")
    key, name = evidence[5:].split("|", 1)
    raw = storage.read(key)
    if raw is None:
        raise NotFound("The evidence file is no longer available.")
    return raw, name or "evidence"


_recovered_save_kpi_achievements = PerformanceService.save_kpi_achievements
_recovered_calibrate = PerformanceService.calibrate
_recovered_approve = PerformanceService.approve


def save_kpi_achievements(self: Any, actor: CurrentUser, member_id: int, body: dict[str, Any]) -> dict[str, Any]:
    member = self._member(actor, member_id)
    stage = str(member.get("stage") or "")
    is_self = int(member.get("employeeId") or 0) == int(actor.employee_id or 0)
    if is_self:
        review = self._one(
            "SELECT status FROM hr.performance_self_review WHERE cycle_employee_id=:id",
            {"id": member_id},
        )
        if review and str(review.get("status") or "") == "Submitted":
            raise ApiError("This self assessment is submitted. Employee values cannot be changed.")
        if stage != "SELF":
            raise ApiError("Employee KPI values can be changed only during self assessment.")
        return _recovered_save_kpi_achievements(self, actor, member_id, body)
    _assert_assigned_reviewer(actor, member, "MANAGER")
    existing = self._one(
        "SELECT status FROM hr.performance_manager_review WHERE cycle_employee_id=:id",
        {"id": member_id},
    )
    if existing and str(existing.get("status") or "") == "Submitted":
        raise ApiError("This manager review is submitted. It can be edited after it is sent back.")
    for item in list(body.get("kpis") or []):
        if not item.get("id"):
            continue
        self._exec(
            """
            UPDATE hr.performance_goal_kpi
            SET manager_rating=:rating, manager_comment=:comment
            WHERE id=:kpi_id
              AND assignment_id IN (
                  SELECT id FROM hr.performance_goal_assignment WHERE cycle_employee_id=:id
              )
            """,
            {
                "rating": item.get("managerRating"),
                "comment": item.get("managerComment"),
                "kpi_id": item.get("id"),
                "id": member_id,
            },
        )
    self._history(member_id, "MANAGER", "Manager KPI ratings saved", actor, "")
    self._db.commit()
    return self.detail(actor, member_id)


def calibrate(self: Any, actor: CurrentUser, member_id: int, body: dict[str, Any]) -> dict[str, Any]:
    if not actor.can("hr.performance.manage"):
        raise Forbidden("Only HR can calibrate a rating.")
    return _recovered_calibrate(self, actor, member_id, body)


def approve(self: Any, actor: CurrentUser, member_id: int, body: dict[str, Any]) -> dict[str, Any]:
    if not actor.can("hr.performance.approve"):
        raise Forbidden("Only authorized HR can complete final approval.")
    result = _recovered_approve(self, actor, member_id, body)
    honest = _honest_score(self, member_id)
    if honest.get("score") is not None:
        self._exec(
            """
            UPDATE hr.performance_cycle_employee
            SET final_score=:score, final_rating=:rating, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
            WHERE id=:id
            """,
            {
                "score": honest["score"],
                "rating": honest["rating"],
                "user_id": actor.user_id,
                "id": member_id,
            },
        )
        self._db.commit()
    return result


def approval_tracker(self: Any, actor: CurrentUser, filters: dict[str, Any]) -> dict[str, Any]:
    """List appraisal workflow rows using existing stage, assignment and history tables."""
    self._need_any(actor)
    self._scope(actor)
    cycle_id = filters.get("cycleId") or None
    department_id = filters.get("departmentId") or None
    stage = str(filters.get("stage") or "").strip() or None
    pending_with = str(filters.get("pendingWith") or "").strip() or None
    status = str(filters.get("status") or "").strip() or None
    search = str(filters.get("search") or "").strip() or None
    page = max(1, int(filters.get("page") or 1))
    page_size = min(100, max(1, int(filters.get("pageSize") or 10)))
    scope_sql, params = self._member_filter(actor, cycle_id, department_id, None)
    params = {
        **params,
        "stage": stage,
        "search": f"%{search}%" if search else None,
    }
    rows = self._rows(
        f"""
        SELECT m.id, m.stage, m.status, m.cycle_id, m.updated_at, m.created_at,
               c.name AS cycle_name,
               e.employee_code, e.department_id, e.reporting_manager_id,
               LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N''))) AS employee_name,
               d.name AS department_name, d.head_employee_id,
               g.name AS designation_name,
               LTRIM(RTRIM(mgr.first_name + N' ' + ISNULL(mgr.last_name, N''))) AS manager_name,
               LTRIM(RTRIM(hod.first_name + N' ' + ISNULL(hod.last_name, N''))) AS hod_name,
               hist.created_at AS submitted_at
        FROM hr.performance_cycle_employee m
        JOIN hr.performance_cycle c ON c.id = m.cycle_id AND c.status = N'Published'
        JOIN core.employee e ON e.id = m.employee_id
        LEFT JOIN hr.department d ON d.id = e.department_id
        LEFT JOIN hr.designation g ON g.id = e.designation_id
        LEFT JOIN core.employee mgr ON mgr.id = e.reporting_manager_id
        LEFT JOIN core.employee hod ON hod.id = d.head_employee_id
        OUTER APPLY (
            SELECT TOP 1 created_at
            FROM hr.performance_workflow_history h
            WHERE h.cycle_employee_id = m.id
            ORDER BY h.id DESC
        ) hist
        WHERE 1 = 1
        {scope_sql}
          AND (
                :stage IS NULL
                OR (:stage = N'PUBLISHED' AND m.stage IN (N'LETTER', N'DEVELOPMENT', N'CLOSED'))
                OR m.stage = :stage
              )
          AND (
                :search IS NULL
                OR e.first_name LIKE :search
                OR e.last_name LIKE :search
                OR e.employee_code LIKE :search
              )
        ORDER BY e.first_name, m.id
        """,
        params,
    )
    items: list[dict[str, Any]] = []
    approvers: set[str] = set()
    for row in rows:
        names = _pending_approvers(self, row)
        approvers.update(names)
        current_stage = str(row.get("stage") or "")
        submitted = row.get("submittedAt") or row.get("updatedAt") or row.get("createdAt")
        item = {
            "id": row.get("id"),
            "employeeCode": row.get("employeeCode"),
            "employeeName": row.get("employeeName"),
            "departmentName": row.get("departmentName"),
            "designationName": row.get("designationName"),
            "cycleId": row.get("cycleId"),
            "cycleName": row.get("cycleName"),
            "stage": current_stage,
            "stageLabel": _TRACKER_STAGE_LABELS.get(current_stage, current_stage or "—"),
            "pendingWith": _pending_with_label(names),
            "pendingApprovers": names,
            "submissionDate": submitted,
            "daysPending": _days_pending(current_stage, submitted),
            "workflowStatus": _workflow_status(current_stage),
            "reportingManagerName": row.get("managerName"),
            "hodName": row.get("hodName"),
        }
        if pending_with and pending_with not in names and pending_with != item["pendingWith"]:
            continue
        if status and item["workflowStatus"] != status:
            continue
        items.append(item)
    total = len(items)
    start = (page - 1) * page_size
    return {
        "items": items[start : start + page_size],
        "total": total,
        "page": page,
        "pageSize": page_size,
        "approvers": sorted(approvers),
    }


_recovered_save_assigned_goal = PerformanceService.save_assigned_goal
_recovered_publish_cycle = PerformanceService.publish_cycle
_recovered_eligibility = PerformanceService.eligibility


def _ensure_goal_category(service: Any, member_id: int, name: str) -> None:
    if not name:
        return
    member = service._one(
        """
        SELECT e.department_id
        FROM hr.performance_cycle_employee m
        JOIN core.employee e ON e.id = m.employee_id
        WHERE m.id=:id
        """,
        {"id": member_id},
    )
    if not member:
        return
    existing = service._one(
        """
        SELECT id FROM hr.performance_rating_config
        WHERE kind=N'category' AND is_active=1 AND name=:name
          AND (department_id IS NULL OR department_id=:department_id)
        """,
        {"name": name, "department_id": member.get("departmentId")},
    )
    if existing:
        return
    from trishul_api.modules.hr.performance.masters import _unique_code

    service._exec(
        """
        INSERT INTO hr.performance_rating_config
            (kind, code, name, description, is_active, department_id, created_at, created_by_user_id)
        VALUES
            (N'category', :code, :name, :name, 1, :department_id, SYSUTCDATETIME(), NULL)
        """,
        {
            "code": _unique_code(service, "category", name, member.get("departmentId"), None)[:40],
            "name": name,
            "department_id": member.get("departmentId"),
        },
    )
    service._db.commit()


def _scale_kpi_weights_for_save(kpis: list[dict[str, Any]]) -> list[float]:
    originals = [float(item.get("weightage") or 0) for item in kpis]
    total = sum(originals)
    if not kpis or abs(total - 100) <= 0.01 or total <= 0:
        return originals
    running = 0.0
    for index, item in enumerate(kpis):
        if index == len(kpis) - 1:
            item["weightage"] = round(100 - running, 2)
        else:
            scaled = round(originals[index] / total * 100, 2)
            item["weightage"] = scaled
            running += scaled
    return originals


def save_assigned_goal(self: Any, actor: CurrentUser, member_id: int, body: dict[str, Any]) -> dict[str, Any]:
    validate_assigned_goal(self, member_id, body)
    _ensure_goal_category(self, member_id, str(body.get("category") or "").strip())
    kpis = list(body.get("kpis") or [])
    original_weights = _scale_kpi_weights_for_save(kpis)
    body["kpis"] = kpis
    result = _recovered_save_assigned_goal(self, actor, member_id, body)
    assignment_id = body.get("id") or (result.get("id") if isinstance(result, dict) else None)
    if not assignment_id:
        latest = self._one(
            """
            SELECT TOP 1 id FROM hr.performance_goal_assignment
            WHERE cycle_employee_id=:id
            ORDER BY id DESC
            """,
            {"id": member_id},
        )
        assignment_id = latest.get("id") if latest else None
    if assignment_id:
        stored = self._rows(
            "SELECT id, name FROM hr.performance_goal_kpi WHERE assignment_id=:id ORDER BY id",
            {"id": assignment_id},
        )
        for index, kpi in enumerate(kpis):
            if kpi.get("libraryKpiId") and kpi.get("name"):
                self._exec(
                    """
                    UPDATE hr.performance_goal_kpi
                    SET library_kpi_id=:library_kpi_id
                    WHERE assignment_id=:assignment_id AND name=:name
                    """,
                    {
                        "library_kpi_id": kpi.get("libraryKpiId"),
                        "assignment_id": assignment_id,
                        "name": kpi.get("name"),
                    },
                )
            if index < len(original_weights) and index < len(stored):
                self._exec(
                    """
                    UPDATE hr.performance_goal_kpi
                    SET weightage=:weightage,
                        measure_type=:measure_type,
                        direction=:direction
                    WHERE id=:id
                    """,
                    {
                        "weightage": original_weights[index],
                        "measure_type": kpi.get("measureType"),
                        "direction": kpi.get("direction"),
                        "id": stored[index]["id"],
                    },
                )
        if body.get("weightage") is not None:
            self._exec(
                """
                UPDATE hr.performance_goal_assignment
                SET weightage=:weightage
                WHERE id=:id
                """,
                {"weightage": body.get("weightage"), "id": assignment_id},
            )
        self._db.commit()
    return result


def publish_cycle(self: Any, actor: CurrentUser, cycle_id: int) -> dict[str, Any]:
    result = _recovered_publish_cycle(self, actor, cycle_id)
    snapshot_cycle_weights(self, cycle_id)
    self._db.commit()
    return result


def eligibility(self: Any, actor: CurrentUser, body: dict[str, Any]) -> dict[str, Any]:
    result = _recovered_eligibility(self, actor, body)
    rules = self._rows(
        """
        SELECT code, name, description, department_id, is_active
        FROM hr.performance_rating_config
        WHERE kind=N'eligibility'
        """
    )
    overrides = [row for row in rules if row.get("departmentId")]
    result["eligibilityRules"] = rules
    result["departmentOverrides"] = overrides
    return result


def settings(self: Any, actor: CurrentUser, include_inactive_parents: bool = False) -> dict[str, Any]:
    return department_settings(self, actor, include_inactive_parents)


def save_settings(self: Any, actor: CurrentUser, body: dict[str, Any]) -> dict[str, Any]:
    return save_department_settings(self, actor, body)


def employee_masters(self: Any, actor: CurrentUser, member_id: int) -> dict[str, Any]:
    return applicable_masters(self, actor, member_id=member_id)


def kras(self: Any, actor: CurrentUser, filters: dict[str, Any]) -> dict[str, Any]:
    from trishul_api.modules.hr.performance.kra import list_kras

    return list_kras(self, actor, filters)


def kra_detail(self: Any, actor: CurrentUser, kra_id: int) -> dict[str, Any]:
    from trishul_api.modules.hr.performance.kra import get_kra

    return get_kra(self, actor, kra_id)


def save_kra(self: Any, actor: CurrentUser, body: dict[str, Any]) -> dict[str, Any]:
    from trishul_api.modules.hr.performance.kra import save_kra as persist_kra

    return persist_kra(self, actor, body)


def set_kra_status(self: Any, actor: CurrentUser, kra_id: int, active: bool) -> dict[str, Any]:
    from trishul_api.modules.hr.performance.kra import set_kra_status as persist_status

    return persist_status(self, actor, kra_id, active)


def assigned_kras(self: Any, actor: CurrentUser, employee_id: int | None = None) -> dict[str, Any]:
    from trishul_api.modules.hr.performance.kra import assigned_kras as load_assigned

    return load_assigned(self, actor, employee_id)


def kpas(self: Any, actor: CurrentUser, filters: dict[str, Any]) -> dict[str, Any]:
    from trishul_api.modules.hr.performance.kpa import list_kpas

    return list_kpas(self, actor, filters)


def kpa_detail(self: Any, actor: CurrentUser, kpa_id: int) -> dict[str, Any]:
    from trishul_api.modules.hr.performance.kpa import get_kpa

    return get_kpa(self, actor, kpa_id)


def save_kpa(self: Any, actor: CurrentUser, body: dict[str, Any]) -> dict[str, Any]:
    from trishul_api.modules.hr.performance.kpa import save_kpa as persist_kpa

    return persist_kpa(self, actor, body)


def set_kpa_status(self: Any, actor: CurrentUser, kpa_id: int, active: bool) -> dict[str, Any]:
    from trishul_api.modules.hr.performance.kpa import set_kpa_status as persist_status

    return persist_status(self, actor, kpa_id, active)


def kpi_hierarchy(self: Any, actor: CurrentUser) -> dict[str, Any]:
    from trishul_api.modules.hr.performance.kpa import hierarchy_rows

    return hierarchy_rows(self, actor)


def goal_templates(self: Any, actor: CurrentUser, filters: dict[str, Any]) -> dict[str, Any]:
    from trishul_api.modules.hr.performance.goal_template import list_templates

    return list_templates(self, actor, filters)


def goal_template_detail(self: Any, actor: CurrentUser, template_id: int) -> dict[str, Any]:
    from trishul_api.modules.hr.performance.goal_template import get_template

    return get_template(self, actor, template_id)


def save_goal_template(self: Any, actor: CurrentUser, body: dict[str, Any]) -> dict[str, Any]:
    from trishul_api.modules.hr.performance.goal_template import save_template

    return save_template(self, actor, body)


def set_goal_template_status(self: Any, actor: CurrentUser, template_id: int, status: str) -> dict[str, Any]:
    from trishul_api.modules.hr.performance.goal_template import set_template_status

    return set_template_status(self, actor, template_id, status)


def duplicate_goal_template(self: Any, actor: CurrentUser, template_id: int) -> dict[str, Any]:
    from trishul_api.modules.hr.performance.goal_template import duplicate_template

    return duplicate_template(self, actor, template_id)


def delete_goal_template(self: Any, actor: CurrentUser, template_id: int) -> dict[str, Any]:
    from trishul_api.modules.hr.performance.goal_template import delete_template

    return delete_template(self, actor, template_id)


def goal_template_allocation(self: Any, actor: CurrentUser, department_id: int | None, designation_id: int | None) -> dict[str, Any]:
    from trishul_api.modules.hr.performance.goal_template import allocation_for
    from trishul_api.modules.hr.performance.kra import _need_view

    _need_view(actor)
    return allocation_for(self, department_id, designation_id)


def applicable_goal_template(self: Any, actor: CurrentUser, member_id: int) -> dict[str, Any]:
    from trishul_api.modules.hr.performance.goal_template import applicable_template

    return applicable_template(self, actor, member_id)


def apply_goal_template(self: Any, actor: CurrentUser, member_id: int, body: dict[str, Any]) -> dict[str, Any]:
    from trishul_api.modules.hr.performance.goal_template import apply_template

    return apply_template(self, actor, member_id, body)


def assign_goal_template(self: Any, actor: CurrentUser, template_id: int, body: dict[str, Any]) -> dict[str, Any]:
    from trishul_api.modules.hr.performance.goal_template import assign_template

    return assign_template(self, actor, template_id, body)


_recovered_kpi_board = PerformanceService.kpi_board


def kpi_board(self: Any, actor: CurrentUser, filters: dict[str, Any]) -> dict[str, Any]:
    from trishul_api.modules.hr.performance.kpa import enrich_kpi_board

    return enrich_kpi_board(self, _recovered_kpi_board(self, actor, filters))


def masters(self: Any, actor: CurrentUser, filters: dict[str, Any]) -> dict[str, Any]:
    employee_id = filters.get("employeeId")
    return applicable_masters(
        self,
        actor,
        employee_id=int(employee_id) if employee_id else None,
        member_id=int(filters["memberId"]) if filters.get("memberId") else None,
        department_id=int(filters["departmentId"]) if filters.get("departmentId") else None,
        designation_id=int(filters["designationId"]) if filters.get("designationId") else None,
        appraisal_type=str(filters.get("appraisalType") or "") or None,
        cycle_id=int(filters["cycleId"]) if filters.get("cycleId") else None,
    )


PerformanceService.detail = detail
PerformanceService._score = score
PerformanceService.save_manager = save_manager
PerformanceService.save_hod = save_hod
PerformanceService.save_kpi_achievements = save_kpi_achievements
PerformanceService.download_review_evidence = download_review_evidence
PerformanceService.calibrate = calibrate
PerformanceService.approve = approve
PerformanceService.approval_tracker = approval_tracker
PerformanceService.save_assigned_goal = save_assigned_goal
PerformanceService.publish_cycle = publish_cycle
PerformanceService.eligibility = eligibility
PerformanceService.settings = settings
PerformanceService.save_settings = save_settings
PerformanceService.employee_masters = employee_masters
PerformanceService.masters = masters
PerformanceService.kras = kras
PerformanceService.kra_detail = kra_detail
PerformanceService.save_kra = save_kra
PerformanceService.set_kra_status = set_kra_status
PerformanceService.assigned_kras = assigned_kras
PerformanceService.kpas = kpas
PerformanceService.kpa_detail = kpa_detail
PerformanceService.save_kpa = save_kpa
PerformanceService.set_kpa_status = set_kpa_status
PerformanceService.kpi_hierarchy = kpi_hierarchy
PerformanceService.kpi_board = kpi_board
PerformanceService.goal_templates = goal_templates
PerformanceService.goal_template_detail = goal_template_detail
PerformanceService.save_goal_template = save_goal_template
PerformanceService.set_goal_template_status = set_goal_template_status
PerformanceService.duplicate_goal_template = duplicate_goal_template
PerformanceService.delete_goal_template = delete_goal_template
PerformanceService.goal_template_allocation = goal_template_allocation
PerformanceService.applicable_goal_template = applicable_goal_template
PerformanceService.apply_goal_template = apply_goal_template
PerformanceService.assign_goal_template = assign_goal_template

_DEFAULT_APPRAISAL_TYPES = (
    {"name": "Annual"},
    {"name": "Half-Yearly"},
    {"name": "Quarterly"},
)
_recovered_cycle_values = PerformanceService._cycle_values
_recovered_dashboard = PerformanceService.dashboard


def _cycle_values(
    self: Any,
    body: dict[str, Any],
    require_deadlines: bool = True,
    require_selection: bool = True,
) -> dict[str, Any]:
    types = self._rows(
        "SELECT name FROM hr.performance_rating_config WHERE kind=N'type' AND is_active=1"
    )
    if types:
        return _recovered_cycle_values(self, body, require_deadlines, require_selection)
    original_rows = self._rows

    def rows(sql: Any, params: Any = None) -> Any:
        text = str(sql)
        if "kind=N'type'" in text and "performance_rating_config" in text:
            return [dict(item) for item in _DEFAULT_APPRAISAL_TYPES]
        if params is None:
            return original_rows(sql)
        return original_rows(sql, params)

    self._rows = rows
    try:
        return _recovered_cycle_values(self, body, require_deadlines, require_selection)
    finally:
        self._rows = original_rows


def _default_annual_deadlines(start_year: int) -> dict[str, str]:
    return {
        "GOAL": f"{start_year}-04-30",
        "CONFIRM": f"{start_year}-05-15",
        "SELF": f"{start_year + 1}-02-15",
        "MANAGER": f"{start_year + 1}-02-28",
        "HOD": f"{start_year + 1}-03-07",
        "CALIBRATION": f"{start_year + 1}-03-15",
        "APPROVAL": f"{start_year + 1}-03-22",
        "LETTER": f"{start_year + 1}-03-31",
        "DEVELOPMENT": f"{start_year + 1}-03-31",
        "CLOSED": f"{start_year + 1}-03-31",
    }


def ensure_default_annual_cycles(self: Any, actor: CurrentUser) -> None:
    from trishul_api.modules.hr.performance.quarters import financial_years, parse_start_year, year_label

    if not actor.can("hr.performance.manage"):
        return
    existing = {
        str(row.get("financialYear") or "")
        for row in self._rows(
            """
            SELECT financial_year
            FROM hr.performance_cycle
            WHERE cycle_type = N'Annual'
            """
        )
    }
    for year in financial_years(self):
        label = year_label(parse_start_year(year))
        if label in existing or year in existing:
            continue
        start_year = parse_start_year(label)
        self.save_cycle(
            actor,
            {
                "name": f"Annual Performance Appraisal {start_year}–{str(start_year + 1)[-2:]}",
                "cycleType": "Annual",
                "financialYear": label,
                "periodStart": f"{start_year}-04-01",
                "periodEnd": f"{start_year + 1}-03-31",
                "selectionMode": "All",
                "employmentStatus": "Active",
                "excludeProbation": True,
                "departmentIds": [],
                "designationIds": [],
                "employeeIds": [],
                "deadlines": _default_annual_deadlines(start_year),
            },
        )
        existing.add(label)


def dashboard(self: Any, actor: CurrentUser, filters: dict[str, Any]) -> dict[str, Any]:
    from trishul_api.modules.hr.performance.quarters import financial_years, quarters_for_years

    ensure_default_annual_cycles(self, actor)
    payload = _recovered_dashboard(self, actor, filters)
    years = financial_years(self)
    payload["financialYears"] = years
    payload["quarters"] = quarters_for_years(years)
    return payload


def quarters(self: Any, actor: CurrentUser, financial_year: str | None = None) -> dict[str, Any]:
    from trishul_api.modules.hr.performance.quarters import financial_years, quarters_for_year, quarters_for_years

    self._need_any(actor)
    years = financial_years(self)
    if financial_year:
        return {"financialYear": financial_year, "items": quarters_for_year(financial_year), "financialYears": years}
    return {"items": quarters_for_years(years), "financialYears": years}


PerformanceService._cycle_values = _cycle_values
PerformanceService.dashboard = dashboard
PerformanceService.quarters = quarters


# Keep imported names visible for type checkers and the router.
_ = (NotFound, Forbidden, ApiError)
