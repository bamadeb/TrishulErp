"""Bank payment rules. These do not write a payroll run or send a transfer."""

from datetime import date
from decimal import Decimal

import pytest

from trishul_api.common.errors import ApiError
from trishul_api.modules.hr.payroll.payslip_doc import _address, amount_in_words, payslip_pdf
from trishul_api.modules.hr.payroll.payslip_schemas import PayslipAmountLine, PayslipCompany, PayslipDocument
from trishul_api.modules.hr.payroll.workflow_ops import payroll_workflow_stage
from trishul_api.modules.hr.payroll.payment_ops import progress_milestones
from trishul_api.modules.hr.payroll.payment_ops import (
    bank_file_csv,
    completion_counts,
    excel_csv_bytes,
    exclusion_reason,
    mask_account,
    parse_confirmation,
    payment_workflow_stage,
    release_gate,
)


def test_only_approved_verified_employees_are_eligible() -> None:
    assert exclusion_reason(
        run_status="Approved",
        approval_status="Approved",
        bank_status="Approved",
        bank_remarks=None,
        account="123456789012",
        ifsc="SBIN0000123",
        has_success=False,
    ) is None
    assert "not approved" in exclusion_reason(
        run_status="Processed",
        approval_status="Ready",
        bank_status="Approved",
        bank_remarks=None,
        account="123456789012",
        ifsc="SBIN0000123",
        has_success=False,
    )
    assert "on hold" in (exclusion_reason(
        run_status="Approved",
        approval_status="On Hold",
        bank_status="Approved",
        bank_remarks=None,
        account="123456789012",
        ifsc="SBIN0000123",
        has_success=False,
    ) or "")
    assert "TEST DATA" in (exclusion_reason(
        run_status="Approved",
        approval_status="Approved",
        bank_status="Approved",
        bank_remarks="TEST DATA. Approved using dummy test data – not a real bank verification.",
        account="123456789012",
        ifsc="SBIN0000123",
        has_success=False,
    ) or "")
    assert "already recorded" in (exclusion_reason(
        run_status="Approved",
        approval_status="Approved",
        bank_status="Approved",
        bank_remarks=None,
        account="123456789012",
        ifsc="SBIN0000123",
        has_success=True,
    ) or "")


def test_bank_file_uses_the_supplied_amount_and_confirmation_is_separate() -> None:
    text = bank_file_csv([("EMP0001", "Aswani Kumar Sahu", "123456789012", "SBIN0000123", Decimal("5720.00"))])
    assert "5720.00" in text
    assert "XXXX" not in text
    with pytest.raises(ApiError, match="not a bank confirmation"):
        parse_confirmation(text)
    rows = parse_confirmation("Employee Code,Status,Reference,Payment Date\nEMP0001,Success,UTR1,2026-12-03\n")
    assert rows[0]["reference"] == "UTR1"


def test_dev_simulation_marks_the_file_and_production_still_excludes_test_data() -> None:
    assert exclusion_reason(
        run_status="Approved",
        approval_status="Approved",
        bank_status="Approved",
        bank_remarks="TEST DATA. Approved using dummy test data – not a real bank verification.",
        account="123456789012",
        ifsc="TEST0000003",
        has_success=False,
        environment="dev",
    ) is None
    text = bank_file_csv([("EMP0001", "Aswani Kumar Sahu", "123456789012", "TEST0000003", Decimal("5720.00"))], simulation=True)
    assert text.lstrip("\ufeff").startswith("TEST – NOT FOR BANK TRANSFER")
    assert excel_csv_bytes(text).startswith("\ufeff".encode())
    assert "DEV SIMULATION" in text
    with pytest.raises(ApiError, match="not a bank confirmation"):
        parse_confirmation(text)
    rows = parse_confirmation("Employee Code,Status,Reference\nEMP0001,Returned,RET1\nEMP0002,Failed,FAIL1\n")
    assert [row["status"] for row in rows] == ["Returned", "Failed"]
    simulated = parse_confirmation(
        "batch_id,employee_code,amount,status,bank_reference,remarks\n"
        "PB-2026-1,EMP0001,5720,SUCCESS,SIMBANK-1,DEV SIMULATION - NOT A REAL BANK TRANSFER\n"
    )
    assert simulated[0]["code"] == "EMP0001"
    assert simulated[0]["status"] == "SUCCESS"
    assert simulated[0]["reference"] == "SIMBANK-1"
    assert "NOT A REAL BANK TRANSFER" in simulated[0]["reason"]


def test_account_mask_keeps_the_last_four_digits() -> None:
    assert mask_account("123456789012") == "XXXXXXXX9012"
    assert mask_account(None) is None


def test_completed_batch_marks_every_reached_stage_completed() -> None:
    from datetime import datetime

    file_at = datetime(2026, 12, 4, 6, 36, 11)
    released_at = datetime(2026, 12, 4, 6, 36, 25)
    confirmed_at = datetime(2026, 12, 4, 7, 35, 6)
    reconciled_at = datetime(2026, 12, 4, 7, 35, 41)
    steps = progress_milestones(
        batch_status="Completed",
        file_at=file_at,
        released_at=released_at,
        confirmed_at=confirmed_at,
        reconciled_at=reconciled_at,
    )
    assert [state for _label, state, _at in steps] == ["done", "done", "done", "done", "done"]
    assert steps[1][2] == released_at
    open_steps = progress_milestones(batch_status="Prepared", file_at=file_at, released_at=None, confirmed_at=None, reconciled_at=None)
    assert [state for _label, state, _at in open_steps] == ["done", "current", "pending", "pending", "pending"]


