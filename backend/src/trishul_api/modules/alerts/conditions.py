"""The condition behind each alert type: which business records match a rule right now.

A scheduled type returns every record that currently meets its condition. The engine raises an alert for new
matches and resolves open alerts whose record no longer matches, so "automatic resolution" is the same query
looked at the other way. The event type (call reopened) builds its record when the event happens; its open
alerts are resolved once the call is finished again.

Every query is narrowed to the rule's company and, if set, its brand and branch. Times are naive UTC, as stored.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import Select, and_, exists, func, or_, select
from sqlalchemy.orm import InstrumentedAttribute, Session, aliased

from trishul_api.auth.deps import RequestScope
from trishul_api.db.models import (
    CallStatusLog,
    Customer,
    CustomerPrincipal,
    Employee,
    Financer,
    Item,
    Lead,
    MachineFinance,
    MachineInsurance,
    MachineModel,
    MachineUnit,
    Opportunity,
    Quotation,
    SalesActivity,
    ServiceCall,
    ServiceContract,
    ServicePartRequest,
    SopStage,
)
from trishul_api.modules.alerts.catalogue import OPEN_STATUSES
from trishul_api.modules.service import sla
from trishul_api.modules.service.access import FINISHED_STATUSES
from trishul_api.modules.service.machines.maintenance import Maintenance

_FINISHED = tuple(sorted(FINISHED_STATUSES))


@dataclass(frozen=True)
class Scope:
    company_id: int
    principal_id: int | None = None
    branch_id: int | None = None


@dataclass(frozen=True)
class Candidate:
    """A business record that matches a rule: what the alert says, and who it is about."""

    entity_type: str
    entity_id: int
    dedupe_key: str
    company_id: int
    principal_id: int | None
    branch_id: int | None
    title: str
    message: str
    assigned_engineer_id: int | None = None
    logged_by_user_id: int | None = None
    sla_rule_id: int | None = None
    sla_event_type: str | None = None  # svc.sla_event: Warning / Breached
    responsible_employee_id: int | None = None  # the "Responsible person" recipient (company documents)


# ------------------------------------------------------------------ service calls


def _last_change() -> Any:
    """When each call last changed status (svc.call_status_log)."""
    return (
        select(CallStatusLog.service_call_id, func.max(CallStatusLog.changed_at).label("changed_at"))
        .group_by(CallStatusLog.service_call_id)
        .subquery()
    )


def _calls(scope: Scope, params: dict[str, Any]) -> Select[*tuple[Any, ...]]:
    """Open calls in the rule's scope, with the columns every call alert needs."""
    last = _last_change()
    statement = (
        select(
            ServiceCall.id,
            ServiceCall.call_no,
            ServiceCall.company_id,
            ServiceCall.principal_id,
            ServiceCall.branch_id,
            ServiceCall.assigned_engineer_id,
            ServiceCall.received_by_user_id,
            ServiceCall.received_at,
            ServiceCall.priority,
            ServiceCall.current_status,
            ServiceCall.call_type_lookup_id,
            ServiceCall.sla_due_at,
            ServiceCall.reopen_count,
            func.coalesce(last.c.changed_at, ServiceCall.received_at).label("status_since"),
            Customer.name.label("customer_name"),
        )
        .join(Customer, Customer.id == ServiceCall.customer_id)
        .outerjoin(last, last.c.service_call_id == ServiceCall.id)
        .where(
            ServiceCall.is_active,
            ServiceCall.current_status.not_in(_FINISHED),
            ServiceCall.company_id == scope.company_id,
        )
    )
    if scope.principal_id is not None:
        statement = statement.where(ServiceCall.principal_id == scope.principal_id)
    if scope.branch_id is not None:
        statement = statement.where(ServiceCall.branch_id == scope.branch_id)
    if params.get("priorities"):
        statement = statement.where(ServiceCall.priority.in_(params["priorities"]))
    return statement.order_by(ServiceCall.id)


def _call_candidate(row: Any, key_suffix: str, title: str, message: str, **extra: Any) -> Candidate:
    return Candidate(
        entity_type="svc.service_call",
        entity_id=row.id,
        dedupe_key=f"svc.service_call:{row.id}{key_suffix}",
        company_id=row.company_id,
        principal_id=row.principal_id,
        branch_id=row.branch_id,
        title=title,
        message=message,
        assigned_engineer_id=row.assigned_engineer_id,
        logged_by_user_id=row.received_by_user_id,
        **extra,
    )


