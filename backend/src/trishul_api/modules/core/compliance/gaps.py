"""Which required documents are missing: the rules (core.document_requirement) against the register.

A rule names a document type and narrows who must hold it. Its targets follow what the type belongs to:

  Company    every company that owns an active branch (or the rule's company)
  Region     every active region (or the rule's region)
  Branch     every active branch, warehouse, service point or head office, narrowed by company, region, branch
             type and premises tenure (a Rented rule only reaches branches recorded as rented)
  Principal  every brand some outlet deals in (core.branch_principal); with per_outlet, every outlet of the brand
             separately (one dealership agreement per outlet)

A target is covered by a live document of the type that is Active or Due for renewal. Otherwise it is a gap:
Not yet valid (only a document that starts later), Expired (only expired ones) or Missing (none). An approved
exemption that has not lapsed takes the target out. Nothing here is stored: the gaps are worked out when asked,
so they never go stale. Visibility (who may see which gaps) is the caller's business.
"""

import datetime as dt
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Literal

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from trishul_api.db.models import (
    Branch,
    BranchPrincipal,
    Company,
    CompanyDocument,
    DocumentExemption,
    DocumentRequirement,
    DocumentType,
    Principal,
    Region,
)
from trishul_api.modules.core.company_documents.service import document_status, renewal_due

TargetKind = Literal["Company", "Region", "Branch", "Principal"]
GapState = Literal["Missing", "Expired", "Not yet valid"]
TargetState = Literal["Covered", "Exempt", "Missing", "Expired", "Not yet valid"]


@dataclass(frozen=True)
class Target:
    kind: TargetKind
    key: str
    label: str
    company_id: int | None
    region_id: int | None = None
    branch_id: int | None = None
    principal_id: int | None = None


@dataclass
class TargetResult:
    """One rule at one target: covered, exempt or a gap, with what the register holds for it."""

    requirement: DocumentRequirement
    document_type: DocumentType
    target: Target
    state: TargetState
    document_id: int | None = None
    """The covering document, or the latest one (expired or upcoming) for a gap."""
    document_expiry: dt.date | None = None
    document_confidential: bool = False
    due_for_renewal: bool = False
    exemption_id: int | None = None
    exemption_status: str | None = None

    @property
    def is_gap(self) -> bool:
        return self.state in ("Missing", "Expired", "Not yet valid")


@dataclass
class _Doc:
    id: int
    company_id: int
    region_id: int | None
    branch_id: int | None
    principal_id: int | None
    status: str
    valid_from: dt.date | None
    expiry: dt.date | None
    confidential: bool


@dataclass
class _Data:
    companies: dict[int, str] = field(default_factory=dict)
    company_ids_with_branches: set[int] = field(default_factory=set)
    regions: dict[int, str] = field(default_factory=dict)
    branches: list[Branch] = field(default_factory=list)
    principals: dict[int, str] = field(default_factory=dict)
    outlets: list[tuple[int, int]] = field(default_factory=list)  # (principal_id, branch_id)


def target_key(
    kind: TargetKind,
    *,
    company_id: int | None = None,
    region_id: int | None = None,
    branch_id: int | None = None,
    principal_id: int | None = None,
) -> str:
    if kind == "Company":
        return f"C:{company_id}"
    if kind == "Region":
        return f"R:{region_id}"
    if kind == "Branch":
        return f"B:{branch_id}"
    return f"P:{principal_id}" + (f":B:{branch_id}" if branch_id is not None else "")


