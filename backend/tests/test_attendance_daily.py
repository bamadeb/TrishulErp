"""Unit tests for Daily Attendance status calculation helpers."""

from datetime import date, datetime, time

from trishul_api.modules.hr.attendance.repository import (
    EmployeeDaySource,
    LeaveCover,
    PunchSource,
    ShiftAssignment,
    off_weekdays,
)
from trishul_api.modules.hr.attendance.service import AttendanceService, outside_employment


def _employee() -> EmployeeDaySource:
    return EmployeeDaySource(
        id=1,
        employee_code="EMP0001",
        first_name="Aswani",
        last_name="Sahu",
        employee_type="Permanent",
        department_name="Service",
        branch_id=1,
        branch_name="Bhadrak",
        branch_state_id=None,
        reporting_manager_name="Lead",
    )


def _shift() -> ShiftAssignment:
    return ShiftAssignment(
        shift_id=None,
        shift_name="General",
        start_time=time(9, 0),
        end_time=time(18, 0),
        grace_minutes=10,
        weekly_off_days="SUN",
    )


def test_off_weekdays_default_sunday():
    assert off_weekdays(None) == {6}
    assert off_weekdays("SAT,SUN") == {5, 6}


def test_present_and_late_from_punches():
    service = AttendanceService.__new__(AttendanceService)
    day = date(2026, 11, 19)
    shift = _shift()
    present = service._from_punches(
        day,
        shift,
        [
            PunchSource(1, datetime(2026, 11, 19, 9, 2), "IN", "Gate"),
            PunchSource(1, datetime(2026, 11, 19, 18, 10), "OUT", "Gate"),
        ],
    )
    # 09:02–18:10 on a 9h shift nets the required 8h 30m after one 30-minute lunch.
    assert present[4] == "Present"
    assert present[2] is False
    assert service._day_variance == (0, 0)

    # 09:25 is late, and 09:25–18:05 nets under the required 8h 30m → Half Day.
    late_for_shift = service._from_punches(
        day,
        shift,
        [
            PunchSource(1, datetime(2026, 11, 19, 9, 25), "IN", "Gate"),
            PunchSource(1, datetime(2026, 11, 19, 18, 5), "OUT", "Gate"),
        ],
    )
    assert late_for_shift[4] == "Half Day"
    assert late_for_shift[2] is True
    assert service._day_variance == (15, 0)

    # 09:05 is inside grace, but 09:05–18:00 is still short of the required net.
    grace = service._from_punches(
        day,
        shift,
        [
            PunchSource(1, datetime(2026, 11, 19, 9, 5), "IN", "Gate"),
            PunchSource(1, datetime(2026, 11, 19, 18, 0), "OUT", "Gate"),
        ],
        grace_used=0,
    )
    assert grace[4] == "Half Day"
    assert service._day_variance == (0, 0)

    short = service._from_punches(
        day,
        shift,
        [
            PunchSource(1, datetime(2026, 11, 19, 9, 50), "IN", "Gate"),
            PunchSource(1, datetime(2026, 11, 19, 17, 30), "OUT", "Gate"),
        ],
        grace_used=0,
    )
    assert short[4] == "Half Day"
    assert short[2] is True
    assert service._day_variance == (40, 30)


