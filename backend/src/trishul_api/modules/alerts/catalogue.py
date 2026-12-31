"""The alert type catalogue: what can be alerted on, and which settings each type takes.

Types live in code, not in the database: each one is a tested query, and an Alert Master rule only picks a type
and fills in its parameters. Adding a type means adding it here, to conditions.py, and to the
CK_core_alert_rule_alert_type / CK_core_alert_alert_type constraints (a migration).

Parameter values are stored on core.alert_rule.parameters as JSON with the keys below (camelCase, the same
keys the Angular form uses).
"""

from dataclasses import dataclass, field
from typing import Any, Literal, get_args

from trishul_api.common.errors import ApiError
from trishul_api.db.models.generated.svc import ServiceCallCurrentStatus, ServiceCallPriority
from trishul_api.modules.service.access import FINISHED_STATUSES

ParamKind = Literal["integer", "multiselect", "boolean"]
TriggerKind = Literal["Scheduled", "Event"]
EntityType = Literal[
    "svc.service_call",
    "core.machine_unit",
    "svc.service_contract",
    "core.complaint",
    "core.item",
    "pre.sales_activity",
    "pre.opportunity",
    "sal.quotation",
    "core.company_document",
    "core.document_requirement",
    "hr.asset",
    "svc.planned_service",
    "core.customer",
]

# Recipients that come from the record itself rather than from the rule.
CALL_RECIPIENTS = ("Assigned engineer", "Call logged by")
SCHEDULE_RECIPIENTS = ("Assigned engineer",)  # the engineer the service is planned for
DOCUMENT_RECIPIENTS = ("Responsible person",)
GAP_STATES = ("Missing", "Expired", "Not yet valid")

PRIORITIES: tuple[str, ...] = get_args(ServiceCallPriority)
OPEN_STATUSES: tuple[str, ...] = tuple(s for s in get_args(ServiceCallCurrentStatus) if s not in FINISHED_STATUSES)
SLA_STAGES = ("Due soon", "Breached")
COVERAGE_KINDS = ("Warranty", "AMC", "Insurance", "Finance", "Maintenance")
OCCASIONS = ("Birthday", "Purchase anniversary")


@dataclass(frozen=True)
class ParamDef:
    key: str
    label: str
    kind: ParamKind
    required: bool = False
    default: Any = None
    min: int | None = None
    max: int | None = None
    unit: str | None = None
    options: tuple[str, ...] = ()
    help: str | None = None


@dataclass(frozen=True)
class AlertTypeDef:
    code: str
    name: str
    description: str
    module: str
    trigger: TriggerKind
    entity_type: EntityType
    params: tuple[ParamDef, ...] = ()
    dynamic_recipients: tuple[str, ...] = field(default=())


_PRIORITY_FILTER = ParamDef(
    "priorities", "Only these priorities", "multiselect", options=PRIORITIES, help="Leave empty for every priority."
)

