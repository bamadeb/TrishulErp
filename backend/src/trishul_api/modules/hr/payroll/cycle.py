"""Company payroll cycles run from the 26th of one month through the 25th of the next.

November 2026 is 26 Oct 2026–25 Nov 2026. December 2026 is 26 Nov 2026–25 Dec 2026.
The payroll month stored on a run remains the first day of the named month.
"""

from datetime import date, timedelta

from sqlalchemy.orm import Session

from trishul_api.common.errors import ApiError


def payroll_cycle(period: date) -> tuple[date, date]:
    """Return the 26th-to-25th cycle for the payroll month containing ``period``."""
    month = period.replace(day=1)
    if month.month == 1:
        start = date(month.year - 1, 12, 26)
    else:
        start = date(month.year, month.month - 1, 26)
    return start, date(month.year, month.month, 25)


def payroll_month_for(day: date) -> date:
    """Named payroll month for a day. The 26th belongs to the next named month."""
    if day.day >= 26:
        if day.month == 12:
            return date(day.year + 1, 1, 1)
        return date(day.year, day.month + 1, 1)
    return day.replace(day=1)


def lock_opens_on(period: date) -> date:
    """HR may lock the day after the cycle end. The end date itself stays open."""
    _start, end = payroll_cycle(period)
    return end + timedelta(days=1)


def cycle_ready_to_lock(period: date, today: date | None = None) -> bool:
    current = date.today() if today is None else today
    return current >= lock_opens_on(period)


def mandatory_lock_blockers(
    *,
    period: date,
    today: date,
    employee_count: int,
    unclassified_days: int,
    already_locked: bool,
) -> list[str]:
    """Mandatory lock gates. Reminders, notifications and pending approvals are not gates."""
    reasons: list[str] = []
    if already_locked:
        reasons.append("This attendance cycle is already locked.")
    if not cycle_ready_to_lock(period, today):
        _start, end = payroll_cycle(period)
        reasons.append(
            f"Attendance cycle {_start:%d-%b-%Y} to {end:%d-%b-%Y} is not completed. "
            f"Locking is available from {lock_opens_on(period):%d-%b-%Y}."
        )
    if employee_count <= 0:
        reasons.append("Essential attendance data is missing.")
    if unclassified_days > 0:
        reasons.append(
            f"{unclassified_days} attendance day(s) have an invalid calculation."
        )
    return reasons


def payroll_period_locked(db: Session, period: date) -> bool:
    """A payroll month is locked only from the day after its cycle ends, and only when the lock exists."""
    if not cycle_ready_to_lock(period):
        return False
    from trishul_api.modules.hr.attendance.finalization_ops import is_month_finalized

    month = period.replace(day=1)
    return is_month_finalized(db, month.year, month.month)


def require_payroll_period_locked(db: Session, period: date) -> None:
    _start, end = payroll_cycle(period)
    label = end.strftime("%b %Y")
    opens = lock_opens_on(period)
    if not cycle_ready_to_lock(period):
        raise ApiError(
            f"Attendance for {label} can be finalized from {opens:%d-%b-%Y}, "
            f"the day after the cycle ends on {end:%d-%b-%Y}."
        )
    if payroll_period_locked(db, period):
        return
    raise ApiError(
        f"Attendance for {label} is not finalized. "
        "Complete Attendance Finalization before running payroll."
    )
