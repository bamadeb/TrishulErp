"""Team scope follows department heads, reporting lines and team membership."""

from trishul_api.modules.hr.team.scope import descendant_ids, resolve_team_scope


def test_descendants_include_indirect_and_skip_cycles():
    managers = {2: 1, 3: 2, 4: 3, 1: 4, 9: 8}
    assert descendant_ids(1, managers) == {2, 3, 4}
    assert 9 not in descendant_ids(1, managers)


def test_hr_sees_the_organization_even_when_they_head_a_department():
    scope = resolve_team_scope(
        actor_id=1,
        is_hr=True,
        manager_of={2: 1},
        department_of={1: 10, 2: 10},
        headed_department_ids=frozenset({10}),
        led_member_ids=frozenset({2}),
    )
    assert scope is not None
    assert scope.mode == "all"
    assert scope.roles == ("HR", "HOD", "Manager", "Team Lead")


def test_hod_sees_only_the_headed_department():
    scope = resolve_team_scope(
        actor_id=1,
        is_hr=False,
        manager_of={2: 1, 3: 8},
        department_of={1: 10, 2: 10, 3: 20},
        headed_department_ids=frozenset({10}),
        led_member_ids=frozenset(),
    )
    assert scope is not None
    assert scope.mode == "departments"
    assert scope.allows(2, 10)
    assert not scope.allows(3, 20)


def test_manager_does_not_see_another_managers_team():
    scope = resolve_team_scope(
        actor_id=1,
        is_hr=False,
        manager_of={2: 1, 3: 2, 4: 8},
        department_of={2: 10, 3: 10, 4: 10},
        headed_department_ids=frozenset(),
        led_member_ids=frozenset(),
    )
    assert scope is not None
    assert scope.mode == "employees"
    assert scope.employee_ids == frozenset({2, 3})
    assert not scope.allows(4, 10)


def test_team_lead_sees_members_who_do_not_report_to_them():
    scope = resolve_team_scope(
        actor_id=5,
        is_hr=False,
        manager_of={6: 8},
        department_of={6: 10},
        headed_department_ids=frozenset(),
        led_member_ids=frozenset({6}),
    )
    assert scope is not None
    assert scope.roles == ("Team Lead",)
    assert scope.allows(6, 10)


def test_employee_with_no_team_has_no_scope():
    assert (
        resolve_team_scope(
            actor_id=7,
            is_hr=False,
            manager_of={7: 1},
            department_of={7: 10},
            headed_department_ids=frozenset(),
            led_member_ids=frozenset(),
        )
        is None
    )
