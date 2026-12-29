"""Physical verification of assets (client point 12.4): walk a branch with the asset list and scan each QR label.

  start()   a round at a branch lists every asset in use registered there (expected). One open round per branch.
  scan()    a scanned or typed code (the asset tag, or a link ending in it) checks the asset: Found or Damaged. An asset
            registered at another branch is added to the round as Moved: it is here, the register says elsewhere.
            Scanning an asset twice updates its line and says so.
  mark()    set a line by hand: e.g. Not found after a search.
  close()   whatever is still unchecked becomes Not found; the round is then read-only.

The round reports what it found; it does not change the register. Moving, repairing or writing off an asset is done
on the asset itself, so every change keeps its own history.

Who may do what: hr.asset.view / .manage / .verify see rounds of the branches they work in; .verify and .manage run
them.
"""

import datetime as dt
import re
from collections import Counter
from collections.abc import Iterable, Sequence

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import AlreadyExists, ApiError, Forbidden, NotFound
from trishul_api.common.schemas import Page
from trishul_api.db.models import (
    AppUser,
    Asset,
    AssetAssignment,
    AssetCategory,
    AssetVerification,
    AssetVerificationLine,
    Branch,
    Employee,
)
from trishul_api.modules.hr.assets.schemas import (
    AssetScan,
    AssetScanResult,
    AssetVerificationClose,
    AssetVerificationDetail,
    AssetVerificationLineOut,
    AssetVerificationMark,
    AssetVerificationOut,
    AssetVerificationQuery,
    AssetVerificationStart,
    VerificationCounts,
)
from trishul_api.modules.hr.assets.service import OUT_OF_USE

VIEW = ("hr.asset.view", "hr.asset.manage", "hr.asset.verify")
RUN = ("hr.asset.verify", "hr.asset.manage")


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC).replace(tzinfo=None)


def tag_from_code(code: str) -> str:
    """The asset tag in a scanned code: the code itself, or the last part of a link or prefixed code."""
    text = code.strip()
    text = re.split(r"[/:#?=]", text.rstrip("/"))[-1] if re.search(r"[/:#?=]", text) else text
    return text.strip().upper()


def counts(lines: Iterable[AssetVerificationLine]) -> VerificationCounts:
    tally: Counter[str] = Counter()
    expected = 0
    for line in lines:
        expected += 1 if line.expected else 0
        tally[line.result or "unchecked"] += 1
    return VerificationCounts(
        expected=expected,
        found=tally["Found"],
        damaged=tally["Damaged"],
        not_found=tally["Not found"],
        moved=tally["Moved"],
        unchecked=tally["unchecked"],
    )


