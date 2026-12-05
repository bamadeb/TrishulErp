"""Company working-hours policy: 9:30–5:30, lunch, grace, and official visits."""

from datetime import date, datetime, time

from trishul_api.modules.hr.attendance.policy import (
    NET_MINUTES,
    OfficialVisit,
    account_for_day,
    classify_arrival,
    classify_completed_day,
    expected_net_minutes,
    grace_days_before,
    leaves_early,
    net_worked_minutes,
    punch_counts_for_attendance,
    punch_sessions,
    punches_for_shift_day,
    resolve_current_punch,
    session_worked_minutes,
    shift_gross_minutes,
)

DAY = date(2026, 11, 25)


def at(hour: int, minute: int, day: date = DAY) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute)


def test_on_time_arrival_is_present_with_no_grace_and_no_deduction() -> None:
    result = classify_arrival(at(9, 30), DAY, grace_used_before=0)
    assert result.attendance_status == "Present"
    assert result.payroll_status == "Present"
    assert result.uses_grace is False

    earlier = classify_arrival(at(9, 10), DAY, grace_used_before=2)
    assert earlier.attendance_status == "Present"
    assert earlier.uses_grace is False


def test_grace_is_tracked_for_the_first_three_days_of_the_month() -> None:
    firsts = [
        (date(2026, 11, 2), datetime(2026, 11, 2, 9, 40)),
        (date(2026, 11, 3), datetime(2026, 11, 3, 9, 45)),
        (date(2026, 11, 4), datetime(2026, 11, 4, 9, 20)),
    ]
    assert grace_days_before(firsts, date(2026, 11, 5)) == 2

    within = classify_arrival(at(9, 44), DAY, grace_used_before=2)
    assert within.attendance_status == "Present"
    assert within.payroll_status == "Present"
    assert within.uses_grace is True
    assert "Grace day 3 of 3" in within.remarks


def test_fourth_late_day_stays_late_and_deducts_a_half_day() -> None:
    result = classify_arrival(at(9, 40), DAY, grace_used_before=3)
    assert result.attendance_status == "Late"
    assert result.payroll_status == "Half day"
    assert result.uses_grace is False
    assert "Half-day salary deduction" in result.remarks


def test_arrival_after_the_fifteen_minute_grace_deducts_immediately() -> None:
    result = classify_arrival(at(9, 50), DAY, grace_used_before=0)
    assert result.attendance_status == "Late"
    assert result.payroll_status == "Half day"
    assert result.late_minutes == 5


def test_lunch_is_deducted_from_a_full_office_day() -> None:
    assert expected_net_minutes() == NET_MINUTES == 450
    punches = [("IN", at(9, 30)), ("OUT", at(17, 30))]
    typed = [(when, kind) for kind, when in punches]
    assert net_worked_minutes(typed, DAY) == 450


def test_lunch_is_not_deducted_twice_when_the_employee_is_already_out() -> None:
    typed = [(at(9, 30), "IN"), (at(13, 0), "OUT"), (at(14, 30), "IN"), (at(17, 30), "OUT")]
    # 3h 30m + 3h, lunch falls in the gap.
    assert net_worked_minutes(typed, DAY) == 6 * 60 + 30


def test_early_exit_before_five_thirty() -> None:
    assert leaves_early(at(17, 0), DAY) is True
    assert leaves_early(at(17, 30), DAY) is False


def test_missing_out_is_not_a_completed_day() -> None:
    typed = [(at(9, 30), "IN")]
    assert net_worked_minutes(typed, DAY) == 0


def test_session_worked_minutes_sums_closed_pairs_and_live_open_in() -> None:
    """Jyoti: 09:36→11:57 + open IN from 12:00 → at 12:50 = 3h 11m."""
    typed = [
        (datetime(2026, 11, 27, 9, 36), "IN"),
        (datetime(2026, 11, 27, 11, 57), "OUT"),
        (datetime(2026, 11, 27, 12, 0), "IN"),
    ]
    pairs, open_in = punch_sessions(typed)
    assert len(pairs) == 1 and open_in == datetime(2026, 11, 27, 12, 0)
    total, parts, _ = session_worked_minutes(typed, now=datetime(2026, 11, 27, 12, 50))
    assert parts == [2 * 60 + 21, 50]
    assert total == 3 * 60 + 11
    assert shift_gross_minutes() == 8 * 60
    assert shift_gross_minutes() - total == 4 * 60 + 49


def test_session_worked_minutes_freezes_when_checked_out() -> None:
    """Parsuram: 09:26→12:47 = 3h 21m, currently OUT."""
    typed = [
        (datetime(2026, 11, 27, 9, 26), "IN"),
        (datetime(2026, 11, 27, 12, 47), "OUT"),
    ]
    total, parts, open_in = session_worked_minutes(typed, now=datetime(2026, 11, 27, 13, 0))
    assert open_in is None
    assert parts == [3 * 60 + 21]
    assert total == 3 * 60 + 21
    assert shift_gross_minutes() - total == 4 * 60 + 39


