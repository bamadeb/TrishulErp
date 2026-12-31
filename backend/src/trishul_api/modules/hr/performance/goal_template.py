"""Designation Goal Templates. Reuses existing KRA, KPA, and KPI masters."""

from __future__ import annotations

from datetime import date
from typing import Any

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import ApiError, Forbidden, NotFound
from trishul_api.modules.hr.performance.kra import _as_date, _need_view, _user_id, mapped_perspective
from trishul_api.modules.hr.performance.masters import employee_scope, resolve_weights

STATUSES = ("Draft", "Active", "Inactive")
APPRAISAL_TYPES = ("Quarterly", "Annual")
SCORING_METHODS = ("fixed_slabs", "percent_slabs", "prorata", "target_achievement", "manual")
TEMPLATE_PERFORMANCE_WEIGHT = 80.0
TEMPLATE_BEHAVIOUR_WEIGHT = 20.0


def _need_configure(actor: CurrentUser) -> None:
    if not actor.can("hr.performance.configure"):
        raise Forbidden("Only HR can change Goal Templates.")


def schema_ready(service: Any) -> bool:
    row = service._one("SELECT OBJECT_ID(N'hr.performance_goal_template', N'U') AS table_id")
    return bool(row and row.get("tableId"))


def require_schema(service: Any) -> None:
    if not schema_ready(service):
        raise ApiError("Apply the Goal Template database script before using Goal Template Management.")


def _next_code(service: Any) -> str:
    row = service._one(
        """
        SELECT ISNULL(MAX(TRY_CONVERT(INT, SUBSTRING(code, 5, 10))), 0) AS last_number
        FROM hr.performance_goal_template
        WHERE code LIKE N'DGT-%'
        """
    )
    return f"DGT-{int((row or {}).get('lastNumber') or 0) + 1:04d}"


def allocation_for(service: Any, department_id: int | None, designation_id: int | None, appraisal_type: str | None = None) -> dict[str, Any]:
    resolved = resolve_weights(service, appraisal_type, department_id, designation_id)
    items = list(resolved.get("items") or [])
    organisation_performance = _component(items, ("GOAL", "PERFORMANCE"), ("goal", "performance"))
    organisation_behaviour = _component(items, ("BEHAVIOUR", "BEHAVIOR"), ("behaviour", "behavior"))
    payload = {
        "source": resolved.get("source"),
        "items": items,
        "performanceWeight": TEMPLATE_PERFORMANCE_WEIGHT,
        "behaviourWeight": TEMPLATE_BEHAVIOUR_WEIGHT,
        "totalWeight": TEMPLATE_PERFORMANCE_WEIGHT + TEMPLATE_BEHAVIOUR_WEIGHT,
        "organisationPerformanceWeight": organisation_performance,
        "organisationBehaviourWeight": organisation_behaviour,
    }
    if department_id and designation_id:
        payload["masters"] = builder_masters(service, int(department_id), int(designation_id))
    return payload


def builder_masters(service: Any, department_id: int, designation_id: int) -> dict[str, Any]:
    kras = [
        row
        for row in service._rows(
            """
            SELECT id, code, name, department_id, weight, is_active
            FROM hr.performance_kra
            WHERE department_id=:department_id OR department_id IS NULL
            ORDER BY name
            """,
            {"department_id": department_id},
        )
        if row.get("isActive") is True or row.get("isActive") == 1
    ]
    kpas = [
        row
        for row in service._rows(
            """
            SELECT p.id, p.code, p.name, p.kra_id, p.department_id, p.weight, p.is_active, kra.is_active AS kra_is_active
            FROM hr.performance_kpa p
            JOIN hr.performance_kra kra ON kra.id = p.kra_id
            WHERE p.department_id=:department_id OR p.department_id IS NULL
            ORDER BY p.name
            """,
            {"department_id": department_id},
        )
        if (row.get("isActive") is True or row.get("isActive") == 1) and (row.get("kraIsActive") is True or row.get("kraIsActive") == 1)
    ]
    active_kra_ids = {int(row["id"]) for row in kras}
    active_kpa_ids = {int(row["id"]) for row in kpas}
    kpis = []
    for row in service._rows(
        """
        SELECT id, code, name, description, kra_id, kpa_id, department_id, is_active, weight,
               measure_type, direction, tracking_mechanism, default_target
        FROM hr.performance_rating_config
        WHERE kind=N'kpi' AND (department_id=:department_id OR department_id IS NULL)
        ORDER BY name
        """,
        {"department_id": department_id},
    ):
        if not (row.get("isActive") is True or row.get("isActive") == 1):
            continue
        kpa_id = int(row.get("kpaId") or 0)
        kra_id = int(row.get("kraId") or 0)
        if kpa_id:
            if kpa_id in active_kpa_ids:
                kpis.append(row)
            continue
        if kra_id and kra_id in active_kra_ids:
            kpis.append(row)
    competencies = [
        row
        for row in service._rows(
            """
            SELECT id, code, name, weight, department_id, is_active, competency_type
            FROM hr.performance_rating_config
            WHERE kind=N'competency' AND (department_id=:department_id OR department_id IS NULL)
            ORDER BY name
            """,
            {"department_id": department_id},
        )
        if row.get("isActive") is True or row.get("isActive") == 1
    ]
    messages = []
    if not kras:
        messages.append("No active KRA is available for this department. Configure KRA Master before creating the template.")
    if not kpis:
        messages.append("No active KPI is available under an active KRA for this department. Configure KRA Master and KPI Master before creating the template.")
    if not competencies:
        messages.append("No active behavioural assessment record is available. Configure Behavioural Assessment Master before publishing.")
    return {
        "kras": kras,
        "kpas": kpas,
        "kpis": kpis,
        "competencies": competencies,
        "messages": messages,
        "kraMasterPath": "/hr/performance/kras",
        "kpaMasterPath": "/hr/performance/kras",
        "kpiMasterPath": "/hr/performance/kpis",
        "behaviourMasterPath": "/hr/performance/settings",
    }


def _component(items: list[dict[str, Any]], codes: tuple[str, ...], names: tuple[str, ...]) -> float:
    for item in items:
        code = str(item.get("code") or "").upper()
        name = str(item.get("name") or "").lower()
        if code in codes or any(token in name for token in names):
            return round(float(item.get("weight") or 0), 2)
    return 0.0


def _kra_kpis(kra: dict[str, Any]) -> list[dict[str, Any]]:
    rows = list(kra.get("kpis") or [])
    for kpa in kra.get("kpas") or []:
        rows.extend(kpa.get("kpis") or [])
    return rows


