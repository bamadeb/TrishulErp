"""Maintenance schedule (client points 68 and 69): periodic services per machine model, and what each machine is due.

  * svc.service_schedule_template   the model's schedule: named steps due at an hour-meter reading (e.g. 250 h)
                                    and / or a number of days after commissioning (or sale), with a tolerance.
  * core.machine_meter_reading      every hour-meter (HMR) reading; the latest is copied to the machine
                                    (core.machine_unit.current_hmr). Service reports add one when submitted.
  * svc.planned_service             a step marked Done or Skipped on a machine (optionally with its service call).

A step's status is worked out, not stored: Done / Skipped when marked; Missed when a later step is done, or when
a later step is overdue too (only the latest overdue step is the service due now, so a machine with years of
unmarked history shows one due service, not all of them); otherwise Overdue (hours past due + tolerance, or the
due day passed), Due (within the tolerance / DUE_SOON_HOURS or DUE_SOON_DAYS of it) or Upcoming. "Whichever comes
first": a step is due by hours or by date. The next step is the first that is not Done, Skipped or Missed. The due
list and the maintenance alert use only each machine's next step, so a machine is one line, not many; and they
leave out machines whose schedule is finished (its last step overdue: every service has passed, none is next), and
machines with services planned from a warranty or an ASC: those are on the service schedule, with a date, an engineer
and their own reminders (service/scheduling), so no service is listed or alerted twice.
"""

import datetime as dt
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal, cast

from pydantic import Field, model_validator
from sqlalchemy import exists, func, select
from sqlalchemy.orm import InstrumentedAttribute, Session

from trishul_api.auth.deps import RequestScope
from trishul_api.common.concurrency import check_row_version
from trishul_api.common.errors import ApiError, NotFound
from trishul_api.common.schemas import ApiModel, InputModel, RowVersion, UtcDateTime
from trishul_api.common.scoping import scope_conditions
from trishul_api.db.models import (
    Branch,
    Customer,
    MachineMeterReading,
    MachineModel,
    MachineUnit,
    PlannedService,
    PlannedServiceAction,
    PlannedServiceChange,
    Principal,
    ServiceCall,
    ServiceScheduleTemplate,
)

DUE_SOON_HOURS = 50
"""A step is due this many hours before its reading (or its tolerance, if larger)."""
DUE_SOON_DAYS = 15
"""A step is due this many days before its date."""
READINGS_SHOWN = 10

StepStatus = Literal["Done", "Skipped", "Missed", "Overdue", "Due", "Upcoming"]
OPEN_STATUSES: frozenset[str] = frozenset({"Overdue", "Due", "Upcoming"})


# ---------------------------------------------------------------------------------------------- schemas


class ScheduleStepIn(InputModel):
    service_name: str = Field(min_length=1, max_length=80, description="e.g. 250 Hr service")
    due_at_hmr: int | None = Field(None, ge=1, le=1_000_000, description="Due at this hour-meter reading.")
    due_after_days: int | None = Field(
        None, ge=1, le=7300, description="Or this many days after commissioning (or sale), whichever comes first."
    )
    tolerance_hmr: int | None = Field(None, ge=0, le=1000, description="Hours allowed either side of the reading.")
    is_free: bool = False

    @model_validator(mode="after")
    def _when(self) -> "ScheduleStepIn":
        if self.due_at_hmr is None and self.due_after_days is None:
            raise ValueError("Give the hour-meter reading, the days, or both.")
        return self


class ScheduleStepOut(ApiModel):
    id: int
    service_name: str
    due_at_hmr: int | None
    due_after_days: int | None
    tolerance_hmr: int | None
    is_free: bool
    row_version: RowVersion


class ScheduleModelItem(ApiModel):
    """A machine model and how many schedule steps it has."""

    model_id: int
    model_code: str
    model_name: str
    principal_name: str
    steps: int


