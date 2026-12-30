"""Who may see and change what on a service call (shared by the router and the services)."""

from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass
from typing import get_args

from trishul_api.auth import CurrentUser
from trishul_api.db.models.generated.svc import ServiceCallCurrentStatus

# Which calls a user sees in the register (and may open), widest first; row-level security still limits
# all three to the user's branches and brands:
#   svc.call.view           every call (office, management)
#   svc.call.view.team      calls of the engineers in teams they lead, plus unassigned calls (team lead)
#   svc.call.view.assigned  calls assigned to them (service engineer)
# The Angular guard and menu use the same codes: SERVICE_CALL_VIEW_PERMISSIONS in libs/domains/service/data-access.
CAN_VIEW_ALL_CALLS = "svc.call.view"
CAN_VIEW_TEAM_CALLS = "svc.call.view.team"
CAN_VIEW_OWN_CALLS = "svc.call.view.assigned"
# Changing a call's site and documents needs its own permission: seeing a call is not enough.
CAN_SET_CALL_SITE = "svc.call.site.update"
CAN_MANAGE_CALL_DOCUMENTS = "svc.call.document.manage"
CAN_VIEW_CALLS = (CAN_VIEW_ALL_CALLS, CAN_VIEW_TEAM_CALLS, CAN_VIEW_OWN_CALLS)

ALL_STATUSES: tuple[str, ...] = get_args(ServiceCallCurrentStatus)  # in workflow order

# Finishing, cancelling and reopening need their own permissions (svc.call.close / cancel / reopen).
_PROTECTED = frozenset({"Closed", "Completed", "Cancelled", "Reopened", "Pending OEM closure"})
# The progress steps a Service Engineer can set on a call assigned to them. Finishing the call (including
# "Pending OEM closure") needs svc.call.close.
_ENGINEER_STATUSES = frozenset(
    {
        "Call ID linked",
        "Customer contacted",
        "Trip started",
        "Reached site",
        "In progress",
        "Report submitted",
        "Awaiting parts",
        "Parts ready",
        "Revisit scheduled",
    }
)
# Which status may follow which when someone changes it by hand. Trips, service reports and part requests
# also move a call automatically (trk.handlers, reports.service, parts.service); those moves are not limited
# here. A team lead may still make any other move with a remark (override_statuses).
TRANSITIONS: dict[str, frozenset[str]] = {
    "Logged": frozenset({"Cancelled"}),
    "Assigned": frozenset({"Call ID linked", "Customer contacted", "Trip started", "Cancelled"}),
    "Call ID linked": frozenset({"Customer contacted", "Trip started", "Cancelled"}),
    "Customer contacted": frozenset({"Trip started", "Revisit scheduled", "Cancelled"}),
    "Trip started": frozenset({"Reached site", "Cancelled"}),
    "Reached site": frozenset({"In progress", "Awaiting parts", "Cancelled"}),
    "In progress": frozenset({"Report submitted", "Awaiting parts", "Cancelled"}),
    "Report submitted": frozenset({"Completed", "Pending OEM closure", "Revisit scheduled", "Awaiting parts"}),
    "Awaiting parts": frozenset({"Parts ready", "Cancelled"}),
    "Quotation sent": frozenset({"Parts ready", "Awaiting parts", "Cancelled"}),
    "Parts ready": frozenset({"Revisit scheduled", "Customer contacted", "Trip started"}),
    "Revisit scheduled": frozenset({"Customer contacted", "Trip started", "Cancelled"}),
    "Pending OEM closure": frozenset({"Completed", "Closed"}),
    "Completed": frozenset({"Closed", "Reopened"}),
    "Closed": frozenset({"Reopened"}),
    "Cancelled": frozenset({"Reopened"}),
    "Reopened": frozenset({"Customer contacted", "Trip started", "Revisit scheduled", "Cancelled"}),
}
# Finishing a call needs proof of the work: see ServiceCallService._require_work_done.
COMPLETING_STATUSES = frozenset({"Completed", "Closed", "Pending OEM closure"})
# A call can be reopened only once it has been finished one way or another. Alerts treat the same
# statuses as "no longer open" (modules/alerts).
FINISHED_STATUSES = frozenset({"Closed", "Completed", "Cancelled", "Pending OEM closure"})
_FINISHED = FINISHED_STATUSES