def test_net_hour_boundaries_on_the_standard_shift():
    """Exactly 4h, just above 4h, just below 7h 30m, and exactly 7h 30m."""
    service = AttendanceService.__new__(AttendanceService)
    day = date(2026, 11, 19)
    shift = ShiftAssignment(
        shift_id=None,
        shift_name="General",
        start_time=time(9, 30),
        end_time=time(17, 30),
        grace_minutes=15,
        weekly_off_days="SUN",
    )

    def status_for(*punches: tuple[int, int, str]) -> str:
        rows = [
            PunchSource(1, datetime(2026, 11, 19, hour, minute), kind, "Gate")
            for hour, minute, kind in punches
        ]
        return service._from_punches(day, shift, rows)[4]

    # 09:00–13:00 does not overlap the 13:30 lunch, so net is exactly 4h.
    assert status_for((9, 0, "IN"), (13, 0, "OUT")) == "Absent"
    assert status_for((9, 0, "IN"), (13, 1, "OUT")) == "Half Day"
    # 09:30–17:29 overlaps lunch for 30 minutes → net 7h 29m.
    assert status_for((9, 30, "IN"), (17, 29, "OUT")) == "Half Day"
    # 09:30–17:30 overlaps lunch for 30 minutes → net exactly 7h 30m.
    assert status_for((9, 30, "IN"), (17, 30, "OUT")) == "Present"

    # A closed pair plus a later unmatched IN is Missing Punch, not Absent.
    incomplete = service._from_punches(
        day,
        shift,
        [
            PunchSource(1, datetime(2026, 11, 19, 9, 30), "IN", "Gate"),
            PunchSource(1, datetime(2026, 11, 19, 13, 0), "OUT", "Gate"),
            PunchSource(1, datetime(2026, 11, 19, 14, 30), "IN", "Gate"),
        ],
    )
    assert incomplete[4] == "Missing Punch"


def test_missing_punch_and_absent():
    service = AttendanceService.__new__(AttendanceService)
    day = date(2026, 11, 19)
    shift = _shift()
    missing = service._from_punches(
        day,
        shift,
        [PunchSource(1, datetime(2026, 11, 19, 9, 1), "IN", "Gate")],
    )
    assert missing[4] == "Missing Punch"
    assert "Missing OUT punch" in missing[5]
    assert service._day_variance[1] is None
    assert service._day_variance[0] == 0
    assert "In 9:01 AM" in missing[5]
    assert "General" in missing[5]

    absent = service._from_punches(day, shift, [])
    assert absent[4] == "Absent"
    assert "No punches and no approved leave" in absent[5]
    assert service._day_variance == (None, None)
    assert "General" in absent[5]

    missing_in = service._from_punches(
        day,
        shift,
        [PunchSource(1, datetime(2026, 11, 19, 18, 2), "OUT", "Gate")],
    )
    assert missing_in[4] == "Missing Punch"
    assert "Missing IN punch" in missing_in[5]
    assert missing_in[0] is None


def _repo_stub():
    return type(
        "R",
        (),
        {
            "holiday_applies": lambda self, h, b, s: True,
            "official_visits_on": lambda self, day: {},
            "punches_between": lambda self, start, end: [],
            "day_bounds": lambda self, day: (
                datetime.combine(day, time.min),
                datetime.combine(day, time.max),
            ),
        },
    )()


def _ready(service: AttendanceService) -> None:
    """Skip the approved-regularization lookup. These tests have no database."""
    service._approved_span = (date(2000, 1, 1), date(2099, 1, 1))
    service._approved_clocks = {}


def test_weekly_off_without_punches():
    service = AttendanceService.__new__(AttendanceService)
    service._repo = _repo_stub()
    _ready(service)
    sunday = date(2026, 11, 15)  # Sunday
    first_in, last_out, late, hours, status, remarks = service._evaluate(
        day=sunday,
        employee=_employee(),
        shift=_shift(),
        holidays=[],
        leave=None,
        punches=[],
    )
    assert status == "Off Day"
    assert remarks == "Weekly off"
    assert first_in is None and last_out is None and late is False and hours is None


def test_half_day_leave_without_punches_stays_absent():
    service = AttendanceService.__new__(AttendanceService)
    service._repo = _repo_stub()
    _ready(service)
    day = date(2026, 11, 19)  # Thursday, after this shift has ended
    leave = LeaveCover(
        employee_id=1,
        is_half_day=True,
        leave_request_id=9,
        leave_type_code="CL",
        leave_type_name="Casual Leave",
    )
    _first, _last, _late, _hours, status, remarks = service._evaluate(
        day=day,
        employee=_employee(),
        shift=_shift(),
        holidays=[],
        leave=leave,
        punches=[],
    )
    assert status == "Absent"
    assert "Half-day leave (CL - Approved)" in remarks
    assert "No punches" in remarks