class MeterReadingIn(InputModel):
    reading_hmr: Decimal = Field(ge=0, max_digits=10, decimal_places=1)
    reading_at: UtcDateTime | None = Field(None, description="When it was read; now if empty.")


class MeterReadingOut(ApiModel):
    id: int
    reading_hmr: Decimal
    reading_at: UtcDateTime
    source: str
    call_no: str | None


class MachineServiceStep(ApiModel):
    step_id: int
    service_name: str
    is_free: bool
    due_at_hmr: int | None
    tolerance_hmr: int | None
    due_date: dt.date | None = Field(description="Commissioning (or sale) date plus the step's days.")
    status: StepStatus
    reason: str = Field(description="Why it has this status, in words.")
    done_on: dt.date | None = Field(description="When it was marked done / skipped (or its call finished).")
    call_id: int | None
    call_no: str | None


class MachineMaintenance(ApiModel):
    machine_id: int
    current_hmr: Decimal | None
    hmr_updated_at: UtcDateTime | None
    start_date: dt.date | None = Field(description="Commissioning date, or else the sale date: day 0 of the schedule.")
    start_date_source: Literal["Commissioning", "Sale"] | None
    has_schedule: bool = Field(description="The machine's model has schedule steps.")
    steps: list[MachineServiceStep]
    next_step: MachineServiceStep | None
    readings: list[MeterReadingOut] = Field(description="Latest first (at most 10).")


class StepDecisionIn(InputModel):
    status: Literal["Done", "Skipped"]
    service_call_id: int | None = Field(None, gt=0, description="The call that did the service, if any.")


class MaintenanceDueItem(ApiModel):
    machine_id: int
    serial_number: str
    model_name: str
    principal_id: int
    principal_code: str
    customer_id: int | None
    customer_name: str | None
    branch_id: int | None
    branch_name: str | None
    current_hmr: Decimal | None
    hmr_updated_at: UtcDateTime | None
    step_id: int
    service_name: str
    is_free: bool
    due_at_hmr: int | None
    due_date: dt.date | None
    status: Literal["Overdue", "Due"]
    reason: str


# ---------------------------------------------------------------------------------------------- the rules


@dataclass(frozen=True)
class _Step:
    id: int
    name: str
    due_at_hmr: int | None
    due_after_days: int | None
    tolerance_hmr: int | None
    is_free: bool


@dataclass(frozen=True)
class _Mark:
    status: Literal["Done", "Skipped"]
    on: dt.date | None
    call_id: int | None
    call_no: str | None


def ordered(steps: Iterable[_Step]) -> list[_Step]:
    big = 10**9
    return sorted(steps, key=lambda s: (s.due_at_hmr or big, s.due_after_days or big, s.id))


def step_statuses(
    steps: Sequence[_Step],
    marks: dict[int, _Mark],
    hmr: Decimal | None,
    start: dt.date | None,
    today: dt.date,
    due_soon_days: int = DUE_SOON_DAYS,
) -> list[MachineServiceStep]:
    """Each step of a machine's schedule (already ordered) with its status. Pure: no database."""
    last_marked = max((i for i, s in enumerate(steps) if s.id in marks and marks[s.id].status == "Done"), default=-1)
    out: list[MachineServiceStep] = []
    for index, step in enumerate(steps):
        due_date = start + dt.timedelta(days=step.due_after_days) if start and step.due_after_days else None
        mark = marks.get(step.id)
        if mark is not None:
            status: StepStatus = mark.status
            reason = f"Marked {mark.status.lower()}" + (f" with call {mark.call_no}" if mark.call_no else "")
        elif index < last_marked:
            status, reason = "Missed", "A later service was done."
        else:
            status, reason = _open_status(step, due_date, hmr, start, today, due_soon_days)
        out.append(
            MachineServiceStep(
                step_id=step.id,
                service_name=step.name,
                is_free=step.is_free,
                due_at_hmr=step.due_at_hmr,
                tolerance_hmr=step.tolerance_hmr,
                due_date=due_date,
                status=status,
                reason=reason,
                done_on=mark.on if mark else None,
                call_id=mark.call_id if mark else None,
                call_no=mark.call_no if mark else None,
            )
        )
    # Of several overdue steps nobody marked, only the latest is the service due now; the earlier ones were missed.
    overdue = [i for i, s in enumerate(out) if s.status == "Overdue"]
    for i in overdue[:-1]:
        out[i] = out[i].model_copy(
            update={"status": "Missed", "reason": f"A later service is already due ({out[overdue[-1]].service_name})."}
        )
    return out


