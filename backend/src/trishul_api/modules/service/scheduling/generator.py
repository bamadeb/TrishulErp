"""Keeps svc.planned_service in line with the warranties and ASCs: loads machines, asks rules.plan_machine what to
change, saves it.

Nothing runs by itself until automatic updates are switched on (core.system_setting SERVICE_SCHEDULE_AUTOMATIC),
which is after someone has seen the preview. Then saving an ASC or a machine plans that machine again, and TrishulJobs
checks every machine each night (visits used, engineers, hour meters, model schedules, ASCs and warranties that ended).
"""

import datetime as dt
import logging
from collections import defaultdict
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from itertools import batched
from typing import Any

from sqlalchemy import and_, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.db.models import (
    ContractCoverage,
    ContractVisit,
    Customer,
    Employee,
    MachineEngineer,
    MachineUnit,
    PlannedService,
    PlannedServiceChange,
    ServiceContract,
    ServiceScheduleTemplate,
    SystemSetting,
)
from trishul_api.modules.service.contracts.visit_days import india_date
from trishul_api.modules.service.machines.maintenance import start_date
from trishul_api.modules.service.scheduling.rules import (
    OPEN,
    Contract,
    Existing,
    Machine,
    Plan,
    Service,
    Step,
    Warranty,
    plan_machine,
)

log = logging.getLogger(__name__)

ASC = "ASC"
GENERATED = ("ASC", "Warranty")
AUTOMATIC_KEY = "SERVICE_SCHEDULE_AUTOMATIC"
_IN_LIMIT = 1000
"""SQL Server takes at most 2,100 parameters in a statement."""
_NIGHTLY_BATCH = 200


def now() -> dt.datetime:
    return dt.datetime.now(dt.UTC).replace(tzinfo=None)


def today_in_india() -> dt.date:
    return india_date(now())


# ------------------------------------------------------------------------------------- the automatic switch


def _setting(db: Session) -> SystemSetting | None:
    return db.scalars(
        select(SystemSetting)
        .where(SystemSetting.setting_key == AUTOMATIC_KEY, SystemSetting.company_id.is_(None), SystemSetting.is_active)
        .limit(1)
    ).first()


def is_automatic(db: Session) -> bool:
    row = _setting(db)
    return row is not None and row.setting_value == "1"


def set_automatic(db: Session, on: bool, user_id: int) -> None:
    row = _setting(db)
    if row is None:
        row = SystemSetting(
            company_id=None,
            setting_key=AUTOMATIC_KEY,
            data_type="Boolean",
            description="The service schedule follows ASC changes and is checked every night (1 = on)",
            created_by_user_id=user_id,
        )
        db.add(row)
    row.setting_value = "1" if on else "0"
    row.updated_at = now()
    row.updated_by_user_id = user_id
    db.commit()


# ------------------------------------------------------------------------------------------------ planning


@dataclass(frozen=True)
class Names:
    serial_number: str
    customer_name: str | None


@dataclass(frozen=True)
class PlannedMachine:
    machine: Machine
    names: Names
    plan: Plan


