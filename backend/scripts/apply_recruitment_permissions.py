"""Put recruitment permissions in their own Role & Permission category on TrishulDev.

Does not delete permissions or role grants. Does not run alembic.

    uv run --no-sync python -m scripts.apply_recruitment_permissions
"""

from __future__ import annotations

import sys
from pathlib import Path

from sqlalchemy import text

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "src"))

from scripts.apply_reporting_assignment_close import _engine  # noqa: E402

MODULE = "Recruitment Management"

# Existing codes leave the HR card. The code itself does not change.
MOVE = (
    "hr.recruitment.view",
    "hr.recruitment.create",
    "hr.recruitment.edit",
    "hr.recruitment.cancel",
    "hr.recruitment.submit",
    "hr.recruitment.approve",
    "hr.recruitment.reject",
    "hr.recruitment.assign",
    "hr.recruitment.export",
    "hr.recruitment.configure",
    "hr.recruitment.salary",
    "hr.recruitment.report.view",
    "hr.manpower.view",
    "hr.manpower.manage",
    "hr.job_requisition.view",
    "hr.job_requisition.manage",
    "hr.job_posting.view",
    "hr.job_posting.manage",
    "hr.candidate.view",
    "hr.candidate.manage",
    "hr.interview.view",
    "hr.interview.manage",
    "hr.offer.view",
    "hr.offer.manage",
    "hr.prejoining.view",
    "hr.prejoining.manage",
    "hr.onboarding.view",
    "hr.onboarding.manage",
)

DESCRIPTIONS = {
    "hr.manpower.view": "View manpower plans",
    "hr.manpower.manage": "Create and edit manpower plans",
    "hr.candidate.view": "View candidates",
    "hr.recruitment.view": "View recruitment records",
    "hr.recruitment.dashboard.view": "View recruitment dashboard",
}

# code, description, roles that already hold one of these receive the new code
NEW = (
    ("hr.recruitment.dashboard.view", "View recruitment dashboard", ("hr.recruitment.view",)),
    ("hr.manpower.request.view", "View manpower requests", ("hr.manpower.view",)),
    ("hr.manpower.request.manage", "Create and edit manpower requests", ("hr.manpower.manage",)),
    ("hr.candidate.screen.view", "View candidate screening", ("hr.candidate.view",)),
    ("hr.candidate.screen.manage", "Screen and shortlist candidates", ("hr.candidate.manage",)),
    ("hr.interview.feedback", "Submit interview feedback", ("hr.interview.manage", "hr.recruitment.edit")),
    ("hr.selection.view", "View candidate selection", ("hr.recruitment.view",)),
    ("hr.selection.manage", "Record candidate selection", ("hr.recruitment.edit",)),
    ("hr.background.view", "View background verification", ("hr.prejoining.view",)),
    ("hr.background.manage", "Update background verification", ("hr.prejoining.manage", "hr.recruitment.edit")),
    ("hr.induction.view", "View induction", ("hr.onboarding.view",)),
    ("hr.induction.manage", "Update induction", ("hr.onboarding.manage",)),
)

ROLES = (
    ("HR_MANAGER", "HR Manager", "Full recruitment administration, without changing other HR permissions."),
    ("HR_RECRUITER", "HR Recruiter", "Day-to-day hiring: requisitions, candidates, screening, interviews and offers."),
    ("HR_EXECUTIVE", "HR Executive", "Screening support, background verification, pre-joining, onboarding and induction."),
    ("INTERVIEW_PANEL", "Interview Panel", "See assigned interviews and submit feedback."),
)

