"""Machine management (core.machine_unit): list, view, add, update and activate/deactivate.

Every machine is linked to the customer who owns it; a service call may only name a machine of its own
customer (checked in the service-call service). The brand is taken from the machine model. A change of
owner is also kept in core.machine_ownership, so the machine's history of owners is not lost.

Serial number is unique across all machines (UX_core_machine_unit_serial_number); this checks it up front
for a clear error and still catches a concurrent duplicate on commit. A deactivated machine can no longer
be picked for a new call, but the calls already logged against it still show it.

A machine can be placed at one of its owner's sites (core.customer_site); every move is kept in
core.machine_site_history (modules/core/customers/sites.py). A change of owner takes it off the old owner's
site unless a site of the new owner is sent with it.

A machine can have a service engineer attached (svc.machine_engineer): new service calls on it are assigned
to that engineer by default (see modules/service/machine_engineer.py).
"""

from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.concurrency import check_row_version
from trishul_api.common.errors import AlreadyExists, ApiError, NotFound
from trishul_api.db.models import MachineOwnership, MachineUnit
from trishul_api.modules.core.customers.sites import CustomerSites, MachineSiteHistoryItem
from trishul_api.modules.service.machine_engineer import set_machine_engineer
from trishul_api.modules.service.machines.cover import MachineCover, MachineCovers, MachineFinanceIn, MachineInsuranceIn
from trishul_api.modules.service.machines.repository import MachineRepository
from trishul_api.modules.service.machines.schemas import (
    MachineCreate,
    MachineDetail,
    MachineOwnershipHistoryItem,
    MachineUpdate,
)
from trishul_api.modules.service.scheduling.generator import replan_after_change

_DUPLICATE = "Another machine already has this serial number."
# Fields copied straight from the request to the row (serial, model and owner are handled separately).
_PLAIN_FIELDS = (
    "status",
    "engine_number",
    "registration_number",
    "year_of_manufacture",
    "sale_date",
    "commissioning_date",
    "warranty_start_date",
    "warranty_end_date",
    "warranty_hours_limit",
    "warranty_type",
    "oem_registered_product_id",
)


