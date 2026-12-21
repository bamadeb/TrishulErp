from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Response

from trishul_api.auth import CurrentUserDep, DbSession, ScopeDep, require_permission
from trishul_api.common.concurrency import if_match_row_version
from trishul_api.common.errors import CONCURRENCY_RESPONSES, NOT_FOUND_RESPONSE
from trishul_api.common.schemas import Page
from trishul_api.modules.core.customers.sites import MachineSiteHistoryItem
from trishul_api.modules.service.machines.cover import MachineCover, MachineCovers, MachineFinanceIn, MachineInsuranceIn
from trishul_api.modules.service.machines.repository import MachineRepository
from trishul_api.modules.service.machines.schemas import (
    MachineCreate,
    MachineDetail,
    MachineFormOptions,
    MachineListItem,
    MachineQuery,
    MachineUpdate,
)
from trishul_api.modules.service.machines.service import MachineService

router = APIRouter(prefix="/svc", tags=["machines"])

CAN_VIEW = Depends(require_permission("core.machine.view", "core.machine.manage"))
CAN_MANAGE = Depends(require_permission("core.machine.manage"))

MachineId = Annotated[int, Path(alias="machineId", gt=0)]
InsuranceId = Annotated[int, Path(alias="insuranceId", gt=0)]
FinanceId = Annotated[int, Path(alias="financeId", gt=0)]


def get_machine_repository(db: DbSession) -> MachineRepository:
    return MachineRepository(db)


MachineRepo = Annotated[MachineRepository, Depends(get_machine_repository)]


@router.get("/machines", summary="Machines of the selected brand, filtered and paged", dependencies=[CAN_VIEW])
def list_machines(query: Annotated[MachineQuery, Query()], scope: ScopeDep, repo: MachineRepo) -> Page[MachineListItem]:
    return repo.search(scope, query)


# Declared before /machines/{machineId} so "form-options" is not parsed as a machine id.
@router.get("/machines/form-options", summary="Dropdown values for the machine form", dependencies=[CAN_MANAGE])
def get_machine_form_options(
    actor: CurrentUserDep, scope: ScopeDep, repo: MachineRepo, db: DbSession
) -> MachineFormOptions:
    return MachineFormOptions(
        models=repo.models(scope),
        engineers=repo.engineers(actor.branch_ids),
        financers=MachineCovers(db, actor.id).financer_options(),
    )


@router.get("/machines/{machineId}", summary="One machine", dependencies=[CAN_VIEW], responses=NOT_FOUND_RESPONSE)
def get_machine(machine_id: MachineId, actor: CurrentUserDep, db: DbSession) -> MachineDetail:
    return MachineService(db, actor).get(machine_id)


@router.get(
    "/machines/{machineId}/site-history",
    summary="Where the machine has worked: each site, from when to when, and who moved it",
    dependencies=[CAN_VIEW],
    responses=NOT_FOUND_RESPONSE,
)
def list_machine_site_history(
    machine_id: MachineId, actor: CurrentUserDep, db: DbSession
) -> list[MachineSiteHistoryItem]:
    return MachineService(db, actor).site_history(machine_id)


@router.post("/machines", summary="Add a machine for a customer", status_code=201, dependencies=[CAN_MANAGE])
def create_machine(data: MachineCreate, actor: CurrentUserDep, db: DbSession, response: Response) -> MachineDetail:
    created = MachineService(db, actor).create(data)
    response.headers["Location"] = f"machines/{created.id}"
    return created


@router.patch(
    "/machines/{machineId}",
    summary="Change a machine's details or owner",
    dependencies=[CAN_MANAGE],
    responses={**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES},
)
def update_machine(
    machine_id: MachineId,
    data: MachineUpdate,
    actor: CurrentUserDep,
    db: DbSession,
    row_version: Annotated[bytes, Depends(if_match_row_version)],
) -> MachineDetail:
    return MachineService(db, actor).update(machine_id, row_version, data)


