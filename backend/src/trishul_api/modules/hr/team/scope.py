"""Who a Team Management user may see.

HR (hr.management.view or core.employee.manage) sees the organization.
A department head (hr.department.head_employee_id) sees that department.
Everyone else sees people who report to them, directly or further down,
plus current members of teams they lead (core.team.team_lead_employee_id).
Designation names are not used.
"""

from collections import defaultdict
from dataclasses import dataclass
from typing import Literal

ScopeMode = Literal["all", "departments", "employees"]


@dataclass(frozen=True)
class TeamScope:
    mode: ScopeMode
    roles: tuple[str, ...]
    department_ids: frozenset[int]
    employee_ids: frozenset[int]

    def allows(self, employee_id: int, department_id: int | None) -> bool:
        if self.mode == "all":
            return True
        if self.mode == "departments":
            return department_id in self.department_ids
        return employee_id in self.employee_ids


def descendant_ids(root: int, manager_of: dict[int, int | None]) -> set[int]:
    """Everyone who reaches `root` by walking reporting_manager_id. `root` is excluded."""
    children: dict[int, list[int]] = defaultdict(list)
    for employee_id, manager_id in manager_of.items():
        if manager_id is not None:
            children[manager_id].append(employee_id)
    found: set[int] = set()
    stack = list(children.get(root, []))
    while stack:
        current = stack.pop()
        if current in found or current == root:
            continue
        found.add(current)
        stack.extend(children.get(current, []))
    return found


def direct_ids(root: int, manager_of: dict[int, int | None]) -> set[int]:
    return {employee_id for employee_id, manager_id in manager_of.items() if manager_id == root and employee_id != root}


def resolve_team_scope(
    *,
    actor_id: int | None,
    is_hr: bool,
    manager_of: dict[int, int | None],
    department_of: dict[int, int | None],
    headed_department_ids: frozenset[int],
    led_member_ids: frozenset[int],
) -> TeamScope | None:
    """None means this login has no team scope. The caller turns that into 403."""
    roles: list[str] = []
    if is_hr:
        roles.append("HR")
    if headed_department_ids:
        roles.append("HOD")
    if actor_id is not None and direct_ids(actor_id, manager_of):
        roles.append("Manager")
    if led_member_ids:
        roles.append("Team Lead")

    if is_hr:
        return TeamScope("all", tuple(roles), frozenset(), frozenset())
    if actor_id is None:
        return None
    if headed_department_ids:
        return TeamScope("departments", tuple(roles), headed_department_ids, frozenset())

    visible = descendant_ids(actor_id, manager_of) | set(led_member_ids)
    visible.discard(actor_id)
    active = {employee_id for employee_id in visible if employee_id in department_of}
    if not active:
        return None
    return TeamScope("employees", tuple(roles) or ("Manager",), frozenset(), frozenset(active))
