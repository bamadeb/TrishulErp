"""Service manager view (client points 11 and 13): where service is lagging, so the manager doesn't have to look.

One screen for the service head, regional and branch managers and team leads. What each sees follows the call
register's rules (all calls, or their team's plus unassigned) and the selected branch and brand, so a branch
manager working in their branch sees that branch and a team lead their team.

  * Open-call problems, now: SLA breached, not assigned, planned visit overdue, not progressing. The same
    thresholds as Data freshness (rpt/freshness.py) and the alert rules, said in words in `rules`.
  * The chosen month's finished calls: completed, share finished within SLA, average hours to complete, reopened.

Both are given in total, per branch (with its region) and per lead engineer, worst first, plus the problem calls
themselves so the screen can list the calls behind any figure. Waiting for parts is not a problem here: parts are
handled by the inventory module, not yet in use for service. Read-only.
"""

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser, RequestScope
from trishul_api.db.models import Branch, CallStatusLog, Customer, Employee, Region, ServiceCall, ServiceVisit
from trishul_api.modules.rpt.freshness import NO_PROGRESS_HOURS, UNASSIGNED_HOURS
from trishul_api.modules.rpt.service_manager_schemas import (
    BranchLag,
    CallProblem,
    EngineerLag,
    LagFigures,
    ProblemCall,
    ServiceManagerView,
)
from trishul_api.modules.service.access import FINISHED_STATUSES, call_visibility
from trishul_api.modules.service.repository import ServiceCallRepository, visible_calls

PROBLEM_LIST_SIZE = 300
RULES = [
    "SLA breached: open call past its SLA due time.",
    f"Not assigned: open call with no engineer {UNASSIGNED_HOURS} hours after logging.",
    "Visit overdue: the planned visit day has passed and the visit has not started.",
    f"Not progressing: assigned open call with no status change or edit for {NO_PROGRESS_HOURS} hours "
    "(calls waiting for parts are left out).",
]
_ORDER: tuple[CallProblem, ...] = ("SLA breached", "Not assigned", "Visit overdue", "Not progressing")
_NAME = func.concat_ws(" ", Employee.first_name, Employee.last_name)


@dataclass
class _Tally:
    open_calls: int = 0
    machine_down: int = 0
    problems: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    problem_calls: int = 0
    completed: int = 0
    completed_with_sla: int = 0
    completed_in_sla: int = 0
    close_hours: float = 0.0
    reopened: int = 0
    visits_today: int = 0

    def add_open(self, machine_down: bool, problems: list[CallProblem]) -> None:
        self.open_calls += 1
        self.machine_down += int(machine_down)
        for problem in problems:
            self.problems[problem] += 1
        self.problem_calls += int(bool(problems))

    def add_finished(self, received: dt.datetime, finished: dt.datetime, due: dt.datetime | None) -> None:
        self.completed += 1
        self.close_hours += max((finished - received).total_seconds(), 0) / 3600
        if due is not None:
            self.completed_with_sla += 1
            self.completed_in_sla += int(finished <= due)

    def figures(self) -> dict[str, Any]:
        return {
            "open_calls": self.open_calls,
            "machine_down": self.machine_down,
            "sla_breached": self.problems["SLA breached"],
            "not_assigned": self.problems["Not assigned"],
            "visit_overdue": self.problems["Visit overdue"],
            "not_progressing": self.problems["Not progressing"],
            "problem_calls": self.problem_calls,
            "completed": self.completed,
            "completed_in_sla": self.completed_in_sla,
            "completed_with_sla": self.completed_with_sla,
            "sla_met_percent": round(100 * self.completed_in_sla / self.completed_with_sla)
            if self.completed_with_sla
            else None,
            "average_close_hours": round(self.close_hours / self.completed, 1) if self.completed else None,
            "reopened": self.reopened,
        }

    def rank(self) -> tuple[int, int, int]:
        return (-self.problem_calls, -self.problems["SLA breached"], -self.open_calls)


def month_window(month: str | None, today: dt.date) -> tuple[str, dt.datetime, dt.datetime]:
    """YYYY-MM (default: this month) and its first moment and the next month's."""
    if month:
        year, number = (int(part) for part in month.split("-"))
    else:
        year, number = today.year, today.month
    start = dt.datetime(year, number, 1)
    end = dt.datetime(year + (number == 12), number % 12 + 1, 1)
    return f"{year:04d}-{number:02d}", start, end