@dataclass(frozen=True)
class CallVisibility:
    """The calls a user sees, on top of row-level security (branch and brand)."""

    everything: bool = False
    engineer_ids: frozenset[int] = frozenset()
    """Calls assigned to these employees."""
    unassigned: bool = False
    """Calls with no engineer yet."""

    def allows(self, assignees: Collection[int]) -> bool:
        """assignees: everyone on the call, lead and support (assignment.assignees)."""
        if self.everything:
            return True
        if not assignees:
            return self.unassigned
        return not self.engineer_ids.isdisjoint(assignees)


def in_scope(actor: CurrentUser, call: object) -> bool:
    """The call is in one of the user's branches and brands. Row-level security is not switched on in the
    database, so every lookup of a call by id must check this as well as call_visibility."""
    return actor.can_use_branch(call.branch_id) and actor.can_see_principal(call.principal_id)  # type: ignore[attr-defined]


def call_visibility(actor: CurrentUser, team_members: Callable[[int], Iterable[int]]) -> CallVisibility:
    """team_members(lead_employee_id) returns the engineers currently in the teams that employee leads;
    it is only called for a team lead."""
    if actor.can(CAN_VIEW_ALL_CALLS):
        return CallVisibility(everything=True)
    engineer_ids: set[int] = set()
    unassigned = False
    if actor.employee_id is not None and actor.can(CAN_VIEW_TEAM_CALLS, CAN_VIEW_OWN_CALLS):
        engineer_ids.add(actor.employee_id)
    if actor.can(CAN_VIEW_TEAM_CALLS):
        unassigned = True  # so the team lead can assign them
        if actor.employee_id is not None:
            engineer_ids.update(team_members(actor.employee_id))
    return CallVisibility(engineer_ids=frozenset(engineer_ids), unassigned=unassigned)


def _permitted(actor: CurrentUser, current_status: str, assignees: Collection[int]) -> set[str]:
    """Statuses this user's permissions allow on the call, whatever the current status."""
    permitted: set[str] = set()
    if actor.can("svc.call.assign"):
        permitted.update(status for status in ALL_STATUSES if status not in _PROTECTED)
    if actor.can("svc.call.status.update") and actor.employee_id in assignees:
        permitted.update(_ENGINEER_STATUSES)
    if actor.can("svc.call.close"):
        permitted.update({"Closed", "Completed", "Pending OEM closure"})
    if actor.can("svc.call.cancel"):
        permitted.add("Cancelled")
    if actor.can("svc.call.reopen") and current_status in _FINISHED:
        permitted.add("Reopened")
    permitted.discard(current_status)
    return permitted


def allowed_statuses(actor: CurrentUser, current_status: str, assignees: Collection[int]) -> list[str]:
    """The statuses this user may move the call to, in workflow order: what their permissions allow and
    what may follow the current status (TRANSITIONS).

    * svc.call.assign (team lead): any status except the protected ones, on any call they can see.
    * svc.call.status.update (engineer): their progress steps, on calls assigned to them.
    * svc.call.close / svc.call.cancel / svc.call.reopen: Closed+Completed+Pending OEM closure / Cancelled /
      Reopened.
    """
    nexts = TRANSITIONS.get(current_status, frozenset())
    allowed = _permitted(actor, current_status, assignees) & nexts
    return [status for status in ALL_STATUSES if status in allowed]


def override_statuses(actor: CurrentUser, current_status: str, assignees: Collection[int]) -> list[str]:
    """Statuses a team lead may set out of the usual order, with a remark saying why. Never the protected
    ones (finishing, cancelling, reopening), which always follow TRANSITIONS."""
    if not actor.can("svc.call.assign"):
        return []
    normal = set(allowed_statuses(actor, current_status, assignees))
    extra = {status for status in _permitted(actor, current_status, assignees) if status not in _PROTECTED} - normal
    return [status for status in ALL_STATUSES if status in extra]
