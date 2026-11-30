"""Validate TTPL leave config against live core.employee data (no hardcoded employees)."""

from __future__ import annotations

import sys
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import Session

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "src"))

from trishul_api.config import get_settings  # noqa: E402
from trishul_api.db.engine import create_db_engine  # noqa: E402
from trishul_api.secrets import create_secret_provider  # noqa: E402


def main() -> None:
    settings = get_settings()
    secrets = create_secret_provider(settings) if settings.db_secret_id else None
    engine = create_db_engine(settings, secrets)
    with Session(engine) as db:
        print("DB", db.execute(text("SELECT DB_NAME()")).scalar())
        print(
            "ACTIVE_TYPES",
            db.execute(
                text("SELECT code, is_active, is_encashable, is_paid FROM hr.leave_type ORDER BY code")
            ).all(),
        )
        print(
            "TTPL_POLICY",
            db.execute(
                text(
                    """
                    SELECT id, name, year_basis, assignment_mode, employee_type,
                           applies_during_probation, is_active
                    FROM hr.leave_policy WHERE name = N'TTPL Leave Policy'
                    """
                )
            ).one(),
        )
        print(
            "TTPL_LINES",
            db.execute(
                text(
                    """
                    SELECT t.code, l.annual_entitlement, l.carry_forward, l.carry_forward_max,
                           l.max_accumulation, l.pro_rata, l.encashment_eligible,
                           l.compensatory_basis, l.compensatory_expiry_months
                    FROM hr.leave_policy_line l
                    JOIN hr.leave_policy p ON p.id = l.leave_policy_id
                    JOIN hr.leave_type t ON t.id = l.leave_type_id
                    WHERE p.name = N'TTPL Leave Policy' AND l.is_active = 1
                    ORDER BY t.code
                    """
                )
            ).all(),
        )
        print(
            "EMP_STATUS",
            db.execute(
                text(
                    """
                    SELECT e.status, e.employee_type,
                           CASE WHEN c.employee_id IS NULL THEN 0 ELSE 1 END AS confirmed,
                           COUNT(*)
                    FROM core.employee e
                    LEFT JOIN (
                        SELECT DISTINCT employee_id
                        FROM hr.employment_history
                        WHERE event_type = N'Confirmed' AND is_active = 1
                    ) c ON c.employee_id = e.id
                    WHERE e.is_active = 1
                    GROUP BY e.status, e.employee_type,
                             CASE WHEN c.employee_id IS NULL THEN 0 ELSE 1 END
                    """
                )
            ).all(),
        )
        print(
            "DUP_ASSIGNMENTS",
            db.execute(
                text(
                    """
                    SELECT employee_id, COUNT(*) AS n
                    FROM hr.leave_policy_assignment
                    WHERE is_active = 1
                      AND (effective_to IS NULL OR effective_to >= CAST(GETDATE() AS date))
                    GROUP BY employee_id
                    HAVING COUNT(*) > 1
                    """
                )
            ).all(),
        )
        print(
            "DUP_BALANCES",
            db.execute(
                text(
                    """
                    SELECT employee_id, leave_type_id, leave_year, COUNT(*) AS n
                    FROM hr.leave_balance
                    WHERE is_active = 1
                    GROUP BY employee_id, leave_type_id, leave_year
                    HAVING COUNT(*) > 1
                    """
                )
            ).all(),
        )
        print(
            "CONFIRMED_BALANCES_FY2026",
            db.execute(
                text(
                    """
                    SELECT e.employee_code, t.code, b.leave_year, b.opening, b.accrued, b.availed, b.closing
                    FROM hr.leave_balance b
                    JOIN core.employee e ON e.id = b.employee_id
                    JOIN hr.leave_type t ON t.id = b.leave_type_id
                    WHERE b.is_active = 1 AND b.leave_year = 2026 AND t.code IN (N'AL', N'CL', N'CO')
                      AND EXISTS (
                        SELECT 1 FROM hr.employment_history h
                        WHERE h.employee_id = e.id AND h.event_type = N'Confirmed' AND h.is_active = 1
                      )
                    ORDER BY e.employee_code, t.code
                    """
                )
            ).all(),
        )
        print(
            "COUNTS",
            db.execute(
                text(
                    """
                    SELECT
                      (SELECT COUNT(*) FROM core.employee WHERE is_active = 1) AS emp,
                      (SELECT COUNT(*) FROM hr.leave_policy_assignment WHERE is_active = 1) AS asg,
                      (SELECT COUNT(*) FROM hr.leave_balance b
                         JOIN hr.leave_type t ON t.id = b.leave_type_id
                        WHERE b.is_active = 1 AND t.code IN (N'AL',N'CL',N'CO') AND b.leave_year = 2026) AS bal_2026
                    """
                )
            ).one(),
        )
    engine.dispose()


if __name__ == "__main__":
    main()
