"""Service manager view (client points 11 and 13): where service is lagging, by branch and by engineer."""

import datetime as dt
from typing import Literal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, UtcDateTime
from trishul_api.modules.service.schemas import CallPriority, CallStatus

CallProblem = Literal["SLA breached", "Not assigned", "Visit overdue", "Not progressing"]


class LagFigures(ApiModel):
    """Open-call problems now, and how the chosen month's finished calls went. A call can have several problems."""

    open_calls: int
    machine_down: int = Field(description="Open calls with the machine not working.")
    sla_breached: int = Field(description="Open calls past their SLA due time.")
    not_assigned: int = Field(description="Open calls with no engineer some hours after logging (see the rule).")
    visit_overdue: int = Field(description="Open calls whose planned visit day has passed without the visit starting.")
    not_progressing: int = Field(description="Assigned open calls with no status change or edit for a while.")
    problem_calls: int = Field(description="Open calls with at least one problem.")
    completed: int = Field(description="Calls completed or closed in the month.")
    completed_in_sla: int = Field(description="Of those with an SLA due time, finished by it.")
    completed_with_sla: int = Field(description="Calls finished in the month that had an SLA due time.")
    sla_met_percent: int | None = Field(description="completedInSla / completedWithSla, rounded; empty when none.")
    average_close_hours: float | None = Field(description="From logging to completion, calls finished in the month.")
    reopened: int = Field(description="Calls reopened in the month.")


class BranchLag(LagFigures):
    branch_id: int
    branch_name: str
    region_name: str | None


class EngineerLag(LagFigures):
    """Calls the engineer leads (support engineers are not counted twice)."""

    engineer_id: int
    name: str
    branch_name: str | None
    visits_today: int


class ProblemCall(ApiModel):
    id: int
    call_no: str
    branch_id: int
    branch_name: str
    engineer_id: int | None
    engineer_name: str | None
    customer_name: str
    current_status: CallStatus
    priority: CallPriority
    is_machine_down: bool
    received_at: UtcDateTime
    sla_due_at: UtcDateTime | None
    idle_since: UtcDateTime = Field(description="Last status change or edit.")
    planned_visit_date: dt.date | None = Field(description="Earliest overdue planned visit day, if any.")
    problems: list[CallProblem]


class ServiceManagerView(ApiModel):
    """Calls the user oversees (all, or their team's plus unassigned), in the selected branch and brand."""

    scope: Literal["all", "team"]
    month: str = Field(description="YYYY-MM the completed / SLA met / reopened figures are for.")
    rules: list[str] = Field(description="The thresholds behind the problems, in words.")
    totals: LagFigures
    branches: list[BranchLag] = Field(description="Most problem calls first.")
    engineers: list[EngineerLag] = Field(description="Most problem calls first.")
    problems: list[ProblemCall] = Field(description="Machine down and SLA breached first, then oldest (at most 300).")
