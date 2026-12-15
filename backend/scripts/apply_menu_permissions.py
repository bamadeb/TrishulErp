"""Insert missing HR, ESS and Team menu permissions. Existing codes are left as they are.

Granted to roles that already hold the listed legacy code, and always to ADMIN,
so current HR administrators keep the screens. Idempotent. Refuses every
database except TrishulDev. Does not run alembic.

    uv run --no-sync python -m scripts.apply_menu_permissions
"""

from __future__ import annotations

import sys
from pathlib import Path

from sqlalchemy import text

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "src"))

from scripts.apply_reporting_assignment_close import _engine  # noqa: E402

# code, module (max 20), description, legacy codes that already open this area
PERMISSIONS: list[tuple[str, str, str, tuple[str, ...]]] = [
    ("hr.dashboard.view", "HR", "Open the HR Dashboard", ("core.employee.view", "hr.management.view")),
    ("hr.manpower.view", "Recruitment Management", "View manpower plans", ("hr.recruitment.view",)),
    ("hr.manpower.manage", "Recruitment Management", "Create and edit manpower plans", ("hr.recruitment.edit", "hr.recruitment.create")),
    ("hr.job_requisition.view", "Recruitment Management", "View job requisitions", ("hr.recruitment.view",)),
    ("hr.job_requisition.manage", "Recruitment Management", "Create and edit job requisitions", ("hr.recruitment.edit", "hr.recruitment.create")),
    ("hr.job_posting.view", "Recruitment Management", "View job postings", ("hr.recruitment.view",)),
    ("hr.job_posting.manage", "Recruitment Management", "Create and edit job postings", ("hr.recruitment.edit", "hr.recruitment.create")),
    ("hr.candidate.view", "Recruitment Management", "View candidates", ("hr.recruitment.view",)),
    ("hr.candidate.manage", "Recruitment Management", "Create and edit candidates", ("hr.recruitment.edit", "hr.recruitment.create")),
    ("hr.interview.view", "Recruitment Management", "View interviews", ("hr.recruitment.view",)),
    ("hr.interview.manage", "Recruitment Management", "Assign and update interviews", ("hr.recruitment.assign", "hr.recruitment.edit")),
    ("hr.offer.view", "Recruitment Management", "View offers", ("hr.recruitment.view",)),
    ("hr.offer.manage", "Recruitment Management", "Create and edit offers", ("hr.recruitment.edit", "hr.recruitment.salary")),
    ("hr.prejoining.view", "Recruitment Management", "View pre-joining", ("hr.recruitment.view",)),
    ("hr.prejoining.manage", "Recruitment Management", "Update pre-joining", ("hr.recruitment.edit",)),
    ("hr.onboarding.view", "Recruitment Management", "View onboarding", ("hr.recruitment.view",)),
    ("hr.onboarding.manage", "Recruitment Management", "Update onboarding", ("hr.recruitment.edit",)),
    ("hr.recruitment.report.view", "Recruitment Management", "View recruitment reports", ("hr.recruitment.view", "hr.recruitment.export")),
    ("hr.face.view", "HR", "Open Face Attendance", ("hr.attendance.manage", "hr.face.register", "hr.face.approve")),
    ("hr.face.employee.view", "HR", "View face attendance employees", ("hr.attendance.manage", "hr.face.register")),
    ("hr.face.punch.view", "HR", "View face punches", ("hr.attendance.manage", "hr.attendance.view.team")),
    ("hr.face.policy.manage", "HR", "Manage face attendance policies", ("hr.attendance.manage",)),
    ("hr.face.location.manage", "HR", "Manage face work locations", ("hr.attendance.manage",)),
    ("hr.attendance.view", "HR", "View attendance administration", ("core.employee.manage", "hr.attendance.manage")),
    ("hr.attendance.report.view", "HR", "View attendance reports", ("core.employee.manage",)),
    ("hr.attendance.exception.view", "HR", "View attendance exceptions", ("core.employee.manage",)),
    ("hr.attendance.exception.manage", "HR", "Resolve attendance exceptions", ("core.employee.manage", "hr.attendance.manage")),
    ("hr.leave.dashboard.view", "HR", "View the leave dashboard", ("hr.leave.view", "hr.leave.manage")),
    ("hr.leave.calendar.view", "HR", "View the leave calendar", ("hr.leave.view", "hr.leave.manage")),
    ("hr.leave.report.view", "HR", "View leave reports", ("hr.leave.view", "hr.leave.manage")),
    ("hr.leave.holiday.manage", "HR", "Manage the holiday calendar", ("hr.leave.manage",)),
    ("hr.payroll.view", "HR", "View payroll", ("hr.salary_component.view", "core.employee.view")),
    ("hr.payroll.employee_salary.view", "HR", "View employee salary structures", ("hr.salary_component.view", "core.employee.view")),
    ("hr.payroll.employee_salary.manage", "HR", "Edit employee salary structures", ("hr.salary_component.manage", "core.employee.manage")),
    ("hr.payroll.template.view", "HR", "View salary templates", ("hr.salary_component.view", "core.employee.view")),
    ("hr.payroll.template.manage", "HR", "Edit salary templates", ("hr.salary_component.manage",)),
    ("hr.payroll.structure.approve", "HR", "Approve salary structures", ("hr.salary_component.manage", "core.employee.manage")),
    ("hr.payroll.process", "HR", "Run payroll processing", ("hr.salary_component.manage", "core.employee.manage")),
    ("hr.payroll.approve", "HR", "Approve payroll", ("hr.salary_component.manage", "core.employee.manage")),
    ("hr.payroll.bank_payment", "HR", "Run bank payment", ("hr.salary_component.manage", "core.employee.manage")),
    ("hr.payroll.bank_details.view", "HR", "View employee bank details", ("hr.salary_component.view", "core.employee.view")),
    ("hr.payroll.bank_details.manage", "HR", "Edit employee bank details", ("hr.salary_component.manage", "core.employee.manage")),
    ("hr.payroll.payslip.view", "HR", "View payslips", ("hr.salary_component.view", "core.employee.view")),
    ("hr.payroll.payslip.generate", "HR", "Generate payslips", ("hr.salary_component.manage", "core.employee.manage")),
    ("hr.payroll.claim.approve", "HR", "Approve claims", ("hr.salary_component.manage", "core.employee.manage")),
    ("hr.payroll.reimbursement.manage", "HR", "Manage reimbursement payments", ("hr.salary_component.manage", "core.employee.manage")),
    ("hr.payroll.loan.approve", "HR", "Approve loans", ("hr.salary_component.manage", "core.employee.manage")),
    ("hr.payroll.loan.disburse", "HR", "Disburse loans", ("hr.salary_component.manage", "core.employee.manage")),
    ("hr.payroll.tada.view", "HR", "View TA/DA", ("hr.salary_component.view", "core.employee.view")),
    ("hr.payroll.tada.manage", "HR", "Manage TA/DA", ("hr.salary_component.manage", "core.employee.manage")),
    ("hr.payroll.tada.import", "HR", "Import TA/DA", ("hr.salary_component.manage", "core.employee.manage")),
    ("hr.payroll.report.view", "HR", "View payroll reports", ("hr.salary_component.view", "core.employee.view")),
    ("hr.payroll.settings.manage", "HR", "Manage payroll settings", ("hr.salary_component.manage",)),
    ("ess.dashboard.view", "My ESS", "Open employee self-service", ("hr.attendance.mark", "hr.leave.apply")),
    ("ess.profile.view", "My ESS", "View own profile", ("hr.attendance.mark",)),
    ("ess.profile.manage", "My ESS", "Edit own profile", ("hr.attendance.mark",)),
    ("ess.attendance.view", "My ESS", "View own attendance", ("hr.attendance.mark",)),
    ("ess.attendance.calendar.view", "My ESS", "View own attendance calendar", ("hr.attendance.mark",)),
    ("ess.punch_logs.view", "My ESS", "View own punch logs", ("hr.attendance.mark",)),
    ("ess.regularization.view", "My ESS", "View own regularization", ("hr.attendance.mark",)),
    ("ess.regularization.apply", "My ESS", "Apply for regularization", ("hr.attendance.mark",)),
    ("ess.loan_salary_advance.view", "My ESS", "View own loans and advances", ("hr.attendance.mark",)),
    ("ess.loan_salary_advance.apply", "My ESS", "Apply for a loan or advance", ("hr.attendance.mark",)),
    ("ess.reimbursement.view", "My ESS", "View own reimbursements", ("hr.attendance.mark",)),
    ("ess.reimbursement.apply", "My ESS", "Apply for a reimbursement", ("hr.attendance.mark",)),
    ("ess.payslip.view", "My ESS", "View own payslips", ("hr.attendance.mark",)),
    ("hr.team.dashboard.view", "Team Management", "View the team dashboard", ("hr.attendance.view.team", "hr.management.view", "core.employee.manage")),
    ("hr.team.directory.view", "Team Management", "View the team directory", ("hr.attendance.view.team", "hr.management.view", "core.employee.manage")),
    ("hr.team.hierarchy.view", "Team Management", "View the reporting chain", ("hr.attendance.view.team", "hr.management.view", "core.employee.manage")),
    ("hr.team.employee.view", "Team Management", "View a team member", ("hr.attendance.view.team", "hr.management.view", "core.employee.manage")),
    ("hr.team.attendance.view", "Team Management", "View team attendance", ("hr.attendance.view.team", "hr.management.view", "core.employee.manage")),
    ("hr.team.leave.view", "Team Management", "View team leave", ("hr.attendance.view.team", "hr.leave.view", "hr.management.view")),
    ("hr.team.leave.approve", "Team Management", "Approve team leave", ("hr.leave.approve", "hr.leave.manage")),
    ("hr.team.regularization.view", "Team Management", "View team regularization", ("hr.attendance.view.team",)),
    ("hr.team.comp_off.view", "Team Management", "View team comp off", ("hr.attendance.view.team", "hr.management.view")),
    ("hr.team.comp_off.approve", "Team Management", "Approve team comp off", ("hr.attendance.view.team", "hr.leave.approve")),
    ("hr.team.onduty.view", "Team Management", "View team on-duty", ("hr.attendance.view.team",)),
    ("hr.team.onduty.approve", "Team Management", "Approve team on-duty", ("hr.attendance.view.team",)),
    ("hr.team.tada.view", "Team Management", "View team TA/DA", ("hr.attendance.view.team", "hr.management.view")),
    ("hr.team.tada.approve", "Team Management", "Approve team TA/DA", ("hr.attendance.view.team",)),
    ("hr.team.recruitment.view", "Team Management", "View team recruitment", ("hr.recruitment.view",)),
    ("hr.team.approvals.view", "Team Management", "View team pending approvals", ("hr.attendance.view.team", "hr.management.view", "core.employee.manage")),
    ("hr.team.reports.view", "Team Management", "View team reports", ("hr.attendance.view.team", "hr.management.view", "core.employee.manage")),
]


