"""Document compliance (client point 12.2): the rules, the missing documents they reveal, the dashboard, and
exemptions ("not applicable here").

Who may do what
  * core.compliance.view        the dashboard and the missing-documents list
  * core.compliance.configure   the rules, and approving or rejecting exemptions (also sees everything .view does)
  * core.company_document.manage  asks for an exemption (and adds the missing documents themselves)
Visibility follows the documents: a branch-limited user sees the gaps of their branches only; gaps of the company,
a region or a brand as a whole are for users who work in every branch. Row-level security is off in the database.
"""

import datetime as dt
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.concurrency import check_row_version
from trishul_api.common.errors import AlreadyExists, ApiError, Forbidden, NotFound
from trishul_api.common.schemas import Page
from trishul_api.db.models import (
    AppUser,
    Branch,
    Company,
    DocumentExemption,
    DocumentRequirement,
    DocumentType,
    Employee,
    Principal,
    Region,
)
from trishul_api.modules.core.company_documents.schemas import CompanyDocumentListItem, CompanyDocumentQuery
from trishul_api.modules.core.company_documents.service import CONFIDENTIAL, CompanyDocumentService
from trishul_api.modules.core.company_documents.service import MANAGE as DOCUMENT_MANAGE
from trishul_api.modules.core.compliance.gaps import ComplianceCheck, Target, TargetResult
from trishul_api.modules.core.compliance.schemas import (
    ComplianceBranchRow,
    ComplianceCounts,
    ComplianceGap,
    ComplianceGapQuery,
    ComplianceGroupRow,
    ComplianceSummary,
    ComplianceTask,
    DocumentRequirementIn,
    DocumentRequirementOut,
    ExemptionDecision,
    ExemptionOut,
    ExemptionQuery,
    ExemptionRequest,
)

VIEW = ("core.compliance.view", "core.compliance.configure")
CONFIGURE = "core.compliance.configure"

_GAP_ORDER = {"Missing": 0, "Expired": 1, "Not yet valid": 2}


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC).replace(tzinfo=None)


def _person(first: str | None, last: str | None, code: str) -> str:
    return f"{' '.join(p for p in (first, last) if p) or code} ({code})"


def can_see_target(user: CurrentUser, target: Target) -> bool:
    if target.principal_id is not None and not user.can_see_principal(target.principal_id):
        return False
    if target.branch_id is not None:
        return user.can_use_branch(target.branch_id)
    return user.branch_ids is None