def validate_template_weights(allocation: dict[str, Any], kras: list[dict[str, Any]], behaviours: list[dict[str, Any]] | None = None) -> None:
    performance = float(allocation.get("performanceWeight") or TEMPLATE_PERFORMANCE_WEIGHT)
    behaviour = float(allocation.get("behaviourWeight") or TEMPLATE_BEHAVIOUR_WEIGHT)
    if abs(performance - TEMPLATE_PERFORMANCE_WEIGHT) > 0.01 or abs(behaviour - TEMPLATE_BEHAVIOUR_WEIGHT) > 0.01:
        raise ApiError("Employee Performance must total 80 marks and Behavioural Assessment must total 20 marks.")
    kra_total = round(sum(float(item.get("weight") or 0) for item in kras), 2)
    if abs(kra_total - performance) > 0.01:
        raise ApiError(f"Template KRA weightage must equal Employee Performance of {performance:.0f}. Current total is {kra_total}.")
    kpi_sum = 0.0
    for kra in kras:
        kpi_total = round(sum(float(item.get("weight") or 0) for item in _kra_kpis(kra)), 2)
        if kpi_total <= 0:
            raise ApiError("Add KPI weightage under each KRA.")
        if abs(kpi_total - float(kra.get("weight") or 0)) > 0.01:
            raise ApiError(f"KPI weightage under {kra.get('kraName') or 'the selected KRA'} must equal the KRA weightage of {kra.get('weight')}. Current total is {kpi_total}.")
        kpi_sum += kpi_total
    if abs(kpi_sum - performance) > 0.01:
        raise ApiError(f"Template KPI weightage must equal Employee Performance of {performance:.0f}. Current total is {round(kpi_sum, 2)}.")
    behaviour_total = round(sum(float(item.get("weight") or 0) for item in behaviours or []), 2)
    if behaviours is not None and abs(behaviour_total - behaviour) > 0.01:
        raise ApiError(f"Behavioural Assessment must total {behaviour:.0f}. Current total is {behaviour_total}.")


def validate_kpi_scoring(kpi: dict[str, Any]) -> None:
    method = str(kpi.get("scoringMethod") or "").strip()
    if method not in SCORING_METHODS:
        raise ApiError(f"Choose a scoring method for {kpi.get('kpiName') or 'each KPI'}.")
    if method == "manual":
        return
    slabs = list(kpi.get("scoringSlabs") or [])
    if method in {"fixed_slabs", "percent_slabs", "target_achievement"} and not slabs:
        raise ApiError(f"Configure scoring slabs for {kpi.get('kpiName') or 'each KPI'}.")
    if method == "prorata" and kpi.get("prorataThreshold") in (None, ""):
        raise ApiError(f"Enter the pro-rata threshold for {kpi.get('kpiName') or 'each KPI'}.")
    quarters = kpi.get("quarterTargets") or {}
    if quarters:
        total = round(sum(float(quarters.get(key) or 0) for key in ("Q1", "Q2", "Q3", "Q4")), 2)
        if abs(total - 100) > 0.01:
            raise ApiError(f"Quarterly target distribution for {kpi.get('kpiName') or 'each KPI'} must total 100%. Current total is {total}%.")


def financial_years(service: Any) -> list[str]:
    from trishul_api.modules.hr.performance.quarters import financial_years as generated_years

    return generated_years(service)


def list_templates(service: Any, actor: CurrentUser, filters: dict[str, Any]) -> dict[str, Any]:
    _need_view(actor)
    employees = _active_employees(service)
    if not schema_ready(service):
        return {
            "items": [],
            "schemaReady": False,
            "financialYears": financial_years(service),
            "employees": employees,
            "message": "Apply the Goal Template database script before using Goal Template Management.",
        }
    appraisal_column = ", t.appraisal_type" if _column_ready(service, "hr.performance_goal_template", "appraisal_type") else ""
    rows = service._rows(
        f"""
        SELECT t.id, t.code, t.name, t.department_id, t.designation_id, t.financial_year, t.version_no,
               t.effective_from, t.effective_to, t.status, t.description, t.performance_weight, t.behaviour_weight,
               department.name AS department_name, designation.name AS designation_name{appraisal_column}
        FROM hr.performance_goal_template t
        JOIN hr.department department ON department.id = t.department_id
        JOIN hr.designation designation ON designation.id = t.designation_id
        ORDER BY t.code, t.version_no DESC
        """
    )
    search = str(filters.get("search") or "").strip().lower()
    department_id = int(filters["departmentId"]) if filters.get("departmentId") else 0
    designation_id = int(filters["designationId"]) if filters.get("designationId") else 0
    status = str(filters.get("status") or "").strip()
    financial_year = str(filters.get("financialYear") or "").strip()
    appraisal_type = str(filters.get("appraisalType") or "").strip()
    items = []
    for row in rows:
        if department_id and int(row["departmentId"]) != department_id:
            continue
        if designation_id and int(row["designationId"]) != designation_id:
            continue
        if status and str(row.get("status") or "") != status:
            continue
        if financial_year and str(row.get("financialYear") or "") != financial_year:
            continue
        row_type = str(row.get("appraisalType") or "Quarterly")
        if appraisal_type and appraisal_type not in {"", "All"} and row_type != appraisal_type:
            continue
        haystack = f"{row.get('code')} {row.get('name')} {row.get('departmentName')} {row.get('designationName')}".lower()
        if search and search not in haystack:
            continue
        row["employeeCount"] = _employee_count(service, int(row["departmentId"]), int(row["designationId"]))
        row["totalWeightage"] = _template_weight(service, int(row["id"]))
        counts = _template_counts(service, int(row["id"]))
        row["kraCount"] = counts["kraCount"]
        row["kpaCount"] = counts["kpaCount"]
        row["kpiCount"] = counts["kpiCount"]
        row["appraisalType"] = row.get("appraisalType") or "Quarterly"
        row["appliedFor"] = "Q1 – Q4 (Same Template)" if row["appraisalType"] == "Quarterly" else "Annual"
        items.append(row)
    return {"items": items, "schemaReady": True, "financialYears": financial_years(service), "employees": employees}


