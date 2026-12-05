"""Bank payment preparation. No bank transfer is sent from this module.

A payslip amount is copied onto the payment line. Confirmation is the only step
that can mark a payment Success and, when every payable slip is confirmed, the run Paid.
"""

from __future__ import annotations

import csv
import io
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import ApiError, NotFound
from trishul_api.config import get_settings
from trishul_api.db.models import (
    AuditLog,
    Department,
    Employee,
    EmployeeProfile,
    PayrollPayment,
    PayrollPaymentBatch,
    PayrollRun,
    Payslip,
    PayslipLine,
    SalaryComponent,
    StatusHistory,
)
from trishul_api.modules.hr.payroll.bank_service import assert_bank_transfer_allowed, is_test_bank
from trishul_api.modules.hr.payroll.cycle import payroll_cycle
from trishul_api.modules.hr.payroll.payment_schemas import (
    PaymentActionResult,
    PaymentBatchView,
    PaymentConfirmResult,
    PaymentDetail,
    PaymentHistoryItem,
    PaymentLine,
    PaymentMilestone,
    PaymentPage,
    PaymentPrepareIn,
    PaymentQuery,
    PaymentRow,
    PaymentSummary,
)

OPEN = {"Draft", "Prepared", "Pending", "Processing"}
FILE_HEADER = ["Employee Code", "Employee Name", "Account Number", "IFSC", "Amount", "Narration"]


_EXECUTING_BATCHES = ("Processing", "Confirming", "Completed")
_EXECUTED_PAYMENTS = ("Processing", "Success", "Failed", "Returned")
UNLOCK_AFTER_PAYMENT = "Attendance cannot be unlocked after bank payment has been released."


def payment_execution_started(session: Session, period: date) -> bool:
    """True once payment leaves preparation. A generated file that is not released does not count."""
    month = period.replace(day=1)
    run = session.scalar(
        select(PayrollRun).where(PayrollRun.period_month == month, PayrollRun.is_active == True).order_by(PayrollRun.id)  # noqa: E712
    )
    if run is None:
        return False
    if str(run.status) in {"Paid", "Locked"}:
        return True
    released = session.scalar(
        select(PayrollPaymentBatch.id).where(
            PayrollPaymentBatch.payroll_run_id == run.id,
            PayrollPaymentBatch.is_active == True,  # noqa: E712
            PayrollPaymentBatch.status.in_(_EXECUTING_BATCHES),
        )
    )
    if released is not None:
        return True
    sent = session.scalar(
        select(PayrollPayment.id).where(
            PayrollPayment.payroll_run_id == run.id,
            PayrollPayment.is_active == True,  # noqa: E712
            PayrollPayment.status.in_(_EXECUTED_PAYMENTS),
        )
    )
    return sent is not None


def release_gate(batch_status: str | None, prepared_count: int) -> None:
    """Release accepts one Prepared batch that still has employees to pay."""
    if batch_status != "Prepared":
        raise ApiError("No prepared payment can be released. Generate the bank file first.")
    if prepared_count <= 0:
        raise ApiError("No eligible employee can be released.")


def mask_account(account: str | None) -> str | None:
    if not account:
        return None
    return f"{'X' * 8}{account[-4:]}"


def exclusion_reason(
    *,
    run_status: str,
    approval_status: str | None,
    bank_status: str | None,
    bank_remarks: str | None,
    account: str | None,
    ifsc: str | None,
    has_success: bool,
    employee_status: str | None = "Active",
    environment: str = "prod",
) -> str | None:
    """Why this payslip cannot be paid. A missing bank file is not a reason. None means eligible."""
    if employee_status and employee_status != "Active":
        return f"Employee status is {employee_status}."
    if has_success:
        return "A successful payment is already recorded for this employee and payroll period."
    if run_status in {"Paid", "Locked"}:
        return "This payroll is already closed."
    if run_status != "Approved":
        return "Payroll is not approved."
    if approval_status == "On Hold":
        return "This employee payroll is on hold."
    if approval_status == "Rejected":
        return "This employee payroll was rejected."
    if approval_status == "Returned":
        return "This employee payroll was returned for correction."
    if approval_status != "Approved":
        return "This employee payroll is not approved."
    if not account or not ifsc:
        return "Bank account number or IFSC is missing."
    if bank_status != "Approved":
        return f"Bank details are {bank_status or 'not verified'}."
    if synthetic_bank(bank_remarks, ifsc) and environment != "dev":
        return "Bank details are TEST DATA and cannot be included in a payment file."
    return None


def synthetic_bank(remarks: str | None, ifsc: str | None) -> bool:
    """True for seeded test accounts. These are payable only in the development simulation."""
    return is_test_bank(remarks) or (ifsc or "").upper().startswith("TEST")


def _require_payable_account(remarks: str | None, ifsc: str | None) -> None:
    """Block synthetic accounts outside development. Development never sends a bank transfer."""
    if synthetic_bank(remarks, ifsc):
        if get_settings().environment != "dev":
            raise ApiError("TEST DATA bank details cannot be used for a bank transfer or a payment file.")
        return
    assert_bank_transfer_allowed(remarks)


def excel_csv_bytes(text: str) -> bytes:
    """UTF-8 with a BOM so Excel keeps the heading dash instead of showing â€“."""
    body = text if text.startswith("\ufeff") else f"\ufeff{text}"
    return body.encode("utf-8")