class ScheduleGenerator:
    def __init__(self, db: Session, user_id: int | None, today: dt.date | None = None) -> None:
        self._db = db
        self._user_id = user_id
        self._today = today or today_in_india()

    def machine_ids(self, branch_id: int | None = None) -> list[int]:
        """Machines with an ASC or a warranty (and a model schedule) that is not over, or with open services planned
        from them (to cancel when it is over)."""
        with_asc = (
            select(ContractCoverage.machine_unit_id)
            .join(ServiceContract, ServiceContract.id == ContractCoverage.service_contract_id)
            .where(ContractCoverage.is_active, *_live_asc(), ServiceContract.end_date >= self._today)
        )
        with_visits = select(PlannedService.machine_unit_id).where(
            PlannedService.is_active, PlannedService.source.in_(GENERATED), PlannedService.status.in_(sorted(OPEN))
        )
        under_warranty = select(MachineUnit.id).where(
            *_under_warranty(self._today),
            MachineUnit.model_id.in_(
                select(ServiceScheduleTemplate.machine_model_id).where(ServiceScheduleTemplate.is_active)
            ),
        )
        if branch_id is not None:
            with_asc = with_asc.where(ServiceContract.branch_id == branch_id)
            with_visits = with_visits.where(PlannedService.branch_id == branch_id)
            under_warranty = under_warranty.where(MachineUnit.sold_by_branch_id == branch_id)
        return sorted({*self._db.scalars(with_asc), *self._db.scalars(with_visits), *self._db.scalars(under_warranty)})

    def warranty_without_services(self, branch_id: int | None, actor: CurrentUser) -> int:
        """Machines under warranty whose model has no schedule: nothing can be planned for them."""
        statement = select(func.count()).where(
            *_under_warranty(self._today),
            MachineUnit.model_id.not_in(
                select(ServiceScheduleTemplate.machine_model_id).where(ServiceScheduleTemplate.is_active)
            ),
        )
        if branch_id is not None:
            statement = statement.where(MachineUnit.sold_by_branch_id == branch_id)
        elif actor.branch_ids is not None:
            statement = statement.where(MachineUnit.sold_by_branch_id.in_(sorted(actor.branch_ids) or [0]))
        if actor.principal_ids is not None:
            statement = statement.where(MachineUnit.principal_id.in_(sorted(actor.principal_ids) or [0]))
        return self._db.scalar(statement) or 0

    def plan(
        self, machine_ids: Iterable[int], *, actor: CurrentUser | None = None, respread: bool = False
    ) -> list[PlannedMachine]:
        """actor: leave out machines of brands they don't see, or with an ASC of a branch they can't use."""
        planned: list[PlannedMachine] = []
        for chunk in batched(machine_ids, _IN_LIMIT, strict=False):
            for machine, names, branches, principal_id in self._load(chunk):
                if actor is not None and not (
                    actor.can_see_principal(principal_id) and _uses_branches(actor, branches)
                ):
                    continue
                planned.append(PlannedMachine(machine, names, plan_machine(machine, self._today, respread=respread)))
        return planned

    def save(self, planned: Sequence[PlannedMachine]) -> None:
        """Write the changes and their history. Does not commit. Cancel, change, create, each sent to the database
        before the next, so a unique key is free before it is used again."""
        rows = self._rows([c.existing_id for p in planned for c in p.plan.changes if c.existing_id is not None])
        for action in ("Cancel", "Update"):
            for item in planned:
                for change in item.plan.changes:
                    if change.action != action or change.existing_id is None:
                        continue
                    row = rows[change.existing_id]
                    if change.service is None:
                        self._history(row.id, "Cancelled", row.due_date, None, change.reason)
                        row.status = "Cancelled"
                    else:
                        if row.due_date != change.service.due_date:
                            self._history(
                                row.id, "Moved", row.due_date, change.service.due_date, "The ASC or warranty changed."
                            )
                        if row.engineer_employee_id != change.service.engineer_id:
                            self._history(row.id, "Assigned", None, None, "The ASC's or machine's engineer changed.")
                        _fill(row, change.service)
                    row.updated_at, row.updated_by_user_id = now(), self._user_id
            self._db.flush()
        created: list[PlannedService] = []
        for item in planned:
            for change in item.plan.changes:
                if change.action == "Create" and change.service is not None:
                    row = PlannedService(
                        machine_unit_id=item.machine.id,
                        status="Upcoming",
                        changed_by_hand=False,
                        created_by_user_id=self._user_id,
                    )
                    _fill(row, change.service)
                    created.append(row)
        self._db.add_all(created)
        self._db.flush()
        for row in created:
            self._history(row.id, "Created", None, row.due_date, None)
        self._db.flush()

    # ------------------------------------------------------------------ helpers

    def _history(
        self, row_id: int, action: Any, from_date: dt.date | None, to_date: dt.date | None, reason: str | None
    ) -> None:
        add_history(self._db, row_id, action, self._user_id, from_date, to_date, reason)

    def _rows(self, ids: Sequence[int]) -> dict[int, PlannedService]:
        found: dict[int, PlannedService] = {}
        for chunk in batched(ids, _IN_LIMIT, strict=False):
            found |= {r.id: r for r in self._db.scalars(select(PlannedService).where(PlannedService.id.in_(chunk)))}
        return found

    def _load(self, ids: Collection[int]) -> list[tuple[Machine, Names, set[int | None], int]]:
        db = self._db
        active_engineers = select(Employee.id).where(Employee.is_active)
        contracts: dict[int, list[Contract]] = defaultdict(list)
        for row in db.execute(
            select(
                ContractCoverage.machine_unit_id,
                ServiceContract.id,
                ServiceContract.start_date,
                ServiceContract.end_date,
                ServiceContract.visits_included,
                ServiceContract.visits_used,
                ServiceContract.branch_id,
                Employee.id.label("engineer_id"),
            )
            .join(ServiceContract, ServiceContract.id == ContractCoverage.service_contract_id)
            .outerjoin(Employee, and_(Employee.id == ServiceContract.engineer_employee_id, Employee.is_active))
            .where(ContractCoverage.machine_unit_id.in_(ids), ContractCoverage.is_active, *_live_asc())
            .distinct()
        ):
            contracts[row.machine_unit_id].append(
                Contract(
                    id=row.id,
                    start=row.start_date,
                    end=row.end_date,
                    visits_included=row.visits_included,
                    visits_used=row.visits_used,
                    branch_id=row.branch_id,
                    engineer_id=row.engineer_id,
                )
            )
        existing: dict[int, list[Existing]] = defaultdict(list)
        for service, visits in db.execute(
            select(PlannedService, ContractVisit.visits)
            .outerjoin(
                ContractVisit,
                and_(
                    ContractVisit.service_call_id == PlannedService.service_call_id,
                    ContractVisit.service_contract_id == PlannedService.service_contract_id,
                ),
            )
            .where(
                PlannedService.machine_unit_id.in_(ids), PlannedService.is_active, PlannedService.status != "Cancelled"
            )
        ):
            existing[service.machine_unit_id].append(_existing(service, bool(visits)))
        engineers = dict(
            db.execute(
                select(MachineEngineer.machine_unit_id, MachineEngineer.engineer_employee_id).where(
                    MachineEngineer.machine_unit_id.in_(ids), MachineEngineer.engineer_employee_id.in_(active_engineers)
                )
            )
            .tuples()
            .all()
        )
        steps: dict[int, list[Step]] = defaultdict(list)
        for step in db.scalars(select(ServiceScheduleTemplate).where(ServiceScheduleTemplate.is_active)):
            steps[step.machine_model_id].append(
                Step(step.id, step.service_name, step.due_at_hmr, step.due_after_days, step.tolerance_hmr or 0)
            )
        loaded = []
        for unit, customer_name in db.execute(
            select(MachineUnit, Customer.name)
            .outerjoin(Customer, Customer.id == MachineUnit.customer_id)
            .where(MachineUnit.id.in_(ids))
            .order_by(MachineUnit.id)
        ):
            # A machine that was removed keeps no plan.
            warranty = _warranty(unit) if unit.is_active and unit.status != "Scrapped" else None
            machine = Machine(
                id=unit.id,
                schedule_start=start_date(unit)[0],
                current_hmr=unit.current_hmr,
                selling_branch_id=unit.sold_by_branch_id,
                engineer_id=engineers.get(unit.id),
                warranty=warranty,
                steps=tuple(steps[unit.model_id]) if warranty is not None else (),
                contracts=tuple(contracts[unit.id]) if unit.is_active else (),
                existing=tuple(existing[unit.id]),
            )
            branches: set[int | None] = {c.branch_id for c in machine.contracts if c.end >= self._today}
            branches |= {e.branch_id for e in machine.existing if e.status in OPEN}
            if not branches:  # only a warranty: the branch that sold it
                branches = {unit.sold_by_branch_id}
            loaded.append((machine, Names(unit.serial_number, customer_name), branches, unit.principal_id))
        return loaded


