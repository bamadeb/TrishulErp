"""KPA Master. Each KPA belongs to one existing KRA. KPIs stay in the library."""

from __future__ import annotations

from datetime import date
from typing import Any

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import ApiError, Forbidden, NotFound
from trishul_api.modules.hr.performance.kra import (
    _as_date,
    _need_configure,
    _need_view,
    _user_id,
    _weight,
    department_allows_null,
    department_applies,
    kpi_weight_total,
    require_schema as require_kra_schema,
)
from trishul_api.modules.hr.performance.masters import (
    _department_id,
    _ensure_department,
    _ensure_designations,
    _ids,
)


def schema_ready(service: Any) -> bool:
    row = service._one(
        """
        SELECT OBJECT_ID(N'hr.performance_kpa', N'U') AS table_id,
               COL_LENGTH(N'hr.performance_rating_config', N'kpa_id') AS kpa_id,
               COL_LENGTH(N'hr.performance_kpa', N'weight') AS weight
        """
    )
    return bool(row and row.get("tableId") and row.get("kpaId") and row.get("weight"))


def require_schema(service: Any) -> None:
    require_kra_schema(service)
    if not schema_ready(service):
        table = service._one("SELECT OBJECT_ID(N'hr.performance_kpa', N'U') AS table_id")
        if table and table.get("tableId"):
            raise ApiError("Apply the KPA weightage database script before using KPA Master.")
        raise ApiError("Apply the KPA database script before using KPA Master.")


def _next_code(service: Any) -> str:
    row = service._one(
        """
        SELECT ISNULL(MAX(TRY_CONVERT(INT, SUBSTRING(code, 5, 10))), 0) AS last_number
        FROM hr.performance_kpa
        WHERE code LIKE N'KPA-%'
        """
    )
    return f"KPA-{int(row.get('lastNumber') or 0) + 1:04d}"