def bank_file_csv(rows: list[tuple[str, str, str, str, Decimal]], *, simulation: bool = False) -> str:
    """NEFT file body. A development simulation file is marked so it cannot be sent to a bank."""
    buffer = io.StringIO()
    buffer.write("\ufeff")
    if simulation:
        buffer.write("TEST – NOT FOR BANK TRANSFER\n")
    writer = csv.writer(buffer)
    writer.writerow(FILE_HEADER)
    narration = "DEV SIMULATION" if simulation else "Salary"
    for code, name, account, ifsc, amount in rows:
        writer.writerow([code, name, account, ifsc, f"{amount:.2f}", narration])
    return buffer.getvalue()


_CONFIRMATION_COLUMNS = {
    "employeecode": "code",
    "empcode": "code",
    "employeeid": "code",
    "empid": "code",
    "status": "status",
    "reference": "reference",
    "bankreference": "reference",
    "bankref": "reference",
    "transactionreference": "reference",
    "utr": "reference",
    "remarks": "reason",
    "reason": "reason",
    "paymentdate": "paymentDate",
}


def _column_key(name: str) -> str:
    return "".join(ch for ch in name.strip().lower() if ch.isalnum())


def parse_confirmation(text: str) -> list[dict[str, str]]:
    """Read a bank confirmation. A generated payment file is not a confirmation."""
    sample = text.lstrip("\ufeff").strip()
    if not sample:
        raise ApiError("The confirmation file is empty.")
    first = sample.splitlines()[0]
    if first.startswith("Employee Code,Employee Name,Account Number") or first.startswith("TEST"):
        raise ApiError("This is a generated bank file, not a bank confirmation. Upload the bank response with a status and a transaction reference.")
    reader = csv.DictReader(io.StringIO(sample))
    fields: dict[str, str] = {}
    for name in reader.fieldnames or []:
        role = _CONFIRMATION_COLUMNS.get(_column_key(name))
        if role and role not in fields:
            fields[role] = name
    if not {"code", "status", "reference"}.issubset(fields):
        raise ApiError("A bank confirmation needs Employee Code, Status and Reference columns. Employee Code can be employee_code, and Reference can be bank_reference.")
    rows: list[dict[str, str]] = []
    for raw in reader:
        code = (raw.get(fields["code"]) or "").strip()
        status = (raw.get(fields["status"]) or "").strip()
        reference = (raw.get(fields["reference"]) or "").strip()
        if not code:
            continue
        reason_key = fields.get("reason")
        date_key = fields.get("paymentDate")
        rows.append(
            {
                "code": code,
                "status": status,
                "reference": reference,
                "reason": (raw.get(reason_key) or "").strip() if reason_key else "",
                "paymentDate": (raw.get(date_key) or "").strip() if date_key else "",
            }
        )
    if not rows:
        raise ApiError("The confirmation file has no employee rows.")
    return rows


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _name(employee: Employee) -> str:
    return f"{employee.first_name} {employee.last_name or ''}".strip()


def completion_counts(rows: list[tuple[str, str | None]]) -> tuple[int, int]:
    """Payable employees, then how many of them are confirmed Success.

    Eligible, prepared and processing rows stay payable. They do not count as complete.
    """
    payable = confirmed = 0
    for status, exclusion in rows:
        if status == "Success":
            payable += 1
            confirmed += 1
            continue
        if exclusion or status == "Excluded":
            continue
        if status in {"Eligible", "Ready for Payment", "Draft", "Prepared", "Pending", "Processing", "Failed", "Returned"}:
            payable += 1
    return payable, confirmed


def _counts(rows: list[PaymentRow]) -> tuple[int, int]:
    return completion_counts([(row.status, row.exclusion) for row in rows])


def payment_workflow_stage(run_status: str, payable: int, confirmed: int) -> int:
    """Step 6 is current only after the run is paid and every payable employee succeeded."""
    if run_status in {"Paid", "Locked"} and payable > 0 and confirmed == payable:
        return 6
    if run_status in {"Approved", "Paid", "Locked"}:
        return 5
    if run_status == "Processed":
        return 4
    return 3


