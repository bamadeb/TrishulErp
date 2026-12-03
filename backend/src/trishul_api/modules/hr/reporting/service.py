"""Saves a reporting manager on the employee and records the assignment."""

from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import ApiError, NotFound
from trishul_api.db.models import AppUser, Branch, Department, Employee, ReportingAssignment, Team, TeamMember
from trishul_api.db.models.generated.hr import Designation
from trishul_api.modules.core.teams.repository import current_member
from trishul_api.modules.hr.organization.repository import OrganizationRepository
from trishul_api.modules.hr.organization.schemas import HierarchyListItem, OrganizationQuery
from trishul_api.modules.hr.reporting.schemas import (
    ReportingAssignmentCreate,
    ReportingAssignmentSaved,
    ReportingEmployee,
    ReportingHistoryItem,
    ReportingRemovalCreate,
    ReportingTeam,
)

_PAGE = 200


class ReportingService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._org = OrganizationRepository(db)

    def list_employees(self, actor: CurrentUser) -> list[ReportingEmployee]:
        people = self._load_employees()
        allowed = self._allowed_ids(actor, people)
        if allowed is None:
            return people
        return [row for row in people if row.id in allowed]

    def _load_employees(self) -> list[ReportingEmployee]:
        rows: list[HierarchyListItem] = []
        page = 1
        while True:
            result = self._org.search_hierarchy(OrganizationQuery(page=page, page_size=_PAGE, status="all"))
            rows.extend(result.items)
            if len(rows) >= result.total or not result.items:
                break
            page += 1
        upcoming = self._upcoming({row.id for row in rows})
        return [_employee(row, upcoming.get(row.id)) for row in rows]

    def list_teams(self, actor: CurrentUser) -> list[ReportingTeam]:
        """Every team, including inactive ones. Membership is the current core.team_member rows."""
        today = date.today()
        lead_name = func.concat_ws(" ", Employee.first_name, Employee.last_name)
        rows = self._db.execute(
            select(
                Team.id,
                Team.name,
                # The team's department (Organization Management); teams made before departments keep their old type.
                func.coalesce(Department.name, Team.team_type),
                Team.team_lead_employee_id,
                lead_name,
                Employee.reporting_manager_id,
                Branch.name,
                Team.is_active,
            )
            .join(Branch, Branch.id == Team.branch_id)
            .join(Employee, Employee.id == Team.team_lead_employee_id)
            .outerjoin(Department, Department.id == Team.department_id)
            .order_by(Team.name, Team.id)
        ).all()
        members: dict[int, list[int]] = {}
        for team_id, employee_id in self._db.execute(
            select(TeamMember.team_id, TeamMember.employee_id)
            .where(current_member(today))
            .order_by(TeamMember.employee_id)
        ):
            members.setdefault(team_id, []).append(employee_id)
        teams = [
            ReportingTeam(
                id=team_id,
                name=name,
                team_type=team_type,
                team_lead_employee_id=lead_id,
                team_lead_name=lead,
                lead_manager_id=manager_id,
                location=location,
                member_ids=members.get(team_id, []),
                member_count=len(members.get(team_id, [])),
                status="Active" if active else "Inactive",
            )
            for team_id, name, team_type, lead_id, lead, manager_id, location, active in rows
        ]
        allowed = self._allowed_ids(actor, self._load_employees())
        if allowed is None:
            return teams
        return [
            team
            for team in teams
            if team.team_lead_employee_id in allowed or any(member_id in allowed for member_id in team.member_ids)
        ]

    def _upcoming(self, ids: set[int]) -> dict[int, date]:
        if not ids:
            return {}
        today = date.today()
        rows = self._db.execute(
            select(ReportingAssignment.employee_id, ReportingAssignment.effective_from).where(
                ReportingAssignment.employee_id.in_(ids),
                ReportingAssignment.is_active == True,  # noqa: E712
                ReportingAssignment.effective_to.is_(None),
                ReportingAssignment.manager_id.is_not(None),
                ReportingAssignment.effective_from > today,
            )
        ).all()
        found: dict[int, date] = {}
        for employee_id, effective_from in rows:
            current = found.get(employee_id)
            if current is None or effective_from > current:
                found[employee_id] = effective_from
        return found

    def history(self, actor: CurrentUser, employee_id: int) -> list[ReportingHistoryItem]:
        allowed = self._allowed_ids(actor, self._load_employees())
        if allowed is not None and employee_id not in allowed:
            raise NotFound("Employee not found.")
        employee = self._db.get(Employee, employee_id)
        if employee is None:
            raise NotFound("Employee not found.")
        rows = self._db.scalars(
            select(ReportingAssignment)
            .where(ReportingAssignment.employee_id == employee_id, ReportingAssignment.is_active == True)  # noqa: E712
            .order_by(ReportingAssignment.id.desc())
        ).all()
        names = self._names({row_id for row in rows for row_id in (row.previous_manager_id, row.manager_id) if row_id})
        authors = self._authors({row.created_by_user_id for row in rows if row.created_by_user_id})
        return [_history_item(row, names, authors, employee.reporting_manager_id) for row in rows]

    def assign(self, actor: CurrentUser, data: ReportingAssignmentCreate) -> ReportingAssignmentSaved:
        employee = self._db.get(Employee, data.employee_id)
        if employee is None:
            raise NotFound("Employee not found.")
        exception = self._check_manager(employee.id, data.reporting_manager_id)
        if exception and not data.hr_override:
            raise ApiError(
                "This manager is junior to the employee. Confirm an HR override to continue.",
                errors={"hrOverride": ["Confirm the hierarchy exception."]},
            )
        override = exception and data.hr_override
        previous = employee.reporting_manager_id
        remarks = (data.remarks or "").strip() or None
        self._close_open(employee.id, data.effective_from)
        employee.reporting_manager_id = data.reporting_manager_id
        employee.updated_at = datetime.now(UTC).replace(tzinfo=None)
        employee.updated_by_user_id = actor.id
        self._db.add(
            ReportingAssignment(
                employee_id=employee.id,
                previous_manager_id=previous,
                manager_id=data.reporting_manager_id,
                effective_from=data.effective_from,
                remarks=remarks,
                is_hr_override=override,
                created_by_user_id=actor.id,
                is_active=True,
            )
        )
        self._db.commit()
        return ReportingAssignmentSaved(
            employee_id=employee.id,
            previous_manager_id=previous,
            manager_id=data.reporting_manager_id,
            effective_from=data.effective_from,
            remarks=remarks,
            is_hr_override=override,
        )

    def remove(self, actor: CurrentUser, data: ReportingRemovalCreate) -> ReportingAssignmentSaved:
        employee = self._db.get(Employee, data.employee_id)
        if employee is None:
            raise NotFound("Employee not found.")
        previous = employee.reporting_manager_id
        if previous is None:
            raise ApiError("This employee has no reporting manager.", errors={"employeeId": ["No manager to remove."]})
        remarks = data.remarks.strip()
        if not remarks:
            raise ApiError("Enter the reason for removing the manager.", errors={"remarks": ["A reason is required."]})
        self._close_open(employee.id, data.effective_from)
        employee.reporting_manager_id = None
        employee.updated_at = datetime.now(UTC).replace(tzinfo=None)
        employee.updated_by_user_id = actor.id
        self._db.add(
            ReportingAssignment(
                employee_id=employee.id,
                previous_manager_id=previous,
                manager_id=None,
                effective_from=data.effective_from,
                effective_to=data.effective_from,
                remarks=remarks,
                created_by_user_id=actor.id,
                is_active=True,
            )
        )
        self._db.commit()
        return ReportingAssignmentSaved(
            employee_id=employee.id,
            previous_manager_id=previous,
            manager_id=None,
            effective_from=data.effective_from,
            remarks=remarks,
        )

    def _close_open(self, employee_id: int, effective_from: date) -> None:
        """Ends the open assignment without changing who it recorded."""
        rows = self._db.scalars(
            select(ReportingAssignment)
            .where(
                ReportingAssignment.employee_id == employee_id,
                ReportingAssignment.effective_to.is_(None),
                ReportingAssignment.is_active == True,  # noqa: E712
            )
            .order_by(ReportingAssignment.id.desc())
        ).all()
        for row in rows:
            end = effective_from - timedelta(days=1)
            row.effective_to = end if end >= row.effective_from else row.effective_from

    def _allowed_ids(self, actor: CurrentUser, rows: list[ReportingEmployee]) -> set[int] | None:
        """None means the full organization. A viewer sees their chain, reportees, and department."""
        if actor.can("core.employee.manage", "hr.organization.manage", "*") or actor.employee_id is None:
            return None
        by_id = {row.id: row for row in rows}
        me = by_id.get(actor.employee_id)
        if me is None:
            return set()
        allowed = {me.id}
        seen: set[int] = set()
        current = me.manager_id
        while current is not None and current not in seen and current in by_id:
            seen.add(current)
            allowed.add(current)
            current = by_id[current].manager_id
        children: dict[int, list[int]] = {}
        for row in rows:
            if row.manager_id is not None:
                children.setdefault(row.manager_id, []).append(row.id)
        stack = [me.id]
        while stack:
            node = stack.pop()
            for child in children.get(node, []):
                if child not in allowed:
                    allowed.add(child)
                    stack.append(child)
        if me.department != "Not assigned":
            for row in rows:
                if row.department == me.department:
                    allowed.add(row.id)
        return allowed

    def _check_manager(self, employee_id: int, manager_id: int) -> bool:
        if manager_id == employee_id:
            raise ApiError(
                "An employee cannot report to themselves.",
                errors={"reportingManagerId": ["Choose someone else."]},
            )
        manager = self._db.get(Employee, manager_id)
        if manager is None or not manager.is_active:
            raise ApiError(
                "Choose an active manager.",
                errors={"reportingManagerId": ["That manager is not an active employee."]},
            )
        seen: set[int] = set()
        current: int | None = manager_id
        while current is not None and current not in seen:
            if current == employee_id:
                raise ApiError(
                    "That person already reports through this employee.",
                    errors={"reportingManagerId": ["Choose a manager outside this chain."]},
                )
            seen.add(current)
            current = self._org.manager_of(current)
        employee_rank = self._rank(employee_id)
        manager_rank = self._rank(manager_id)
        return employee_rank is not None and manager_rank is not None and manager_rank > employee_rank

    def _rank(self, employee_id: int) -> int | None:
        designation_id = self._db.scalar(select(Employee.designation_id).where(Employee.id == employee_id))
        if designation_id is None:
            return None
        return self._db.scalar(select(Designation.hierarchy_rank).where(Designation.id == designation_id))

    def _names(self, ids: set[int]) -> dict[int, str]:
        if not ids:
            return {}
        rows = self._db.scalars(select(Employee).where(Employee.id.in_(ids))).all()
        return {row.id: " ".join(part for part in (row.first_name, row.last_name) if part) for row in rows}

    def _authors(self, ids: set[int]) -> dict[int, str]:
        if not ids:
            return {}
        users = self._db.scalars(select(AppUser).where(AppUser.id.in_(ids))).all()
        names = self._names({user.employee_id for user in users if user.employee_id})
        return {
            user.id: names.get(user.employee_id) if user.employee_id and user.employee_id in names else user.username
            for user in users
        }