def _designation_map(service: Any) -> dict[int, list[dict[str, Any]]]:
    rows = service._rows(
        """
        SELECT map.kpa_id, map.designation_id, designation.name AS designation_name
        FROM hr.performance_kpa_designation map
        JOIN hr.designation designation ON designation.id = map.designation_id
        ORDER BY designation.name
        """
    )
    grouped: dict[int, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(int(row["kpaId"]), []).append(row)
    return grouped


def _save_designations(service: Any, kpa_id: int, designation_ids: list[int]) -> None:
    service._exec("DELETE FROM hr.performance_kpa_designation WHERE kpa_id=:id", {"id": kpa_id})
    for designation_id in designation_ids:
        service._exec(
            """
            INSERT INTO hr.performance_kpa_designation (kpa_id, designation_id)
            VALUES (:kpa_id, :designation_id)
            """,
            {"kpa_id": kpa_id, "designation_id": designation_id},
        )


def kpi_rows(service: Any, kpa_id: int | None = None) -> list[dict[str, Any]]:
    sql = """
        SELECT c.id, c.code, c.name, c.description, c.kra_id, c.kpa_id, c.category_id, c.department_id,
               c.weight, c.default_target, c.measure_type, c.measure_unit, c.direction,
               c.frequency, c.formula, c.data_source, c.tracking_mechanism, c.is_active
        FROM hr.performance_rating_config c
        WHERE c.kind=N'kpi'
    """
    params: dict[str, Any] = {}
    if kpa_id:
        sql += " AND c.kpa_id=:kpa_id"
        params["kpa_id"] = kpa_id
    sql += " ORDER BY c.name"
    return service._rows(sql, params)


def _decorate(service: Any, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    mapped = _designation_map(service)
    kpis = kpi_rows(service)
    by_kpa: dict[int, list[dict[str, Any]]] = {}
    for kpi in kpis:
        if kpi.get("kpaId"):
            by_kpa.setdefault(int(kpi["kpaId"]), []).append(kpi)
    for row in rows:
        links = mapped.get(int(row["id"]), [])
        row["designationIds"] = [int(item["designationId"]) for item in links]
        row["designationNames"] = [str(item["designationName"]) for item in links]
        row["designationLabel"] = ", ".join(row["designationNames"]) or "All designations"
        row["departmentName"] = row.get("departmentName") or "All departments"
        mapped_kpis = by_kpa.get(int(row["id"]), [])
        row["kpis"] = mapped_kpis
        row["kpiCount"] = len(mapped_kpis)
        row["kpiWeightTotal"] = kpi_weight_total(mapped_kpis)
        row["weight"] = float(row["weight"]) if row.get("weight") is not None else 0
        row["status"] = "Active" if row.get("isActive") is not False else "Inactive"
    return rows


def list_kpas(service: Any, actor: CurrentUser, filters: dict[str, Any] | None = None) -> dict[str, Any]:
    _need_view(actor)
    require_schema(service)
    filters = filters or {}
    rows = service._rows(
        """
        SELECT p.*, kra.code AS kra_code, kra.name AS kra_name, department.name AS department_name,
               kra.perspective_code, kra.perspective_name, kra.is_active AS kra_is_active
        FROM hr.performance_kpa p
        JOIN hr.performance_kra kra ON kra.id = p.kra_id
        LEFT JOIN hr.department department ON department.id = p.department_id
        ORDER BY kra.name, p.name
        """
    )
    items = _decorate(service, rows)
    search = str(filters.get("search") or "").strip().lower()
    department_id = _department_id(filters.get("departmentId"))
    designation_id = _department_id(filters.get("designationId"))
    kra_id = _department_id(filters.get("kraId"))
    status = str(filters.get("status") or "").strip().lower()
    from trishul_api.modules.hr.performance.hierarchy import flag_active, kpa_visible, parent_active

    filtered = []
    for item in items:
        if department_id and not department_applies(item.get("departmentId"), department_id):
            continue
        if kra_id and int(item.get("kraId") or 0) != kra_id:
            continue
        mapped = [int(value) for value in (item.get("designationIds") or [])]
        if designation_id and mapped and designation_id not in mapped:
            continue
        if not parent_active(item.get("kraIsActive")):
            continue
        if status == "active" and not kpa_visible(item.get("kraIsActive"), item.get("isActive")):
            continue
        if status == "inactive" and item.get("isActive") is not False:
            continue
        item["kpis"] = [
            kpi
            for kpi in (item.get("kpis") or [])
            if kpa_visible(item.get("kraIsActive"), item.get("isActive")) and flag_active(kpi.get("isActive"))
        ]
        haystack = f"{item.get('code')} {item.get('name')} {item.get('kraName')} {item.get('departmentName')} {item.get('designationLabel')}".lower()
        if search and search not in haystack:
            continue
        filtered.append(item)
    kras = service._rows(
        """
        SELECT id, code, name, department_id, is_active, perspective_code, perspective_name
        FROM hr.performance_kra
        WHERE is_active=1
        ORDER BY name
        """
    )
    return {"items": filtered, "kras": kras, "canConfigure": actor.can("hr.performance.configure")}


def get_kpa(service: Any, actor: CurrentUser, kpa_id: int) -> dict[str, Any]:
    _need_view(actor)
    require_schema(service)
    row = service._one(
        """
        SELECT p.*, kra.code AS kra_code, kra.name AS kra_name, department.name AS department_name,
               kra.perspective_code, kra.perspective_name
        FROM hr.performance_kpa p
        JOIN hr.performance_kra kra ON kra.id = p.kra_id
        LEFT JOIN hr.department department ON department.id = p.department_id
        WHERE p.id=:id
        """,
        {"id": kpa_id},
    )
    if not row:
        raise NotFound("The KPA was not found.")
    return _decorate(service, [row])[0]


def _referenced(service: Any, kpa_id: int) -> bool:
    kpi = service._one(
        "SELECT TOP 1 id FROM hr.performance_rating_config WHERE kind=N'kpi' AND kpa_id=:id",
        {"id": kpa_id},
    )
    if kpi:
        used = service._one(
            """
            SELECT TOP 1 g.id
            FROM hr.performance_goal_kpi g
            JOIN hr.performance_rating_config c ON c.id = g.library_kpi_id
            WHERE c.kpa_id=:id
            """,
            {"id": kpa_id},
        )
        return bool(used)
    return False


def save_kpa(service: Any, actor: CurrentUser, body: dict[str, Any]) -> dict[str, Any]:
    _need_configure(actor)
    require_schema(service)
    current_id = int(body["id"]) if body.get("id") else None
    if body.get("remove"):
        if not current_id:
            raise ApiError("Choose a KPA to remove.")
        if _referenced(service, current_id):
            raise ApiError("This KPA is used by an existing performance evaluation and cannot be deleted.")
        used = service._one(
            "SELECT TOP 1 id FROM hr.performance_rating_config WHERE kind=N'kpi' AND kpa_id=:id",
            {"id": current_id},
        )
        if used:
            raise ApiError("This KPA has mapped KPIs. Deactivate it, or move those KPIs first.")
        service._exec("DELETE FROM hr.performance_kpa_designation WHERE kpa_id=:id", {"id": current_id})
        service._exec("DELETE FROM hr.performance_kpa WHERE id=:id", {"id": current_id})
        service._db.commit()
        return list_kpas(service, actor)
    name = str(body.get("name") or "").strip()
    if not name:
        raise ApiError("KPA name is required.")
    kra_id = int(body["kraId"]) if body.get("kraId") else None
    if not kra_id:
        raise ApiError("Choose a parent KRA.")
    kra = service._one(
        "SELECT id, department_id, is_active FROM hr.performance_kra WHERE id=:id",
        {"id": kra_id},
    )
    if not kra:
        raise ApiError("Choose a valid KRA from KRA Master.")
    requested_department = _department_id(body.get("departmentId"))
    department_id = _ensure_department(service, requested_department, False)
    if not department_id and not department_allows_null(service, "hr.performance_kpa"):
        raise ApiError("Apply the KRA all-departments database script before saving a KPA for all departments.")
    if body.get("isActive") is not False and kra.get("isActive") is False:
        raise ApiError("Choose an active KRA for this KPA.")
    designation_ids = _ensure_designations(service, _ids(body.get("designationIds") or body.get("designationId")))
    if department_id:
        for designation_id in designation_ids:
            mapped = service._one("SELECT department_id FROM hr.designation WHERE id=:id", {"id": designation_id})
            if mapped and mapped.get("departmentId") and int(mapped["departmentId"]) != int(department_id):
                raise ApiError("This designation is not mapped to the selected department.")
    weight = _weight(body.get("weight"), "KPA weightage")
    active = body.get("isActive") is not False
    if active:
        used = service._one(
            """
            SELECT ISNULL(SUM(weight), 0) AS used
            FROM hr.performance_kpa
            WHERE kra_id=:kra_id AND is_active=1 AND id <> ISNULL(:id, 0)
            """,
            {"kra_id": kra_id, "id": current_id or 0},
        )
        total = round(float((used or {}).get("used") or 0) + weight, 2)
        if total > 100.01:
            remaining = max(0, round(100 - float((used or {}).get("used") or 0), 2))
            raise ApiError(f"KPA weightages under this KRA cannot exceed 100%. {remaining}% remains.")
    effective_from = _as_date(body.get("effectiveFrom"), "Effective From", True)
    effective_to = _as_date(body.get("effectiveTo"), "Effective To", False)
    if effective_to and effective_from and effective_to < effective_from:
        raise ApiError("Effective To cannot be earlier than Effective From.")
    duplicate = service._one(
        """
        SELECT id FROM hr.performance_kpa
        WHERE kra_id=:kra_id AND LOWER(name)=LOWER(:name) AND id <> ISNULL(:id, 0)
        """,
        {"kra_id": kra_id, "name": name, "id": current_id or 0},
    )
    if duplicate:
        raise ApiError("A KPA with this name already exists under the selected KRA.")
    payload = {
        "name": name,
        "description": str(body.get("description") or "").strip() or None,
        "kra_id": kra_id,
        "department_id": department_id,
        "weight": weight,
        "effective_from": effective_from,
        "effective_to": effective_to,
        "is_active": 1 if active else 0,
        "user_id": _user_id(actor),
    }
    if current_id:
        existing = service._one("SELECT id FROM hr.performance_kpa WHERE id=:id", {"id": current_id})
        if not existing:
            raise NotFound("The KPA was not found.")
        service._exec(
            """
            UPDATE hr.performance_kpa
            SET name=:name, description=:description, kra_id=:kra_id, department_id=:department_id,
                weight=:weight, effective_from=:effective_from, effective_to=:effective_to, is_active=:is_active,
                updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
            WHERE id=:id
            """,
            {**payload, "id": current_id},
        )
        kpa_id = current_id
    else:
        kpa_id = int(
            service._insert(
                """
                INSERT INTO hr.performance_kpa
                    (code, name, description, kra_id, department_id, weight, effective_from, effective_to,
                     is_active, created_at, created_by_user_id)
                OUTPUT INSERTED.id
                VALUES
                    (:code, :name, :description, :kra_id, :department_id, :weight, :effective_from, :effective_to,
                     :is_active, SYSUTCDATETIME(), :user_id)
                """,
                {**payload, "code": _next_code(service)},
            )
        )
    _save_designations(service, kpa_id, designation_ids)
    service._db.commit()
    return get_kpa(service, actor, kpa_id)


def set_kpa_status(service: Any, actor: CurrentUser, kpa_id: int, active: bool) -> dict[str, Any]:
    _need_configure(actor)
    require_schema(service)
    row = get_kpa(service, actor, kpa_id)
    if active:
        kra = service._one("SELECT is_active FROM hr.performance_kra WHERE id=:id", {"id": row["kraId"]})
        if not kra or kra.get("isActive") is False:
            raise ApiError("Activate the parent KRA before activating this KPA.")
        weight = _weight(row.get("weight"), "KPA weightage")
        used = service._one(
            """
            SELECT ISNULL(SUM(weight), 0) AS used
            FROM hr.performance_kpa
            WHERE kra_id=:kra_id AND is_active=1 AND id <> :id
            """,
            {"kra_id": row["kraId"], "id": kpa_id},
        )
        kpa_total = round(float((used or {}).get("used") or 0) + weight, 2)
        if kpa_total > 100.01:
            remaining = max(0, round(100 - float((used or {}).get("used") or 0), 2))
            raise ApiError(f"KPA weightages under this KRA cannot exceed 100%. {remaining}% remains.")
        total = float(row.get("kpiWeightTotal") or 0)
        if row.get("kpiCount") and abs(total - 100) > 0.01:
            raise ApiError(f"KPI weightages under this KPA total {total}%. They must total 100% before the KPA is activated.")
    service._exec(
        """
        UPDATE hr.performance_kpa
        SET is_active=:is_active, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
        WHERE id=:id
        """,
        {"id": kpa_id, "is_active": 1 if active else 0, "user_id": _user_id(actor)},
    )
    service._db.commit()
    return get_kpa(service, actor, kpa_id)


EXCEL_COLUMNS = ["KRA", "KPA", "KPI", "Weightage Break Up", "Tracking Mechanism", "Score", "Remarks"]


def hierarchy_rows(service: Any, actor: CurrentUser) -> dict[str, Any]:
    """Client Excel layout. Library rows keep score and remarks blank until an evaluation stores them."""
    _need_view(actor)
    require_kra_schema(service)
    if schema_ready(service):
        rows = service._rows(
            """
            SELECT kra.code AS kra_code, kra.name AS kra_name,
                   kpa.code AS kpa_code, kpa.name AS kpa_name,
                   kpi.id AS kpi_id, kpi.code AS kpi_code, kpi.name AS kpi_name,
                   kpi.weight, kpi.tracking_mechanism, kpi.default_target, kpi.is_active,
                   kra.is_active AS kra_is_active, kpa.is_active AS kpa_is_active
            FROM hr.performance_rating_config kpi
            LEFT JOIN hr.performance_kpa kpa ON kpa.id = kpi.kpa_id
            LEFT JOIN hr.performance_kra kra ON kra.id = ISNULL(kpi.kra_id, kpa.kra_id)
            WHERE kpi.kind=N'kpi'
            ORDER BY kra.name, kpa.name, kpi.name
            """
        )
    else:
        rows = service._rows(
            """
            SELECT kra.code AS kra_code, kra.name AS kra_name,
                   kpi.id AS kpi_id, kpi.code AS kpi_code, kpi.name AS kpi_name,
                   kpi.weight, kpi.default_target, kpi.is_active
            FROM hr.performance_rating_config kpi
            LEFT JOIN hr.performance_kra kra ON kra.id = kpi.kra_id
            WHERE kpi.kind=N'kpi'
            ORDER BY kra.name, kpi.name
            """
        )
    from trishul_api.modules.hr.performance.hierarchy import kpi_visible

    items = []
    for row in rows:
        if schema_ready(service) and not kpi_visible(row.get("kraIsActive"), row.get("kpaIsActive"), row.get("isActive")):
            continue
        items.append(
            {
                "kra": row.get("kraName") or "",
                "kpa": row.get("kpaName") or "",
                "kpi": row.get("kpiName") or "",
                "kpiCode": row.get("kpiCode"),
                "weightageBreakUp": row.get("weight"),
                "trackingMechanism": row.get("trackingMechanism") or "",
                "score": None,
                "remarks": "",
                "targetValue": row.get("defaultTarget"),
                "isActive": row.get("isActive"),
            }
        )
    return {"items": items, "columns": EXCEL_COLUMNS}


def enrich_kpi_board(service: Any, data: dict[str, Any]) -> dict[str, Any]:
    """Attach stored KRA/KPA mapping and evaluation score/remarks to employee KPI rows."""
    items = list(data.get("items") or [])
    if not items:
        data["columns"] = EXCEL_COLUMNS
        return data
    ids = [int(item["id"]) for item in items if item.get("id")]
    if not ids:
        data["columns"] = EXCEL_COLUMNS
        return data
    placeholders = ", ".join(f":id{index}" for index in range(len(ids)))
    params = {f"id{index}": value for index, value in enumerate(ids)}
    extra = ""
    joins = ""
    if schema_ready(service):
        extra = ", c.kpa_id, c.tracking_mechanism, kpa.name AS kpa_name, kpa.code AS kpa_code, kra.name AS kra_name, kra.code AS kra_code, c.weight AS library_weight"
        joins = """
            LEFT JOIN hr.performance_kpa kpa ON kpa.id = c.kpa_id
            LEFT JOIN hr.performance_kra kra ON kra.id = ISNULL(c.kra_id, kpa.kra_id)
        """
    elif require_kra_ready(service):
        extra = ", kra.name AS kra_name, kra.code AS kra_code, c.weight AS library_weight"
        joins = "LEFT JOIN hr.performance_kra kra ON kra.id = c.kra_id"
    mapped = {
        int(row["id"]): row
        for row in service._rows(
            f"""
            SELECT g.id, g.library_kpi_id, g.achievement_percent, g.manager_comment, g.self_comment
                   {extra}
            FROM hr.performance_goal_kpi g
            LEFT JOIN hr.performance_rating_config c ON c.id = g.library_kpi_id
            {joins}
            WHERE g.id IN ({placeholders})
            """,
            params,
        )
    }
    for item in items:
        stored = mapped.get(int(item["id"])) if item.get("id") else None
        item["kra"] = (stored or {}).get("kraName") or ""
        item["kpa"] = (stored or {}).get("kpaName") or ""
        item["weightageBreakUp"] = item.get("weightage") if item.get("weightage") is not None else (stored or {}).get("libraryWeight")
        item["trackingMechanism"] = (stored or {}).get("trackingMechanism") or ""
        score = item.get("achievementPercent")
        if score is None and stored:
            score = stored.get("achievementPercent")
        item["score"] = score
        remarks = item.get("managerComment") or item.get("selfComment") or ""
        if not remarks and stored:
            remarks = stored.get("managerComment") or stored.get("selfComment") or ""
        item["remarks"] = remarks
    data["items"] = items
    data["columns"] = EXCEL_COLUMNS
    return data


def require_kra_ready(service: Any) -> bool:
    from trishul_api.modules.hr.performance.kra import schema_ready as kra_schema_ready

    return kra_schema_ready(service)