def test_official_visit_counts_as_work_and_is_not_an_early_exit() -> None:
    typed = [(at(9, 30), "IN"), (at(11, 0), "OUT"), (at(16, 0), "IN"), (at(17, 30), "OUT")]
    visit = OfficialVisit(departed_at=at(11, 0), returned_at=at(16, 0))
    without = net_worked_minutes(typed, DAY)
    with_visit = net_worked_minutes(typed, DAY, [visit])
    assert with_visit - without == 5 * 60
    assert leaves_early(at(16, 0), DAY, [OfficialVisit(at(16, 0), at(17, 30))]) is False


def test_evening_shift_uses_its_own_start_and_the_shared_grace_rule() -> None:
    start = datetime(2026, 11, 25, 14, 0).time()
    on_time = classify_arrival(at(14, 0), DAY, 0, shift_start=start, grace_minutes=15, grace_days=3)
    assert on_time.attendance_status == "Present"
    assert on_time.uses_grace is False
    grace = classify_arrival(at(14, 10), DAY, 0, shift_start=start, grace_minutes=15, grace_days=3)
    assert grace.attendance_status == "Present"
    assert grace.payroll_status == "Present"
    assert grace.uses_grace is True
    deducted = classify_arrival(at(14, 20), DAY, 0, shift_start=start, grace_minutes=15, grace_days=3)
    assert deducted.attendance_status == "Late"
    assert deducted.payroll_status == "Half day"


def test_night_shift_crosses_midnight_without_the_day_shift_lunch() -> None:
    start = datetime(2026, 11, 25, 22, 0).time()
    end = datetime(2026, 11, 26, 6, 0).time()
    assert expected_net_minutes(start, end) == 8 * 60
    typed = [
        (at(22, 0), "IN"),
        (at(6, 0, date(2026, 11, 26)), "OUT"),
    ]
    assert net_worked_minutes(typed, DAY, shift_start=start, shift_end=end) == 8 * 60
    assert leaves_early(at(6, 0, date(2026, 11, 26)), DAY, shift_start=start, shift_end=end) is False
    assert leaves_early(at(5, 0, date(2026, 11, 26)), DAY, shift_start=start, shift_end=end) is True
    assert classify_arrival(at(22, 10), DAY, 1, shift_start=start).uses_grace is True


def test_overnight_out_punch_stays_on_the_shift_that_started_the_previous_evening() -> None:
    night_in = at(22, 0)
    night_out = at(6, 0, date(2026, 11, 26))
    morning_in = at(9, 30, date(2026, 11, 26))
    punches = [night_in, night_out, morning_in]
    night = punches_for_shift_day(punches, DAY, time(22, 0), time(6, 0))
    assert night == [night_in, night_out]
    day_shift = punches_for_shift_day(punches, date(2026, 11, 26), time(9, 30), time(17, 30))
    assert night_out not in day_shift
    assert morning_in in day_shift


def test_early_exit_grace_is_measured_from_the_shift_end() -> None:
    assert leaves_early(at(17, 20), DAY, shift_end=time(17, 30), early_grace_minutes=15) is False
    assert leaves_early(at(17, 0), DAY, shift_end=time(17, 30), early_grace_minutes=15) is True


def test_padmalochan_13_nov_break_is_not_deducted_twice() -> None:
    """IN 09:00 OUT 12:00 IN 14:30 OUT 17:50. The 2h 30m gap is the break."""
    day = date(2026, 11, 13)
    typed = [
        (datetime(2026, 11, 13, 9, 0), "IN"),
        (datetime(2026, 11, 13, 12, 0), "OUT"),
        (datetime(2026, 11, 13, 14, 30), "IN"),
        (datetime(2026, 11, 13, 17, 50), "OUT"),
    ]
    account = account_for_day(typed, day)
    assert account.elapsed_minutes == 8 * 60 + 50
    assert account.break_minutes == 2 * 60 + 30
    assert account.net_minutes == 6 * 60 + 20
    assert account.required_minutes == 7 * 60 + 30
    assert account.shortfall_minutes == 1 * 60 + 10
    assert account.excess_minutes == 0
    assert net_worked_minutes(typed, day) == account.net_minutes


def test_configured_break_is_deducted_once_when_still_punched_in() -> None:
    typed = [(at(9, 30), "IN"), (at(17, 30), "OUT")]
    account = account_for_day(typed, DAY)
    assert account.elapsed_minutes == 8 * 60
    assert account.break_minutes == 30
    assert account.net_minutes == 7 * 60 + 30
    assert account.shortfall_minutes == 0


def test_evening_shift_does_not_use_the_general_shift_requirement() -> None:
    typed = [
        (at(14, 0), "IN"),
        (at(18, 0), "OUT"),
        (at(18, 30), "IN"),
        (at(22, 0), "OUT"),
    ]
    account = account_for_day(typed, DAY, shift_start=time(14, 0), shift_end=time(22, 0))
    assert account.net_minutes == 7 * 60 + 30
    assert account.break_minutes == 30
    assert account.required_minutes == 8 * 60
    assert account.shortfall_minutes == 30


