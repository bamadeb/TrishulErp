"""Seed fictional bank details for employees who have none.

Idempotent. Existing account, bank name or IFSC values are left unchanged.
Salary structures are not read for update. TEST DATA rows are not a real
bank verification and cannot be sent in a payment file.
"""

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trishul_api.config import get_settings
from trishul_api.db.audit import set_audit_context
from trishul_api.db.engine import create_db_engine
from trishul_api.db.models import AppUser, Employee, EmployeeProfile, Role, SalaryStructure, StatusHistory, UserRole
from trishul_api.modules.hr.payroll.bank_service import (
    TEST_DATA_REMARK,
    assert_bank_transfer_allowed,
    is_test_bank,
)
from trishul_api.secrets import create_secret_provider

_ENTITY = "hr.employee_profile"


def _filled(value: str | None) -> bool:
    return bool(value and value.strip())


def _has_bank(profile: EmployeeProfile | None) -> bool:
    return profile is not None and any(
        _filled(value) for value in (profile.bank_account_no, profile.bank_name, profile.ifsc)
    )


def main() -> None:
    settings = get_settings()
    if settings.environment != "dev":
        raise SystemExit("This seed runs only when TRISHUL_ENVIRONMENT is dev.")
    engine = create_db_engine(settings, create_secret_provider(settings))
    now = datetime.now(UTC).replace(tzinfo=None)
    inserted: list[str] = []
    skipped_real: list[str] = []
    skipped_seeded: list[str] = []
    with Session(engine) as session:
        admin_id = session.scalar(
            select(AppUser.id)
            .join(UserRole, UserRole.app_user_id == AppUser.id)
            .join(Role, Role.id == UserRole.role_id)
            .where(AppUser.is_active == True, Role.is_active == True, Role.name.ilike("%admin%"))  # noqa: E712
            .order_by(AppUser.id)
        )
        if admin_id is None:
            raise SystemExit("No active administrator user was found.")
        set_audit_context(session, user_id=int(admin_id), source="System", ip_address=None)
        salary_rows = session.scalar(select(func.count()).select_from(SalaryStructure))
        employees = session.scalars(select(Employee).where(Employee.is_active == True).order_by(Employee.employee_code)).all()  # noqa: E712
        profiles = {
            int(row.employee_id): row
            for row in session.scalars(select(EmployeeProfile)).all()
        }
        for employee in employees:
            profile = profiles.get(int(employee.id))
            code = employee.employee_code
            if _has_bank(profile) and profile is not None and is_test_bank(profile.bank_remarks):
                skipped_seeded.append(code)
                continue
            if _has_bank(profile):
                skipped_real.append(code)
                continue
            previous = profile.bank_status if profile is not None else None
            if profile is None:
                profile = EmployeeProfile(
                    employee_id=int(employee.id),
                    tax_regime="New",
                    is_pf_applicable=False,
                    is_esi_applicable=False,
                    created_by_user_id=int(admin_id),
                    is_active=True,
                )
                session.add(profile)
                session.flush()
            holder = f"{employee.first_name} {employee.last_name or ''}".strip()[:120]
            profile.bank_account_holder = holder
            profile.bank_name = "TEST BANK"
            profile.bank_branch = "TEST BRANCH"
            profile.bank_account_no = f"9{int(employee.id):011d}"
            profile.ifsc = f"TEST0{int(employee.id):06d}"
            profile.bank_account_type = "Savings"
            profile.bank_status = "Approved"
            profile.bank_remarks = TEST_DATA_REMARK
            profile.bank_submitted_at = now
            profile.bank_decided_at = now
            profile.bank_decided_by_user_id = int(admin_id)
            profile.updated_by_user_id = int(admin_id)
            session.add(
                StatusHistory(
                    entity_type=_ENTITY,
                    entity_id=int(profile.id),
                    from_status=previous,
                    to_status="Approved",
                    changed_by_user_id=int(admin_id),
                    changed_at=now,
                    remarks=TEST_DATA_REMARK,
                )
            )
            inserted.append(code)
        session.commit()
        salary_after = session.scalar(select(func.count()).select_from(SalaryStructure))
        seeded = session.scalars(select(EmployeeProfile).where(EmployeeProfile.bank_remarks.like("TEST DATA%"))).all()
        history = session.scalar(
            select(func.count())
            .select_from(StatusHistory)
            .where(StatusHistory.entity_type == _ENTITY, StatusHistory.remarks == TEST_DATA_REMARK)
        )
        blocked = 0
        for row in seeded:
            try:
                assert_bank_transfer_allowed(row.bank_remarks)
            except Exception:
                blocked += 1
        numeric = all(
            row.bank_account_no is not None and row.bank_account_no.isdigit() and 6 <= len(row.bank_account_no) <= 30
            for row in seeded
        )
        approved = sum(1 for row in seeded if row.bank_status == "Approved")
    print(f"sql=no schema change; updated hr.employee_profile bank columns and inserted core.status_history")
    print(f"employees={len(inserted) + len(skipped_real) + len(skipped_seeded)}")
    print(f"inserted={len(inserted)} codes={','.join(inserted) or '-'}")
    print(f"skipped_existing_bank={len(skipped_real)} codes={','.join(skipped_real) or '-'}")
    print(f"skipped_already_seeded={len(skipped_seeded)} codes={','.join(skipped_seeded) or '-'}")
    print(f"verifier_user_id={int(admin_id)}")
    print(f"seeded_rows={len(seeded)} approved={approved} numeric_accounts={numeric} history_rows={history}")
    print(f"payment_blocked={blocked} salary_rows_before={salary_rows} salary_rows_after={salary_after}")


if __name__ == "__main__":
    main()