def get_template(service: Any, actor: CurrentUser, template_id: int) -> dict[str, Any]:
    _need_view(actor)
    require_schema(service)
    row = _template_row(service, template_id)
    row["kras"] = _template_tree(service, template_id)
    row["versions"] = service._rows(
        """
        SELECT id, code, version_no, status, effective_from, effective_to, updated_at, created_at
        FROM hr.performance_goal_template
        WHERE code=:code
        ORDER BY version_no DESC
        """,
        {"code": row["code"]},
    )
    row["allocation"] = allocation_for(service, int(row["departmentId"]), int(row["designationId"]))
    row["employeeCount"] = _employee_count(service, int(row["departmentId"]), int(row["designationId"]))
    row["employees"] = _employees(service, int(row["departmentId"]), int(row["designationId"]))
    row["totalWeightage"] = round(sum(float(item.get("weight") or 0) for item in row["kras"]), 2)
    row["appraisalType"] = row.get("appraisalType") or "Quarterly"
    row["appliedFor"] = "Q1 – Q4 (Same Template)" if row["appraisalType"] == "Quarterly" else "Annual"
    row["behaviours"] = _template_behaviours(service, template_id)
    return row


def save_template(service: Any, actor: CurrentUser, body: dict[str, Any]) -> dict[str, Any]:
    _need_configure(actor)
    require_schema(service)
    name = str(body.get("name") or "").strip()
    if not name:
        raise ApiError("Enter the template name.")
    department_id = int(body.get("departmentId") or 0)
    designation_id = int(body.get("designationId") or 0)
    if not department_id or not designation_id:
        raise ApiError("Choose the department and designation.")
    _assert_designation(service, department_id, designation_id)
    financial_year = str(body.get("financialYear") or "").strip()
    if not financial_year:
        raise ApiError("Enter the financial year.")
    effective_from = _as_date(body.get("effectiveFrom"), "Effective from", True)
    effective_to = _as_date(body.get("effectiveTo"), "Effective to", False)
    if effective_to and effective_from and effective_to < effective_from:
        raise ApiError("Effective to cannot be before effective from.")
    kras = list(body.get("kras") or [])
    if not kras:
        raise ApiError("Add at least one KRA to the template.")
    behaviours = list(body.get("behaviours") or [])
    allocation = allocation_for(service, department_id, designation_id)
    _validate_tree(service, department_id, designation_id, kras)
    _validate_behaviours(service, department_id, behaviours)
    validate_template_weights(allocation, kras, behaviours)
    appraisal_type = str(body.get("appraisalType") or "Quarterly")
    if appraisal_type not in APPRAISAL_TYPES:
        raise ApiError("Choose Quarterly or Annual.")
    current_id = int(body["id"]) if body.get("id") else 0
    current = _template_row(service, current_id) if current_id else None
    status = str(body.get("status") or (current or {}).get("status") or "Draft")
    if status not in STATUSES:
        raise ApiError("Choose Draft, Active, or Inactive.")
    code = str((current or {}).get("code") or body.get("code") or "").strip() or _next_code(service)
    version_no = int((current or {}).get("versionNo") or 1)
    if current and str(current.get("status")) == "Active":
        current_id = 0
        version_no = _next_version(service, code)
        status = "Draft"
    user_id = _user_id(actor)
    if current_id:
        service._exec(
            """
            UPDATE hr.performance_goal_template
            SET name=:name, department_id=:department_id, designation_id=:designation_id,
                financial_year=:financial_year, effective_from=:effective_from, effective_to=:effective_to,
                status=:status, description=:description, performance_weight=:performance_weight,
                behaviour_weight=:behaviour_weight, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
            WHERE id=:id
            """,
            {
                "id": current_id,
                "name": name,
                "department_id": department_id,
                "designation_id": designation_id,
                "financial_year": financial_year,
                "effective_from": effective_from,
                "effective_to": effective_to,
                "status": status,
                "description": str(body.get("description") or "").strip() or None,
                "performance_weight": allocation["performanceWeight"],
                "behaviour_weight": allocation["behaviourWeight"],
                "user_id": user_id,
            },
        )
        _clear_tree(service, current_id)
        template_id = current_id
    else:
        service._exec(
            """
            INSERT INTO hr.performance_goal_template
                (code, name, department_id, designation_id, financial_year, version_no, effective_from, effective_to,
                 status, description, performance_weight, behaviour_weight, source_template_id, created_by_user_id)
            VALUES
                (:code, :name, :department_id, :designation_id, :financial_year, :version_no, :effective_from, :effective_to,
                 :status, :description, :performance_weight, :behaviour_weight, :source_template_id, :user_id)
            """,
            {
                "code": code,
                "name": name,
                "department_id": department_id,
                "designation_id": designation_id,
                "financial_year": financial_year,
                "version_no": version_no,
                "effective_from": effective_from,
                "effective_to": effective_to,
                "status": status if status != "Active" else "Draft",
                "description": str(body.get("description") or "").strip() or None,
                "performance_weight": allocation["performanceWeight"],
                "behaviour_weight": allocation["behaviourWeight"],
                "source_template_id": int(current["id"]) if current else None,
                "user_id": user_id,
            },
        )
        created = service._one(
            "SELECT TOP 1 id FROM hr.performance_goal_template WHERE code=:code AND version_no=:version_no ORDER BY id DESC",
            {"code": code, "version_no": version_no},
        )
        template_id = int(created["id"])
    _save_tree(service, template_id, kras)
    _save_behaviours(service, template_id, behaviours)
    if _column_ready(service, "hr.performance_goal_template", "appraisal_type"):
        service._exec(
            "UPDATE hr.performance_goal_template SET appraisal_type=:appraisal_type WHERE id=:id",
            {"appraisal_type": appraisal_type, "id": template_id},
        )
    service._db.commit()
    return get_template(service, actor, template_id)


def set_template_status(service: Any, actor: CurrentUser, template_id: int, status: str) -> dict[str, Any]:
    _need_configure(actor)
    require_schema(service)
    if status not in STATUSES:
        raise ApiError("Choose Draft, Active, or Inactive.")
    row = _template_row(service, template_id)
    if status == "Active":
        tree = _template_tree(service, template_id)
        allocation = allocation_for(service, int(row["departmentId"]), int(row["designationId"]))
        validate_template_weights(allocation, tree, _template_behaviours(service, template_id))
        service._exec(
            """
            UPDATE hr.performance_goal_template
            SET status=N'Inactive', updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
            WHERE department_id=:department_id AND designation_id=:designation_id
              AND financial_year=:financial_year AND status=N'Active' AND id<>:id
            """,
            {
                "department_id": row["departmentId"],
                "designation_id": row["designationId"],
                "financial_year": row["financialYear"],
                "id": template_id,
                "user_id": _user_id(actor),
            },
        )
    service._exec(
        """
        UPDATE hr.performance_goal_template
        SET status=:status, updated_at=SYSUTCDATETIME(), updated_by_user_id=:user_id
        WHERE id=:id
        """,
        {"status": status, "user_id": _user_id(actor), "id": template_id},
    )
    service._db.commit()
    return get_template(service, actor, template_id)