class AssetVerificationService:
    def __init__(self, db: Session, user: CurrentUser) -> None:
        self._db = db
        self._user = user

    # ------------------------------------------------------------------ reads
    def search(self, query: AssetVerificationQuery) -> Page[AssetVerificationOut]:
        statement = select(AssetVerification).where(AssetVerification.is_active)
        if query.branch_id:
            statement = statement.where(AssetVerification.branch_id == query.branch_id)
        if query.status:
            statement = statement.where(AssetVerification.status == query.status)
        rows = [
            r
            for r in self._db.scalars(statement.order_by(AssetVerification.started_at.desc())).all()
            if self._user.can_use_branch(r.branch_id)
        ]
        start = (query.page - 1) * query.page_size
        page = rows[start : start + query.page_size]
        return Page(items=self._outs(page), total=len(rows), page=query.page, page_size=query.page_size)

    def get(self, verification_id: int) -> AssetVerificationDetail:
        return self._detail(self._visible(verification_id))

    # ------------------------------------------------------------------ writes
    def start(self, data: AssetVerificationStart) -> AssetVerificationDetail:
        self._can_run()
        branch = self._db.get(Branch, data.branch_id)
        if branch is None or not branch.is_active:
            raise ApiError("Choose an active branch.", errors={"branchId": [f"Unknown or inactive {data.branch_id}"]})
        if not self._user.can_use_branch(branch.id):
            raise Forbidden("You may verify only the branches you work in.")
        if self._open_round(branch.id) is not None:
            raise AlreadyExists(f"A verification of {branch.name} is already open. Close it before starting another.")
        now = _now()
        round_ = AssetVerification(
            branch_id=branch.id,
            title=data.title or f"{branch.name} · {now:%b %Y}",
            status="Open",
            started_at=now,
            started_by_user_id=self._user.id,
            notes=data.notes or None,
            created_by_user_id=self._user.id,
        )
        self._db.add(round_)
        try:
            self._db.flush()
        except IntegrityError as error:
            self._db.rollback()
            raise AlreadyExists(f"A verification of {branch.name} is already open.") from error
        assets = self._db.scalars(
            select(Asset.id).where(
                Asset.is_active,
                Asset.branch_id == branch.id,  # type: ignore[attr-defined]
                Asset.status.not_in(OUT_OF_USE),
            )
        ).all()
        for asset_id in assets:
            self._db.add(
                AssetVerificationLine(
                    asset_verification_id=round_.id, asset_id=asset_id, expected=True, created_by_user_id=self._user.id
                )
            )
        self._db.commit()
        self._db.refresh(round_)
        return self._detail(round_)

    def scan(self, verification_id: int, data: AssetScan) -> AssetScanResult:
        round_ = self._open(verification_id)
        tag = tag_from_code(data.code)
        asset = self._db.scalars(select(Asset).where(Asset.asset_tag == tag, Asset.is_active)).first()
        if asset is None:
            raise ApiError(f"No asset has the tag {tag}.", errors={"code": ["Not in the asset register."]})
        if asset.status in OUT_OF_USE:
            raise ApiError(
                f"{tag} is {asset.status.lower()} in the register. Check it, and correct the register if it is in use.",
                errors={"code": [f"{asset.status} asset."]},
            )
        line = self._db.scalars(
            select(AssetVerificationLine).where(
                AssetVerificationLine.asset_verification_id == round_.id, AssetVerificationLine.asset_id == asset.id
            )
        ).first()
        already = line is not None and line.result is not None
        registered_here = asset.branch_id == round_.branch_id  # type: ignore[attr-defined]
        if line is None:
            line = AssetVerificationLine(
                asset_verification_id=round_.id,
                asset_id=asset.id,
                expected=registered_here,
                created_by_user_id=self._user.id,
            )
            self._db.add(line)
        line.result = data.result if registered_here else "Moved"
        line.checked_at = _now()
        line.checked_by_user_id = self._user.id
        line.latitude = data.latitude
        line.longitude = data.longitude
        line.note = data.note or line.note
        line.updated_at = _now()
        line.updated_by_user_id = self._user.id
        self._db.commit()
        self._db.refresh(line)

        out = self._line_outs([line])[0]
        name = f"{asset.asset_tag}" + (f" {asset.description}" if asset.description else "")
        if not registered_here:
            message = (
                f"{name}: registered at {out.registered_branch_name or 'another branch'}, found here. Marked Moved."
            )
        elif already:
            message = f"{name}: checked again, now {line.result}."
        else:
            message = f"{name}: {line.result.lower() if line.result else 'checked'}."
        all_lines = self._lines(round_.id)
        return AssetScanResult(line=out, counts=counts(all_lines), message=message, already_checked=already)

    def mark(self, line_id: int, data: AssetVerificationMark) -> AssetVerificationLineOut:
        line = self._db.get(AssetVerificationLine, line_id)
        if line is None:
            raise NotFound("Line not found.")
        round_ = self._open(line.asset_verification_id)
        asset = self._db.get(Asset, line.asset_id)
        registered_here = asset is not None and asset.branch_id == round_.branch_id  # type: ignore[attr-defined]
        if data.result == "Moved" and registered_here:
            raise ApiError("This asset is registered at this branch, so it can't be Moved here.")
        if data.result != "Moved" and not line.expected and not registered_here:
            raise ApiError("This asset is registered at another branch: it stays Moved in this round.")
        line.result = data.result
        line.checked_at = _now()
        line.checked_by_user_id = self._user.id
        line.note = data.note or line.note
        line.updated_at = _now()
        line.updated_by_user_id = self._user.id
        self._db.commit()
        self._db.refresh(line)
        return self._line_outs([line])[0]

    def close(self, verification_id: int, data: AssetVerificationClose) -> AssetVerificationDetail:
        round_ = self._open(verification_id)
        now = _now()
        for line in self._lines(round_.id):
            if line.result is None:
                line.result = "Not found"
                line.note = line.note or "Not checked by the end of the round"
                line.updated_at = now
                line.updated_by_user_id = self._user.id
        round_.status = "Closed"
        round_.closed_at = now
        round_.closed_by_user_id = self._user.id
        if data.notes:
            round_.notes = data.notes
        round_.updated_at = now
        round_.updated_by_user_id = self._user.id
        self._db.commit()
        self._db.refresh(round_)
        return self._detail(round_)

    # ------------------------------------------------------------------ helpers
    def _can_run(self) -> None:
        if not self._user.can(*RUN):
            raise Forbidden("You may not run asset verifications.")

    def _visible(self, verification_id: int) -> AssetVerification:
        row = self._db.get(AssetVerification, verification_id)
        if row is None or not row.is_active or not self._user.can_use_branch(row.branch_id):
            raise NotFound("Verification not found.")
        return row

    def _open(self, verification_id: int) -> AssetVerification:
        self._can_run()
        row = self._visible(verification_id)
        if row.status != "Open":
            raise ApiError("This verification is closed.")
        return row

    def _open_round(self, branch_id: int) -> int | None:
        return self._db.scalar(
            select(AssetVerification.id).where(
                AssetVerification.branch_id == branch_id,
                AssetVerification.status == "Open",
                AssetVerification.is_active,
            )
        )

    def _lines(self, verification_id: int) -> Sequence[AssetVerificationLine]:
        return self._db.scalars(
            select(AssetVerificationLine).where(AssetVerificationLine.asset_verification_id == verification_id)
        ).all()

    def _outs(self, rows: Sequence[AssetVerification]) -> list[AssetVerificationOut]:
        branches = self._branch_names(r.branch_id for r in rows)
        users = self._user_names({u for r in rows for u in (r.started_by_user_id, r.closed_by_user_id) if u})
        out = []
        for r in rows:
            out.append(
                AssetVerificationOut(
                    id=r.id,
                    branch_id=r.branch_id,
                    branch_name=branches.get(r.branch_id, ""),
                    title=r.title,
                    status=r.status,
                    started_at=r.started_at,
                    started_by_name=users.get(r.started_by_user_id),
                    closed_at=r.closed_at,
                    closed_by_name=users.get(r.closed_by_user_id) if r.closed_by_user_id else None,
                    notes=r.notes,
                    counts=counts(self._lines(r.id)),
                    row_version=r.row_version,
                )
            )
        return out

    def _detail(self, row: AssetVerification) -> AssetVerificationDetail:
        lines = self._lines(row.id)
        order = {None: 0, "Moved": 1, "Damaged": 2, "Not found": 3, "Found": 4}
        outs = sorted(self._line_outs(lines), key=lambda line: (order.get(line.result, 5), line.asset_tag))
        return AssetVerificationDetail(
            **dict(self._outs([row])[0]),
            lines=outs,
            can_scan=row.status == "Open" and self._user.can(*RUN),
        )

    def _line_outs(self, lines: Sequence[AssetVerificationLine]) -> list[AssetVerificationLineOut]:
        if not lines:
            return []
        asset_ids = sorted({line.asset_id for line in lines})
        assets = {a.id: a for a in self._db.scalars(select(Asset).where(Asset.id.in_(asset_ids))).all()}
        categories = dict(
            self._db.execute(
                select(AssetCategory.id, AssetCategory.name).where(
                    AssetCategory.id.in_({a.asset_category_id for a in assets.values() if a.asset_category_id} or {0})  # type: ignore[attr-defined]
                )
            ).all()
        )
        branches = self._branch_names(a.branch_id for a in assets.values())  # type: ignore[attr-defined]
        holders = {
            r.asset_id: " ".join(p for p in (r.first_name, r.last_name) if p) or r.employee_code
            for r in self._db.execute(
                select(AssetAssignment.asset_id, Employee.first_name, Employee.last_name, Employee.employee_code)
                .join(Employee, Employee.id == AssetAssignment.employee_id)
                .where(
                    AssetAssignment.asset_id.in_(asset_ids),
                    AssetAssignment.returned_on.is_(None),
                    AssetAssignment.is_active,
                )
            ).all()
        }
        users = self._user_names({line.checked_by_user_id for line in lines if line.checked_by_user_id})
        out = []
        for line in lines:
            asset = assets[line.asset_id]
            out.append(
                AssetVerificationLineOut(
                    id=line.id,
                    asset_id=asset.id,
                    asset_tag=asset.asset_tag,
                    description=asset.description,
                    category_name=categories.get(asset.asset_category_id),  # type: ignore[attr-defined]
                    registered_branch_name=branches.get(asset.branch_id),  # type: ignore[attr-defined]
                    location_text=asset.location_text,  # type: ignore[attr-defined]
                    holder_name=holders.get(asset.id),
                    expected=line.expected,
                    result=line.result,
                    checked_at=line.checked_at,
                    checked_by_name=users.get(line.checked_by_user_id) if line.checked_by_user_id else None,
                    note=line.note,
                )
            )
        return out

    def _branch_names(self, ids: Iterable[int | None]) -> dict[int, str]:
        wanted = {i for i in ids if i is not None} or {0}
        return dict(self._db.execute(select(Branch.id, Branch.name).where(Branch.id.in_(wanted))).all())

    def _user_names(self, ids: set[int]) -> dict[int, str]:
        if not ids:
            return {}
        rows = self._db.execute(
            select(AppUser.id, AppUser.username, Employee.first_name, Employee.last_name)
            .outerjoin(Employee, Employee.id == AppUser.employee_id)
            .where(AppUser.id.in_(ids))
        ).all()
        return {r.id: " ".join(p for p in (r.first_name, r.last_name) if p) or r.username for r in rows}