def main() -> None:
    engine = _engine()
    with engine.begin() as connection:
        name = connection.execute(text("SELECT DB_NAME()")).scalar()
        print(f"database {name}", flush=True)
        if name != "TrishulDev":
            raise SystemExit("Refusing to change permissions because this is not TrishulDev.")
        for code, module, description, legacy in PERMISSIONS:
            if len(module) > 30 or len(code) > 80:
                raise SystemExit(f"{code} does not fit the permission columns.")
            connection.execute(
                text(
                    """
                    INSERT INTO core.permission (code, module, description)
                    SELECT :code, :module, :description
                    WHERE NOT EXISTS (SELECT 1 FROM core.permission WHERE code = :code)
                    """
                ),
                {"code": code, "module": module, "description": description},
            )
            legacy_sql = ", ".join(f"N'{item}'" for item in legacy)
            connection.execute(
                text(
                    f"""
                    INSERT INTO core.role_permission (role_id, permission_id)
                    SELECT DISTINCT holder.role_id, created.id
                    FROM core.role_permission holder
                    JOIN core.permission legacy ON legacy.id = holder.permission_id
                        AND legacy.code IN ({legacy_sql})
                    JOIN core.permission created ON created.code = :code
                    WHERE NOT EXISTS (
                        SELECT 1 FROM core.role_permission existing
                        WHERE existing.role_id = holder.role_id AND existing.permission_id = created.id
                    )
                    """
                ),
                {"code": code},
            )
            connection.execute(
                text(
                    """
                    INSERT INTO core.role_permission (role_id, permission_id)
                    SELECT r.id, p.id
                    FROM core.role r
                    JOIN core.permission p ON p.code = :code
                    WHERE r.code = N'ADMIN'
                      AND NOT EXISTS (
                          SELECT 1 FROM core.role_permission existing
                          WHERE existing.role_id = r.id AND existing.permission_id = p.id
                      )
                    """
                ),
                {"code": code},
            )
        count = connection.execute(
            text("SELECT COUNT(*) FROM core.permission WHERE code IN (" + ", ".join(f"N'{item[0]}'" for item in PERMISSIONS) + ")")
        ).scalar()
        print(f"menu permissions present {count} of {len(PERMISSIONS)}", flush=True)


if __name__ == "__main__":
    main()