class ComplianceCheck:
    """Evaluates rules against the register for one day. Load once, then ask for any number of rules."""

    def __init__(self, db: Session, today: dt.date | None = None) -> None:
        self._db = db
        self._today = today or dt.date.today()
        self._data: _Data | None = None

    # ------------------------------------------------------------------ public
    def results(self, requirements: Iterable[DocumentRequirement] | None = None) -> list[TargetResult]:
        """Every (rule, target) of the given active rules (default: all active rules of active types)."""
        rules = list(requirements) if requirements is not None else self._active_rules()
        if not rules:
            return []
        types = {
            t.id: t
            for t in self._db.scalars(
                select(DocumentType).where(DocumentType.id.in_({r.document_type_id for r in rules}))
            ).all()
        }
        docs = self._documents(types.keys())
        exemptions = self._exemptions([r.id for r in rules])
        data = self._load()
        out: list[TargetResult] = []
        for rule in rules:
            kind = types.get(rule.document_type_id)
            if kind is None or not kind.is_active or kind.applies_to == "Asset":
                continue
            for target in self.targets(rule, kind, data):
                out.append(self._judge(rule, kind, target, docs[kind.id], exemptions.get((rule.id, target.key), [])))
        return out

    def targets(self, rule: DocumentRequirement, kind: DocumentType, data: _Data | None = None) -> list[Target]:
        d = data or self._load()
        applies = kind.applies_to
        if applies == "Company":
            ids = sorted(d.company_ids_with_branches if rule.company_id is None else {rule.company_id})
            return [
                Target("Company", target_key("Company", company_id=i), d.companies.get(i, f"Company {i}"), i)
                for i in ids
                if i in d.companies
            ]
        if applies == "Region":
            ids = sorted(d.regions if rule.region_id is None else {rule.region_id} & d.regions.keys())
            return [
                Target("Region", target_key("Region", region_id=i), d.regions[i], rule.company_id, region_id=i)
                for i in ids
            ]
        if applies == "Branch":
            return [
                Target(
                    "Branch",
                    target_key("Branch", branch_id=b.id),
                    b.name,
                    b.company_id,
                    region_id=b.region_id,
                    branch_id=b.id,
                )
                for b in d.branches
                if self._branch_matches(rule, b)
            ]
        if applies == "Principal":
            if rule.per_outlet:
                branches = {b.id: b for b in d.branches}
                out = []
                for principal_id, branch_id in d.outlets:
                    branch = branches.get(branch_id)
                    if branch is None or principal_id not in d.principals:
                        continue
                    if rule.principal_id is not None and principal_id != rule.principal_id:
                        continue
                    if not self._branch_matches(rule, branch):
                        continue
                    out.append(
                        Target(
                            "Principal",
                            target_key("Principal", principal_id=principal_id, branch_id=branch_id),
                            f"{d.principals[principal_id]} · {branch.name}",
                            branch.company_id,
                            region_id=branch.region_id,
                            branch_id=branch_id,
                            principal_id=principal_id,
                        )
                    )
                return out
            handled = {p for p, _ in d.outlets}
            ids = sorted(
                handled & d.principals.keys()
                if rule.principal_id is None
                else {rule.principal_id} & d.principals.keys()
            )
            return [
                Target(
                    "Principal",
                    target_key("Principal", principal_id=i),
                    d.principals[i],
                    rule.company_id,
                    principal_id=i,
                )
                for i in ids
            ]
        return []

    # ------------------------------------------------------------------ judging
    def _judge(
        self,
        rule: DocumentRequirement,
        kind: DocumentType,
        target: Target,
        docs: list[_Doc],
        exemptions: list[DocumentExemption],
    ) -> TargetResult:
        mine = [d for d in docs if self._covers(rule, target, d)]
        current = [d for d in mine if d.status in ("Active", "Due for renewal")]
        result = TargetResult(rule, kind, target, "Missing")
        approved = next(
            (
                e
                for e in exemptions
                if e.status == "Approved" and (e.valid_until is None or e.valid_until >= self._today)
            ),
            None,
        )
        pending = next((e for e in exemptions if e.status == "Pending"), None)
        if current:
            best = max(current, key=lambda d: (d.expiry is None, d.expiry or dt.date.min))
            result.state = "Covered"
            result.due_for_renewal = all(d.status == "Due for renewal" for d in current)
            self._attach(result, best)
        elif approved is not None:
            result.state = "Exempt"
            result.exemption_id, result.exemption_status = approved.id, approved.status
        else:
            upcoming = [d for d in mine if d.status == "Upcoming"]
            expired = [d for d in mine if d.status == "Expired"]
            if upcoming:
                result.state = "Not yet valid"
                self._attach(result, min(upcoming, key=lambda d: d.valid_from or dt.date.max))
            elif expired:
                result.state = "Expired"
                self._attach(result, max(expired, key=lambda d: d.expiry or dt.date.min))
            if pending is not None:
                result.exemption_id, result.exemption_status = pending.id, pending.status
        return result

    @staticmethod
    def _attach(result: TargetResult, doc: _Doc) -> None:
        result.document_id = doc.id
        result.document_expiry = doc.expiry
        result.document_confidential = doc.confidential

    @staticmethod
    def _covers(rule: DocumentRequirement, target: Target, doc: _Doc) -> bool:
        if target.kind == "Company":
            return doc.company_id == target.company_id
        if target.kind == "Region":
            return doc.region_id == target.region_id
        if target.kind == "Branch":
            return doc.branch_id == target.branch_id
        if doc.principal_id != target.principal_id:
            return False
        if target.branch_id is not None:  # per outlet
            return doc.branch_id == target.branch_id
        return rule.company_id is None or doc.company_id == rule.company_id

    @staticmethod
    def _branch_matches(rule: DocumentRequirement, branch: Branch) -> bool:
        if rule.company_id is not None and branch.company_id != rule.company_id:
            return False
        if rule.region_id is not None and branch.region_id != rule.region_id:
            return False
        if rule.branch_type is not None and branch.branch_type != rule.branch_type:
            return False
        tenure = getattr(branch, "premises_tenure", None)
        return rule.premises_tenure is None or tenure == rule.premises_tenure

    # ------------------------------------------------------------------ loading
    def _active_rules(self) -> list[DocumentRequirement]:
        return list(
            self._db.scalars(
                select(DocumentRequirement)
                .join(DocumentType, DocumentType.id == DocumentRequirement.document_type_id)
                .where(DocumentRequirement.is_active, DocumentType.is_active)
                .order_by(DocumentRequirement.id)
            ).all()
        )

    def _documents(self, type_ids: Iterable[int]) -> dict[int, list[_Doc]]:
        ids = sorted(set(type_ids)) or [0]
        rows = self._db.execute(
            select(CompanyDocument, DocumentType.reminder_days)
            .join(DocumentType, DocumentType.id == CompanyDocument.document_type_id)
            .where(CompanyDocument.is_active, CompanyDocument.document_type_id.in_(ids))
        ).all()
        superseded = {
            i
            for i in self._db.scalars(
                select(CompanyDocument.supersedes_document_id).where(
                    CompanyDocument.is_active, CompanyDocument.supersedes_document_id.is_not(None)
                )
            ).all()
            if i is not None
        }
        out: dict[int, list[_Doc]] = defaultdict(list)
        for doc, reminder in rows:
            if doc.id in superseded:
                continue
            due = renewal_due(doc.expiry_date, doc.renewal_due_date, reminder)
            status = document_status(doc.valid_from, doc.expiry_date, due, False, self._today)
            out[doc.document_type_id].append(
                _Doc(
                    doc.id,
                    doc.company_id,
                    doc.region_id,
                    doc.branch_id,
                    doc.principal_id,
                    status,
                    doc.valid_from,
                    doc.expiry_date,
                    doc.is_confidential,
                )
            )
        return out

    def _exemptions(self, rule_ids: list[int]) -> dict[tuple[int, str], list[DocumentExemption]]:
        rows = self._db.scalars(
            select(DocumentExemption).where(
                DocumentExemption.is_active,
                DocumentExemption.status.in_(("Pending", "Approved")),
                DocumentExemption.document_requirement_id.in_(rule_ids or [0]),
            )
        ).all()
        out: dict[tuple[int, str], list[DocumentExemption]] = defaultdict(list)
        for e in rows:
            out[(e.document_requirement_id, e.target_key)].append(e)
        return out

    def _load(self) -> _Data:
        if self._data is None:
            d = _Data()
            # Fetch each result whole before the next query: SQL Server allows one open result per connection.
            d.companies = dict(self._db.execute(select(Company.id, Company.legal_name).where(Company.is_active)).all())
            d.regions = dict(self._db.execute(select(Region.id, Region.name).where(Region.is_active)).all())
            d.branches = list(self._db.scalars(select(Branch).where(Branch.is_active).order_by(Branch.name)).all())
            d.company_ids_with_branches = {b.company_id for b in d.branches}
            d.principals = dict(self._db.execute(select(Principal.id, Principal.name).where(Principal.is_active)).all())
            d.outlets = [
                (r.principal_id, r.branch_id)
                for r in self._db.execute(
                    select(BranchPrincipal.principal_id, BranchPrincipal.branch_id).where(
                        BranchPrincipal.is_active,
                        or_(BranchPrincipal.valid_to.is_(None), BranchPrincipal.valid_to >= self._today),
                    )
                ).all()
            ]
            self._data = d
        return self._data


__all__ = ["ComplianceCheck", "GapState", "Target", "TargetKind", "TargetResult", "TargetState", "target_key"]
