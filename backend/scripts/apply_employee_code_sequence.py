"""Add the company employee-code prefix and sequence on TrishulDev only.

Does not rewrite employee rows and does not run alembic.

    uv run --no-sync python -m scripts.apply_employee_code_sequence
"""

from __future__ import annotations

import sys
from pathlib import Path

from sqlalchemy import text

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "src"))

from scripts.apply_reporting_assignment_close import _engine  # noqa: E402


def main() -> None:
    engine = _engine()
    with engine.begin() as connection:
        name = connection.execute(text("SELECT DB_NAME()")).scalar()
        print(f"database {name}", flush=True)
        if name != "TrishulDev":
            raise SystemExit("Refusing to change the schema because this is not TrishulDev.")

        duplicates = connection.execute(
            text(
                """
                SELECT employee_code, COUNT(*) AS copies
                FROM core.employee
                GROUP BY employee_code
                HAVING COUNT(*) > 1
                """
            )
        ).all()
        if duplicates:
            listed = ", ".join(f"{row.employee_code} ({row.copies})" for row in duplicates)
            raise SystemExit(
                "Refusing to add a unique employee-code index because these codes already repeat: "
                f"{listed}. Existing rows were not changed."
            )

        connection.execute(
            text(
                """
                IF COL_LENGTH(N'core.company', N'employee_code_prefix') IS NULL
                    ALTER TABLE core.company ADD employee_code_prefix NVARCHAR(2) NULL
                """
            )
        )
        connection.execute(
            text(
                """
                IF OBJECT_ID(N'core.employee_code_sequence', N'U') IS NULL
                CREATE TABLE core.employee_code_sequence (
                    company_id BIGINT NOT NULL
                        CONSTRAINT PK_employee_code_sequence PRIMARY KEY
                        CONSTRAINT FK_employee_code_sequence_company REFERENCES core.company (id),
                    employee_code_prefix NVARCHAR(2) NOT NULL,
                    last_sequence_number INT NOT NULL
                        CONSTRAINT DF_employee_code_sequence_last DEFAULT 0,
                    created_at DATETIME2(0) NOT NULL
                        CONSTRAINT DF_employee_code_sequence_created DEFAULT SYSUTCDATETIME(),
                    updated_at DATETIME2(0) NULL
                )
                """
            )
        )
        connection.execute(
            text(
                """
                IF NOT EXISTS (
                    SELECT 1 FROM sys.indexes
                    WHERE name = N'UQ_employee_code' AND object_id = OBJECT_ID(N'core.employee')
                )
                CREATE UNIQUE INDEX UQ_employee_code ON core.employee (employee_code)
                """
            )
        )
        connection.execute(
            text(
                """
                IF NOT EXISTS (
                    SELECT 1 FROM sys.indexes
                    WHERE name = N'UQ_company_employee_code_prefix' AND object_id = OBJECT_ID(N'core.company')
                )
                CREATE UNIQUE INDEX UQ_company_employee_code_prefix
                    ON core.company (employee_code_prefix)
                    WHERE employee_code_prefix IS NOT NULL
                """
            )
        )

        target = connection.execute(
            text(
                """
                SELECT TOP 1 id, code, legal_name, employee_code_prefix
                FROM core.company
                WHERE employee_code_prefix IS NULL
                  AND (
                      code = N'TRISHUL'
                      OR legal_name = N'Trishul'
                      OR legal_name LIKE N'Trishul %'
                  )
                  AND NOT EXISTS (
                      SELECT 1 FROM core.company other WHERE other.employee_code_prefix = N'TT'
                  )
                ORDER BY CASE WHEN code = N'TRISHUL' THEN 0 ELSE 1 END, id
                """
            )
        ).first()
        if target is not None:
            connection.execute(
                text("UPDATE core.company SET employee_code_prefix = N'TT' WHERE id = :id"),
                {"id": target.id},
            )
            print(f"set prefix TT on company {target.id} {target.code} {target.legal_name}", flush=True)
        else:
            print("left company prefixes unchanged", flush=True)
    print("employee code sequence is ready", flush=True)


if __name__ == "__main__":
    main()