def duplicate_template(service: Any, actor: CurrentUser, template_id: int) -> dict[str, Any]:
    _need_configure(actor)
    source = get_template(service, actor, template_id)
    return save_template(
        service,
        actor,
        {
            "name": f"{source['name']} copy",
            "departmentId": source["departmentId"],
            "designationId": source["designationId"],
            "financialYear": source["financialYear"],
            "effectiveFrom": source["effectiveFrom"],
            "effectiveTo": source.get("effectiveTo"),
            "description": source.get("description"),
            "status": "Draft",
            "appraisalType": source.get("appraisalType") or "Quarterly",
            "kras": source.get("kras") or [],
            "behaviours": source.get("behaviours") or [],
        },
    )


def applicable_template(service: Any, actor: CurrentUser, member_id: int) -> dict[str, Any]:
    _need_view(actor)
    if not schema_ready(service):
        return {"schemaReady": False, "template": None}
    member = service._one(
        """
        SELECT m.id, m.employee_id, m.cycle_id, c.financial_year, c.period_start, c.period_end, c.cycle_type
        FROM hr.performance_cycle_employee m
        JOIN hr.performance_cycle c ON c.id = m.cycle_id
        WHERE m.id=:id
        """,
        {"id": member_id},
    )
    if not member:
        raise NotFound("The appraisal assignment was not found.")
    scope = employee_scope(service, int(member["employeeId"]))
    row = service._one(
        """
        SELECT TOP 1 id
        FROM hr.performance_goal_template
        WHERE status=N'Active'
          AND department_id=:department_id
          AND designation_id=:designation_id
          AND financial_year=:financial_year
          AND effective_from <= :period_end
          AND (effective_to IS NULL OR effective_to >= :period_start)
        ORDER BY version_no DESC, id DESC
        """,
        {
            "department_id": scope.get("departmentId"),
            "designation_id": scope.get("designationId"),
            "financial_year": member.get("financialYear"),
            "period_start": member.get("periodStart"),
            "period_end": member.get("periodEnd"),
        },
    )
    if not row:
        return {"schemaReady": True, "template": None, "departmentId": scope.get("departmentId"), "designationId": scope.get("designationId")}
    template = get_template(service, actor, int(row["id"]))
    if int(template["designationId"]) != int(scope.get("designationId") or 0):
        raise ApiError("This template does not match the employee designation.")
    template["kras"] = _active_tree(service, template.get("kras") or [])
    return {"schemaReady": True, "template": template}


def apply_template(service: Any, actor: CurrentUser, member_id: int, body: dict[str, Any]) -> dict[str, Any]:
    _need_configure_or_manage(actor)
    require_schema(service)
    found = applicable_template(service, actor, member_id)
    template = found.get("template")
    if not template:
        raise ApiError("No active goal template matches this employee's department, designation, and financial year.")
    if not template.get("kras"):
        raise ApiError("The matching template has no active KRA, KPA and KPI structure.")
    member = service._one(
        """
        SELECT m.id, m.goal_status, c.period_start, c.period_end
        FROM hr.performance_cycle_employee m
        JOIN hr.performance_cycle c ON c.id = m.cycle_id
        WHERE m.id=:id
        """,
        {"id": member_id},
    )
    if str(member.get("goalStatus") or "") not in ("", "Draft", "Revision Requested"):
        raise ApiError("Published goals stay unchanged. Template updates apply only while goals are still in draft.")
    targets = {int(item.get("libraryKpiId") or 0): str(item.get("targetText") or "").strip() for item in body.get("kpis") or []}
    existing = service._rows(
        """
        SELECT DISTINCT c.kpa_id
        FROM hr.performance_goal_assignment a
        JOIN hr.performance_goal_kpi k ON k.assignment_id = a.id
        JOIN hr.performance_rating_config c ON c.id = k.library_kpi_id
        WHERE a.cycle_employee_id=:id AND c.kpa_id IS NOT NULL
        """,
        {"id": member_id},
    )
    assigned = {int(row["kpaId"]) for row in existing if row.get("kpaId")}
    from trishul_api.modules.hr.performance.service import save_assigned_goal

    created = []
    for kra in template.get("kras") or []:
        for kpa in kra.get("kpas") or []:
            if int(kpa["kpaId"]) in assigned:
                continue
            kpis = []
            for kpi in kpa.get("kpis") or []:
                library_id = int(kpi["libraryKpiId"])
                kpis.append(
                    {
                        "libraryKpiId": library_id,
                        "name": kpi.get("kpiName"),
                        "targetText": targets.get(library_id) or kpi.get("targetDefinition") or "",
                        "measureType": kpi.get("measureType"),
                        "direction": kpi.get("direction"),
                        "weightage": kpi.get("weight"),
                    }
                )
            save_assigned_goal(
                service,
                actor,
                member_id,
                {
                    "category": kra.get("kraName"),
                    "kpaId": kpa.get("kpaId"),
                    "name": kpa.get("kpaName"),
                    "description": template.get("name"),
                    "periodStart": str(member.get("periodStart") or "")[:10],
                    "dueOn": str(member.get("periodEnd") or "")[:10],
                    "weightage": kpa.get("weight") or kra.get("weight"),
                    "kpis": kpis,
                },
            )
            latest = service._one(
                "SELECT TOP 1 id FROM hr.performance_goal_assignment WHERE cycle_employee_id=:id ORDER BY id DESC",
                {"id": member_id},
            )
            if latest:
                _snapshot(service, int(latest["id"]), template, kra, kpa)
            created.append(kpa.get("kpaName"))
        direct = list(kra.get("kpis") or [])
        if direct:
            kpis = []
            for kpi in direct:
                library_id = int(kpi["libraryKpiId"])
                kpis.append(
                    {
                        "libraryKpiId": library_id,
                        "name": kpi.get("kpiName"),
                        "targetText": targets.get(library_id) or kpi.get("targetDefinition") or "",
                        "measureType": kpi.get("measureType"),
                        "direction": kpi.get("direction"),
                        "weightage": kpi.get("weight"),
                    }
                )
            save_assigned_goal(
                service,
                actor,
                member_id,
                {
                    "category": kra.get("kraName"),
                    "kraId": kra.get("kraId"),
                    "name": kra.get("kraName"),
                    "description": template.get("name"),
                    "periodStart": str(member.get("periodStart") or "")[:10],
                    "dueOn": str(member.get("periodEnd") or "")[:10],
                    "weightage": kra.get("weight"),
                    "kpis": kpis,
                },
            )
            latest = service._one(
                "SELECT TOP 1 id FROM hr.performance_goal_assignment WHERE cycle_employee_id=:id ORDER BY id DESC",
                {"id": member_id},
            )
            if latest:
                _snapshot(service, int(latest["id"]), template, kra, {"kpaId": None, "kpis": direct})
            created.append(kra.get("kraName"))
    service._db.commit()
    return {"created": created, "templateId": template["id"], "templateCode": template["code"], "versionNo": template["versionNo"]}


