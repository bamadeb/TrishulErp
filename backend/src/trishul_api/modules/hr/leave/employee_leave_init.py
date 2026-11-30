"""Assign the matching automatic leave policy and initialise leave accounts for one employee.

Called after employee create/confirm and by the TTPL configure script. Uses only rows that
exist in core.employee — never hardcodes employee ids, names or counts. Idempotent: one active
policy assignment and one balance row per leave type per leave year.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from trishul_api.db.models import (
    Branch,
    Employee,
    EmploymentHistory,
    LeaveBalance,
    LeaveBalanceTransaction,
    LeaveEntitlementRun,
    LeavePolicy,
    LeavePolicyAssignment,
    LeavePolicyLine,
    LeaveType,
)
from trishul_api.modules.hr.leave.calculation import opening_carry, pro_rata_annual
from trishul_api.modules.hr.leave.mine_repository import _policy_fits, _policy_score

_ZERO = Decimal("0.0")
_SOURCE = "hr.employee_leave_init"


def sync_employee_leave_accounts(
    db: Session,
    employee_id: int,
    *,
    actor_user_id: int | None = None,
    on: date | None = None,
) -> dict[str, Any]:
    """Evaluate eligibility for one employee and upsert assignment + balances for the current leave year."""
    employee = db.get(Employee, employee_id)
    if employee is None or not employee.is_active:
        return {"action": "skipped", "reason": "employee_missing_or_inactive", "employee_id": employee_id}

    day = on or date.today()
    policy = _best_automatic_policy(db, employee, day)
    if policy is None:
        return {
            "action": "skipped",
            "reason": "no_matching_policy",
            "employee_id": employee.id,
            "employee_code": employee.employee_code,
        }

    if not policy.applies_during_probation and not _is_confirmed(db, employee.id, day):
        ended = _end_active_assignments(db, employee.id, day)
        return {
            "action": "skipped",
            "reason": "not_confirmed",
            "employee_id": employee.id,
            "employee_code": employee.employee_code,
            "policy_id": policy.id,
            "policy_name": policy.name,
            "ended_assignments": ended,
        }

    assignment = _ensure_assignment(db, employee, policy, day, actor_user_id)
    year = _leave_year(policy, day)
    lines = _active_lines(db, policy.id)
    balances: list[dict[str, Any]] = []
    for line in lines:
        balances.append(_ensure_line_balance(db, employee, policy, line, year, actor_user_id))
    return {
        "action": "synced",
        "employee_id": employee.id,
        "employee_code": employee.employee_code,
        "policy_id": policy.id,
        "policy_name": policy.name,
        "leave_year": year,
        "assignment": assignment,
        "balances": balances,
    }


def sync_all_eligible_employees(
    db: Session,
    *,
    actor_user_id: int | None = None,
    on: date | None = None,
) -> dict[str, Any]:
    """Sync leave accounts for every active employee currently in core.employee."""
    day = on or date.today()
    employees = list(
        db.scalars(
            select(Employee).where(Employee.is_active == True, Employee.status == "Active")  # noqa: E712
        ).all()
    )
    results = [sync_employee_leave_accounts(db, row.id, actor_user_id=actor_user_id, on=day) for row in employees]
    synced = [row for row in results if row.get("action") == "synced"]
    skipped = [row for row in results if row.get("action") == "skipped"]
    return {
        "employee_total": len(employees),
        "synced": len(synced),
        "skipped": len(skipped),
        "results": results,
    }


def _best_automatic_policy(db: Session, employee: Employee, on: date) -> LeavePolicy | None:
    rows = list(
        db.scalars(
            select(LeavePolicy).where(
                LeavePolicy.is_active == True,  # noqa: E712
                LeavePolicy.assignment_mode == "AUTOMATIC",
                LeavePolicy.effective_from <= on,
                or_(LeavePolicy.effective_to.is_(None), LeavePolicy.effective_to >= on),
            )
        ).all()
    )
    branch_state = db.scalar(select(Branch.state_id).where(Branch.id == employee.branch_id))
    ranked = [row for row in rows if _policy_fits(row, employee, branch_state)]
    if not ranked:
        return None
    return max(ranked, key=lambda row: (_policy_score(row), row.effective_from, row.id))


def _is_confirmed(db: Session, employee_id: int, on: date) -> bool:
    return (
        db.scalar(
            select(EmploymentHistory.id).where(
                EmploymentHistory.employee_id == employee_id,
                EmploymentHistory.event_type == "Confirmed",
                EmploymentHistory.is_active == True,  # noqa: E712
                EmploymentHistory.effective_date <= on,
            ).limit(1)
        )
        is not None
    )


def _end_active_assignments(db: Session, employee_id: int, on: date) -> int:
    """Close open assignments so ineligible employees do not keep a live policy link."""
    rows = list(
        db.scalars(
            select(LeavePolicyAssignment).where(
                LeavePolicyAssignment.employee_id == employee_id,
                LeavePolicyAssignment.is_active == True,  # noqa: E712
                or_(LeavePolicyAssignment.effective_to.is_(None), LeavePolicyAssignment.effective_to >= on),
            )
        ).all()
    )
    ended = 0
    day_before = on - timedelta(days=1)
    for row in rows:
        if row.effective_from <= day_before:
            row.effective_to = day_before
        else:
            row.is_active = False
        ended += 1
    if ended:
        db.flush()
    return ended


def _ensure_assignment(
    db: Session,
    employee: Employee,
    policy: LeavePolicy,
    on: date,
    actor_user_id: int | None,
) -> dict[str, Any]:
    if employee.date_of_joining is not None and employee.date_of_joining > policy.effective_from:
        effective_from = employee.date_of_joining
    else:
        effective_from = policy.effective_from

    prior = list(
        db.scalars(
            select(LeavePolicyAssignment).where(
                LeavePolicyAssignment.employee_id == employee.id,
                LeavePolicyAssignment.is_active == True,  # noqa: E712
                or_(
                    LeavePolicyAssignment.effective_to.is_(None),
                    LeavePolicyAssignment.effective_to >= effective_from,
                ),
            )
        ).all()
    )
    ended = 0
    day_before = effective_from - timedelta(days=1)
    for row in prior:
        if row.leave_policy_id == policy.id:
            continue
        if row.effective_from < effective_from:
            row.effective_to = day_before
        else:
            row.is_active = False
        ended += 1

    current = next((row for row in prior if row.leave_policy_id == policy.id), None)
    if current is None:
        current = LeavePolicyAssignment(
            leave_policy_id=policy.id,
            employee_id=employee.id,
            effective_from=effective_from,
            effective_to=None,
            created_by_user_id=actor_user_id,
            is_active=True,
        )
        db.add(current)
        action = "inserted"
    else:
        current.effective_to = None
        current.is_active = True
        if current.effective_from > effective_from:
            current.effective_from = effective_from
        action = "updated"
    db.flush()
    return {
        "action": action,
        "ended_prior": ended,
        "effective_from": effective_from.isoformat(),
        "leave_policy_id": policy.id,
    }


def _active_lines(db: Session, policy_id: int) -> list[LeavePolicyLine]:
    return list(
        db.scalars(
            select(LeavePolicyLine).where(
                LeavePolicyLine.leave_policy_id == policy_id,
                LeavePolicyLine.is_active == True,  # noqa: E712
            )
        ).all()
    )


def _leave_year(policy: LeavePolicy, on: date) -> int:
    if policy.year_basis == "CALENDAR":
        return on.year
    return on.year if on.month >= 4 else on.year - 1


def _policy_window(policy: LeavePolicy, year: int) -> tuple[date, date]:
    if policy.year_basis == "CALENDAR":
        return date(year, 1, 1), date(year, 12, 31)
    return date(year, 4, 1), date(year + 1, 3, 31)


def _ensure_line_balance(
    db: Session,
    employee: Employee,
    policy: LeavePolicy,
    line: LeavePolicyLine,
    year: int,
    actor_user_id: int | None,
) -> dict[str, Any]:
    code = db.scalar(select(LeaveType.code).where(LeaveType.id == line.leave_type_id)) or ""
    balance = db.scalars(
        select(LeaveBalance).where(
            LeaveBalance.employee_id == employee.id,
            LeaveBalance.leave_type_id == line.leave_type_id,
            LeaveBalance.leave_year == year,
        )
    ).first()

    if line.compensatory_basis == "COMPANY_COMP_OFF":
        if balance is None:
            balance = LeaveBalance(
                employee_id=employee.id,
                leave_type_id=line.leave_type_id,
                leave_year=year,
                opening=_ZERO,
                accrued=_ZERO,
                availed=_ZERO,
                encashed=_ZERO,
                closing=_ZERO,
                created_by_user_id=actor_user_id,
                is_active=True,
            )
            db.add(balance)
            db.flush()
            return {"code": code, "action": "created_zero", "closing": "0.0"}
        balance.is_active = True
        return {"code": code, "action": "unchanged", "closing": str(balance.closing)}

    credited = _credit_amount(policy, line, employee, year)
    if balance is None:
        opening = _ZERO
        if line.carry_forward:
            prior = db.scalars(
                select(LeaveBalance).where(
                    LeaveBalance.employee_id == employee.id,
                    LeaveBalance.leave_type_id == line.leave_type_id,
                    LeaveBalance.leave_year == year - 1,
                    LeaveBalance.is_active == True,  # noqa: E712
                )
            ).first()
            opening = opening_carry(
                prior.closing if prior is not None else _ZERO,
                carry_forward=True,
                carry_forward_max=getattr(line, "carry_forward_max", None),
                max_accumulation=line.max_accumulation,
            )
        accrued = credited
        if line.max_accumulation is not None:
            room = line.max_accumulation - opening
            accrued = min(accrued, max(room, _ZERO))
        balance = LeaveBalance(
            employee_id=employee.id,
            leave_type_id=line.leave_type_id,
            leave_year=year,
            opening=opening,
            accrued=accrued,
            availed=_ZERO,
            encashed=_ZERO,
            closing=opening + accrued,
            created_by_user_id=actor_user_id,
            is_active=True,
        )
        db.add(balance)
        db.flush()
        if accrued > _ZERO:
            _add_credit_txn(db, employee.id, line.leave_type_id, year, balance.id, accrued, actor_user_id)
        _store_run(db, employee.id, line.id, year, accrued, actor_user_id)
        db.flush()
        return {"code": code, "action": "created", "accrued": str(accrued), "closing": str(balance.closing)}

    balance.is_active = True
    current_accrued = Decimal(balance.accrued or _ZERO)
    target = credited
    if line.max_accumulation is not None and target > _ZERO:
        room = line.max_accumulation - Decimal(balance.opening or _ZERO)
        target = min(target, max(room, _ZERO))
    delta = target - current_accrued
    had_run = _run_exists(db, employee.id, line.id, year)

    if delta > _ZERO and not had_run:
        balance.accrued = current_accrued + delta
        _recompute(balance)
        _add_credit_txn(db, employee.id, line.leave_type_id, year, balance.id, delta, actor_user_id)
        action = "credited"
    elif delta < _ZERO and line.compensatory_basis == "NONE":
        # Legacy quotas (e.g. old 7-day CL) are brought down to the TTPL entitlement.
        balance.accrued = target
        _recompute(balance)
        _add_adjustment_txn(db, employee.id, line.leave_type_id, year, balance.id, delta, actor_user_id)
        action = "adjusted"
    elif had_run:
        action = "already_generated"
    else:
        action = "unchanged"
    if not had_run:
        _store_run(db, employee.id, line.id, year, target, actor_user_id)
    db.flush()
    return {"code": code, "action": action, "closing": str(balance.closing)}


def _credit_amount(policy: LeavePolicy, line: LeavePolicyLine, employee: Employee, year: int) -> Decimal:
    start, end = _policy_window(policy, year)
    if getattr(line, "pro_rata", True):
        return pro_rata_annual(
            line.annual_entitlement,
            joining=employee.date_of_joining,
            year_start=start,
            year_end=end,
        )
    credited = line.annual_entitlement
    if employee.date_of_joining is not None and employee.date_of_joining > end:
        return _ZERO
    return credited


def _run_exists(db: Session, employee_id: int, line_id: int, year: int) -> bool:
    return (
        db.scalar(
            select(LeaveEntitlementRun.id).where(
                LeaveEntitlementRun.employee_id == employee_id,
                LeaveEntitlementRun.leave_policy_line_id == line_id,
                LeaveEntitlementRun.leave_year == year,
                LeaveEntitlementRun.is_active == True,  # noqa: E712
            )
        )
        is not None
    )


def _store_run(
    db: Session,
    employee_id: int,
    line_id: int,
    year: int,
    credited: Decimal,
    actor_user_id: int | None,
) -> None:
    if _run_exists(db, employee_id, line_id, year):
        return
    db.add(
        LeaveEntitlementRun(
            employee_id=employee_id,
            leave_policy_line_id=line_id,
            leave_year=year,
            eligibility_days=_ZERO,
            days_worked=_ZERO,
            deemed_days=_ZERO,
            credited_days=credited,
            created_by_user_id=actor_user_id,
        )
    )


def _recompute(balance: LeaveBalance) -> None:
    balance.closing = (
        Decimal(balance.opening or _ZERO)
        + Decimal(balance.accrued or _ZERO)
        - Decimal(balance.availed or _ZERO)
        - Decimal(balance.encashed or _ZERO)
    )


def _add_credit_txn(
    db: Session,
    employee_id: int,
    leave_type_id: int,
    year: int,
    balance_id: int,
    days: Decimal,
    actor_user_id: int | None,
) -> None:
    db.add(
        LeaveBalanceTransaction(
            employee_id=employee_id,
            leave_type_id=leave_type_id,
            leave_year=year,
            leave_balance_id=balance_id,
            kind="Credit",
            days=days,
            remarks="Employee leave account initialisation",
            source_type=_SOURCE,
            source_id=balance_id,
            created_by_user_id=actor_user_id,
            is_active=True,
        )
    )


def _add_adjustment_txn(
    db: Session,
    employee_id: int,
    leave_type_id: int,
    year: int,
    balance_id: int,
    days: Decimal,
    actor_user_id: int | None,
) -> None:
    db.add(
        LeaveBalanceTransaction(
            employee_id=employee_id,
            leave_type_id=leave_type_id,
            leave_year=year,
            leave_balance_id=balance_id,
            kind="Adjustment",
            days=days,
            remarks="Aligned to current leave policy entitlement",
            source_type=_SOURCE,
            source_id=balance_id,
            created_by_user_id=actor_user_id,
            is_active=True,
        )
    )
