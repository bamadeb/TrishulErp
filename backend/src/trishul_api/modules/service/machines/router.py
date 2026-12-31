from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Response

from trishul_api.auth import CurrentUserDep, DbSession, ScopeDep, require_permission
from trishul_api.common.concurrency import if_match_row_version
from trishul_api.common.errors import CONCURRENCY_RESPONSES, NOT_FOUND_RESPONSE, problem_response
from trishul_api.common.schemas import Page
from trishul_api.modules.core.customers.sites import MachineSiteHistoryItem
from trishul_api.modules.service.machines.cover import MachineCover, MachineCovers, MachineFinanceIn, MachineInsuranceIn
from trishul_api.modules.service.machines.maintenance import (
    MachineMaintenance,
    Maintenance,
    MaintenanceDueItem,
    MeterReadingIn,
    ScheduleModelItem,
    ScheduleStepIn,
    ScheduleStepOut,
    StepDecisionIn,
)
from trishul_api.modules.service.machines.models import (
    MachineModelFormOptions,
    MachineModelIn,
    MachineModelItem,
    MachineModelQuery,
    MachineModels,
)
from trishul_api.modules.service.machines.repository import MachineRepository
from trishul_api.modules.service.machines.schemas import (
    MachineCreate,
    MachineDetail,
    MachineFormOptions,
    MachineListItem,
    MachineOwnershipHistoryItem,
    MachineQuery,
    MachineUpdate,
)
from trishul_api.modules.service.machines.service import MachineService
from trishul_api.modules.service.machines.warranty import MachineWarranties, WarrantyFill, WarrantyFillIn

router = APIRouter(prefix="/svc", tags=["machines"])

CAN_VIEW = Depends(require_permission("core.machine.view", "core.machine.manage"))
CAN_MANAGE = Depends(require_permission("core.machine.manage"))
# Team leads add a machine while booking a call, but do not change existing ones.
CAN_ADD = Depends(require_permission("core.machine.create", "core.machine.manage"))
# Insurance and loans are not for everyone who may look a machine up.
CAN_VIEW_COVER = Depends(require_permission("core.machine.cover.view", "core.machine.manage"))

MachineId = Annotated[int, Path(alias="machineId", gt=0)]
InsuranceId = Annotated[int, Path(alias="insuranceId", gt=0)]
FinanceId = Annotated[int, Path(alias="financeId", gt=0)]
ModelId = Annotated[int, Path(alias="modelId", gt=0)]
StepId = Annotated[int, Path(alias="stepId", gt=0)]
# The maintenance schedule of each model is service configuration, kept by the same people as the SLA rules.
CAN_CONFIGURE = Depends(require_permission("svc.config.manage"))


def get_machine_repository(db: DbSession) -> MachineRepository:
    return MachineRepository(db)


MachineRepo = Annotated[MachineRepository, Depends(get_machine_repository)]


@router.get("/machine-models", summary="Machine models of the selected brand", dependencies=[CAN_VIEW])
def list_machine_models(
    query: Annotated[MachineModelQuery, Query()], actor: CurrentUserDep, scope: ScopeDep, db: DbSession
) -> list[MachineModelItem]:
    return MachineModels(db, actor).search(scope, query)


# Declared before /machine-models/{modelId} paths so "form-options" is not parsed as a model id.
@router.get(
    "/machine-models/form-options", summary="Brands and product lines for the model form", dependencies=[CAN_CONFIGURE]
)
def get_machine_model_form_options(actor: CurrentUserDep, db: DbSession) -> MachineModelFormOptions:
    return MachineModels(db, actor).form_options()


@router.post("/machine-models", summary="Add a machine model", status_code=201, dependencies=[CAN_CONFIGURE])
def create_machine_model(data: MachineModelIn, actor: CurrentUserDep, db: DbSession) -> MachineModelItem:
    return MachineModels(db, actor).create(data)


