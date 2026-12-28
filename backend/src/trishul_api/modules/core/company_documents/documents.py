"""Files of company documents (scans of agreements, licences, policies) through the common document module.

Whoever may see a company document may see its files; whoever may change it may add and remove them. Document
administrators (Administration > Documents) skip those rules except `exists`, so `exists` still hides confidential
documents and other branches' documents from them, and the library filter keeps their file names out of the list.
"""

from sqlalchemy import Select, or_, select
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.db.models import Attachment, CompanyDocument
from trishul_api.modules.core.company_documents.service import (
    CONFIDENTIAL,
    ENTITY_TYPE,
    can_edit,
    can_view,
    visibility,
)
from trishul_api.modules.core.documents.registry import DocumentTarget, register_target


def _like(text: str) -> str:
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _within_reach(user: CurrentUser, row: CompanyDocument) -> bool:
    """Visibility without the view permission: what a document administrator may still not see."""
    if not row.is_active:
        return False
    if row.is_confidential and not user.can(CONFIDENTIAL):
        return False
    if user.branch_ids is not None and (row.branch_id is None or row.branch_id not in user.branch_ids):
        return False
    return row.principal_id is None or user.can_see_principal(row.principal_id)


def _view(db: Session, user: CurrentUser, document_id: int) -> bool:
    row = db.get(CompanyDocument, document_id)
    return row is not None and can_view(user, row)


def _edit(db: Session, user: CurrentUser, document_id: int) -> bool:
    row = db.get(CompanyDocument, document_id)
    return row is not None and can_edit(user, row)


def _exists(db: Session, user: CurrentUser, document_id: int) -> bool:
    row = db.get(CompanyDocument, document_id)
    return row is not None and _within_reach(user, row)


def _labels(db: Session, ids: list[int]) -> dict[int, str]:
    rows = db.execute(
        select(CompanyDocument.id, CompanyDocument.title, CompanyDocument.document_number).where(
            CompanyDocument.id.in_(ids)
        )
    )
    return {r.id: r.title + (f" ({r.document_number})" if r.document_number else "") for r in rows}


def _reachable(user: CurrentUser) -> Select[int]:
    # visibility() without its view-permission meaning: the same row rules, as a subquery of ids.
    return select(CompanyDocument.id).where(*visibility(user))


def _search(db: Session, user: CurrentUser, text: str, limit: int) -> list[tuple[int, str]]:
    statement = select(CompanyDocument.id, CompanyDocument.title, CompanyDocument.document_number).where(
        CompanyDocument.id.in_(_reachable(user))
    )
    if text:
        pattern = _like(text)
        statement = statement.where(
            or_(
                CompanyDocument.title.like(pattern, escape="\\"),
                CompanyDocument.document_number.like(pattern, escape="\\"),
            )
        )
    rows = db.execute(statement.order_by(CompanyDocument.id.desc()).limit(limit))
    return [(r.id, r.title + (f" ({r.document_number})" if r.document_number else "")) for r in rows]


register_target(
    DocumentTarget(
        entity_type=ENTITY_TYPE,
        label="Company document",
        can_view=_view,
        can_edit=_edit,
        exists=_exists,
        describe=_labels,
        search=_search,
        library_filter=lambda user: Attachment.entity_id.in_(_reachable(user)),
    )
)