def test_half_day_leave_with_full_punches_keeps_attendance_status():
    service = AttendanceService.__new__(AttendanceService)
    service._repo = _repo_stub()
    _ready(service)
    day = date(2026, 11, 19)
    leave = LeaveCover(
        employee_id=1,
        is_half_day=True,
        leave_request_id=9,
        leave_type_code="AL",
        leave_type_name="Annual Leave",
    )
    _first, _last, _late, _hours, status, remarks = service._evaluate(
        day=day,
        employee=_employee(),
        shift=_shift(),
        holidays=[],
        leave=leave,
        punches=[
            PunchSource(1, datetime(2026, 11, 19, 9, 2), "IN", "Gate"),
            PunchSource(1, datetime(2026, 11, 19, 18, 5), "OUT", "Gate"),
        ],
    )
    assert status == "Present"
    assert "Half-day leave (AL - Approved)" in remarks


def test_days_outside_employment_are_not_attendance():
    employee = _employee()
    employed = EmployeeDaySource(
        id=employee.id,
        employee_code=employee.employee_code,
        first_name=employee.first_name,
        last_name=employee.last_name,
        employee_type=employee.employee_type,
        department_name=employee.department_name,
        branch_id=employee.branch_id,
        branch_name=employee.branch_name,
        branch_state_id=employee.branch_state_id,
        reporting_manager_name=employee.reporting_manager_name,
        date_of_joining=date(2026, 11, 10),
        date_of_exit=date(2026, 11, 20),
    )
    assert outside_employment(employed, date(2026, 11, 9)) is True
    assert outside_employment(employed, date(2026, 11, 10)) is False
    assert outside_employment(employed, date(2026, 11, 20)) is False
    assert outside_employment(employed, date(2026, 11, 21)) is True
    assert outside_employment(_employee(), date(2026, 11, 21)) is False


def test_out_without_in_is_missing_punch_and_no_punch_is_absent():
    """21 Nov has neither an IN nor an OUT, so it is Absent, not Missing Punch."""
    service = AttendanceService.__new__(AttendanceService)
    day = date(2026, 11, 21)
    shift = _shift()
    absent = service._from_punches(day, shift, [])
    assert absent[4] == "Absent"
    missing_in = service._from_punches(
        day,
        shift,
        [PunchSource(1, datetime(2026, 11, 21, 17, 30), "OUT", "Gate")],
    )
    assert missing_in[4] == "Missing Punch"
    assert "Missing IN punch" in missing_in[5]


def test_persist_status_policy_alignment():
    """TTPL: late beyond grace → Half day; Missing Punch not silently Absent."""
    from decimal import Decimal

    from trishul_api.modules.hr.attendance.service import _persist_status

    assert _persist_status("Missing Punch", None) is None
    assert _persist_status("In Progress", None) is None
    assert _persist_status("Late", None) == "Half day"
    assert _persist_status("Half Day", None) == "Half day"
    assert _persist_status("Present", None) == "Present"
    assert _persist_status("Absent", None) == "Absent"
    assert (
        _persist_status("Present", None, worked_hours=Decimal("3"), half_day_hours=4.0)
        == "Half day"
    )