def build_service_manager(
    db: Session, actor: CurrentUser, scope: RequestScope, now: dt.datetime, month: str | None = None
) -> ServiceManagerView:
    """now: the current UTC time; days follow the server's date, as the rest of the app does."""
    today = dt.date.today()
    label, start, end = month_window(month, today)
    visibility = call_visibility(actor, ServiceCallRepository(db).team_members)
    seen = visible_calls(visibility)
    in_scope: list[Any] = [ServiceCall.is_active, seen]
    if scope.branch_id is not None:
        in_scope.append(ServiceCall.branch_id == scope.branch_id)
    if scope.principal_id is not None:
        in_scope.append(ServiceCall.principal_id == scope.principal_id)

    total = _Tally()
    branches: dict[int, _Tally] = defaultdict(_Tally)
    engineers: dict[int, _Tally] = defaultdict(_Tally)
    problems: list[ProblemCall] = []

    # ---------------------------------------------------------------- open calls and their problems
    last_status = (
        select(CallStatusLog.service_call_id, func.max(CallStatusLog.changed_at).label("changed_at"))
        .group_by(CallStatusLog.service_call_id)
        .subquery()
    )
    overdue_visit = (
        select(ServiceVisit.service_call_id, func.min(ServiceVisit.planned_date).label("planned_date"))
        .where(
            ServiceVisit.status == "Planned",
            ServiceVisit.is_active,
            ServiceVisit.planned_date.is_not(None),
            ServiceVisit.planned_date < today,
        )
        .group_by(ServiceVisit.service_call_id)
        .subquery()
    )
    open_rows = db.execute(
        select(
            ServiceCall.id,
            ServiceCall.call_no,
            ServiceCall.branch_id,
            ServiceCall.assigned_engineer_id,
            ServiceCall.current_status,
            ServiceCall.priority,
            ServiceCall.is_machine_down,
            ServiceCall.received_at,
            ServiceCall.updated_at,
            ServiceCall.sla_due_at,
            Customer.name.label("customer_name"),
            last_status.c.changed_at.label("status_at"),
            overdue_visit.c.planned_date,
        )
        .join(Customer, Customer.id == ServiceCall.customer_id)
        .outerjoin(last_status, last_status.c.service_call_id == ServiceCall.id)
        .outerjoin(overdue_visit, overdue_visit.c.service_call_id == ServiceCall.id)
        .where(*in_scope, ServiceCall.current_status.not_in(FINISHED_STATUSES))
    ).all()
    for row in open_rows:
        idle_since = max(t for t in (row.received_at, row.status_at, row.updated_at) if t is not None)
        found: list[CallProblem] = []
        if row.sla_due_at is not None and row.sla_due_at < now:
            found.append("SLA breached")
        if row.assigned_engineer_id is None:
            if now - row.received_at > dt.timedelta(hours=UNASSIGNED_HOURS):
                found.append("Not assigned")
        elif row.current_status != "Awaiting parts" and now - idle_since > dt.timedelta(hours=NO_PROGRESS_HOURS):
            found.append("Not progressing")
        if row.planned_date is not None:
            found.append("Visit overdue")
        found.sort(key=_ORDER.index)
        for tally in _tallies(total, branches, engineers, row.branch_id, row.assigned_engineer_id):
            tally.add_open(bool(row.is_machine_down), found)
        if found:
            problems.append(
                ProblemCall(
                    id=row.id,
                    call_no=row.call_no,
                    branch_id=row.branch_id,
                    branch_name="",
                    engineer_id=row.assigned_engineer_id,
                    engineer_name=None,
                    customer_name=row.customer_name,
                    current_status=row.current_status,
                    priority=row.priority,
                    is_machine_down=bool(row.is_machine_down),
                    received_at=row.received_at,
                    sla_due_at=row.sla_due_at,
                    idle_since=idle_since,
                    planned_visit_date=row.planned_date,
                    problems=found,
                )
            )

    # ---------------------------------------------------------------- the month's finished and reopened calls
    finished_at = func.coalesce(ServiceCall.completed_at, ServiceCall.closed_at)
    finished = db.execute(
        select(
            ServiceCall.branch_id,
            ServiceCall.assigned_engineer_id,
            ServiceCall.received_at,
            finished_at.label("finished_at"),
            ServiceCall.sla_due_at,
        ).where(
            *in_scope,
            ServiceCall.current_status.in_(("Completed", "Closed")),
            finished_at >= start,
            finished_at < end,
        )
    ).all()
    for done in finished:
        for tally in _tallies(total, branches, engineers, done.branch_id, done.assigned_engineer_id):
            tally.add_finished(done.received_at, done.finished_at, done.sla_due_at)
    reopened = db.execute(
        select(ServiceCall.branch_id, ServiceCall.assigned_engineer_id).where(
            *in_scope, ServiceCall.last_reopened_at >= start, ServiceCall.last_reopened_at < end
        )
    ).all()
    for again in reopened:
        for tally in _tallies(total, branches, engineers, again.branch_id, again.assigned_engineer_id):
            tally.reopened += 1

    # ---------------------------------------------------------------- engineers' visits today
    for engineer_id, count in db.execute(
        select(ServiceVisit.engineer_employee_id, func.count(func.distinct(ServiceVisit.service_call_id)))
        .join(ServiceCall, ServiceCall.id == ServiceVisit.service_call_id)
        .where(
            *in_scope,
            ServiceCall.current_status.not_in(FINISHED_STATUSES),
            ServiceVisit.status == "Planned",
            ServiceVisit.is_active,
            ServiceVisit.planned_date == today,
        )
        .group_by(ServiceVisit.engineer_employee_id)
    ):
        if engineer_id is not None:
            engineers[engineer_id].visits_today += count

    if not visibility.everything:  # a team lead sees their own team, not outside helpers
        for engineer_id in [e for e in engineers if e not in visibility.engineer_ids]:
            del engineers[engineer_id]

    # ---------------------------------------------------------------- names
    branch_names = {
        row.id: (row.name, row.region_name)
        for row in db.execute(
            select(Branch.id, Branch.name, Region.name.label("region_name"))
            .outerjoin(Region, Region.id == Branch.region_id)
            .where(Branch.id.in_(sorted(set(branches) | {p.branch_id for p in problems} or {0})))
        )
    }
    people = {
        row.id: (row.name, row.branch_name)
        for row in db.execute(
            select(Employee.id, _NAME.label("name"), Branch.name.label("branch_name"))
            .outerjoin(Branch, Branch.id == Employee.branch_id)
            .where(Employee.id.in_(sorted(set(engineers) | {p.engineer_id for p in problems if p.engineer_id} or {0})))
        )
    }
    for problem in problems:
        problem.branch_name = branch_names.get(problem.branch_id, (f"Branch {problem.branch_id}", None))[0]
        if problem.engineer_id is not None:
            problem.engineer_name = people.get(problem.engineer_id, (f"Employee {problem.engineer_id}", None))[0]
    problems.sort(
        key=lambda p: (
            not p.is_machine_down,
            "SLA breached" not in p.problems,
            p.sla_due_at or p.received_at,
            p.received_at,
        )
    )

    branch_rows = [
        BranchLag(
            branch_id=branch_id,
            branch_name=branch_names.get(branch_id, (f"Branch {branch_id}", None))[0],
            region_name=branch_names.get(branch_id, ("", None))[1],
            **tally.figures(),
        )
        for branch_id, tally in sorted(branches.items(), key=lambda item: item[1].rank())
    ]
    engineer_rows = [
        EngineerLag(
            engineer_id=engineer_id,
            name=people.get(engineer_id, (f"Employee {engineer_id}", None))[0],
            branch_name=people.get(engineer_id, ("", None))[1],
            visits_today=tally.visits_today,
            **tally.figures(),
        )
        for engineer_id, tally in sorted(
            engineers.items(), key=lambda item: (*item[1].rank(), people.get(item[0], ("",))[0])
        )
    ]
    return ServiceManagerView(
        scope="all" if visibility.everything else "team",
        month=label,
        rules=RULES,
        totals=LagFigures(**total.figures()),
        branches=branch_rows,
        engineers=engineer_rows,
        problems=problems[:PROBLEM_LIST_SIZE],
    )


def _tallies(
    total: _Tally,
    branches: dict[int, _Tally],
    engineers: dict[int, _Tally],
    branch_id: int,
    engineer_id: int | None,
) -> list[_Tally]:
    found = [total, branches[branch_id]]
    if engineer_id is not None:
        found.append(engineers[engineer_id])
    return found


__all__ = ["build_service_manager", "month_window"]