class PayrollPaymentService:
    def __init__(self, session: Session) -> None:
        self._session = session

    def page(self, month: date, query: PaymentQuery) -> PaymentPage:
        from trishul_api.modules.hr.payroll.workflow_ops import load_workflow

        period = month.replace(day=1)
        start, end = payroll_cycle(period)
        workflow = load_workflow(self._session, period)
        run = self._run(period)
        if run is None:
            return PaymentPage(
                run_id=None,
                period_month=period,
                period_start=start,
                period_end=end,
                run_status="Not Processed",
                workflow_stage=workflow.current_step,
                can_pay=False,
                latest_batch_key=None,
                latest_file_name=None,
                summary=PaymentSummary(total_employees=0, eligible=0, excluded=0, total_payable=Decimal("0")),
                departments=[],
                total=0,
                page=1,
                page_size=query.normalized_page_size(),
                items=[],
            )
        rows = self._rows(run)
        summary = _summary(rows)
        batch = self._latest_batch(int(run.id))
        prepared = self._prepared_batch(int(run.id))
        batches = [self._batch_view(run, item) for item in self._batches(int(run.id))]
        visible = _filter(rows, query)
        visible.sort(key=lambda row: _sort_key(row, query.sort), reverse=query.direction == "desc")
        size = query.normalized_page_size()
        start_at = (query.page - 1) * size
        departments = sorted({row.department for row in rows if row.department})
        return PaymentPage(
            run_id=int(run.id),
            period_month=period,
            period_start=start,
            period_end=end,
            run_status=str(run.status),
            workflow_stage=workflow.current_step,
            can_pay=str(run.status) == "Approved",
            simulation=self._simulation(run),
            latest_batch_key=batch.batch_key if batch and batch.file_text else None,
            latest_file_name=batch.file_name if batch else None,
            prepared_batch_key=prepared.batch_key if prepared else None,
            prepared_count=self._prepared_count(int(prepared.id)) if prepared else 0,
            batches=batches,
            summary=summary,
            departments=departments,
            total=len(visible),
            page=query.page,
            page_size=size,
            items=visible[start_at : start_at + size],
        )

    def detail(self, month: date, employee_id: int) -> PaymentDetail:
        run = self._require_run(month)
        row = next((item for item in self._rows(run) if item.employee_id == employee_id), None)
        if row is None:
            raise NotFound("This employee is not in the selected payroll run.")
        profile = self._session.scalar(select(EmployeeProfile).where(EmployeeProfile.employee_id == employee_id))
        slip = self._session.get(Payslip, row.payslip_id)
        lines = self._session.execute(
            select(SalaryComponent.code, SalaryComponent.name, PayslipLine.amount)
            .join(SalaryComponent, SalaryComponent.id == PayslipLine.salary_component_id)
            .where(PayslipLine.payslip_id == row.payslip_id, PayslipLine.is_active == True)  # noqa: E712
        ).all()
        history = self._session.scalars(
            select(PayrollPayment)
            .where(PayrollPayment.payslip_id == row.payslip_id, PayrollPayment.is_active == True)  # noqa: E712
            .order_by(PayrollPayment.id.desc())
        ).all()
        return PaymentDetail(
            row=row,
            account_holder=profile.bank_account_holder if profile else None,
            bank_name=profile.bank_name if profile else None,
            bank_status=profile.bank_status if profile else None,
            gross=slip.gross if slip else Decimal("0"),
            deductions=slip.total_deductions if slip else Decimal("0"),
            lines=[PaymentLine(code=code, name=name, amount=amount) for code, name, amount in lines],
            history=[
                PaymentHistoryItem(
                    changed_at=item.updated_at or item.created_at,
                    status=item.status,
                    method=item.method,
                    reference=item.reference,
                    amount=item.amount,
                    reason=item.reason,
                )
                for item in history
            ],
        )

    def save_draft(self, actor: CurrentUser, month: date, body: PaymentPrepareIn) -> PaymentActionResult:
        return self._prepare(actor, month, body, target="Draft")

    def generate_file(self, actor: CurrentUser, month: date, body: PaymentPrepareIn) -> PaymentActionResult:
        if body.method != "Bank File":
            raise ApiError("A bank file is generated only for the Bank File payment method.")
        return self._prepare(actor, month, body, target="Prepared", write_file=True)

    def download(self, month: date, batch_key: str) -> tuple[str, str]:
        run = self._require_run(month)
        batch = self._session.scalar(
            select(PayrollPaymentBatch).where(
                PayrollPaymentBatch.payroll_run_id == run.id,
                PayrollPaymentBatch.batch_key == batch_key,
                PayrollPaymentBatch.is_active == True,  # noqa: E712
            )
        )
        if batch is None or not batch.file_text:
            raise NotFound("No generated bank file is stored for this payroll month.")
        return batch.file_name or "bank-payment.csv", batch.file_text

    def release(self, actor: CurrentUser, month: date, body: PaymentPrepareIn) -> PaymentActionResult:
        """Move one Prepared batch to Processing. This does not call a bank and does not mark anyone paid."""
        run = self._lock_approved(month)
        batch = self._batch_by_key(int(run.id), body.batch_key) if body.batch_key else None
        prepared = self._prepared_payments(int(batch.id)) if batch is not None and batch.status == "Prepared" else []
        release_gate(batch.status if batch else None, len(prepared))
        assert batch is not None
        now = _now()
        changed = skipped = 0
        total = Decimal("0")
        for payment in prepared:
            if self._has_success(int(payment.payslip_id)):
                skipped += 1
                continue
            profile = self._session.scalar(select(EmployeeProfile).where(EmployeeProfile.employee_id == payment.employee_id))
            _require_payable_account(profile.bank_remarks if profile else None, profile.ifsc if profile else None)
            payment.status = "Processing"
            payment.updated_at = now
            payment.updated_by_user_id = actor.id
            self._session.add(
                StatusHistory(
                    entity_type="hr.payroll_payment",
                    entity_id=int(payment.id),
                    from_status="Prepared",
                    to_status="Processing",
                    changed_by_user_id=actor.id,
                    changed_at=now,
                    remarks="Payment released",
                )
            )
            changed += 1
            total += payment.amount
        if changed == 0:
            raise ApiError("No eligible employee can be released.")
        batch.status = "Processing"
        self._audit(actor, int(run.id), "release", {"changed": changed, "amount": str(total), "batch": batch.batch_key})
        self._session.commit()
        return PaymentActionResult(
            run_id=int(run.id),
            run_status=str(run.status),
            batch_key=batch.batch_key,
            changed=changed,
            skipped=skipped,
            total_amount=total,
            message=f"{changed} payments are processing. No bank transfer was sent, and the payroll is not marked Paid.",
        )

    def confirm(self, actor: CurrentUser, month: date, text: str) -> PaymentConfirmResult:
        run = self._lock_approved(month)
        batch = self._latest_batch(int(run.id))
        if batch is None or batch.status not in {"Processing", "Confirming"}:
            raise ApiError("Release the prepared batch before uploading a bank confirmation.")
        parsed = parse_confirmation(text)
        by_code = {employee.employee_code: (slip, employee, profile) for slip, employee, profile, _department in self._slip_rows(run)}
        now = _now()
        success = failed = returned = skipped = 0
        for item in parsed:
            found = by_code.get(item["code"])
            if found is None:
                skipped += 1
                continue
            slip, _employee, profile = found
            if self._has_success(int(slip.id)):
                skipped += 1
                continue
            status = item["status"].strip().title()
            if status not in {"Success", "Failed", "Returned"}:
                raise ApiError(f"{item['code']} needs a Success, Failed or Returned status. Uploading a file does not confirm payment.")
            if status == "Success" and not item["reference"]:
                raise ApiError(f"{item['code']} needs a transaction reference before it can be marked successful.")
            if status == "Success":
                _require_payable_account(profile.bank_remarks if profile else None, profile.ifsc if profile else None)
            payment = self._open_payment(int(slip.id))
            if payment is None:
                payment = self._new_payment(run, slip, actor, "Manual", "NPCI / NEFT", "Processing", None)
            payment.status = status
            payment.reference = item["reference"][:40] or None
            payment.reason = item["reason"][:500] or None
            payment.payment_date = _parse_date(item["paymentDate"]) if status == "Success" else None
            payment.updated_at = now
            payment.updated_by_user_id = actor.id
            if status == "Success":
                slip.payment_reference = payment.reference
                slip.updated_at = now
                slip.updated_by_user_id = actor.id
                success += 1
            elif status == "Returned":
                returned += 1
            else:
                failed += 1
            self._session.add(
                StatusHistory(
                    entity_type="hr.payroll_payment",
                    entity_id=int(payment.id or 0),
                    from_status="Processing",
                    to_status=status,
                    changed_by_user_id=actor.id,
                    changed_at=now,
                    remarks=(payment.reference or payment.reason or "")[:500] or None,
                )
            )
        if success == 0 and failed == 0 and returned == 0:
            raise ApiError("No payment row was confirmed.")
        self._session.flush()
        self._mark_awaiting_reconciliation(int(run.id))
        payable, confirmed = self._payable_progress(run)
        stage = payment_workflow_stage(str(run.status), payable, confirmed)
        self._audit(actor, int(run.id), "confirm", {"success": success, "failed": failed, "returned": returned, "status": str(run.status), "stage": stage})
        self._session.commit()
        outcome = f"{success} successful, {failed} failed, {returned} returned."
        return PaymentConfirmResult(
            run_id=int(run.id),
            run_status=str(run.status),
            workflow_stage=stage,
            success=success,
            failed=failed,
            returned=returned,
            skipped=skipped,
            message=f"{outcome} Bank confirmation is stored. Reconcile after every payable employee is Success. No bank transfer was sent.",
        )

    def reconcile(self, actor: CurrentUser, month: date) -> PaymentActionResult:
        """Mark the run paid only when every payable employee has a successful confirmation."""
        run = self._lock_approved(month)
        now = _now()
        payable, confirmed = self._payable_progress(run)
        if payable <= 0 or confirmed != payable:
            raise ApiError("Bank payment stays open until every payable employee is Success. Failed and returned payments still need resolution.")
        run.status = "Paid"  # type: ignore[assignment]
        run.updated_at = now
        run.updated_by_user_id = actor.id
        self._reconcile_batches(int(run.id))
        stage = payment_workflow_stage(str(run.status), payable, confirmed)
        self._audit(actor, int(run.id), "reconcile", {"payable": payable, "confirmed": confirmed, "stage": stage})
        self._session.commit()
        return PaymentActionResult(
            run_id=int(run.id),
            run_status=str(run.status),
            changed=confirmed,
            skipped=0,
            total_amount=sum((slip.net_pay for slip, *_rest in self._slip_rows(run)), Decimal("0")),
            workflow_stage=stage,
            message="Bank payment is completed. No bank transfer was sent. Payslip generation is now available.",
        )

    def retry(self, actor: CurrentUser, month: date, employee_id: int) -> PaymentActionResult:
        run = self._lock_approved(month)
        slip = self._session.scalar(
            select(Payslip).where(Payslip.payroll_run_id == run.id, Payslip.employee_id == employee_id, Payslip.is_active == True)  # noqa: E712
        )
        if slip is None:
            raise NotFound("This employee is not in the selected payroll run.")
        if self._has_success(int(slip.id)):
            raise ApiError("A successful payment already exists, so this payment cannot be retried.")
        payment = self._session.scalar(
            select(PayrollPayment)
            .where(PayrollPayment.payslip_id == slip.id, PayrollPayment.status.in_(("Failed", "Returned")), PayrollPayment.is_active == True)  # noqa: E712
            .order_by(PayrollPayment.id.desc())
        )
        if payment is None:
            raise ApiError("Only a failed or returned payment can be retried.")
        payment.status = "Pending"
        payment.updated_at = _now()
        payment.updated_by_user_id = actor.id
        self._audit(actor, int(run.id), "retry", {"employeeId": employee_id, "paymentId": int(payment.id)})
        self._session.commit()
        return PaymentActionResult(
            run_id=int(run.id),
            run_status=str(run.status),
            changed=1,
            skipped=0,
            total_amount=payment.amount,
            message="The failed payment is pending again. It is not marked successful.",
        )

    def _prepare(self, actor: CurrentUser, month: date, body: PaymentPrepareIn, target: str, write_file: bool = False) -> PaymentActionResult:
        run = self._lock_approved(month)
        chosen = self._chosen(run, body)
        included: list[tuple[Payslip, Employee, EmployeeProfile, str]] = []
        skipped = 0
        for slip, employee, profile, _department in chosen:
            reason = exclusion_reason(
                run_status=str(run.status),
                approval_status=slip.approval_status,
                bank_status=profile.bank_status if profile else None,
                bank_remarks=profile.bank_remarks if profile else None,
                account=profile.bank_account_no if profile else None,
                ifsc=profile.ifsc if profile else None,
                has_success=self._has_success(int(slip.id)),
                employee_status=str(employee.status) if employee.status else None,
                environment=get_settings().environment,
            )
            if reason or profile is None:
                skipped += 1
                continue
            included.append((slip, employee, profile, profile.bank_account_no or ""))
        if not included:
            raise ApiError("No eligible employee can be included. Approval, bank verification and duplicate payment checks still apply.")
        now = _now()
        batch = self._editable_batch(int(run.id))
        file_text = None
        file_name = None
        total = sum((slip.net_pay for slip, *_rest in included), Decimal("0"))
        if write_file:
            file_rows = [
                (employee.employee_code, _name(employee), account, profile.ifsc or "", slip.net_pay)
                for slip, employee, profile, account in included
            ]
            simulation = any(synthetic_bank(profile.bank_remarks, profile.ifsc) for _slip, _employee, profile, _account in included)
            if simulation and get_settings().environment != "dev":
                raise ApiError("TEST DATA bank details cannot be used for a bank transfer or a payment file.")
            for _slip, _employee, profile, _account in included:
                _require_payable_account(profile.bank_remarks, profile.ifsc)
            file_text = bank_file_csv(file_rows, simulation=simulation)
            file_name = f"payroll-{run.period_month:%Y-%m}-neft{'-TEST' if simulation else ''}.csv"
        if batch is None:
            batch = PayrollPaymentBatch(
                payroll_run_id=int(run.id),
                batch_key=uuid.uuid4().hex,
                method=body.method,
                file_type=body.file_type,
                status="Prepared" if write_file else "Draft",
                file_name=file_name,
                file_text=file_text,
                employee_count=len(included),
                total_amount=total,
                created_at=now,
                created_by_user_id=actor.id,
                is_active=True,
            )
            self._session.add(batch)
            self._session.flush()
        else:
            batch.method = body.method
            batch.file_type = body.file_type
            batch.status = "Prepared" if write_file else "Draft"
            batch.file_name = file_name
            batch.file_text = file_text
            batch.employee_count = len(included)
            batch.total_amount = total
        kept = {int(slip.id) for slip, *_rest in included}
        for existing in self._session.scalars(
            select(PayrollPayment).where(
                PayrollPayment.batch_id == batch.id,
                PayrollPayment.is_active == True,  # noqa: E712
                PayrollPayment.status.in_(("Draft", "Prepared")),
            )
        ):
            if int(existing.payslip_id) not in kept:
                existing.is_active = False
                existing.updated_at = now
                existing.updated_by_user_id = actor.id
        for slip, _employee, _profile, _account in included:
            payment = self._open_payment(int(slip.id))
            if payment is None:
                payment = self._new_payment(run, slip, actor, body.method, body.file_type, target, int(batch.id))
            payment.status = target
            payment.method = body.method
            payment.file_type = body.file_type
            payment.amount = slip.net_pay
            payment.batch_id = int(batch.id)
            payment.updated_at = now
            payment.updated_by_user_id = actor.id
        self._audit(
            actor,
            int(run.id),
            "file" if write_file else "draft",
            {"employees": len(included), "amount": str(total), "batch": batch.batch_key if batch else None},
        )
        self._session.commit()
        return PaymentActionResult(
            run_id=int(run.id),
            run_status=str(run.status),
            batch_key=batch.batch_key if batch else None,
            file_name=file_name,
            changed=len(included),
            skipped=skipped,
            total_amount=total,
            message=(
                f"Bank file prepared for {len(included)} employees. Downloading it does not pay anyone."
                if write_file
                else f"Draft saved for {len(included)} employees. No payment was released."
            ),
        )

    def _rows(self, run: PayrollRun) -> list[PaymentRow]:
        payments = self._session.scalars(
            select(PayrollPayment).where(PayrollPayment.payroll_run_id == run.id, PayrollPayment.is_active == True)  # noqa: E712
        ).all()
        latest_by_slip: dict[int, PayrollPayment] = {}
        success_slips: set[int] = set()
        for payment in payments:
            success_slips.add(int(payment.payslip_id)) if payment.status == "Success" else None
            current = latest_by_slip.get(int(payment.payslip_id))
            if current is None or int(payment.id) > int(current.id):
                latest_by_slip[int(payment.payslip_id)] = payment
        result: list[PaymentRow] = []
        for slip, employee, profile, department in self._slip_rows(run):
            latest = latest_by_slip.get(int(slip.id))
            success = int(slip.id) in success_slips
            reason = exclusion_reason(
                run_status=str(run.status),
                approval_status=slip.approval_status,
                bank_status=profile.bank_status if profile else None,
                bank_remarks=profile.bank_remarks if profile else None,
                account=profile.bank_account_no if profile else None,
                ifsc=profile.ifsc if profile else None,
                has_success=success,
                employee_status=str(employee.status) if employee.status else None,
                environment=get_settings().environment,
            )
            status = latest.status if latest is not None else ("Excluded" if reason else "Eligible")
            if success:
                status = "Success"
            label = {
                "Eligible": "Eligible",
                "Ready for Payment": "Eligible",
                "Draft": "Draft",
                "Prepared": "Prepared",
                "Pending": "Pending",
                "Processing": "Processing",
                "Success": "Success",
                "Failed": "Failed",
                "Returned": "Returned",
                "Excluded": "Excluded",
            }.get(status, status)
            result.append(
                PaymentRow(
                    payslip_id=int(slip.id),
                    employee_id=int(employee.id),
                    employee_code=employee.employee_code,
                    full_name=_name(employee),
                    department=department,
                    account_masked=mask_account(profile.bank_account_no if profile else None),
                    ifsc=profile.ifsc if profile else None,
                    net_pay=slip.net_pay,
                    status=status,
                    status_label=label,
                    eligible=reason is None and status in {"Eligible", "Ready for Payment", "Draft", "Failed"},
                    exclusion=reason,
                    reference=latest.reference if latest else None,
                    payment_id=int(latest.id) if latest else None,
                )
            )
        return result

    def _slip_rows(self, run: PayrollRun) -> list[tuple[Payslip, Employee, EmployeeProfile | None, str | None]]:
        found = self._session.execute(
            select(Payslip, Employee, EmployeeProfile, Department.name)
            .join(Employee, Employee.id == Payslip.employee_id)
            .outerjoin(EmployeeProfile, EmployeeProfile.employee_id == Employee.id)
            .outerjoin(Department, Department.id == Employee.department_id)
            .where(Payslip.payroll_run_id == run.id, Payslip.is_active == True)  # noqa: E712
        ).all()
        return [(slip, employee, profile, department) for slip, employee, profile, department in found]

    def _chosen(self, run: PayrollRun, body: PaymentPrepareIn) -> list[tuple[Payslip, Employee, EmployeeProfile | None, str | None]]:
        rows = self._slip_rows(run)
        if body.all_eligible or not body.employee_ids:
            return rows
        wanted = set(body.employee_ids)
        return [row for row in rows if int(row[1].id) in wanted]

    def _run(self, period: date) -> PayrollRun | None:
        return self._session.scalar(
            select(PayrollRun).where(PayrollRun.period_month == period, PayrollRun.is_active == True).order_by(PayrollRun.id)  # noqa: E712
        )

    def _require_run(self, month: date) -> PayrollRun:
        run = self._run(month.replace(day=1))
        if run is None:
            raise NotFound("No payroll run exists for this month.")
        return run

    def _lock_approved(self, month: date) -> PayrollRun:
        run = self._session.scalar(
            select(PayrollRun)
            .where(PayrollRun.period_month == month.replace(day=1), PayrollRun.is_active == True)  # noqa: E712
            .order_by(PayrollRun.id)
            .with_for_update()
        )
        if run is None:
            raise NotFound("No payroll run exists for this month.")
        if run.status != "Approved":
            raise ApiError("Bank payment is available after the payroll run is approved. A draft or processed run cannot be paid.")
        return run

    def _open_payment(self, payslip_id: int) -> PayrollPayment | None:
        return self._session.scalar(
            select(PayrollPayment)
            .where(
                PayrollPayment.payslip_id == payslip_id,
                PayrollPayment.status.in_(tuple(OPEN)),
                PayrollPayment.is_active == True,  # noqa: E712
            )
            .order_by(PayrollPayment.id.desc())
        )

    def _has_success(self, payslip_id: int) -> bool:
        found = self._session.scalar(
            select(PayrollPayment.id).where(
                PayrollPayment.payslip_id == payslip_id,
                PayrollPayment.status == "Success",
                PayrollPayment.is_active == True,  # noqa: E712
            )
        )
        return found is not None

    def _latest(self, payslip_id: int) -> PayrollPayment | None:
        return self._session.scalar(
            select(PayrollPayment)
            .where(PayrollPayment.payslip_id == payslip_id, PayrollPayment.is_active == True)  # noqa: E712
            .order_by(PayrollPayment.id.desc())
        )

    def _latest_batch(self, run_id: int) -> PayrollPaymentBatch | None:
        return self._session.scalar(
            select(PayrollPaymentBatch)
            .where(PayrollPaymentBatch.payroll_run_id == run_id, PayrollPaymentBatch.is_active == True)  # noqa: E712
            .order_by(PayrollPaymentBatch.id.desc())
        )

    def _editable_batch(self, run_id: int) -> PayrollPaymentBatch | None:
        return self._session.scalar(
            select(PayrollPaymentBatch)
            .where(
                PayrollPaymentBatch.payroll_run_id == run_id,
                PayrollPaymentBatch.status.in_(("Draft", "Prepared")),
                PayrollPaymentBatch.is_active == True,  # noqa: E712
            )
            .order_by(PayrollPaymentBatch.id.desc())
        )

    def _prepared_batch(self, run_id: int) -> PayrollPaymentBatch | None:
        return self._session.scalar(
            select(PayrollPaymentBatch)
            .where(
                PayrollPaymentBatch.payroll_run_id == run_id,
                PayrollPaymentBatch.status == "Prepared",
                PayrollPaymentBatch.is_active == True,  # noqa: E712
            )
            .order_by(PayrollPaymentBatch.id.desc())
        )

    def _batch_by_key(self, run_id: int, batch_key: str) -> PayrollPaymentBatch | None:
        return self._session.scalar(
            select(PayrollPaymentBatch).where(
                PayrollPaymentBatch.payroll_run_id == run_id,
                PayrollPaymentBatch.batch_key == batch_key,
                PayrollPaymentBatch.is_active == True,  # noqa: E712
            )
        )

    def _prepared_payments(self, batch_id: int) -> list[PayrollPayment]:
        return list(
            self._session.scalars(
                select(PayrollPayment).where(
                    PayrollPayment.batch_id == batch_id,
                    PayrollPayment.status == "Prepared",
                    PayrollPayment.is_active == True,  # noqa: E712
                )
            )
        )

    def _prepared_count(self, batch_id: int) -> int:
        return len(self._prepared_payments(batch_id))

    def _new_payment(
        self,
        run: PayrollRun,
        slip: Payslip,
        actor: CurrentUser,
        method: str,
        file_type: str,
        status: str,
        batch_id: int | None,
    ) -> PayrollPayment:
        payment = PayrollPayment(
            batch_id=batch_id,
            payroll_run_id=int(run.id),
            payslip_id=int(slip.id),
            employee_id=int(slip.employee_id),
            amount=slip.net_pay,
            method=method,
            file_type=file_type,
            status=status,
            created_at=_now(),
            created_by_user_id=actor.id,
            is_active=True,
        )
        self._session.add(payment)
        self._session.flush()
        return payment

    def _batches(self, run_id: int) -> list[PayrollPaymentBatch]:
        return list(
            self._session.scalars(
                select(PayrollPaymentBatch)
                .where(PayrollPaymentBatch.payroll_run_id == run_id, PayrollPaymentBatch.is_active == True)  # noqa: E712
                .order_by(PayrollPaymentBatch.id.desc())
            )
        )

    def _mark_awaiting_reconciliation(self, run_id: int) -> None:
        for batch in self._batches(run_id):
            if batch.status not in {"Processing", "Prepared"}:
                continue
            payments = list(
                self._session.scalars(
                    select(PayrollPayment).where(PayrollPayment.batch_id == batch.id, PayrollPayment.is_active == True)  # noqa: E712
                )
            )
            if any(payment.status in {"Success", "Failed", "Returned"} for payment in payments):
                batch.status = "Confirming"

    def _batch_view(self, run: PayrollRun, batch: PayrollPaymentBatch) -> PaymentBatchView:
        payments = list(
            self._session.scalars(
                select(PayrollPayment).where(PayrollPayment.batch_id == batch.id, PayrollPayment.is_active == True)  # noqa: E712
            )
        )
        payment_ids = [int(payment.id) for payment in payments]
        history = (
            list(
                self._session.scalars(
                    select(StatusHistory).where(
                        StatusHistory.entity_type == "hr.payroll_payment",
                        StatusHistory.entity_id.in_(payment_ids),
                    )
                )
            )
            if payment_ids
            else []
        )
        audits = list(
            self._session.scalars(
                select(AuditLog).where(
                    AuditLog.entity_type == "hr.payroll_run",
                    AuditLog.entity_id == int(run.id),
                    AuditLog.new_values.like('%"payment":%'),
                )
            )
        )
        file_times = [item.changed_at for item in audits if '"payment": "file"' in (item.new_values or "") and batch.batch_key in (item.new_values or "")]
        release_times = [item.changed_at for item in audits if '"payment": "release"' in (item.new_values or "") and batch.batch_key in (item.new_values or "")]
        release_times.extend(item.changed_at for item in history if item.to_status == "Processing")
        confirm_times = [item.changed_at for item in history if item.to_status in {"Success", "Failed", "Returned"}]
        confirm_times.extend(payment.updated_at for payment in payments if payment.updated_at and payment.status in {"Success", "Failed", "Returned"})
        reconcile_times = [item.changed_at for item in audits if '"payment": "reconcile"' in (item.new_values or "")]
        file_at = max(file_times) if file_times else (batch.created_at if batch.file_text else None)
        released_at = min(release_times) if release_times else None
        confirmed_at = min(confirm_times) if confirm_times else None
        reconciled_at = min(reconcile_times) if reconcile_times and batch.status == "Completed" else None
        if reconciled_at is None and batch.status == "Completed" and str(run.status) in {"Paid", "Locked"} and run.updated_at is not None:
            reconciled_at = run.updated_at
        milestones = [
            PaymentMilestone(label=label, state=state, at=moment)  # type: ignore[arg-type]
            for label, state, moment in progress_milestones(
                batch_status=batch.status,
                file_at=file_at,
                released_at=released_at,
                confirmed_at=confirmed_at,
                reconciled_at=reconciled_at,
            )
        ]
        labels_by_status = {
            "Draft": "Draft",
            "Prepared": "Prepared",
            "Processing": "Processing",
            "Confirming": "Awaiting reconciliation",
            "Completed": "Completed",
        }
        return PaymentBatchView(
            batch_key=batch.batch_key,
            display_id=f"PB-{run.period_month:%Y-%m}-{int(batch.id):04d}",
            file_name=batch.file_name,
            method=batch.method,
            file_type=batch.file_type,
            status=batch.status,
            status_label=labels_by_status.get(batch.status, batch.status),
            employee_count=batch.employee_count,
            total_amount=batch.total_amount,
            created_at=batch.created_at,
            released_at=released_at,
            substage=next((index for index, item in enumerate(milestones, start=1) if item.state == "current"), 5),
            milestones=milestones,
        )

    def _payable_progress(self, run: PayrollRun) -> tuple[int, int]:
        return _counts(self._rows(run))

    def _reconcile_batches(self, run_id: int) -> None:
        """A batch is completed only when every payment in that batch is Success."""
        batches = self._session.scalars(
            select(PayrollPaymentBatch).where(
                PayrollPaymentBatch.payroll_run_id == run_id,
                PayrollPaymentBatch.status.in_(("Prepared", "Processing", "Confirming")),
                PayrollPaymentBatch.is_active == True,  # noqa: E712
            )
        )
        for batch in batches:
            payments = list(
                self._session.scalars(
                    select(PayrollPayment).where(
                        PayrollPayment.batch_id == batch.id,
                        PayrollPayment.is_active == True,  # noqa: E712
                    )
                )
            )
            if payments and all(payment.status == "Success" for payment in payments):
                batch.status = "Completed"

    def _simulation(self, run: PayrollRun) -> bool:
        if get_settings().environment != "dev":
            return False
        return any(
            profile is not None and synthetic_bank(profile.bank_remarks, profile.ifsc)
            for _slip, _employee, profile, _department in self._slip_rows(run)
        )

    def _audit(self, actor: CurrentUser, run_id: int, action: str, payload: dict[str, object]) -> None:
        self._session.add(
            AuditLog(
                entity_type="hr.payroll_run",
                entity_id=run_id,
                action="Update",
                old_values=None,
                new_values=str({"payment": action, **payload, "by": actor.id}).replace("'", '"')[:4000],
                changed_by_user_id=actor.id,
                changed_at=_now(),
                source="API",
                ip_address=None,
            )
        )


