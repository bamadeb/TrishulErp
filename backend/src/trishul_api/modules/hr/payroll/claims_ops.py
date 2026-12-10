"""Expense claims on hr.expense_claim. Approval steps are recorded on core.status_history.

The claim status itself stays inside the existing check constraint:
Draft, Submitted, Pending-as-Submitted, Approved, Rejected, Paid.
A submitted claim with no approval yet is shown as Pending. One that has started
the chain is Processing. Payroll is never updated from here.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import ApiError, Forbidden, NotFound
from trishul_api.common.schemas import Page
from trishul_api.db.models import (
    AppUser,
    ApprovalRule,
    Attachment,
    Department,
    Designation,
    Employee,
    EmployeeProfile,
    ExpenseClaim,
    ExpenseClaimLine,
    LookupType,
    LookupValue,
    Role,
    StatusHistory,
    UserRole,
)
from trishul_api.modules.core.documents import storage
from trishul_api.modules.hr.payroll.claims_schemas import (
    ClaimBulkPayment,
    ClaimCategory,
    ClaimCategoryWrite,
    ClaimDashboard,
    ClaimDecision,
    ClaimDepartment,
    ClaimDetail,
    ClaimHistoryItem,
    ClaimListQuery,
    ClaimPayment,
    ClaimPaymentResult,
    ClaimPolicy,
    ClaimRow,
    ClaimSlice,
    ClaimStage,
    ClaimTrendPoint,
    ClaimWrite,
)
from trishul_api.modules.hr.payroll.cycle import payroll_cycle, payroll_month_for
from trishul_api.modules.hr.payroll.payment_ops import mask_account

ENTITY = "hr.expense_claim"
LOOKUP = "EXPENSE_TYPE"
DOCUMENT = "EXPENSE_CLAIM"
MANAGE = ("hr.salary_component.manage", "core.employee.manage")
VIEW = (*MANAGE, "hr.salary_component.view", "core.employee.view")


@dataclass(frozen=True)
class Step:
    kind: str
    label: str
    role_code: str | None = None
    employee_id: int | None = None


def display_status(status: str, approvals: int, clarification: bool = False) -> str:
    del approvals
    if status == "Submitted" and clarification:
        return "Clarification"
    if status == "Submitted":
        return "Pending"
    return status


def default_steps(manager_id: int | None, employee_id: int) -> list[Step]:
    """Used when the employee has no active reporting manager. HR verifies the claim."""
    del manager_id, employee_id
    return [Step("role", "HR", "HR")]


def encode_route(steps: list[Step]) -> str:
    parts = []
    for step in steps:
        if step.kind == "manager" and step.employee_id:
            parts.append(f"m:{step.employee_id}:{step.label}")
        else:
            parts.append(f"r:{step.role_code or ''}:{step.label}")
    return "route:" + ";".join(parts)


def decode_route(remarks: str) -> list[Step] | None:
    if "route:" not in remarks:
        return None
    payload = remarks.split("route:", 1)[1].split("|", 1)[0]
    steps: list[Step] = []
    for part in payload.split(";"):
        if not part:
            continue
        kind, ident, label = part.split(":", 2)
        if kind == "m":
            steps.append(Step("manager", label, None, int(ident)))
        else:
            steps.append(Step("role", label, ident or None))
    return steps or None


def _month_start(period: date) -> date:
    return payroll_month_for(period).replace(day=1) if period.day != 1 else period.replace(day=1)


class ExpenseClaimService:
    def __init__(self, db: Session) -> None:
        self._db = db

    def dashboard(self, actor: CurrentUser, period: date, audience: str = "mine") -> ClaimDashboard:
        start, end = payroll_cycle(_month_start(period))
        rows = self._in_period(actor, start, end, audience)
        counts = {name: 0 for name in ("Pending", "Processing", "Approved", "Rejected", "Paid")}
        amounts = {name: Decimal("0") for name in counts}
        by_category: dict[str, tuple[int, Decimal]] = {
            item.label: (0, Decimal("0")) for item in self.categories()
        }
        for claim, _line, label, _employee, _department in rows:
            shown = self._shown(claim)
            if shown in (None, "Cancelled") or shown not in counts and shown != "Clarification":
                continue
            bucket = "Pending" if shown == "Clarification" else shown
            if bucket not in counts:
                continue
            shown = bucket
            counts[shown] += 1
            amounts[shown] += claim.total_amount
            count, total = by_category.get(label, (0, Decimal("0")))
            by_category[label] = (count + 1, total + claim.total_amount)
        approved_amount = Decimal("0")
        payment_pending = Decimal("0")
        paid_amount = Decimal("0")
        for claim, *_rest in rows:
            if claim.status in ("Approved", "Paid"):
                approved_amount += claim.approved_amount or Decimal("0")
            if claim.status == "Approved":
                payment_pending += claim.approved_amount or Decimal("0")
            if claim.status == "Paid":
                paid_amount += claim.approved_amount or Decimal("0")
        slices = [
            ClaimSlice(label="Approved", count=counts["Approved"] + counts["Paid"], amount=amounts["Approved"] + amounts["Paid"]),
            ClaimSlice(label="Pending", count=counts["Pending"], amount=amounts["Pending"]),
            ClaimSlice(label="Processing", count=counts["Processing"], amount=amounts["Processing"]),
            ClaimSlice(label="Rejected", count=counts["Rejected"], amount=amounts["Rejected"]),
        ]
        categories = [
            ClaimSlice(label=name, count=count, amount=total)
            for name, (count, total) in sorted(by_category.items(), key=lambda item: (-item[1][1], item[0]))[:5]
        ]
        return ClaimDashboard(
            period_from=start,
            period_to=end,
            total_claims=sum(item.count for item in slices),
            pending_approval=counts["Pending"] + counts["Processing"],
            approved_amount=approved_amount,
            payment_pending=payment_pending,
            paid_amount=paid_amount,
            status_slices=slices,
            trend=self._trend(actor, period, audience),
            categories=categories,
            departments=[
                ClaimDepartment(id=int(row.id), name=row.name)
                for row in self._db.scalars(select(Department).where(Department.is_active == True).order_by(Department.name))  # noqa: E712
            ],
            can_configure=actor.can(*MANAGE),
            can_raise=actor.employee_id is not None,
            **self._progress(rows),
        )

    def policy(self, actor: CurrentUser, period: date) -> ClaimPolicy:
        employee = self._self(actor)
        start, end = payroll_cycle(_month_start(period))
        cap = self._cap()
        claimed = self._claimed(int(employee.id), start, end)
        remaining = None if cap is None else max(Decimal("0"), cap - claimed)
        if cap is None:
            note = "No reimbursement limit is configured. HR can add an EXPENSE_CLAIM approval rule with a maximum value."
        else:
            note = f"The configured per-cycle limit is {cap:.2f}. {remaining:.2f} remains in this payroll cycle."
        return ClaimPolicy(
            period_from=start,
            period_to=end,
            per_claim_limit=cap,
            claimed_in_period=claimed,
            remaining=remaining,
            categories=self.categories(),
            note=note,
        )

    def categories(self) -> list[ClaimCategory]:
        rows = self._db.execute(
            select(LookupValue.id, LookupValue.code, LookupValue.label)
            .join(LookupType, LookupType.id == LookupValue.lookup_type_id)
            .where(LookupType.code == LOOKUP, LookupValue.is_active == True)  # noqa: E712
            .order_by(LookupValue.sort_order, LookupValue.label)
        ).all()
        return [ClaimCategory(id=row.id, code=row.code, label=row.label) for row in rows]

    def add_category(self, actor: CurrentUser, data: ClaimCategoryWrite) -> list[ClaimCategory]:
        self._require_manage(actor)
        lookup = self._db.scalar(select(LookupType).where(LookupType.code == LOOKUP))
        if lookup is None:
            lookup = LookupType(code=LOOKUP, name="Expense type", module="hr", is_editable=True, is_active=True, created_by_user_id=actor.id)
            self._db.add(lookup)
            self._db.flush()
        code = data.code.strip().upper().replace(" ", "_")
        exists = self._db.scalar(
            select(LookupValue.id).where(LookupValue.lookup_type_id == lookup.id, LookupValue.code == code)
        )
        if exists:
            raise ApiError("That expense category already exists.")
        self._db.add(
            LookupValue(
                lookup_type_id=int(lookup.id),
                code=code,
                label=data.label.strip(),
                sort_order=0,
                is_active=True,
                created_by_user_id=actor.id,
            )
        )
        self._db.commit()
        return self.categories()

    def list_claims(self, actor: CurrentUser, query: ClaimListQuery) -> Page[ClaimRow]:
        start, end = payroll_cycle(_month_start(query.period))
        rows = self._filtered(actor, query, start, end)
        total = len(rows)
        start_at = (query.page - 1) * query.page_size
        page = rows[start_at : start_at + query.page_size]
        return Page(items=[self._row(actor, *item) for item in page], total=total, page=query.page, page_size=query.page_size)

    def detail(self, actor: CurrentUser, claim_id: int) -> ClaimDetail:
        claim, line, label, employee, department = self._one(actor, claim_id)
        base = self._row(actor, claim, line, label, employee, department)
        receipt = self._db.get(Attachment, line.receipt_attachment_id) if line.receipt_attachment_id else None
        profile = self._db.scalar(select(EmployeeProfile).where(EmployeeProfile.employee_id == employee.id))
        designation = self._db.get(Designation, employee.designation_id) if employee.designation_id else None
        manager = self._db.get(Employee, employee.reporting_manager_id) if employee.reporting_manager_id else None
        payment = next((item for item in reversed(self._history(int(claim.id))) if item.remarks.startswith("Paid ")), None)
        eligible = self._eligible(int(employee.id), claim.period_from, claim.period_to, claim.total_amount, int(claim.id))
        return ClaimDetail(
            **base.model_dump(),
            description=line.remarks or "",
            eligible_amount=eligible,
            period_from=claim.period_from,
            period_to=claim.period_to,
            designation=designation.name if designation else "—",
            manager=_name(manager) if manager else "—",
            policy_note=self._policy_note(claim.total_amount),
            receipt_name=receipt.file_name if receipt else None,
            receipt_id=int(receipt.id) if receipt else None,
            payment_reference=payment.remarks.removeprefix("Paid ") if payment else None,
            payment_date=payment.at.date() if payment else None,
            bank_name=profile.bank_name if profile and actor.can(*MANAGE) else None,
            bank_account=mask_account(profile.bank_account_no) if profile and actor.can(*MANAGE) else None,
            history=self._history(int(claim.id)),
            current_step=base.pending_with,
        )

    def create(self, actor: CurrentUser, data: ClaimWrite, file_name: str, raw: bytes) -> ClaimDetail:
        employee = self._self(actor)
        start, end = payroll_cycle(_month_start(data.period))
        self._validate_new(employee, data, start, end, None)
        content_type = storage.validate_file(file_name, raw)
        claim = ExpenseClaim(
            claim_no="PENDING",
            employee_id=int(employee.id),
            claim_date=data.expense_date,
            period_from=start,
            period_to=end,
            total_amount=data.amount,
            status="Submitted",
            paid_via=data.paid_via,
            is_active=True,
            created_by_user_id=actor.id,
        )
        self._db.add(claim)
        self._db.flush()
        claim.claim_no = f"RC-{data.expense_date.year}-{int(claim.id):04d}"
        clean = storage.clean_file_name(file_name)
        key = storage.store(ENTITY, int(claim.id), clean, raw)
        attachment = Attachment(
            entity_type=ENTITY,
            entity_id=int(claim.id),
            category="Document",
            file_name=clean,
            content_type=content_type,
            file_size_bytes=len(raw),
            s3_key=key,
            created_by_user_id=actor.id,
            is_active=True,
        )
        self._db.add(attachment)
        self._db.flush()
        self._db.add(
            ExpenseClaimLine(
                expense_claim_id=int(claim.id),
                expense_type_lookup_id=data.expense_type_id,
                expense_date=data.expense_date,
                amount=data.amount,
                receipt_attachment_id=int(attachment.id),
                remarks=data.description,
                is_active=True,
                created_by_user_id=actor.id,
            )
        )
        route = self._plan(employee, data.amount)
        self._log(claim, None, "Submitted", actor, encode_route(route))
        self._db.commit()
        return self.detail(actor, int(claim.id))

    def update(self, actor: CurrentUser, claim_id: int, data: ClaimWrite) -> ClaimDetail:
        claim, line, _label, employee, _department = self._one(actor, claim_id)
        if int(claim.employee_id) != actor.employee_id or self._approval_count(int(claim.id)) or claim.status != "Submitted":
            raise ApiError("This claim can no longer be edited.")
        start, end = payroll_cycle(_month_start(data.period))
        self._validate_new(employee, data, start, end, int(claim.id))
        claim.total_amount = data.amount
        claim.paid_via = data.paid_via
        claim.period_from = start
        claim.period_to = end
        claim.updated_by_user_id = actor.id
        line.expense_type_lookup_id = data.expense_type_id
        line.expense_date = data.expense_date
        line.amount = data.amount
        line.remarks = data.description
        line.updated_by_user_id = actor.id
        self._log(claim, "Submitted", "Submitted", actor, "Edited")
        self._db.commit()
        return self.detail(actor, claim_id)

    def decide(self, actor: CurrentUser, claim_id: int, approved: bool, data: ClaimDecision) -> ClaimDetail:
        claim, _line, _label, employee, _department = self._one(actor, claim_id)
        if claim.status != "Submitted":
            raise ApiError("This claim is not waiting for approval.")
        if actor.employee_id is not None and actor.employee_id == int(employee.id):
            raise ApiError("You cannot approve your own claim.")
        steps = self._steps(claim, employee, claim.total_amount)
        done = self._approvals(int(claim.id))
        if len(done) >= len(steps):
            raise ApiError("This claim has already completed approval.")
        step = steps[len(done)]
        if not self._can_take(actor, employee, step, done):
            raise ApiError("You are not the approver for this step.")
        if not approved and not data.remarks.strip():
            raise ApiError("A rejection needs remarks.")
        previous = claim.status
        if not approved:
            claim.status = "Rejected"
            claim.approved_amount = None
            self._log(claim, previous, "Rejected", actor, data.remarks.strip())
        elif len(done) + 1 >= len(steps):
            claim.status = "Approved"
            claim.approved_amount = self._eligible(
                int(employee.id), claim.period_from, claim.period_to, claim.total_amount, int(claim.id)
            )
            self._log(claim, previous, "Approved", actor, data.remarks.strip() or f"{step.label} approved")
        else:
            self._log(claim, previous, "Submitted", actor, f"step:{len(done)}:{step.label}")
        claim.updated_by_user_id = actor.id
        self._db.commit()
        return self.detail(actor, claim_id)

    def clarify(self, actor: CurrentUser, claim_id: int, data: ClaimDecision) -> ClaimDetail:
        claim, _line, _label, employee, _department = self._one(actor, claim_id)
        if claim.status != "Submitted":
            raise ApiError("This claim is not waiting for approval.")
        steps = self._steps(claim, employee, claim.total_amount)
        done = self._approvals(int(claim.id))
        if len(done) >= len(steps) or not self._can_take(actor, employee, steps[len(done)], done):
            raise ApiError("You are not the approver for this step.")
        if not data.remarks.strip():
            raise ApiError("A clarification request needs remarks.")
        self._log(claim, claim.status, "Submitted", actor, f"clarify:{data.remarks.strip()}")
        claim.updated_by_user_id = actor.id
        self._db.commit()
        return self.detail(actor, claim_id)

    def withdraw(self, actor: CurrentUser, claim_id: int) -> ClaimDetail:
        claim, _line, _label, employee, _department = self._one(actor, claim_id)
        if actor.employee_id != int(employee.id):
            raise Forbidden("You can withdraw only your own claim.")
        if claim.status != "Submitted" or self._approval_count(int(claim.id)):
            raise ApiError("This claim can no longer be withdrawn.")
        claim.status = "Draft"
        claim.updated_by_user_id = actor.id
        self._log(claim, "Submitted", "Draft", actor, "Withdrawn")
        self._db.commit()
        return self.detail(actor, claim_id)

    def receipt(self, actor: CurrentUser, claim_id: int) -> tuple[str, str, bytes]:
        _claim, line, _label, _employee, _department = self._one(actor, claim_id)
        if not line.receipt_attachment_id:
            raise NotFound("This claim has no receipt.")
        attachment = self._db.get(Attachment, line.receipt_attachment_id)
        if attachment is None:
            raise NotFound("This claim has no receipt.")
        raw = storage.read(attachment.s3_key)
        if raw is None:
            raise NotFound("The receipt file is not available.")
        return attachment.file_name, attachment.content_type or "application/octet-stream", raw

    def pay(self, actor: CurrentUser, claim_id: int, data: ClaimPayment) -> ClaimDetail:
        self.pay_many(
            actor,
            ClaimBulkPayment(claim_ids=[claim_id], method=data.method, reference=data.reference, paid_on=data.paid_on),
        )
        return self.detail(actor, claim_id)

    def pay_many(self, actor: CurrentUser, data: ClaimBulkPayment) -> ClaimPaymentResult:
        self._require_manage(actor)
        paid: list[str] = []
        for claim_id in dict.fromkeys(data.claim_ids):
            claim = self._db.get(ExpenseClaim, claim_id)
            if claim is None or not claim.is_active:
                raise ApiError("One of the claims was not found.")
            self._visible(actor, claim.employee_id)
            if claim.status == "Paid":
                raise ApiError(f"{claim.claim_no} is already paid.")
            if claim.status != "Approved":
                raise ApiError(f"{claim.claim_no} is not approved for payment.")
            claim.status = "Paid"
            claim.paid_via = data.method
            claim.payroll_run_id = None
            claim.updated_by_user_id = actor.id
            self._log(claim, "Approved", "Paid", actor, f"Paid {data.method} {data.reference} on {data.paid_on.isoformat()}")
            paid.append(claim.claim_no)
        self._db.commit()
        return ClaimPaymentResult(paid=len(paid), claim_nos=paid)

    def _validate_new(self, employee: Employee, data: ClaimWrite, start: date, end: date, ignore_id: int | None) -> None:
        category = self._db.scalar(
            select(LookupValue)
            .join(LookupType, LookupType.id == LookupValue.lookup_type_id)
            .where(LookupValue.id == data.expense_type_id, LookupType.code == LOOKUP, LookupValue.is_active == True)  # noqa: E712
        )
        if category is None:
            raise ApiError("Choose an expense category from the configured list.")
        if data.expense_date < start or data.expense_date > end or data.expense_date > date.today():
            raise ApiError(f"The expense date must fall in this payroll cycle ({start.isoformat()} to {end.isoformat()}) and not be in the future.")
        duplicate = self._db.scalar(
            select(ExpenseClaim.id)
            .join(ExpenseClaimLine, ExpenseClaimLine.expense_claim_id == ExpenseClaim.id)
            .where(
                ExpenseClaim.employee_id == employee.id,
                ExpenseClaim.is_active == True,  # noqa: E712
                ExpenseClaim.status != "Rejected",
                ExpenseClaimLine.expense_date == data.expense_date,
                ExpenseClaimLine.expense_type_lookup_id == data.expense_type_id,
                ExpenseClaimLine.amount == data.amount,
                ExpenseClaim.id != (ignore_id or 0),
            )
        )
        if duplicate:
            raise ApiError("A claim for the same category, date and amount already exists.")
        cap = self._cap()
        claimed = self._claimed(int(employee.id), start, end, ignore_id)
        if cap is not None and claimed + data.amount > cap:
            raise ApiError(f"This claim exceeds the remaining eligibility of {(cap - claimed):.2f} for the cycle.")

    def _eligible(self, employee_id: int, start: date | None, end: date | None, amount: Decimal, claim_id: int) -> Decimal:
        cap = self._cap()
        if cap is None or start is None or end is None:
            return amount
        claimed = self._claimed(employee_id, start, end, claim_id)
        return min(amount, max(Decimal("0"), cap - claimed))

    def _cap(self) -> Decimal | None:
        values = self._db.scalars(
            select(ApprovalRule.max_value).where(
                ApprovalRule.document_type == DOCUMENT,
                ApprovalRule.is_active == True,  # noqa: E712
                ApprovalRule.max_value.is_not(None),
            )
        ).all()
        if not values:
            return None
        return min(values)

    def _claimed(self, employee_id: int, start: date, end: date, ignore_id: int | None = None) -> Decimal:
        query = select(func.coalesce(func.sum(ExpenseClaim.total_amount), 0)).where(
            ExpenseClaim.employee_id == employee_id,
            ExpenseClaim.is_active == True,  # noqa: E712
            ExpenseClaim.status.in_(("Submitted", "Approved", "Paid")),
            ExpenseClaim.claim_date >= start,
            ExpenseClaim.claim_date <= end,
        )
        if ignore_id:
            query = query.where(ExpenseClaim.id != ignore_id)
        return Decimal(self._db.scalar(query) or 0)

    def _steps(self, claim: ExpenseClaim, employee: Employee, amount: Decimal) -> list[Step]:
        saved = self._saved_route(int(claim.id))
        return saved if saved else self._plan(employee, amount)

    def _plan(self, employee: Employee, amount: Decimal) -> list[Step]:
        levels = 1
        extra: list[Step] = []
        rules = self._db.scalars(
            select(ApprovalRule)
            .where(ApprovalRule.document_type == DOCUMENT, ApprovalRule.is_active == True)  # noqa: E712
            .order_by(ApprovalRule.approval_level)
        ).all()
        for rule in rules:
            if rule.min_value is not None and amount < rule.min_value:
                continue
            if rule.max_value is not None and amount > rule.max_value:
                continue
            role = self._db.get(Role, rule.approver_role_id)
            if role is None:
                continue
            if role.code == "REPORTING_MANAGER":
                levels = max(levels, int(rule.approval_level or 1))
            elif role.code != "HR":
                extra.append(Step("role", role.name, role.code))
        steps: list[Step] = []
        for index, manager in enumerate(self._active_managers(employee)[:levels]):
            label = "Primary manager" if index == 0 else f"Level {index + 1} manager"
            steps.append(Step("manager", label, None, int(manager.id)))
        steps.extend(extra)
        if not any(step.role_code == "HR" for step in steps):
            steps.append(Step("role", "HR", "HR"))
        return steps

    def _active_managers(self, employee: Employee) -> list[Employee]:
        found: list[Employee] = []
        seen = {int(employee.id)}
        current = employee.reporting_manager_id
        while current and int(current) not in seen and len(found) < 8:
            seen.add(int(current))
            manager = self._db.get(Employee, current)
            if manager is None:
                break
            if manager.is_active and manager.status != "Exited" and int(manager.id) != int(employee.id):
                found.append(manager)
            current = manager.reporting_manager_id
        return found

    def _progress(self, rows) -> dict:
        focus = None
        latest = None
        for item in rows:
            claim = item[0]
            shown = self._shown(claim)
            if shown in (None, "Cancelled"):
                continue
            if latest is None or (claim.claim_date, int(claim.id)) > (latest[0].claim_date, int(latest[0].id)):
                latest = item
            if shown in ("Pending", "Processing", "Clarification", "Approved"):
                if focus is None or (claim.claim_date, int(claim.id)) > (focus[0].claim_date, int(focus[0].id)):
                    focus = item
        chosen = focus or latest
        if chosen is None:
            return {"progress_claim_no": None, "progress_category": None, "progress": []}
        claim, _line, label, employee, _department = chosen
        return {
            "progress_claim_no": claim.claim_no,
            "progress_category": label,
            "progress": self._stages(claim, employee),
        }

    def _stages(self, claim: ExpenseClaim, employee: Employee) -> list[ClaimStage]:
        steps = self._steps(claim, employee, claim.total_amount)
        approvals = self._approvals(int(claim.id))
        submitted, paid_on = self._milestone_dates(int(claim.id))
        rejected = claim.status == "Rejected"
        stages = [
            ClaimStage(
                label="Submitted",
                state="done" if claim.status != "Draft" else "current",
                when=submitted or claim.claim_date,
            )
        ]
        for index, step in enumerate(steps):
            label = step.label
            if step.kind == "manager" and step.employee_id:
                manager = self._db.get(Employee, step.employee_id)
                label = _name(manager) if manager is not None else step.label
            if index < len(approvals):
                state, when = "done", approvals[index].changed_at.date()
            elif rejected or claim.status in ("Approved", "Paid"):
                state, when = "upcoming", None
            elif claim.status == "Submitted" and index == len(approvals):
                state, when = "current", None
            else:
                state, when = "upcoming", None
            stages.append(ClaimStage(label=label, state=state, when=when))
        if claim.status == "Paid":
            stages.append(ClaimStage(label="Finance", state="done", when=paid_on))
            stages.append(ClaimStage(label="Paid", state="done", when=paid_on))
        elif claim.status == "Approved":
            stages.append(ClaimStage(label="Finance", state="current"))
            stages.append(ClaimStage(label="Paid", state="upcoming"))
        else:
            stages.append(ClaimStage(label="Finance", state="upcoming"))
            stages.append(ClaimStage(label="Paid", state="upcoming"))
        return stages

    def _milestone_dates(self, claim_id: int) -> tuple[date | None, date | None]:
        rows = self._db.scalars(
            select(StatusHistory)
            .where(StatusHistory.entity_type == ENTITY, StatusHistory.entity_id == claim_id)
            .order_by(StatusHistory.id)
        ).all()
        submitted = None
        paid_on = None
        for row in rows:
            remarks = row.remarks or ""
            if submitted is None and "route:" in remarks:
                submitted = row.changed_at.date()
            if remarks.startswith("Paid "):
                paid_on = row.changed_at.date()
        return submitted, paid_on

    def _saved_route(self, claim_id: int) -> list[Step] | None:
        remarks = self._db.scalars(
            select(StatusHistory.remarks).where(StatusHistory.entity_type == ENTITY, StatusHistory.entity_id == claim_id)
        ).all()
        for remark in remarks:
            saved = decode_route(remark or "")
            if saved:
                return saved
        return None

    def _can_take(self, actor: CurrentUser, employee: Employee, step: Step, done: list[StatusHistory]) -> bool:
        if actor.employee_id is not None and actor.employee_id == int(employee.id):
            return False
        if any(item.changed_by_user_id == actor.id for item in done):
            return False
        if step.kind == "manager" and step.employee_id:
            if actor.employee_id == step.employee_id:
                return True
            manager = self._db.get(Employee, step.employee_id)
            return (manager is None or not manager.is_active) and "HR" in actor.roles
        return bool(step.role_code) and step.role_code in actor.roles

    def _row(self, actor: CurrentUser, claim: ExpenseClaim, line: ExpenseClaimLine, label: str, employee: Employee, department: str) -> ClaimRow:
        approvals = self._approvals(int(claim.id))
        shown = self._shown(claim) or claim.status
        steps = self._steps(claim, employee, claim.total_amount)
        waiting = claim.status == "Submitted" and len(approvals) < len(steps)
        can_take = waiting and self._can_take(actor, employee, steps[len(approvals)], approvals)
        owner = actor.employee_id == int(claim.employee_id)
        pending_with = self._pending_with(claim, employee, steps, approvals)
        return ClaimRow(
            id=int(claim.id),
            claim_no=claim.claim_no,
            employee_id=int(employee.id),
            employee_code=employee.employee_code,
            employee_name=_name(employee),
            department=department or "—",
            category=label,
            category_id=int(line.expense_type_lookup_id),
            claim_date=claim.claim_date,
            expense_date=line.expense_date,
            amount=claim.total_amount,
            approved_amount=claim.approved_amount,
            status=shown,
            pending_with=pending_with,
            paid_via=claim.paid_via,
            can_view=True,
            can_edit=owner and claim.status == "Submitted" and not approvals,
            can_approve=can_take,
            can_reject=can_take,
            can_pay=actor.can(*MANAGE) and claim.status == "Approved",
            can_withdraw=owner and claim.status == "Submitted" and not approvals,
            can_clarify=can_take,
        )

    def _filtered(self, actor, query: ClaimListQuery, start: date, end: date):
        rows = self._in_period(actor, start, end, query.audience)
        search = (query.search or "").strip().lower()
        wanted = query.status
        result = []
        for item in rows:
            claim, line, label, employee, department = item
            shown = self._shown(claim)
            if shown is None:
                continue
            if wanted == "Open" and shown not in ("Pending", "Processing", "Clarification"):
                continue
            if wanted == "Cancelled" and shown != "Cancelled":
                continue
            if wanted == "Approved" and shown not in ("Approved", "Paid"):
                continue
            if wanted == "Payable" and shown != "Approved":
                continue
            if wanted and wanted not in ("Open", "Approved", "Payable") and shown != wanted:
                continue
            if query.department_id and employee.department_id != query.department_id:
                continue
            if query.category_id and line.expense_type_lookup_id != query.category_id:
                continue
            if query.date_from and line.expense_date < query.date_from:
                continue
            if query.date_to and line.expense_date > query.date_to:
                continue
            if search and search not in " ".join(
                (claim.claim_no, employee.employee_code, _name(employee), label)
            ).lower():
                continue
            result.append(item)
        reverse = (query.sort or "-claimDate").startswith("-")
        key = (query.sort or "-claimDate").lstrip("-")
        def sort_key(item):
            claim, line, label, employee, department = item
            return {
                "claimNo": claim.claim_no,
                "employee": _name(employee),
                "department": department,
                "category": label,
                "claimDate": claim.claim_date,
                "amount": claim.total_amount,
                "status": claim.status,
            }.get(key, claim.claim_date)
        result.sort(key=sort_key, reverse=reverse)
        return result

    def _in_period(self, actor: CurrentUser, start: date, end: date, audience: str = "mine"):
        scope = self._audience_scope(actor, audience)
        query = (
            select(ExpenseClaim, ExpenseClaimLine, LookupValue.label, Employee, Department.name)
            .join(ExpenseClaimLine, ExpenseClaimLine.expense_claim_id == ExpenseClaim.id)
            .join(Employee, Employee.id == ExpenseClaim.employee_id)
            .join(LookupValue, LookupValue.id == ExpenseClaimLine.expense_type_lookup_id)
            .outerjoin(Department, Department.id == Employee.department_id)
            .where(
                ExpenseClaim.is_active == True,  # noqa: E712
                ExpenseClaim.claim_date >= start,
                ExpenseClaim.claim_date <= end,
            )
        )
        if audience != "mine":
            query = query.where(ExpenseClaim.status != "Draft")
        if scope is not None:
            query = query.where(ExpenseClaim.employee_id.in_(scope or [-1]))
        return list(self._db.execute(query).all())

    def _one(self, actor: CurrentUser, claim_id: int):
        row = self._db.execute(
            select(ExpenseClaim, ExpenseClaimLine, LookupValue.label, Employee, Department.name)
            .join(ExpenseClaimLine, ExpenseClaimLine.expense_claim_id == ExpenseClaim.id)
            .join(Employee, Employee.id == ExpenseClaim.employee_id)
            .join(LookupValue, LookupValue.id == ExpenseClaimLine.expense_type_lookup_id)
            .outerjoin(Department, Department.id == Employee.department_id)
            .where(ExpenseClaim.id == claim_id, ExpenseClaim.is_active == True)  # noqa: E712
        ).first()
        if row is None:
            raise NotFound("Claim not found.")
        self._visible(actor, int(row[0].employee_id), int(row[0].id))
        return row

    def _audience_scope(self, actor: CurrentUser, audience: str) -> set[int] | None:
        if audience == "organization":
            if not actor.can(*VIEW):
                raise Forbidden("You cannot view organization reimbursements.")
            return None
        if actor.employee_id is None:
            raise Forbidden("Your login is not linked to an employee.")
        if audience == "team":
            return self._report_ids(actor.employee_id)
        if audience == "mine":
            return {actor.employee_id}
        raise Forbidden("Unknown reimbursement view.")

    def _report_ids(self, manager_id: int) -> set[int]:
        rows = self._db.execute(select(Employee.id, Employee.reporting_manager_id)).all()
        children: dict[int | None, list[int]] = {}
        for employee_id, reports_to in rows:
            children.setdefault(reports_to, []).append(int(employee_id))
        found: set[int] = set()
        stack = list(children.get(manager_id, []))
        while stack:
            current = stack.pop()
            if current in found or current == manager_id:
                continue
            found.add(current)
            stack.extend(children.get(current, []))
        return found

    def _visible(self, actor: CurrentUser, employee_id: int, claim_id: int | None = None) -> None:
        if actor.can(*VIEW) or actor.employee_id == employee_id:
            return
        if actor.employee_id is not None and employee_id in self._report_ids(actor.employee_id):
            return
        if claim_id and actor.employee_id is not None:
            for step in self._saved_route(claim_id) or []:
                if step.employee_id == actor.employee_id:
                    return
        raise Forbidden("You cannot view this claim.")

    def _self(self, actor: CurrentUser) -> Employee:
        if actor.employee_id is None:
            raise ApiError("Your login is not linked to an employee, so a claim cannot be raised.")
        employee = self._db.get(Employee, actor.employee_id)
        if employee is None or not employee.is_active:
            raise ApiError("Your employee record was not found.")
        return employee

    def _approvals(self, claim_id: int) -> list[StatusHistory]:
        rows = self._db.scalars(
            select(StatusHistory)
            .where(StatusHistory.entity_type == ENTITY, StatusHistory.entity_id == claim_id)
            .order_by(StatusHistory.id)
        ).all()
        return [row for row in rows if (row.remarks or "").startswith("step:")]

    def _approval_count(self, claim_id: int) -> int:
        return len(self._approvals(claim_id))

    def _history(self, claim_id: int) -> list[ClaimHistoryItem]:
        rows = self._db.execute(
            select(StatusHistory, AppUser.username)
            .outerjoin(AppUser, AppUser.id == StatusHistory.changed_by_user_id)
            .where(StatusHistory.entity_type == ENTITY, StatusHistory.entity_id == claim_id)
            .order_by(StatusHistory.id)
        ).all()
        items: list[ClaimHistoryItem] = []
        for history, username in rows:
            remarks = history.remarks or ""
            if "route:" in remarks:
                remarks = "Submitted"
            elif remarks.startswith("step:"):
                _index, _sep, label = remarks.partition(":")[2].partition(":")
                remarks = f"{label} approved" if label else "Approved"
            elif remarks.startswith("clarify:"):
                remarks = f"Clarification requested: {remarks.removeprefix('clarify:')}"
            items.append(
                ClaimHistoryItem(
                    at=history.changed_at,
                    actor=username or "User",
                    from_status=history.from_status,
                    to_status=display_status(history.to_status, 1 if (history.remarks or "").startswith("step:") else 0)
                    if history.to_status == "Submitted" and (history.remarks or "").startswith("step:")
                    else history.to_status,
                    remarks=remarks,
                )
            )
        return items

    def _pending_with(
        self,
        claim: ExpenseClaim,
        employee: Employee,
        steps: list[Step],
        approvals: list[StatusHistory],
    ) -> str | None:
        if claim.status == "Paid" or claim.status in ("Rejected", "Draft"):
            return None
        role_code = "ACCOUNTS" if claim.status == "Approved" else None
        label = "Finance"
        if claim.status == "Submitted":
            if len(approvals) >= len(steps):
                return None
            step = steps[len(approvals)]
            if step.kind == "manager" and step.employee_id:
                manager = self._db.get(Employee, step.employee_id)
                if manager is not None and manager.is_active:
                    return _name(manager)
                return self._people("HR", set()) or "HR"
            role_code = step.role_code
            label = step.label
        if not role_code:
            return None
        exclude = {int(item.changed_by_user_id) for item in approvals if item.changed_by_user_id}
        owner = self._db.scalar(select(AppUser.id).where(AppUser.employee_id == employee.id))
        if owner:
            exclude.add(int(owner))
        return self._people(role_code, exclude) or label

    def _people(self, role_code: str, exclude: set[int]) -> str:
        rows = self._db.execute(
            select(AppUser, Employee)
            .join(UserRole, UserRole.app_user_id == AppUser.id)
            .join(Role, Role.id == UserRole.role_id)
            .outerjoin(Employee, Employee.id == AppUser.employee_id)
            .where(
                Role.code == role_code,
                Role.is_active == True,  # noqa: E712
                UserRole.is_active == True,  # noqa: E712
                AppUser.is_active == True,  # noqa: E712
                AppUser.is_locked == False,  # noqa: E712
            )
            .order_by(AppUser.id)
        ).all()
        names: list[str] = []
        for user, person in rows:
            if int(user.id) in exclude:
                continue
            names.append(_name(person) if person is not None else user.username)
        return ", ".join(dict.fromkeys(names))

    def _shown(self, claim: ExpenseClaim) -> str | None:
        remark = self._last_remark(int(claim.id))
        if claim.status == "Draft":
            return "Cancelled" if remark == "Withdrawn" else None
        return display_status(claim.status, self._approval_count(int(claim.id)), remark.startswith("clarify:"))

    def _last_remark(self, claim_id: int) -> str:
        remarks = self._db.scalar(
            select(StatusHistory.remarks)
            .where(StatusHistory.entity_type == ENTITY, StatusHistory.entity_id == claim_id)
            .order_by(StatusHistory.id.desc())
            .limit(1)
        )
        return remarks or ""

    def _trend(self, actor: CurrentUser, period: date, audience: str = "mine") -> list[ClaimTrendPoint]:
        month = _month_start(period)
        points: list[ClaimTrendPoint] = []
        cursor = month
        months: list[date] = []
        for _ in range(6):
            months.append(cursor)
            cursor = date(cursor.year - 1, 12, 1) if cursor.month == 1 else date(cursor.year, cursor.month - 1, 1)
        for item in reversed(months):
            start, end = payroll_cycle(item)
            rows = [row for row in self._in_period(actor, start, end, audience) if self._shown(row[0])]
            points.append(
                ClaimTrendPoint(
                    month=item.isoformat(),
                    label=item.strftime("%b"),
                    count=len(rows),
                    amount=sum((claim.total_amount for claim, *_rest in rows), Decimal("0")),
                )
            )
        return points

    def _policy_note(self, amount: Decimal) -> str:
        cap = self._cap()
        if cap is None:
            return "No per-cycle reimbursement limit is configured."
        if amount > cap:
            return f"The claimed amount is above the configured cycle limit of {cap:.2f}."
        return f"Within the configured cycle limit of {cap:.2f}."

    def _log(self, claim: ExpenseClaim, previous: str | None, to_status: str, actor: CurrentUser, remarks: str) -> None:
        self._db.add(
            StatusHistory(
                entity_type=ENTITY,
                entity_id=int(claim.id),
                from_status=previous,
                to_status=to_status,
                changed_by_user_id=actor.id,
                changed_at=datetime.now(UTC).replace(tzinfo=None),
                remarks=remarks[:500],
            )
        )

    @staticmethod
    def _require_manage(actor: CurrentUser) -> None:
        if not actor.can(*MANAGE):
            raise Forbidden("You cannot change reimbursement configuration or payments.")


def _name(employee: Employee | None) -> str:
    if employee is None:
        return "—"
    return " ".join(part for part in (employee.first_name, employee.last_name) if part).strip() or employee.employee_code
