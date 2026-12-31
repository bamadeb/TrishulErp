"""Which services a machine should have planned. Pure: no database, so a preview and the real run agree.

plan_machine() compares what a machine should have with the planned services it already has, and returns the
changes: Create, Update, Cancel. Applying them and planning again on the same day gives no changes.

Warranty: the model's service steps that fall inside the warranty (by date and by hours). A step already past is
not created, so switching this on brings no backlog; once created, a step stays and becomes overdue.

ASC: the visits the contract still owes, spread evenly over the days it has left, each in the middle of its share.
Owed = visits included - visits used - services a person has fixed in place that did not use a visit yet. So a
breakdown visit, which uses an ASC visit too, takes one planned visit away. Dates are only worked out again when
the number of visits changes, a date falls outside the contract, or the contract changed (respread=True); the
nightly run therefore does not push visits forward.

Never touched: services moved or assigned by hand, with a call raised, done or skipped.

One service, not two: a warranty step within MERGE_DAYS of an ASC visit becomes one planned service on the step's
date, holding both. Of several ASCs running at once on a machine only one is planned; the others are reported.
"""

import datetime as dt
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import Literal

from trishul_api.modules.service.machines.maintenance import DUE_SOON_DAYS, DUE_SOON_HOURS

MERGE_DAYS = 15
"""A warranty step and an ASC visit at most this far apart are one service."""
MIN_GAP_DAYS = 7
"""ASC visits are not planned closer together than this; visits that don't fit are reported."""

Source = Literal["Model", "Warranty", "ASC"]
Status = Literal["Upcoming", "Due", "Overdue", "Call raised", "Done", "Skipped", "Cancelled"]
OPEN: frozenset[str] = frozenset({"Upcoming", "Due", "Overdue"})


# ------------------------------------------------------------------------------------------------ input


@dataclass(frozen=True)
class Step:
    """A service of the model's schedule."""

    id: int
    name: str
    due_at_hmr: int | None = None
    due_after_days: int | None = None
    tolerance_hmr: int = 0


@dataclass(frozen=True)
class Warranty:
    start: dt.date
    end: dt.date
    hours_limit: int | None = None

    def over(self, today: dt.date, hmr: Decimal | None) -> bool:
        """By date or by hours, whichever comes first."""
        return self.end < today or bool(self.hours_limit and hmr is not None and hmr > self.hours_limit)


@dataclass(frozen=True)
class Contract:
    """An ASC that is active (not cancelled or deleted) and covers the machine."""

    id: int
    start: dt.date
    end: dt.date
    visits_included: int | None
    visits_used: int = 0
    branch_id: int | None = None
    engineer_id: int | None = None

    @property
    def left(self) -> int:
        return max(0, (self.visits_included or 0) - self.visits_used)


@dataclass(frozen=True)
class Existing:
    """A live row of svc.planned_service (active, not Cancelled)."""

    id: int
    status: Status
    due_date: dt.date | None = None
    due_hmr: int | None = None
    step_id: int | None = None
    contract_id: int | None = None
    period_no: int | None = None
    source: Source = "Model"
    branch_id: int | None = None
    engineer_id: int | None = None
    changed_by_hand: bool = False
    visit_counted: bool = False
    """Its call already used a visit of the ASC (so visits_used includes it)."""

    @property
    def fixed(self) -> bool:
        return self.changed_by_hand or self.status not in OPEN


@dataclass(frozen=True)
class Machine:
    id: int
    schedule_start: dt.date | None
    """Day 0 of the model's schedule: the commissioning date, else the sale date."""
    current_hmr: Decimal | None = None
    selling_branch_id: int | None = None
    engineer_id: int | None = None
    warranty: Warranty | None = None
    steps: Sequence[Step] = ()
    contracts: Sequence[Contract] = ()
    existing: Sequence[Existing] = ()


# ----------------------------------------------------------------------------------------------- output


@dataclass(frozen=True)
class Service:
    """A service the machine should have."""

    source: Source
    due_date: dt.date | None
    due_hmr: int | None = None
    step_id: int | None = None
    contract_id: int | None = None
    period_no: int | None = None
    branch_id: int | None = None
    engineer_id: int | None = None