class MachineService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor
        self._repo = MachineRepository(db)

    def get(self, machine_id: int) -> MachineDetail:
        self.require(machine_id)
        return self._detail(machine_id)

    def create(self, data: MachineCreate) -> MachineDetail:
        serial = data.serial_number.strip()
        self._check_unique_serial(serial, None)
        principal_id = self._check_model(data.model_id)
        self._check_customer(data.customer_id)
        sites = CustomerSites(self._db, self._actor.id)
        if data.customer_site_id is not None:
            sites.site_of_customer(data.customer_site_id, data.customer_id)

        self._check_engineer(data.engineer_employee_id)

        machine = MachineUnit(
            serial_number=serial,
            model_id=data.model_id,
            principal_id=principal_id,
            customer_id=data.customer_id,
            created_by_user_id=self._actor.id,
            **{field: getattr(data, field) for field in _PLAIN_FIELDS},
        )
        _check_warranty(machine)
        self._repo.add(machine)
        if data.customer_site_id is not None:
            self._repo.flush()
            sites.move_machine(machine, data.customer_site_id, "Office", reason="Machine added")
        new_id = self._save(machine, owner_changed=True, engineer=(True, data.engineer_employee_id))
        return self._detail(new_id)

    def update(self, machine_id: int, expected_row_version: bytes, data: MachineUpdate) -> MachineDetail:
        machine = self.require(machine_id)
        check_row_version(machine.row_version, expected_row_version)
        changed = data.model_fields_set

        if "serial_number" in changed:
            if not data.serial_number:
                raise ApiError("A serial number is required.", errors={"serialNumber": ["Required."]})
            serial = data.serial_number.strip()
            self._check_unique_serial(serial, machine.id)
            machine.serial_number = serial
        # The form sends the model back unchanged: a model retired since then must not block the save.
        if "model_id" in changed and data.model_id != machine.model_id:
            if data.model_id is None:
                raise ApiError("A model is required.", errors={"modelId": ["Required."]})
            machine.principal_id = self._check_model(data.model_id)
            machine.model_id = data.model_id
        owner_changed = False
        previous_owner = machine.customer_id
        if "customer_id" in changed:
            if data.customer_id is None:
                raise ApiError("A machine must stay linked to a customer.", errors={"customerId": ["Required."]})
            if data.customer_id != machine.customer_id:
                self._check_customer(data.customer_id)
                machine.customer_id = data.customer_id
                owner_changed = True
        # The site: one of the (new) owner's, or none. A new owner without a site sent takes it off the old site.
        if "customer_site_id" in changed or (owner_changed and machine.customer_site_id is not None):
            target = data.customer_site_id if "customer_site_id" in changed else None
            reason = data.site_move_reason or ("Owner changed" if owner_changed else None)
            CustomerSites(self._db, self._actor.id).move_machine(machine, target, "Office", reason=reason)
        for field in _PLAIN_FIELDS:
            if field in changed:
                if field == "status" and data.status is None:
                    continue
                setattr(machine, field, getattr(data, field))
        if changed & {"warranty_start_date", "warranty_end_date"}:
            _check_warranty(machine)
        engineer_changed = "engineer_employee_id" in changed
        if engineer_changed:
            self._check_engineer(data.engineer_employee_id)

        self._touch(machine)
        self._save(
            machine,
            owner_changed=owner_changed,
            previous_owner=previous_owner,
            engineer=(engineer_changed, data.engineer_employee_id),
        )
        return self._detail(machine_id)

    def site_history(self, machine_id: int) -> list[MachineSiteHistoryItem]:
        self.require(machine_id)
        return CustomerSites(self._db, self._actor.id).machine_history(machine_id)

    def ownership_history(self, machine_id: int) -> list[MachineOwnershipHistoryItem]:
        self.require(machine_id)
        return self._repo.ownership_history(machine_id)

    # Insurance and finance (modules/service/machines/cover.py); every change returns the machine's full cover.
    def cover(self, machine_id: int) -> MachineCover:
        self.require(machine_id)
        return self._covers().cover(machine_id)

    def add_insurance(self, machine_id: int, data: MachineInsuranceIn) -> MachineCover:
        self.require(machine_id)
        self._covers().add_insurance(machine_id, data)
        return self._covers().cover(machine_id)

    def update_insurance(self, insurance_id: int, expected: bytes, data: MachineInsuranceIn) -> MachineCover:
        machine_id = self._covers().insurance_machine(insurance_id)
        self.require(machine_id)
        self._covers().update_insurance(insurance_id, expected, data)
        return self._covers().cover(machine_id)

    def remove_insurance(self, insurance_id: int) -> MachineCover:
        machine_id = self._covers().insurance_machine(insurance_id)
        self.require(machine_id)
        self._covers().remove_insurance(insurance_id)
        return self._covers().cover(machine_id)

    def add_finance(self, machine_id: int, data: MachineFinanceIn) -> MachineCover:
        self.require(machine_id)
        self._covers().add_finance(machine_id, data)
        return self._covers().cover(machine_id)

    def update_finance(self, finance_id: int, expected: bytes, data: MachineFinanceIn) -> MachineCover:
        machine_id = self._covers().finance_machine(finance_id)
        self.require(machine_id)
        self._covers().update_finance(finance_id, expected, data)
        return self._covers().cover(machine_id)

    def remove_finance(self, finance_id: int) -> MachineCover:
        machine_id = self._covers().finance_machine(finance_id)
        self.require(machine_id)
        self._covers().remove_finance(finance_id)
        return self._covers().cover(machine_id)

    def _covers(self) -> MachineCovers:
        return MachineCovers(self._db, self._actor.id)

    def deactivate(self, machine_id: int) -> MachineDetail:
        machine = self.require(machine_id)
        if machine.is_active:
            machine.is_active = False
            self._touch(machine)
            replan_after_change(self._db, [machine_id], self._actor.id)
            self._db.commit()
        return self._detail(machine_id)

    def activate(self, machine_id: int) -> MachineDetail:
        machine = self.require(machine_id)
        if not machine.is_active:
            machine.is_active = True
            self._touch(machine)
            replan_after_change(self._db, [machine_id], self._actor.id)
            self._db.commit()
        return self._detail(machine_id)

    # ------------------------------------------------------------------ helpers

    def require(self, machine_id: int) -> MachineUnit:
        """The machine, if it is of one of the user's brands (as in the list). Machines are shared by all
        branches of a brand, so the branch is not checked."""
        machine = self._repo.get(machine_id)
        if machine is None or not self._actor.can_see_principal(machine.principal_id):
            raise NotFound("Machine not found.")
        return machine

    def _detail(self, machine_id: int) -> MachineDetail:
        return MachineDetail.model_validate(self._repo.detail_row(machine_id))

    def _save(
        self,
        machine: MachineUnit,
        *,
        owner_changed: bool,
        previous_owner: int | None = None,
        engineer: tuple[bool, int | None] = (False, None),
    ) -> int:
        """Flush and commit. engineer = (whether it was sent, the engineer to attach or None to take off)."""
        try:
            self._repo.flush()
            machine_id = machine.id
            if owner_changed and machine.customer_id is not None:
                self._record_owner(machine, machine.customer_id, previous_owner)
            if engineer[0]:
                set_machine_engineer(self._db, machine_id, engineer[1], self._actor.id, _now())
            replan_after_change(self._db, [machine_id], self._actor.id)
            self._db.commit()
        except IntegrityError as error:
            self._db.rollback()
            raise AlreadyExists(_DUPLICATE) from error
        return machine_id

    def _record_owner(self, machine: MachineUnit, customer_id: int, previous_owner: int | None) -> None:
        """Close the current ownership (if any) and open one for the new owner from today. A previous owner
        who was never recorded (older data) is added first, so the history can name them."""
        today = date.today()
        machine_id = machine.id
        current = self._db.scalars(
            select(MachineOwnership).where(
                MachineOwnership.machine_unit_id == machine_id,
                MachineOwnership.to_date.is_(None),
                MachineOwnership.is_active,
            )
        ).all()
        for row in current:
            row.to_date = today
            row.updated_at = _now()
            row.updated_by_user_id = self._actor.id
        if not current and previous_owner is not None:
            self._repo.add(
                MachineOwnership(
                    machine_unit_id=machine_id,
                    customer_id=previous_owner,
                    from_date=machine.created_at.date(),  # the earliest day we know they had it
                    to_date=today,  # no created_by: the actor only made the change after this one
                )
            )
            self._repo.flush()  # keeps the ids in order when both start today
        self._repo.add(
            MachineOwnership(
                machine_unit_id=machine_id,
                customer_id=customer_id,
                from_date=today,
                created_by_user_id=self._actor.id,
            )
        )

    def _check_unique_serial(self, serial: str, machine_id: int | None) -> None:
        owner = self._repo.serial_owner(serial)
        if owner is not None and owner != machine_id:
            raise AlreadyExists(f"Serial number '{serial}' is already registered.")

    def _check_model(self, model_id: int) -> int:
        """The model's brand, after checking the model exists and the user may use that brand."""
        model = self._repo.active_model(model_id)
        if model is None:
            raise ApiError("That model doesn't exist.", errors={"modelId": [f"Unknown or inactive model {model_id}"]})
        if not self._actor.can_see_principal(model.principal_id):
            raise ApiError("You do not have access to that brand.", errors={"modelId": ["Not one of your brands."]})
        return model.principal_id

    def _check_customer(self, customer_id: int) -> None:
        if not self._repo.active_customer(customer_id):
            raise ApiError(
                "That customer doesn't exist.", errors={"customerId": [f"Unknown or inactive customer {customer_id}"]}
            )

    def _check_engineer(self, employee_id: int | None) -> None:
        if employee_id is not None and not self._repo.active_engineer(employee_id):
            raise ApiError(
                "That engineer doesn't exist.",
                errors={"engineerEmployeeId": [f"Unknown or inactive employee {employee_id}"]},
            )

    def _touch(self, machine: MachineUnit) -> None:
        machine.updated_at = _now()
        machine.updated_by_user_id = self._actor.id


def _check_warranty(machine: MachineUnit) -> None:
    start, end = machine.warranty_start_date, machine.warranty_end_date
    if start is not None and end is not None and end < start:
        raise ApiError(
            "The warranty ends before it starts.", errors={"warrantyEndDate": ["Must be after the start date."]}
        )


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)
