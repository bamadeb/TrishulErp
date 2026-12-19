"""SQL conditions for the branch and brand a request may see."""

from sqlalchemy import ColumnElement
from sqlalchemy.orm import InstrumentedAttribute

from trishul_api.auth import RequestScope


def scope_conditions(
    scope: RequestScope,
    branch_column: InstrumentedAttribute[int] | None,
    principal_column: InstrumentedAttribute[int] | None,
) -> list[ColumnElement[bool]]:
    """WHERE conditions for the selected branch and brand. With none selected, every branch and brand the
    user may see, never all of them: row-level security is not switched on in the database, so this is
    what keeps one branch's or brand's calls from another."""
    conditions: list[ColumnElement[bool]] = []
    if branch_column is not None:
        if scope.branch_id is not None:
            conditions.append(branch_column == scope.branch_id)
        elif scope.allowed_branch_ids is not None:
            conditions.append(branch_column.in_(sorted(scope.allowed_branch_ids) or [0]))
    if principal_column is not None:
        if scope.principal_id is not None:
            conditions.append(principal_column == scope.principal_id)
        elif scope.allowed_principal_ids is not None:
            conditions.append(principal_column.in_(sorted(scope.allowed_principal_ids) or [0]))
    return conditions


def scope_allows(scope: RequestScope, branch_id: int, principal_id: int) -> bool:
    """A record of this branch and brand is one the request may see (the selected ones, or the user's)."""
    if scope.branch_id is not None and branch_id != scope.branch_id:
        return False
    if scope.allowed_branch_ids is not None and branch_id not in scope.allowed_branch_ids:
        return False
    if scope.principal_id is not None and principal_id != scope.principal_id:
        return False
    return scope.allowed_principal_ids is None or principal_id in scope.allowed_principal_ids
