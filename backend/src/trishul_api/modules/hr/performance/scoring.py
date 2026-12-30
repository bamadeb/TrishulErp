"""Appraisal score from configured weights. Payroll and attendance calculations are not changed."""

from __future__ import annotations

import math
from decimal import Decimal
from typing import Any

STAGES = ("GOAL", "CONFIRM", "SELF", "MANAGER", "HOD", "CALIBRATION", "APPROVAL", "LETTER", "DEVELOPMENT", "CLOSED")
GOAL_STATUSES = ("Draft", "Pending Confirmation", "Confirmed", "Revision Requested")


def goal_assignment_status(stage: str, stored: str | None = None, last_decision: str | None = None) -> str:
    value = str(stored or "").strip()
    if value in GOAL_STATUSES:
        return value
    if stage == "CONFIRM":
        return "Pending Confirmation"
    if stage == "GOAL":
        return "Revision Requested" if last_decision == "Change Requested" else "Draft"
    return "Confirmed"


def previous_stage(stage: str) -> str | None:
    if stage not in STAGES:
        return None
    index = STAGES.index(stage)
    return None if index == 0 else STAGES[index - 1]


def next_stage(stage: str) -> str | None:
    if stage not in STAGES:
        return None
    index = STAGES.index(stage)
    return None if index == len(STAGES) - 1 else STAGES[index + 1]


def goal_mark(row: dict[str, Any]) -> float:
    actual = row.get("actualValue")
    target = row.get("targetValue")
    if actual is not None and target not in (None, 0, "0"):
        return max(1.0, min(5.0, float(actual) / float(target) * 5))
    rating = row.get("managerRating") if row.get("managerRating") is not None else row.get("selfRating")
    return float(rating or 0)


def goal_score(rows: list[dict[str, Any]]) -> float:
    if not rows:
        return 0.0
    weight = sum(float(row.get("weightage") or 0) for row in rows) or 1
    return round(sum(goal_mark(row) * float(row.get("weightage") or 0) for row in rows) / weight, 2)


def weighted_score(parts: dict[str, float], weights: dict[str, float]) -> float:
    total = sum(weights.values()) or 100
    return round(sum(float(parts.get(code) or 0) * float(weights.get(code) or 0) for code in weights) / total, 2)