@router.post(
    "/machines/{machineId}/deactivate",
    summary="Mark a machine inactive (no new calls; existing calls keep it)",
    dependencies=[CAN_MANAGE],
    responses=NOT_FOUND_RESPONSE,
)
def deactivate_machine(machine_id: MachineId, actor: CurrentUserDep, db: DbSession) -> MachineDetail:
    return MachineService(db, actor).deactivate(machine_id)


@router.post(
    "/machines/{machineId}/activate",
    summary="Mark a machine active again",
    dependencies=[CAN_MANAGE],
    responses=NOT_FOUND_RESPONSE,
)
def activate_machine(machine_id: MachineId, actor: CurrentUserDep, db: DbSession) -> MachineDetail:
    return MachineService(db, actor).activate(machine_id)


# ---------------------------------------------------------------- insurance and finance (client point 68)
@router.get(
    "/machines/{machineId}/cover",
    summary="The machine's insurance policies and loans, latest first, with their status",
    dependencies=[CAN_VIEW],
    responses=NOT_FOUND_RESPONSE,
)
def get_machine_cover(machine_id: MachineId, actor: CurrentUserDep, db: DbSession) -> MachineCover:
    return MachineService(db, actor).cover(machine_id)


@router.post(
    "/machines/{machineId}/insurance",
    summary="Add an insurance policy (a renewal is a new policy)",
    dependencies=[CAN_MANAGE],
    responses=NOT_FOUND_RESPONSE,
)
def add_machine_insurance(
    machine_id: MachineId, data: MachineInsuranceIn, actor: CurrentUserDep, db: DbSession
) -> MachineCover:
    return MachineService(db, actor).add_insurance(machine_id, data)


@router.put(
    "/machine-insurance/{insuranceId}",
    summary="Correct an insurance policy",
    dependencies=[CAN_MANAGE],
    responses={**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES},
)
def update_machine_insurance(
    insurance_id: InsuranceId,
    data: MachineInsuranceIn,
    actor: CurrentUserDep,
    db: DbSession,
    row_version: Annotated[bytes, Depends(if_match_row_version)],
) -> MachineCover:
    return MachineService(db, actor).update_insurance(insurance_id, row_version, data)


@router.post(
    "/machine-insurance/{insuranceId}/remove",
    summary="Remove a policy entered by mistake",
    dependencies=[CAN_MANAGE],
    responses=NOT_FOUND_RESPONSE,
)
def remove_machine_insurance(insurance_id: InsuranceId, actor: CurrentUserDep, db: DbSession) -> MachineCover:
    return MachineService(db, actor).remove_insurance(insurance_id)


@router.post(
    "/machines/{machineId}/finance",
    summary="Add a loan on the machine",
    dependencies=[CAN_MANAGE],
    responses=NOT_FOUND_RESPONSE,
)
def add_machine_finance(
    machine_id: MachineId, data: MachineFinanceIn, actor: CurrentUserDep, db: DbSession
) -> MachineCover:
    return MachineService(db, actor).add_finance(machine_id, data)


@router.put(
    "/machine-finance/{financeId}",
    summary="Correct a loan, or record that it was paid off",
    dependencies=[CAN_MANAGE],
    responses={**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES},
)
def update_machine_finance(
    finance_id: FinanceId,
    data: MachineFinanceIn,
    actor: CurrentUserDep,
    db: DbSession,
    row_version: Annotated[bytes, Depends(if_match_row_version)],
) -> MachineCover:
    return MachineService(db, actor).update_finance(finance_id, row_version, data)


@router.post(
    "/machine-finance/{financeId}/remove",
    summary="Remove a loan entered by mistake",
    dependencies=[CAN_MANAGE],
    responses=NOT_FOUND_RESPONSE,
)
def remove_machine_finance(finance_id: FinanceId, actor: CurrentUserDep, db: DbSession) -> MachineCover:
    return MachineService(db, actor).remove_finance(finance_id)
