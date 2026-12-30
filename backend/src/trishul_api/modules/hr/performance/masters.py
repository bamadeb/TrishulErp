"""Department-wise Performance Settings masters and employee mapping."""

from __future__ import annotations

import re
from typing import Any

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import ApiError, Forbidden

COMPETENCY_TYPES = ("Technical", "Behavioural", "Leadership")
WEIGHT_DEFAULTS = (
    ("GOAL", "Goal Achievement", 50, 1),
    ("QUALITY", "Quality", 20, 2),
    ("PRODUCTIVITY", "Productivity", 15, 3),
    ("BEHAVIOUR", "Behaviour & Competency", 10, 4),
    ("ATTENDANCE", "Attendance & Discipline", 5, 5),
)


def _need_configure(actor: CurrentUser) -> None:
    if not actor.can("hr.performance.configure"):
        raise Forbidden("Only HR can change performance settings.")


def _need_view(actor: CurrentUser) -> None:
    if not (
        actor.can("hr.performance.configure")
        or actor.can("hr.performance.manage")
        or actor.can("hr.performance.view")
        or actor.can("hr.performance.review")
    ):
        raise Forbidden("You cannot view performance settings.")


def _code(name: str, department_id: int | None = None) -> str:
    base = re.sub(r"[^A-Z0-9]+", "_", name.upper()).strip("_")[:40] or "ITEM"
    return f"{base}_{department_id}"[:80] if department_id else base[:80]


def _ids(value: Any) -> list[int]:
    if value in (None, "", []):
        return []
    if isinstance(value, str):
        value = [part for part in value.split(",") if part.strip()]
    rows = value if isinstance(value, list) else [value]
    result: list[int] = []
    for item in rows:
        try:
            number = int(item)
        except (TypeError, ValueError):
            continue
        if number > 0 and number not in result:
            result.append(number)
    return result


def _department_id(value: Any) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _ensure_department(service: Any, department_id: int | None, required: bool) -> int | None:
    if not department_id:
        if required:
            raise ApiError("Choose a department from Department Master.")
        return None
    row = service._one("SELECT id FROM hr.department WHERE id=:id AND is_active=1", {"id": department_id})
    if not row:
        raise ApiError("Choose a department from Department Master.")
    return department_id


def _ensure_designations(service: Any, designation_ids: list[int]) -> list[int]:
    for designation_id in designation_ids:
        row = service._one("SELECT id FROM hr.designation WHERE id=:id AND is_active=1", {"id": designation_id})
        if not row:
            raise ApiError("Choose designations from Designation Master.")
    return designation_ids


def _save_designations(service: Any, config_id: int, designation_ids: list[int]) -> None:
    service._exec("DELETE FROM hr.performance_config_designation WHERE config_id=:id", {"id": config_id})
    for designation_id in designation_ids:
        service._exec(
            """
            INSERT INTO hr.performance_config_designation (config_id, designation_id)
            VALUES (:config_id, :designation_id)
            """,
            {"config_id": config_id, "designation_id": designation_id},
        )