def replan_after_change(db: Session, machine_ids: Collection[int], user_id: int, *, respread: bool = False) -> None:
    """After an ASC or a machine was changed, before the commit. Does nothing until automatic updates are on. A problem
    here never
    stops the change from being saved: the nightly check plans the machine again."""
    if not machine_ids or not is_automatic(db):
        return
    db.flush()
    try:
        with db.begin_nested():
            generator = ScheduleGenerator(db, user_id)
            generator.save(generator.plan(machine_ids, respread=respread))
    except SQLAlchemyError:
        log.exception("Could not plan the services of machines %s", sorted(machine_ids))


def refresh_all(db: Session, user_id: int) -> int:
    """The nightly check. Commits in batches; a batch that fails is logged and tried again the next night."""
    if not is_automatic(db):
        return 0
    generator = ScheduleGenerator(db, user_id)
    ids = generator.machine_ids()
    changed = 0
    for batch in batched(ids, _NIGHTLY_BATCH, strict=False):
        try:
            planned = generator.plan(batch)
            generator.save(planned)
            db.commit()
            changed += sum(len(p.plan.changes) for p in planned)
        except SQLAlchemyError:
            db.rollback()
            log.exception("Service schedule: %d machines from %d not checked", len(batch), batch[0])
    return changed


def add_history(
    db: Session,
    row_id: int,
    action: Any,
    user_id: int | None,
    from_date: dt.date | None = None,
    to_date: dt.date | None = None,
    reason: str | None = None,
) -> None:
    db.add(
        PlannedServiceChange(
            planned_service_id=row_id,
            action=action,
            from_date=from_date,
            to_date=to_date,
            reason=reason,
            created_by_user_id=user_id,
        )
    )


