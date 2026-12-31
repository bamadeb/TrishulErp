"""The service schedule: preview and create it, move, assign and skip services."""

import datetime as dt
from collections import Counter

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser, RequestScope
from trishul_api.common.concurrency import check_row_version
from trishul_api.common.errors import ApiError, Conflict, Forbidden, NotFound
from trishul_api.db.models import PlannedService, ServiceContract
from trishul_api.modules.service.scheduling.calls import draft_call
from trishul_api.modules.service.scheduling.generator import (
    PlannedMachine,
    ScheduleGenerator,
    add_history,
    is_automatic,
    now,
    set_automatic,
    today_in_india,
)
from trishul_api.modules.service.scheduling.repository import CAN_MANAGE_SCHEDULE, ScheduleRepository
from trishul_api.modules.service.scheduling.rules import OPEN
from trishul_api.modules.service.scheduling.schemas import (
    AssignIn,
    PlannedServiceCallDraft,
    PlannedServiceHistory,
    PlannedServiceItem,
    RescheduleIn,
    ScheduleChange,
    ScheduleMonth,
    SchedulePlan,
    ScheduleReview,
    ScheduleSettings,
    SkipIn,
)

CHANGES_SHOWN = 200


class ScheduleService:
    def __init__(self, db: Session, actor: CurrentUser, scope: RequestScope) -> None:
        self._db = db
        self._actor = actor
        self._scope = scope
        self._today = today_in_india()
        self._repo = ScheduleRepository(db, self._today)

    # ------------------------------------------------------------------ creating the schedule

    def preview(self, branch_id: int | None) -> SchedulePlan:
        generator, planned = self._plan(branch_id)
        return self._summary(planned, generator.warranty_without_services(branch_id, self._actor))

    def generate(self, branch_id: int | None) -> SchedulePlan:
        generator, planned = self._plan(branch_id)
        summary = self._summary(planned, generator.warranty_without_services(branch_id, self._actor))
        try:
            generator.save(planned)
            self._db.commit()
        except IntegrityError as error:
            # The unique keys: someone else planned the same services a moment ago.
            self._db.rollback()
            raise Conflict("The schedule was just changed by someone else. Look at the preview again.") from error
        return summary

    def settings(self) -> ScheduleSettings:
        return ScheduleSettings(automatic=is_automatic(self._db), can_switch=self._can_switch())

    def switch_automatic(self, on: bool) -> ScheduleSettings:
        if not self._can_switch():
            raise Forbidden("Only someone who manages schedules in every branch can switch this.")
        set_automatic(self._db, on, self._actor.id)
        return self.settings()

    def _can_switch(self) -> bool:
        actor = self._actor
        return actor.can(CAN_MANAGE_SCHEDULE) and actor.branch_ids is None and actor.principal_ids is None

    def _plan(self, branch_id: int | None) -> tuple[ScheduleGenerator, list[PlannedMachine]]:
        if branch_id is not None and not self._actor.can_use_branch(branch_id):
            raise ApiError("You can't use that branch.", errors={"branchId": ["Not one of your branches."]})
        generator = ScheduleGenerator(self._db, self._actor.id, self._today)
        return generator, generator.plan(generator.machine_ids(branch_id), actor=self._actor)

    def _summary(self, planned: list[PlannedMachine], warranty_without_services: int) -> SchedulePlan:
        used = {c.id for p in planned for c in p.machine.contracts} | {
            e.contract_id for p in planned for e in p.machine.existing if e.contract_id is not None
        }
        numbers = self._contract_numbers(used)
        changes: list[ScheduleChange] = []
        counts: Counter[str] = Counter()
        months: Counter[dt.date] = Counter()
        without_engineer = 0
        for item in planned:
            before = {e.id: e for e in item.machine.existing}
            step_names = {s.id: s.name for s in item.machine.steps}
            for change in item.plan.changes:
                counts[change.action] += 1
                old = before.get(change.existing_id) if change.existing_id is not None else None
                new = change.service
                step_id = new.step_id if new is not None else old.step_id if old is not None else None
                contract_id = new.contract_id if new is not None else old.contract_id if old is not None else None
                if change.action == "Create" and new is not None:
                    without_engineer += new.engineer_id is None
                    if new.due_date is not None:
                        months[new.due_date.replace(day=1)] += 1
                changes.append(
                    ScheduleChange(
                        action=change.action,
                        machine_id=item.machine.id,
                        serial_number=item.names.serial_number,
                        customer_name=item.names.customer_name,
                        contract_no=numbers.get(contract_id) if contract_id is not None else None,
                        period_no=new.period_no if new is not None else old.period_no if old is not None else None,
                        service_name=step_names.get(step_id) if step_id is not None else None,
                        due_hmr=new.due_hmr if new is not None else old.due_hmr if old is not None else None,
                        from_date=old.due_date if old is not None else None,
                        due_date=new.due_date if new is not None else None,
                        reason=change.reason,
                    )
                )
        changes.sort(key=lambda c: (c.due_date or c.from_date or dt.date.max, c.serial_number))
        return SchedulePlan(
            machines=len(planned),
            create=counts["Create"],
            change=counts["Update"],
            cancel=counts["Cancel"],
            without_engineer=without_engineer,
            warranty_without_services=warranty_without_services,
            months=[ScheduleMonth(month=month, visits=n) for month, n in sorted(months.items())],
            changes=changes[:CHANGES_SHOWN],
            reviews=[
                ScheduleReview(
                    code=review.code,
                    message=review.message,
                    contract_id=review.contract_id,
                    contract_no=numbers.get(review.contract_id),
                    machine_id=item.machine.id,
                    serial_number=item.names.serial_number,
                )
                for item in planned
                for review in item.plan.reviews
            ],
        )

    def _contract_numbers(self, ids: set[int]) -> dict[int, str]:
        ordered = sorted(ids)
        numbers: dict[int, str] = {}
        for start in range(0, len(ordered), 1000):
            rows = self._db.execute(
                select(ServiceContract.id, ServiceContract.contract_no).where(
                    ServiceContract.id.in_(ordered[start : start + 1000])
                )
            )
            numbers |= {row.id: row.contract_no for row in rows}
        return numbers

    # ------------------------------------------------------------------ one service

    def history(self, service_id: int) -> list[PlannedServiceHistory]:
        self._item(service_id)
        return self._repo.history(service_id)

    def call_draft(self, service_id: int) -> PlannedServiceCallDraft:
        return draft_call(self._db, self._item(service_id))

    def reschedule(self, service_id: int, expected: bytes, data: RescheduleIn) -> PlannedServiceItem:
        item, row = self._open(service_id, expected)
        if data.due_date < self._today:
            raise _bad_date("The new date is in the past.")
        if data.due_date == row.due_date:
            raise _bad_date("That is the date it already has.")
        if item.contract_start is not None and item.contract_end is not None:
            if data.due_date > item.contract_end:
                raise _bad_date(f"The ASC ends on {item.contract_end:%d %b %Y}.")
            if data.due_date < item.contract_start:
                raise _bad_date(f"The ASC starts on {item.contract_start:%d %b %Y}.")
        if item.warranty_end is not None and data.due_date > item.warranty_end:
            raise _bad_date(f"The warranty ends on {item.warranty_end:%d %b %Y}.")
        same_day = self._db.scalar(
            select(PlannedService.id)
            .where(
                PlannedService.machine_unit_id == row.machine_unit_id,
                PlannedService.id != row.id,
                PlannedService.is_active,
                PlannedService.due_date == data.due_date,
                PlannedService.status.in_((*sorted(OPEN), "Call raised")),
            )
            .limit(1)
        )
        if same_day is not None:
            raise _bad_date("This machine already has a service planned on that day.")
        add_history(self._db, row.id, "Moved", self._actor.id, row.due_date, data.due_date, data.reason)
        row.due_date = data.due_date
        row.reschedule_reason = data.reason
        row.changed_by_hand = True
        return self._save(row)

    def assign(self, service_id: int, expected: bytes, data: AssignIn) -> PlannedServiceItem:
        item, row = self._open(service_id, expected)
        name = "Nobody"
        if data.engineer_id is not None:
            engineer = next((e for e in self._repo.engineers(self._actor) if e.id == data.engineer_id), None)
            if engineer is None:
                raise ApiError(
                    "Choose an engineer who takes service calls.", errors={"engineerId": ["Not an engineer here."]}
                )
            name = engineer.name
        if data.engineer_id == item.engineer_id:
            return item
        text = f"{item.engineer_name or 'Nobody'} to {name}"
        add_history(self._db, row.id, "Assigned", self._actor.id, reason=text)
        row.engineer_employee_id = data.engineer_id
        row.changed_by_hand = True
        return self._save(row)

    def skip(self, service_id: int, expected: bytes, data: SkipIn) -> PlannedServiceItem:
        _, row = self._open(service_id, expected)
        add_history(self._db, row.id, "Skipped", self._actor.id, row.due_date, None, data.reason)
        row.status = "Skipped"
        return self._save(row)

    def undo_skip(self, service_id: int, expected: bytes) -> PlannedServiceItem:
        item = self._item(service_id)
        row = self._row(service_id, expected)
        if row.status != "Skipped" or row.source == "Model":
            raise ApiError("Only a skipped service of the schedule can be put back.")
        if item.contract_end is not None and item.contract_end < self._today:
            raise ApiError("Its ASC is over.")
        if item.source == "Warranty" and (item.warranty_end is None or item.warranty_end < self._today):
            raise ApiError("Its warranty is over.")
        add_history(self._db, row.id, "Reopened", self._actor.id, None, row.due_date)
        row.status = "Upcoming"
        return self._save(row)

    # ------------------------------------------------------------------ helpers

    def _item(self, service_id: int) -> PlannedServiceItem:
        item = self._repo.item(self._actor, self._scope, service_id)
        if item is None:
            raise NotFound("Planned service not found.")
        return item

    def _row(self, service_id: int, expected: bytes) -> PlannedService:
        row = self._db.get_one(PlannedService, service_id)
        check_row_version(row.row_version, expected)
        return row

    def _open(self, service_id: int, expected: bytes) -> tuple[PlannedServiceItem, PlannedService]:
        item = self._item(service_id)
        row = self._row(service_id, expected)
        if row.status == "Call raised":
            raise ApiError(f"Service call {item.call_no or ''} was raised for it: change it on the call.")
        if row.status not in OPEN:
            raise ApiError(f"This service is {row.status.lower()}.")
        return item, row

    def _save(self, row: PlannedService) -> PlannedServiceItem:
        row.updated_at, row.updated_by_user_id = now(), self._actor.id
        self._db.commit()
        return self._item(row.id)


def _bad_date(message: str) -> ApiError:
    return ApiError(message, errors={"dueDate": [message]})