# Extra grants on top of what legacy copying already gave HR, HR Admin and Admin.
ROLE_GRANTS = {
    "HOD": (
        "hr.recruitment.dashboard.view",
        "hr.manpower.view",
        "hr.manpower.request.view",
        "hr.manpower.request.manage",
        "hr.recruitment.submit",
        "hr.recruitment.approve",
        "hr.recruitment.reject",
        "hr.job_requisition.view",
        "hr.interview.view",
    ),
    "HR_MANAGER": (),  # filled with every recruitment-category code after the move
    "HR_RECRUITER": (
        "hr.recruitment.dashboard.view",
        "hr.manpower.view",
        "hr.manpower.request.view",
        "hr.job_requisition.view",
        "hr.job_requisition.manage",
        "hr.job_posting.view",
        "hr.job_posting.manage",
        "hr.candidate.view",
        "hr.candidate.manage",
        "hr.candidate.screen.view",
        "hr.candidate.screen.manage",
        "hr.interview.view",
        "hr.interview.manage",
        "hr.interview.feedback",
        "hr.selection.view",
        "hr.selection.manage",
        "hr.offer.view",
        "hr.offer.manage",
        "hr.prejoining.view",
        "hr.onboarding.view",
        "hr.recruitment.view",
        "hr.recruitment.create",
        "hr.recruitment.edit",
        "hr.recruitment.submit",
        "hr.recruitment.export",
    ),
    "HR_EXECUTIVE": (
        "hr.recruitment.dashboard.view",
        "hr.candidate.view",
        "hr.candidate.screen.view",
        "hr.candidate.screen.manage",
        "hr.interview.view",
        "hr.background.view",
        "hr.background.manage",
        "hr.prejoining.view",
        "hr.prejoining.manage",
        "hr.onboarding.view",
        "hr.onboarding.manage",
        "hr.induction.view",
        "hr.induction.manage",
        "hr.offer.view",
        "hr.recruitment.view",
        "hr.recruitment.edit",
    ),
    "INTERVIEW_PANEL": (
        "hr.interview.view",
        "hr.interview.feedback",
    ),
}


def _grant(connection, role_code: str, permission_code: str) -> None:
    connection.execute(
        text(
            """
            INSERT INTO core.role_permission (role_id, permission_id)
            SELECT r.id, p.id
            FROM core.role r
            JOIN core.permission p ON p.code = :permission_code
            WHERE r.code = :role_code
              AND NOT EXISTS (
                  SELECT 1 FROM core.role_permission existing
                  WHERE existing.role_id = r.id AND existing.permission_id = p.id
              )
            """
        ),
        {"role_code": role_code, "permission_code": permission_code},
    )


def main() -> None:
    if len(MODULE) > 30:
        raise SystemExit("Recruitment Management does not fit core.permission.module.")
    engine = _engine()
    with engine.begin() as connection:
        name = connection.execute(text("SELECT DB_NAME()")).scalar()
        print(f"database {name}", flush=True)
        if name != "TrishulDev":
            raise SystemExit("Refusing to change permissions because this is not TrishulDev.")

        connection.execute(text("ALTER TABLE core.permission ALTER COLUMN module NVARCHAR(30) NOT NULL"))
        codes = ", ".join(f"N'{code}'" for code in MOVE)
        connection.execute(text(f"UPDATE core.permission SET module = N'{MODULE}' WHERE code IN ({codes})"))
        for code, description in DESCRIPTIONS.items():
            connection.execute(
                text("UPDATE core.permission SET description = :description WHERE code = :code"),
                {"code": code, "description": description},
            )
        for code, description, legacy in NEW:
            if len(code) > 80 or len(description) > 300:
                raise SystemExit(f"{code} does not fit the permission columns.")
            connection.execute(
                text(
                    """
                    INSERT INTO core.permission (code, module, description)
                    SELECT :code, :module, :description
                    WHERE NOT EXISTS (SELECT 1 FROM core.permission WHERE code = :code)
                    """
                ),
                {"code": code, "module": MODULE, "description": description},
            )
            connection.execute(
                text("UPDATE core.permission SET module = :module, description = :description WHERE code = :code"),
                {"code": code, "module": MODULE, "description": description},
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
            _grant(connection, "ADMIN", code)

        for code, role_name, description in ROLES:
            connection.execute(
                text(
                    """
                    INSERT INTO core.role (code, name, description, is_system, is_active)
                    SELECT :code, :name, :description, 0, 1
                    WHERE NOT EXISTS (SELECT 1 FROM core.role WHERE code = :code)
                    """
                ),
                {"code": code, "name": role_name, "description": description},
            )

        category = [row[0] for row in connection.execute(text("SELECT code FROM core.permission WHERE module = :module"), {"module": MODULE})]
        for permission_code in category:
            _grant(connection, "HR_MANAGER", permission_code)
        for role_code, permission_codes in ROLE_GRANTS.items():
            for permission_code in permission_codes:
                _grant(connection, role_code, permission_code)

        count = connection.execute(
            text("SELECT COUNT(*) FROM core.permission WHERE module = :module"),
            {"module": MODULE},
        ).scalar()
        print(f"recruitment category permissions {count}", flush=True)


if __name__ == "__main__":
    main()
