"""The service call of a planned service: raising it, and keeping the plan in step with it.

A person raises the call from the schedule. From then on the plan follows the call: finished = Done, cancelled = back
on the schedule, reopened = Call raised again. Calls that were not raised from the schedule never reach this code's
queries, so they work as before.
"""

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from trishul_api.common.errors import ApiError, Conflict
from trishul_api.db.models import (
    Customer,
    Employee,
    LookupType,
    LookupValue,
    MachineUnit,
    PlannedService,
    ServiceCall,
    ServiceContract,
)
from trishul_api.db.models.generated.svc import PlannedServiceStatus
from trishul_api.modules.service.access import COMPLETING_STATUSES
from trishul_api.modules.service.scheduling.generator import add_history, now, today_in_india
from trishul_api.modules.service.scheduling.rules import OPEN
from trishul_api.modules.service.scheduling.schemas import PlannedServiceCallDraft, PlannedServiceItem
from trishul_api.modules.service.settings import max_pending_calls
from trishul_api.modules.service.workload import open_calls_of

RAISED: PlannedServiceStatus = "Call raised"


def check_can_raise(item: PlannedServiceItem, contract: ServiceContract | None) -> None:
    if item.status == RAISED:
        raise Conflict(f"Service call {item.call_no or ''} was already raised for this service.")
    if item.status not in OPEN:
        raise ApiError(f"This service is {item.status.lower()}.")
    if contract is not None and not _runs(contract):
        raise ApiError("Its ASC is over. Skip this service, or log a normal call.")


def engineer_problem(db: Session, engineer_id: int | None) -> str | None:
    """Why the call can't go to the planned engineer; None = it can. The Team Lead's limit counts these calls too."""
    if engineer_id is None:
        return "No engineer is planned."
    engineer = db.get(Employee, engineer_id)
    if engineer is None or not engineer.is_active:
        return "The planned engineer is no longer active."
    limit, pending = max_pending_calls(db), open_calls_of(db, [engineer_id])[engineer_id]
    if pending > limit:
        return f"{engineer.first_name} has {pending} pending calls (limit {limit})."
    return None


def draft_call(db: Session, item: PlannedServiceItem) -> PlannedServiceCallDraft:
    """The new call, filled in. Nothing is saved."""
    contract = db.get(ServiceContract, item.service_contract_id) if item.service_contract_id is not None else None
    check_can_raise(item, contract)
    machine = db.get_one(MachineUnit, item.machine_id)
    customer = db.get(Customer, machine.customer_id) if machine.customer_id is not None else None
    if customer is None:
        raise ApiError("This machine has no customer. Set its customer first.")
    problem = engineer_problem(db, item.engineer_id)
    upcoming = item.due_date is not None and item.due_date >= today_in_india()
    return PlannedServiceCallDraft(
        service=item,
        customer_id=customer.id,
        customer_code=customer.code,
        customer_name=customer.name,
        caller_phone=customer.primary_phone,
        machine_unit_id=machine.id,
        customer_site_id=machine.customer_site_id,
        branch_id=item.branch_id,
        principal_id=machine.principal_id,
        call_type_lookup_id=_lookup(db, "CALL_TYPE", "PERIODIC_SERVICE"),
        call_source_lookup_id=_lookup(db, "CALL_SOURCE", "PLANNED_SERVICE"),
        complaint_description=describe(item),
        visit_date=item.due_date if upcoming and problem is None else None,
        engineer_problem=problem,
    )


def describe(item: PlannedServiceItem) -> str:
    parts = [f"Planned service: {item.service_name}" if item.service_name else "Planned service"]
    if item.period_no is not None:
        parts.append(f"visit {item.period_no}" + (f" of {item.visits_included}" if item.visits_included else ""))
    if item.source == "Warranty":
        parts.append("under warranty")
    if item.contract_no:
        parts.append(f"ASC {item.contract_no}")
    if item.due_date is not None:
        parts.append(f"due {item.due_date:%d %b %Y}")
    return ", ".join(parts)


def link_call(db: Session, service_id: int, call: ServiceCall, user_id: int, reason: str | None = None) -> bool:
    """Put the call on the planned service, if it is still open. One statement, so of two people raising the call at
    the same moment only one succeeds."""
    changed = db.execute(
        update(PlannedService)
        .where(
            PlannedService.id == service_id,
            PlannedService.is_active,
            PlannedService.status.in_(sorted(OPEN)),
        )
        .values(status=RAISED, service_call_id=call.id, updated_at=now(), updated_by_user_id=user_id)
        .execution_options(synchronize_session=False)
    )
    if changed.rowcount != 1:  # type: ignore[attr-defined]
        return False
    add_history(db, service_id, RAISED, user_id, reason=reason or f"Service call {call.call_no}")
    return True


def linked_service(db: Session, call: ServiceCall) -> PlannedService | None:
    """The planned service this call does now. None for a normal call, or once the service has moved on to another."""
    if call.planned_service_id is None:
        return None
    row = db.get(PlannedService, call.planned_service_id)
    return row if row is not None and row.is_active and row.service_call_id == call.id else None


def follow_call(db: Session, call: ServiceCall, user_id: int) -> None:
    """After the call's status changed, before the commit."""
    if call.planned_service_id is None:
        return
    row = linked_service(db, call)
    status = call.current_status
    if row is None:
        if status == "Reopened":  # it was cancelled; take its service back unless that was skipped or has another call
            link_call(db, call.planned_service_id, call, user_id, f"Service call {call.call_no} was reopened.")
        return
    if status in COMPLETING_STATUSES and row.status == RAISED:
        _move(db, row, "Done", "Done", user_id, f"Service call {call.call_no}: {status}")
    elif status == "Cancelled" and row.status == RAISED:
        row.service_call_id = None
        _move(db, row, "Upcoming", "Reopened", user_id, f"Service call {call.call_no} was cancelled.")
    elif status == "Reopened" and row.status == "Done":
        _move(db, row, RAISED, RAISED, user_id, f"Service call {call.call_no} was reopened.")


def _move(
    db: Session, row: PlannedService, status: PlannedServiceStatus, action: str, user_id: int, reason: str
) -> None:
    row.status = status
    row.updated_at, row.updated_by_user_id = now(), user_id
    add_history(db, row.id, action, user_id, reason=reason[:300])


def _runs(contract: ServiceContract) -> bool:
    return bool(contract.is_active) and contract.status == "Active" and contract.end_date >= today_in_india()


def _lookup(db: Session, type_code: str, code: str) -> int | None:
    return db.scalars(
        select(LookupValue.id)
        .join(LookupType, LookupType.id == LookupValue.lookup_type_id)
        .where(LookupType.code == type_code, LookupValue.code == code, LookupValue.is_active)
        .limit(1)
    ).first()