def test_open_shift_status_is_present_or_late_while_current_punch_is_in_progress(monkeypatch):
    """Board status = Present/Late from first IN; open IN is Current Punch In Progress (not status)."""
    from trishul_api.modules.hr.attendance import service as attendance_service

    day = date(2026, 11, 26)
    clock = {"now": datetime(2026, 11, 26, 11, 0)}
    monkeypatch.setattr(attendance_service, "ist_now", lambda: clock["now"])
    service = AttendanceService.__new__(AttendanceService)
    shift = ShiftAssignment(
        shift_id=None,
        shift_name="General",
        start_time=time(9, 30),
        end_time=time(17, 30),
        grace_minutes=15,
        weekly_off_days="SUN",
    )

    early = service._from_punches(day, shift, [PunchSource(1, datetime(2026, 11, 26, 9, 20), "IN", "Gate")])
    assert early[4] == "Present"
    assert early[2] is False
    assert service._day_variance == (0, None)
    # 09:20 → 11:00 = 1h 40m from punch-in, not from shift start 09:30.
    assert early[3] == "1h 40m"

    on_time = service._from_punches(day, shift, [PunchSource(1, datetime(2026, 11, 26, 9, 30), "IN", "Gate")])
    assert on_time[4] == "Present"
    assert on_time[2] is False
    assert on_time[3] == "1h 30m"

    # Grace ends at 09:45 inclusive → Present; 09:46 → Late. Still punched in.
    at_grace = service._from_punches(day, shift, [PunchSource(1, datetime(2026, 11, 26, 9, 45), "IN", "Gate")])
    assert at_grace[4] == "Present"
    assert at_grace[2] is False

    past_grace_open = service._from_punches(
        day, shift, [PunchSource(1, datetime(2026, 11, 26, 9, 46), "IN", "Gate")]
    )
    assert past_grace_open[4] == "Late"
    assert past_grace_open[2] is True

    afternoon_late = service._from_punches(
        day, shift, [PunchSource(1, datetime(2026, 11, 26, 12, 53), "IN", "Gate")]
    )
    assert afternoon_late[4] == "Late"
    assert afternoon_late[2] is True

    clock["now"] = datetime(2026, 11, 26, 11, 40)
    punched_early = service._from_punches(
        day, shift, [PunchSource(1, datetime(2026, 11, 26, 9, 26), "IN", "Gate")]
    )
    assert punched_early[4] == "Present"
    assert punched_early[3] == "2h 14m"

    present = service._from_punches(
        day,
        shift,
        [
            PunchSource(1, datetime(2026, 11, 26, 9, 20), "IN", "Gate"),
            PunchSource(1, datetime(2026, 11, 26, 17, 30), "OUT", "Gate"),
        ],
    )
    assert present[4] == "Present"
    assert present[2] is False

    within_grace = service._from_punches(
        day,
        shift,
        [
            PunchSource(1, datetime(2026, 11, 26, 9, 40), "IN", "Gate"),
            PunchSource(1, datetime(2026, 11, 26, 17, 30), "OUT", "Gate"),
        ],
        grace_used=0,
        grace_days=3,
    )
    # 09:40–17:30 nets 7h 20m: above 4h and below the required 7h 30m.
    assert within_grace[4] == "Half Day"
    assert "Grace day 1 of 3" in within_grace[5]

    past_grace = service._from_punches(
        day,
        shift,
        [
            PunchSource(1, datetime(2026, 11, 26, 9, 50), "IN", "Gate"),
            PunchSource(1, datetime(2026, 11, 26, 17, 30), "OUT", "Gate"),
        ],
        grace_used=0,
        grace_days=3,
    )
    # 09:50–17:30 nets 7h 10m, so the completed day is Half Day; arrival stays late.
    assert past_grace[4] == "Half Day"
    assert past_grace[2] is True

    clock["now"] = datetime(2026, 11, 26, 18, 0)
    missing_out = service._from_punches(day, shift, [PunchSource(1, datetime(2026, 11, 26, 9, 20), "IN", "Gate")])
    assert missing_out[4] == "Missing Punch"
    assert "Missing OUT punch" in missing_out[5]
    # 09:20 → 17:30 minus the 30-minute lunch. Not through 18:00, and not dropped to zero.
    assert missing_out[3] == "7h 40m"

    absent = service._from_punches(day, shift, [])
    assert absent[4] == "Absent"