@router.put(
    "/machine-models/{modelId}",
    summary="Change a machine model (its brand only while no machine uses it)",
    dependencies=[CAN_CONFIGURE],
    responses={**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES},
)
def update_machine_model(
    model_id: ModelId,
    data: MachineModelIn,
    actor: CurrentUserDep,
    db: DbSession,
    row_version: Annotated[bytes, Depends(if_match_row_version)],
) -> MachineModelItem:
    return MachineModels(db, actor).update(model_id, row_version, data)


@router.post(
    "/machine-models/{modelId}/deactivate",
    summary="Retire a machine model (machines of it keep it)",
    dependencies=[CAN_CONFIGURE],
    responses=NOT_FOUND_RESPONSE,
)
def deactivate_machine_model(model_id: ModelId, actor: CurrentUserDep, db: DbSession) -> MachineModelItem:
    return MachineModels(db, actor).set_active(model_id, False)


@router.post(
    "/machine-models/{modelId}/activate",
    summary="Use a retired machine model again",
    dependencies=[CAN_CONFIGURE],
    responses=NOT_FOUND_RESPONSE,
)
def activate_machine_model(model_id: ModelId, actor: CurrentUserDep, db: DbSession) -> MachineModelItem:
    return MachineModels(db, actor).set_active(model_id, True)


@router.get("/machines", summary="Machines of the selected brand, filtered and paged", dependencies=[CAN_VIEW])
def list_machines(query: Annotated[MachineQuery, Query()], scope: ScopeDep, repo: MachineRepo) -> Page[MachineListItem]:
    return repo.search(scope, query)


# Declared before /machines/{machineId} so "form-options" is not parsed as a machine id.
@router.get("/machines/form-options", summary="Dropdown values for the machine form", dependencies=[CAN_ADD])
def get_machine_form_options(
    actor: CurrentUserDep, scope: ScopeDep, repo: MachineRepo, db: DbSession
) -> MachineFormOptions:
    return MachineFormOptions(
        models=repo.models(scope),
        engineers=repo.engineers(actor.branch_ids),
        financers=MachineCovers(db, actor.id).financer_options(),
    )


# Declared before /machines/{machineId} so "warranty-preview" is not parsed as a machine id.
@router.get(
    "/machines/warranty-preview",
    summary="Which machines would get their model's standard warranty; saves nothing",
    dependencies=[CAN_MANAGE],
)
def get_warranty_fill_preview(
    query: Annotated[WarrantyFillIn, Query()], actor: CurrentUserDep, scope: ScopeDep, db: DbSession
) -> WarrantyFill:
    return MachineWarranties(db, actor, scope).preview(query)


@router.post(
    "/machines/warranties",
    summary="Give machines without warranty dates their model's standard warranty",
    status_code=201,
    dependencies=[CAN_MANAGE],
    responses={409: problem_response("Someone else changed one of the machines; preview again.")},
)
def create_machine_warranties(
    data: WarrantyFillIn, actor: CurrentUserDep, scope: ScopeDep, db: DbSession
) -> WarrantyFill:
    return MachineWarranties(db, actor, scope).fill(data)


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


@router.get(
    "/machines/{machineId}/ownership-history",
    summary="Each change of the machine's owner: previous and new owner, when, and who changed it",
    dependencies=[CAN_VIEW],
    responses=NOT_FOUND_RESPONSE,
)
def list_machine_ownership_history(
    machine_id: MachineId, actor: CurrentUserDep, db: DbSession
) -> list[MachineOwnershipHistoryItem]:
    return MachineService(db, actor).ownership_history(machine_id)


@router.post("/machines", summary="Add a machine for a customer", status_code=201, dependencies=[CAN_ADD])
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
    dependencies=[CAN_VIEW_COVER],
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


# ---------------------------------------------------------------------------------------------- maintenance schedule


@router.get(
    "/service-schedules",
    summary="Machine models with the number of steps in their maintenance schedule",
    dependencies=[CAN_VIEW],
)
def list_service_schedule_models(actor: CurrentUserDep, db: DbSession) -> list[ScheduleModelItem]:
    return Maintenance(db, actor.id).schedule_models()


