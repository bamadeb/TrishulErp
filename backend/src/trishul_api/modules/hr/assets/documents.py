"""Files of an asset (purchase invoice, warranty card, photos) through the common document module.

Whoever may see the asset may see its files; asset managers add and remove them. Document administrators skip
those rules except `exists`, which still keeps other branches' assets from a branch-limited administrator.
"""

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.db.models import Asset
from trishul_api.modules.core.documents.registry import DocumentTarget, register_target
from trishul_api.modules.hr.assets.service import MANAGE, can_view, visibility


def _like(text: str) -> str:
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _view(db: Session, user: CurrentUser, asset_id: int) -> bool:
    row = db.get(Asset, asset_id)
    return row is not None and can_view(user, row)


def _edit(db: Session, user: CurrentUser, asset_id: int) -> bool:
    return _view(db, user, asset_id) and user.can(MANAGE)


def _exists(db: Session, user: CurrentUser, asset_id: int) -> bool:
    row = db.get(Asset, asset_id)
    if row is None or not row.is_active:
        return False
    branch_id: int | None = row.branch_id  # type: ignore[attr-defined]
    return user.branch_ids is None or (branch_id is not None and branch_id in user.branch_ids)


def _label(tag: str, description: str | None) -> str:
    return tag + (f" · {description}" if description else "")


def _labels(db: Session, ids: list[int]) -> dict[int, str]:
    rows = db.execute(select(Asset.id, Asset.asset_tag, Asset.description).where(Asset.id.in_(ids)))
    return {r.id: _label(r.asset_tag, r.description) for r in rows}


def _search(db: Session, user: CurrentUser, text: str, limit: int) -> list[tuple[int, str]]:
    statement = select(Asset.id, Asset.asset_tag, Asset.description).where(*visibility(user))
    if text:
        pattern = _like(text)
        statement = statement.where(
            or_(Asset.asset_tag.like(pattern, escape="\\"), Asset.description.like(pattern, escape="\\"))
        )
    rows = db.execute(statement.order_by(Asset.asset_tag).limit(limit))
    return [(r.id, _label(r.asset_tag, r.description)) for r in rows]


register_target(
    DocumentTarget(
        entity_type="hr.asset",
        label="Asset",
        can_view=_view,
        can_edit=_edit,
        exists=_exists,
        describe=_labels,
        search=_search,
    )
)