def rating_choices(bands: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return the discrete scores allowed by the configured rating bands."""
    choices: list[dict[str, Any]] = []
    seen: set[int] = set()
    for band in bands:
        if band.get("isActive") in (False, 0):
            continue
        low = band.get("minScore")
        high = band.get("maxScore")
        if low is None or high is None:
            continue
        start = math.ceil(float(low))
        end = math.floor(float(high))
        for value in range(start, end + 1):
            if value in seen:
                continue
            seen.add(value)
            choices.append({
                "value": value,
                "name": str(band.get("name") or ""),
                "label": f"{value} · {band.get('name') or value}",
            })
    return sorted(choices, key=lambda row: int(row["value"]), reverse=True)


def manager_weighted_score(goals: list[dict[str, Any]]) -> float | None:
    """Score manager KPI ratings with stored KPI and goal weightages. Missing ratings stay unscored."""
    if not goals:
        return None
    weighted = 0.0
    weight_total = 0.0
    for goal in goals:
        goal_weight = float(goal.get("weightage") or 0)
        if goal_weight <= 0:
            return None
        kpis = list(goal.get("kpis") or [])
        if kpis:
            kpi_total = 0.0
            kpi_weight = 0.0
            for kpi in kpis:
                rating = kpi.get("managerRating")
                weight = float(kpi.get("weightage") or 0)
                if rating in (None, "") or weight <= 0:
                    return None
                kpi_total += float(rating) * weight
                kpi_weight += weight
            if kpi_weight <= 0:
                return None
            goal_score_value = kpi_total / kpi_weight
        else:
            rating = goal.get("managerRating")
            if rating in (None, ""):
                return None
            goal_score_value = float(rating)
        weighted += goal_score_value * goal_weight
        weight_total += goal_weight
    if weight_total <= 0:
        return None
    return round(weighted / weight_total, 2)


def rating_name(score: float, bands: list[dict[str, Any]]) -> str:
    for band in bands:
        low = band.get("minScore")
        high = band.get("maxScore")
        if low is None or high is None:
            continue
        if float(low) <= score <= float(high):
            return str(band["name"])
    return "Unrated"


def as_float(value: Any, default: float = 0) -> float:
    if value in (None, ""):
        return default
    if isinstance(value, Decimal):
        return float(value)
    return float(value)


PERSPECTIVE_KEYS = {
    "Financial Perspective": "financialScore",
    "Customer Perspective": "customerScore",
    "Internal Business Process Perspective": "internalScore",
    "Learning & Growth Perspective": "learningScore",
}


def achievement_percent(actual: Any, target: Any, direction: Any = None) -> float | None:
    if actual in (None, "") or target in (None, ""):
        return None
    try:
        target_value = float(target)
        actual_value = float(actual)
    except (TypeError, ValueError):
        return None
    lower = str(direction or "").strip().lower() in {"lower is better", "lower"}
    if lower:
        if actual_value == 0:
            return 100.0 if target_value >= 0 else None
        if target_value == 0:
            return 0.0
        return round(target_value * 100.0 / actual_value, 2)
    if target_value == 0:
        return None
    return round(actual_value * 100.0 / target_value, 2)


def active_perspectives(
    perspectives: list[dict[str, Any]],
    department_id: Any = None,
) -> list[dict[str, Any]]:
    rows = []
    for perspective in perspectives:
        status = str(perspective.get("status") or "Active")
        if status != "Active" or perspective.get("isActive") in (False, 0):
            continue
        applicable = perspective.get("departmentId")
        if applicable not in (None, "", 0) and department_id not in (None, "") and int(applicable) != int(department_id):
            continue
        rows.append(perspective)
    return rows


def scorecard_result(
    goals: list[dict[str, Any]],
    kpis: list[dict[str, Any]],
    perspectives: list[dict[str, Any]],
    bands: list[dict[str, Any]],
    department_id: Any = None,
) -> dict[str, Any]:
    parts: dict[str, float] = {}
    weights: dict[str, float] = {}
    perspective_rows = []
    for perspective in active_perspectives(perspectives, department_id):
        name = str(perspective.get("name") or "")
        code = str(perspective.get("code") or perspective.get("perspectiveCode") or name)
        own = [row for row in goals if str(row.get("perspective") or "") == name]
        score = goal_score(own) if own else 0.0
        parts[code] = score
        weights[code] = as_float(perspective.get("weight"))
        achievements = [achievement_percent(row.get("actualValue"), row.get("targetValue")) for row in own]
        known = [value for value in achievements if value is not None]
        perspective_rows.append({
            "code": code,
            "name": name,
            "weight": weights[code],
            "score": score,
            "achievement": round(sum(known) / len(known), 2) if known else None,
            "objectives": len(own),
        })
    overall = weighted_score(parts, weights) if any(parts.values()) else 0.0
    objective_values = [achievement_percent(row.get("actualValue"), row.get("targetValue")) for row in goals]
    objective_known = [value for value in objective_values if value is not None]
    kpi_values = []
    for row in kpis:
        stored = row.get("achievementPercent")
        if stored not in (None, ""):
            kpi_values.append(float(stored))
            continue
        target = row.get("targetText") or row.get("targetValue")
        computed = achievement_percent(row.get("actualValue"), target, row.get("direction"))
        if computed is not None:
            kpi_values.append(computed)
    started = any(row.get("actualValue") not in (None, "") for row in goals) or any(row.get("actualValue") not in (None, "") for row in kpis)
    complete = bool(goals) and all(row.get("actualValue") not in (None, "") for row in goals)
    return {
        "financialScore": next((row["score"] for row in perspective_rows if row["name"] == "Financial Perspective"), 0.0),
        "customerScore": next((row["score"] for row in perspective_rows if row["name"] == "Customer Perspective"), 0.0),
        "internalScore": next((row["score"] for row in perspective_rows if row["name"] == "Internal Business Process Perspective"), 0.0),
        "learningScore": next((row["score"] for row in perspective_rows if row["name"] == "Learning & Growth Perspective"), 0.0),
        "overallScore": overall,
        "kpiAchievement": round(sum(kpi_values) / len(kpi_values), 2) if kpi_values else None,
        "objectiveAchievement": round(sum(objective_known) / len(objective_known), 2) if objective_known else None,
        "rating": rating_name(overall, bands) if overall else "Unrated",
        "status": "Complete" if complete else "In Progress" if started else "Not Started",
        "perspectives": perspective_rows,
    }
