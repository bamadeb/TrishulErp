"""Reads of the service schedule (svc.planned_service)."""

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import ColumnElement, Select, and_, case, extract, func, literal, or_, select, true
from sqlalchemy.orm import Session, aliased

from trishul_api.auth import CurrentUser, RequestScope
from trishul_api.common.paging import SortColumns, order_by_sort, paginate
from trishul_api.common.schemas import Page
from trishul_api.common.scoping import scope_conditions
from trishul_api.db.models import (
    AppUser,
    Branch,
    Customer,
    CustomerSite,
    Designation,
    Employee,
    MachineModel,
    MachineUnit,
    PlannedService,
    PlannedServiceChange,
    ServiceCall,
    ServiceContract,
    ServiceScheduleTemplate,
)
from trishul_api.modules.service.access import CAN_VIEW_ALL_CALLS
from trishul_api.modules.service.machines.maintenance import DUE_SOON_DAYS, DUE_SOON_HOURS
from trishul_api.modules.service.scheduling.rules import OPEN
from trishul_api.modules.service.scheduling.schemas import (
    PlannedServiceCounts,
    PlannedServiceFilter,
    PlannedServiceHistory,
    PlannedServiceItem,
    PlannedServiceQuery,
    ScheduleEngineer,
    ScheduleExportQuery,
)

CAN_MANAGE_SCHEDULE = "svc.schedule.manage"


@dataclass(frozen=True)
class Tally:
    """How many services of one branch, engineer, source and month have one status."""

    branch_id: int | None
    branch_name: str | None
    engineer_id: int | None
    engineer_name: str | None
    source: str
    year: int | None  # empty when it is due by hours only
    month: int | None
    status: str
    count: int


Engineer = aliased(Employee)

# Once a call is raised, whoever leads the call does the service.
_engineer_id = case(
    (PlannedService.service_call_id.is_not(None), ServiceCall.assigned_engineer_id),
    else_=PlannedService.engineer_employee_id,
)

_SORT_COLUMNS: SortColumns = {
    "dueDate": PlannedService.due_date,
    "serialNumber": MachineUnit.serial_number,
    "customerName": Customer.name,
    "branchName": Branch.name,
}


# How many hours before a service's own hours it counts as due: rules.current_status.
tolerance = func.coalesce(ServiceScheduleTemplate.tolerance_hmr, 0)
hours_before = case((tolerance > DUE_SOON_HOURS, tolerance), else_=DUE_SOON_HOURS)


def _soonest_first(today: dt.date) -> ColumnElement[dt.date]:
    """A service without a date is due by hours only: it counts as due today once reached, and goes last until then."""
    reached = MachineUnit.current_hmr >= PlannedService.due_hmr - hours_before
    return func.coalesce(PlannedService.due_date, case((reached, literal(today)), else_=literal(dt.date.max)))


def status_expression(today: dt.date) -> ColumnElement[str]:
    """rules.current_status in SQL."""
    return case(
        (PlannedService.status.not_in(sorted(OPEN)), PlannedService.status),
        (
            or_(PlannedService.due_date < today, MachineUnit.current_hmr > PlannedService.due_hmr + tolerance),
            literal("Overdue"),
        ),
        (
            or_(
                PlannedService.due_date <= today + dt.timedelta(days=DUE_SOON_DAYS),
                MachineUnit.current_hmr >= PlannedService.due_hmr - hours_before,
            ),
            literal("Due"),
        ),
        else_=literal("Upcoming"),
    )


def _counted(keys: list[Any]) -> Select[*tuple[Any, ...]]:
    """Rows per key. The keys must be plain columns: SQL Server can't group by an expression with a parameter in it."""
    return select(*keys, func.count()).group_by(*keys)


