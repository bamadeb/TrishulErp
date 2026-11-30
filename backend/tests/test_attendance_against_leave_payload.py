"""Attendance Against Leave packs leave_request_id into regularization.reason."""

from trishul_api.modules.hr.attendance.payload import decode_reason, encode_reason, requested_status_for


def test_against_leave_encodes_leave_request_id() -> None:
    packed = encode_reason(
        request_type="Attendance Against Leave",
        requested_in="09:30 AM",
        requested_out=None,
        reason="Came to office due to urgent work.",
        leave_request_id=77,
    )
    request_type, punch_in, punch_out, reason, rejection, leave_id = decode_reason(packed)
    assert request_type == "Attendance Against Leave"
    assert punch_in == "09:30 AM"
    assert punch_out is None
    assert reason == "Came to office due to urgent work."
    assert rejection is None
    assert leave_id == 77
    assert requested_status_for("Attendance Against Leave") == "Present"


def test_legacy_reason_without_leave_id_still_decodes() -> None:
    packed = "[Missed Punch|09:00 AM|06:00 PM]Forgot to punch out"
    request_type, punch_in, punch_out, reason, rejection, leave_id = decode_reason(packed)
    assert request_type == "Missed Punch"
    assert punch_in == "09:00 AM"
    assert punch_out == "06:00 PM"
    assert reason == "Forgot to punch out"
    assert rejection is None
    assert leave_id is None
