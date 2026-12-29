from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Response

from trishul_api.auth import CurrentUserDep, DbSession, require_permission
from trishul_api.common.errors import NOT_FOUND_RESPONSE
from trishul_api.modules.hr.transfer import service
from trishul_api.modules.hr.transfer.schemas import (
    TransferDashboard,
    TransferDecision,
    TransferDetail,
    TransferLookups,
    TransferPage,
    TransferQuery,
    TransferReport,
    TransferWrite,
)

router = APIRouter(prefix="/hr", tags=["employee-transfers"])

CAN_VIEW = Depends(require_permission("hr.transfer.view", "hr.transfer.manage", "hr.transfer.approve", "core.employee.manage"))
CAN_MANAGE = Depends(require_permission("hr.transfer.manage", "core.employee.manage"))
CAN_APPROVE = Depends(require_permission("hr.transfer.approve", "core.employee.manage", "hr.attendance.view.team"))

TransferId = Annotated[int, Path(alias="transferId")]


@router.get("/employee-transfers/dashboard", summary="Employee transfer dashboard", dependencies=[CAN_VIEW])
def get_employee_transfer_dashboard(
    db: DbSession,
    actor: CurrentUserDep,
    financial_year: Annotated[str | None, Query(alias="financialYear")] = None,
) -> TransferDashboard:
    return service.dashboard(db, actor, financial_year)


@router.get("/employee-transfers/lookups", summary="Employees and posting choices for a transfer", dependencies=[CAN_VIEW])
def get_employee_transfer_lookups(db: DbSession, actor: CurrentUserDep) -> TransferLookups:
    return service.lookups(db, actor)


@router.get("/employee-transfers/reports", summary="Employee transfer report", dependencies=[CAN_VIEW])
def get_employee_transfer_reports(
    db: DbSession, actor: CurrentUserDep, query: Annotated[TransferQuery, Query()]
) -> TransferReport:
    return service.report(db, actor, query)


@router.get("/employee-transfers", summary="Employee transfer requests", dependencies=[CAN_VIEW])
def list_employee_transfers(
    db: DbSession, actor: CurrentUserDep, query: Annotated[TransferQuery, Query()]
) -> TransferPage:
    return service.list_transfers(db, actor, query)


@router.post("/employee-transfers", summary="Create an employee transfer", status_code=201, dependencies=[CAN_MANAGE])
def create_employee_transfer(data: TransferWrite, db: DbSession, actor: CurrentUserDep) -> TransferDetail:
    return service.create_transfer(db, actor, data)


@router.get(
    "/employee-transfers/{transferId}",
    summary="Employee transfer details",
    dependencies=[CAN_VIEW],
    responses=NOT_FOUND_RESPONSE,
)
def get_employee_transfer(transfer_id: TransferId, db: DbSession, actor: CurrentUserDep) -> TransferDetail:
    return service.get_transfer(db, actor, transfer_id)


@router.post(
    "/employee-transfers/{transferId}/save",
    summary="Save a draft employee transfer",
    dependencies=[CAN_MANAGE],
    responses=NOT_FOUND_RESPONSE,
)
def save_employee_transfer(
    transfer_id: TransferId, data: TransferWrite, db: DbSession, actor: CurrentUserDep
) -> TransferDetail:
    return service.update_transfer(db, actor, transfer_id, data)


@router.post(
    "/employee-transfers/{transferId}/approve",
    summary="Approve the current transfer stage",
    dependencies=[CAN_APPROVE],
    responses=NOT_FOUND_RESPONSE,
)
def approve_employee_transfer(
    transfer_id: TransferId, data: TransferDecision, db: DbSession, actor: CurrentUserDep
) -> TransferDetail:
    return service.approve_transfer(db, actor, transfer_id, data)


@router.post(
    "/employee-transfers/{transferId}/reject",
    summary="Reject the current transfer stage",
    dependencies=[CAN_APPROVE],
    responses=NOT_FOUND_RESPONSE,
)
def reject_employee_transfer(
    transfer_id: TransferId, data: TransferDecision, db: DbSession, actor: CurrentUserDep
) -> TransferDetail:
    return service.reject_transfer(db, actor, transfer_id, data)


@router.post(
    "/employee-transfers/{transferId}/send-back",
    summary="Send a transfer back for correction",
    dependencies=[CAN_APPROVE],
    responses=NOT_FOUND_RESPONSE,
)
def send_back_employee_transfer(
    transfer_id: TransferId, data: TransferDecision, db: DbSession, actor: CurrentUserDep
) -> TransferDetail:
    return service.send_back_transfer(db, actor, transfer_id, data)


@router.get(
    "/employee-transfers/{transferId}/order",
    summary="Transfer order PDF",
    dependencies=[CAN_VIEW],
    responses=NOT_FOUND_RESPONSE,
)
def get_employee_transfer_order(transfer_id: TransferId, db: DbSession, actor: CurrentUserDep) -> Response:
    content, order_no = service.order_pdf(db, actor, transfer_id)
    filename = order_no.replace("/", "-")
    return Response(
        content,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{filename}.pdf"'},
    )
