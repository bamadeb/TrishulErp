"""GST registrations per company and the branches that invoice under each.

A company has at most one active GSTIN per state. The GSTIN is checked for format and check digit; its first two
digits give the state, and characters 3-12 must be the company's PAN when the PAN is on record. A branch invoices
under a GSTIN of its own company and state (sales invoices already take it from the branch). A GSTIN with branches
linked can't be deactivated; the number itself is never edited (deactivate it and add the right one).
"""

from collections.abc import Iterable

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.concurrency import check_row_version
from trishul_api.common.errors import ApiError, Conflict, NotFound
from trishul_api.db.models import Branch, GstinRegistration, State
from trishul_api.modules.acc.common import now, require_company, visible_company_ids
from trishul_api.modules.acc.gst_schemas import (
    GstBranchItem,
    GstBranchLink,
    GstinCreate,
    GstinItem,
    GstinUpdate,
)

_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def gstin_check_char(first14: str) -> str:
    """The 15th character of a GSTIN (the published mod-36 check)."""
    total = 0
    for i, ch in enumerate(first14):
        product = _CHARS.index(ch) * (2 if i % 2 else 1)
        total += product // 36 + product % 36
    return _CHARS[(36 - total % 36) % 36]


class GstService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    # ------------------------------------------------------------------ registrations
    def registrations(self, company_id: int) -> list[GstinItem]:
        require_company(self._db, self._actor, company_id)
        return self._items(GstinRegistration.company_id == company_id)

    def get(self, gstin_id: int) -> GstinItem:
        registration = self._require(gstin_id)
        return self._items(GstinRegistration.id == registration.id)[0]

    def create(self, data: GstinCreate) -> GstinItem:
        company = require_company(self._db, self._actor, data.company_id)
        gstin = data.gstin.upper()
        if gstin_check_char(gstin[:14]) != gstin[14]:
            raise ApiError(
                "That GSTIN's check digit is wrong; please re-check the number.", errors={"gstin": ["Invalid."]}
            )
        if company.pan and gstin[2:12] != company.pan.upper():
            raise ApiError(
                f"This GSTIN is not for PAN {company.pan.upper()} ({company.code}).",
                errors={"gstin": ["Characters 3-12 must be the company's PAN."]},
            )
        state = self._db.scalar(select(State).where(State.gst_state_code == gstin[:2]))
        if state is None:
            raise ApiError(f"No state has GST code {gstin[:2]}.", errors={"gstin": ["Unknown state code."]})
        if self._db.scalar(select(GstinRegistration.id).where(GstinRegistration.gstin == gstin)) is not None:
            raise Conflict(f"GSTIN {gstin} is already registered.", errors={"gstin": ["Already registered."]})
        self._check_one_per_state(company.id, state.id, None)
        _check_dates(data.effective_from, data.e_invoice_from)
        registration = GstinRegistration(
            company_id=company.id,
            gstin=gstin,
            state_id=state.id,
            legal_name=data.legal_name or company.legal_name,
            trade_name=data.trade_name or company.trade_name,
            address=data.address,
            registration_type=data.registration_type,
            effective_from=data.effective_from,
            e_invoice_from=data.e_invoice_from,
            is_e_invoice_enabled=data.e_invoice_from is not None,
            created_at=now(),
            created_by_user_id=self._actor.id,
        )
        self._db.add(registration)
        try:
            self._db.commit()
        except IntegrityError as exc:
            self._db.rollback()
            raise Conflict(f"GSTIN {gstin} is already registered.") from exc
        return self.get(registration.id)

    def update(self, gstin_id: int, expected_row_version: bytes, data: GstinUpdate) -> GstinItem:
        registration = self._require(gstin_id)
        check_row_version(registration.row_version, expected_row_version)
        changed = data.model_fields_set
        if "legal_name" in changed and data.legal_name:
            registration.legal_name = data.legal_name
        if "trade_name" in changed:
            registration.trade_name = data.trade_name
        if "address" in changed:
            registration.address = data.address
        if "registration_type" in changed and data.registration_type:
            registration.registration_type = data.registration_type
        if "effective_from" in changed:
            registration.effective_from = data.effective_from
        if "e_invoice_from" in changed:
            registration.e_invoice_from = data.e_invoice_from
            registration.is_e_invoice_enabled = data.e_invoice_from is not None
        _check_dates(registration.effective_from, registration.e_invoice_from)
        registration.updated_at, registration.updated_by_user_id = now(), self._actor.id
        self._db.commit()
        return self.get(registration.id)

    def deactivate(self, gstin_id: int) -> GstinItem:
        registration = self._require(gstin_id)
        if registration.is_active:
            linked = self._db.scalar(
                select(func.count()).where(Branch.gstin_registration_id == registration.id, Branch.is_active)
            )
            if linked:
                raise Conflict(f"{linked} branch(es) still invoice under {registration.gstin}; move them first.")
            registration.is_active = False
            registration.updated_at, registration.updated_by_user_id = now(), self._actor.id
            self._db.commit()
        return self.get(registration.id)

    def activate(self, gstin_id: int) -> GstinItem:
        registration = self._require(gstin_id)
        if not registration.is_active:
            self._check_one_per_state(registration.company_id, registration.state_id, registration.id)
            registration.is_active = True
            registration.updated_at, registration.updated_by_user_id = now(), self._actor.id
            self._db.commit()
        return self.get(registration.id)

    # ------------------------------------------------------------------ branches
    def branches(self, company_id: int) -> list[GstBranchItem]:
        require_company(self._db, self._actor, company_id)
        rows = self._db.execute(
            select(
                Branch.id,
                Branch.code,
                Branch.name,
                Branch.branch_type,
                Branch.state_id,
                State.name.label("state_name"),
                Branch.gstin_registration_id,
                GstinRegistration.gstin,
            )
            .join(State, State.id == Branch.state_id)
            .outerjoin(GstinRegistration, GstinRegistration.id == Branch.gstin_registration_id)
            .where(Branch.company_id == company_id, Branch.is_active)
            .order_by(Branch.name)
        ).mappings()
        return [GstBranchItem.model_validate(r) for r in rows]

    def link_branches(self, gstin_id: int, data: GstBranchLink) -> list[GstBranchItem]:
        """These branches invoice under this GSTIN from now on."""
        return self._set_branches(data.branch_ids, gstin_id)

    def unlink_branches(self, gstin_id: int, data: GstBranchLink) -> list[GstBranchItem]:
        """These branches (now under this GSTIN) no longer have a GSTIN set."""
        registration = self._require(gstin_id)
        linked = set(
            self._db.scalars(
                select(Branch.id).where(Branch.id.in_(data.branch_ids), Branch.gstin_registration_id == registration.id)
            )
        )
        if linked != set(data.branch_ids):
            raise ApiError(f"Some of these branches don't invoice under {registration.gstin}.")
        return self._set_branches(data.branch_ids, None)

    def _set_branches(self, branch_ids: list[int], gstin_id: int | None) -> list[GstBranchItem]:
        wanted = set(branch_ids)
        branches = list(self._db.scalars(select(Branch).where(Branch.id.in_(wanted), Branch.is_active)))
        visible = visible_company_ids(self._db, self._actor)
        if len(branches) != len(wanted) or any(b.company_id not in visible for b in branches):
            raise NotFound("Some branches were not found.")
        companies = {b.company_id for b in branches}
        if len(companies) > 1:
            raise ApiError("Pick branches of one company at a time.")
        company_id = companies.pop()
        registration = None
        if gstin_id is not None:
            registration = self._require(gstin_id)
            if not registration.is_active:
                raise ApiError(f"{registration.gstin} is inactive.")
            if registration.company_id != company_id:
                raise ApiError("That GSTIN belongs to another company.")
            other_state = [b.name for b in branches if b.state_id != registration.state_id]
            if other_state:
                raise ApiError(
                    f"{_names(other_state)} {'is' if len(other_state) == 1 else 'are'} in another state than "
                    f"{registration.gstin}.",
                    errors={"branchIds": ["A branch invoices under a GSTIN of its own state."]},
                )
        stamp = now()
        for branch in branches:
            branch.gstin_registration_id = registration.id if registration else None
            branch.updated_at, branch.updated_by_user_id = stamp, self._actor.id
        self._db.commit()
        return self.branches(company_id)

    # ------------------------------------------------------------------ helpers
    def _require(self, gstin_id: int) -> GstinRegistration:
        registration = self._db.get(GstinRegistration, gstin_id)
        if registration is None or registration.company_id not in visible_company_ids(self._db, self._actor):
            raise NotFound("GST registration not found.")
        return registration

    def _check_one_per_state(self, company_id: int, state_id: int, gstin_id: int | None) -> None:
        other = self._db.scalar(
            select(GstinRegistration.gstin).where(
                GstinRegistration.company_id == company_id,
                GstinRegistration.state_id == state_id,
                GstinRegistration.is_active,
                GstinRegistration.id != (gstin_id or 0),
            )
        )
        if other is not None:
            raise Conflict(f"The company already has {other} for this state; deactivate it first.")

    def _items(self, condition: object) -> list[GstinItem]:
        branches = (
            select(func.count())
            .where(Branch.gstin_registration_id == GstinRegistration.id, Branch.is_active)
            .scalar_subquery()
        )
        rows = self._db.execute(
            select(
                GstinRegistration.id,
                GstinRegistration.company_id,
                GstinRegistration.gstin,
                GstinRegistration.state_id,
                State.name.label("state_name"),
                State.gst_state_code.label("state_code"),
                GstinRegistration.legal_name,
                GstinRegistration.trade_name,
                GstinRegistration.address,
                GstinRegistration.registration_type,
                GstinRegistration.effective_from,
                GstinRegistration.e_invoice_from,
                GstinRegistration.is_active,
                branches.label("branch_count"),
                GstinRegistration.row_version,
            )
            .join(State, State.id == GstinRegistration.state_id)
            .where(condition)  # type: ignore[arg-type]
            .order_by(GstinRegistration.is_active.desc(), State.name)
        ).mappings()
        return [GstinItem.model_validate(r) for r in rows]


def _check_dates(effective_from: object, e_invoice_from: object) -> None:
    if effective_from and e_invoice_from and e_invoice_from < effective_from:  # type: ignore[operator]
        raise ApiError(
            "E-invoicing can't start before the registration.", errors={"eInvoiceFrom": ["Before effective from."]}
        )


def _names(names: Iterable[str]) -> str:
    listed = list(names)
    return ", ".join(listed[:5]) + (f" and {len(listed) - 5} more" if len(listed) > 5 else "")