def _history_item(
    row: ReportingAssignment,
    names: dict[int, str],
    authors: dict[int, str],
    live_manager_id: int | None,
) -> ReportingHistoryItem:
    open_assignment = row.effective_to is None and row.manager_id is not None and row.manager_id == live_manager_id
    return ReportingHistoryItem(
        id=row.id,
        previous_manager_id=row.previous_manager_id,
        previous_manager_name=names.get(row.previous_manager_id) if row.previous_manager_id else None,
        manager_id=row.manager_id,
        manager_name=names.get(row.manager_id) if row.manager_id else None,
        effective_from=row.effective_from,
        effective_to=row.effective_to,
        remarks=row.remarks,
        is_hr_override=bool(row.is_hr_override),
        changed_by=authors.get(row.created_by_user_id) if row.created_by_user_id else None,
        status="Active" if open_assignment else "Closed",
        created_at=row.created_at,
    )


def _employee(row: HierarchyListItem, manager_effective_from: date | None = None) -> ReportingEmployee:
    return ReportingEmployee(
        id=row.id,
        code=row.employee_code,
        name=row.full_name,
        designation=row.designation_name or "Not assigned",
        department=row.department_name or "Not assigned",
        location=row.branch_name or "Not assigned",
        manager_id=row.reporting_manager_id,
        level=row.grade or "Not assigned",
        status="Active" if row.is_active else "Inactive",
        manager_effective_from=manager_effective_from,
    )
