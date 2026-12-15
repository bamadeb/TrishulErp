"""Allocate a company employee code inside the caller's transaction.

A preview reads the next number and does not lock or increment it. Allocation
uses UPDLOCK and HOLDLOCK on SQL Server so two creates cannot take the same number.
The caller commits or rolls back together with the employee insert.
"""

from __future__ import annotations

import re

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from trishul_api.common.errors import ApiError, NotFound
from trishul_api.db.models import Company

_PREFIX = re.compile(r"^[A-Z]{2}$")
_LIMIT = 9999


def preview_employee_code(db: Session, company_id: int) -> str:
    prefix = _prefix(db, company_id)
    last = db.execute(
        text("SELECT last_sequence_number FROM core.employee_code_sequence WHERE company_id = :company_id"),
        {"company_id": company_id},
    ).scalar()
    return _format(prefix, int(last or 0) + 1)


def allocate_employee_code(db: Session, company_id: int) -> str:
    """Reserve the next code. Rolls back with the surrounding transaction."""
    prefix = _prefix(db, company_id)
    dialect = db.get_bind().dialect.name
    if dialect == "mssql":
        number = _allocate_sqlserver(db, company_id, prefix)
    else:
        number = _allocate_sqlite(db, company_id, prefix)
    return _format(prefix, number)


def _prefix(db: Session, company_id: int) -> str:
    company = db.get(Company, company_id)
    if company is None or company.is_active is False:
        raise NotFound("Choose a valid company.")
    prefix = (company.employee_code_prefix or "").strip().upper()
    if not _PREFIX.fullmatch(prefix):
        raise ApiError(
            "Set a two-letter employee code prefix for this company before adding an employee.",
            {"companyId": ["Missing company prefix."]},
        )
    return prefix


def _format(prefix: str, number: int) -> str:
    if number < 1 or number > _LIMIT:
        raise ApiError(
            f"Employee codes for this company are exhausted at {prefix}{_LIMIT}. "
            "No further 6-character code can be issued."
        )
    return f"{prefix}{number:04d}"


def _allocate_sqlserver(db: Session, company_id: int, prefix: str) -> int:
    try:
        with db.begin_nested():
            db.execute(
                text(
                    """
                    INSERT INTO core.employee_code_sequence (company_id, employee_code_prefix, last_sequence_number, created_at)
                    SELECT :company_id, :prefix, 0, SYSUTCDATETIME()
                    WHERE NOT EXISTS (
                        SELECT 1 FROM core.employee_code_sequence WITH (UPDLOCK, HOLDLOCK) WHERE company_id = :company_id
                    )
                    """
                ),
                {"company_id": company_id, "prefix": prefix},
            )
    except IntegrityError:
        pass
    number = db.execute(
        text(
            """
            UPDATE core.employee_code_sequence WITH (UPDLOCK, HOLDLOCK)
            SET last_sequence_number = last_sequence_number + 1,
                employee_code_prefix = :prefix,
                updated_at = SYSUTCDATETIME()
            OUTPUT INSERTED.last_sequence_number
            WHERE company_id = :company_id AND last_sequence_number < :limit
            """
        ),
        {"company_id": company_id, "prefix": prefix, "limit": _LIMIT},
    ).scalar()
    if number is None:
        raise ApiError(
            f"Employee codes for this company are exhausted at {prefix}{_LIMIT}. "
            "No further 6-character code can be issued."
        )
    return int(number)


def _allocate_sqlite(db: Session, company_id: int, prefix: str) -> int:
    db.execute(
        text(
            """
            INSERT INTO core.employee_code_sequence (company_id, employee_code_prefix, last_sequence_number, created_at)
            VALUES (:company_id, :prefix, 0, CURRENT_TIMESTAMP)
            ON CONFLICT(company_id) DO NOTHING
            """
        ),
        {"company_id": company_id, "prefix": prefix},
    )
    number = db.execute(
        text(
            """
            UPDATE core.employee_code_sequence
            SET last_sequence_number = last_sequence_number + 1,
                employee_code_prefix = :prefix,
                updated_at = CURRENT_TIMESTAMP
            WHERE company_id = :company_id AND last_sequence_number < :limit
            RETURNING last_sequence_number
            """
        ),
        {"company_id": company_id, "prefix": prefix, "limit": _LIMIT},
    ).scalar()
    if number is None:
        raise ApiError(
            f"Employee codes for this company are exhausted at {prefix}{_LIMIT}. "
            "No further 6-character code can be issued."
        )
    return int(number)