def test_shared_workflow_keeps_bank_payment_current_until_reconciliation() -> None:
    assert payroll_workflow_stage(attendance_processed=True, attendance_finalized=True, run_status="Approved", payable=3, confirmed=0) == 5
    assert payroll_workflow_stage(attendance_processed=True, attendance_finalized=True, run_status="Approved", payable=3, confirmed=3) == 5
    assert payroll_workflow_stage(attendance_processed=True, attendance_finalized=True, run_status="Paid", payable=3, confirmed=3) == 6
    assert payroll_workflow_stage(attendance_processed=True, attendance_finalized=True, run_status="Paid", payable=3, confirmed=3, payslips_required=3, payslips_generated=2) == 6
    assert payroll_workflow_stage(attendance_processed=True, attendance_finalized=True, run_status="Paid", payable=3, confirmed=3, payslips_required=3, payslips_generated=3) == 7
    assert payroll_workflow_stage(attendance_processed=True, attendance_finalized=True, run_status="Paid", payable=3, confirmed=3, payslips_required=3, payslips_generated=3, register_marked=True) == 8
    assert payroll_workflow_stage(attendance_processed=True, attendance_finalized=True, run_status="Locked", payable=3, confirmed=3) == 9


def test_bank_step_completes_only_after_every_payable_employee_succeeds() -> None:
    eligible = completion_counts([("Eligible", None), ("Eligible", None), ("Eligible", None)])
    assert eligible == (3, 0)
    assert payment_workflow_stage("Approved", *eligible) == 5
    prepared = completion_counts([("Prepared", None), ("Prepared", None), ("Prepared", None)])
    assert payment_workflow_stage("Approved", *prepared) == 5
    partial = completion_counts([("Success", "already recorded"), ("Processing", None), ("Failed", None)])
    assert partial == (3, 1)
    assert payment_workflow_stage("Approved", *partial) == 5
    done = completion_counts([("Success", "already recorded"), ("Success", "already recorded"), ("Excluded", "on hold")])
    assert done == (2, 2)
    assert payment_workflow_stage("Paid", *done) == 6
    assert payment_workflow_stage("Approved", *done) == 5


def test_release_accepts_only_a_prepared_batch_with_employees() -> None:
    release_gate("Prepared", 3)
    with pytest.raises(ApiError, match="Generate the bank file first"):
        release_gate("Draft", 3)
    with pytest.raises(ApiError, match="Generate the bank file first"):
        release_gate(None, 0)
    with pytest.raises(ApiError, match="No eligible employee"):
        release_gate("Prepared", 0)


def test_payslip_uses_the_employee_company_and_leaves_a_missing_logo_blank() -> None:
    company = PayslipCompany(
        company_id=9,
        name="Northwind Mills Pvt Ltd",
        address="Plot 12, Industrial Estate",
        city="Cuttack",
        state="Odisha",
        pin_code="753001",
        country=None,
        gstin="21AAAAA0000A1Z5",
        pan="ABCDE1234F",
        logo_url=None,
    )
    address = _address(company)
    assert "Plot 12, Industrial Estate" in address
    assert "Cuttack" in address
    assert "Odisha" in address
    assert "753001" in address
    assert "GSTIN: 21AAAAA0000A1Z5" in address
    assert amount_in_words(Decimal("5720")) == "Rupees Five Thousand Seven Hundred Twenty Only"
    assert amount_in_words(Decimal("299.50")) == "Rupees Two Hundred Ninety Nine and Paise Fifty Only"
    document = PayslipDocument(
        employee_id=90,
        employee_code="EMP9001",
        employee_name="Sample Employee",
        joining_date=date(2024, 3, 30),
        designation="Engineer",
        department="Service",
        location="Head Office",
        bank_name="Example Bank",
        account_masked="XXXXXXXX9012",
        pan="AAAAA0000A",
        pf_number=None,
        pf_uan="100000000000",
        paid_days=Decimal("30"),
        lop_days=Decimal("0"),
        period_month=date(2026, 11, 1),
        period_start=date(2026, 10, 26),
        period_end=date(2026, 11, 25),
        earnings=[PayslipAmountLine(code="BASIC", name="Basic", master=Decimal("4000"), amount=Decimal("4000"))],
        deductions=[PayslipAmountLine(code="PF", name="PF", master=Decimal("480"), amount=Decimal("480"))],
        total_earnings=Decimal("4000"),
        total_deductions=Decimal("480"),
        net_pay=Decimal("3520"),
        net_pay_words=amount_in_words(Decimal("3520")),
        company=company,
        generated=False,
        generated_at=None,
    )
    pdf = payslip_pdf(document)
    assert pdf.startswith(b"%PDF")
    assert b"Northwind Mills Pvt Ltd" in pdf
    assert b"Kashi Group" not in pdf
    assert b"Trishul Tread" not in pdf
