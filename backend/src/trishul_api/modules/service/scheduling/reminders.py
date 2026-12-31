"""Reminders of planned services (alert type SVC_SCHEDULE_DUE): some days before the date, on the date, and again
every week while it is overdue.

Each reminder is an alert with its own key: "soon", then "due:0" from the date itself, "due:1" a week later, and so on.
When a service moves to the next one, the engine resolves the alert before it, so a service has one open alert at a
time; it is resolved for good when the service is done, skipped or moved, or its call is raised (the call has its own
alerts). A service due by hours only is reminded when the hour meter comes close, then weekly once it has passed.
"""

import datetime as dt
from typing import Any

from sqlalchemy import case, or_, select
from sqlalchemy.orm import Session

from trishul_api.db.models import (
    Customer,
    MachineModel,
    MachineUnit,
    PlannedService,
    ServiceContract,
    ServiceScheduleTemplate,
)
from trishul_api.modules.alerts.conditions import Candidate, Scope
from trishul_api.modules.service.contracts.visit_days import india_date
from trishul_api.modules.service.scheduling.generator import GENERATED
from trishul_api.modules.service.scheduling.repository import hours_before, tolerance
from trishul_api.modules.service.scheduling.rules import OPEN

ENTITY = "svc.planned_service"


def reminder(
    due_date: dt.date | None, hours_reached: bool, hours_passed: bool, today: dt.date, repeat_days: int
) -> tuple[str, str]:
    """(which reminder this is, what to call it) for a service that is due within the rule's days or hours."""
    if due_date is not None and due_date <= today:
        since = f"{due_date:%d %b %Y}"
        times = (today - due_date).days // repeat_days
        return f"due:{times}", f"Service overdue since {since}" if due_date < today else f"Service due on {since}"
    if hours_passed:
        return f"hours:{today.toordinal() // repeat_days}", "Service overdue by hours"
    if hours_reached:
        return "hours", "Service due by hours"
    return "soon", f"Service due on {due_date:%d %b %Y}"


def schedule_due(db: Session, scope: Scope, params: dict[str, Any], now: dt.datetime) -> list[Candidate]:
    today = india_date(now)
    reached = MachineUnit.current_hmr >= PlannedService.due_hmr - hours_before
    passed = MachineUnit.current_hmr > PlannedService.due_hmr + tolerance
    statement = (
        select(
            PlannedService.id,
            PlannedService.due_date,
            PlannedService.due_hmr,
            PlannedService.branch_id,
            PlannedService.engineer_employee_id,
            PlannedService.period_no,
            ServiceContract.visits_included,
            ServiceContract.contract_no,
            ServiceScheduleTemplate.service_name,
            MachineUnit.serial_number,
            MachineUnit.principal_id,
            MachineUnit.current_hmr,
            MachineModel.model_name,
            Customer.name.label("customer_name"),
            Customer.company_id,
            case((reached, 1), else_=0).label("reached"),
            case((passed, 1), else_=0).label("passed"),
        )
        .join(MachineUnit, MachineUnit.id == PlannedService.machine_unit_id)
        .join(MachineModel, MachineModel.id == MachineUnit.model_id)
        .join(Customer, Customer.id == MachineUnit.customer_id)
        .outerjoin(ServiceContract, ServiceContract.id == PlannedService.service_contract_id)
        .outerjoin(ServiceScheduleTemplate, ServiceScheduleTemplate.id == PlannedService.schedule_template_id)
        .where(
            PlannedService.is_active,
            PlannedService.source.in_(GENERATED),
            PlannedService.status.in_(sorted(OPEN)),
            Customer.company_id == scope.company_id,
            or_(PlannedService.due_date <= today + dt.timedelta(days=params["daysBefore"]), reached),
        )
        .order_by(PlannedService.id)
    )
    if scope.principal_id is not None:
        statement = statement.where(MachineUnit.principal_id == scope.principal_id)
    if scope.branch_id is not None:
        statement = statement.where(PlannedService.branch_id == scope.branch_id)
    found = []
    for row in db.execute(statement):
        stage, title = reminder(row.due_date, bool(row.reached), bool(row.passed), today, params["repeatDays"])
        found.append(
            Candidate(
                entity_type=ENTITY,
                entity_id=row.id,
                # A service moved to another date is reminded again.
                dedupe_key=f"{ENTITY}:{row.id}:{row.due_date or '-'}:{stage}",
                company_id=row.company_id,
                principal_id=row.principal_id,
                branch_id=row.branch_id,
                title=f"{title}: {row.serial_number}",
                message=_message(row),
                assigned_engineer_id=row.engineer_employee_id,
            )
        )
    return found


def _hours(value: Any) -> str:
    return f"{value:.1f}".removesuffix(".0")


def _message(row: Any) -> str:
    visit = None
    if row.period_no is not None:
        visit = f"visit {row.period_no}" + (f" of {row.visits_included}" if row.visits_included else "")
    service = ", ".join(p for p in (row.service_name, visit and f"ASC {row.contract_no} {visit}") if p) or "Service"
    due = [f"on {row.due_date:%d %b %Y}"] if row.due_date is not None else []
    if row.due_hmr is not None:
        due.append(
            f"at {row.due_hmr} h" + (f" (now {_hours(row.current_hmr)} h)" if row.current_hmr is not None else "")
        )
    engineer = "" if row.engineer_employee_id is not None else " No engineer is planned."
    return f"{row.model_name} {row.serial_number} of {row.customer_name}: {service}, due {' or '.join(due)}.{engineer}"
