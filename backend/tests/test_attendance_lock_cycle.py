"""Attendance lock opens the day after a 26th-to-25th cycle ends."""

from datetime import date

from trishul_api.modules.hr.payroll.cycle import (
    cycle_ready_to_lock,
    lock_opens_on,
    mandatory_lock_blockers,
    payroll_cycle,
    payroll_month_for,
)


def test_lock_dates_follow_the_cycle_not_the_calendar_month() -> None:
    november = date(2026, 11, 1)
    december = date(2026, 12, 1)
    january = date(2027, 1, 1)
    assert payroll_cycle(november) == (date(2026, 10, 26), date(2026, 11, 25))
    assert lock_opens_on(november) == date(2026, 11, 26)
    assert lock_opens_on(december) == date(2026, 12, 26)
    assert lock_opens_on(january) == date(2027, 1, 26)
    assert payroll_month_for(date(2026, 10, 26)) == november
    assert payroll_month_for(date(2026, 11, 25)) == november
    assert payroll_month_for(date(2026, 11, 26)) == december


def test_locking_is_blocked_before_and_on_the_cycle_end_date() -> None:
    november = date(2026, 11, 1)
    assert cycle_ready_to_lock(november, date(2026, 11, 24)) is False
    assert cycle_ready_to_lock(november, date(2026, 11, 25)) is False
    assert cycle_ready_to_lock(november, date(2026, 11, 26)) is True
    assert cycle_ready_to_lock(date(2026, 12, 1), date(2026, 12, 25)) is False
    assert cycle_ready_to_lock(date(2026, 12, 1), date(2026, 12, 26)) is True


def test_only_mandatory_failures_block_locking() -> None:
    period = date(2026, 11, 1)
    ready = date(2026, 11, 26)
    assert mandatory_lock_blockers(
        period=period, today=ready, employee_count=16, unclassified_days=0, already_locked=False
    ) == []
    open_cycle = mandatory_lock_blockers(
        period=period, today=date(2026, 11, 25), employee_count=16, unclassified_days=0, already_locked=False
    )
    assert any("not completed" in reason for reason in open_cycle)
    invalid = mandatory_lock_blockers(
        period=period, today=ready, employee_count=16, unclassified_days=2, already_locked=False
    )
    assert any("invalid" in reason for reason in invalid)
    missing = mandatory_lock_blockers(
        period=period, today=ready, employee_count=0, unclassified_days=0, already_locked=False
    )
    assert any("missing" in reason for reason in missing)
    duplicate = mandatory_lock_blockers(
        period=period, today=ready, employee_count=16, unclassified_days=0, already_locked=True
    )
    assert any("already locked" in reason for reason in duplicate)