def schedule_finished(steps: Sequence[MachineServiceStep]) -> bool:
    """Every service of the schedule has passed: the last step is overdue, so there is no next one to plan."""
    return bool(steps) and steps[-1].status == "Overdue"


def next_step(steps: Sequence[MachineServiceStep]) -> MachineServiceStep | None:
    return next((s for s in steps if s.status in OPEN_STATUSES), None)


def _open_status(
    step: _Step,
    due_date: dt.date | None,
    hmr: Decimal | None,
    start: dt.date | None,
    today: dt.date,
    due_soon_days: int,
) -> tuple[StepStatus, str]:
    reasons: list[str] = []
    status: StepStatus = "Upcoming"
    if step.due_at_hmr is not None:
        if hmr is None:
            reasons.append(f"due at {step.due_at_hmr} h; no hour-meter reading yet")
        else:
            tolerance = step.tolerance_hmr or 0
            reading = float(hmr)
            if reading > step.due_at_hmr + tolerance:
                status = "Overdue"
                reasons.append(f"due at {step.due_at_hmr} h, now {_hours(hmr)} h")
            elif reading >= step.due_at_hmr - max(tolerance, DUE_SOON_HOURS):
                status = "Due"
                reasons.append(f"due at {step.due_at_hmr} h, now {_hours(hmr)} h")
            else:
                reasons.append(f"due at {step.due_at_hmr} h, now {_hours(hmr)} h")
    if step.due_after_days is not None:
        if due_date is None:
            reasons.append(f"{step.due_after_days} days after commissioning; no commissioning or sale date")
        elif today > due_date:
            status = "Overdue"
            reasons.append(f"due on {due_date:%d %b %Y}")
        else:
            if (due_date - today).days <= due_soon_days and status != "Overdue":
                status = "Due"
            reasons.append(f"due on {due_date:%d %b %Y}")
    text = "; ".join(reasons)
    return status, text[:1].upper() + text[1:] + "."


def _hours(value: Decimal) -> str:
    return f"{value:.1f}".rstrip("0").rstrip(".")


def start_date(machine: Any) -> tuple[dt.date | None, Literal["Commissioning", "Sale"] | None]:
    if machine.commissioning_date is not None:
        return machine.commissioning_date, "Commissioning"
    if machine.sale_date is not None:
        return machine.sale_date, "Sale"
    return None, None


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC).replace(tzinfo=None)


# ---------------------------------------------------------------------------------------------- readings


def record_reading(
    db: Session,
    machine: MachineUnit,
    reading: Decimal,
    at: dt.datetime,
    source: str,
    user_id: int | None,
    service_call_id: int | None = None,
) -> MachineMeterReading:
    """Keep the reading and, if it is the latest, copy it to the machine. Does not commit."""
    row = MachineMeterReading(
        machine_unit_id=machine.id,
        reading_hmr=reading,
        reading_at=at,
        source=source,
        service_call_id=service_call_id,
        recorded_by_user_id=user_id,
        created_by_user_id=user_id,
    )
    db.add(row)
    if machine.hmr_updated_at is None or at >= machine.hmr_updated_at:
        machine.current_hmr = reading
        machine.hmr_updated_at = at
    return row


