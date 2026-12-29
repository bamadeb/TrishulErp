from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from fastapi.responses import PlainTextResponse

from trishul_api.auth import CurrentUserDep, DbSession, require_permission
from trishul_api.common.errors import NOT_FOUND_RESPONSE
from trishul_api.modules.hr.former_employees.schemas import (
    FormerEmployeeCounts,
    FormerEmployeeDetail,
    FormerEmployeePage,
    FormerEmployeeQuery,
    DepartmentHod,
    ExitHistoryItem,
    ManagerChoice,
    RehireDecision,
    RehireInitiate,
    RehireRequestDetail,
    RehireRequestPage,
    RehireRequestRow,
    RehireStatus,
)
from trishul_api.modules.hr.former_employees.service import FormerEmployeeService

router = APIRouter(prefix="/hr", tags=["former-employees"])

CAN_VIEW = Depends(require_permission("core.employee.view", "core.employee.manage"))
CAN_MANAGE = Depends(require_permission("core.employee.manage"))

EmployeeId = Annotated[int, Path(alias="employeeId")]
RequestId = Annotated[int, Path(alias="requestId")]


def get_service(db: DbSession) -> FormerEmployeeService:
    return FormerEmployeeService(db)


Service = Annotated[FormerEmployeeService, Depends(get_service)]


@router.get("/former-employees", summary="Former employees, filtered and paged", dependencies=[CAN_VIEW])
def list_former_employees(query: Annotated[FormerEmployeeQuery, Query()], service: Service) -> FormerEmployeePage:
    return service.list_former(query)


@router.get("/former-employees/counts", summary="Former employee KPI counts", dependencies=[CAN_VIEW])
def former_employee_counts(service: Service) -> FormerEmployeeCounts:
    return service.counts()


@router.get("/former-employees/managers", summary="Active managers for a rehire", dependencies=[CAN_VIEW])
def former_employee_managers(service: Service) -> list[ManagerChoice]:
    return service.managers()


@router.get(
    "/former-employees/departments/{departmentId}/hod",
    summary="HOD for the selected rehire department",
    dependencies=[CAN_VIEW],
    responses=NOT_FOUND_RESPONSE,
)
def former_employee_department_hod(
    department_id: Annotated[int, Path(alias="departmentId")], service: Service
) -> DepartmentHod:
    return service.department_hod(department_id)


@router.get(
    "/former-employees/{employeeId}",
    summary="Former employee exit details",
    dependencies=[CAN_VIEW],
    responses=NOT_FOUND_RESPONSE,
)
def former_employee_detail(employee_id: EmployeeId, service: Service) -> FormerEmployeeDetail:
    return service.detail(employee_id)


@router.get(
    "/former-employees/{employeeId}/exit-history",
    summary="Employment and exit history",
    dependencies=[CAN_VIEW],
    responses=NOT_FOUND_RESPONSE,
)
def former_employee_history(employee_id: EmployeeId, service: Service) -> list[ExitHistoryItem]:
    return service.history(employee_id)


@router.get(
    "/former-employees/{employeeId}/details.csv",
    summary="Download former employee details",
    dependencies=[CAN_MANAGE],
    responses=NOT_FOUND_RESPONSE,
)
def download_former_employee(employee_id: EmployeeId, service: Service) -> PlainTextResponse:
    body = service.details_csv(employee_id)
    return PlainTextResponse(
        body,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="former-employee-{employee_id}.csv"'},
    )


@router.post(
    "/former-employees/{employeeId}/rehire",
    summary="Initiate a rehire request",
    status_code=201,
    dependencies=[CAN_MANAGE],
    responses=NOT_FOUND_RESPONSE,
)
def initiate_rehire(
    employee_id: EmployeeId, data: RehireInitiate, actor: CurrentUserDep, service: Service
) -> RehireRequestRow:
    return service.initiate(actor, employee_id, data)


@router.get("/rehire-requests", summary="Rehire requests")
def list_rehire_requests(
    service: Service,
    actor: CurrentUserDep,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=200)] = 10,
    status: Annotated[RehireStatus | None, Query()] = None,
    search: Annotated[str | None, Query()] = None,
) -> RehireRequestPage:
    return service.list_requests(actor, page, page_size, status, search)


@router.get(
    "/rehire-requests/{requestId}",
    summary="Rehire request review details",
    responses=NOT_FOUND_RESPONSE,
)
def rehire_request_detail(request_id: RequestId, actor: CurrentUserDep, service: Service) -> RehireRequestDetail:
    return service.request_detail(actor, request_id)


@router.post(
    "/rehire-requests/{requestId}/approve",
    summary="Approve the current rehire stage",
    responses=NOT_FOUND_RESPONSE,
)
def approve_rehire(
    request_id: RequestId, data: RehireDecision, actor: CurrentUserDep, service: Service
) -> RehireRequestRow:
    return service.decide(actor, request_id, True, data)


@router.post(
    "/rehire-requests/{requestId}/reject",
    summary="Reject the current rehire stage",
    responses=NOT_FOUND_RESPONSE,
)
def reject_rehire(
    request_id: RequestId, data: RehireDecision, actor: CurrentUserDep, service: Service
) -> RehireRequestRow:
    return service.decide(actor, request_id, False, data)
