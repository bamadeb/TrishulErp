from collections.abc import Collection
from datetime import date
from typing import Any

from sqlalchemy import ColumnElement, Select, func, or_, select
from sqlalchemy.orm import Session, aliased

from trishul_api.db.models import Branch, Department, Designation, Employee, Team, TeamMember
from trishul_api.modules.core.teams.schemas import (
    TeamDepartmentOption,
    TeamEmployeeOption,
    TeamEmployeeOptionQuery,
    TeamListItem,
    TeamMemberItem,
    TeamMembershipItem,
    TeamQuery,
)

_lead = aliased(Employee)


def _name(employee: type[Employee]) -> ColumnElement[str]:
    return func.concat_ws(" ", employee.first_name, employee.last_name)


def current_member(today: date) -> ColumnElement[bool]:
    """A core.team_member row that counts today (the service-call register uses the same test)."""
    return (
        TeamMember.is_active
        & (TeamMember.from_date <= today)
        & or_(TeamMember.to_date.is_(None), TeamMember.to_date >= today)
    )


def _member_count(today: date) -> ColumnElement[int]:
    return (
        select(func.count(TeamMember.id))
        .where(TeamMember.team_id == Team.id, current_member(today))
        .correlate(Team)
        .scalar_subquery()
    )


def _list_select(today: date) -> Select[*tuple[Any, ...]]:
    """Columns of TeamListItem."""
    return (
        select(
            Team.id,
            Team.name,
            Team.department_id,
            Department.name.label("department_name"),
            Team.branch_id,
            Branch.name.label("branch_name"),
            Team.team_lead_employee_id,
            _name(_lead).label("team_lead_name"),
            Team.is_active,
            _member_count(today).label("member_count"),
        )
        .join(Branch, Branch.id == Team.branch_id)
        .join(_lead, _lead.id == Team.team_lead_employee_id)
        .outerjoin(Department, Department.id == Team.department_id)
    )


class TeamRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    # ------------------------------------------------------------------ reads

    def search(self, query: TeamQuery, branch_ids: frozenset[int] | None) -> list[TeamListItem]:
        """branch_ids: the user's branches (None: all)."""
        statement = _list_select(date.today())
        if branch_ids is not None:
            statement = statement.where(Team.branch_id.in_(branch_ids or [0]))
        if query.branch_id is not None:
            statement = statement.where(Team.branch_id == query.branch_id)
        if query.department_id is not None:
            statement = statement.where(Team.department_id == query.department_id)
        if query.status != "all":
            statement = statement.where(Team.is_active == (query.status == "active"))
        if query.search:
            term = query.search.strip()
            statement = statement.where(
                or_(Team.name.contains(term, autoescape=True), _name(_lead).contains(term, autoescape=True))
            )
        rows = self._session.execute(statement.order_by(Branch.name, Team.name, Team.id)).mappings()
        return [TeamListItem.model_validate(row) for row in rows]

    def get(self, team_id: int) -> Team | None:
        return self._session.get(Team, team_id)

    def detail_row(self, team_id: int) -> dict[str, Any]:
        """One team with every field TeamDetail needs; the team must exist."""
        today = date.today()
        statement = (
            _list_select(today)
            .add_columns(Team.created_at, Team.updated_at, Team.row_version)
            .where(Team.id == team_id)
        )
        row = dict(self._session.execute(statement).mappings().one())
        members = self._session.execute(
            select(
                Employee.id.label("employee_id"),
                Employee.employee_code,
                _name(Employee).label("name"),
                Designation.name.label("designation"),
                TeamMember.from_date,
            )
            .join(Employee, Employee.id == TeamMember.employee_id)
            .outerjoin(Designation, Designation.id == Employee.designation_id)
            .where(TeamMember.team_id == team_id, current_member(today))
            .order_by(Employee.first_name, Employee.last_name)
        ).mappings()
        row["members"] = [TeamMemberItem.model_validate(member) for member in members]
        return row

    def current_members(self, team_id: int) -> list[TeamMember]:
        return list(
            self._session.scalars(select(TeamMember).where(TeamMember.team_id == team_id, current_member(date.today())))
        )

    def active_employees(self, employee_ids: Collection[int], branch_id: int) -> set[int]:
        """Those of `employee_ids` who are active employees of the branch."""
        if not employee_ids:
            return set()
        return set(
            self._session.scalars(
                select(Employee.id).where(
                    Employee.id.in_(employee_ids), Employee.is_active, Employee.branch_id == branch_id
                )
            )
        )

    def name_owner(self, branch_id: int, name: str) -> int | None:
        """The id of the active team of the branch with this name, or None."""
        return self._session.scalar(
            select(Team.id).where(Team.branch_id == branch_id, Team.name == name, Team.is_active).limit(1)
        )

    def department_options(self) -> list[TeamDepartmentOption]:
        rows = self._session.execute(
            select(Department.id, Department.code, Department.name)
            .where(Department.is_active)
            .order_by(Department.name)
        ).mappings()
        return [TeamDepartmentOption.model_validate(row) for row in rows]

    def department_name(self, department_id: int) -> str | None:
        """The name of an active department, or None."""
        return self._session.scalar(
            select(Department.name).where(Department.id == department_id, Department.is_active).limit(1)
        )

    def employee_options(self, query: TeamEmployeeOptionQuery) -> list[TeamEmployeeOption]:
        name = _name(Employee)
        statement = (
            select(
                Employee.id,
                Employee.employee_code,
                name.label("name"),
                Designation.name.label("designation"),
                Designation.code.label("designation_code"),
                func.coalesce(Designation.can_take_service_calls, False).label("can_take_service_calls"),
            )
            .outerjoin(Designation, Designation.id == Employee.designation_id)
            .where(Employee.is_active, Employee.branch_id == query.branch_id)
        )
        if query.department_id is not None:
            statement = statement.where(Employee.department_id == query.department_id)
        if query.search:
            term = query.search.strip()
            statement = statement.where(
                or_(name.contains(term, autoescape=True), Employee.employee_code.contains(term, autoescape=True))
            )
        statement = statement.order_by(Employee.first_name, Employee.last_name).limit(query.limit)
        rows = [dict(row) for row in self._session.execute(statement).mappings()]
        labels = self.assigned_team_names([row["id"] for row in rows])
        for row in rows:
            row["assigned_teams"] = labels.get(row["id"], [])
        return [TeamEmployeeOption.model_validate(row) for row in rows]

    def assigned_team_names(self, employee_ids: Collection[int]) -> dict[int, list[str]]:
        """Active team names for each employee, whether they are a member or the lead."""
        if not employee_ids:
            return {}
        today = date.today()
        names: dict[int, list[str]] = {}
        # Fetch each result in full: SQL Server (no MARS) refuses a second query while the first is still open.
        memberships = self._session.execute(
            select(TeamMember.employee_id, Team.name)
            .join(Team, Team.id == TeamMember.team_id)
            .where(TeamMember.employee_id.in_(employee_ids), Team.is_active, current_member(today))
        ).all()
        leads = self._session.execute(
            select(Team.team_lead_employee_id, Team.name).where(
                Team.team_lead_employee_id.in_(employee_ids), Team.is_active
            )
        ).all()
        for employee_id, team_name in (*memberships, *leads):
            bucket = names.setdefault(employee_id, [])
            if team_name not in bucket:
                bucket.append(team_name)
        for bucket in names.values():
            bucket.sort()
        return names

    def membership_history(self, employee_id: int) -> list[TeamMembershipItem]:
        """Every team_member stint for one employee, newest first. Closed rows stay in the table."""
        rows = self._session.execute(
            select(Team.id, Team.name, TeamMember.from_date, TeamMember.to_date, TeamMember.is_active)
            .join(Team, Team.id == TeamMember.team_id)
            .where(TeamMember.employee_id == employee_id)
            .order_by(TeamMember.from_date.desc(), TeamMember.id.desc())
        )
        return [
            TeamMembershipItem(
                team_id=team_id,
                team_name=name,
                role="Member",
                from_date=started,
                to_date=ended,
                status="Active" if active and ended is None else "Closed",
            )
            for team_id, name, started, ended, active in rows
        ]

    # ------------------------------------------------------------------ writes (committed by the service)

    def add(self, row: object) -> None:
        self._session.add(row)

    def flush(self) -> None:
        self._session.flush()