class ComplianceService:
    def __init__(self, db: Session, user: CurrentUser, today: dt.date | None = None) -> None:
        self._db = db
        self._user = user
        self._today = today or dt.date.today()

    # ================================================================== rules
    def rules(self) -> list[DocumentRequirementOut]:
        rows = self._db.scalars(select(DocumentRequirement).order_by(DocumentRequirement.id)).all()
        live = [r for r in rows if r.is_active]
        results = [
            r for r in ComplianceCheck(self._db, self._today).results(live) if can_see_target(self._user, r.target)
        ]
        tally: dict[int, Counter[str]] = defaultdict(Counter)
        for r in results:
            tally[r.requirement.id]["gap" if r.is_gap else r.state] += 1
        names = self._names(rows)
        return [self._rule_out(r, names, tally[r.id]) for r in rows]

    def create_rule(self, data: DocumentRequirementIn) -> DocumentRequirementOut:
        row = DocumentRequirement(created_by_user_id=self._user.id)
        self._fill_rule(row, data)
        self._db.add(row)
        self._commit(row)
        return self._one_rule(row)

    def update_rule(self, rule_id: int, expected: bytes, data: DocumentRequirementIn) -> DocumentRequirementOut:
        row = self._db.get(DocumentRequirement, rule_id)
        if row is None:
            raise NotFound("Rule not found.")
        check_row_version(row.row_version, expected)
        if data.document_type_id != row.document_type_id and self._exemption_count(row.id):
            raise ApiError(
                "Exemptions were given under this rule, so its document type can't change. Add a new rule instead.",
                errors={"documentTypeId": ["Fixed: the rule has exemptions."]},
            )
        self._fill_rule(row, data)
        row.updated_at = _now()
        row.updated_by_user_id = self._user.id
        self._commit(row)
        return self._one_rule(row)

    def _fill_rule(self, row: DocumentRequirement, data: DocumentRequirementIn) -> None:
        kind = self._db.get(DocumentType, data.document_type_id)
        if kind is None or not kind.is_active:
            raise ApiError("Choose a document type in use.", errors={"documentTypeId": ["Unknown or not in use."]})
        if kind.applies_to == "Asset":
            raise ApiError(
                "Rules for asset documents come with the asset register.",
                errors={"documentTypeId": ["Asset documents can't have rules yet."]},
            )
        applies = kind.applies_to
        branch_filters = applies == "Branch" or (applies == "Principal" and data.per_outlet)
        errors: dict[str, list[str]] = {}
        if not branch_filters:
            if data.branch_type is not None:
                errors["branchType"] = ["Only for branch documents or per-outlet brand documents."]
            if data.premises_tenure is not None:
                errors["premisesTenure"] = ["Only for branch documents or per-outlet brand documents."]
        if applies != "Principal" and (data.principal_id is not None or data.per_outlet):
            errors["principalId"] = ["Only for brand (dealership) documents."]
        if applies == "Company" and data.region_id is not None:
            errors["regionId"] = ["A company document belongs to the company, not a region."]
        if errors:
            raise ApiError(f"These filters don't apply to a {kind.name}.", errors=errors)
        for model, value, field, label in (
            (Company, data.company_id, "companyId", "company"),
            (Region, data.region_id, "regionId", "region"),
            (Principal, data.principal_id, "principalId", "brand"),
            (Employee, data.responsible_employee_id, "responsibleEmployeeId", "employee"),
        ):
            if value is not None:
                found = self._db.get(model, value)
                if found is None or not getattr(found, "is_active", False):
                    raise ApiError(f"Choose an active {label}.", errors={field: [f"Unknown or inactive {value}"]})
        row.document_type_id = kind.id
        row.company_id = data.company_id
        row.region_id = data.region_id
        row.branch_type = data.branch_type
        row.premises_tenure = data.premises_tenure
        row.principal_id = data.principal_id
        row.per_outlet = data.per_outlet
        row.responsible_employee_id = data.responsible_employee_id
        row.notes = data.notes or None
        row.is_active = data.is_active

    def _one_rule(self, row: DocumentRequirement) -> DocumentRequirementOut:
        results = ComplianceCheck(self._db, self._today).results([row]) if row.is_active else []
        tally: Counter[str] = Counter(
            "gap" if r.is_gap else r.state for r in results if can_see_target(self._user, r.target)
        )
        return self._rule_out(row, self._names([row]), tally)

    def _rule_out(self, row: DocumentRequirement, names: "_Names", tally: Counter[str]) -> DocumentRequirementOut:
        kind = names.types[row.document_type_id]
        company = names.companies.get(row.company_id) if row.company_id else None
        region = names.regions.get(row.region_id) if row.region_id else None
        principal = names.principals.get(row.principal_id) if row.principal_id else None
        return DocumentRequirementOut(
            id=row.id,
            code=row.code,
            document_type_id=kind.id,
            document_type_name=kind.name,
            document_group=kind.document_group,
            applies_to=kind.applies_to,
            company_id=row.company_id,
            company_name=company,
            region_id=row.region_id,
            region_name=region,
            branch_type=row.branch_type,
            premises_tenure=row.premises_tenure,
            principal_id=row.principal_id,
            principal_name=principal,
            per_outlet=row.per_outlet,
            responsible_employee_id=row.responsible_employee_id,
            responsible_name=names.employees.get(row.responsible_employee_id) if row.responsible_employee_id else None,
            notes=row.notes,
            scope_text=_scope_text(kind, row, company, region, principal),
            target_count=sum(tally.values()),
            covered_count=tally["Covered"],
            gap_count=tally["gap"],
            exempt_count=tally["Exempt"],
            is_active=row.is_active,
            row_version=row.row_version,
        )

    # ================================================================== gaps
    def results(self) -> list[TargetResult]:
        """Every visible (rule, target) of the active rules."""
        return [r for r in ComplianceCheck(self._db, self._today).results() if can_see_target(self._user, r.target)]

    def gaps(self, query: ComplianceGapQuery) -> Page[ComplianceGap]:
        items = [r for r in self.results() if r.is_gap]
        if query.state:
            items = [r for r in items if r.state == query.state]
        if query.document_type_id:
            items = [r for r in items if r.document_type.id == query.document_type_id]
        if query.document_requirement_id:
            items = [r for r in items if r.requirement.id == query.document_requirement_id]
        if query.branch_id:
            items = [r for r in items if r.target.branch_id == query.branch_id]
        if query.mine:
            me = self._user.employee_id
            items = [r for r in items if me is not None and r.requirement.responsible_employee_id == me]
        if query.search:
            text = query.search.strip().lower()
            items = [r for r in items if text in r.document_type.name.lower() or text in r.target.label.lower()]
        items.sort(key=lambda r: (_GAP_ORDER[r.state], r.document_type.name, r.target.label))
        start = (query.page - 1) * query.page_size
        page = items[start : start + query.page_size]
        names = self._gap_names(page)
        return Page(
            items=[self._gap_out(r, names) for r in page],
            total=len(items),
            page=query.page,
            page_size=query.page_size,
        )

    def _gap_out(self, r: TargetResult, names: dict[str, dict[int, str]]) -> ComplianceGap:
        hide = r.document_confidential and not self._user.can(CONFIDENTIAL)
        responsible = r.requirement.responsible_employee_id
        return ComplianceGap(
            document_requirement_id=r.requirement.id,
            document_type_id=r.document_type.id,
            document_type_name=r.document_type.name,
            document_group=r.document_type.document_group,
            applies_to=r.document_type.applies_to,
            target_key=r.target.key,
            target_kind=r.target.kind,
            target_label=r.target.label,
            company_id=r.target.company_id,
            company_name=names["companies"].get(r.target.company_id) if r.target.company_id else None,
            region_id=r.target.region_id,
            branch_id=r.target.branch_id,
            principal_id=r.target.principal_id,
            state=r.state,
            document_id=None if hide else r.document_id,
            document_expiry=None if hide else r.document_expiry,
            responsible_employee_id=responsible,
            responsible_name=names["employees"].get(responsible) if responsible else None,
            exemption_id=r.exemption_id if r.exemption_status == "Pending" else None,
            can_upload=self._user.can(DOCUMENT_MANAGE)
            and (not r.document_type.is_confidential or self._user.can(CONFIDENTIAL)),
        )

    def _gap_names(self, rows: Sequence[TargetResult]) -> dict[str, dict[int, str]]:
        company_ids = {r.target.company_id for r in rows if r.target.company_id} or {0}
        employee_ids = {r.requirement.responsible_employee_id for r in rows if r.requirement.responsible_employee_id}
        return {
            "companies": dict(
                self._db.execute(select(Company.id, Company.legal_name).where(Company.id.in_(company_ids))).all()
            ),
            "employees": self._employee_names(employee_ids),
        }

    # ================================================================== dashboard
    def summary(self) -> ComplianceSummary:
        documents = CompanyDocumentService(self._db, self._user, self._today).items(
            CompanyDocumentQuery(page=1, page_size=1)
        )
        results = self.results()
        gaps = [r for r in results if r.is_gap]
        status = Counter(d.status for d in documents)
        pending = int(
            self._db.scalar(
                select(func.count(DocumentExemption.id)).where(
                    DocumentExemption.is_active, DocumentExemption.status == "Pending"
                )
            )
            or 0
        )
        counts = ComplianceCounts(
            available=status["Active"] + status["Due for renewal"],
            due_for_renewal=status["Due for renewal"],
            expired=status["Expired"],
            upcoming=status["Upcoming"],
            missing=sum(1 for g in gaps if g.state == "Missing"),
            required_expired=sum(1 for g in gaps if g.state == "Expired"),
            not_yet_valid=sum(1 for g in gaps if g.state == "Not yet valid"),
            exempt=sum(1 for r in results if r.state == "Exempt"),
            pending_exemptions=pending if self._user.can(CONFIGURE) else sum(1 for g in gaps if g.exemption_id),
        )

        branches = self._db.scalars(select(Branch).where(Branch.is_active).order_by(Branch.name)).all()
        visible = [b for b in branches if self._user.can_use_branch(b.id)]
        by_branch: dict[int, Counter[str]] = defaultdict(Counter)
        for d in documents:
            if d.branch_id is not None:
                by_branch[d.branch_id][d.status] += 1
        for g in gaps:
            if g.target.branch_id is not None:
                by_branch[g.target.branch_id]["gap"] += 1
        branch_rows = [
            ComplianceBranchRow(
                branch_id=b.id,
                branch_name=b.name,
                premises_tenure=getattr(b, "premises_tenure", None),
                available=by_branch[b.id]["Active"] + by_branch[b.id]["Due for renewal"],
                due_for_renewal=by_branch[b.id]["Due for renewal"],
                expired=by_branch[b.id]["Expired"],
                gaps=by_branch[b.id]["gap"],
            )
            for b in visible
        ]
        branch_rows.sort(key=lambda r: (-(r.gaps + r.expired), -r.due_for_renewal, r.branch_name))

        by_group: dict[str, Counter[str]] = defaultdict(Counter)
        for d in documents:
            by_group[d.document_group][d.status] += 1
        for g in gaps:
            by_group[g.document_type.document_group]["gap"] += 1
        groups = [
            ComplianceGroupRow(
                document_group=group,
                available=c["Active"] + c["Due for renewal"],
                due_for_renewal=c["Due for renewal"],
                expired=c["Expired"],
                gaps=c["gap"],
            )
            for group, c in sorted(by_group.items())
        ]

        return ComplianceSummary(
            counts=counts,
            branches=branch_rows,
            groups=groups,
            my_tasks=self._my_tasks(documents, gaps),
            branches_without_premises=sum(1 for b in visible if getattr(b, "premises_tenure", None) is None),
        )

    def _my_tasks(
        self, documents: Sequence[CompanyDocumentListItem], gaps: Sequence[TargetResult]
    ) -> list[ComplianceTask]:
        me = self._user.employee_id
        if me is None:
            return []
        tasks: list[ComplianceTask] = []
        for d in documents:
            if d.responsible_employee_id != me or d.status not in ("Due for renewal", "Expired"):
                continue
            renew = d.status == "Due for renewal"
            tasks.append(
                ComplianceTask(
                    kind="Renew" if renew else "Replace",
                    title=d.title,
                    detail=f"{d.document_type_name} · {d.owner_label}" if renew else f"Expired · {d.owner_label}",
                    due_date=d.expiry_date,
                    document_id=d.id,
                    document_requirement_id=None,
                    target_key=None,
                )
            )
        for g in gaps:
            if g.requirement.responsible_employee_id != me:
                continue
            tasks.append(
                ComplianceTask(
                    kind="Add",
                    title=g.document_type.name,
                    detail=f"{g.state} · {g.target.label}",
                    due_date=g.document_expiry,
                    document_id=None,
                    document_requirement_id=g.requirement.id,
                    target_key=g.target.key,
                )
            )
        order = {"Replace": 0, "Add": 1, "Renew": 2}
        tasks.sort(key=lambda t: (order[t.kind], t.due_date or dt.date.max, t.title))
        return tasks[:20]

    # ================================================================== exemptions
    def exemptions(self, query: ExemptionQuery) -> Page[ExemptionOut]:
        statement = select(DocumentExemption).where(DocumentExemption.is_active)
        if query.status:
            statement = statement.where(DocumentExemption.status == query.status)
        if query.document_requirement_id:
            statement = statement.where(DocumentExemption.document_requirement_id == query.document_requirement_id)
        rows = [
            e
            for e in self._db.scalars(statement.order_by(DocumentExemption.requested_at.desc())).all()
            if self._exemption_visible(e)
        ]
        start = (query.page - 1) * query.page_size
        page = rows[start : start + query.page_size]
        return Page(items=self._exemption_outs(page), total=len(rows), page=query.page, page_size=query.page_size)

    def request_exemption(self, data: ExemptionRequest) -> ExemptionOut:
        if not self._user.can(DOCUMENT_MANAGE):
            raise Forbidden("You may not ask for exemptions.")
        rule = self._db.get(DocumentRequirement, data.document_requirement_id)
        if rule is None or not rule.is_active:
            raise ApiError("Choose a rule in use.", errors={"documentRequirementId": ["Unknown or not in use."]})
        result = next(
            (r for r in ComplianceCheck(self._db, self._today).results([rule]) if r.target.key == data.target_key),
            None,
        )
        if result is None or not can_see_target(self._user, result.target):
            raise ApiError("The rule does not reach that target.", errors={"targetKey": ["Not a target of the rule."]})
        if data.valid_until is not None and data.valid_until < self._today:
            raise ApiError("The exemption would already have lapsed.", errors={"validUntil": ["In the past."]})
        target = result.target
        live = self._db.scalar(
            select(DocumentExemption.id).where(
                DocumentExemption.document_requirement_id == rule.id,
                DocumentExemption.target_key == target.key,
                DocumentExemption.is_active,
                DocumentExemption.status.in_(("Pending", "Approved")),
            )
        )
        if live is not None:
            raise AlreadyExists("An exemption for this is already pending or approved.")
        row = DocumentExemption(
            document_requirement_id=rule.id,
            target_key=target.key,
            company_id=target.company_id,
            region_id=target.region_id,
            branch_id=target.branch_id,
            principal_id=target.principal_id,
            reason=data.reason,
            status="Pending",
            valid_until=data.valid_until,
            requested_by_user_id=self._user.id,
            requested_at=_now(),
            created_by_user_id=self._user.id,
        )
        self._db.add(row)
        try:
            self._commit(row)
        except IntegrityError as error:
            self._db.rollback()
            raise AlreadyExists("An exemption for this is already pending or approved.") from error
        return self._exemption_outs([row])[0]

    def decide(self, exemption_id: int, approve: bool, data: ExemptionDecision) -> ExemptionOut:
        if not self._user.can(CONFIGURE):
            raise Forbidden("You may not decide exemptions.")
        row = self._live_exemption(exemption_id)
        if row.status != "Pending":
            raise ApiError(f"This exemption is already {row.status.lower()}.")
        if not approve and not (data.note and data.note.strip()):
            raise ApiError("Say why it is rejected.", errors={"note": ["Required when rejecting."]})
        row.status = "Approved" if approve else "Rejected"
        row.decided_by_user_id = self._user.id
        row.decided_at = _now()
        row.decision_note = (data.note or "").strip() or None
        self._touch(row)
        self._commit(row)
        return self._exemption_outs([row])[0]

    def withdraw(self, exemption_id: int) -> ExemptionOut:
        """Take back a pending request (its requester), or end an approved one (an administrator): the gap returns."""
        row = self._live_exemption(exemption_id)
        if not self._can_withdraw(row):
            raise Forbidden("You may not withdraw this exemption.")
        row.status = "Withdrawn"
        self._touch(row)
        self._commit(row)
        return self._exemption_outs([row])[0]

    def _live_exemption(self, exemption_id: int) -> DocumentExemption:
        row = self._db.get(DocumentExemption, exemption_id)
        if row is None or not row.is_active or not self._exemption_visible(row):
            raise NotFound("Exemption not found.")
        return row

    def _exemption_visible(self, row: DocumentExemption) -> bool:
        target = Target("Branch", row.target_key, "", row.company_id, row.region_id, row.branch_id, row.principal_id)
        return can_see_target(self._user, target)

    def _can_withdraw(self, row: DocumentExemption) -> bool:
        if row.status == "Pending":
            return row.requested_by_user_id == self._user.id or self._user.can(CONFIGURE)
        return row.status == "Approved" and self._user.can(CONFIGURE)

    def _exemption_outs(self, rows: Sequence[DocumentExemption]) -> list[ExemptionOut]:
        if not rows:
            return []
        rules = {
            r.id: r
            for r in self._db.scalars(
                select(DocumentRequirement).where(DocumentRequirement.id.in_({e.document_requirement_id for e in rows}))
            ).all()
        }
        types = dict(
            self._db.execute(
                select(DocumentType.id, DocumentType.name).where(
                    DocumentType.id.in_({r.document_type_id for r in rules.values()})
                )
            ).all()
        )
        users = self._user_names({u for e in rows for u in (e.requested_by_user_id, e.decided_by_user_id) if u})
        labels = self._target_labels(rows)
        return [
            ExemptionOut(
                id=e.id,
                document_requirement_id=e.document_requirement_id,
                document_type_name=types.get(rules[e.document_requirement_id].document_type_id, ""),
                target_key=e.target_key,
                target_label=labels.get(e.id, e.target_key),
                reason=e.reason,
                status=e.status,
                valid_until=e.valid_until,
                requested_by_name=users.get(e.requested_by_user_id),
                requested_at=e.requested_at,
                decided_by_name=users.get(e.decided_by_user_id) if e.decided_by_user_id else None,
                decided_at=e.decided_at,
                decision_note=e.decision_note,
                can_decide=e.status == "Pending" and self._user.can(CONFIGURE),
                can_withdraw=self._can_withdraw(e),
                row_version=e.row_version,
            )
            for e in rows
        ]

    def _target_labels(self, rows: Sequence[DocumentExemption]) -> dict[int, str]:
        def ids(values: Iterable[int | None]) -> set[int]:
            return {v for v in values if v is not None} or {0}

        db = self._db
        companies = dict(
            db.execute(
                select(Company.id, Company.legal_name).where(Company.id.in_(ids(e.company_id for e in rows)))
            ).all()
        )
        regions = dict(
            db.execute(select(Region.id, Region.name).where(Region.id.in_(ids(e.region_id for e in rows)))).all()
        )
        branches = dict(
            db.execute(select(Branch.id, Branch.name).where(Branch.id.in_(ids(e.branch_id for e in rows)))).all()
        )
        principals = dict(
            db.execute(
                select(Principal.id, Principal.name).where(Principal.id.in_(ids(e.principal_id for e in rows)))
            ).all()
        )
        out: dict[int, str] = {}
        for e in rows:
            kind = e.target_key.split(":", 1)[0]
            if kind == "P" and e.principal_id:
                brand = principals.get(e.principal_id, "")
                out[e.id] = f"{brand} · {branches[e.branch_id]}" if e.branch_id in branches else brand
            elif kind == "B" and e.branch_id:
                out[e.id] = branches.get(e.branch_id, e.target_key)
            elif kind == "R" and e.region_id:
                out[e.id] = regions.get(e.region_id, e.target_key)
            elif kind == "C" and e.company_id:
                out[e.id] = companies.get(e.company_id, e.target_key)
        return out

    # ================================================================== helpers
    def _exemption_count(self, rule_id: int) -> int:
        return int(
            self._db.scalar(
                select(func.count(DocumentExemption.id)).where(DocumentExemption.document_requirement_id == rule_id)
            )
            or 0
        )

    def _employee_names(self, ids: set[int]) -> dict[int, str]:
        if not ids:
            return {}
        return {
            e.id: _person(e.first_name, e.last_name, e.employee_code)
            for e in self._db.execute(
                select(Employee.id, Employee.first_name, Employee.last_name, Employee.employee_code).where(
                    Employee.id.in_(ids)
                )
            ).all()
        }

    def _user_names(self, ids: set[int]) -> dict[int, str]:
        if not ids:
            return {}
        rows = self._db.execute(
            select(AppUser.id, AppUser.username, Employee.first_name, Employee.last_name)
            .outerjoin(Employee, Employee.id == AppUser.employee_id)
            .where(AppUser.id.in_(ids))
        ).all()
        return {r.id: " ".join(p for p in (r.first_name, r.last_name) if p) or r.username for r in rows}

    def _names(self, rows: Sequence[DocumentRequirement]) -> "_Names":
        return _Names.load(self._db, rows, self._employee_names)

    def _touch(self, row: DocumentExemption) -> None:
        row.updated_at = _now()
        row.updated_by_user_id = self._user.id

    def _commit(self, row: DocumentRequirement | DocumentExemption) -> None:
        self._db.commit()
        self._db.refresh(row)