def _duration(delta: timedelta) -> str:
    minutes = max(int(delta.total_seconds() // 60), 0)
    days, rest = divmod(minutes, 24 * 60)
    hours, mins = divmod(rest, 60)
    if days:
        return f"{days} d {hours} h" if hours else f"{days} d"
    if hours:
        return f"{hours} h {mins} min" if mins else f"{hours} h"
    return f"{mins} min"


def call_unassigned(db: Session, scope: Scope, params: dict[str, Any], now: datetime) -> list[Candidate]:
    cutoff = now - timedelta(minutes=params["afterMinutes"])
    statement = _calls(scope, params).where(
        ServiceCall.assigned_engineer_id.is_(None), ServiceCall.received_at <= cutoff
    )
    if params.get("machineDownOnly"):
        statement = statement.where(ServiceCall.is_machine_down)
    return [
        _call_candidate(
            row,
            "",
            f"{row.call_no} not assigned",
            f"{row.call_no} for {row.customer_name} ({row.priority}) has no engineer "
            f"{_duration(now - row.received_at)} after it was logged.",
        )
        for row in db.execute(statement)
    ]


def sla_due(db: Session, scope: Scope, params: dict[str, Any], now: datetime) -> list[Candidate]:
    stages = set(params["stages"])
    rules = sla.active_rules(db, scope.company_id)
    found: list[Candidate] = []
    for row in db.execute(_calls(scope, params).where(ServiceCall.sla_due_at.is_not(None))):
        target = sla.match_rule(
            rules,
            company_id=row.company_id,
            principal_id=row.principal_id,
            call_type_lookup_id=row.call_type_lookup_id,
            priority=row.priority,
        )
        warn = target.warn_before_minutes if target else sla.DEFAULT_WARN_BEFORE_MINUTES
        due: datetime = row.sla_due_at
        due_text = due.strftime("%d %b %Y %H:%M") + " UTC"
        rule_id = target.rule_id if target else None
        if now >= due:
            if "Breached" in stages:
                found.append(
                    _call_candidate(
                        row,
                        ":breached",
                        f"SLA breached: {row.call_no}",
                        f"{row.call_no} for {row.customer_name} passed its SLA due time ({due_text}) "
                        f"{_duration(now - due)} ago. Status: {row.current_status}.",
                        sla_rule_id=rule_id,
                        sla_event_type="Breached",
                    )
                )
        elif now >= due - timedelta(minutes=warn) and "Due soon" in stages:
            found.append(
                _call_candidate(
                    row,
                    ":due-soon",
                    f"SLA due soon: {row.call_no}",
                    f"{row.call_no} for {row.customer_name} is due by {due_text} "
                    f"(in {_duration(due - now)}). Status: {row.current_status}.",
                    sla_rule_id=rule_id,
                    sla_event_type="Warning",
                )
            )
    return found


def status_stale(db: Session, scope: Scope, params: dict[str, Any], now: datetime) -> list[Candidate]:
    cutoff = now - timedelta(hours=params["afterHours"])
    statuses = params.get("statuses") or list(OPEN_STATUSES)
    statement = _calls(scope, params).where(ServiceCall.current_status.in_(statuses))
    found = []
    for row in db.execute(statement):
        if row.status_since > cutoff:
            continue
        found.append(
            _call_candidate(
                row,
                f":{row.current_status}",
                f"{row.call_no} stuck in {row.current_status}",
                f"{row.call_no} for {row.customer_name} has been '{row.current_status}' for "
                f"{_duration(now - row.status_since)}.",
            )
        )
    return found


def awaiting_parts(db: Session, scope: Scope, params: dict[str, Any], now: datetime) -> list[Candidate]:
    cutoff = now - timedelta(days=params["afterDays"])
    statement = _calls(scope, params).where(ServiceCall.current_status == "Awaiting parts")
    return [
        _call_candidate(
            row,
            "",
            f"{row.call_no} waiting for parts",
            f"{row.call_no} for {row.customer_name} has been waiting for parts for "
            f"{_duration(now - row.status_since)}.",
        )
        for row in db.execute(statement)
        if row.status_since <= cutoff
    ]


def call_reopened(db: Session, scope: Scope, params: dict[str, Any], call_id: int | None = None) -> list[Candidate]:
    """The reopened call (event), or for a Test Rule preview every call currently in 'Reopened'."""
    statement = _calls(scope, params)
    statement = (
        statement.where(ServiceCall.id == call_id)
        if call_id is not None
        else statement.where(ServiceCall.current_status == "Reopened")
    )
    return [
        _call_candidate(
            row,
            f":reopen-{row.reopen_count or 0}",
            f"{row.call_no} reopened",
            f"{row.call_no} for {row.customer_name} was reopened"
            + (f" (reopen no. {row.reopen_count})." if row.reopen_count else "."),
        )
        for row in db.execute(statement)
    ]


def part_requested(
    db: Session, scope: Scope, params: dict[str, Any], call_id: int | None = None, first_request_id: int | None = None
) -> list[Candidate]:
    """The parts just requested on a call (event: the request's rows from first_request_id on), or for a Test
    Rule preview every open call with parts still waiting for review."""
    statement = _calls(scope, params)
    if call_id is not None:
        statement = statement.where(ServiceCall.id == call_id)
    rows = list(db.execute(statement))
    if not rows:
        return []
    parts = (
        select(
            ServicePartRequest.id,
            ServicePartRequest.service_call_id,
            ServicePartRequest.quantity,
            ServicePartRequest.part_description,
            Item.item_code,
        )
        .outerjoin(Item, Item.id == ServicePartRequest.item_id)
        .where(
            ServicePartRequest.service_call_id.in_([r.id for r in rows]),
            ServicePartRequest.is_active,
            ServicePartRequest.status == "Requested",
        )
        .order_by(ServicePartRequest.id)
    )
    if first_request_id is not None:
        parts = parts.where(ServicePartRequest.id >= first_request_id)
    by_call: dict[int, list[Any]] = {}
    for part in db.execute(parts):
        by_call.setdefault(part.service_call_id, []).append(part)
    found: list[Candidate] = []
    for row in rows:
        requested = by_call.get(row.id)
        if not requested:
            continue
        names = [f"{p.item_code or p.part_description} x {p.quantity.normalize():f}" for p in requested[:5]]
        more = f" and {len(requested) - 5} more" if len(requested) > 5 else ""
        count = f"{len(requested)} part{'s' if len(requested) != 1 else ''}"
        found.append(
            _call_candidate(
                row,
                f":parts-{requested[0].id}",
                f"Parts requested on {row.call_no}",
                f"{count} requested on {row.call_no} for {row.customer_name}: {', '.join(names)}{more}.",
            )
        )
    return found


def calls_with_requested_parts(db: Session, call_ids: Iterable[int]) -> set[int]:
    """Of these calls, the ones with parts still waiting for review (status Requested)."""
    ids = list(call_ids)
    if not ids:
        return set()
    return set(
        db.scalars(
            select(ServicePartRequest.service_call_id)
            .distinct()
            .where(
                ServicePartRequest.service_call_id.in_(ids),
                ServicePartRequest.is_active,
                ServicePartRequest.status == "Requested",
            )
        )
    )


def open_call_ids(db: Session, call_ids: Iterable[int]) -> set[int]:
    """Of these calls, the ones still open (an event alert on a finished call is resolved)."""
    ids = list(call_ids)
    if not ids:
        return set()
    return set(
        db.scalars(
            select(ServiceCall.id).where(
                ServiceCall.id.in_(ids), ServiceCall.is_active, ServiceCall.current_status.not_in(_FINISHED)
            )
        )
    )


def schedule_due(db: Session, scope: Scope, params: dict[str, Any], now: datetime) -> list[Candidate]:
    from trishul_api.modules.service.scheduling.reminders import schedule_due as condition  # avoids an import cycle

    return condition(db, scope, params, now)


# ------------------------------------------------------------------ machines and contracts


def coverage_expiry(db: Session, scope: Scope, params: dict[str, Any], now: datetime) -> list[Candidate]:
    today: date = now.date()
    last_day = today + timedelta(days=params["daysBefore"])
    found: list[Candidate] = []
    if "Warranty" in params["coverage"]:
        statement = (
            select(
                MachineUnit.id,
                MachineUnit.serial_number,
                MachineUnit.principal_id,
                MachineUnit.sold_by_branch_id,
                MachineUnit.warranty_end_date,
                MachineModel.model_name,
                Customer.name.label("customer_name"),
                Customer.company_id,
            )
            .join(MachineModel, MachineModel.id == MachineUnit.model_id)
            .join(Customer, Customer.id == MachineUnit.customer_id)
            .where(
                MachineUnit.is_active,
                MachineUnit.warranty_end_date >= today,
                MachineUnit.warranty_end_date <= last_day,
                Customer.company_id == scope.company_id,
            )
            .order_by(MachineUnit.id)
        )
        if scope.principal_id is not None:
            statement = statement.where(MachineUnit.principal_id == scope.principal_id)
        if scope.branch_id is not None:
            statement = statement.where(MachineUnit.sold_by_branch_id == scope.branch_id)
        for row in db.execute(statement):
            end: date = row.warranty_end_date
            found.append(
                Candidate(
                    entity_type="core.machine_unit",
                    entity_id=row.id,
                    dedupe_key=f"core.machine_unit:{row.id}:warranty:{end.isoformat()}",
                    company_id=row.company_id,
                    principal_id=row.principal_id,
                    branch_id=row.sold_by_branch_id,
                    title=f"Warranty ending: {row.serial_number}",
                    message=f"{row.model_name} {row.serial_number} of {row.customer_name}: warranty ends on "
                    f"{end.strftime('%d %b %Y')} ({(end - today).days} days).",
                )
            )
    if "AMC" in params["coverage"]:
        renewal = aliased(ServiceContract)
        contracts = (
            select(
                ServiceContract.id,
                ServiceContract.contract_no,
                ServiceContract.company_id,
                ServiceContract.principal_id,
                ServiceContract.branch_id,
                ServiceContract.contract_type,
                ServiceContract.end_date,
                Customer.name.label("customer_name"),
            )
            .join(Customer, Customer.id == ServiceContract.customer_id)
            .where(
                ServiceContract.is_active,
                ServiceContract.contract_type.in_(("AMC", "ASC")),
                ServiceContract.status == "Active",
                ServiceContract.end_date >= today,
                ServiceContract.end_date <= last_day,
                ServiceContract.company_id == scope.company_id,
                ~exists().where(
                    renewal.renewed_from_contract_id == ServiceContract.id,
                    renewal.is_active,
                    renewal.status != "Cancelled",
                ),
            )
            .order_by(ServiceContract.id)
        )
        if scope.principal_id is not None:
            contracts = contracts.where(ServiceContract.principal_id == scope.principal_id)
        if scope.branch_id is not None:
            contracts = contracts.where(ServiceContract.branch_id == scope.branch_id)
        for contract in db.execute(contracts):
            end, kind = contract.end_date, contract.contract_type
            found.append(
                Candidate(
                    entity_type="svc.service_contract",
                    entity_id=contract.id,
                    dedupe_key=f"svc.service_contract:{contract.id}:{kind.lower()}:{end.isoformat()}",
                    company_id=contract.company_id,
                    principal_id=contract.principal_id,
                    branch_id=contract.branch_id,
                    title=f"{kind} ending: {contract.contract_no}",
                    message=f"{kind} {contract.contract_no} of {contract.customer_name} ends on "
                    f"{end.strftime('%d %b %Y')} ({(end - today).days} days).",
                )
            )
    if "Insurance" in params["coverage"]:
        found.extend(_insurance_ending(db, scope, today, last_day))
    if "Finance" in params["coverage"]:
        found.extend(_finance_ending(db, scope, today, last_day))
    if "Maintenance" in params["coverage"]:
        found.extend(_maintenance_due(db, scope, today, params["daysBefore"]))
    return found


def _maintenance_due(db: Session, scope: Scope, today: date, days: int) -> list[Candidate]:
    """One alert per machine and scheduled service while it is due or overdue (see service/machines/maintenance.py)."""
    rule_scope = RequestScope(branch_id=scope.branch_id, principal_id=scope.principal_id)
    due = Maintenance(db, 0, today).due(rule_scope, by_branch=True, company_id=scope.company_id, due_soon_days=days)
    return [
        Candidate(
            entity_type="core.machine_unit",
            entity_id=item.machine_id,
            dedupe_key=f"core.machine_unit:{item.machine_id}:maintenance:{item.step_id}",
            company_id=scope.company_id,
            principal_id=item.principal_id,
            branch_id=item.branch_id,
            title=f"Service {item.status.lower()}: {item.serial_number}",
            message=f"{item.model_name} {item.serial_number}"
            + (f" of {item.customer_name}" if item.customer_name else "")
            + f": {item.service_name} is {item.status.lower()} ({_lower_first(item.reason.rstrip('.'))}).",
        )
        for item in due
    ]


def _lower_first(text: str) -> str:
    return text[:1].lower() + text[1:]


_MACHINE_COLUMNS = (
    MachineUnit.serial_number,
    MachineUnit.principal_id,
    MachineUnit.sold_by_branch_id,
    MachineModel.model_name,
    Customer.name.label("customer_name"),
    Customer.company_id,
)


def _machine_scoped[*Ts](statement: Select[*Ts], machine_id: InstrumentedAttribute[int], scope: Scope) -> Select[*Ts]:
    """Join a machine cover row to its machine, model and customer, narrowed to the rule's company/brand/branch."""
    statement = (
        statement.join(MachineUnit, MachineUnit.id == machine_id)
        .join(MachineModel, MachineModel.id == MachineUnit.model_id)
        .join(Customer, Customer.id == MachineUnit.customer_id)
        .where(MachineUnit.is_active, Customer.company_id == scope.company_id)
    )
    if scope.principal_id is not None:
        statement = statement.where(MachineUnit.principal_id == scope.principal_id)
    if scope.branch_id is not None:
        statement = statement.where(MachineUnit.sold_by_branch_id == scope.branch_id)
    return statement


def _insurance_ending(db: Session, scope: Scope, today: date, last_day: date) -> list[Candidate]:
    """Machine insurance policies ending in the window, unless a later-ending policy (the renewal) is entered."""
    renewal = aliased(MachineInsurance)
    renewed = exists().where(
        renewal.machine_unit_id == MachineInsurance.machine_unit_id,
        renewal.is_active,
        renewal.end_date > MachineInsurance.end_date,
    )
    statement = _machine_scoped(
        select(
            MachineInsurance.id,
            MachineInsurance.machine_unit_id,
            MachineInsurance.insurer_name,
            MachineInsurance.policy_number,
            MachineInsurance.end_date,
            *_MACHINE_COLUMNS,
        )
        .select_from(MachineInsurance)
        .where(
            MachineInsurance.is_active,
            MachineInsurance.end_date >= today,
            MachineInsurance.end_date <= last_day,
            ~renewed,
        ),
        MachineInsurance.machine_unit_id,
        scope,
    ).order_by(MachineInsurance.id)
    found: list[Candidate] = []
    for row in db.execute(statement):
        end: date = row.end_date
        policy = f"policy {row.policy_number} " if row.policy_number else ""
        found.append(
            Candidate(
                entity_type="core.machine_unit",
                entity_id=row.machine_unit_id,
                dedupe_key=f"core.machine_unit:{row.machine_unit_id}:insurance:{row.id}:{end.isoformat()}",
                company_id=row.company_id,
                principal_id=row.principal_id,
                branch_id=row.sold_by_branch_id,
                title=f"Insurance ending: {row.serial_number}",
                message=f"{row.model_name} {row.serial_number} of {row.customer_name}: insurance {policy}with "
                f"{row.insurer_name} ends on {end.strftime('%d %b %Y')} ({(end - today).days} days).",
            )
        )
    return found


def _finance_ending(db: Session, scope: Scope, today: date, last_day: date) -> list[Candidate]:
    """Machine loans, not yet closed, whose last date falls in the window."""
    statement = _machine_scoped(
        select(
            MachineFinance.id,
            MachineFinance.machine_unit_id,
            MachineFinance.loan_account_no,
            MachineFinance.end_date,
            Financer.name.label("financer_name"),
            *_MACHINE_COLUMNS,
        )
        .select_from(MachineFinance)
        .join(Financer, Financer.id == MachineFinance.financer_id)
        .where(
            MachineFinance.is_active,
            MachineFinance.closed_on.is_(None),
            MachineFinance.end_date >= today,
            MachineFinance.end_date <= last_day,
        ),
        MachineFinance.machine_unit_id,
        scope,
    ).order_by(MachineFinance.id)
    found: list[Candidate] = []
    for row in db.execute(statement):
        end: date = row.end_date
        account = f"loan {row.loan_account_no}" if row.loan_account_no else "loan"
        found.append(
            Candidate(
                entity_type="core.machine_unit",
                entity_id=row.machine_unit_id,
                dedupe_key=f"core.machine_unit:{row.machine_unit_id}:finance:{row.id}:{end.isoformat()}",
                company_id=row.company_id,
                principal_id=row.principal_id,
                branch_id=row.sold_by_branch_id,
                title=f"Loan ending: {row.serial_number}",
                message=f"{row.model_name} {row.serial_number} of {row.customer_name}: {account} with "
                f"{row.financer_name} ends on {end.strftime('%d %b %Y')} ({(end - today).days} days).",
            )
        )
    return found


def reorder_due(db: Session, scope: Scope, params: dict[str, Any], now: datetime) -> list[Candidate]:
    """Stock items of the company at or below their reorder level (stock and orders of the rule's branch, if set)."""
    # Imported here: inventory is a heavier module than the alert engine needs for every other type.
    from trishul_api.db.models import Branch, Location, PurchaseOrder
    from trishul_api.modules.inv.planning_service import reorder_statement

    company_branches = select(Branch.id).where(Branch.company_id == scope.company_id)
    location_filter = Location.branch_id.in_(company_branches)
    po_filter = PurchaseOrder.company_id == scope.company_id
    if scope.branch_id is not None:
        location_filter = Location.branch_id == scope.branch_id
        po_filter = po_filter & (PurchaseOrder.branch_id == scope.branch_id)
    item_filter = Item.company_id == scope.company_id
    if scope.principal_id is not None:
        item_filter = item_filter & (Item.principal_id == scope.principal_id)
    statement = reorder_statement(
        location_filter=location_filter, po_filter=po_filter, item_filter=item_filter, at=now
    ).order_by(Item.id)
    return [
        Candidate(
            entity_type="core.item",
            entity_id=row.item_id,
            dedupe_key=f"core.item:{row.item_id}:reorder",
            company_id=scope.company_id,
            principal_id=row.principal_id,
            branch_id=scope.branch_id,
            title=f"Reorder {row.item_code}",
            message=f"{row.item_code} {row.item_description}: {_n(row.qty_available)} available and "
            f"{_n(row.qty_on_order)} on order, reorder level {_n(row.reorder_level)}. "
            f"Suggested order: {_n(row.suggested_qty)} {row.uom_code}.",
        )
        for row in db.execute(statement)
    ]


def _n(value: Any) -> str:
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


# ------------------------------------------------------------------ pre-sales


def _owner_scope(statement: Select[*tuple[Any, ...]], scope: Scope, branch_col: Any, company_col: Any) -> Any:
    statement = statement.where(company_col == scope.company_id)
    if scope.branch_id is not None:
        statement = statement.where(branch_col == scope.branch_id)
    return statement


def follow_up_overdue(db: Session, scope: Scope, params: dict[str, Any], now: datetime) -> list[Candidate]:
    """Finished activities whose follow-up date has passed and that no later activity has followed up."""
    limit = now - timedelta(hours=int(params.get("afterHours", 24)))
    later = SalesActivity.__table__.alias("later")
    statement = (
        select(
            SalesActivity.id,
            SalesActivity.employee_id,
            SalesActivity.activity_type,
            SalesActivity.next_follow_up_at,
            Employee.company_id,
            Employee.branch_id,
            Lead.lead_no,
            Lead.prospect_name,
            Lead.principal_id,
            Customer.name.label("customer_name"),
        )
        .join(Employee, Employee.id == SalesActivity.employee_id)
        .outerjoin(Lead, Lead.id == SalesActivity.lead_id)
        .outerjoin(Customer, Customer.id == SalesActivity.customer_id)
        .outerjoin(Opportunity, Opportunity.id == SalesActivity.opportunity_id)
        .where(
            SalesActivity.is_active,
            SalesActivity.ended_at.is_not(None),
            SalesActivity.next_follow_up_at.is_not(None),
            SalesActivity.next_follow_up_at < limit,
            or_(Lead.id.is_(None), Lead.status.in_(("New", "Contacted", "Qualified"))),
            or_(Opportunity.id.is_(None), Opportunity.status.in_(("Open", "On hold"))),
            ~exists().where(
                later.c.is_active,
                later.c.id > SalesActivity.id,
                or_(
                    and_(later.c.lead_id.is_not(None), later.c.lead_id == SalesActivity.lead_id),
                    and_(later.c.customer_id.is_not(None), later.c.customer_id == SalesActivity.customer_id),
                    and_(later.c.opportunity_id.is_not(None), later.c.opportunity_id == SalesActivity.opportunity_id),
                ),
            ),
        )
    )
    statement = _owner_scope(statement, scope, Employee.branch_id, Employee.company_id)
    if scope.principal_id is not None:
        statement = statement.where(Lead.principal_id == scope.principal_id)
    out = []
    for row in db.execute(statement.order_by(SalesActivity.next_follow_up_at).limit(500)):
        who = row.prospect_name or row.customer_name or "the customer"
        out.append(
            Candidate(
                entity_type="pre.sales_activity",
                entity_id=row.id,
                dedupe_key=f"pre.sales_activity:{row.id}:follow-up",
                company_id=row.company_id,
                principal_id=row.principal_id,
                branch_id=row.branch_id,
                title=f"Follow-up overdue: {who}",
                message=(
                    f"The {row.activity_type.lower()} with {who}"
                    f"{' (' + row.lead_no + ')' if row.lead_no else ''} was to be followed up on "
                    f"{row.next_follow_up_at:%d %b %Y}, {_duration(now - row.next_follow_up_at)} ago."
                ),
                assigned_engineer_id=row.employee_id,
            )
        )
    return out


def deal_late(db: Session, scope: Scope, params: dict[str, Any], now: datetime) -> list[Candidate]:
    """Open deals that have been in their SOP stage longer than the stage's days plus the grace."""
    grace = int(params.get("graceDays", 0))
    statement = (
        select(
            Opportunity.id,
            Opportunity.opportunity_no,
            Opportunity.principal_id,
            Opportunity.branch_id,
            Opportunity.salesperson_employee_id,
            Opportunity.stage_entered_at,
            Opportunity.current_sop_stage_id,
            SopStage.name.label("stage_name"),
            SopStage.expected_days,
            Customer.name.label("customer_name"),
            Employee.company_id,
        )
        .join(SopStage, SopStage.id == Opportunity.current_sop_stage_id)
        .join(Customer, Customer.id == Opportunity.customer_id)
        .join(Employee, Employee.id == Opportunity.salesperson_employee_id)
        .where(
            Opportunity.is_active,
            Opportunity.status == "Open",
            Opportunity.stage_entered_at.is_not(None),
            SopStage.expected_days.is_not(None),
        )
    )
    statement = _owner_scope(statement, scope, Opportunity.branch_id, Employee.company_id)
    if scope.principal_id is not None:
        statement = statement.where(Opportunity.principal_id == scope.principal_id)
    out = []
    for row in db.execute(statement):
        days = (now - row.stage_entered_at).days
        if days <= row.expected_days + grace:
            continue
        out.append(
            Candidate(
                entity_type="pre.opportunity",
                entity_id=row.id,
                dedupe_key=f"pre.opportunity:{row.id}:stage:{row.current_sop_stage_id}",
                company_id=row.company_id,
                principal_id=row.principal_id,
                branch_id=row.branch_id,
                title=f"Deal late: {row.opportunity_no}",
                message=(
                    f"{row.customer_name}: {days} days in '{row.stage_name}' (the stage allows {row.expected_days})."
                ),
                assigned_engineer_id=row.salesperson_employee_id,
            )
        )
    return out


def quote_expiring(db: Session, scope: Scope, params: dict[str, Any], now: datetime) -> list[Candidate]:
    """Sent quotations of open deals that expire within the window (or already have) without an answer."""
    last_day = now.date() + timedelta(days=int(params.get("withinDays", 3)))
    statement = (
        select(
            Quotation.id,
            Quotation.quotation_no,
            Quotation.valid_until,
            Quotation.principal_id,
            Quotation.branch_id,
            Opportunity.opportunity_no,
            Opportunity.salesperson_employee_id,
            Customer.name.label("customer_name"),
            Employee.company_id,
        )
        .join(Opportunity, Opportunity.id == Quotation.opportunity_id)
        .join(Customer, Customer.id == Quotation.customer_id)
        .join(Employee, Employee.id == Opportunity.salesperson_employee_id)
        .where(
            Quotation.is_active,
            Quotation.status.in_(("Submitted", "Sent")),
            Quotation.valid_until.is_not(None),
            Quotation.valid_until <= last_day,
            Opportunity.status.in_(("Open", "On hold")),
        )
    )
    statement = _owner_scope(statement, scope, Quotation.branch_id, Employee.company_id)
    if scope.principal_id is not None:
        statement = statement.where(Quotation.principal_id == scope.principal_id)
    out = []
    for row in db.execute(statement):
        gone = row.valid_until < now.date()
        out.append(
            Candidate(
                entity_type="sal.quotation",
                entity_id=row.id,
                dedupe_key=f"sal.quotation:{row.id}:expiry",
                company_id=row.company_id,
                principal_id=row.principal_id,
                branch_id=row.branch_id,
                title=f"Quotation {'expired' if gone else 'expiring'}: {row.quotation_no}",
                message=(
                    f"{row.customer_name} (deal {row.opportunity_no}): the quotation "
                    f"{'expired on' if gone else 'is valid until'} {row.valid_until:%d %b %Y} "
                    "and the customer has not answered."
                ),
                assigned_engineer_id=row.salesperson_employee_id,
            )
        )
    return out


# ------------------------------------------------------------------ company documents (core.compliance.alerts)


def document_expiry(db: Session, scope: Scope, params: dict[str, Any], now: datetime) -> list[Candidate]:
    from trishul_api.modules.core.compliance.alerts import document_expiry as condition  # avoids an import cycle

    return condition(db, scope, params, now)


def document_missing(db: Session, scope: Scope, params: dict[str, Any], now: datetime) -> list[Candidate]:
    from trishul_api.modules.core.compliance.alerts import document_missing as condition  # avoids an import cycle

    return condition(db, scope, params, now)


# ------------------------------------------------------------------ company assets (hr.assets.alerts)


Condition = Callable[[Session, Scope, dict[str, Any], datetime], list[Candidate]]


def _asset_condition(name: str) -> Condition:
    def condition(db: Session, scope: Scope, params: dict[str, Any], now: datetime) -> list[Candidate]:
        from trishul_api.modules.hr.assets import alerts  # avoids an import cycle

        result: list[Candidate] = getattr(alerts, name)(db, scope, params, now)
        return result

    return condition


def _salesperson() -> Any:
    """The machine's salesperson: the customer's owner for the machine's brand, else the customer's salesperson."""
    brand_owner = (
        select(CustomerPrincipal.account_owner_employee_id)
        .where(
            CustomerPrincipal.customer_id == MachineUnit.customer_id,
            CustomerPrincipal.principal_id == MachineUnit.principal_id,
        )
        .limit(1)
        .scalar_subquery()
    )
    return func.coalesce(brand_owner, Customer.salesman_employee_id).label("salesperson_id")


def sales_loan_ending(db: Session, scope: Scope, params: dict[str, Any], now: datetime) -> list[Candidate]:
    """Machine loans, not yet closed, ending in the window: a chance to sell the customer a new machine."""
    today: date = now.date()
    last_day = today + timedelta(days=int(params["daysBefore"]))
    statement = _machine_scoped(
        select(
            MachineFinance.id,
            MachineFinance.machine_unit_id,
            MachineFinance.end_date,
            Financer.name.label("financer_name"),
            _salesperson(),
            *_MACHINE_COLUMNS,
        )
        .select_from(MachineFinance)
        .join(Financer, Financer.id == MachineFinance.financer_id)
        .where(
            MachineFinance.is_active,
            MachineFinance.closed_on.is_(None),
            MachineFinance.end_date >= today,
            MachineFinance.end_date <= last_day,
        ),
        MachineFinance.machine_unit_id,
        scope,
    ).order_by(MachineFinance.id)
    found: list[Candidate] = []
    for row in db.execute(statement):
        end: date = row.end_date
        found.append(
            Candidate(
                entity_type="core.machine_unit",
                entity_id=row.machine_unit_id,
                dedupe_key=f"core.machine_unit:{row.machine_unit_id}:sales-loan:{row.id}:{end.isoformat()}",
                company_id=row.company_id,
                principal_id=row.principal_id,
                branch_id=row.sold_by_branch_id,
                title=f"Loan ending, sales chance: {row.customer_name}",
                message=f"{row.customer_name}'s loan with {row.financer_name} on {row.model_name} "
                f"{row.serial_number} ends on {end:%d %b %Y} ({(end - today).days} days). A good time to offer a "
                "new or upgraded machine.",
                assigned_engineer_id=row.salesperson_id,
            )
        )
    return found


def _next_yearly(day: date, today: date) -> date:
    """The next time (today or later) the month and day of ``day`` come round; 29 Feb falls on 28 Feb."""
    for year in (today.year, today.year + 1):
        try:
            when = day.replace(year=year)
        except ValueError:
            when = date(year, 2, 28)
        if when >= today:
            return when
    raise AssertionError("unreachable")


def _in_days(when: date, today: date) -> str:
    days = (when - today).days
    return "today" if days == 0 else "tomorrow" if days == 1 else f"in {days} days"


def customer_occasion(db: Session, scope: Scope, params: dict[str, Any], now: datetime) -> list[Candidate]:
    """Customer birthdays and machine purchase anniversaries (sale date, else commissioning) coming up."""
    today: date = now.date()
    last_day = today + timedelta(days=int(params["daysBefore"]))
    occasions = params.get("occasions") or []
    found: list[Candidate] = []
    if "Birthday" in occasions and scope.principal_id is None:
        statement = (
            select(
                Customer.id,
                Customer.name,
                Customer.company_id,
                Customer.date_of_birth,
                Customer.salesman_employee_id,
                Employee.branch_id,
            )
            .outerjoin(Employee, Employee.id == Customer.salesman_employee_id)
            .where(
                Customer.is_active,
                Customer.date_of_birth.is_not(None),
                Customer.company_id == scope.company_id,
            )
            .order_by(Customer.id)
        )
        if scope.branch_id is not None:
            statement = statement.where(Employee.branch_id == scope.branch_id)
        for row in db.execute(statement):
            when = _next_yearly(row.date_of_birth, today)
            if when > last_day:
                continue
            found.append(
                Candidate(
                    entity_type="core.customer",
                    entity_id=row.id,
                    dedupe_key=f"core.customer:{row.id}:birthday:{when.year}",
                    company_id=row.company_id,
                    principal_id=None,
                    branch_id=row.branch_id,
                    title=f"Birthday {_in_days(when, today)}: {row.name}",
                    message=f"{row.name}'s birthday is on {when:%d %b} ({_in_days(when, today)}). "
                    "A good day to call and wish them.",
                    assigned_engineer_id=row.salesman_employee_id,
                )
            )
    if "Purchase anniversary" in occasions:
        bought = func.coalesce(MachineUnit.sale_date, MachineUnit.commissioning_date)
        statement = (
            select(
                MachineUnit.id,
                MachineUnit.customer_id,
                bought.label("bought_on"),
                _salesperson(),
                *_MACHINE_COLUMNS,
            )
            .join(MachineModel, MachineModel.id == MachineUnit.model_id)
            .join(Customer, Customer.id == MachineUnit.customer_id)
            .where(MachineUnit.is_active, Customer.company_id == scope.company_id, bought.is_not(None), bought < today)
            .order_by(MachineUnit.id)
        )
        if scope.principal_id is not None:
            statement = statement.where(MachineUnit.principal_id == scope.principal_id)
        if scope.branch_id is not None:
            statement = statement.where(MachineUnit.sold_by_branch_id == scope.branch_id)
        for row in db.execute(statement):
            bought_on: date = row.bought_on
            when = _next_yearly(bought_on, today)
            years = when.year - bought_on.year
            if when > last_day or years < 1:
                continue
            found.append(
                Candidate(
                    entity_type="core.customer",
                    entity_id=row.customer_id,
                    dedupe_key=f"core.customer:{row.customer_id}:anniversary:{row.id}:{when.year}",
                    company_id=row.company_id,
                    principal_id=row.principal_id,
                    branch_id=row.sold_by_branch_id,
                    title=f"Purchase anniversary {_in_days(when, today)}: {row.customer_name}",
                    message=f"{row.customer_name} bought {row.model_name} {row.serial_number} on "
                    f"{bought_on:%d %b %Y}; {years} year{'s' if years > 1 else ''} on {when:%d %b} "
                    f"({_in_days(when, today)}).",
                    assigned_engineer_id=row.salesperson_id,
                )
            )
    return found


# ------------------------------------------------------------------ dispatch

_SCHEDULED = {
    "SVC_CALL_UNASSIGNED": call_unassigned,
    "SVC_SLA_DUE": sla_due,
    "SVC_STATUS_STALE": status_stale,
    "SVC_AWAITING_PARTS": awaiting_parts,
    "SVC_SCHEDULE_DUE": schedule_due,
    "MACHINE_COVERAGE_EXPIRY": coverage_expiry,
    "INV_REORDER": reorder_due,
    "PRE_FOLLOW_UP_OVERDUE": follow_up_overdue,
    "PRE_DEAL_LATE": deal_late,
    "PRE_QUOTE_EXPIRING": quote_expiring,
    "DOC_EXPIRY": document_expiry,
    "DOC_MISSING": document_missing,
    "ASSET_WARRANTY_EXPIRY": _asset_condition("warranty_expiry"),
    "ASSET_AMC_EXPIRY": _asset_condition("amc_expiry"),
    "ASSET_SERVICE_DUE": _asset_condition("service_due"),
    "ASSET_REPLACEMENT_DUE": _asset_condition("replacement"),
    "SAL_LOAN_ENDING": sales_loan_ending,
    "CUSTOMER_OCCASION": customer_occasion,
}


def evaluate(db: Session, alert_type: str, scope: Scope, params: dict[str, Any], now: datetime) -> list[Candidate]:
    """Records that match a scheduled rule now (or, for the event type, a preview of current matches)."""
    if alert_type == "SVC_CALL_REOPENED":
        return call_reopened(db, scope, params)
    if alert_type == "SVC_PART_REQUEST":
        return part_requested(db, scope, params)
    if alert_type.startswith("CMP_"):
        return []  # complaint alerts are raised by the complaint itself; nothing to match or preview
    return _SCHEDULED[alert_type](db, scope, params, now)