def _under_warranty(today: dt.date) -> tuple[Any, ...]:
    return (MachineUnit.is_active, MachineUnit.status != "Scrapped", MachineUnit.warranty_end_date >= today)


def _warranty(unit: MachineUnit) -> Warranty | None:
    """From the commissioning (or sale) date when only its end was entered."""
    start = unit.warranty_start_date or start_date(unit)[0]
    if start is None or unit.warranty_end_date is None:
        return None
    return Warranty(start, unit.warranty_end_date, unit.warranty_hours_limit)


def _live_asc() -> tuple[Any, ...]:
    return (ServiceContract.contract_type == ASC, ServiceContract.is_active, ServiceContract.status == "Active")


def _uses_branches(actor: CurrentUser, branches: set[int | None]) -> bool:
    """A contract without a branch is only for users of every branch, as in the ASC list."""
    return actor.branch_ids is None or all(b is not None and b in actor.branch_ids for b in branches)


def _existing(row: PlannedService, visit_counted: bool) -> Existing:
    return Existing(
        id=row.id,
        status=row.status,
        due_date=row.due_date,
        due_hmr=row.due_hmr,
        step_id=row.schedule_template_id,
        contract_id=row.service_contract_id,
        period_no=row.period_no,
        source=row.source,
        branch_id=row.branch_id,
        engineer_id=row.engineer_employee_id,
        changed_by_hand=bool(row.changed_by_hand),
        visit_counted=visit_counted,
    )


def _fill(row: PlannedService, service: Service) -> None:
    row.source = service.source
    row.due_date = service.due_date
    row.original_due_date = service.due_date
    row.due_hmr = service.due_hmr
    row.schedule_template_id = service.step_id
    row.service_contract_id = service.contract_id
    row.period_no = service.period_no
    row.branch_id = service.branch_id
    row.engineer_employee_id = service.engineer_id