def assign_template(service: Any, actor: CurrentUser, template_id: int, body: dict[str, Any]) -> dict[str, Any]:
    _need_configure_or_manage(actor)
    require_schema(service)
    template = get_template(service, actor, template_id)
    if str(template.get("status")) != "Active":
        raise ApiError("Publish the template before assigning it to employees.")
    employee_ids = [int(item) for item in body.get("employeeIds") or [] if int(item or 0)]
    if not employee_ids:
        raise ApiError("Select the employees who should receive this template.")
    allowed = {int(item["id"]) for item in template.get("employees") or []}
    assigned = []
    skipped = []
    for employee_id in employee_ids:
        if employee_id not in allowed:
            skipped.append({"employeeId": employee_id, "reason": "The employee does not match the template department and designation."})
            continue
        member = service._one(
            """
            SELECT TOP 1 m.id
            FROM hr.performance_cycle_employee m
            JOIN hr.performance_cycle c ON c.id = m.cycle_id
            WHERE m.employee_id=:employee_id AND c.financial_year=:financial_year
            ORDER BY m.id DESC
            """,
            {"employee_id": employee_id, "financial_year": template.get("financialYear")},
        )
        if not member:
            skipped.append({"employeeId": employee_id, "reason": "No appraisal assignment exists for this employee in the template financial year."})
            continue
        try:
            result = apply_template(service, actor, int(member["id"]), body)
            assigned.append({"employeeId": employee_id, "memberId": member["id"], "created": result.get("created") or []})
        except ApiError as exc:
            skipped.append({"employeeId": employee_id, "reason": str(exc)})
    return {"templateId": template_id, "assigned": assigned, "skipped": skipped}


def _need_configure_or_manage(actor: CurrentUser) -> None:
    if not (actor.can("hr.performance.configure") or actor.can("hr.performance.manage")):
        raise Forbidden("Only HR can assign goals from a template.")


def _template_row(service: Any, template_id: int) -> dict[str, Any]:
    appraisal_column = ", t.appraisal_type" if _column_ready(service, "hr.performance_goal_template", "appraisal_type") else ""
    row = service._one(
        f"""
        SELECT t.id, t.code, t.name, t.department_id, t.designation_id, t.financial_year, t.version_no,
               t.effective_from, t.effective_to, t.status, t.description, t.performance_weight, t.behaviour_weight,
               department.name AS department_name, designation.name AS designation_name{appraisal_column}
        FROM hr.performance_goal_template t
        JOIN hr.department department ON department.id = t.department_id
        JOIN hr.designation designation ON designation.id = t.designation_id
        WHERE t.id=:id
        """,
        {"id": template_id},
    )
    if not row:
        raise NotFound("The goal template was not found.")
    return row


def _template_tree(service: Any, template_id: int) -> list[dict[str, Any]]:
    kras = service._rows(
        """
        SELECT tk.id, tk.kra_id, tk.weight, tk.perspective_code, tk.perspective_name, tk.sort_order,
               kra.code AS kra_code, kra.name AS kra_name
        FROM hr.performance_goal_template_kra tk
        JOIN hr.performance_kra kra ON kra.id = tk.kra_id
        WHERE tk.template_id=:id
        ORDER BY tk.sort_order, tk.id
        """,
        {"id": template_id},
    )
    for kra in kras:
        kra["kpas"] = service._rows(
            """
            SELECT tp.id, tp.kpa_id, tp.weight, tp.sort_order, kpa.code AS kpa_code, kpa.name AS kpa_name
            FROM hr.performance_goal_template_kpa tp
            JOIN hr.performance_kpa kpa ON kpa.id = tp.kpa_id
            WHERE tp.template_kra_id=:id
            ORDER BY tp.sort_order, tp.id
            """,
            {"id": kra["id"]},
        )
        for kpa in kra["kpas"]:
            kpa["kpis"] = _template_kpis(service, template_kpa_id=int(kpa["id"]))
        if _column_ready(service, "hr.performance_goal_template_kpi", "template_kra_id"):
            kra["kpis"] = _template_kpis(service, template_kra_id=int(kra["id"]), direct_only=True)
        else:
            kra["kpis"] = []
    return kras


def _template_kpis(service: Any, template_kpa_id: int | None = None, template_kra_id: int | None = None, direct_only: bool = False) -> list[dict[str, Any]]:
    scoring = _column_ready(service, "hr.performance_goal_template_kpi", "scoring_method")
    extra = ", ti.scoring_method, ti.scoring_slabs, ti.max_score, ti.quarter_targets, ti.remarks" if scoring else ""
    if template_kpa_id:
        where = "ti.template_kpa_id=:id"
        params = {"id": template_kpa_id}
    else:
        where = "ti.template_kra_id=:id AND ti.template_kpa_id IS NULL" if direct_only else "ti.template_kra_id=:id"
        params = {"id": template_kra_id}
    return service._rows(
        f"""
        SELECT ti.id, ti.library_kpi_id, ti.weight, ti.measure_type, ti.direction,
               ti.tracking_mechanism, ti.target_definition, ti.sort_order,
               kpi.code AS kpi_code, kpi.name AS kpi_name, kpi.description{extra}
        FROM hr.performance_goal_template_kpi ti
        JOIN hr.performance_rating_config kpi ON kpi.id = ti.library_kpi_id
        WHERE {where}
        ORDER BY ti.sort_order, ti.id
        """,
        params,
    )