def record_report_reading(
    db: Session, call: ServiceCall, reading: Decimal | None, user_id: int | None, at: dt.datetime
) -> None:
    """A submitted service report's hour-meter reading goes on the call's machine (once per call and value)."""
    if reading is None or call.machine_unit_id is None:
        return
    already = db.scalar(
        select(func.count(MachineMeterReading.id)).where(
            MachineMeterReading.service_call_id == call.id,
            MachineMeterReading.reading_hmr == reading,
            MachineMeterReading.is_active,
        )
    )
    machine = db.get(MachineUnit, call.machine_unit_id)
    if already or machine is None:
        return
    record_reading(db, machine, reading, at, "Service report", user_id, call.id)


# ---------------------------------------------------------------------------------------------- service


class Maintenance:
    def __init__(self, db: Session, actor_id: int, today: dt.date | None = None) -> None:
        self._db = db
        self._actor_id = actor_id
        self._today = today or dt.date.today()

    # ------------------------------------------------------------------ schedules per model
    def schedule_models(self) -> list[ScheduleModelItem]:
        steps = (
            select(ServiceScheduleTemplate.machine_model_id, func.count(ServiceScheduleTemplate.id).label("steps"))
            .where(ServiceScheduleTemplate.is_active)
            .group_by(ServiceScheduleTemplate.machine_model_id)
            .subquery()
        )
        rows = self._db.execute(
            select(
                MachineModel.id.label("model_id"),
                MachineModel.model_code,
                MachineModel.model_name,
                Principal.name.label("principal_name"),
                func.coalesce(steps.c.steps, 0).label("steps"),
            )
            .join(Principal, Principal.id == MachineModel.principal_id)
            .outerjoin(steps, steps.c.machine_model_id == MachineModel.id)
            .where(MachineModel.is_active)
            .order_by(Principal.name, MachineModel.model_name)
        ).mappings()
        return [ScheduleModelItem.model_validate(dict(row)) for row in rows]

    def schedule(self, model_id: int) -> list[ScheduleStepOut]:
        if self._db.get(MachineModel, model_id) is None:
            raise NotFound("Machine model not found.")
        rows = self._db.scalars(
            select(ServiceScheduleTemplate).where(
                ServiceScheduleTemplate.machine_model_id == model_id, ServiceScheduleTemplate.is_active
            )
        ).all()
        by_id = {row.id: row for row in rows}
        return [_step_out(by_id[step.id]) for step in ordered(_step(row) for row in rows)]

    def add_step(self, model_id: int, data: ScheduleStepIn) -> list[ScheduleStepOut]:
        if self._db.get(MachineModel, model_id) is None:
            raise NotFound("Machine model not found.")
        self._db.add(
            ServiceScheduleTemplate(machine_model_id=model_id, created_by_user_id=self._actor_id, **_fields(data))
        )
        self._db.commit()
        return self.schedule(model_id)

    def update_step(self, step_id: int, expected: bytes, data: ScheduleStepIn) -> list[ScheduleStepOut]:
        row = self._step_row(step_id)
        check_row_version(row.row_version, expected)
        for key, value in _fields(data).items():
            setattr(row, key, value)
        row.updated_at, row.updated_by_user_id = _now(), self._actor_id
        self._db.commit()
        return self.schedule(row.machine_model_id)

    def remove_step(self, step_id: int) -> list[ScheduleStepOut]:
        row = self._step_row(step_id)
        row.is_active = False
        row.updated_at, row.updated_by_user_id = _now(), self._actor_id
        self._db.commit()
        return self.schedule(row.machine_model_id)

    # ------------------------------------------------------------------ one machine
    def machine(self, machine_id: int) -> MachineMaintenance:
        machine = self._machine(machine_id)
        steps = self._steps_by_model([machine.model_id]).get(machine.model_id, [])
        marks = self._marks([machine_id]).get(machine_id, {})
        start, source = start_date(machine)
        statuses = step_statuses(steps, marks, machine.current_hmr, start, self._today)
        readings = self._db.execute(
            select(
                MachineMeterReading.id,
                MachineMeterReading.reading_hmr,
                MachineMeterReading.reading_at,
                MachineMeterReading.source,
                ServiceCall.call_no,
            )
            .outerjoin(ServiceCall, ServiceCall.id == MachineMeterReading.service_call_id)
            .where(MachineMeterReading.machine_unit_id == machine_id, MachineMeterReading.is_active)
            .order_by(MachineMeterReading.reading_at.desc(), MachineMeterReading.id.desc())
            .limit(READINGS_SHOWN)
        ).mappings()
        return MachineMaintenance(
            machine_id=machine_id,
            current_hmr=machine.current_hmr,
            hmr_updated_at=machine.hmr_updated_at,
            start_date=start,
            start_date_source=source,
            has_schedule=bool(steps),
            steps=statuses,
            next_step=next_step(statuses),
            readings=[MeterReadingOut.model_validate(dict(r)) for r in readings],
        )

    def add_reading(self, machine_id: int, data: MeterReadingIn) -> MachineMaintenance:
        machine = self._machine(machine_id)
        at = (data.reading_at or _now()).replace(tzinfo=None)
        if at > _now() + dt.timedelta(minutes=5):
            raise ApiError("The reading time is in the future.", errors={"readingAt": ["Cannot be in the future."]})
        previous = self._db.execute(
            select(MachineMeterReading.reading_hmr, MachineMeterReading.reading_at)
            .where(
                MachineMeterReading.machine_unit_id == machine_id,
                MachineMeterReading.is_active,
                MachineMeterReading.reading_at <= at,
            )
            .order_by(MachineMeterReading.reading_at.desc(), MachineMeterReading.id.desc())
            .limit(1)
        ).first()
        if previous is not None and data.reading_hmr < previous.reading_hmr:
            raise ApiError(
                "The reading is lower than an earlier one.",
                errors={
                    "readingHmr": [
                        f"Lower than {_hours(previous.reading_hmr)} h read on {previous.reading_at:%d %b %Y}."
                    ]
                },
            )
        record_reading(self._db, machine, data.reading_hmr, at, "Customer", self._actor_id)
        self._db.commit()
        return self.machine(machine_id)

    def decide_step(self, machine_id: int, step_id: int, data: StepDecisionIn) -> MachineMaintenance:
        machine = self._machine(machine_id)
        step = self._step_row(step_id)
        if step.machine_model_id != machine.model_id:
            raise ApiError("That service is not on this machine's schedule.", errors={"stepId": ["Wrong model."]})
        if data.service_call_id is not None:
            call = self._db.get(ServiceCall, data.service_call_id)
            if call is None or call.machine_unit_id != machine_id:
                raise ApiError(
                    "Choose a call of this machine.", errors={"serviceCallId": ["Not a call of this machine."]}
                )
        row = self._planned(machine_id, step_id)
        if row is not None and row.status == "Call raised":
            raise ApiError("A service call was raised for this service: finish or cancel the call instead.")
        if row is not None and row.source in (
            "Warranty",
            "ASC",
        ):  # planned from the warranty or an ASC: it keeps its plan
            self._history(row, data.status)
            row.status = data.status
            row.service_call_id = data.service_call_id
            row.updated_at, row.updated_by_user_id = _now(), self._actor_id
            self._db.commit()
            return self.machine(machine_id)
        start, _ = start_date(machine)
        if row is None:
            row = PlannedService(
                machine_unit_id=machine_id, schedule_template_id=step_id, created_by_user_id=self._actor_id
            )
            self._db.add(row)
        else:
            row.updated_at, row.updated_by_user_id = _now(), self._actor_id
        row.status = data.status
        row.service_call_id = data.service_call_id
        row.due_hmr = step.due_at_hmr
        row.due_date = start + dt.timedelta(days=step.due_after_days) if start and step.due_after_days else None
        self._db.commit()
        return self.machine(machine_id)

    def reopen_step(self, machine_id: int, step_id: int) -> MachineMaintenance:
        self._machine(machine_id)
        row = self._planned(machine_id, step_id)
        if row is not None and row.source in ("Warranty", "ASC"):
            if row.status in ("Done", "Skipped"):
                self._history(row, "Reopened")
                row.status = "Upcoming"
                row.service_call_id = None
                row.updated_at, row.updated_by_user_id = _now(), self._actor_id
                self._db.commit()
        elif row is not None:
            row.is_active = False
            row.updated_at, row.updated_by_user_id = _now(), self._actor_id
            self._db.commit()
        return self.machine(machine_id)

    # ------------------------------------------------------------------ the due list
    def due(
        self,
        scope: RequestScope,
        *,
        by_branch: bool = False,
        company_id: int | None = None,
        due_soon_days: int = DUE_SOON_DAYS,
    ) -> list[MaintenanceDueItem]:
        """Machines without planned services whose next service is due or overdue: overdue first, then soonest.

        Like the machine list, the brand narrows it; the branch (the selling branch) only when by_branch is set, as
        many machines have none."""
        steps = self._steps_by_model(None)
        if not steps:
            return []
        statement = (
            select(
                MachineUnit.id,
                MachineUnit.serial_number,
                MachineUnit.model_id,
                MachineUnit.current_hmr,
                MachineUnit.hmr_updated_at,
                MachineUnit.commissioning_date,
                MachineUnit.sale_date,
                MachineUnit.customer_id,
                MachineUnit.principal_id,
                MachineUnit.sold_by_branch_id,
                MachineModel.model_name,
                Principal.code.label("principal_code"),
                Customer.name.label("customer_name"),
                Branch.name.label("branch_name"),
            )
            .join(MachineModel, MachineModel.id == MachineUnit.model_id)
            .join(Principal, Principal.id == MachineUnit.principal_id)
            .join(Customer, Customer.id == MachineUnit.customer_id)
            .outerjoin(Branch, Branch.id == MachineUnit.sold_by_branch_id)
            .where(MachineUnit.is_active, MachineUnit.model_id.in_(sorted(steps)))
            .where(
                ~exists().where(
                    PlannedService.machine_unit_id == MachineUnit.id,
                    PlannedService.is_active,
                    PlannedService.source.in_(("Warranty", "ASC")),
                    PlannedService.status.in_(("Upcoming", "Due", "Overdue", "Call raised")),
                )
            )
        )
        # A NULL selling branch never equals the selected one, so the nullable column is fine here.
        branch = cast("InstrumentedAttribute[int]", MachineUnit.sold_by_branch_id) if by_branch else None
        statement = statement.where(*scope_conditions(scope, branch, MachineUnit.principal_id))
        if company_id is not None:
            statement = statement.where(Customer.company_id == company_id)
        machines = self._db.execute(statement).all()
        marks = self._marks([m.id for m in machines])
        found: list[MaintenanceDueItem] = []
        for m in machines:
            start, _ = start_date(m)
            statuses = step_statuses(
                steps[m.model_id], marks.get(m.id, {}), m.current_hmr, start, self._today, due_soon_days
            )
            step = next_step(statuses)
            if step is None or step.status not in ("Due", "Overdue") or schedule_finished(statuses):
                continue
            found.append(
                MaintenanceDueItem(
                    machine_id=m.id,
                    serial_number=m.serial_number,
                    model_name=m.model_name,
                    principal_id=m.principal_id,
                    principal_code=m.principal_code,
                    customer_id=m.customer_id,
                    customer_name=m.customer_name,
                    branch_id=m.sold_by_branch_id,
                    branch_name=m.branch_name,
                    current_hmr=m.current_hmr,
                    hmr_updated_at=m.hmr_updated_at,
                    step_id=step.step_id,
                    service_name=step.service_name,
                    is_free=step.is_free,
                    due_at_hmr=step.due_at_hmr,
                    due_date=step.due_date,
                    status="Overdue" if step.status == "Overdue" else "Due",
                    reason=step.reason,
                )
            )
        found.sort(key=lambda d: (d.status != "Overdue", d.due_date or dt.date.max, d.serial_number))
        return found

    # ------------------------------------------------------------------ helpers
    def _machine(self, machine_id: int) -> MachineUnit:
        machine = self._db.get(MachineUnit, machine_id)
        if machine is None:
            raise NotFound("Machine not found.")
        return machine

    def _step_row(self, step_id: int) -> ServiceScheduleTemplate:
        row = self._db.get(ServiceScheduleTemplate, step_id)
        if row is None or not row.is_active:
            raise NotFound("Schedule step not found.")
        return row

    def _history(self, row: PlannedService, action: PlannedServiceAction) -> None:
        self._db.add(
            PlannedServiceChange(
                planned_service_id=row.id,
                action=action,
                reason="Marked on the machine's page",
                created_by_user_id=self._actor_id,
            )
        )

    def _planned(self, machine_id: int, step_id: int) -> PlannedService | None:
        return self._db.scalar(
            select(PlannedService).where(
                PlannedService.machine_unit_id == machine_id,
                PlannedService.schedule_template_id == step_id,
                PlannedService.is_active,
                PlannedService.status != "Cancelled",
            )
        )

    def _steps_by_model(self, model_ids: list[int] | None) -> dict[int, list[_Step]]:
        statement = select(ServiceScheduleTemplate).where(ServiceScheduleTemplate.is_active)
        if model_ids is not None:
            statement = statement.where(ServiceScheduleTemplate.machine_model_id.in_(model_ids))
        grouped: dict[int, list[_Step]] = defaultdict(list)
        for row in self._db.scalars(statement):
            grouped[row.machine_model_id].append(_step(row))
        return {model: ordered(steps) for model, steps in grouped.items()}

    def _marks(self, machine_ids: list[int]) -> dict[int, dict[int, _Mark]]:
        if not machine_ids:
            return {}
        finished = func.coalesce(ServiceCall.completed_at, ServiceCall.closed_at)
        rows = self._db.execute(
            select(
                PlannedService.machine_unit_id,
                PlannedService.schedule_template_id,
                PlannedService.status,
                func.coalesce(PlannedService.updated_at, PlannedService.created_at).label("marked_at"),
                PlannedService.service_call_id,
                ServiceCall.call_no,
                finished.label("finished_at"),
            )
            .outerjoin(ServiceCall, ServiceCall.id == PlannedService.service_call_id)
            .where(
                PlannedService.machine_unit_id.in_(machine_ids),
                PlannedService.schedule_template_id.is_not(None),
                PlannedService.is_active,
                PlannedService.status.in_(("Done", "Skipped")),
            )
        )
        marks: dict[int, dict[int, _Mark]] = defaultdict(dict)
        for row in rows:
            when = row.finished_at or row.marked_at
            marks[row.machine_unit_id][row.schedule_template_id] = _Mark(
                status=row.status,
                on=when.date() if when else None,
                call_id=row.service_call_id,
                call_no=row.call_no,
            )
        return marks


def _step(row: ServiceScheduleTemplate) -> _Step:
    return _Step(row.id, row.service_name, row.due_at_hmr, row.due_after_days, row.tolerance_hmr, bool(row.is_free))


def _step_out(row: ServiceScheduleTemplate) -> ScheduleStepOut:
    return ScheduleStepOut(
        id=row.id,
        service_name=row.service_name,
        due_at_hmr=row.due_at_hmr,
        due_after_days=row.due_after_days,
        tolerance_hmr=row.tolerance_hmr,
        is_free=bool(row.is_free),
        row_version=row.row_version,
    )


def _fields(data: ScheduleStepIn) -> dict[str, Any]:
    return {
        "service_name": data.service_name.strip(),
        "due_at_hmr": data.due_at_hmr,
        "due_after_days": data.due_after_days,
        "tolerance_hmr": data.tolerance_hmr,
        "is_free": data.is_free,
    }