class ScheduleRepository:
    def __init__(self, session: Session, today: dt.date) -> None:
        self._session = session
        self._today = today

    def search(self, actor: CurrentUser, scope: RequestScope, query: PlannedServiceQuery) -> Page[PlannedServiceItem]:
        statement = self._filtered(self._select(), actor, scope, query).where(self._status_filter(query.status))
        default = "-dueDate" if query.status in ("Done", "Skipped", "Cancelled") else "dueDate"
        columns = dict(_SORT_COLUMNS)
        if (query.sort or default) != "-dueDate":
            columns["dueDate"] = _soonest_first(self._today)
        statement = order_by_sort(statement, query.sort, columns, default=default, tiebreaker=PlannedService.id.asc())
        return paginate(self._session, statement, query, PlannedServiceItem)

    def counts(self, actor: CurrentUser, scope: RequestScope, query: PlannedServiceFilter) -> PlannedServiceCounts:
        rows = self._filtered(self._select(), actor, scope, query).subquery()

        def tally(condition: ColumnElement[bool]) -> ColumnElement[int]:
            return func.coalesce(func.sum(case((condition, 1), else_=0)), 0)

        is_open = rows.c.status.in_((*sorted(OPEN), "Call raised"))
        row = (
            self._session.execute(
                select(
                    tally(is_open).label("open"),
                    tally(rows.c.status == "Overdue").label("overdue"),
                    tally(rows.c.status == "Due").label("due"),
                    tally(rows.c.status == "Upcoming").label("upcoming"),
                    tally(rows.c.status == "Call raised").label("call_raised"),
                    tally(rows.c.status == "Done").label("done"),
                    tally(rows.c.status == "Skipped").label("skipped"),
                    tally(and_(is_open, rows.c.engineer_id.is_(None))).label("unassigned"),
                ).select_from(rows)
            )
            .mappings()
            .one()
        )
        return PlannedServiceCounts.model_validate(row)

    def rows(
        self, actor: CurrentUser, scope: RequestScope, query: ScheduleExportQuery, limit: int
    ) -> list[PlannedServiceItem]:
        """The list without pages, soonest first (for Excel)."""
        statement = self._filtered(self._select(), actor, scope, query).where(self._status_filter(query.status))
        statement = statement.order_by(_soonest_first(self._today), PlannedService.id).limit(limit)
        return [PlannedServiceItem.model_validate(row) for row in self._session.execute(statement).mappings()]

    def tallies(
        self, actor: CurrentUser, scope: RequestScope, query: PlannedServiceFilter, status: str = "all"
    ) -> Sequence[Tally]:
        """Everything but the cancelled services, counted."""
        rows = (
            self._filtered(self._select(), actor, scope, query)
            .where(PlannedService.status != "Cancelled", self._status_filter(status))
            .subquery()
        )
        keys = [
            rows.c.branch_id,
            rows.c.branch_name,
            rows.c.engineer_id,
            rows.c.engineer_name,
            rows.c.source,
            extract("year", rows.c.due_date),
            extract("month", rows.c.due_date),
            rows.c.status,
        ]
        return [Tally(*row) for row in self._session.execute(_counted(keys))]

    def per_day(
        self, actor: CurrentUser, scope: RequestScope, query: PlannedServiceFilter
    ) -> Sequence[tuple[dt.date, str, int]]:
        rows = (
            self._filtered(self._select(), actor, scope, query).where(PlannedService.status != "Cancelled").subquery()
        )
        keys = [rows.c.due_date, rows.c.status]
        return [(row[0], row[1], row[2]) for row in self._session.execute(_counted(keys))]

    def without_date(self, actor: CurrentUser, scope: RequestScope, query: PlannedServiceFilter) -> int:
        """Open services due by hours only: they are in no period."""
        every_day = query.model_copy(update={"due_from": None, "due_to": None})
        rows = (
            self._filtered(self._select(), actor, scope, every_day)
            .where(PlannedService.due_date.is_(None), self._status_filter("open"))
            .subquery()
        )
        return self._session.scalar(select(func.count()).select_from(rows)) or 0

    def item(self, actor: CurrentUser, scope: RequestScope, service_id: int) -> PlannedServiceItem | None:
        """None when it doesn't exist or this user may not see it."""
        statement = self._filtered(self._select(), actor, scope, PlannedServiceFilter())
        row = self._session.execute(statement.where(PlannedService.id == service_id)).mappings().one_or_none()
        return PlannedServiceItem.model_validate(row) if row is not None else None

    def history(self, service_id: int) -> list[PlannedServiceHistory]:
        rows = self._session.execute(
            select(
                PlannedServiceChange.id,
                PlannedServiceChange.action,
                PlannedServiceChange.from_date,
                PlannedServiceChange.to_date,
                PlannedServiceChange.reason,
                PlannedServiceChange.created_at,
                func.coalesce(
                    func.nullif(func.concat_ws(" ", Employee.first_name, Employee.last_name), ""), AppUser.username
                ).label("by_name"),
            )
            .outerjoin(AppUser, AppUser.id == PlannedServiceChange.created_by_user_id)
            .outerjoin(Employee, Employee.id == AppUser.employee_id)
            .where(PlannedServiceChange.planned_service_id == service_id)
            .order_by(PlannedServiceChange.id.desc())
        ).mappings()
        return [PlannedServiceHistory.model_validate(row) for row in rows]

    def engineers(self, actor: CurrentUser) -> list[ScheduleEngineer]:
        """Who can take a service: active employees whose job title takes service calls, in the user's branches."""
        name = func.concat_ws(" ", Employee.first_name, Employee.last_name)
        statement = (
            select(Employee.id, name.label("name"), Employee.employee_code, Employee.branch_id)
            .join(Designation, Designation.id == Employee.designation_id)
            .where(Employee.is_active, Designation.can_take_service_calls)
        )
        if actor.branch_ids is not None:
            statement = statement.where(Employee.branch_id.in_(sorted(actor.branch_ids) or [0]))
        rows = self._session.execute(statement.order_by(name)).mappings()
        return [ScheduleEngineer.model_validate(row) for row in rows]

    # ------------------------------------------------------------------ helpers

    def _select(self) -> Select[*tuple[Any, ...]]:
        return (
            select(
                PlannedService.id,
                PlannedService.source,
                status_expression(self._today).label("status"),
                PlannedService.due_date,
                PlannedService.original_due_date,
                PlannedService.due_hmr,
                ServiceScheduleTemplate.service_name,
                PlannedService.period_no,
                ServiceContract.visits_included,
                PlannedService.service_contract_id,
                ServiceContract.contract_no,
                ServiceContract.start_date.label("contract_start"),
                ServiceContract.end_date.label("contract_end"),
                case((PlannedService.source == "Warranty", MachineUnit.warranty_end_date), else_=None).label(
                    "warranty_end"
                ),
                MachineUnit.id.label("machine_id"),
                MachineUnit.serial_number,
                MachineModel.model_name,
                MachineUnit.customer_id,
                Customer.name.label("customer_name"),
                CustomerSite.site_name,
                PlannedService.branch_id,
                Branch.name.label("branch_name"),
                _engineer_id.label("engineer_id"),
                case(
                    (Engineer.id.is_(None), None),
                    else_=func.concat_ws(" ", Engineer.first_name, Engineer.last_name),
                ).label("engineer_name"),
                PlannedService.changed_by_hand,
                PlannedService.reschedule_reason,
                PlannedService.service_call_id,
                ServiceCall.call_no,
                PlannedService.row_version,
            )
            .join(MachineUnit, MachineUnit.id == PlannedService.machine_unit_id)
            .join(MachineModel, MachineModel.id == MachineUnit.model_id)
            .outerjoin(Customer, Customer.id == MachineUnit.customer_id)
            .outerjoin(CustomerSite, CustomerSite.id == MachineUnit.customer_site_id)
            .outerjoin(ServiceContract, ServiceContract.id == PlannedService.service_contract_id)
            .outerjoin(ServiceScheduleTemplate, ServiceScheduleTemplate.id == PlannedService.schedule_template_id)
            .outerjoin(Branch, Branch.id == PlannedService.branch_id)
            .outerjoin(ServiceCall, ServiceCall.id == PlannedService.service_call_id)
            .outerjoin(Engineer, Engineer.id == _engineer_id)
            .where(PlannedService.is_active)
        )

    @staticmethod
    def _filtered(
        statement: Select[*tuple[Any, ...]], actor: CurrentUser, scope: RequestScope, query: PlannedServiceFilter
    ) -> Select[*tuple[Any, ...]]:
        """The user's branches and brands (as in the ASC list), then the filters."""
        if actor.branch_ids is not None:
            statement = statement.where(PlannedService.branch_id.in_(sorted(actor.branch_ids) or [0]))
        if not actor.can(CAN_MANAGE_SCHEDULE, CAN_VIEW_ALL_CALLS):
            # An engineer sees the services planned for them, or whose call they lead.
            statement = statement.where(_engineer_id == (actor.employee_id or 0))
        statement = statement.where(*scope_conditions(scope, None, MachineUnit.principal_id))
        if query.service_id is not None:
            statement = statement.where(PlannedService.id == query.service_id)
        if query.branch_id is not None:
            statement = statement.where(PlannedService.branch_id == query.branch_id)
        if query.engineer_id is not None:
            statement = statement.where(
                _engineer_id == query.engineer_id if query.engineer_id else _engineer_id.is_(None)
            )
        if query.source is not None:
            statement = statement.where(PlannedService.source == query.source)
        if query.due_from is not None:
            statement = statement.where(PlannedService.due_date >= query.due_from)
        if query.due_to is not None:
            statement = statement.where(PlannedService.due_date <= query.due_to)
        if query.machine_unit_id is not None:
            statement = statement.where(PlannedService.machine_unit_id == query.machine_unit_id)
        if query.service_contract_id is not None:
            statement = statement.where(PlannedService.service_contract_id == query.service_contract_id)
        if query.search and (term := query.search.strip()):
            statement = statement.where(
                or_(
                    *(
                        column.contains(term, autoescape=True)
                        for column in (
                            MachineUnit.serial_number,
                            MachineModel.model_name,
                            Customer.name,
                            CustomerSite.site_name,
                            ServiceContract.contract_no,
                        )
                    )
                )
            )
        return statement

    def _status_filter(self, status: str) -> ColumnElement[bool]:
        if status == "all":
            return true()
        if status == "open":
            return PlannedService.status.in_((*sorted(OPEN), "Call raised"))
        if status in OPEN:
            return status_expression(self._today) == status
        return PlannedService.status == status
