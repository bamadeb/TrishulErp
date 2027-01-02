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


def settings(service: Any, actor: CurrentUser, include_inactive_parents: bool = False) -> dict[str, Any]:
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
    kra_names: dict[int, str] = {}
    kra_codes: dict[int, str] = {}
    from trishul_api.modules.hr.performance.kra import schema_ready

    if schema_ready(service):
        for kra in service._rows("SELECT id, code, name FROM hr.performance_kra"):
            kra_names[int(kra["id"])] = str(kra["name"])
            kra_codes[int(kra["id"])] = str(kra["code"])
    for item in items:
        links = mapped.get(int(item["id"]), [])
        item["designationIds"] = [int(row["designationId"]) for row in links]
        item["designationNames"] = [str(row["designationName"]) for row in links]
        item["designationLabel"] = ", ".join(item["designationNames"]) or "All designations"
        if item.get("kraId"):
            item["kraName"] = kra_names.get(int(item["kraId"]))
            item["kraCode"] = kra_codes.get(int(item["kraId"]))
    from trishul_api.modules.hr.performance.kpa import schema_ready as kpa_schema_ready

    if kpa_schema_ready(service):
        kpa_names = {int(row["id"]): row for row in service._rows("SELECT id, code, name, kra_id, is_active FROM hr.performance_kpa")}
        kra_flags = {int(row["id"]): row.get("isActive") for row in service._rows("SELECT id, is_active FROM hr.performance_kra")}
        for item in items:
            if item.get("kpaId") and int(item["kpaId"]) in kpa_names:
                item["kpaName"] = kpa_names[int(item["kpaId"])]["name"]
                item["kpaCode"] = kpa_names[int(item["kpaId"])]["code"]
                item["kpaIsActive"] = kpa_names[int(item["kpaId"])].get("isActive")
                item["kraIsActive"] = kra_flags.get(int(kpa_names[int(item["kpaId"])].get("kraId") or item.get("kraId") or 0))
            elif item.get("kraId"):
                item["kraIsActive"] = kra_flags.get(int(item["kraId"]))
        from trishul_api.modules.hr.performance.hierarchy import parent_active

        items = [
            item
            for item in items
            if include_inactive_parents
            or item.get("kind") != "kpi"
            or not (item.get("kpaId") or item.get("kraId"))
            or (
                parent_active(item.get("kraIsActive"))
                and (not item.get("kpaId") or parent_active(item.get("kpaIsActive")))
            )
        ]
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
    warning = None
    for item in items:
        warning = _save_item(service, actor, item) or warning
    _validate_org_weights(service)
    service._db.commit()
    result = settings(service, actor)
    if warning:
        result["warning"] = warning
    return result


