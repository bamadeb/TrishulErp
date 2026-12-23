"""Team Management reads. Attendance and leave status are the stored values, not a second calculation."""

import json
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import or_, select, text
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import ApiError, Forbidden, NotFound
from trishul_api.db.models import Branch, Department, Employee, Team, TeamMember
from trishul_api.db.models.generated.hr import (
    Attendance,
    AttendanceRegularization,
    Designation,
    LeaveRequest,
    LeaveType,
)
from trishul_api.modules.core.teams.repository import current_member
from trishul_api.modules.hr.team.schemas import (
    TeamChainPerson,
    TeamDepartmentStrength,
    TeamDirectory,
    TeamDirectoryItem,
    TeamEmployeeDetail,
    TeamGroup,
    TeamKpis,
    TeamOption,
    TeamOverview,
    RecruitmentApprovalDetail,
    RecruitmentApprovalPage,
    RecruitmentApprovalRow,
    RecruitmentDecisionOut,
    ReopeningApprovalPage,
    ReopeningApprovalRow,
    ReopeningDecisionOut,
    RecruitmentFeedbackItem,
    RecruitmentHistoryItem,
    RehireTeamPage,
    TeamPending,
    TeamPendingItem,
    TeamStrength,
)
from trishul_api.modules.hr.former_employees.service import FormerEmployeeService
from trishul_api.modules.hr.team.scope import (
    TeamScope,
    descendant_ids,
    direct_ids,
    resolve_team_scope,
)

_PAGE = 20
_PENDING = 40


def _name(first: str | None, last: str | None) -> str:
    return f"{first or ''} {last or ''}".strip() or "—"


def _chunks(ids: list[int], size: int = 1000) -> list[list[int]]:
    return [ids[index : index + size] for index in range(0, len(ids), size)] or [[]]