def progress_milestones(
    *,
    batch_status: str,
    file_at: datetime | None,
    released_at: datetime | None,
    confirmed_at: datetime | None,
    reconciled_at: datetime | None,
) -> list[tuple[str, str, datetime | None]]:
    """Payment sub-steps from persisted times and the batch status. A completed batch is not left Pending."""
    labels = [
        "Bank File Generated",
        "Payment Released",
        "Awaiting Bank Confirmation",
        "Payment Reconciled",
        "Completed",
    ]
    done = [
        file_at is not None or batch_status in {"Prepared", "Processing", "Confirming", "Completed"},
        released_at is not None or batch_status in {"Processing", "Confirming", "Completed"},
        confirmed_at is not None or batch_status in {"Confirming", "Completed"},
        batch_status == "Completed",
        batch_status == "Completed",
    ]
    times = [file_at, released_at, confirmed_at, reconciled_at, reconciled_at]
    if all(done):
        states = ["done"] * len(labels)
    else:
        current = done.index(False)
        states = ["done" if index < current else "current" if index == current else "pending" for index in range(len(labels))]
    return [(label, state, times[index] if state == "done" else None) for index, (label, state) in enumerate(zip(labels, states, strict=True))]


def _summary(rows: list[PaymentRow]) -> PaymentSummary:
    payable_rows = [row for row in rows if row.status != "Excluded"]
    return PaymentSummary(
        total_employees=len(rows),
        eligible=len([row for row in rows if row.status in {"Eligible", "Ready for Payment", "Pending", "Processing", "Draft", "Prepared"} or row.eligible]),
        excluded=sum(1 for row in rows if row.status == "Excluded"),
        total_payable=sum((row.net_pay for row in payable_rows), Decimal("0")),
        paid_amount=sum((row.net_pay for row in rows if row.status == "Success"), Decimal("0")),
        processing_amount=sum((row.net_pay for row in rows if row.status in {"Processing", "Prepared", "Pending"}), Decimal("0")),
        failed_amount=sum((row.net_pay for row in rows if row.status in {"Failed", "Returned"}), Decimal("0")),
    )


def _filter(rows: list[PaymentRow], query: PaymentQuery) -> list[PaymentRow]:
    visible = rows
    if query.tab == "history":
        visible = [row for row in rows if row.status in {"Draft", "Prepared", "Pending", "Processing", "Success", "Failed", "Returned"}]
    elif query.tab == "failed":
        visible = [row for row in rows if row.status in {"Failed", "Returned"}]
    elif query.tab == "reconciliation":
        visible = [row for row in rows if row.status in {"Processing", "Success", "Failed", "Returned"}]
    if query.department:
        visible = [row for row in visible if row.department == query.department]
    if query.status:
        visible = [row for row in visible if row.status == query.status]
    term = query.search.strip().lower()
    if term:
        visible = [row for row in visible if term in row.employee_code.lower() or term in row.full_name.lower()]
    return visible


def _sort_key(row: PaymentRow, sort: str) -> tuple[object, int]:
    if sort == "fullName":
        return (row.full_name.lower(), row.payslip_id)
    if sort == "netPay":
        return (row.net_pay, row.payslip_id)
    if sort == "status":
        return (row.status, row.payslip_id)
    return (row.employee_code, row.payslip_id)


def _parse_date(value: str) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        raise ApiError("Payment Date must use YYYY-MM-DD.") from None


