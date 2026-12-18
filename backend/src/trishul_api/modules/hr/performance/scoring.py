"""Appraisal score from configured weights. Payroll and attendance calculations are not changed."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

STAGES = ("GOAL", "CONFIRM", "SELF", "MANAGER", "HOD", "CALIBRATION", "APPROVAL", "LETTER", "DEVELOPMENT", "CLOSED")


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
