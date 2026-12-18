"""Employee separation routes. Scope is enforced in the service."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query

from trishul_api.auth import CurrentUserDep, DbSession
from trishul_api.modules.hr.separation.service import SeparationService

router = APIRouter(prefix="/hr/separation", tags=["separation"])


def get_service(db: DbSession) -> SeparationService:
    return SeparationService(db)


Service = Annotated[SeparationService, Depends(get_service)]


def _match(row: dict[str, Any], search: str | None, department: str | None, separation_type: str | None, status: str | None) -> bool:
    if search:
        haystack = f"{row.get('employeeCode') or ''} {row.get('fullName') or ''}".lower()
        if search.lower() not in haystack:
            return False
    if department and department != "All" and row.get("departmentName") != department:
        return False
    if separation_type and separation_type != "All" and row.get("separationType") != separation_type:
        return False
    if status and status != "All" and row.get("status") != status:
        return False
    return True


@router.get("")
def list_requests(
    actor: CurrentUserDep,
    service: Service,
    mine: Annotated[int, Query()] = 0,
    search: Annotated[str | None, Query()] = None,
    department: Annotated[str | None, Query()] = None,
    separation_type: Annotated[str | None, Query(alias="separationType")] = None,
    status: Annotated[str | None, Query()] = None,
    tab: Annotated[str | None, Query()] = None,
) -> dict[str, Any]:
    summary = service.summary(actor, bool(mine))
    items = summary["items"]
    if tab == "approvals":
        items = [row for row in items if row.get("canDecide")]
    elif tab == "clearance":
        items = [row for row in items if row.get("status") == "Exit Clearance"]
    elif tab == "settlement":
        items = [row for row in items if row.get("status") == "F&F Settlement"]
    elif tab == "completed":
        items = [row for row in items if row.get("status") == "Completed"]
    items = [row for row in items if _match(row, search, department, separation_type, status)]
    departments = sorted({row.get("departmentName") for row in summary["items"] if row.get("departmentName")})
    return {**summary, "items": items, "departments": departments}


@router.get("/{request_id}")
def detail(request_id: int, actor: CurrentUserDep, service: Service) -> dict[str, Any]:
    return service.detail(actor, request_id)


@router.post("")
def submit(body: dict[str, Any], actor: CurrentUserDep, service: Service) -> dict[str, Any]:
    return service.submit(actor, body)


@router.put("/{request_id}")
def update(request_id: int, body: dict[str, Any], actor: CurrentUserDep, service: Service) -> dict[str, Any]:
    return service.update(actor, request_id, body)


@router.post("/{request_id}/decision")
def decide(request_id: int, body: dict[str, Any], actor: CurrentUserDep, service: Service) -> dict[str, Any]:
    return service.decide(actor, request_id, body)


@router.post("/{request_id}/withdraw")
def withdraw(request_id: int, body: dict[str, Any], actor: CurrentUserDep, service: Service) -> dict[str, Any]:
    return service.withdraw(actor, request_id, body)


@router.post("/{request_id}/remind")
def remind(request_id: int, actor: CurrentUserDep, service: Service) -> dict[str, Any]:
    return service.remind(actor, request_id)


@router.post("/{request_id}/settlement")
def settle(request_id: int, body: dict[str, Any], actor: CurrentUserDep, service: Service) -> dict[str, Any]:
    return service.settle(actor, request_id, body)


@router.post("/{request_id}/complete")
def complete(request_id: int, actor: CurrentUserDep, service: Service) -> dict[str, Any]:
    return service.complete(actor, request_id)


@router.post("/clearance/{task_id}")
def clearance(task_id: int, body: dict[str, Any], actor: CurrentUserDep, service: Service) -> dict[str, Any]:
    return service.update_clearance(actor, task_id, body)
