"""Active parent-child rules for KRA, KPA, and KPI selection."""

from __future__ import annotations

from typing import Any

from trishul_api.common.errors import ApiError


def flag_active(value: Any) -> bool:
    return value is not False and value != 0


def parent_active(value: Any) -> bool:
    return value is True or value == 1


def kra_visible(kra_active: Any) -> bool:
    return parent_active(kra_active) or (kra_active is None)


def kpa_visible(kra_active: Any, kpa_active: Any) -> bool:
    return parent_active(kra_active) and flag_active(kpa_active)


def kpi_visible(kra_active: Any, kpa_active: Any, kpi_active: Any) -> bool:
    return parent_active(kra_active) and parent_active(kpa_active) and flag_active(kpi_active)


def kpi_visible_without_kpa(kra_active: Any, kpi_active: Any) -> bool:
    return parent_active(kra_active) and flag_active(kpi_active)


def require_active_kra(service: Any, kra_id: int) -> dict[str, Any]:
    row = service._one(
        "SELECT id, name, department_id, is_active FROM hr.performance_kra WHERE id=:id",
        {"id": kra_id},
    )
    if not row or not parent_active(row.get("isActive")):
        raise ApiError("Choose an active KRA.")
    return row


def require_active_kpa(service: Any, kpa_id: int) -> dict[str, Any]:
    row = service._one(
        """
        SELECT p.id, p.name, p.kra_id, p.department_id, p.is_active,
               kra.is_active AS kra_is_active, kra.name AS kra_name
        FROM hr.performance_kpa p
        JOIN hr.performance_kra kra ON kra.id = p.kra_id
        WHERE p.id=:id
        """,
        {"id": kpa_id},
    )
    if not row or not kpa_visible(row.get("kraIsActive"), row.get("isActive")):
        raise ApiError("Choose an active KPA under an active KRA.")
    return row


def require_active_kpi(service: Any, kpi_id: int) -> dict[str, Any]:
    row = service._one(
        """
        SELECT c.id, c.name, c.description, c.kpa_id, c.kra_id, c.is_active, c.weight,
               c.measure_type, c.direction, c.tracking_mechanism, c.default_target,
               p.is_active AS kpa_is_active, kra.is_active AS kra_is_active
        FROM hr.performance_rating_config c
        LEFT JOIN hr.performance_kpa p ON p.id = c.kpa_id
        LEFT JOIN hr.performance_kra kra ON kra.id = ISNULL(c.kra_id, p.kra_id)
        WHERE c.id=:id AND c.kind=N'kpi'
        """,
        {"id": kpi_id},
    )
    if not row or not kpi_visible(row.get("kraIsActive"), row.get("kpaIsActive"), row.get("isActive")):
        raise ApiError("Choose an active KPI under an active KRA and KPA.")
    return row