def test_overnight_shift_hours_follow_that_shift() -> None:
    start = time(22, 0)
    end = time(6, 0)
    typed = [(at(22, 0), "IN"), (at(6, 0, date(2026, 11, 26)), "OUT")]
    account = account_for_day(typed, DAY, shift_start=start, shift_end=end)
    assert account.elapsed_minutes == 8 * 60
    assert account.break_minutes == 0
    assert account.net_minutes == 8 * 60
    assert account.required_minutes == 8 * 60
    assert account.excess_minutes == 0


def test_completed_day_bands_follow_required_net_and_half_the_shift() -> None:
    """8h shift, 30-minute lunch: required net 7h 30m, half cutoff 4h."""
    required = expected_net_minutes()
    half = shift_gross_minutes() // 2
    assert required == 7 * 60 + 30
    assert half == 4 * 60
    assert classify_completed_day(4 * 60, required_minutes=required, half_cutoff_minutes=half) == "Absent"
    assert classify_completed_day(4 * 60 + 1, required_minutes=required, half_cutoff_minutes=half) == "Half Day"
    assert classify_completed_day(required - 1, required_minutes=required, half_cutoff_minutes=half) == "Half Day"
    assert classify_completed_day(required, required_minutes=required, half_cutoff_minutes=half) == "Present"


def test_open_in_stops_at_shift_end_and_does_not_carry_to_the_next_date() -> None:
    """04 Dec IN 12:10, General 09:30–17:30, no OUT. 05 Dec has no punch of its own."""
    day = date(2026, 12, 4)
    nxt = date(2026, 12, 5)
    start, end = time(9, 30), time(17, 30)
    punches = [(datetime(2026, 12, 4, 12, 10), "IN")]

    during = resolve_current_punch(punches, day, start, end, datetime(2026, 12, 4, 15, 0))
    assert during[0] == "IN"
    assert during[2] == punches[0][0]

    after = resolve_current_punch(punches, day, start, end, datetime(2026, 12, 5, 10, 0))
    assert after == ("MISSING_OUT", None, None)

    account = account_for_day(punches, day, shift_start=start, shift_end=end, now=datetime(2026, 12, 5, 10, 0))
    # 12:10 → 17:30 is 5h 20m, then the 30-minute lunch, and not through the next morning.
    assert account.net_minutes == 4 * 60 + 50

    assert punches_for_shift_day(punches, nxt, start, end) == []
    assert resolve_current_punch([], nxt, start, end, datetime(2026, 12, 5, 12, 0))[0] is None
    assert resolve_current_punch([], nxt, start, end, datetime(2026, 12, 5, 18, 0))[0] is None


def test_out_without_in_is_missing_in_only_after_the_shift_ends() -> None:
    day = date(2026, 12, 4)
    punches = [(datetime(2026, 12, 4, 17, 0), "OUT")]
    assert resolve_current_punch(punches, day, time(9, 30), time(17, 30), datetime(2026, 12, 4, 17, 10))[0] is None
    assert (
        resolve_current_punch(punches, day, time(9, 30), time(17, 30), datetime(2026, 12, 4, 17, 30))[0]
        == "MISSING_IN"
    )


def test_closed_in_and_out_is_completed() -> None:
    day = date(2026, 12, 4)
    punches = [
        (datetime(2026, 12, 4, 9, 30), "IN"),
        (datetime(2026, 12, 4, 17, 30), "OUT"),
    ]
    code, since, live = resolve_current_punch(
        punches, day, time(9, 30), time(17, 30), datetime(2026, 12, 4, 18, 0)
    )
    assert code == "OUT"
    assert since == punches[1][0]
    assert live is None


def test_overnight_open_in_uses_the_next_morning_shift_end() -> None:
    day = date(2026, 12, 4)
    punches = [(datetime(2026, 12, 4, 22, 10), "IN")]
    assert resolve_current_punch(punches, day, time(22, 0), time(6, 0), datetime(2026, 12, 5, 3, 0))[0] == "IN"
    assert resolve_current_punch(punches, day, time(22, 0), time(6, 0), datetime(2026, 12, 5, 7, 0))[0] == "MISSING_OUT"
    account = account_for_day(
        punches,
        day,
        shift_start=time(22, 0),
        shift_end=time(6, 0),
        now=datetime(2026, 12, 5, 7, 0),
    )
    assert account.net_minutes == 7 * 60 + 50


def test_rejected_and_pending_punches_are_not_attendance() -> None:
    assert punch_counts_for_attendance("Present") is True
    assert punch_counts_for_attendance("Rejected") is False
    assert punch_counts_for_attendance("Pending") is False
    assert punch_counts_for_attendance(None) is False
