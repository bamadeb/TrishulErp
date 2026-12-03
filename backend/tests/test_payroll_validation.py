"""Payroll pre-processing rules. These do not create a payroll run."""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from trishul_api.common.errors import ApiError
from trishul_api.modules.hr.payroll.bank_service import assert_bank_transfer_allowed
from trishul_api.modules.hr.payroll.cycle import payroll_cycle
from trishul_api.modules.hr.payroll.run_service import _settlement_money, _validation_issue, _workflow_stage


def _person(**kwargs: object) -> SimpleNamespace:
    values = {"status": "Active", "joining": None, "exited": None}
    values.update(kwargs)
    return SimpleNamespace(**values)


def test_approved_structure_bank_and_locked_attendance_are_required() -> None:
    month = date(2026, 12, 1)
    person = _person()
    assert _validation_issue(person, month, has_structure=True, bank_ready=True, attendance_finalized=True) is None
    assert _validation_issue(person, month, has_structure=False, bank_ready=True, attendance_finalized=True) == "salary"
    assert _validation_issue(person, month, has_structure=True, bank_ready=False, attendance_finalized=True) == "bank"
    assert _validation_issue(person, month, has_structure=True, bank_ready=True, attendance_finalized=False) == "attendance"
    assert _validation_issue(_person(status="Inactive"), month, has_structure=True, bank_ready=True, attendance_finalized=True) == "other"


def test_outside_payroll_settlements_stay_separate() -> None:
    payroll = _settlement_money("Paid amount: ₹1,250.00 | Payment mode: Payroll | Payment reference: B1")
    outside = _settlement_money("Paid amount: ₹500.00 | Payment mode: Cash | Payment reference: C1")
    assert payroll == ("Payroll", Decimal("1250.00"))
    assert outside == ("Cash", Decimal("500.00"))
    assert _settlement_money("Payment mode: Payroll") is None


def test_payroll_cycles_run_from_the_26th_to_the_25th() -> None:
    assert payroll_cycle(date(2026, 11, 1)) == (date(2026, 10, 26), date(2026, 11, 25))
    assert payroll_cycle(date(2026, 12, 1)) == (date(2026, 11, 26), date(2026, 12, 25))
    assert payroll_cycle(date(2027, 1, 1)) == (date(2026, 12, 26), date(2027, 1, 25))
    november, december = payroll_cycle(date(2026, 11, 1)), payroll_cycle(date(2026, 12, 1))
    assert november[1] < december[0]


def test_processed_payroll_waits_for_approval() -> None:
    assert _workflow_stage(attendance_processed=False, attendance_finalized=False, run_status="Draft") == 1
    assert _workflow_stage(attendance_processed=True, attendance_finalized=False, run_status="Draft") == 2
    assert _workflow_stage(attendance_processed=True, attendance_finalized=True, run_status="Draft") == 3
    assert _workflow_stage(attendance_processed=True, attendance_finalized=True, run_status="Processed") == 4
    assert _workflow_stage(attendance_processed=False, attendance_finalized=False, run_status="Processed") == 4
    assert _workflow_stage(attendance_processed=True, attendance_finalized=True, run_status="Approved") == 5
    assert _workflow_stage(attendance_processed=True, attendance_finalized=True, run_status="Paid") == 6


def test_validation_does_not_authorize_a_bank_transfer() -> None:
    with pytest.raises(ApiError, match="TEST DATA"):
        assert_bank_transfer_allowed("TEST DATA. Approved using dummy test data – not a real bank verification.")