@router.get(
    "/machine-models/{modelId}/service-schedule",
    summary="A model's maintenance schedule: services due by hour meter and / or days, in order",
    dependencies=[CAN_VIEW],
    responses=NOT_FOUND_RESPONSE,
)
def list_service_schedule_steps(model_id: ModelId, actor: CurrentUserDep, db: DbSession) -> list[ScheduleStepOut]:
    return Maintenance(db, actor.id).schedule(model_id)


@router.post(
    "/machine-models/{modelId}/service-schedule",
    summary="Add a service to a model's schedule",
    dependencies=[CAN_CONFIGURE],
    responses=NOT_FOUND_RESPONSE,
)
def add_service_schedule_step(
    model_id: ModelId, data: ScheduleStepIn, actor: CurrentUserDep, db: DbSession
) -> list[ScheduleStepOut]:
    return Maintenance(db, actor.id).add_step(model_id, data)


@router.put(
    "/service-schedule-steps/{stepId}",
    summary="Change a service in a model's schedule",
    dependencies=[CAN_CONFIGURE],
    responses={**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES},
)
def update_service_schedule_step(
    step_id: StepId,
    data: ScheduleStepIn,
    actor: CurrentUserDep,
    db: DbSession,
    row_version: Annotated[bytes, Depends(if_match_row_version)],
) -> list[ScheduleStepOut]:
    return Maintenance(db, actor.id).update_step(step_id, row_version, data)


@router.post(
    "/service-schedule-steps/{stepId}/remove",
    summary="Take a service off a model's schedule",
    dependencies=[CAN_CONFIGURE],
    responses=NOT_FOUND_RESPONSE,
)
def remove_service_schedule_step(step_id: StepId, actor: CurrentUserDep, db: DbSession) -> list[ScheduleStepOut]:
    return Maintenance(db, actor.id).remove_step(step_id)


@router.get(
    "/machines/{machineId}/maintenance",
    summary="The machine's hour meter, its schedule with each service's status, the next service and recent readings",
    dependencies=[CAN_VIEW],
    responses=NOT_FOUND_RESPONSE,
)
def get_machine_maintenance(machine_id: MachineId, actor: CurrentUserDep, db: DbSession) -> MachineMaintenance:
    MachineService(db, actor).require(machine_id)
    return Maintenance(db, actor.id).machine(machine_id)


@router.post(
    "/machines/{machineId}/meter-readings",
    summary="Record an hour-meter reading (e.g. told by the customer)",
    dependencies=[CAN_MANAGE],
    responses=NOT_FOUND_RESPONSE,
)
def add_machine_meter_reading(
    machine_id: MachineId, data: MeterReadingIn, actor: CurrentUserDep, db: DbSession
) -> MachineMaintenance:
    MachineService(db, actor).require(machine_id)
    return Maintenance(db, actor.id).add_reading(machine_id, data)


@router.post(
    "/machines/{machineId}/service-steps/{stepId}/decision",
    summary="Mark a scheduled service done (optionally with its call) or skipped",
    dependencies=[CAN_MANAGE],
    responses=NOT_FOUND_RESPONSE,
)
def decide_machine_service_step(
    machine_id: MachineId, step_id: StepId, data: StepDecisionIn, actor: CurrentUserDep, db: DbSession
) -> MachineMaintenance:
    MachineService(db, actor).require(machine_id)
    return Maintenance(db, actor.id).decide_step(machine_id, step_id, data)


@router.post(
    "/machines/{machineId}/service-steps/{stepId}/reopen",
    summary="Undo marking a scheduled service done or skipped",
    dependencies=[CAN_MANAGE],
    responses=NOT_FOUND_RESPONSE,
)
def reopen_machine_service_step(
    machine_id: MachineId, step_id: StepId, actor: CurrentUserDep, db: DbSession
) -> MachineMaintenance:
    MachineService(db, actor).require(machine_id)
    return Maintenance(db, actor.id).reopen_step(machine_id, step_id)


@router.get(
    "/maintenance-due",
    summary="Machines whose next scheduled service is due or overdue, overdue first (selected brand)",
    dependencies=[CAN_VIEW],
)
def list_maintenance_due(actor: CurrentUserDep, scope: ScopeDep, db: DbSession) -> list[MaintenanceDueItem]:
    return Maintenance(db, actor.id).due(scope)