class _Names:
    def __init__(
        self,
        types: dict[int, DocumentType],
        companies: dict[int, str],
        regions: dict[int, str],
        principals: dict[int, str],
        employees: dict[int, str],
    ) -> None:
        self.types = types
        self.companies = companies
        self.regions = regions
        self.principals = principals
        self.employees = employees

    @classmethod
    def load(cls, db: Session, rows: Sequence[DocumentRequirement], employee_names) -> "_Names":  # type: ignore[no-untyped-def]
        def ids(values: object) -> set[int]:
            return {v for v in values if v is not None} or {0}  # type: ignore[attr-defined]

        return cls(
            types={
                t.id: t
                for t in db.scalars(
                    select(DocumentType).where(DocumentType.id.in_(ids(r.document_type_id for r in rows)))
                ).all()
            },
            companies=dict(
                db.execute(
                    select(Company.id, Company.legal_name).where(Company.id.in_(ids(r.company_id for r in rows)))
                ).all()
            ),
            regions=dict(
                db.execute(select(Region.id, Region.name).where(Region.id.in_(ids(r.region_id for r in rows)))).all()
            ),
            principals=dict(
                db.execute(
                    select(Principal.id, Principal.name).where(Principal.id.in_(ids(r.principal_id for r in rows)))
                ).all()
            ),
            employees=employee_names({r.responsible_employee_id for r in rows if r.responsible_employee_id}),
        )


def _scope_text(
    kind: DocumentType,
    row: DocumentRequirement,
    company: str | None,
    region: str | None,
    principal: str | None,
) -> str:
    applies = kind.applies_to
    if applies == "Company":
        return company or "Every company"
    if applies == "Region":
        return region or "Every region"
    branch_words = []
    if row.premises_tenure:
        branch_words.append(row.premises_tenure.lower())
    branch_words.append(
        {
            "Head office": "head offices",
            "Warehouse": "warehouses",
            "Branch": "branches",
            "Service point": "service points",
        }.get(row.branch_type or "", "branches and warehouses")
    )
    where = " ".join(branch_words).capitalize()
    if region:
        where += f" in {region}"
    if company:
        where += f" of {company}"
    if applies == "Branch":
        return where
    brand = principal or "every brand dealt in"
    return (
        f"{brand}, each outlet: {where.lower()}" if row.per_outlet else brand.capitalize() if not principal else brand
    )