class TeamService:
    def __init__(self, db: Session) -> None:
        self._db = db

    def overview(self, actor: CurrentUser) -> TeamOverview:
        scope, people, departments, teams, members = self._graph(actor)
        visible = [person for person in people.values() if person["active"] and scope.allows(person["id"], person["department_id"])]
        visible_ids = {person["id"] for person in visible}
        manager_of = {person["id"]: person["manager_id"] for person in people.values()}
        today = self._attendance(scope, date.today())
        on_leave_ids = {employee_id for employee_id, status, _in, _out in today if status == "Leave"}
        on_leave_ids |= self._leave_cover(scope, date.today())
        member_ids = {employee_id for employee_id, _team in members}
        lead_ids = {team["lead_id"] for team in teams.values()}
        actor_id = actor.employee_id
        direct = direct_ids(actor_id, manager_of) & visible_ids if actor_id else set()
        indirect = (descendant_ids(actor_id, manager_of) - direct) & visible_ids if actor_id else set()
        dept_counts: dict[int | None, int] = defaultdict(int)
        for person in visible:
            dept_counts[person["department_id"]] += 1
        department_rows = [
            TeamDepartmentStrength(
                id=dept["id"],
                name=dept["name"],
                hod=_name(*self._person_name(people, dept["head_id"])),
                total=dept_counts.get(dept["id"], 0),
            )
            for dept in departments.values()
            if scope.mode == "all" or dept["id"] in scope.department_ids or dept_counts.get(dept["id"], 0)
        ]
        department_rows.sort(key=lambda row: (-row.total, row.name))
        manager_rows = self._manager_rows(visible, people, manager_of)
        team_rows = self._team_rows(teams, members, visible_ids, people, departments)
        unassigned = [
            TeamOption(id=person["id"], name=f"{person['code']} · {person['name']}")
            for person in sorted(visible, key=lambda row: row["code"])
            if person["manager_id"] is None
        ]
        present = sum(1 for _id, status, _in, _out in today if status == "Present" and _id in visible_ids)
        absent = sum(1 for _id, status, _in, _out in today if status == "Absent" and _id in visible_ids)
        missing = sum(
            1
            for employee_id, status, check_in, check_out in today
            if employee_id in visible_ids and check_in is not None and check_out is None and status not in {"Leave", "Holiday", "Week off"}
        )
        return TeamOverview(
            scope=self._label(scope),
            roles=list(scope.roles),
            kpis=TeamKpis(
                total_employees=len(visible),
                active_employees=sum(1 for person in visible if person["status"] == "Active"),
                departments=len({person["department_id"] for person in visible if person["department_id"]}),
                hods=len({dept["head_id"] for dept in departments.values() if dept["head_id"] and (scope.mode == "all" or dept["id"] in scope.department_ids)}),
                managers=sum(1 for row in manager_rows if row.direct),
                teams=len(team_rows),
                without_manager=len(unassigned),
                without_team=sum(1 for person in visible if person["id"] not in member_ids and person["id"] not in lead_ids),
                direct_reports=len(direct),
                indirect_reports=len(indirect),
                present_today=present,
                absent_today=absent,
                on_leave=len(on_leave_ids & visible_ids),
                missing_punches=missing,
                pending_leave=self._count_leave(scope),
                pending_regularization=self._count_regularization(scope),
            ),
            departments=department_rows,
            managers=manager_rows,
            teams=team_rows,
            unassigned=unassigned[:20],
        )

    def directory(
        self,
        actor: CurrentUser,
        *,
        search: str | None,
        department_id: int | None,
        branch_id: int | None,
        designation_id: int | None,
        manager_id: int | None,
        team_id: int | None,
        status: str | None,
        page: int,
        page_size: int,
    ) -> TeamDirectory:
        scope, people, departments, teams, members = self._graph(actor)
        page = max(page, 1)
        page_size = min(max(page_size, 1), 100)
        by_team = self._team_of(members, teams)
        manager_of = {person["id"]: person["manager_id"] for person in people.values()}
        allowed_managers = descendant_ids(manager_id, manager_of) | {manager_id} if manager_id else None
        needle = (search or "").strip().lower()
        visible = [person for person in people.values() if person["active"] and scope.allows(person["id"], person["department_id"])]
        rows = []
        for person in people.values():
            if not person["active"] or not scope.allows(person["id"], person["department_id"]):
                continue
            if department_id and person["department_id"] != department_id:
                continue
            if branch_id and person["branch_id"] != branch_id:
                continue
            if designation_id and person["designation_id"] != designation_id:
                continue
            if status and person["status"] != status:
                continue
            if allowed_managers is not None and person["id"] not in allowed_managers:
                continue
            team = by_team.get(person["id"])
            if team_id and (team is None or team["id"] != team_id):
                continue
            if needle and needle not in person["code"].lower() and needle not in person["name"].lower():
                continue
            rows.append(person)
        rows.sort(key=lambda person: (person["name"], person["code"]))
        start = (page - 1) * page_size
        chosen = rows[start : start + page_size]
        attendance = {employee_id: status for employee_id, status, _in, _out in self._attendance(scope, date.today())}
        items = [self._item(person, people, departments, by_team, attendance.get(person["id"], "—")) for person in chosen]
        return TeamDirectory(
            scope=self._label(scope),
            roles=list(scope.roles),
            total=len(rows),
            page=page,
            page_size=page_size,
            items=items,
            departments=self._options(visible, "department_id", "department"),
            branches=self._options(visible, "branch_id", "branch"),
            designations=self._options(visible, "designation_id", "designation"),
            managers=self._manager_options(visible, people),
            teams=self._team_options(visible, by_team),
        )

    def employee(self, actor: CurrentUser, employee_id: int) -> TeamEmployeeDetail:
        scope, people, departments, teams, members = self._graph(actor)
        person = people.get(employee_id)
        if person is None or not person["active"] or not scope.allows(person["id"], person["department_id"]):
            raise NotFound("That employee is outside your team.")
        by_team = self._team_of(members, teams)
        attendance = {row_id: status for row_id, status, _in, _out in self._attendance(scope, date.today())}
        manager_of = {row["id"]: row["manager_id"] for row in people.values()}
        chain: list[TeamChainPerson] = []
        seen: set[int] = set()
        current: int | None = employee_id
        while current is not None and current not in seen:
            seen.add(current)
            row = people.get(current)
            if row is None or not scope.allows(row["id"], row["department_id"]):
                break
            chain.append(self._chain_person(row))
            current = row["manager_id"]
        chain.reverse()
        directs = [
            self._chain_person(row)
            for row in people.values()
            if row["active"] and row["manager_id"] == employee_id and scope.allows(row["id"], row["department_id"])
        ]
        directs.sort(key=lambda row: row.name)
        return TeamEmployeeDetail(
            employee=self._item(person, people, departments, by_team, attendance.get(employee_id, "—")),
            chain=chain,
            direct_reports=directs,
        )

    def pending(
        self,
        actor: CurrentUser,
        *,
        search: str | None = None,
        department_id: int | None = None,
        status: str | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        page: int = 1,
        page_size: int = 10,
    ) -> TeamPending:
        scope, people, _departments, _teams, _members = self._graph(actor)
        own = actor.employee_id
        return TeamPending(
            leave=[row for row in self._pending_leave(scope, people) if row.employee_id != own],
            regularization=[row for row in self._pending_regularization(scope, people) if row.employee_id != own],
            recruitment=self._pending_recruitment(
                actor, search=search, department_id=department_id, status=status,
                date_from=date_from, date_to=date_to, page=page, page_size=page_size,
            ),
            reopening=self._pending_reopening(actor),
            rehire=self._pending_rehire(actor),
            as_of=date.today(),
        )

    def _pending_rehire(self, actor: CurrentUser) -> RehireTeamPage:
        items = FormerEmployeeService(self._db).team_queue(actor)
        return RehireTeamPage(total=len(items), items=items)

    def _graph(self, actor: CurrentUser):
        people = self._people()
        departments = {
            int(row.id): {"id": int(row.id), "name": row.name, "head_id": int(row.head_employee_id) if row.head_employee_id else None}
            for row in self._db.execute(select(Department.id, Department.name, Department.head_employee_id).where(Department.is_active == True)).all()  # noqa: E712
        }
        teams = {
            int(row.id): {
                "id": int(row.id),
                "name": row.name,
                "department_id": int(row.department_id) if row.department_id else None,
                "lead_id": int(row.team_lead_employee_id),
            }
            for row in self._db.execute(
                select(Team.id, Team.name, Team.department_id, Team.team_lead_employee_id).where(Team.is_active == True)  # noqa: E712
            ).all()
        }
        today = date.today()
        members = [
            (int(row.employee_id), int(row.team_id))
            for row in self._db.execute(select(TeamMember.employee_id, TeamMember.team_id).where(current_member(today))).all()
        ]
        actor_id = int(actor.employee_id) if actor.employee_id is not None else None
        headed = frozenset(dept["id"] for dept in departments.values() if actor_id is not None and dept["head_id"] == actor_id)
        led = frozenset(employee_id for employee_id, team_id in members if teams.get(team_id, {}).get("lead_id") == actor_id)
        scope = resolve_team_scope(
            actor_id=actor_id,
            is_hr=actor.can("hr.management.view", "core.employee.manage"),
            manager_of={person["id"]: person["manager_id"] for person in people.values()},
            department_of={person["id"]: person["department_id"] for person in people.values()},
            headed_department_ids=headed,
            led_member_ids=led,
        )
        if scope is None:
            raise Forbidden("Team Management is not assigned to your login.")
        return scope, people, departments, teams, members

    def _people(self) -> dict[int, dict]:
        designation = {int(row.id): row.name for row in self._db.execute(select(Designation.id, Designation.name)).all()}
        branch = {int(row.id): row.name for row in self._db.execute(select(Branch.id, Branch.name)).all()}
        department = {int(row.id): row.name for row in self._db.execute(select(Department.id, Department.name)).all()}
        people: dict[int, dict] = {}
        rows = self._db.execute(
            select(
                Employee.id,
                Employee.employee_code,
                Employee.first_name,
                Employee.last_name,
                Employee.department_id,
                Employee.designation_id,
                Employee.branch_id,
                Employee.reporting_manager_id,
                Employee.status,
                Employee.is_active,
            )
        ).all()
        for row in rows:
            employee_id = int(row.id)
            people[employee_id] = {
                "id": employee_id,
                "code": row.employee_code,
                "name": _name(row.first_name, row.last_name),
                "first": row.first_name,
                "last": row.last_name,
                "department_id": int(row.department_id) if row.department_id else None,
                "department": department.get(int(row.department_id), "—") if row.department_id else "—",
                "designation_id": int(row.designation_id) if row.designation_id else None,
                "designation": designation.get(int(row.designation_id), "—") if row.designation_id else "—",
                "branch_id": int(row.branch_id),
                "branch": branch.get(int(row.branch_id), "—"),
                "manager_id": int(row.reporting_manager_id) if row.reporting_manager_id else None,
                "status": row.status,
                "active": bool(row.is_active) and row.status != "Exited",
            }
        return people

    def _attendance(self, scope: TeamScope, day: date) -> list[tuple[int, str, object, object]]:
        stmt = select(Attendance.employee_id, Attendance.status, Attendance.check_in_at, Attendance.check_out_at).where(
            Attendance.attendance_date == day,
            Attendance.is_active == True,  # noqa: E712
        )
        stmt = self._restrict(stmt, scope, Attendance.employee_id)
        if stmt is None:
            return []
        return [(int(row.employee_id), row.status, row.check_in_at, row.check_out_at) for row in self._db.execute(stmt).all()]

    def _leave_cover(self, scope: TeamScope, day: date) -> set[int]:
        stmt = select(LeaveRequest.employee_id).where(
            LeaveRequest.is_active == True,  # noqa: E712
            LeaveRequest.status == "Approved",
            LeaveRequest.from_date <= day,
            LeaveRequest.to_date >= day,
        )
        stmt = self._restrict(stmt, scope, LeaveRequest.employee_id)
        if stmt is None:
            return set()
        return {int(employee_id) for employee_id in self._db.scalars(stmt).all()}

    def _count_leave(self, scope: TeamScope) -> int:
        stmt = select(LeaveRequest.id).where(LeaveRequest.is_active == True, LeaveRequest.status == "Pending")  # noqa: E712
        stmt = self._restrict(stmt, scope, LeaveRequest.employee_id)
        if stmt is None:
            return 0
        return len(self._db.scalars(stmt).all())

    def _count_regularization(self, scope: TeamScope) -> int:
        stmt = select(AttendanceRegularization.id).where(
            AttendanceRegularization.is_active == True,  # noqa: E712
            AttendanceRegularization.status == "Pending",
        )
        stmt = self._restrict(stmt, scope, AttendanceRegularization.employee_id)
        if stmt is None:
            return 0
        return len(self._db.scalars(stmt).all())

    def _pending_leave(self, scope: TeamScope, people: dict[int, dict]) -> list[TeamPendingItem]:
        stmt = (
            select(LeaveRequest, LeaveType.name)
            .join(LeaveType, LeaveType.id == LeaveRequest.leave_type_id)
            .where(LeaveRequest.is_active == True, LeaveRequest.status == "Pending")  # noqa: E712
            .order_by(LeaveRequest.created_at.desc())
        )
        stmt = self._restrict(stmt, scope, LeaveRequest.employee_id)
        if stmt is None:
            return []
        items: list[TeamPendingItem] = []
        for row, type_name in self._db.execute(stmt).all():
            person = people.get(int(row.employee_id))
            if person is None or not person["active"]:
                continue
            period = f"{row.from_date.isoformat()} to {row.to_date.isoformat()}"
            items.append(
                TeamPendingItem(
                    id=int(row.id),
                    kind="Leave",
                    employee_id=int(row.employee_id),
                    employee_code=person["code"],
                    employee_name=person["name"],
                    department=person["department"],
                    designation=person["designation"],
                    branch=person["branch"],
                    subject=type_name,
                    period=period,
                    measure=f"{row.days}",
                    reason=row.reason,
                    detail=f"{type_name} · {period} · {row.days} days",
                    status=row.status,
                    submitted_at=row.created_at,
                )
            )
            if len(items) >= _PENDING:
                break
        return items

    def _pending_regularization(self, scope: TeamScope, people: dict[int, dict]) -> list[TeamPendingItem]:
        stmt = (
            select(AttendanceRegularization, Attendance.attendance_date)
            .join(Attendance, Attendance.id == AttendanceRegularization.attendance_id)
            .where(AttendanceRegularization.is_active == True, AttendanceRegularization.status == "Pending")  # noqa: E712
            .order_by(AttendanceRegularization.created_at.desc())
        )
        stmt = self._restrict(stmt, scope, AttendanceRegularization.employee_id)
        if stmt is None:
            return []
        items: list[TeamPendingItem] = []
        for row, attendance_date in self._db.execute(stmt).all():
            person = people.get(int(row.employee_id))
            if person is None or not person["active"]:
                continue
            items.append(
                TeamPendingItem(
                    id=int(row.id),
                    kind="Attendance regularization",
                    employee_id=int(row.employee_id),
                    employee_code=person["code"],
                    employee_name=person["name"],
                    department=person["department"],
                    designation=person["designation"],
                    branch=person["branch"],
                    subject=row.requested_status,
                    period=attendance_date.isoformat(),
                    reason=row.reason,
                    detail=f"{attendance_date.isoformat()} · {row.requested_status}",
                    status=row.status,
                    submitted_at=row.created_at,
                )
            )
            if len(items) >= _PENDING:
                break
        return items

    def _restrict(self, stmt, scope: TeamScope, column):
        if scope.mode == "all":
            return stmt
        if scope.mode == "departments":
            if not scope.department_ids:
                return None
            return stmt.where(Employee.department_id.in_(scope.department_ids)) if column is Employee.id else self._department_people(stmt, scope, column)
        if not scope.employee_ids:
            return None
        parts = [column.in_(chunk) for chunk in _chunks(sorted(scope.employee_ids)) if chunk]
        return stmt.where(or_(*parts)) if parts else None

    def _department_people(self, stmt, scope: TeamScope, column):
        """Limit a non-employee table to employees in the headed departments."""
        allowed = select(Employee.id).where(Employee.department_id.in_(scope.department_ids))
        return stmt.where(column.in_(allowed))

    def _manager_rows(self, visible, people, manager_of) -> list[TeamStrength]:
        counts: dict[int, list[int]] = defaultdict(lambda: [0, 0])
        for person in visible:
            manager_id = person["manager_id"]
            if manager_id is None:
                continue
            counts[manager_id][0] += 1
            seen = {person["id"], manager_id}
            walker = manager_of.get(manager_id)
            while walker is not None and walker not in seen:
                seen.add(walker)
                counts[walker][1] += 1
                walker = manager_of.get(walker)
        rows: list[TeamStrength] = []
        for manager_id, (direct, indirect) in counts.items():
            if direct + indirect == 0:
                continue
            person = people.get(manager_id)
            department = "—"
            name = f"Employee {manager_id}"
            if person is not None:
                name = f"{person['code']} · {person['name']}"
                department = person["department"]
            rows.append(TeamStrength(id=manager_id, name=name, department=department, direct=direct, indirect=indirect, total=direct + indirect))
        rows.sort(key=lambda row: (-row.total, row.name))
        return rows

    def _team_rows(self, teams, members, visible_ids, people, departments) -> list[TeamGroup]:
        counts: dict[int, int] = defaultdict(int)
        for employee_id, team_id in members:
            if employee_id in visible_ids and team_id in teams:
                counts[team_id] += 1
        rows: list[TeamGroup] = []
        for team_id, total in counts.items():
            team = teams[team_id]
            lead = people.get(team["lead_id"])
            department = departments.get(team["department_id"] or -1, {}).get("name", "—")
            rows.append(
                TeamGroup(
                    id=team_id,
                    name=team["name"],
                    lead=_name(lead["first"], lead["last"]) if lead else "—",
                    department=department,
                    total=total,
                )
            )
        rows.sort(key=lambda row: (-row.total, row.name))
        return rows

    def _item(self, person, people, departments, by_team, attendance: str) -> TeamDirectoryItem:
        manager = people.get(person["manager_id"]) if person["manager_id"] else None
        department = departments.get(person["department_id"] or -1)
        hod = people.get(department["head_id"]) if department and department["head_id"] else None
        team = by_team.get(person["id"])
        lead = people.get(team["lead_id"]) if team else None
        return TeamDirectoryItem(
            id=person["id"],
            code=person["code"],
            name=person["name"],
            designation=person["designation"],
            department=person["department"],
            department_id=person["department_id"],
            branch=person["branch"],
            branch_id=person["branch_id"],
            manager=_name(manager["first"], manager["last"]) if manager else "—",
            manager_id=person["manager_id"],
            hod=_name(hod["first"], hod["last"]) if hod else "—",
            team_lead=_name(lead["first"], lead["last"]) if lead else "—",
            team=team["name"] if team else "—",
            team_id=team["id"] if team else None,
            status=person["status"],
            attendance_status=attendance,
        )

    def _chain_person(self, person) -> TeamChainPerson:
        return TeamChainPerson(
            id=person["id"], code=person["code"], name=person["name"], designation=person["designation"], department=person["department"]
        )

    def _team_of(self, members, teams) -> dict[int, dict]:
        found: dict[int, dict] = {}
        for employee_id, team_id in members:
            team = teams.get(team_id)
            if team is not None and employee_id not in found:
                found[employee_id] = team
        return found

    def _options(self, rows, id_key: str, name_key: str) -> list[TeamOption]:
        found: dict[int, str] = {}
        for person in rows:
            value = person[id_key]
            if value is not None:
                found[int(value)] = person[name_key]
        return [TeamOption(id=key, name=name) for key, name in sorted(found.items(), key=lambda item: item[1])]

    def _manager_options(self, rows, people) -> list[TeamOption]:
        found: dict[int, str] = {}
        for person in rows:
            manager_id = person["manager_id"]
            manager = people.get(manager_id) if manager_id else None
            if manager is not None:
                found[manager_id] = f"{manager['code']} · {manager['name']}"
        return [TeamOption(id=key, name=name) for key, name in sorted(found.items(), key=lambda item: item[1])]

    def _team_options(self, rows, by_team) -> list[TeamOption]:
        found: dict[int, str] = {}
        for person in rows:
            team = by_team.get(person["id"])
            if team is not None:
                found[team["id"]] = team["name"]
        return [TeamOption(id=key, name=name) for key, name in sorted(found.items(), key=lambda item: item[1])]

    def _person_name(self, people, employee_id: int | None) -> tuple[str | None, str | None]:
        person = people.get(employee_id) if employee_id else None
        if person is None:
            return None, None
        return person["first"], person["last"]

    @staticmethod
    def _label(scope: TeamScope) -> str:
        if scope.mode == "all":
            return "organization"
        if scope.mode == "departments":
            return "department"
        return "reporting"

    def _pending_recruitment(
        self,
        actor: CurrentUser,
        *,
        search: str | None,
        department_id: int | None,
        status: str | None,
        date_from: date | None,
        date_to: date | None,
        page: int,
        page_size: int,
    ) -> RecruitmentApprovalPage:
        page = max(page, 1)
        page_size = min(max(page_size, 1), 50)
        if actor.employee_id is None:
            return RecruitmentApprovalPage(total=0, pending_count=0, page=page, page_size=page_size, items=[], departments=[])
        rows = self._db.execute(
            text(
                """
                SELECT s.id, s.application_id, s.created_at, s.remarks, c.candidate_no, c.full_name,
                       q.job_title, q.requisition_no, d.id AS department_id, d.name AS department_name, b.name AS branch_name,
                       CASE
                         WHEN latest.action = N'Hold' THEN N'On Hold'
                         ELSE N'Pending'
                       END AS approval_status,
                       CASE
                         WHEN level1.action IN (N'Pending', N'Hold') THEN N'Hiring Manager'
                         ELSE N'HOD Approval'
                       END AS approval_stage
                FROM hr.recruitment_selection s
                JOIN hr.recruitment_application a ON a.id = s.application_id
                JOIN hr.recruitment_candidate c ON c.id = a.candidate_id
                JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
                LEFT JOIN hr.department d ON d.id = q.department_id
                LEFT JOIN hr.designation g ON g.id = q.designation_id
                LEFT JOIN hr.department gd ON gd.id = g.department_id
                LEFT JOIN core.employee hm ON hm.id = q.hiring_manager_employee_id
                LEFT JOIN hr.department md ON md.id = hm.department_id
                JOIN core.branch b ON b.id = q.branch_id
                OUTER APPLY (
                    SELECT TOP 1 action, approver_employee_id
                    FROM hr.recruitment_decision
                    WHERE entity_type = N'selection' AND entity_id = s.id AND level_no = 1
                    ORDER BY id DESC
                ) level1
                OUTER APPLY (
                    SELECT TOP 1 action, approver_employee_id
                    FROM hr.recruitment_decision
                    WHERE entity_type = N'selection' AND entity_id = s.id AND level_no = 2
                    ORDER BY id DESC
                ) level2
                OUTER APPLY (
                    SELECT TOP 1 action
                    FROM hr.recruitment_decision
                    WHERE entity_type = N'selection' AND entity_id = s.id
                    ORDER BY id DESC
                ) latest
                WHERE a.status NOT IN (N'Offer', N'Pre-Joining', N'Onboarding', N'Joined', N'Hired')
                  AND s.id = (SELECT MAX(s2.id) FROM hr.recruitment_selection s2 WHERE s2.application_id = s.application_id)
                  AND (
                    (
                      level1.action IN (N'Pending', N'Hold')
                      AND (level1.approver_employee_id = :employee_id OR q.hiring_manager_employee_id = :employee_id)
                    )
                    OR (
                      level1.action = N'Approved'
                      AND level2.action IN (N'Pending', N'Hold')
                      AND COALESCE(d.head_employee_id, gd.head_employee_id, md.head_employee_id) = :employee_id
                    )
                  )
                ORDER BY s.created_at DESC
                """
            ),
            {"employee_id": actor.employee_id},
        ).mappings().all()
        departments = {
            int(row["department_id"]): row["department_name"]
            for row in rows
            if row["department_id"] is not None
        }
        needle = (search or "").strip().lower()
        filtered = []
        for row in rows:
            if department_id and int(row["department_id"] or 0) != department_id:
                continue
            if status and status != row["approval_status"]:
                continue
            created = row["created_at"]
            created_day = created.date() if isinstance(created, datetime) else created
            if date_from and created_day < date_from:
                continue
            if date_to and created_day > date_to:
                continue
            haystack = " ".join(str(row[key] or "") for key in ("candidate_no", "full_name", "job_title", "requisition_no")).lower()
            if needle and needle not in haystack:
                continue
            filtered.append(row)
        total = len(filtered)
        window = filtered[(page - 1) * page_size: page * page_size]
        ratings = self._selection_ratings([int(row["application_id"]) for row in window])
        items = [
            RecruitmentApprovalRow(
                id=int(row["id"]),
                candidate_no=row["candidate_no"],
                candidate_name=row["full_name"],
                job_title=row["job_title"],
                requisition_no=row["requisition_no"],
                department=row["department_name"] or "—",
                department_id=int(row["department_id"] or 0),
                branch=row["branch_name"] or "—",
                rating=ratings.get(int(row["application_id"]), "—"),
                recommendation="Selected",
                submitted_at=row["created_at"],
                status=row["approval_status"],
                stage=row["approval_stage"],
                can_decide=True,
            )
            for row in window
        ]
        return RecruitmentApprovalPage(
            total=total,
            pending_count=len(rows),
            page=page,
            page_size=page_size,
            items=items,
            departments=[TeamOption(id=key, name=name) for key, name in sorted(departments.items(), key=lambda item: item[1])],
        )

    def _pending_reopening(self, actor: CurrentUser) -> ReopeningApprovalPage:
        from trishul_api.modules.hr.recruitment.service import RecruitmentService

        rows = RecruitmentService(self._db).pending_reopen_requests(actor)
        items = [
            ReopeningApprovalRow(
                application_id=int(row["applicationId"]),
                candidate_id=int(row["candidateId"]),
                candidate_no=row["candidateNo"],
                candidate_name=row["fullName"],
                job_title=row["jobTitle"],
                department=row["departmentName"],
                branch=row["branchName"],
                rejected_by=self._named(row.get("rejectedBy"), row.get("rejectedByRole") or "HOD"),
                rejected_at=row.get("rejectedAt"),
                requested_by=self._named(row.get("requestedBy"), row.get("requestedByRole") or "Hiring Manager"),
                requested_at=row["requestedAt"],
                reason=row.get("reason") or "—",
                status="Pending",
            )
            for row in rows
        ]
        return ReopeningApprovalPage(total=len(items), items=items)

    @staticmethod
    def _named(name: object, role: object) -> str:
        person = str(name or "").strip()
        label = str(role or "").strip()
        if person and label:
            return f"{person} ({label})"
        return person or "Employee information unavailable"

    def decide_reopen(self, actor: CurrentUser, application_id: int, action: str, remarks: str | None) -> ReopeningDecisionOut:
        from trishul_api.modules.hr.recruitment.service import RecruitmentService

        saved = RecruitmentService(self._db).decide_reopen(actor, application_id, action, remarks)
        return ReopeningDecisionOut(application_id=application_id, status=str(saved["status"]), stage=saved.get("stage"))

    def recruitment_detail(self, actor: CurrentUser, selection_id: int) -> RecruitmentApprovalDetail:
        row = self._selection_for_hod(actor, selection_id)
        feedback_rows = self._db.execute(
            text(
                """
                SELECT rd.name AS round_name, f.scores, f.recommendation, f.strengths, f.improvements,
                       LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N''))) AS interviewer_name
                FROM hr.recruitment_feedback f
                JOIN hr.recruitment_interview i ON i.id = f.interview_id
                JOIN core.employee e ON e.id = f.interviewer_employee_id
                LEFT JOIN hr.recruitment_round rd ON rd.id = i.round_id
                WHERE i.application_id = :application_id AND f.submitted = 1
                ORDER BY ISNULL(rd.sequence_no, 99), f.id
                """
            ),
            {"application_id": int(row["application_id"])},
        ).mappings().all()
        history_rows = self._db.execute(
            text(
                """
                SELECT N'Submitted' AS action, s.created_at AS at, s.remarks,
                       LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N''))) AS actor
                FROM hr.recruitment_selection s
                LEFT JOIN core.app_user u ON u.id = s.created_by_user_id
                LEFT JOIN core.employee e ON e.id = u.employee_id
                WHERE s.id = :id
                UNION ALL
                SELECT d.action, d.decided_at, d.comments,
                       LTRIM(RTRIM(e.first_name + N' ' + ISNULL(e.last_name, N'')))
                FROM hr.recruitment_decision d
                LEFT JOIN core.employee e ON e.id = d.approver_employee_id
                WHERE d.entity_type = N'selection' AND d.entity_id = :id
                ORDER BY at
                """
            ),
            {"id": selection_id},
        ).mappings().all()
        salary = row["proposed_salary"]
        return RecruitmentApprovalDetail(
            selection_id=selection_id,
            can_decide=True,
            status=row["approval_status"],
            stage=self._open_stage_name(selection_id),
            hod_name=row["hod_name"] or "—",
            hr_owner=row["hr_owner"] or "—",
            recommendation=row["decision"],
            remarks=row["remarks"],
            proposed_salary=str(salary) if isinstance(salary, Decimal) else (str(salary) if salary is not None else None),
            proposed_joining=row["proposed_joining"],
            submitted_by=row["submitted_by"] or "—",
            submitted_at=row["created_at"],
            candidate_no=row["candidate_no"],
            full_name=row["full_name"],
            email=row["email"],
            mobile=row["mobile"],
            qualification=row["qualification"],
            institution=row["institution"],
            total_experience=row["total_experience"],
            notice_period=row["notice_period"],
            current_ctc=str(row["current_ctc"]) if row["current_ctc"] is not None else None,
            expected_ctc=str(row["expected_ctc"]) if row["expected_ctc"] is not None else None,
            availability_date=row["availability_date"],
            current_employer=row["current_employer"],
            current_designation=row["current_designation"],
            requisition_no=row["requisition_no"],
            job_title=row["job_title"],
            department=row["department_name"],
            branch=row["branch_name"],
            hiring_manager=row["hiring_manager"] or "—",
            designation=row["designation_name"],
            feedback=[
                RecruitmentFeedbackItem(
                    round_name=item["round_name"] or "Interview",
                    interviewer_name=item["interviewer_name"] or "—",
                    rating=self._format_rating(item["scores"]),
                    recommendation=item["recommendation"],
                    strengths=item["strengths"],
                    improvements=item["improvements"],
                )
                for item in feedback_rows
            ],
            history=[
                RecruitmentHistoryItem(
                    action=item["action"],
                    actor=item["actor"] or "—",
                    remarks=item["remarks"],
                    at=item["at"],
                )
                for item in history_rows
            ],
        )

    def _open_stage_name(self, selection_id: int) -> str:
        stage = self._open_decision(selection_id)
        return str(stage["stage"]) if stage else "Closed"

    def _open_decision(self, selection_id: int):
        return self._db.execute(
            text(
                """
                SELECT
                    CASE
                        WHEN level1.action IN (N'Pending', N'Hold') THEN N'Hiring Manager'
                        WHEN level1.action = N'Approved' AND level2.action IN (N'Pending', N'Hold') THEN N'HOD Approval'
                        ELSE NULL
                    END AS stage,
                    CASE
                        WHEN level1.action IN (N'Pending', N'Hold') THEN level1.id
                        WHEN level1.action = N'Approved' AND level2.action IN (N'Pending', N'Hold') THEN level2.id
                        ELSE NULL
                    END AS decision_id
                FROM (SELECT :id AS selection_id) seed
                OUTER APPLY (
                    SELECT TOP 1 id, action
                    FROM hr.recruitment_decision
                    WHERE entity_type = N'selection' AND entity_id = seed.selection_id AND level_no = 1
                    ORDER BY id DESC
                ) level1
                OUTER APPLY (
                    SELECT TOP 1 id, action
                    FROM hr.recruitment_decision
                    WHERE entity_type = N'selection' AND entity_id = seed.selection_id AND level_no = 2
                    ORDER BY id DESC
                ) level2
                """
            ),
            {"id": selection_id},
        ).mappings().first()

    def _save_decision(self, decision_id: int, action: str, note: str, actor: CurrentUser) -> None:
        saved = self._db.execute(
            text(
                """
                UPDATE hr.recruitment_decision
                SET action = :action, comments = :comments, decided_at = SYSUTCDATETIME(), decided_by_user_id = :user_id
                OUTPUT INSERTED.id
                WHERE id = :id AND action IN (N'Pending', N'Hold')
                """
            ),
            {"id": decision_id, "action": action, "comments": note or None, "user_id": actor.id},
        ).scalar()
        if saved is None:
            raise ApiError("This selection has already been decided.")

    def decide_recruitment(self, actor: CurrentUser, selection_id: int, action: str, remarks: str | None) -> RecruitmentDecisionOut:
        if action not in {"Approved", "Rejected", "Returned", "Hold"}:
            raise ApiError("Choose approve, reject, return to HR or hold.")
        note = (remarks or "").strip()
        if not note:
            raise ApiError("Remarks are required for this decision.")
        row = self._selection_for_hod(actor, selection_id)
        open_stage = self._open_decision(selection_id)
        if open_stage is None or not open_stage["stage"] or not open_stage["decision_id"]:
            raise ApiError("This selection has already been decided.")
        if open_stage["stage"] == "Hiring Manager":
            return self._decide_manager_selection(actor, selection_id, action, note, row, int(open_stage["decision_id"]))
        if int(row["head_employee_id"] or 0) != int(actor.employee_id or 0):
            raise Forbidden("Only the assigned head of department can decide this selection.")
        application_status = {
            "Approved": "Selected",
            "Rejected": "Rejected",
            "Returned": "Returned to HR",
            "Hold": None,
        }[action]
        self._save_decision(int(open_stage["decision_id"]), action, note, actor)
        if application_status:
            self._db.execute(
                text(
                    """
                    UPDATE hr.recruitment_application
                    SET status = :status, updated_at = SYSUTCDATETIME(), updated_by_user_id = :user_id
                    WHERE id = :id
                    """
                ),
                {"status": application_status, "user_id": actor.id, "id": int(row["application_id"])},
            )
        if action in {"Approved", "Rejected"}:
            self._db.execute(
                text(
                    """
                    UPDATE hr.recruitment_candidate
                    SET status = :status, updated_at = SYSUTCDATETIME(), updated_by_user_id = :user_id
                    WHERE id = (SELECT candidate_id FROM hr.recruitment_application WHERE id = :id)
                      AND status NOT IN (N'Joined', N'Hired')
                    """
                ),
                {"status": application_status, "user_id": actor.id, "id": int(row["application_id"])},
            )
        owner = row["hr_owner"] or "the assigned recruiter"
        message = {
            "Approved": "Head of department approved the selection.",
            "Rejected": "Head of department rejected the selection.",
            "Returned": f"Returned to HR ({owner}).",
            "Hold": "Head of department put the selection on hold.",
        }[action]
        if note:
            message = f"{message} {note}"
        self._db.execute(
            text(
                """
                INSERT INTO hr.recruitment_activity (entity_type, entity_id, message, created_by_user_id)
                VALUES (N'application', :id, :message, :user_id)
                """
            ),
            {"id": int(row["application_id"]), "message": message[:500], "user_id": actor.id},
        )
        self._db.commit()
        return RecruitmentDecisionOut(selection_id=selection_id, status=application_status or "On Hold")

    def _selection_for_hod(self, actor: CurrentUser, selection_id: int):
        if actor.employee_id is None:
            raise Forbidden("Only the department head can decide this selection.")
        row = self._db.execute(
            text(
                """
                SELECT s.id, s.application_id, s.decision, s.remarks, s.proposed_salary, s.proposed_joining, s.created_at,
                       c.candidate_no, c.full_name, c.email, c.mobile, c.qualification, c.institution, c.total_experience,
                       c.notice_period, c.current_ctc, c.expected_ctc, c.availability_date, c.current_employer, c.current_designation,
                       q.requisition_no, q.job_title, d.name AS department_name,
                       COALESCE(d.head_employee_id, gd.head_employee_id, md.head_employee_id) AS head_employee_id,
                       b.name AS branch_name,
                       g.name AS designation_name,
                       LTRIM(RTRIM(m.first_name + N' ' + ISNULL(m.last_name, N''))) AS hiring_manager,
                       LTRIM(RTRIM(h.first_name + N' ' + ISNULL(h.last_name, N''))) AS hod_name,
                       LTRIM(RTRIM(r.first_name + N' ' + ISNULL(r.last_name, N''))) AS hr_owner,
                       LTRIM(RTRIM(su.first_name + N' ' + ISNULL(su.last_name, N''))) AS submitted_by,
                       pending.level_no AS pending_level,
                       CASE
                         WHEN EXISTS (
                           SELECT 1 FROM hr.recruitment_decision rd
                           WHERE rd.entity_type = N'selection' AND rd.entity_id = s.id AND rd.level_no = 2
                             AND rd.action IN (N'Approved', N'Rejected', N'Returned')
                         ) THEN N'Closed'
                         WHEN EXISTS (
                           SELECT 1 FROM hr.recruitment_decision hd
                           WHERE hd.entity_type = N'selection' AND hd.entity_id = s.id AND hd.action = N'Hold'
                             AND hd.id = (SELECT MAX(id) FROM hr.recruitment_decision WHERE entity_type = N'selection' AND entity_id = s.id)
                         ) THEN N'On Hold'
                         ELSE N'Pending'
                       END AS approval_status
                FROM hr.recruitment_selection s
                JOIN hr.recruitment_application a ON a.id = s.application_id
                JOIN hr.recruitment_candidate c ON c.id = a.candidate_id
                JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
                LEFT JOIN hr.department d ON d.id = q.department_id
                LEFT JOIN hr.designation g ON g.id = q.designation_id
                LEFT JOIN hr.department gd ON gd.id = g.department_id
                LEFT JOIN core.employee hm ON hm.id = q.hiring_manager_employee_id
                LEFT JOIN hr.department md ON md.id = hm.department_id
                JOIN core.branch b ON b.id = q.branch_id
                LEFT JOIN core.employee m ON m.id = q.hiring_manager_employee_id
                LEFT JOIN core.employee h ON h.id = COALESCE(d.head_employee_id, gd.head_employee_id, md.head_employee_id)
                LEFT JOIN core.employee r ON r.id = q.recruiter_employee_id
                LEFT JOIN core.app_user u ON u.id = s.created_by_user_id
                LEFT JOIN core.employee su ON su.id = u.employee_id
                OUTER APPLY (
                    SELECT TOP 1 level_no
                    FROM hr.recruitment_decision
                    WHERE entity_type = N'selection' AND entity_id = s.id
                      AND action IN (N'Pending', N'Hold')
                      AND approver_employee_id = :employee_id
                    ORDER BY level_no
                ) pending
                WHERE s.id = :id
                """
            ),
            {"id": selection_id, "employee_id": actor.employee_id},
        ).mappings().first()
        if row is None:
            raise NotFound("Selection approval was not found.")
        is_head = int(row["head_employee_id"] or 0) == int(actor.employee_id)
        is_assigned = int(row.get("pending_level") or 0) in {1, 2}
        if not is_head and not is_assigned:
            raise Forbidden("Only the assigned approver can decide this selection.")
        if int(row.get("pending_level") or 0) == 2 and not is_head:
            raise Forbidden("Only the head of this department can decide the selection.")
        return row

    def _decide_manager_selection(self, actor: CurrentUser, selection_id: int, action: str, note: str, row, decision_id: int) -> RecruitmentDecisionOut:
        if action == "Returned":
            raise ApiError("Return to HR is available to the head of department.")
        manager_id = self._db.execute(
            text(
                """
                SELECT q.hiring_manager_employee_id
                FROM hr.recruitment_selection s
                JOIN hr.recruitment_application a ON a.id = s.application_id
                JOIN hr.recruitment_requisition q ON q.id = a.requisition_id
                WHERE s.id = :id
                """
            ),
            {"id": selection_id},
        ).scalar()
        if int(manager_id or 0) != int(actor.employee_id or 0):
            raise Forbidden("Only the assigned hiring manager can decide this selection.")
        decision = {"Approved": "Selected", "Rejected": "Rejected", "Hold": "Hold"}[action]
        head_id = int(row["head_employee_id"] or 0)
        if decision == "Selected" and not head_id:
            raise ApiError("This requisition has no head of department. Assign one before continuing this approval.")
        self._save_decision(decision_id, "Approved" if decision == "Selected" else decision, note, actor)
        self._db.execute(
            text("UPDATE hr.recruitment_selection SET decision = :decision, remarks = :remarks WHERE id = :id"),
            {"id": selection_id, "decision": decision, "remarks": note or None},
        )
        if decision == "Selected":
            existing = self._db.execute(
                text(
                    """
                    SELECT TOP 1 id FROM hr.recruitment_decision
                    WHERE entity_type = N'selection' AND entity_id = :id AND level_no = 2 AND action = N'Pending'
                    """
                ),
                {"id": selection_id},
            ).scalar()
            if existing is None:
                self._db.execute(
                    text(
                        """
                        INSERT INTO hr.recruitment_decision (entity_type, entity_id, level_no, approver_employee_id, action, decided_by_user_id)
                        VALUES (N'selection', :id, 2, :approver, N'Pending', :user_id)
                        """
                    ),
                    {"id": selection_id, "approver": head_id, "user_id": actor.id},
                )
            application_status = "Pending Selection"
        else:
            application_status = "Rejected" if decision == "Rejected" else "On Hold"
        self._db.execute(
            text(
                """
                UPDATE hr.recruitment_application
                SET status = :status, updated_at = SYSUTCDATETIME(), updated_by_user_id = :user_id
                WHERE id = :id
                """
            ),
            {"status": application_status, "user_id": actor.id, "id": int(row["application_id"])},
        )
        self._db.execute(
            text(
                """
                UPDATE hr.recruitment_candidate
                SET status = :status, updated_at = SYSUTCDATETIME(), updated_by_user_id = :user_id
                WHERE id = (SELECT candidate_id FROM hr.recruitment_application WHERE id = :id)
                  AND status NOT IN (N'Joined', N'Hired')
                """
            ),
            {"status": application_status, "user_id": actor.id, "id": int(row["application_id"])},
        )
        self._db.execute(
            text(
                """
                INSERT INTO hr.recruitment_activity (entity_type, entity_id, message, created_by_user_id)
                VALUES (N'application', :id, :message, :user_id)
                """
            ),
            {"id": int(row["application_id"]), "message": f"Hiring manager submitted: {decision}."[:500], "user_id": actor.id},
        )
        self._db.commit()
        return RecruitmentDecisionOut(selection_id=selection_id, status=application_status)

    def _selection_ratings(self, application_ids: list[int]) -> dict[int, str]:
        if not application_ids:
            return {}
        marks = ",".join(str(int(value)) for value in application_ids)
        rows = self._db.execute(
            text(
                f"""
                SELECT i.application_id, f.scores
                FROM hr.recruitment_feedback f
                JOIN hr.recruitment_interview i ON i.id = f.interview_id
                WHERE f.submitted = 1 AND i.application_id IN ({marks})
                """
            )
        ).mappings().all()
        grouped: dict[int, list[float]] = defaultdict(list)
        for row in rows:
            grouped[int(row["application_id"])].extend(self._score_values(row["scores"]))
        return {
            application_id: f"{sum(values) / len(values):.1f} / 5"
            for application_id, values in grouped.items()
            if values
        }

    @staticmethod
    def _score_values(raw: object) -> list[float]:
        if not raw:
            return []
        try:
            parsed = json.loads(str(raw))
        except json.JSONDecodeError:
            return []
        if not isinstance(parsed, dict):
            return []
        values: list[float] = []
        for value in parsed.values():
            try:
                number = float(value)
            except (TypeError, ValueError):
                continue
            if number > 0:
                values.append(number)
        return values

    @classmethod
    def _format_rating(cls, raw: object) -> str:
        values = cls._score_values(raw)
        if not values:
            return "—"
        return f"{sum(values) / len(values):.0f}/5"
