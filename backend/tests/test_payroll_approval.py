"""Payroll approval decisions stay on the payslip and do not mark a run paid."""

from trishul_api.modules.hr.payroll.approval_ops import _next_status


def test_ready_employees_can_be_approved_without_touching_held_ones() -> None:
    assert _next_status("approve", "Ready") == "Approved"
    assert _next_status("approve", "On Hold") is None
    assert _next_status("approve", "Approved") is None
    assert _next_status("hold", "Ready") == "On Hold"
    assert _next_status("release", "On Hold") == "Ready"
    assert _next_status("return", "Approved") == "Returned"
    assert _next_status("reject", "Paid") is None