def _save_item(service: Any, actor: CurrentUser, item: dict[str, Any]) -> str | None:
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
            if kind == "kpi":
                used = service._one(
                    "SELECT TOP 1 id FROM hr.performance_goal_kpi WHERE library_kpi_id=:id",
                    {"id": current_id},
                )
                if used:
                    raise ApiError("This KPI is used by an existing performance evaluation and cannot be deleted.")
            service._exec("DELETE FROM hr.performance_config_designation WHERE config_id=:id", {"id": current_id})
            service._exec("DELETE FROM hr.performance_rating_config WHERE id=:id", {"id": current_id})
        return None
    name = str(item.get("name") or "").strip()
    if not name:
        raise ApiError("Name is required.")
    department_id = _department_id(item.get("departmentId"))
    designation_ids = _ids(item.get("designationIds") or item.get("designationId"))
    category_id = int(item["categoryId"]) if item.get("categoryId") else None
    competency_type = str(item.get("competencyType") or "").strip() or None
    mapping = None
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
        department_id = _ensure_department(service, department_id, False)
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
        if department_id and category.get("departmentId") and int(category["departmentId"]) != int(department_id):
            raise ApiError("The goal category must belong to the same department as the KPI.")
        _ensure_designations(service, designation_ids)
        duplicate = service._one(
            """
            SELECT id FROM hr.performance_rating_config
            WHERE kind=N'kpi' AND category_id=:category_id
              AND LOWER(name)=LOWER(:name) AND id <> ISNULL(:id, 0)
              AND (
                    (:department_id IS NULL AND department_id IS NULL)
                 OR department_id = :department_id
              )
            """,
            {"department_id": department_id, "category_id": category_id, "name": name, "id": current_id or 0},
        )
        if duplicate:
            raise ApiError("A KPI with this name already exists for the selected department and category.")
        from trishul_api.modules.hr.performance.kra import schema_ready, validate_kpi_mapping

        mapping = validate_kpi_mapping(service, item, current_id) if schema_ready(service) else None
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
        "user_id": getattr(actor, "id", None) or getattr(actor, "user_id", None),
        "kra_id": None,
        "kpa_id": None,
        "measure_unit": None,
        "formula": None,
        "data_source": None,
        "tracking_mechanism": None,
    }
    warning = None
    if kind == "kpi":
        from trishul_api.modules.hr.performance.kra import schema_ready

        mapping = locals().get("mapping")
        if schema_ready(service) and mapping:
            payload["kra_id"] = mapping.get("kraId")
            payload["kpa_id"] = mapping.get("kpaId")
            payload["measure_unit"] = mapping.get("measureUnit")
            payload["formula"] = mapping.get("formula")
            payload["data_source"] = mapping.get("dataSource")
            payload["tracking_mechanism"] = mapping.get("trackingMechanism")
            payload["frequency"] = mapping.get("frequency") or payload["frequency"]
            payload["measure_type"] = mapping.get("measureType") or payload["measure_type"]
            payload["direction"] = mapping.get("direction") or payload["direction"]
            if mapping.get("weight") is not None:
                payload["weight"] = mapping.get("weight")
            warning = mapping.get("warning")
    if current_id:
        extra = ""
        if kind == "kpi" and payload.get("kra_id") is not None:
            extra = ", kra_id=:kra_id, measure_unit=:measure_unit, formula=:formula, data_source=:data_source"
            from trishul_api.modules.hr.performance.kpa import schema_ready as kpa_schema_ready

            if kpa_schema_ready(service):
                extra += ", kpa_id=:kpa_id, tracking_mechanism=:tracking_mechanism"
        elif kind == "kpi":
            from trishul_api.modules.hr.performance.kra import schema_ready

            if schema_ready(service):
                extra = ", measure_unit=:measure_unit, formula=:formula, data_source=:data_source"
                payload["measure_unit"] = str(item.get("measureUnit") or "").strip() or None
                payload["formula"] = str(item.get("formula") or "").strip() or None
                payload["data_source"] = str(item.get("dataSource") or "").strip() or None
        service._exec(
            f"""
            UPDATE hr.performance_rating_config
            SET name=:name, description=:description, frequency=:frequency, is_active=:is_active,
                category_id=:category_id, department_id=:department_id, designation_id=:designation_id,
                weight=:weight, min_score=:min_score, max_score=:max_score, sort_order=:sort_order,
                appraisal_type=:appraisal_type, competency_type=:competency_type,
                default_target=:default_target, measure_type=:measure_type, direction=:direction
                {extra},
                updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
            WHERE id=:id
            """,
            {**payload, "id": current_id},
        )
        config_id = current_id
    else:
        extra_cols = ""
        extra_vals = ""
        if kind == "kpi":
            from trishul_api.modules.hr.performance.kra import schema_ready

            if schema_ready(service):
                extra_cols = ", kra_id, measure_unit, formula, data_source"
                extra_vals = ", :kra_id, :measure_unit, :formula, :data_source"
                from trishul_api.modules.hr.performance.kpa import schema_ready as kpa_schema_ready

                if kpa_schema_ready(service):
                    extra_cols += ", kpa_id, tracking_mechanism"
                    extra_vals += ", :kpa_id, :tracking_mechanism"
        config_id = int(
            service._insert(
                f"""
                INSERT INTO hr.performance_rating_config
                    (kind, code, name, description, frequency, is_active, category_id, department_id,
                     designation_id, weight, min_score, max_score, sort_order, appraisal_type,
                     competency_type, default_target, measure_type, direction, created_at, created_by_user_id
                     {extra_cols})
                OUTPUT INSERTED.id
                VALUES
                    (:kind, :code, :name, :description, :frequency, :is_active, :category_id, :department_id,
                     :designation_id, :weight, :min_score, :max_score, :sort_order, :appraisal_type,
                     :competency_type, :default_target, :measure_type, :direction, SYSUTCDATETIME(), :user_id
                     {extra_vals})
                """,
                {**payload, "kind": kind, "code": _unique_code(service, kind, name, department_id, None)},
            )
        )
    if kind in {"kpi", "competency"}:
        _save_designations(service, config_id, designation_ids)
    return warning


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
    from trishul_api.modules.hr.performance.hierarchy import kpi_visible

    kpa_active = {}
    kra_active = {}
    from trishul_api.modules.hr.performance.kpa import schema_ready as kpa_schema_ready_for_kpis

    if kpa_schema_ready_for_kpis(service):
        for row in service._rows("SELECT id, kra_id, is_active FROM hr.performance_kpa"):
            kpa_active[int(row["id"])] = row.get("isActive")
        for row in service._rows("SELECT id, is_active FROM hr.performance_kra"):
            kra_active[int(row["id"])] = row.get("isActive")
        kpis = [
            row
            for row in kpis
            if kpi_visible(
                kra_active.get(int(row.get("kraId") or 0), False),
                kpa_active.get(int(row.get("kpaId") or 0), False),
                row.get("isActive"),
            )
        ]
    competencies = [row for row in items if row.get("kind") == "competency" and _applies(row, department_id, designation_id)]
    kras: list[dict[str, Any]] = []
    from trishul_api.modules.hr.performance.kra import schema_ready as kra_schema_ready

    if kra_schema_ready(service):
        assigned = service._rows(
            """
            SELECT k.id, k.code, k.name, k.department_id, k.weight, k.is_active,
                   k.perspective_code, k.perspective_name
            FROM hr.performance_kra k
            WHERE k.is_active=1
              AND (k.department_id=:department_id OR k.department_id IS NULL OR :department_id IS NULL)
            ORDER BY k.name
            """,
            {"department_id": department_id},
        )
        mapped = {}
        for row in service._rows(
            """
            SELECT kra_id, designation_id
            FROM hr.performance_kra_designation
            """
        ):
            mapped.setdefault(int(row["kraId"]), []).append(int(row["designationId"]))
        for row in assigned:
            designation_ids = mapped.get(int(row["id"]), [])
            if designation_ids and designation_id and int(designation_id) not in designation_ids:
                continue
            row["designationIds"] = designation_ids
            from trishul_api.modules.hr.performance.kra import mapped_perspective

            mapped_view = mapped_perspective(service, int(row["id"]))
            row["perspectiveCode"] = mapped_view.get("perspectiveCode") or row.get("perspectiveCode")
            row["perspectiveName"] = mapped_view.get("perspectiveName") or row.get("perspectiveName")
            kras.append(row)
    kpas: list[dict[str, Any]] = []
    from trishul_api.modules.hr.performance.kpa import schema_ready as kpa_schema_ready

    if kpa_schema_ready(service):
        assigned_kpas = service._rows(
            """
            SELECT p.id, p.code, p.name, p.kra_id, p.department_id, p.is_active,
                   kra.name AS kra_name, kra.weight AS kra_weight,
                   kra.perspective_code, kra.perspective_name
            FROM hr.performance_kpa p
            JOIN hr.performance_kra kra ON kra.id = p.kra_id
            WHERE p.is_active=1 AND kra.is_active=1
              AND (p.department_id=:department_id OR p.department_id IS NULL OR :department_id IS NULL)
            ORDER BY kra.name, p.name
            """,
            {"department_id": department_id},
        )
        kpa_mapped: dict[int, list[int]] = {}
        for row in service._rows("SELECT kpa_id, designation_id FROM hr.performance_kpa_designation"):
            kpa_mapped.setdefault(int(row["kpaId"]), []).append(int(row["designationId"]))
        kra_ids = {int(row["id"]) for row in kras}
        for row in assigned_kpas:
            if kra_ids and int(row["kraId"]) not in kra_ids:
                continue
            designation_ids = kpa_mapped.get(int(row["id"]), [])
            if designation_ids and designation_id and int(designation_id) not in designation_ids:
                continue
            mapped_kpis = [
                item for item in kpis
                if int(item.get("kpaId") or 0) == int(row["id"]) and item.get("isActive") is not False
            ]
            row["designationIds"] = designation_ids
            row["kpiWeightTotal"] = round(sum(float(item.get("weight") or 0) for item in mapped_kpis), 2)
            from trishul_api.modules.hr.performance.kra import mapped_perspective

            mapped_view = mapped_perspective(service, int(row["kraId"]))
            row["perspectiveCode"] = mapped_view.get("perspectiveCode") or row.get("perspectiveCode")
            row["perspectiveName"] = mapped_view.get("perspectiveName") or row.get("perspectiveName")
            kpas.append(row)
    weights = resolve_weights(service, appraisal_type, department_id, designation_id, cycle_id, member_id)
    return {
        "employee": employee,
        "departmentId": department_id,
        "designationId": designation_id,
        "appraisalType": appraisal_type,
        "categories": categories,
        "kras": kras,
        "kpas": kpas,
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
    kra = None
    from trishul_api.modules.hr.performance.kra import schema_ready as kra_schema_ready

    if kra_schema_ready(service) and category_name:
        kra = service._one(
            """
            SELECT id, name, department_id, is_active
            FROM hr.performance_kra
            WHERE name=:name AND (department_id=:department_id OR department_id IS NULL)
            ORDER BY CASE WHEN department_id IS NULL THEN 1 ELSE 0 END
            """,
            {"name": category_name, "department_id": scope.get("departmentId")},
        )
        if kra and kra.get("isActive") in (False, 0):
            raise ApiError("Choose an active KRA.")
    category = service._one(
        """
        SELECT id, name, department_id
        FROM hr.performance_rating_config
        WHERE kind=N'category' AND is_active=1 AND name=:name
          AND (department_id IS NULL OR department_id=:department_id)
        """,
        {"name": category_name, "department_id": scope.get("departmentId")},
    )
    if not kra and not category:
        raise ApiError("Choose a KRA that applies to the employee's department.")
    kpis = body.get("kpis") or []
    from trishul_api.modules.hr.performance.kpa import schema_ready as kpa_schema_ready

    selected_kpa = None
    if kpa_schema_ready(service):
        kpa_id = int(body["kpaId"]) if body.get("kpaId") else 0
        from trishul_api.modules.hr.performance.kra import mapped_perspective

        if kpa_id:
            selected_kpa = service._one(
                """
                SELECT p.id, p.name, p.kra_id, p.department_id, p.is_active, kra.name AS kra_name,
                       kra.is_active AS kra_is_active, kra.perspective_code, kra.perspective_name
                FROM hr.performance_kpa p
                JOIN hr.performance_kra kra ON kra.id = p.kra_id
                WHERE p.id=:id
                """,
                {"id": kpa_id},
            )
            from trishul_api.modules.hr.performance.hierarchy import kpa_visible

            if not selected_kpa or not kpa_visible(selected_kpa.get("kraIsActive"), selected_kpa.get("isActive")):
                raise ApiError("Choose an active KPA under an active KRA.")
            if kra and int(selected_kpa["kraId"]) != int(kra["id"]):
                raise ApiError("Choose a KPA that belongs to the selected KRA.")
            if not kra and str(selected_kpa.get("kraName") or "") != category_name:
                raise ApiError("Choose a KPA that belongs to the selected KRA.")
            if selected_kpa.get("departmentId") and scope.get("departmentId") and int(selected_kpa["departmentId"]) != int(scope["departmentId"]):
                raise ApiError("Choose a KPA that applies to the employee's department.")
            mapped_designations = [
                int(row["designationId"])
                for row in service._rows(
                    "SELECT designation_id FROM hr.performance_kpa_designation WHERE kpa_id=:id",
                    {"id": kpa_id},
                )
            ]
            if mapped_designations and scope.get("designationId") and int(scope["designationId"]) not in mapped_designations:
                raise ApiError("Choose a KPA that applies to the employee's designation.")
            _assert_unique_kpa_goal(service, member_id, kpa_id, body.get("id"))
            mapped_view = mapped_perspective(service, int(selected_kpa["kraId"]))
            perspective_name = str(mapped_view.get("perspectiveName") or "").strip()
            if not perspective_name:
                raise ApiError("This KPA has no Balanced Scorecard Perspective mapping. Map the parent KRA on KRA Master.")
            body["perspective"] = perspective_name
        elif kra:
            mapped_view = mapped_perspective(service, int(kra["id"]))
            perspective_name = str(mapped_view.get("perspectiveName") or "").strip()
            if not perspective_name:
                raise ApiError("This KRA has no Balanced Scorecard Perspective mapping. Map the KRA on KRA Master.")
            body["perspective"] = perspective_name
            existing = service._one(
                """
                SELECT TOP 1 id FROM hr.performance_goal_assignment
                WHERE cycle_employee_id=:member_id AND category=:category AND id <> ISNULL(:id, 0)
                """,
                {"member_id": member_id, "category": category_name, "id": int(body["id"]) if body.get("id") else 0},
            )
            if existing:
                raise ApiError("This KRA is already assigned. Open that goal and save to update it.")
        else:
            raise ApiError("Choose a KPA that applies to the selected KRA.")
    library = service._rows(
        """
        SELECT c.id, c.code, c.name, c.description, c.department_id, c.kpa_id, c.kra_id, c.weight,
               c.measure_type, c.direction, c.tracking_mechanism, c.default_target, c.is_active
        FROM hr.performance_rating_config c
        WHERE c.kind=N'kpi' AND c.is_active=1
        """
    ) if kpa_schema_ready(service) else service._rows(
        """
        SELECT c.id, c.name, c.description, c.department_id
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
        if selected_kpa:
            raise ApiError("Choose KPIs mapped to the selected KPA.")
        return
    allowed = {str(row["name"]).strip().lower(): row for row in applicable}
    for kpi in kpis:
        name = str(kpi.get("name") or "").strip()
        match = allowed.get(name.lower())
        library_id = kpi.get("libraryKpiId") or kpi.get("libraryId")
        if selected_kpa and not library_id:
            raise ApiError("Choose a KPI from KPI Master.")
        if library_id:
            match = next((row for row in applicable if int(row["id"]) == int(library_id)), None)
        if not match:
            raise ApiError("Choose KPIs that apply to the employee's department and designation.")
        kpi["libraryKpiId"] = match["id"]
        if selected_kpa and int(match.get("kpaId") or 0) != int(selected_kpa["id"]):
            raise ApiError("Choose KPIs mapped to the selected KPA.")
        if not selected_kpa and kra and (match.get("kpaId") or int(match.get("kraId") or 0) != int(kra["id"])):
            raise ApiError("Choose KPIs mapped directly to the selected KRA.")
        if match.get("isActive") is False:
            raise ApiError("Choose an active KPI from KPI Master.")
        if selected_kpa:
            from trishul_api.modules.hr.performance.hierarchy import require_active_kpi

            require_active_kpi(service, int(match["id"]))
        elif kra:
            from trishul_api.modules.hr.performance.hierarchy import kpi_visible_without_kpa, parent_active

            kra_flag = service._one("SELECT is_active FROM hr.performance_kra WHERE id=:id", {"id": int(kra["id"])})
            if not kra_flag or not kpi_visible_without_kpa(kra_flag.get("isActive"), match.get("isActive")):
                raise ApiError("Choose an active KPI under an active KRA.")
            if not parent_active(kra_flag.get("isActive")):
                raise ApiError("Choose an active KRA.")
        if not name:
            kpi["name"] = match.get("description") or match["name"]
        kpi["measureType"] = match.get("measureType") or "Percentage"
        kpi["direction"] = match.get("direction") or "Higher is Better"
        if match.get("weight") is not None:
            kpi["weightage"] = match.get("weight")
        kpi["trackingMechanism"] = match.get("trackingMechanism")
        _validate_kpi_target(kpi)
    if selected_kpa or kra:
        seen: set[int] = set()
        total = 0.0
        for kpi in kpis:
            library_id = int(kpi.get("libraryKpiId") or 0)
            if library_id in seen:
                raise ApiError("Each mapped KPI can be assigned only once on this goal.")
            if library_id:
                seen.add(library_id)
            total += float(kpi.get("weightage") or 0)
        if total <= 0:
            raise ApiError("Enter the goal weightage.")
        if total > 100.01:
            raise ApiError("KPI weightages under this KPA cannot exceed 100%.")
        body["weightage"] = round(total, 2)
        other = service._one(
            """
            SELECT ISNULL(SUM(weightage), 0) AS total
            FROM hr.performance_goal_assignment
            WHERE cycle_employee_id=:member_id AND id <> ISNULL(:id, 0)
            """,
            {"member_id": member_id, "id": int(body["id"]) if body.get("id") else 0},
        )
        allocated = float((other or {}).get("total") or 0) + float(body["weightage"])
        if allocated > 100.01:
            raise ApiError(f"Goal weightage cannot exceed 100%. Current total would be {round(allocated, 2)}%.")


def _validate_kpi_target(kpi: dict[str, Any]) -> None:
    target = str(kpi.get("targetText") or kpi.get("target") or "").strip()
    measure = str(kpi.get("measureType") or "Percentage")
    if not target:
        raise ApiError("Enter the employee target for each KPI.")
    if measure == "Yes/No":
        if target.lower() not in {"yes", "no"}:
            raise ApiError("Enter Yes or No for this KPI target.")
        return
    cleaned = target.replace("%", "").replace(",", "").strip()
    try:
        number = float(cleaned)
    except ValueError as exc:
        raise ApiError(f"Enter a numeric target for {measure}.") from exc
    if measure == "Percentage" and (number < 0 or number > 100):
        raise ApiError("Percentage target must be between 0 and 100.")
    direction = str(kpi.get("direction") or "Higher is Better")
    if direction in {"Higher is Better", "Lower is Better", "Exact Target"} and number < 0:
        raise ApiError("Enter a target of zero or greater for this KPI.")


def _assert_unique_kpa_goal(service: Any, member_id: int, kpa_id: int, assignment_id: Any) -> None:
    current_id = int(assignment_id) if assignment_id else 0
    rows = service._rows(
        """
        SELECT DISTINCT a.id
        FROM hr.performance_goal_assignment a
        JOIN hr.performance_goal_kpi k ON k.assignment_id = a.id
        JOIN hr.performance_rating_config c ON c.id = k.library_kpi_id
        WHERE a.cycle_employee_id=:member_id
          AND c.kpa_id=:kpa_id
          AND a.id <> :assignment_id
        """,
        {"member_id": member_id, "kpa_id": kpa_id, "assignment_id": current_id},
    )
    if rows:
        raise ApiError("This KPA is already assigned. Open that goal and save to update it.")


def enrich_assigned_goals(service: Any, goals: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from trishul_api.modules.hr.performance.kpa import schema_ready as kpa_schema_ready

    if not goals or not kpa_schema_ready(service):
        return goals
    library = {
        int(row["id"]): row
        for row in service._rows(
            """
            SELECT c.id, c.kpa_id, c.kra_id, c.tracking_mechanism, c.weight,
                   kpa.name AS kpa_name, kra.name AS kra_name, kra.weight AS kra_weight
            FROM hr.performance_rating_config c
            LEFT JOIN hr.performance_kpa kpa ON kpa.id = c.kpa_id
            LEFT JOIN hr.performance_kra kra ON kra.id = ISNULL(c.kra_id, kpa.kra_id)
            WHERE c.kind=N'kpi'
            """
        )
    }
    for goal in goals:
        kpa_ids: list[int] = []
        kra_weight = None
        for kpi in goal.get("kpis") or []:
            lib = library.get(int(kpi.get("libraryKpiId") or 0))
            if not lib:
                continue
            kpi["trackingMechanism"] = lib.get("trackingMechanism")
            kpi["kpaId"] = lib.get("kpaId")
            kpi["kpaName"] = lib.get("kpaName")
            if lib.get("kraWeight") is not None:
                kra_weight = lib.get("kraWeight")
            if lib.get("kpaId"):
                kpa_ids.append(int(lib["kpaId"]))
        unique = sorted(set(kpa_ids))
        goal["kraWeight"] = kra_weight
        if len(unique) == 1:
            goal["kpaId"] = unique[0]
            goal["kpaName"] = next(
                (kpi.get("kpaName") for kpi in goal.get("kpis") or [] if int(kpi.get("kpaId") or 0) == unique[0]),
                None,
            )
            goal["kpaWeight"] = round(sum(float(kpi.get("weightage") or 0) for kpi in goal.get("kpis") or []), 2)
        else:
            goal["kpaId"] = None
            goal["kpaName"] = None
            goal["kpaWeight"] = None
    return goals
