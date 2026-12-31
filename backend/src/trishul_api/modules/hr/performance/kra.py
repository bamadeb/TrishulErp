"""KRA Master. KPIs stay in the existing library. Scorecard perspectives stay separate."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import ApiError, Forbidden, NotFound
from trishul_api.modules.hr.performance.masters import (
    _department_id,
    _ensure_department,
    _ensure_designations,
    _ids,
    employee_scope,
)

DIRECTIONS = ("Higher is Better", "Lower is Better", "Exact Target")
FREQUENCIES = ("Monthly", "Quarterly")
DATA_SOURCES = ("Manual", "System")
MEASURE_TYPES = ("Percentage", "Rating", "Hours", "Number", "Count", "Amount")


def schema_ready(service: Any) -> bool:
    row = service._one("SELECT OBJECT_ID(N'hr.performance_kra', N'U') AS table_id, COL_LENGTH(N'hr.performance_rating_config', N'kra_id') AS kra_id")
    return bool(row and row.get("tableId") and row.get("kraId"))


def require_schema(service: Any) -> None:
    if not schema_ready(service):
        raise ApiError("Apply the KRA database script before using KRA Master.")


def _user_id(actor: CurrentUser) -> int:
    return int(getattr(actor, "id", 0) or getattr(actor, "user_id", 0) or 0)


def _need_view(actor: CurrentUser) -> None:
    if not (
        actor.can("hr.performance.configure")
        or actor.can("hr.performance.manage")
        or actor.can("hr.performance.view")
        or actor.can("hr.performance.review")
        or actor.can("hr.performance.self")
    ):
        raise Forbidden("You cannot view KRA Master.")


def _need_configure(actor: CurrentUser) -> None:
    if not actor.can("hr.performance.configure"):
        raise Forbidden("Only HR can change KRA Master.")


def _as_date(value: Any, label: str, required: bool) -> date | None:
    if value in (None, ""):
        if required:
            raise ApiError(f"{label} is required.")
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()[:10]
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise ApiError(f"{label} must be a valid date.") from exc


def _optional_kra_weight(service: Any, current_id: int | None, value: Any) -> float:
    omitted = value in (None, "")
    if not omitted:
        try:
            omitted = float(value) == 0
        except (TypeError, ValueError):
            omitted = False
    if omitted:
        if current_id:
            existing = service._one("SELECT weight FROM hr.performance_kra WHERE id=:id", {"id": current_id})
            if existing and existing.get("weight") is not None:
                return round(float(existing["weight"]), 2)
        return 0.0
    return _weight(value, "KRA weightage")


def _weight(value: Any, label: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ApiError(f"{label} is required.") from exc
    if number <= 0 or number > 100:
        raise ApiError(f"{label} must be greater than 0 and at most 100.")
    return round(number, 2)


def _next_code(service: Any) -> str:
    row = service._one(
        """
        SELECT ISNULL(MAX(TRY_CONVERT(INT, SUBSTRING(code, 5, 10))), 0) AS last_number
        FROM hr.performance_kra
        WHERE code LIKE N'KRA-%'
        """
    )
    return f"KRA-{int(row.get('lastNumber') or 0) + 1:04d}"


def performance_allocation(service: Any) -> dict[str, Any]:
    row = service._one(
        """
        SELECT TOP 1 code, name, weight
        FROM hr.performance_rating_config
        WHERE kind=N'weight' AND code=N'GOAL' AND is_active=1
        """
    )
    weight = float(row["weight"]) if row and row.get("weight") is not None else 0
    return {
        "code": "GOAL",
        "name": str((row or {}).get("name") or "Goal Achievement"),
        "weight": weight,
    }


def _designation_map(service: Any) -> dict[int, list[dict[str, Any]]]:
    rows = service._rows(
        """
        SELECT map.kra_id, map.designation_id, designation.name AS designation_name
        FROM hr.performance_kra_designation map
        JOIN hr.designation designation ON designation.id = map.designation_id
        ORDER BY designation.name
        """
    )
    grouped: dict[int, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(int(row["kraId"]), []).append(row)
    return grouped


def _save_designations(service: Any, kra_id: int, designation_ids: list[int]) -> None:
    service._exec("DELETE FROM hr.performance_kra_designation WHERE kra_id=:id", {"id": kra_id})
    for designation_id in designation_ids:
        service._exec(
            """
            INSERT INTO hr.performance_kra_designation (kra_id, designation_id)
            VALUES (:kra_id, :designation_id)
            """,
            {"kra_id": kra_id, "designation_id": designation_id},
        )


def _kpi_rows(service: Any, kra_id: int | None = None) -> list[dict[str, Any]]:
    extra = ""
    from trishul_api.modules.hr.performance.kpa import schema_ready as kpa_schema_ready

    if kpa_schema_ready(service):
        extra = ", c.kpa_id, c.tracking_mechanism, kpa.name AS kpa_name, kpa.code AS kpa_code"
    sql = f"""
        SELECT c.id, c.code, c.name, c.description, c.kra_id, c.category_id, c.department_id,
               c.weight, c.default_target, c.measure_type, c.measure_unit, c.direction,
               c.frequency, c.formula, c.data_source, c.is_active,
               category.name AS category_name
               {extra}
        FROM hr.performance_rating_config c
        LEFT JOIN hr.performance_rating_config category ON category.id = c.category_id
        {"LEFT JOIN hr.performance_kpa kpa ON kpa.id = c.kpa_id" if extra else ""}
        WHERE c.kind=N'kpi'
    """
    params: dict[str, Any] = {}
    if kra_id:
        sql += " AND c.kra_id=:kra_id"
        params["kra_id"] = kra_id
    sql += " ORDER BY c.name"
    return service._rows(sql, params)


def kpi_weight_total(rows: list[dict[str, Any]], exclude_id: int | None = None) -> float:
    total = 0.0
    for row in rows:
        if exclude_id and int(row["id"]) == int(exclude_id):
            continue
        if row.get("isActive") is False:
            continue
        total += float(row.get("weight") or 0)
    return round(total, 2)


def _overlaps(left: list[int], right: list[int]) -> bool:
    if not left or not right:
        return True
    return bool(set(left) & set(right))


def department_applies(item_department: Any, selected_department: Any) -> bool:
    if not item_department or not selected_department:
        return True
    return int(item_department) == int(selected_department)


def department_allows_null(service: Any, table_name: str = "hr.performance_kra") -> bool:
    row = service._one(
        "SELECT COLUMNPROPERTY(OBJECT_ID(:table_name), N'department_id', 'AllowsNull') AS allows_null",
        {"table_name": table_name},
    )
    return bool(row and (row.get("allowsNull") is True or row.get("allowsNull") == 1))


def _active_kra_weights(
    service: Any,
    department_id: int,
    designation_ids: list[int],
    exclude_id: int | None = None,
) -> float:
    mapped = _designation_map(service)
    total = 0.0
    for row in service._rows(
        """
        SELECT id, weight, is_active
        FROM hr.performance_kra
        WHERE is_active=1 AND (department_id=:department_id OR department_id IS NULL)
        """,
        {"department_id": department_id},
    ):
        if exclude_id and int(row["id"]) == int(exclude_id):
            continue
        other_ids = [int(item["designationId"]) for item in mapped.get(int(row["id"]), [])]
        if _overlaps(designation_ids, other_ids):
            total += float(row.get("weight") or 0)
    return round(total, 2)


def validate_kra_weight(
    service: Any,
    department_id: int | None,
    designation_ids: list[int],
    weight: float,
    exclude_id: int | None,
    active: bool,
) -> None:
    if not active:
        return
    department_ids = [int(department_id)] if department_id else [
        int(row["id"]) for row in service._rows("SELECT id FROM hr.department WHERE is_active=1")
    ]
    for current_department in department_ids:
        used = _active_kra_weights(service, current_department, designation_ids, exclude_id)
        if used + weight > 100.01:
            remaining = max(0, round(100 - used, 2))
            allocation = performance_allocation(service)
            raise ApiError(
                f"KRA weightage for this department and designation cannot exceed 100% of the performance allocation. "
                f"{remaining}% remains. Configured Goal Achievement is {allocation['weight']}%."
            )


def validate_kpi_mapping(service: Any, item: dict[str, Any], current_id: int | None) -> dict[str, Any]:
    require_schema(service)
    from trishul_api.modules.hr.performance.kpa import schema_ready as kpa_schema_ready

    kpa_id = int(item["kpaId"]) if item.get("kpaId") else None
    kra_id = int(item["kraId"]) if item.get("kraId") else None
    if kpa_schema_ready(service):
        if not kpa_id:
            if current_id:
                existing = service._one(
                    "SELECT kra_id, kpa_id FROM hr.performance_rating_config WHERE id=:id AND kind=N'kpi'",
                    {"id": current_id},
                )
                if existing and not existing.get("kpaId"):
                    return {"kraId": existing.get("kraId"), "kpaId": None, "warning": None}
            raise ApiError("Choose a KPA for this KPI.")
        kpa = service._one(
            "SELECT id, kra_id, department_id, is_active FROM hr.performance_kpa WHERE id=:id",
            {"id": kpa_id},
        )
        if not kpa:
            raise ApiError("Choose a valid KPA.")
        if kra_id and int(kpa["kraId"]) != int(kra_id):
            raise ApiError("The KPA must belong to the selected KRA.")
        kra_id = int(kpa["kraId"])
        if item.get("isActive") is not False and kpa.get("isActive") is False:
            raise ApiError("Choose an active KPA for this KPI.")
    if not kra_id:
        if current_id:
            existing = service._one(
                "SELECT kra_id FROM hr.performance_rating_config WHERE id=:id AND kind=N'kpi'",
                {"id": current_id},
            )
            if existing and not existing.get("kraId"):
                return {"kraId": None, "warning": None}
        raise ApiError("Choose a KRA for this KPI.")
    kra = service._one(
        """
        SELECT id, name, department_id, is_active
        FROM hr.performance_kra
        WHERE id=:id
        """,
        {"id": kra_id},
    )
    if not kra:
        raise ApiError("Choose a KRA from KRA Master.")
    department_id = _department_id(item.get("departmentId"))
    if not department_applies(kra.get("departmentId"), department_id):
        raise ApiError("The KRA must belong to the same department as the KPI.")
    if item.get("isActive") is not False and kra.get("isActive") is False:
        raise ApiError("Choose an active KRA for this KPI.")
    direction = str(item.get("direction") or "").strip() or "Higher is Better"
    if direction not in DIRECTIONS:
        raise ApiError("Choose Higher is Better, Lower is Better, or Exact Target.")
    frequency = str(item.get("frequency") or "").strip() or "Monthly"
    if frequency not in FREQUENCIES:
        raise ApiError("Choose Monthly or Quarterly measurement frequency.")
    data_source = str(item.get("dataSource") or "").strip() or "Manual"
    if data_source not in DATA_SOURCES:
        raise ApiError("Choose Manual or System as the data source.")
    measure_type = str(item.get("measureType") or "").strip() or "Percentage"
    weight = item.get("weight")
    if item.get("isActive") is not False:
        weight = _weight(weight, "KPI weightage")
        mapped = _kpi_rows(service, kra_id)
        if kpa_id:
            mapped = [row for row in mapped if int(row.get("kpaId") or 0) == int(kpa_id)]
        duplicate = next(
            (
                row
                for row in mapped
                if str(row.get("name") or "").strip().lower() == str(item.get("name") or "").strip().lower()
                and int(row["id"]) != int(current_id or 0)
            ),
            None,
        )
        parent = "KPA" if kpa_id else "KRA"
        if duplicate:
            raise ApiError(f"A KPI with this name is already mapped to the selected {parent}.")
        total = kpi_weight_total(mapped, current_id) + float(weight)
        if total > 100.01:
            remaining = max(0, round(100 - kpi_weight_total(mapped, current_id), 2))
            raise ApiError(f"KPI weightages under this {parent} cannot exceed 100%. {remaining}% remains.")
        warning = None if abs(total - 100) <= 0.01 else f"KPI weightages under this {parent} currently total {round(total, 2)}%. They must total 100%."
    else:
        warning = None
        weight = float(weight) if weight not in (None, "") else None
    return {
        "kraId": kra_id,
        "kpaId": kpa_id,
        "direction": direction,
        "frequency": frequency,
        "dataSource": data_source,
        "measureType": measure_type,
        "measureUnit": str(item.get("measureUnit") or "").strip() or None,
        "formula": str(item.get("formula") or "").strip() or None,
        "trackingMechanism": str(item.get("trackingMechanism") or "").strip() or None,
        "weight": weight,
        "warning": warning,
    }


def _decorate(service: Any, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    mapped = _designation_map(service)
    kpis = _kpi_rows(service)
    by_kra: dict[int, list[dict[str, Any]]] = {}
    for kpi in kpis:
        if kpi.get("kraId"):
            by_kra.setdefault(int(kpi["kraId"]), []).append(kpi)
    allocation = performance_allocation(service)
    for row in rows:
        links = mapped.get(int(row["id"]), [])
        row["designationIds"] = [int(item["designationId"]) for item in links]
        row["designationNames"] = [str(item["designationName"]) for item in links]
        row["designationLabel"] = ", ".join(row["designationNames"]) or "All designations"
        row["departmentName"] = row.get("departmentName") or "All departments"
        mapped_kpis = by_kra.get(int(row["id"]), [])
        row["kpis"] = mapped_kpis
        row["kpiCount"] = len(mapped_kpis)
        row["kpiWeightTotal"] = kpi_weight_total(mapped_kpis)
        row["performanceAllocation"] = allocation["weight"]
        row["status"] = "Active" if row.get("isActive") is not False else "Inactive"
    return rows


def list_kras(service: Any, actor: CurrentUser, filters: dict[str, Any] | None = None) -> dict[str, Any]:
    _need_view(actor)
    require_schema(service)
    filters = filters or {}
    rows = service._rows(
        """
        SELECT k.*, department.name AS department_name
        FROM hr.performance_kra k
        LEFT JOIN hr.department department ON department.id = k.department_id
        ORDER BY department.name, k.name
        """
    )
    items = _decorate(service, rows)
    search = str(filters.get("search") or "").strip().lower()
    department_id = _department_id(filters.get("departmentId"))
    designation_id = _department_id(filters.get("designationId"))
    status = str(filters.get("status") or "").strip().lower()
    filtered = []
    for item in items:
        if department_id and not department_applies(item.get("departmentId"), department_id):
            continue
        mapped = [int(value) for value in (item.get("designationIds") or [])]
        if designation_id and mapped and designation_id not in mapped:
            continue
        if status == "active" and item.get("isActive") is False:
            continue
        if status == "inactive" and item.get("isActive") is not False:
            continue
        haystack = f"{item.get('code')} {item.get('name')} {item.get('departmentName')} {item.get('designationLabel')}".lower()
        if search and search not in haystack:
            continue
        filtered.append(item)
    return {
        "items": filtered,
        "performanceAllocation": performance_allocation(service),
        "perspectives": perspectives(service),
        "canConfigure": actor.can("hr.performance.configure"),
    }


def get_kra(service: Any, actor: CurrentUser, kra_id: int) -> dict[str, Any]:
    _need_view(actor)
    require_schema(service)
    row = service._one(
        """
        SELECT k.*, department.name AS department_name
        FROM hr.performance_kra k
        LEFT JOIN hr.department department ON department.id = k.department_id
        WHERE k.id=:id
        """,
        {"id": kra_id},
    )
    if not row:
        raise NotFound("The KRA was not found.")
    return _decorate(service, [row])[0]


def mapped_perspective(service: Any, kra_id: int | None) -> dict[str, Any]:
    if not kra_id:
        return {"perspectiveCode": None, "perspectiveName": None}
    kra = service._one(
        "SELECT perspective_code, perspective_name FROM hr.performance_kra WHERE id=:id",
        {"id": kra_id},
    ) or {}
    code = str(kra.get("perspectiveCode") or "").strip() or None
    name = str(kra.get("perspectiveName") or "").strip() or None
    rows = perspectives(service)
    if code:
        match = next((row for row in rows if str(row.get("perspectiveCode") or "") == code), None)
        if match:
            name = str(match.get("name") or name or "")
    elif name:
        match = next((row for row in rows if str(row.get("name") or "") == name), None)
        if match:
            code = str(match.get("perspectiveCode") or "") or None
    return {"perspectiveCode": code, "perspectiveName": name or None}


def perspectives(service: Any) -> list[dict[str, Any]]:
    rows = service._rows(
        """
        SELECT perspective_code, name, weight, status
        FROM hr.performance_scorecard_perspective
        WHERE status=N'Active' OR status IS NULL
        ORDER BY name
        """
    )
    seen: set[str] = set()
    result = []
    for row in rows:
        key = str(row.get("perspectiveCode") or row.get("name") or "")
        if not key or key in seen:
            continue
        seen.add(key)
        result.append(row)
    return result


def save_kra(service: Any, actor: CurrentUser, body: dict[str, Any]) -> dict[str, Any]:
    _need_configure(actor)
    require_schema(service)
    current_id = int(body["id"]) if body.get("id") else None
    if body.get("remove"):
        if not current_id:
            raise ApiError("Choose a KRA to remove.")
        from trishul_api.modules.hr.performance.kpa import schema_ready as kpa_schema_ready

        if kpa_schema_ready(service):
            child = service._one("SELECT TOP 1 id FROM hr.performance_kpa WHERE kra_id=:id", {"id": current_id})
            if child:
                raise ApiError("This KRA has KPAs. Deactivate it, or move those KPAs first.")
            referenced = service._one(
                """
                SELECT TOP 1 g.id
                FROM hr.performance_goal_kpi g
                JOIN hr.performance_rating_config c ON c.id = g.library_kpi_id
                WHERE c.kra_id=:id
                """,
                {"id": current_id},
            )
            if referenced:
                raise ApiError("This KRA is used by an existing performance evaluation and cannot be deleted.")
        used = service._one(
            "SELECT TOP 1 id FROM hr.performance_rating_config WHERE kind=N'kpi' AND kra_id=:id",
            {"id": current_id},
        )
        if used:
            raise ApiError("This KRA has mapped KPIs. Deactivate it, or move those KPIs first.")
        service._exec("DELETE FROM hr.performance_kra_designation WHERE kra_id=:id", {"id": current_id})
        service._exec("DELETE FROM hr.performance_kra WHERE id=:id", {"id": current_id})
        service._db.commit()
        return list_kras(service, actor)
    name = str(body.get("name") or "").strip()
    if not name:
        raise ApiError("KRA name is required.")
    department_id = _ensure_department(service, _department_id(body.get("departmentId")), False)
    if not department_id and not department_allows_null(service):
        raise ApiError("Apply the KRA all-departments database script before saving a KRA for all departments.")
    designation_ids = _ensure_designations(service, _ids(body.get("designationIds") or body.get("designationId")))
    if department_id:
        for designation_id in designation_ids:
            mapped = service._one("SELECT department_id FROM hr.designation WHERE id=:id", {"id": designation_id})
            if mapped and mapped.get("departmentId") and int(mapped["departmentId"]) != int(department_id):
                raise ApiError("This designation is not mapped to the selected department.")
    weight = _optional_kra_weight(service, current_id, body.get("weight"))
    effective_from = _as_date(body.get("effectiveFrom"), "Effective From", True)
    effective_to = _as_date(body.get("effectiveTo"), "Effective To", False)
    if effective_to and effective_from and effective_to < effective_from:
        raise ApiError("Effective To cannot be earlier than Effective From.")
    active = body.get("isActive") is not False
    mapped = _designation_map(service)
    for row in service._rows(
        """
        SELECT id, name, department_id
        FROM hr.performance_kra
        WHERE LOWER(name)=LOWER(:name) AND id <> ISNULL(:id, 0)
        """,
        {"name": name, "id": current_id or 0},
    ):
        other_ids = [int(item["designationId"]) for item in mapped.get(int(row["id"]), [])]
        if department_applies(row.get("departmentId"), department_id) and _overlaps(designation_ids, other_ids):
            raise ApiError("A KRA with this name already exists for the selected department and designation.")
    perspective_code = str(body.get("perspectiveCode") or "").strip() or None
    perspective_name = str(body.get("perspectiveName") or "").strip() or None
    if perspective_code and not perspective_name:
        match = next((row for row in perspectives(service) if str(row.get("perspectiveCode")) == perspective_code), None)
        perspective_name = str(match["name"]) if match else perspective_code
    payload = {
        "name": name,
        "description": str(body.get("description") or "").strip() or None,
        "department_id": department_id,
        "weight": weight,
        "perspective_code": perspective_code,
        "perspective_name": perspective_name,
        "effective_from": effective_from,
        "effective_to": effective_to,
        "is_active": 1 if active else 0,
        "user_id": _user_id(actor),
    }
    if current_id:
        existing = service._one("SELECT id, code FROM hr.performance_kra WHERE id=:id", {"id": current_id})
        if not existing:
            raise NotFound("The KRA was not found.")
        service._exec(
            """
            UPDATE hr.performance_kra
            SET name=:name, description=:description, department_id=:department_id, weight=:weight,
                perspective_code=:perspective_code, perspective_name=:perspective_name,
                effective_from=:effective_from, effective_to=:effective_to, is_active=:is_active,
                updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
            WHERE id=:id
            """,
            {**payload, "id": current_id},
        )
        kra_id = current_id
    else:
        kra_id = int(
            service._insert(
                """
                INSERT INTO hr.performance_kra
                    (code, name, description, department_id, weight, perspective_code, perspective_name,
                     effective_from, effective_to, is_active, created_at, created_by_user_id)
                OUTPUT INSERTED.id
                VALUES
                    (:code, :name, :description, :department_id, :weight, :perspective_code, :perspective_name,
                     :effective_from, :effective_to, :is_active, SYSUTCDATETIME(), :user_id)
                """,
                {**payload, "code": _next_code(service)},
            )
        )
    _save_designations(service, kra_id, designation_ids)
    service._db.commit()
    return get_kra(service, actor, kra_id)


def set_kra_status(service: Any, actor: CurrentUser, kra_id: int, active: bool) -> dict[str, Any]:
    _need_configure(actor)
    require_schema(service)
    row = get_kra(service, actor, kra_id)
    if active:
        total = float(row.get("kpiWeightTotal") or 0)
        if row.get("kpiCount") and abs(total - 100) > 0.01:
            raise ApiError(f"KPI weightages under this KRA total {total}%. They must total 100% before the KRA is activated.")
    service._exec(
        """
        UPDATE hr.performance_kra
        SET is_active=:is_active, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
        WHERE id=:id
        """,
        {"id": kra_id, "is_active": 1 if active else 0, "user_id": _user_id(actor)},
    )
    service._db.commit()
    return get_kra(service, actor, kra_id)


def assigned_kras(service: Any, actor: CurrentUser, employee_id: int | None = None) -> dict[str, Any]:
    _need_view(actor)
    require_schema(service)
    target_id = employee_id or actor.employee_id
    if not target_id:
        raise Forbidden("Your login is not linked to an employee record.")
    if actor.can("hr.performance.self") and not (
        actor.can("hr.performance.configure")
        or actor.can("hr.performance.manage")
        or actor.can("hr.performance.view")
        or actor.can("hr.performance.review")
    ):
        if int(target_id) != int(actor.employee_id or 0):
            raise Forbidden("You can view only your assigned KRAs and KPIs.")
    scope = employee_scope(service, int(target_id))
    today = date.today()
    items = []
    for row in _decorate(
        service,
        service._rows(
            """
            SELECT k.*, department.name AS department_name
            FROM hr.performance_kra k
            LEFT JOIN hr.department department ON department.id = k.department_id
            WHERE k.is_active=1 AND (k.department_id=:department_id OR k.department_id IS NULL)
            ORDER BY k.name
            """,
            {"department_id": scope.get("departmentId")},
        ),
    ):
        mapped = [int(value) for value in (row.get("designationIds") or [])]
        designation_id = scope.get("designationId")
        if mapped and designation_id and int(designation_id) not in mapped:
            continue
        if mapped and not designation_id:
            continue
        start = _as_date(row.get("effectiveFrom"), "Effective From", False)
        end = _as_date(row.get("effectiveTo"), "Effective To", False)
        if start and start > today:
            continue
        if end and end < today:
            continue
        row["kpis"] = [kpi for kpi in (row.get("kpis") or []) if kpi.get("isActive") is not False]
        from trishul_api.modules.hr.performance.kpa import schema_ready as kpa_schema_ready

        if kpa_schema_ready(service):
            kpas = service._rows(
                """
                SELECT id, code, name, description, kra_id, is_active
                FROM hr.performance_kpa
                WHERE kra_id=:kra_id AND is_active=1
                ORDER BY name
                """,
                {"kra_id": row["id"]},
            )
            for kpa in kpas:
                kpa["kpis"] = [kpi for kpi in row["kpis"] if int(kpi.get("kpaId") or 0) == int(kpa["id"])]
            row["kpas"] = kpas
        items.append(row)
    return {
        "employee": scope,
        "items": items,
        "performanceAllocation": performance_allocation(service),
    }
