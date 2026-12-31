"""Filling machines' warranty dates from their model's standard warranty (core.machine_model.default_warranty_*).

The warranty starts on the commissioning date, or else the sale date, and lasts the model's months; the model's hours
become the limit. Someone looks at the preview first. Only machines without any warranty date are filled, so dates
entered by hand are never changed, and a warranty that would already be over is left out: older machines may have been
sold on other terms.
"""

import datetime as dt
from collections import Counter
from dataclasses import dataclass

from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from trishul_api.auth import CurrentUser, RequestScope
from trishul_api.common.errors import Conflict
from trishul_api.common.schemas import ApiModel, InputModel
from trishul_api.common.scoping import scope_conditions
from trishul_api.db.models import Customer, MachineModel, MachineUnit, ServiceScheduleTemplate
from trishul_api.modules.service.contracts.service import plan_end_date
from trishul_api.modules.service.contracts.visit_days import india_date
from trishul_api.modules.service.machines.maintenance import start_date
from trishul_api.modules.service.scheduling.generator import now, replan_after_change

MACHINES_SHOWN = 200


class WarrantyFillIn(InputModel):
    model_id: int | None = Field(None, gt=0, description="Only machines of this model; empty = every model.")


class WarrantyFillMachine(ApiModel):
    machine_id: int
    serial_number: str
    model_code: str
    customer_name: str | None
    warranty_start_date: dt.date
    warranty_end_date: dt.date
    warranty_hours_limit: int | None


class WarrantyFillModel(ApiModel):
    model_id: int
    model_code: str
    months: int
    hours: int | None
    machines: int
    services: int = Field(description="Services on the model's schedule; 0 = nothing can be planned for it yet.")


class WarrantyFill(ApiModel):
    """What filling the warranties would do (preview), or did."""

    machines: int = Field(description="Machines that get warranty dates.")
    already_set: int = Field(description="Machines with a warranty date already: never changed.")
    over: int = Field(description="Left out: the warranty would already be over.")
    no_start: int = Field(description="Left out: no commissioning or sale date.")
    model_not_set: int = Field(description="Left out: the model has no standard warranty.")
    models: list[WarrantyFillModel]
    shown: list[WarrantyFillMachine] = Field(description="The first 200, ending soonest first.")


@dataclass(frozen=True)
class _Fill:
    machine: MachineUnit
    model: MachineModel
    customer_name: str | None
    start: dt.date
    end: dt.date


class MachineWarranties:
    def __init__(self, db: Session, actor: CurrentUser, scope: RequestScope, today: dt.date | None = None) -> None:
        self._db = db
        self._actor = actor
        self._scope = scope
        self._today = today or india_date(now())

    def preview(self, data: WarrantyFillIn) -> WarrantyFill:
        fills, counts = self._find(data)
        return self._summary(fills, counts)

    def fill(self, data: WarrantyFillIn) -> WarrantyFill:
        fills, counts = self._find(data)
        summary = self._summary(fills, counts)
        for item in fills:
            machine = item.machine
            machine.warranty_start_date = item.start
            machine.warranty_end_date = item.end
            if machine.warranty_hours_limit is None:
                machine.warranty_hours_limit = item.model.default_warranty_hours or None
            machine.warranty_type = "Standard"  # type: ignore[attr-defined]
            machine.updated_at, machine.updated_by_user_id = now(), self._actor.id
        try:
            self._db.flush()
            replan_after_change(self._db, [f.machine.id for f in fills], self._actor.id)
            self._db.commit()
        except StaleDataError as error:
            self._db.rollback()
            raise Conflict("Someone just changed one of these machines. Look at the preview again.") from error
        return summary

    def _find(self, data: WarrantyFillIn) -> tuple[list[_Fill], Counter[str]]:
        statement = (
            select(MachineUnit, MachineModel, Customer.name)
            .join(MachineModel, MachineModel.id == MachineUnit.model_id)
            .outerjoin(Customer, Customer.id == MachineUnit.customer_id)
            .where(
                MachineUnit.is_active,
                MachineUnit.status.in_(("Sold", "Transferred")),
                *scope_conditions(self._scope, None, MachineUnit.principal_id),
            )
            .order_by(MachineUnit.id)
        )
        if data.model_id is not None:
            statement = statement.where(MachineUnit.model_id == data.model_id)
        fills: list[_Fill] = []
        counts: Counter[str] = Counter()
        for machine, model, customer_name in self._db.execute(statement).tuples():
            start = start_date(machine)[0]
            if machine.warranty_start_date is not None or machine.warranty_end_date is not None:
                counts["already_set"] += 1
            elif not model.default_warranty_months:
                counts["model_not_set"] += 1
            elif start is None:
                counts["no_start"] += 1
            else:
                end = plan_end_date(start, model.default_warranty_months)
                hours = machine.warranty_hours_limit or model.default_warranty_hours
                if end < self._today or (hours and machine.current_hmr is not None and machine.current_hmr > hours):
                    counts["over"] += 1
                else:
                    fills.append(_Fill(machine, model, customer_name, start, end))
        return fills, counts

    def _summary(self, fills: list[_Fill], counts: Counter[str]) -> WarrantyFill:
        models = {f.model.id: f.model for f in fills}
        per_model = Counter(f.model.id for f in fills)
        services = Counter(
            self._db.scalars(select(ServiceScheduleTemplate.machine_model_id).where(ServiceScheduleTemplate.is_active))
        )
        return WarrantyFill(
            machines=len(fills),
            already_set=counts["already_set"],
            over=counts["over"],
            no_start=counts["no_start"],
            model_not_set=counts["model_not_set"],
            models=[
                WarrantyFillModel(
                    model_id=model.id,
                    model_code=model.model_code,
                    months=model.default_warranty_months or 0,
                    hours=model.default_warranty_hours or None,
                    machines=per_model[model.id],
                    services=services[model.id],
                )
                for model in sorted(models.values(), key=lambda m: m.model_code)
            ],
            shown=[
                WarrantyFillMachine(
                    machine_id=f.machine.id,
                    serial_number=f.machine.serial_number,
                    model_code=f.model.model_code,
                    customer_name=f.customer_name,
                    warranty_start_date=f.start,
                    warranty_end_date=f.end,
                    warranty_hours_limit=f.machine.warranty_hours_limit or f.model.default_warranty_hours or None,
                )
                for f in sorted(fills, key=lambda f: (f.end, f.machine.id))[:MACHINES_SHOWN]
            ],
        )