def _active_tree(service: Any, kras: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from trishul_api.modules.hr.performance.hierarchy import kpi_visible, kpi_visible_without_kpa, kpa_visible, parent_active

    visible = []
    for kra in kras:
        kra_id = int(kra.get("kraId") or 0)
        master = service._one("SELECT is_active FROM hr.performance_kra WHERE id=:id", {"id": kra_id}) if kra_id else None
        if not master or not parent_active(master.get("isActive")):
            continue
        kpas = []
        for kpa in kra.get("kpas") or []:
            kpa_id = int(kpa.get("kpaId") or 0)
            parent = service._one("SELECT is_active FROM hr.performance_kpa WHERE id=:id", {"id": kpa_id}) if kpa_id else None
            if not parent or not kpa_visible(master.get("isActive"), parent.get("isActive")):
                continue
            kpis = []
            for kpi in kpa.get("kpis") or []:
                library_id = int(kpi.get("libraryKpiId") or 0)
                library = service._one(
                    "SELECT is_active FROM hr.performance_rating_config WHERE id=:id AND kind=N'kpi'",
                    {"id": library_id},
                ) if library_id else None
                if library and kpi_visible(master.get("isActive"), parent.get("isActive"), library.get("isActive")):
                    kpis.append(kpi)
            if kpis:
                kpas.append({**kpa, "kpis": kpis})
        direct = []
        for kpi in kra.get("kpis") or []:
            library_id = int(kpi.get("libraryKpiId") or 0)
            library = service._one(
                "SELECT is_active, kpa_id FROM hr.performance_rating_config WHERE id=:id AND kind=N'kpi'",
                {"id": library_id},
            ) if library_id else None
            if library and not library.get("kpaId") and kpi_visible_without_kpa(master.get("isActive"), library.get("isActive")):
                direct.append(kpi)
        if kpas or direct:
            visible.append({**kra, "kpas": kpas, "kpis": direct})
    return visible


def _validate_tree(service: Any, department_id: int, designation_id: int, kras: list[dict[str, Any]]) -> None:
    seen_kra: set[int] = set()
    seen_kpi: set[int] = set()
    for kra in kras:
        kra_id = int(kra.get("kraId") or 0)
        if not kra_id or kra_id in seen_kra:
            raise ApiError("Choose each KRA only once.")
        seen_kra.add(kra_id)
        from trishul_api.modules.hr.performance.hierarchy import require_active_kra, require_active_kpa

        master = require_active_kra(service, kra_id)
        if master.get("departmentId") and int(master["departmentId"]) != department_id:
            raise ApiError("Choose KRAs from the template department.")
        mapped = mapped_perspective(service, kra_id)
        kra["perspectiveCode"] = mapped.get("perspectiveCode")
        kra["perspectiveName"] = mapped.get("perspectiveName")
        kra["kraName"] = kra.get("kraName") or master.get("name")
        direct_kpis = list(kra.get("kpis") or [])
        kpas = list(kra.get("kpas") or [])
        if not direct_kpis and not kpas:
            raise ApiError("Add at least one KPI under each KRA.")
        for kpi in direct_kpis:
            _validate_kpi(service, kra_id, None, kpi, seen_kpi)
        for kpa in kpas:
            kpa_id = int(kpa.get("kpaId") or 0)
            parent = require_active_kpa(service, kpa_id)
            if int(parent["kraId"]) != kra_id:
                raise ApiError("Choose a KPA that belongs to the selected KRA.")
            kpis = list(kpa.get("kpis") or [])
            if not kpis:
                raise ApiError("Add at least one KPI under each KPA.")
            for kpi in kpis:
                _validate_kpi(service, kra_id, kpa_id, kpi, seen_kpi)


def _validate_kpi(service: Any, kra_id: int, kpa_id: int | None, kpi: dict[str, Any], seen_kpi: set[int]) -> None:
    from trishul_api.modules.hr.performance.hierarchy import flag_active, kpi_visible, kpi_visible_without_kpa, parent_active

    library_id = int(kpi.get("libraryKpiId") or 0)
    if not library_id or library_id in seen_kpi:
        raise ApiError("Choose each KPI only once in the template.")
    seen_kpi.add(library_id)
    library = service._one(
        """
        SELECT c.id, c.name, c.description, c.kpa_id, c.kra_id, c.is_active, c.weight,
               c.measure_type, c.direction, c.tracking_mechanism, c.default_target,
               p.is_active AS kpa_is_active, kra.is_active AS kra_is_active
        FROM hr.performance_rating_config c
        LEFT JOIN hr.performance_kpa p ON p.id = c.kpa_id
        LEFT JOIN hr.performance_kra kra ON kra.id = ISNULL(c.kra_id, p.kra_id)
        WHERE c.id=:id AND c.kind=N'kpi'
        """,
        {"id": library_id},
    )
    if not library:
        raise ApiError("Choose an existing KPI master record.")
    mapped_kpa = int(library.get("kpaId") or 0)
    mapped_kra = int(library.get("kraId") or 0)
    if kpa_id:
        if not kpi_visible(library.get("kraIsActive"), library.get("kpaIsActive"), library.get("isActive")):
            raise ApiError("Choose an active KPI under an active KRA and KPA.")
        if mapped_kpa != kpa_id:
            raise ApiError("Choose KPIs mapped to the selected KPA.")
    else:
        if mapped_kpa:
            raise ApiError("This KPI is mapped to a KPA. Select that KPA or choose a KPI mapped directly to the KRA.")
        if mapped_kra != kra_id:
            raise ApiError("Choose a KPI mapped to the selected KRA.")
        if not kpi_visible_without_kpa(library.get("kraIsActive"), library.get("isActive")):
            raise ApiError("Choose an active KPI under an active KRA.")
    if not parent_active(library.get("kraIsActive")) and mapped_kra:
        raise ApiError("Choose an active KPI under an active KRA.")
    if not flag_active(library.get("isActive")):
        raise ApiError("Choose an active KPI.")
    kpi["kpiName"] = kpi.get("kpiName") or library.get("description") or library.get("name")
    kpi["weight"] = kpi.get("weight") if kpi.get("weight") not in (None, "") else library.get("weight")
    kpi["measureType"] = kpi.get("measureType") or library.get("measureType") or "Percentage"
    kpi["direction"] = kpi.get("direction") or library.get("direction") or "Higher is Better"
    kpi["trackingMechanism"] = kpi.get("trackingMechanism") or library.get("trackingMechanism")
    kpi["targetDefinition"] = kpi.get("targetDefinition") or library.get("defaultTarget")
    validate_kpi_scoring(kpi)


def _validate_behaviours(service: Any, department_id: int, behaviours: list[dict[str, Any]]) -> None:
    if not behaviours:
        raise ApiError("Add behavioural assessment areas from the Behavioural Assessment Master.")
    seen: set[int] = set()
    for item in behaviours:
        competency_id = int(item.get("competencyId") or 0)
        if not competency_id or competency_id in seen:
            raise ApiError("Choose each behavioural assessment area only once.")
        seen.add(competency_id)
        row = service._one(
            """
            SELECT id, name, department_id, is_active
            FROM hr.performance_rating_config
            WHERE id=:id AND kind=N'competency'
            """,
            {"id": competency_id},
        )
        if not row or row.get("isActive") in (False, 0):
            raise ApiError("Choose an active behavioural assessment master record.")
        if row.get("departmentId") and int(row["departmentId"]) != department_id:
            raise ApiError("Choose behavioural assessment records from the template department.")
        item["name"] = item.get("name") or row.get("name")


def _save_tree(service: Any, template_id: int, kras: list[dict[str, Any]]) -> None:
    for kra_index, kra in enumerate(kras, start=1):
        service._exec(
            """
            INSERT INTO hr.performance_goal_template_kra
                (template_id, kra_id, weight, perspective_code, perspective_name, sort_order)
            VALUES (:template_id, :kra_id, :weight, :perspective_code, :perspective_name, :sort_order)
            """,
            {
                "template_id": template_id,
                "kra_id": int(kra["kraId"]),
                "weight": float(kra.get("weight") or 0),
                "perspective_code": kra.get("perspectiveCode"),
                "perspective_name": kra.get("perspectiveName"),
                "sort_order": kra_index,
            },
        )
        kra_row = service._one(
            "SELECT TOP 1 id FROM hr.performance_goal_template_kra WHERE template_id=:template_id AND kra_id=:kra_id ORDER BY id DESC",
            {"template_id": template_id, "kra_id": int(kra["kraId"])},
        )
        if kra.get("kpis"):
            if not _direct_kpi_schema(service):
                raise ApiError("Apply the Goal Template builder database script before saving KPIs mapped directly to a KRA.")
            _save_kpis(service, template_id, None, kra_row["id"], list(kra.get("kpis") or []))
        for kpa_index, kpa in enumerate(kra.get("kpas") or [], start=1):
            service._exec(
                """
                INSERT INTO hr.performance_goal_template_kpa (template_id, template_kra_id, kpa_id, weight, sort_order)
                VALUES (:template_id, :template_kra_id, :kpa_id, :weight, :sort_order)
                """,
                {
                    "template_id": template_id,
                    "template_kra_id": kra_row["id"],
                    "kpa_id": int(kpa["kpaId"]),
                    "weight": float(kpa.get("weight") or kra.get("weight") or 0),
                    "sort_order": kpa_index,
                },
            )
            kpa_row = service._one(
                "SELECT TOP 1 id FROM hr.performance_goal_template_kpa WHERE template_id=:template_id AND kpa_id=:kpa_id ORDER BY id DESC",
                {"template_id": template_id, "kpa_id": int(kpa["kpaId"])},
            )
            _save_kpis(service, template_id, int(kpa_row["id"]), int(kra_row["id"]), list(kpa.get("kpis") or []))


def _clear_tree(service: Any, template_id: int) -> None:
    service._exec("DELETE FROM hr.performance_goal_template_kpi WHERE template_id=:id", {"id": template_id})
    service._exec("DELETE FROM hr.performance_goal_template_kpa WHERE template_id=:id", {"id": template_id})
    service._exec("DELETE FROM hr.performance_goal_template_kra WHERE template_id=:id", {"id": template_id})
    table = service._one("SELECT OBJECT_ID(N'hr.performance_goal_template_behaviour', N'U') AS table_id")
    if table and table.get("tableId"):
        service._exec("DELETE FROM hr.performance_goal_template_behaviour WHERE template_id=:id", {"id": template_id})


def _snapshot(service: Any, assignment_id: int, template: dict[str, Any], kra: dict[str, Any], kpa: dict[str, Any]) -> None:
    for kpi in kpa.get("kpis") or []:
        service._exec(
            """
            INSERT INTO hr.performance_goal_template_snapshot
                (assignment_id, template_id, template_code, template_version, kra_id, kpa_id, library_kpi_id,
                 kpi_code, kpi_name, weight, measure_type, direction, tracking_mechanism, target_definition)
            VALUES
                (:assignment_id, :template_id, :template_code, :template_version, :kra_id, :kpa_id, :library_kpi_id,
                 :kpi_code, :kpi_name, :weight, :measure_type, :direction, :tracking_mechanism, :target_definition)
            """,
            {
                "assignment_id": assignment_id,
                "template_id": template["id"],
                "template_code": template["code"],
                "template_version": template["versionNo"],
                "kra_id": kra.get("kraId"),
                "kpa_id": kpa.get("kpaId"),
                "library_kpi_id": kpi.get("libraryKpiId"),
                "kpi_code": kpi.get("kpiCode"),
                "kpi_name": kpi.get("kpiName"),
                "weight": kpi.get("weight"),
                "measure_type": kpi.get("measureType"),
                "direction": kpi.get("direction"),
                "tracking_mechanism": kpi.get("trackingMechanism"),
                "target_definition": kpi.get("targetDefinition"),
            },
        )


def _employee_count(service: Any, department_id: int, designation_id: int) -> int:
    return len(_employees(service, department_id, designation_id))


def _employees(service: Any, department_id: int, designation_id: int) -> list[dict[str, Any]]:
    return [
        row
        for row in _active_employees(service)
        if int(row.get("departmentId") or 0) == department_id and int(row.get("designationId") or 0) == designation_id
    ]


def _active_employees(service: Any) -> list[dict[str, Any]]:
    return service._rows(
        """
        SELECT e.id, e.employee_code,
               LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N''))) AS name,
               e.department_id, e.designation_id,
               designation.name AS designation_name,
               department.name AS department_name
        FROM core.employee e
        LEFT JOIN hr.designation designation ON designation.id = e.designation_id
        LEFT JOIN hr.department department ON department.id = e.department_id
        WHERE e.is_active = 1
        ORDER BY e.first_name, e.last_name
        """
    )


def _column_ready(service: Any, table: str, column: str) -> bool:
    row = service._one("SELECT COL_LENGTH(:table_name, :column_name) AS length", {"table_name": table, "column_name": column})
    return bool(row and row.get("length"))


def _direct_kpi_schema(service: Any) -> bool:
    row = service._one("SELECT COLUMNPROPERTY(OBJECT_ID(N'hr.performance_goal_template_kpi'), N'template_kpa_id', 'AllowsNull') AS allows_null")
    return bool(row and row.get("allowsNull"))


def _save_kpis(service: Any, template_id: int, template_kpa_id: int | None, template_kra_id: int, kpis: list[dict[str, Any]]) -> None:
    scoring_ready = _column_ready(service, "hr.performance_goal_template_kpi", "scoring_method")
    kra_column = _column_ready(service, "hr.performance_goal_template_kpi", "template_kra_id")
    for kpi_index, kpi in enumerate(kpis, start=1):
        columns = ["template_id", "template_kpa_id", "library_kpi_id", "weight", "measure_type", "direction", "tracking_mechanism", "target_definition", "sort_order"]
        values = [":template_id", ":template_kpa_id", ":library_kpi_id", ":weight", ":measure_type", ":direction", ":tracking_mechanism", ":target_definition", ":sort_order"]
        params = {
            "template_id": template_id,
            "template_kpa_id": template_kpa_id,
            "library_kpi_id": int(kpi["libraryKpiId"]),
            "weight": float(kpi.get("weight") or 0),
            "measure_type": kpi.get("measureType"),
            "direction": kpi.get("direction"),
            "tracking_mechanism": kpi.get("trackingMechanism"),
            "target_definition": kpi.get("targetDefinition"),
            "sort_order": kpi_index,
        }
        if kra_column:
            columns.append("template_kra_id")
            values.append(":template_kra_id")
            params["template_kra_id"] = template_kra_id
        if scoring_ready:
            columns.extend(["scoring_method", "scoring_slabs", "max_score", "quarter_targets", "remarks"])
            values.extend([":scoring_method", ":scoring_slabs", ":max_score", ":quarter_targets", ":remarks"])
            params["scoring_method"] = kpi.get("scoringMethod")
            params["scoring_slabs"] = _json_text(kpi.get("scoringSlabs"))
            params["max_score"] = kpi.get("maxScore") if kpi.get("maxScore") not in (None, "") else kpi.get("weight")
            params["quarter_targets"] = _json_text(kpi.get("quarterTargets"))
            params["remarks"] = str(kpi.get("remarks") or "").strip() or None
        service._exec(
            f"INSERT INTO hr.performance_goal_template_kpi ({', '.join(columns)}) VALUES ({', '.join(values)})",
            params,
        )


def _json_text(value: Any) -> str | None:
    if value in (None, "", [], {}):
        return None
    if isinstance(value, str):
        return value
    import json

    return json.dumps(value)


def _template_counts(service: Any, template_id: int) -> dict[str, int]:
    kra = service._one("SELECT COUNT(*) AS n FROM hr.performance_goal_template_kra WHERE template_id=:id", {"id": template_id})
    kpa = service._one("SELECT COUNT(*) AS n FROM hr.performance_goal_template_kpa WHERE template_id=:id", {"id": template_id})
    kpi = service._one("SELECT COUNT(*) AS n FROM hr.performance_goal_template_kpi WHERE template_id=:id", {"id": template_id})
    return {"kraCount": int((kra or {}).get("n") or 0), "kpaCount": int((kpa or {}).get("n") or 0), "kpiCount": int((kpi or {}).get("n") or 0)}


def _template_behaviours(service: Any, template_id: int) -> list[dict[str, Any]]:
    if not service._one("SELECT OBJECT_ID(N'hr.performance_goal_template_behaviour', N'U') AS table_id").get("tableId"):
        return []
    return service._rows(
        """
        SELECT b.id, b.competency_id, b.weight, b.sort_order, c.name, c.code
        FROM hr.performance_goal_template_behaviour b
        JOIN hr.performance_rating_config c ON c.id = b.competency_id
        WHERE b.template_id=:id
        ORDER BY b.sort_order, b.id
        """,
        {"id": template_id},
    )


def _save_behaviours(service: Any, template_id: int, behaviours: list[dict[str, Any]]) -> None:
    if not service._one("SELECT OBJECT_ID(N'hr.performance_goal_template_behaviour', N'U') AS table_id").get("tableId"):
        raise ApiError("Apply the Goal Template builder database script before saving behavioural assessment rows.")
    service._exec("DELETE FROM hr.performance_goal_template_behaviour WHERE template_id=:id", {"id": template_id})
    for index, item in enumerate(behaviours, start=1):
        service._exec(
            """
            INSERT INTO hr.performance_goal_template_behaviour (template_id, competency_id, weight, sort_order)
            VALUES (:template_id, :competency_id, :weight, :sort_order)
            """,
            {
                "template_id": template_id,
                "competency_id": int(item["competencyId"]),
                "weight": float(item.get("weight") or 0),
                "sort_order": index,
            },
        )


def delete_template(service: Any, actor: CurrentUser, template_id: int) -> dict[str, Any]:
    _need_configure(actor)
    require_schema(service)
    row = _template_row(service, template_id)
    snapshots = service._one(
        "SELECT COUNT(*) AS n FROM hr.performance_goal_template_snapshot WHERE template_id=:id",
        {"id": template_id},
    )
    if int((snapshots or {}).get("n") or 0) > 0 or str(row.get("status")) == "Active":
        raise ApiError("This template has published or assigned appraisal records. Deactivate it instead of deleting.")
    _clear_tree(service, template_id)
    if service._one("SELECT OBJECT_ID(N'hr.performance_goal_template_behaviour', N'U') AS table_id").get("tableId"):
        service._exec("DELETE FROM hr.performance_goal_template_behaviour WHERE template_id=:id", {"id": template_id})
    service._exec("DELETE FROM hr.performance_goal_template WHERE id=:id", {"id": template_id})
    service._db.commit()
    return {"deleted": True, "id": template_id, "mastersPreserved": True}


def _template_weight(service: Any, template_id: int) -> float:
    row = service._one(
        "SELECT ISNULL(SUM(weight), 0) AS total FROM hr.performance_goal_template_kra WHERE template_id=:id",
        {"id": template_id},
    )
    return round(float((row or {}).get("total") or 0), 2)


def _assert_designation(service: Any, department_id: int, designation_id: int) -> None:
    row = service._one("SELECT id, department_id, is_active FROM hr.designation WHERE id=:id", {"id": designation_id})
    if not row or row.get("isActive") in (False, 0):
        raise ApiError("Choose an active designation from Organization Management.")
    if row.get("departmentId") and int(row["departmentId"]) != department_id:
        raise ApiError("Choose a designation that belongs to the selected department.")


def _next_version(service: Any, code: str) -> int:
    row = service._one(
        "SELECT ISNULL(MAX(version_no), 0) AS last_version FROM hr.performance_goal_template WHERE code=:code",
        {"code": code},
    )
    return int((row or {}).get("lastVersion") or 0) + 1