@dataclass(frozen=True)
class Change:
    action: Literal["Create", "Update", "Cancel"]
    service: Service | None
    existing_id: int | None = None
    reason: str = ""


@dataclass(frozen=True)
class Review:
    """Something a person should look at. The plan is still right without it."""

    code: Literal["OVERLAPPING_ASC", "NO_VISIT_COUNT", "VISITS_DO_NOT_FIT", "ASC_OVER"]
    message: str
    contract_id: int


@dataclass
class Plan:
    changes: list[Change] = field(default_factory=list)
    """In the order to save them (cancel, update, create), so a unique key is free before it is used again."""
    reviews: list[Review] = field(default_factory=list)


# ------------------------------------------------------------------------------------------ small rules


def current_status(
    stored: Status,
    due_date: dt.date | None,
    due_hmr: int | None,
    today: dt.date,
    hmr: Decimal | None = None,
    tolerance_hmr: int = 0,
) -> Status:
    """An open service's status today, by date or hours, whichever comes first (as on Maintenance due)."""
    if stored not in OPEN:
        return stored
    days_left = (due_date - today).days if due_date is not None else None
    hours_left = due_hmr - hmr if due_hmr is not None and hmr is not None else None
    if (days_left is not None and days_left < 0) or (hours_left is not None and hours_left < -tolerance_hmr):
        return "Overdue"
    if (days_left is not None and days_left <= DUE_SOON_DAYS) or (
        hours_left is not None and hours_left <= max(tolerance_hmr, DUE_SOON_HOURS)
    ):
        return "Due"
    return "Upcoming"