def test_session_board_marks_missing_out_after_the_shift_ends(monkeypatch):
    from trishul_api.modules.hr.attendance import service as attendance_service

    day = date(2026, 12, 4)
    monkeypatch.setattr(attendance_service, "ist_now", lambda: datetime(2026, 12, 5, 9, 0))
    service = AttendanceService.__new__(AttendanceService)
    service._repo = None
    service._approved_span = (day, day)
    service._approved_clocks = {}
    service._visits_by_day = {}
    shift = ShiftAssignment(
        shift_id=None,
        shift_name="General",
        start_time=time(9, 30),
        end_time=time(17, 30),
        grace_minutes=15,
        weekly_off_days="SUN",
    )
    board = service._session_board(
        1,
        day,
        shift,
        [PunchSource(1, datetime(2026, 12, 4, 12, 10), "IN", "Gate")],
    )
    assert board["current_punch"] == "MISSING_OUT"
    assert board["current_punch_since"] is None
    assert board["open_in_at"] is None
    assert board["working_hours"] == "4h 50m"

    nxt = date(2026, 12, 5)
    service._approved_span = (nxt, nxt)
    empty = service._session_board(1, nxt, shift, [])
    assert empty["current_punch"] is None
    assert empty["open_in_at"] is None
    assert empty["working_hours"] is None


def test_muster_status_codes_and_hours_parse():
    from trishul_api.modules.hr.attendance.service import _status_to_muster_code

    assert _status_to_muster_code("Present") == "P"
    assert _status_to_muster_code("In Progress") == "P"
    assert _status_to_muster_code("Late") == "L"
    assert _status_to_muster_code("Half Day") == "HD"
    assert _status_to_muster_code("Missing Punch") == "P"
    assert _status_to_muster_code("Absent") == "A"
    assert _status_to_muster_code("On Leave") == "PL"
    assert _status_to_muster_code("Holiday") == "H"
    assert _status_to_muster_code("Off Day") == "OFF"

    service = AttendanceService.__new__(AttendanceService)
    assert service._parse_hours_minutes("7h 15m") == 7 * 60 + 15
    assert service._parse_hours_minutes(None) == 0


def test_exception_detection_absent_late_missing():
    service = AttendanceService.__new__(AttendanceService)
    service._repo = _repo_stub()
    _ready(service)
    day = date(2026, 11, 19)  # Wednesday
    shift = _shift()

    absent = service._detect_exception(
        day=day,
        employee=_employee(),
        shift=shift,
        holidays=[],
        leave=None,
        punches=[],
    )
    assert absent is not None and absent[0] == "Absent"

    missing = service._detect_exception(
        day=day,
        employee=_employee(),
        shift=shift,
        holidays=[],
        leave=None,
        punches=[PunchSource(1, datetime(2026, 11, 19, 9, 1), "IN", "Gate")],
    )
    assert missing is not None and missing[0] == "Missing Punch"

    late = service._detect_exception(
        day=day,
        employee=_employee(),
        shift=shift,
        holidays=[],
        leave=None,
        punches=[
            PunchSource(1, datetime(2026, 11, 19, 9, 50), "IN", "Gate"),
            PunchSource(1, datetime(2026, 11, 19, 18, 5), "OUT", "Gate"),
        ],
    )
    assert late is not None and late[0] == "Late Arrival"

    early = service._detect_exception(
        day=day,
        employee=_employee(),
        shift=shift,
        holidays=[],
        leave=None,
        punches=[
            PunchSource(1, datetime(2026, 11, 19, 9, 2), "IN", "Gate"),
            PunchSource(1, datetime(2026, 11, 19, 15, 0), "OUT", "Gate"),
        ],
    )
    assert early is not None and early[0] == "Early Exit"