CATALOGUE: dict[str, AlertTypeDef] = {
    t.code: t
    for t in (
        AlertTypeDef(
            code="SVC_CALL_UNASSIGNED",
            name="Service call not assigned in time",
            description="A call is still not assigned to an engineer some time after it was logged.",
            module="Service",
            trigger="Scheduled",
            entity_type="svc.service_call",
            params=(
                ParamDef("afterMinutes", "Not assigned after", "integer", True, 30, 5, 10080, "minutes"),
                _PRIORITY_FILTER,
                ParamDef("machineDownOnly", "Only when the machine is down", "boolean", default=False),
            ),
            dynamic_recipients=CALL_RECIPIENTS,
        ),
        AlertTypeDef(
            code="SVC_SLA_DUE",
            name="SLA due soon or breached",
            description=(
                "The call's SLA due time is near or has passed. Due times and the warning window come from the "
                "SLA rules (svc.sla_rule), not from this alert rule."
            ),
            module="Service",
            trigger="Scheduled",
            entity_type="svc.service_call",
            params=(
                ParamDef(
                    "stages",
                    "Alert when",
                    "multiselect",
                    True,
                    list(SLA_STAGES),
                    options=SLA_STAGES,
                    help="Due soon uses the SLA rule's 'warn before' minutes.",
                ),
                _PRIORITY_FILTER,
            ),
            dynamic_recipients=CALL_RECIPIENTS,
        ),
        AlertTypeDef(
            code="SVC_STATUS_STALE",
            name="Call status unchanged too long",
            description="A call has stayed in the same status longer than the set time.",
            module="Service",
            trigger="Scheduled",
            entity_type="svc.service_call",
            params=(
                ParamDef("afterHours", "Unchanged for", "integer", True, 24, 1, 720, "hours"),
                ParamDef(
                    "statuses",
                    "Only these statuses",
                    "multiselect",
                    options=OPEN_STATUSES,
                    help="Leave empty for every open status.",
                ),
                _PRIORITY_FILTER,
            ),
            dynamic_recipients=CALL_RECIPIENTS,
        ),
        AlertTypeDef(
            code="SVC_AWAITING_PARTS",
            name="Call waiting for parts too long",
            description="A call has been in 'Awaiting parts' longer than the set time.",
            module="Service",
            trigger="Scheduled",
            entity_type="svc.service_call",
            params=(
                ParamDef("afterDays", "Waiting for", "integer", True, 3, 1, 90, "days"),
                _PRIORITY_FILTER,
            ),
            dynamic_recipients=CALL_RECIPIENTS,
        ),
        AlertTypeDef(
            code="SVC_CALL_REOPENED",
            name="Service call reopened",
            description="Raised the moment a call is reopened (every reopen).",
            module="Service",
            trigger="Event",
            entity_type="svc.service_call",
            params=(_PRIORITY_FILTER,),
            dynamic_recipients=CALL_RECIPIENTS,
        ),
        AlertTypeDef(
            code="SVC_PART_REQUEST",
            name="Parts requested on a call",
            description=(
                "Raised the moment an engineer requests parts on a call (every request). Resolved once all the "
                "requested parts are quoted or rejected."
            ),
            module="Service",
            trigger="Event",
            entity_type="svc.service_call",
            params=(_PRIORITY_FILTER,),
            dynamic_recipients=CALL_RECIPIENTS,
        ),
        AlertTypeDef(
            code="SVC_SCHEDULE_DUE",
            name="Planned service due or overdue",
            description=(
                "A service planned from a warranty or an ASC: a reminder some days before its date, on the date, and "
                "again while it is overdue. Stops when the service is done, skipped or moved, or its call is raised."
            ),
            module="Service",
            trigger="Scheduled",
            entity_type="svc.planned_service",
            params=(
                ParamDef("daysBefore", "First reminder", "integer", True, 15, 1, 90, "days before"),
                ParamDef("repeatDays", "Remind again while overdue every", "integer", True, 7, 1, 60, "days"),
            ),
            dynamic_recipients=SCHEDULE_RECIPIENTS,
        ),
        AlertTypeDef(
            code="MACHINE_COVERAGE_EXPIRY",
            name="Machine warranty, AMC, insurance or loan ending, or service due",
            description=(
                "A machine's warranty, insurance policy or loan, or a customer's AMC or ASC contract, ends within the "
                "set number of days (AMC covers both kinds of contract). A renewed contract or policy (a later one "
                "entered) or a closed loan does not alert. Maintenance: the next service of a machine without planned "
                "services is due within the set number of days (or its hour meter is close), or is overdue."
            ),
            module="Service",
            trigger="Scheduled",
            entity_type="core.machine_unit",
            params=(
                ParamDef("daysBefore", "Ends within", "integer", True, 30, 1, 365, "days"),
                ParamDef("coverage", "Coverage", "multiselect", True, list(COVERAGE_KINDS), options=COVERAGE_KINDS),
            ),
        ),
        # Complaints raise their alerts themselves (modules/core/complaints/alerts.py). The department's
        # leaders, and the person who raised the complaint, are always told; roles or users added to the rule
        # are told as well.
        AlertTypeDef(
            code="CMP_COMPLAINT_RAISED",
            name="New complaint to a department",
            description=(
                "Raised the moment a complaint is raised to a department; goes to the department's head and to "
                "its employees who may manage complaints. Resolved once the complaint's status changes."
            ),
            module="Complaints",
            trigger="Event",
            entity_type="core.complaint",
        ),
        AlertTypeDef(
            code="CMP_COMPLAINT_UPDATED",
            name="Complaint status changed",
            description=(
                "Raised when the department changes a complaint's status or adds a note; goes to the person who "
                "raised it. Replaced by the next update."
            ),
            module="Complaints",
            trigger="Event",
            entity_type="core.complaint",
        ),
        AlertTypeDef(
            code="INV_REORDER",
            name="Item at or below its reorder level",
            description=(
                "A stock item's available quantity (on hand less reserved) plus what is on order from suppliers is "
                "at or below its reorder level. Resolved once stock or orders bring it back above the level."
            ),
            module="Inventory",
            trigger="Scheduled",
            entity_type="core.item",
        ),
        AlertTypeDef(
            code="PRE_FOLLOW_UP_OVERDUE",
            name="Sales follow-up overdue",
            description=(
                "A call or visit set a follow-up date that has passed and nobody has followed up. "
                "'Assigned engineer' means the salesperson who owns the activity."
            ),
            module="Pre-sales",
            trigger="Scheduled",
            entity_type="pre.sales_activity",
            params=(ParamDef("afterHours", "Overdue by", "integer", True, 24, 0, 720, "hours"),),
            dynamic_recipients=("Assigned engineer",),
        ),
        AlertTypeDef(
            code="PRE_DEAL_LATE",
            name="Deal late for its SOP stage",
            description=(
                "An open deal has stayed in its SOP stage longer than the stage allows. A new alert is raised "
                "for each stage the deal is late in. 'Assigned engineer' means the deal's salesperson."
            ),
            module="Pre-sales",
            trigger="Scheduled",
            entity_type="pre.opportunity",
            params=(ParamDef("graceDays", "Extra days allowed", "integer", True, 0, 0, 90, "days"),),
            dynamic_recipients=("Assigned engineer",),
        ),
        AlertTypeDef(
            code="PRE_QUOTE_EXPIRING",
            name="Quotation of a deal about to expire",
            description=(
                "A quotation sent for an open deal expires soon (or already has) and the customer has not "
                "answered. 'Assigned engineer' means the deal's salesperson."
            ),
            module="Pre-sales",
            trigger="Scheduled",
            entity_type="sal.quotation",
            params=(ParamDef("withinDays", "Expiring within", "integer", True, 3, 0, 60, "days"),),
            dynamic_recipients=("Assigned engineer",),
        ),
        AlertTypeDef(
            code="DOC_EXPIRY",
            name="Company document due for renewal or expired",
            description=(
                "A company document (agreement, licence, policy ...) reaches its renewal-due date, or expires, and "
                "no renewal has been entered. Goes to the person responsible for it."
            ),
            module="Compliance",
            trigger="Scheduled",
            entity_type="core.company_document",
            params=(
                ParamDef(
                    "includeExpired",
                    "Also when expired",
                    "boolean",
                    default=True,
                    help="Raise a second alert once the document has expired.",
                ),
            ),
            dynamic_recipients=DOCUMENT_RECIPIENTS,
        ),
        AlertTypeDef(
            code="DOC_MISSING",
            name="Required company document missing",
            description=(
                "A document the document rules require is missing, held only expired, or not yet valid (for "
                "example a rented branch without a rental agreement). Goes to the person responsible for the rule."
            ),
            module="Compliance",
            trigger="Scheduled",
            entity_type="core.document_requirement",
            params=(
                ParamDef(
                    "states",
                    "Alert on",
                    "multiselect",
                    True,
                    list(GAP_STATES),
                    options=GAP_STATES,
                ),
            ),
            dynamic_recipients=DOCUMENT_RECIPIENTS,
        ),
        AlertTypeDef(
            code="ASSET_WARRANTY_EXPIRY",
            name="Asset warranty ending",
            description=(
                "The warranty of a company asset in use ends within the set number of days. "
                "Goes to the person responsible for the asset."
            ),
            module="Assets",
            trigger="Scheduled",
            entity_type="hr.asset",
            params=(ParamDef("daysBefore", "Ends within", "integer", True, 30, 0, 365, "days"),),
            dynamic_recipients=DOCUMENT_RECIPIENTS,
        ),
        AlertTypeDef(
            code="ASSET_AMC_EXPIRY",
            name="Asset AMC ending",
            description=(
                "The maintenance contract of a company asset ends within the set number of days and no later "
                "contract has been entered. "
                "Goes to the person responsible for the asset."
            ),
            module="Assets",
            trigger="Scheduled",
            entity_type="hr.asset",
            params=(ParamDef("daysBefore", "Ends within", "integer", True, 30, 0, 365, "days"),),
            dynamic_recipients=DOCUMENT_RECIPIENTS,
        ),
        AlertTypeDef(
            code="ASSET_SERVICE_DUE",
            name="Asset service due",
            description=(
                "The next service set at an asset's last service is due within the set number of days, or is overdue. "
                "Goes to the person responsible for the asset."
            ),
            module="Assets",
            trigger="Scheduled",
            entity_type="hr.asset",
            params=(ParamDef("daysBefore", "Due within", "integer", True, 7, 0, 365, "days"),),
            dynamic_recipients=DOCUMENT_RECIPIENTS,
        ),
        AlertTypeDef(
            code="ASSET_REPLACEMENT_DUE",
            name="Asset due for replacement",
            description=(
                "A company asset reaches the end of its expected life within the set number of days, or already has. "
                "Goes to the person responsible for the asset."
            ),
            module="Assets",
            trigger="Scheduled",
            entity_type="hr.asset",
            params=(ParamDef("daysBefore", "Due within", "integer", True, 90, 0, 365, "days"),),
            dynamic_recipients=DOCUMENT_RECIPIENTS,
        ),
        AlertTypeDef(
            code="SAL_LOAN_ENDING",
            name="Machine loan ending (sales opportunity)",
            description=(
                "A customer's machine loan ends within the set number of days: a good time to offer a new or "
                "upgraded machine. A closed loan does not alert. 'Assigned engineer' means the customer's "
                "salesperson."
            ),
            module="Pre-sales",
            trigger="Scheduled",
            entity_type="core.machine_unit",
            params=(ParamDef("daysBefore", "Ends within", "integer", True, 60, 1, 365, "days"),),
            dynamic_recipients=("Assigned engineer",),
        ),
        AlertTypeDef(
            code="CUSTOMER_OCCASION",
            name="Customer birthday or machine purchase anniversary",
            description=(
                "A customer's birthday, or the yearly anniversary of a machine's purchase (its sale date, else "
                "its commissioning date), is within the set number of days. Raised once a year for each. "
                "'Assigned engineer' means the customer's salesperson."
            ),
            module="Pre-sales",
            trigger="Scheduled",
            entity_type="core.customer",
            params=(
                ParamDef("daysBefore", "Days ahead", "integer", True, 1, 0, 30, "days", help="0 = on the day."),
                ParamDef("occasions", "Occasions", "multiselect", True, list(OCCASIONS), options=OCCASIONS),
            ),
            dynamic_recipients=("Assigned engineer",),
        ),
    )
}