def _designation_map(service: Any) -> dict[int, list[dict[str, Any]]]:
    rows = service._rows(
        """
        SELECT map.config_id, map.designation_id, designation.name AS designation_name
        FROM hr.performance_config_designation map
        JOIN hr.designation designation ON designation.id = map.designation_id
        ORDER BY designation.name
        """
    )
    grouped: dict[int, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(int(row["configId"]), []).append(row)
    return grouped


def _unique_code(service: Any, kind: str, name: str, department_id: int | None, current_id: int | None) -> str:
    code = _code(name, department_id)
    existing = service._one(
        """
        SELECT id FROM hr.performance_rating_config
        WHERE kind=:kind AND code=:code AND id <> ISNULL(:id, 0)
        """,
        {"kind": kind, "code": code, "id": current_id or 0},
    )
    if existing:
        code = f"{code}_{current_id or 'N'}"[:80]
    return code


def settings(service: Any, actor: CurrentUser) -> dict[str, Any]:
    _need_view(actor)
    items = service._rows(
        """
        SELECT c.*, category.name AS category_name, department.name AS department_name,
               designation.name AS designation_name
        FROM hr.performance_rating_config c
        LEFT JOIN hr.performance_rating_config category ON category.id = c.category_id
        LEFT JOIN hr.department department ON department.id = c.department_id
        LEFT JOIN hr.designation designation ON designation.id = c.designation_id
        ORDER BY c.kind, c.sort_order, c.name
        """
    )
    mapped = _designation_map(service)
    for item in items:
        links = mapped.get(int(item["id"]), [])
        item["designationIds"] = [int(row["designationId"]) for row in links]
        item["designationNames"] = [str(row["designationName"]) for row in links]
        item["designationLabel"] = ", ".join(item["designationNames"]) or "All designations"
    profiles = service._rows(
        """
        SELECT p.*, department.name AS department_name, designation.name AS designation_name
        FROM hr.performance_weight_profile p
        LEFT JOIN hr.department department ON department.id = p.department_id
        LEFT JOIN hr.designation designation ON designation.id = p.designation_id
        ORDER BY department.name, designation.name, p.appraisal_type, p.id
        """
    )
    for profile in profiles:
        profile["items"] = service._rows(
            """
            SELECT id, code, name, weight, sort_order
            FROM hr.performance_weight_profile_item
            WHERE profile_id=:id
            ORDER BY sort_order, id
            """,
            {"id": profile["id"]},
        )
    approvers = service._rows(
        """
        SELECT a.id, a.department_id, a.stage_code, a.employee_id,
               department.name AS department_name,
               LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N''))) AS employee_name
        FROM hr.performance_department_approver a
        JOIN hr.department department ON department.id = a.department_id
        JOIN core.employee e ON e.id = a.employee_id
        ORDER BY department.name, a.stage_code
        """
    )
    employees = service._rows(
        """
        SELECT e.id, e.employee_code,
               LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N''))) AS name,
               e.department_id
        FROM core.employee e
        WHERE e.is_active = 1
        ORDER BY e.first_name, e.last_name
        """
    )
    return {
        "items": items,
        "weightProfiles": profiles,
        "departmentApprovers": approvers,
        "competencyTypes": list(COMPETENCY_TYPES),
        "employees": employees,
    }


def save_settings(service: Any, actor: CurrentUser, body: dict[str, Any]) -> dict[str, Any]:
    _need_configure(actor)
    if body.get("weightProfile"):
        _save_weight_profile(service, actor, body["weightProfile"])
        return settings(service, actor)
    if body.get("departmentApprover") is not None:
        _save_department_approver(service, actor, body.get("departmentApprover") or {})
        return settings(service, actor)
    items = body.get("items") or []
    if not isinstance(items, list) or not items:
        raise ApiError("Choose a settings section.")
    for item in items:
        _save_item(service, actor, item)
    _validate_org_weights(service)
    service._db.commit()
    return settings(service, actor)


def _save_item(service: Any, actor: CurrentUser, item: dict[str, Any]) -> None:
    kind = str(item.get("kind") or "").strip()
    if not kind:
        raise ApiError("Choose a settings section.")
    current_id = int(item["id"]) if item.get("id") else None
    if item.get("remove"):
        if kind in {"band", "weight", "workflow", "perspective"}:
            raise ApiError("This setting is used by the appraisal workflow and cannot be removed.")
        if kind == "category" and current_id:
            used = service._one("SELECT id FROM hr.performance_rating_config WHERE category_id=:id", {"id": current_id})
            if used:
                raise ApiError("This category is used by a KPI. Move or remove that KPI first.")
        if current_id:
            service._exec("DELETE FROM hr.performance_config_designation WHERE config_id=:id", {"id": current_id})
            service._exec("DELETE FROM hr.performance_rating_config WHERE id=:id", {"id": current_id})
        return
    name = str(item.get("name") or "").strip()
    if not name:
        raise ApiError("Name is required.")
    department_id = _department_id(item.get("departmentId"))
    designation_ids = _ids(item.get("designationIds") or item.get("designationId"))
    category_id = int(item["categoryId"]) if item.get("categoryId") else None
    competency_type = str(item.get("competencyType") or "").strip() or None
    if kind == "category":
        department_id = _ensure_department(service, department_id, True)
        duplicate = service._one(
            """
            SELECT id FROM hr.performance_rating_config
            WHERE kind=N'category' AND department_id=:department_id
              AND LOWER(name)=LOWER(:name) AND id <> ISNULL(:id, 0)
            """,
            {"department_id": department_id, "name": name, "id": current_id or 0},
        )
        if duplicate:
            raise ApiError("A goal category with this name already exists in the selected department.")
    elif kind == "kpi":
        department_id = _ensure_department(service, department_id, True)
        if not category_id:
            raise ApiError("Choose an active goal category for this KPI.")
        category = service._one(
            """
            SELECT id, department_id FROM hr.performance_rating_config
            WHERE id=:id AND kind=N'category' AND is_active=1
            """,
            {"id": category_id},
        )
        if not category:
            raise ApiError("Choose an active goal category for this KPI.")
        if category.get("departmentId") and int(category["departmentId"]) != int(department_id):
            raise ApiError("The goal category must belong to the same department as the KPI.")
        _ensure_designations(service, designation_ids)
        duplicate = service._one(
            """
            SELECT id FROM hr.performance_rating_config
            WHERE kind=N'kpi' AND department_id=:department_id AND category_id=:category_id
              AND LOWER(name)=LOWER(:name) AND id <> ISNULL(:id, 0)
            """,
            {"department_id": department_id, "category_id": category_id, "name": name, "id": current_id or 0},
        )
        if duplicate:
            raise ApiError("A KPI with this name already exists for the selected department and category.")
    elif kind == "competency":
        department_id = _ensure_department(service, department_id, True)
        if competency_type not in COMPETENCY_TYPES:
            raise ApiError("Choose Technical, Behavioural or Leadership.")
        _ensure_designations(service, designation_ids)
        duplicate = service._one(
            """
            SELECT id FROM hr.performance_rating_config
            WHERE kind=N'competency' AND department_id=:department_id
              AND LOWER(name)=LOWER(:name) AND id <> ISNULL(:id, 0)
            """,
            {"department_id": department_id, "name": name, "id": current_id or 0},
        )
        if duplicate:
            raise ApiError("A competency with this name already exists in the selected department.")
    elif kind == "eligibility":
        department_id = _ensure_department(service, department_id, False)
    elif kind in {"type", "band", "perspective", "workflow", "notification"}:
        department_id = None
        designation_ids = []
    elif kind == "weight":
        department_id = None
    payload = {
        "name": name,
        "description": str(item.get("description") or "").strip() or None,
        "frequency": str(item.get("frequency") or "").strip() or None,
        "is_active": 0 if item.get("isActive") is False else 1,
        "category_id": category_id if kind == "kpi" else None,
        "department_id": department_id,
        "designation_id": designation_ids[0] if len(designation_ids) == 1 else None,
        "weight": item.get("weight"),
        "min_score": item.get("minScore"),
        "max_score": item.get("maxScore"),
        "sort_order": int(item.get("sortOrder") or 0),
        "appraisal_type": str(item.get("appraisalType") or "").strip() or None,
        "competency_type": competency_type if kind == "competency" else None,
        "default_target": str(item.get("defaultTarget") or "").strip() or None,
        "measure_type": str(item.get("measureType") or "").strip() or None,
        "direction": str(item.get("direction") or "").strip() or None,
        "user_id": actor.user_id,
    }
    if current_id:
        service._exec(
            """
            UPDATE hr.performance_rating_config
            SET name=:name, description=:description, frequency=:frequency, is_active=:is_active,
                category_id=:category_id, department_id=:department_id, designation_id=:designation_id,
                weight=:weight, min_score=:min_score, max_score=:max_score, sort_order=:sort_order,
                appraisal_type=:appraisal_type, competency_type=:competency_type,
                default_target=:default_target, measure_type=:measure_type, direction=:direction,
                updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
            WHERE id=:id
            """,
            {**payload, "id": current_id},
        )
        config_id = current_id
    else:
        config_id = int(
            service._insert(
                """
                INSERT INTO hr.performance_rating_config
                    (kind, code, name, description, frequency, is_active, category_id, department_id,
                     designation_id, weight, min_score, max_score, sort_order, appraisal_type,
                     competency_type, default_target, measure_type, direction, created_at, created_by_user_id)
                OUTPUT INSERTED.id
                VALUES
                    (:kind, :code, :name, :description, :frequency, :is_active, :category_id, :department_id,
                     :designation_id, :weight, :min_score, :max_score, :sort_order, :appraisal_type,
                     :competency_type, :default_target, :measure_type, :direction, SYSUTCDATETIME(), :user_id)
                """,
                {**payload, "kind": kind, "code": _unique_code(service, kind, name, department_id, None)},
            )
        )
    if kind in {"kpi", "competency"}:
        _save_designations(service, config_id, designation_ids)


def _validate_org_weights(service: Any) -> None:
    rows = service._rows("SELECT weight FROM hr.performance_rating_config WHERE kind=N'weight' AND is_active=1")
    if not rows:
        return
    total = sum(float(row.get("weight") or 0) for row in rows)
    if abs(total - 100) > 0.01:
        raise ApiError("Weightage must total 100%.")
    perspectives = service._rows("SELECT weight FROM hr.performance_rating_config WHERE kind=N'perspective' AND is_active=1")
    if perspectives:
        total = sum(float(row.get("weight") or 0) for row in perspectives)
        if abs(total - 100) > 0.01:
            raise ApiError("Perspective weights must total 100%.")


def _save_weight_profile(service: Any, actor: CurrentUser, profile: dict[str, Any]) -> None:
    department_id = _ensure_department(service, _department_id(profile.get("departmentId")), True)
    designation_id = _department_id(profile.get("designationId"))
    if designation_id:
        _ensure_designations(service, [designation_id])
        _assert_designation_department(service, designation_id, department_id)
    appraisal_type = str(profile.get("appraisalType") or "").strip() or None
    items = profile.get("items") or []
    if not items:
        items = [{"code": code, "name": name, "weight": weight, "sortOrder": sort} for code, name, weight, sort in WEIGHT_DEFAULTS]
    total = sum(float(item.get("weight") or 0) for item in items)
    if abs(total - 100) > 0.01:
        raise ApiError("Weightage must total 100%.")
    existing = service._one(
        """
        SELECT id FROM hr.performance_weight_profile
        WHERE ISNULL(appraisal_type, N'') = ISNULL(:appraisal_type, N'')
          AND ISNULL(department_id, 0) = ISNULL(:department_id, 0)
          AND ISNULL(designation_id, 0) = ISNULL(:designation_id, 0)
        """,
        {"appraisal_type": appraisal_type, "department_id": department_id, "designation_id": designation_id},
    )
    if profile.get("remove") and existing:
        service._exec("DELETE FROM hr.performance_weight_profile_item WHERE profile_id=:id", {"id": existing["id"]})
        service._exec("DELETE FROM hr.performance_weight_profile WHERE id=:id", {"id": existing["id"]})
        service._db.commit()
        return
    if existing:
        profile_id = int(existing["id"])
        service._exec(
            """
            UPDATE hr.performance_weight_profile
            SET is_active=1, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
            WHERE id=:id
            """,
            {"id": profile_id, "user_id": actor.user_id},
        )
        service._exec("DELETE FROM hr.performance_weight_profile_item WHERE profile_id=:id", {"id": profile_id})
    else:
        profile_id = int(
            service._insert(
                """
                INSERT INTO hr.performance_weight_profile
                    (appraisal_type, department_id, designation_id, is_active, created_at, created_by_user_id)
                OUTPUT INSERTED.id
                VALUES (:appraisal_type, :department_id, :designation_id, 1, SYSUTCDATETIME(), :user_id)
                """,
                {
                    "appraisal_type": appraisal_type,
                    "department_id": department_id,
                    "designation_id": designation_id,
                    "user_id": actor.user_id,
                },
            )
        )
    for index, item in enumerate(items, start=1):
        service._exec(
            """
            INSERT INTO hr.performance_weight_profile_item (profile_id, code, name, weight, sort_order)
            VALUES (:profile_id, :code, :name, :weight, :sort_order)
            """,
            {
                "profile_id": profile_id,
                "code": str(item.get("code") or f"W{index}"),
                "name": str(item.get("name") or item.get("code") or f"Weight {index}"),
                "weight": float(item.get("weight") or 0),
                "sort_order": int(item.get("sortOrder") or index),
            },
        )
    service._db.commit()


def _save_department_approver(service: Any, actor: CurrentUser, body: dict[str, Any]) -> None:
    department_id = _ensure_department(service, _department_id(body.get("departmentId")), True)
    stage = str(body.get("stageCode") or "").strip().upper()
    if stage not in {"MANAGER", "HOD"}:
        raise ApiError("Department approvers can be set for Manager Review or HOD Review.")
    if body.get("remove") or not body.get("employeeId"):
        service._exec(
            "DELETE FROM hr.performance_department_approver WHERE department_id=:department_id AND stage_code=:stage",
            {"department_id": department_id, "stage": stage},
        )
        service._db.commit()
        return
    employee_id = int(body["employeeId"])
    employee = service._one("SELECT id FROM core.employee WHERE id=:id AND is_active=1", {"id": employee_id})
    if not employee:
        raise ApiError("Choose an active employee from Employee Master.")
    existing = service._one(
        """
        SELECT id FROM hr.performance_department_approver
        WHERE department_id=:department_id AND stage_code=:stage
        """,
        {"department_id": department_id, "stage": stage},
    )
    if existing:
        service._exec(
            """
            UPDATE hr.performance_department_approver
            SET employee_id=:employee_id
            WHERE id=:id
            """,
            {"id": existing["id"], "employee_id": employee_id},
        )
    else:
        service._exec(
            """
            INSERT INTO hr.performance_department_approver (department_id, stage_code, employee_id, created_by_user_id)
            VALUES (:department_id, :stage, :employee_id, :user_id)
            """,
            {"department_id": department_id, "stage": stage, "employee_id": employee_id, "user_id": actor.user_id},
        )
    service._db.commit()


def _assert_designation_department(service: Any, designation_id: int | None, department_id: int | None) -> None:
    if not designation_id or not department_id:
        return
    row = service._one("SELECT department_id FROM hr.designation WHERE id=:id", {"id": designation_id})
    mapped = row.get("departmentId") if row else None
    if mapped and int(mapped) != int(department_id):
        raise ApiError("This designation is not mapped to the employee's department.")


def employee_scope(service: Any, employee_id: int) -> dict[str, Any]:
    row = service._one(
        """
        SELECT e.id, e.employee_code, e.department_id, e.designation_id, e.reporting_manager_id,
               d.name AS department_name, d.head_employee_id, g.name AS designation_name,
               g.department_id AS designation_department_id,
               LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N''))) AS employee_name
        FROM core.employee e
        LEFT JOIN hr.department d ON d.id = e.department_id
        LEFT JOIN hr.designation g ON g.id = e.designation_id
        WHERE e.id=:id
        """,
        {"id": employee_id},
    )
    if not row:
        raise ApiError("Employee Master record was not found.")
    _assert_designation_department(service, row.get("designationId"), row.get("departmentId"))
    return row


def _applies(item: dict[str, Any], department_id: int | None, designation_id: int | None) -> bool:
    if item.get("isActive") is False:
        return False
    item_department = item.get("departmentId")
    if item_department and department_id and int(item_department) != int(department_id):
        return False
    if item_department and not department_id:
        return False
    mapped = [int(value) for value in (item.get("designationIds") or [])]
    if mapped and designation_id and int(designation_id) not in mapped:
        return False
    if mapped and not designation_id:
        return False
    return True


def applicable_masters(
    service: Any,
    actor: CurrentUser,
    *,
    employee_id: int | None = None,
    member_id: int | None = None,
    department_id: int | None = None,
    designation_id: int | None = None,
    appraisal_type: str | None = None,
    cycle_id: int | None = None,
) -> dict[str, Any]:
    _need_view(actor)
    employee = None
    if member_id:
        member = service._one(
            """
            SELECT m.id, m.employee_id, m.cycle_id, c.cycle_type
            FROM hr.performance_cycle_employee m
            JOIN hr.performance_cycle c ON c.id = m.cycle_id
            WHERE m.id=:id
            """,
            {"id": member_id},
        )
        if not member:
            raise ApiError("The appraisal assignment was not found.")
        employee_id = int(member["employeeId"])
        cycle_id = int(member["cycleId"])
        appraisal_type = appraisal_type or str(member.get("cycleType") or "")
    if employee_id:
        employee = employee_scope(service, int(employee_id))
        department_id = employee.get("departmentId")
        designation_id = employee.get("designationId")
    catalog = settings(service, actor)
    items = catalog["items"]
    categories = [row for row in items if row.get("kind") == "category" and _applies(row, department_id, None)]
    kpis = [row for row in items if row.get("kind") == "kpi" and _applies(row, department_id, designation_id)]
    competencies = [row for row in items if row.get("kind") == "competency" and _applies(row, department_id, designation_id)]
    weights = resolve_weights(service, appraisal_type, department_id, designation_id, cycle_id, member_id)
    return {
        "employee": employee,
        "departmentId": department_id,
        "designationId": designation_id,
        "appraisalType": appraisal_type,
        "categories": categories,
        "kpis": kpis,
        "competencies": competencies,
        "weights": weights["items"],
        "weightSource": weights["source"],
    }


def resolve_weights(
    service: Any,
    appraisal_type: str | None,
    department_id: int | None,
    designation_id: int | None,
    cycle_id: int | None = None,
    member_id: int | None = None,
) -> dict[str, Any]:
    if cycle_id and member_id:
        snapshot = service._rows(
            """
            SELECT code, name, weight
            FROM hr.performance_cycle_weight
            WHERE cycle_id=:cycle_id AND cycle_employee_id=:member_id
            ORDER BY id
            """,
            {"cycle_id": cycle_id, "member_id": member_id},
        )
        if snapshot:
            return {"source": "snapshot", "items": snapshot, "profileId": None}
    candidates = [
        (appraisal_type, department_id, designation_id),
        (appraisal_type, department_id, None),
        (None, department_id, designation_id),
        (None, department_id, None),
    ]
    for cycle_type, dept, desig in candidates:
        if not dept:
            continue
        profile = service._one(
            """
            SELECT id FROM hr.performance_weight_profile
            WHERE is_active=1
              AND ISNULL(appraisal_type, N'') = ISNULL(:appraisal_type, N'')
              AND ISNULL(department_id, 0) = ISNULL(:department_id, 0)
              AND ISNULL(designation_id, 0) = ISNULL(:designation_id, 0)
            """,
            {"appraisal_type": cycle_type, "department_id": dept, "designation_id": desig},
        )
        if profile:
            items = service._rows(
                """
                SELECT code, name, weight
                FROM hr.performance_weight_profile_item
                WHERE profile_id=:id
                ORDER BY sort_order, id
                """,
                {"id": profile["id"]},
            )
            return {"source": "profile", "items": items, "profileId": profile["id"]}
    items = service._rows(
        """
        SELECT code, name, weight
        FROM hr.performance_rating_config
        WHERE kind=N'weight' AND is_active=1
        ORDER BY sort_order, id
        """
    )
    return {"source": "organisation", "items": items, "profileId": None}


def snapshot_cycle_weights(service: Any, cycle_id: int) -> None:
    cycle = service._one("SELECT id, cycle_type, status FROM hr.performance_cycle WHERE id=:id", {"id": cycle_id})
    if not cycle:
        return
    members = service._rows(
        """
        SELECT m.id, e.department_id, e.designation_id
        FROM hr.performance_cycle_employee m
        JOIN core.employee e ON e.id = m.employee_id
        WHERE m.cycle_id=:id
        """,
        {"id": cycle_id},
    )
    for member in members:
        existing = service._one(
            """
            SELECT TOP 1 id FROM hr.performance_cycle_weight
            WHERE cycle_id=:cycle_id AND cycle_employee_id=:member_id
            """,
            {"cycle_id": cycle_id, "member_id": member["id"]},
        )
        if existing:
            continue
        resolved = resolve_weights(
            service,
            str(cycle.get("cycleType") or ""),
            member.get("departmentId"),
            member.get("designationId"),
        )
        for item in resolved["items"]:
            service._exec(
                """
                INSERT INTO hr.performance_cycle_weight
                    (cycle_id, cycle_employee_id, code, name, weight, source_profile_id)
                VALUES (:cycle_id, :member_id, :code, :name, :weight, :profile_id)
                """,
                {
                    "cycle_id": cycle_id,
                    "member_id": member["id"],
                    "code": item.get("code"),
                    "name": item.get("name"),
                    "weight": item.get("weight"),
                    "profile_id": resolved.get("profileId"),
                },
            )


def department_approver(service: Any, department_id: int | None, stage: str) -> dict[str, Any] | None:
    if not department_id:
        return None
    return service._one(
        """
        SELECT a.employee_id,
               LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N''))) AS employee_name
        FROM hr.performance_department_approver a
        JOIN core.employee e ON e.id = a.employee_id
        WHERE a.department_id=:department_id AND a.stage_code=:stage
        """,
        {"department_id": department_id, "stage": stage},
    )


def validate_assigned_goal(service: Any, member_id: int, body: dict[str, Any]) -> None:
    member = service._one(
        """
        SELECT m.employee_id, e.department_id, e.designation_id
        FROM hr.performance_cycle_employee m
        JOIN core.employee e ON e.id = m.employee_id
        WHERE m.id=:id
        """,
        {"id": member_id},
    )
    if not member:
        raise ApiError("The appraisal assignment was not found.")
    scope = employee_scope(service, int(member["employeeId"]))
    category_name = str(body.get("category") or "").strip()
    category = service._one(
        """
        SELECT id, name, department_id
        FROM hr.performance_rating_config
        WHERE kind=N'category' AND is_active=1 AND name=:name
          AND (department_id IS NULL OR department_id=:department_id)
        """,
        {"name": category_name, "department_id": scope.get("departmentId")},
    )
    if not category:
        raise ApiError("Choose a goal category that applies to the employee's department.")
    kpis = body.get("kpis") or []
    library = service._rows(
        """
        SELECT c.id, c.name, c.department_id
        FROM hr.performance_rating_config c
        WHERE c.kind=N'kpi' AND c.is_active=1
        """
    )
    mapped = _designation_map(service)
    applicable = []
    for row in library:
        row["designationIds"] = [int(item["designationId"]) for item in mapped.get(int(row["id"]), [])]
        if _applies(row, scope.get("departmentId"), scope.get("designationId")):
            applicable.append(row)
    if not applicable:
        return
    allowed = {str(row["name"]).strip().lower(): row for row in applicable}
    for kpi in kpis:
        name = str(kpi.get("name") or "").strip()
        match = allowed.get(name.lower())
        library_id = kpi.get("libraryKpiId") or kpi.get("libraryId")
        if library_id:
            match = next((row for row in applicable if int(row["id"]) == int(library_id)), None)
        if not match:
            raise ApiError("Choose KPIs that apply to the employee's department and designation.")
        kpi["libraryKpiId"] = match["id"]
        kpi["name"] = match["name"]