def spread(count: int, start: dt.date, end: dt.date) -> list[dt.date]:
    """count dates between start and end, evenly apart, each in the middle of its share of the days."""
    days = (end - start).days
    return [start + dt.timedelta(days=days * (2 * n + 1) // (2 * count)) for n in range(count)]


def room_for(start: dt.date, end: dt.date) -> int:
    """How many visits fit from start to end, MIN_GAP_DAYS apart. At least one, on any day left."""
    days = (end - start).days
    return max(1, days // MIN_GAP_DAYS) if days >= 0 else 0


def pick_contracts(contracts: Iterable[Contract], today: dt.date) -> tuple[list[Contract], list[Review]]:
    """The ASCs to plan visits for: not over, with visits left, and never two on the same days. Of overlapping ones
    the latest started wins. A renewal that starts after the current ASC ends doesn't overlap: both are planned."""
    chosen: list[Contract] = []
    reviews: list[Review] = []
    for contract in sorted(contracts, key=lambda c: (c.start, c.id), reverse=True):
        if contract.end < today or contract.start > contract.end:
            continue
        if contract.visits_included is None:
            reviews.append(Review("NO_VISIT_COUNT", "The ASC has no number of visits.", contract.id))
            continue
        if not contract.left:
            continue
        other = next((c for c in chosen if c.start <= contract.end and contract.start <= c.end), None)
        if other is not None:
            message = "Another ASC of this machine runs on the same days and is the one planned."
            reviews.append(Review("OVERLAPPING_ASC", message, contract.id))
            continue
        chosen.append(contract)
    return sorted(chosen, key=lambda c: c.start), reviews


# --------------------------------------------------------------------------------------------- the plan


@dataclass(frozen=True)
class _Wanted:
    service: Service
    row: Existing | None


def plan_machine(machine: Machine, today: dt.date, *, respread: bool = False) -> Plan:
    """What to create, change and cancel for one machine. respread: its ASC changed, so work out the dates again."""
    plan = Plan()
    chosen, plan.reviews = pick_contracts(machine.contracts, today)
    visits: list[_Wanted] = []
    for contract in chosen:
        visits += _asc_visits(machine, contract, today, respread, plan.reviews)
    wanted = _merge(visits, _warranty_steps(machine, today), {c.id: c for c in chosen}, today)

    kept = {w.row.id for w in wanted if w.row is not None}
    running = {c.id for c in machine.contracts if c.end >= today}
    for row in machine.existing:
        if row.fixed:
            if row.status in OPEN and row.contract_id is not None and row.contract_id not in running:
                plan.reviews.append(
                    Review("ASC_OVER", "A service changed by hand is still open but its ASC is over.", row.contract_id)
                )
        elif row.id not in kept and row.source != "Model":
            plan.changes.append(Change("Cancel", None, row.id, _why_cancelled(row, machine, today)))
    updates: list[Change] = []
    creates: list[Change] = []
    step_row = {r.step_id: r.id for r in machine.existing if r.step_id is not None and r.id in kept}
    for item in wanted:
        if item.row is None:
            creates.append(Change("Create", item.service))
        elif _as_service(item.row) == item.service:
            continue
        elif item.service.step_id is not None and step_row.get(item.service.step_id, item.row.id) != item.row.id:
            # The step is on another row that also stays: two updates could break the unique key half way.
            plan.changes.append(Change("Cancel", None, item.row.id, "Planned again with a warranty service."))
            creates.append(Change("Create", item.service))
        else:
            updates.append(Change("Update", item.service, item.row.id))
    plan.changes += updates + creates
    return plan


def _asc_visits(
    machine: Machine, contract: Contract, today: dt.date, respread: bool, reviews: list[Review]
) -> list[_Wanted]:
    assert contract.visits_included is not None
    rows = [r for r in machine.existing if r.contract_id == contract.id and r.period_no is not None]
    fixed = [r for r in rows if r.fixed]
    # Rows of the contract that nobody touched, soonest first.
    free = sorted((r for r in rows if not r.fixed), key=lambda r: (r.due_date or dt.date.max, r.period_no or 0))
    owed = max(0, contract.left - sum(not r.visit_counted for r in fixed))
    start = max(today, contract.start)
    # Services a person fixed on days still to come take up room too.
    ahead = sum(r.due_date is not None and start <= r.due_date <= contract.end for r in fixed)
    taken = {r.period_no for r in fixed}
    unused = [n for n in range(1, contract.visits_included + 1) if n not in taken]
    # Visits used can be corrected by hand below the services done: never plan more than the ASC includes.
    owed = min(owed, len(unused))
    count = min(owed, max(0, room_for(start, contract.end) - ahead))

    outside = any(r.due_date is None or not contract.start <= r.due_date <= contract.end for r in free)
    if len(free) > owed or count > len(free) or outside or (respread and free):
        numbers = unused[-count:] if count else []
        dates = spread(count, start, contract.end) if count else []
        by_number = {r.period_no: r for r in free}
        slots = [(number, date, by_number.get(number)) for number, date in zip(numbers, dates, strict=True)]
    else:
        slots = [(r.period_no or 0, r.due_date or start, r) for r in free]
    if len(slots) < owed:
        message = f"{owed - len(slots)} of the {owed} visits left do not fit before the ASC ends."
        reviews.append(Review("VISITS_DO_NOT_FIT", message, contract.id))

    branch = contract.branch_id or machine.selling_branch_id
    engineer = contract.engineer_id or machine.engineer_id
    return [
        _Wanted(
            Service("ASC", date, contract_id=contract.id, period_no=number, branch_id=branch, engineer_id=engineer),
            row,
        )
        for number, date, row in slots
    ]


def _warranty_steps(machine: Machine, today: dt.date) -> list[_Wanted]:
    """The model's steps inside the warranty: those already planned, and new ones that are not past."""
    warranty = machine.warranty
    if warranty is None or warranty.over(today, machine.current_hmr):
        # Like an ASC, a warranty that is over keeps nothing planned.
        return []
    # As for an ASC visit: the running contract's branch and engineer, else the machine's own.
    running = [c for c in machine.contracts if c.start <= today <= c.end]
    contract = max(running, key=lambda c: (c.start, c.id), default=None)
    branch = (contract.branch_id if contract else None) or machine.selling_branch_id
    engineer = (contract.engineer_id if contract else None) or machine.engineer_id
    big = 10**9
    steps = sorted(machine.steps, key=lambda s: (s.due_at_hmr or big, s.due_after_days or big, s.id))
    rows = {r.step_id: r for r in machine.existing if r.step_id is not None}
    done = [i for i, s in enumerate(steps) if s.id in rows and rows[s.id].status == "Done"]
    last_done = max(done, default=-1)
    wanted: list[_Wanted] = []
    for index, step in enumerate(steps):
        row = rows.get(step.id)
        if index < last_done or (row is not None and row.fixed):
            continue
        date = (
            machine.schedule_start + dt.timedelta(days=step.due_after_days)
            if machine.schedule_start is not None and step.due_after_days is not None
            else None
        )
        if date is None and step.due_at_hmr is None:
            continue
        if date is not None and not warranty.start <= date <= warranty.end:
            continue
        if step.due_at_hmr is not None and warranty.hours_limit and step.due_at_hmr > warranty.hours_limit:
            continue
        if row is None and _past(step, date, machine.current_hmr, today):
            continue
        service = Service(
            "Warranty",
            date,
            due_hmr=step.due_at_hmr,
            step_id=step.id,
            branch_id=branch,
            engineer_id=engineer,
        )
        wanted.append(_Wanted(service, row))
    return wanted


def _past(step: Step, date: dt.date | None, hmr: Decimal | None, today: dt.date) -> bool:
    if date is not None and date < today:
        return True
    return step.due_at_hmr is not None and hmr is not None and hmr > step.due_at_hmr + step.tolerance_hmr


def _merge(
    visits: list[_Wanted], steps: list[_Wanted], contracts: dict[int, Contract], today: dt.date
) -> list[_Wanted]:
    """Put each warranty step on the ASC visit it already shares a row with, else the nearest within MERGE_DAYS."""
    result = list(visits)
    merged: set[int] = set()
    alone: list[_Wanted] = []
    # Steps that share a row already choose first, so the pairs stay the same from one run to the next.
    for step in sorted(steps, key=lambda s: s.row is None or s.row.contract_id is None):
        date = step.service.due_date
        best: int | None = None
        if date is not None:
            options = []
            for i, visit in enumerate(result):
                if i in merged or visit.service.contract_id is None or visit.service.due_date is None:
                    continue
                contract = contracts[visit.service.contract_id]
                same_row = step.row is not None and visit.row is not None and visit.row.id == step.row.id
                gap = abs((visit.service.due_date - date).days)
                if gap <= MERGE_DAYS and contract.start <= date <= contract.end and (same_row or date >= today):
                    options.append((not same_row, gap, i))
            best = min(options)[2] if options else None
        if best is None:
            alone.append(step)
            continue
        merged.add(best)
        visit = result[best]
        service = replace(visit.service, due_date=date, due_hmr=step.service.due_hmr, step_id=step.service.step_id)
        # Keep a row either of them has; the other's own row, if any, is cancelled.
        result[best] = _Wanted(service, visit.row or step.row)
    # A step that no longer shares a visit's row needs a row of its own.
    used = {w.row.id for w in result if w.row is not None}
    return result + [replace(s, row=None) if s.row is not None and s.row.id in used else s for s in alone]


def _as_service(row: Existing) -> Service:
    return Service(
        row.source,
        row.due_date,
        row.due_hmr,
        row.step_id,
        row.contract_id,
        row.period_no,
        row.branch_id,
        row.engineer_id,
    )


def _why_cancelled(row: Existing, machine: Machine, today: dt.date) -> str:
    if row.contract_id is None:
        if machine.warranty is None or machine.warranty.over(today, machine.current_hmr):
            return "The warranty is over."
        return "No longer due under the warranty, or now part of an ASC visit."
    contract = next((c for c in machine.contracts if c.id == row.contract_id), None)
    if contract is None or contract.end < today:
        return "The ASC is over."
    if not contract.left:
        return "All visits of the ASC are used."
    return "Fewer visits are left on the ASC, or another ASC is planned."