COMPLAINT_TYPES = ("CMP_COMPLAINT_RAISED", "CMP_COMPLAINT_UPDATED")


def get_type(code: str) -> AlertTypeDef:
    alert_type = CATALOGUE.get(code)
    if alert_type is None:
        raise ApiError("Unknown alert type.", errors={"alertType": [f"Unknown alert type {code}"]})
    return alert_type


def validate_parameters(alert_type: AlertTypeDef, raw: dict[str, Any] | None) -> dict[str, Any]:
    """The rule's parameters checked against the type, with defaults filled in and unknown keys refused."""
    raw = dict(raw or {})
    errors: dict[str, list[str]] = {}
    known = {p.key for p in alert_type.params}
    for key in sorted(set(raw) - known):
        errors[f"parameters.{key}"] = ["Not a setting of this alert type."]
    result: dict[str, Any] = {}
    for param in alert_type.params:
        value = raw.get(param.key, param.default)
        name = f"parameters.{param.key}"
        if param.kind == "integer":
            if value is None:
                if param.required:
                    errors[name] = ["Required."]
                continue
            if isinstance(value, bool) or not isinstance(value, int):
                errors[name] = ["Enter a whole number."]
                continue
            if (param.min is not None and value < param.min) or (param.max is not None and value > param.max):
                errors[name] = [f"Enter a number from {param.min} to {param.max}."]
                continue
            result[param.key] = value
        elif param.kind == "boolean":
            if value is None:
                value = False
            if not isinstance(value, bool):
                errors[name] = ["Must be true or false."]
                continue
            result[param.key] = value
        else:  # multiselect
            values = [] if value is None else value
            if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
                errors[name] = ["Choose from the list."]
                continue
            unknown = [v for v in values if v not in param.options]
            if unknown:
                errors[name] = [f"Not a valid choice: {', '.join(unknown)}"]
                continue
            if param.required and not values:
                errors[name] = ["Choose at least one."]
                continue
            # Keep the catalogue's order and drop repeats.
            result[param.key] = [option for option in param.options if option in values]
    if errors:
        raise ApiError("Some alert settings are not valid.", errors=errors)
    return result
