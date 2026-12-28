"""Company documents (client point 12.1): the central register of the company's agreements, licences, policies,
sanction letters and statutory papers, with their validity and renewal history.

Who may see what
  * core.company_document.view / .manage   the register; .manage also adds, renews, corrects and removes.
  * core.company_document.confidential     documents marked confidential (bank sanction letters, title deeds ...).
  * Branches and brands                    a user limited to some branches sees only the documents of those
                                           branches; documents of the company, a region or a brand with no branch
                                           are for users who work in every branch. A brand document needs the brand.
Row-level security is off in the database, so every read here applies these rules itself.

Status, from today's date: Superseded once a renewal replaces it; else Expired after the expiry date; Upcoming before
its valid-from date; Due for renewal from the renewal-due date (as entered, else expiry less the type's reminder
days); else Active. A document without an expiry date stays Active until it is renewed.
"""

import datetime as dt
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from sqlalchemy import ColumnElement, false, func, or_, select, true
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.concurrency import check_row_version
from trishul_api.common.errors import AlreadyExists, ApiError, Forbidden, NotFound
from trishul_api.common.schemas import Page
from trishul_api.db.models import (
    Asset,
    Attachment,
    Branch,
    Company,
    CompanyDocument,
    DocumentType,
    Employee,
    Principal,
    Region,
)
from trishul_api.modules.core.company_documents.schemas import (
    CompanyDocumentBranchOption,
    CompanyDocumentDetail,
    CompanyDocumentEmployeeOption,
    CompanyDocumentFormOptions,
    CompanyDocumentIn,
    CompanyDocumentListItem,
    CompanyDocumentOption,
    CompanyDocumentQuery,
    CompanyDocumentRemoved,
    CompanyDocumentRenewal,
    CompanyDocumentUpdate,
    DocumentStatus,
    DocumentTypeIn,
    DocumentTypeOut,
    DocumentVersion,
)

ENTITY_TYPE = "core.company_document"
VIEW = ("core.company_document.view", "core.company_document.manage")
MANAGE = "core.company_document.manage"
CONFIDENTIAL = "core.company_document.confidential"

_SORT = {"expiryDate", "title", "documentType", "status", "owner", "createdAt"}


def renewal_due(expiry: dt.date | None, entered: dt.date | None, reminder_days: int) -> dt.date | None:
    if entered is not None:
        return entered
    return expiry - dt.timedelta(days=reminder_days) if expiry is not None else None


def document_status(
    valid_from: dt.date | None,
    expiry: dt.date | None,
    due: dt.date | None,
    superseded: bool,
    today: dt.date,
) -> DocumentStatus:
    if superseded:
        return "Superseded"
    if expiry is not None and expiry < today:
        return "Expired"
    if valid_from is not None and valid_from > today:
        return "Upcoming"
    if due is not None and today >= due:
        return "Due for renewal"
    return "Active"


def visibility(user: CurrentUser) -> list[ColumnElement[bool]]:
    """SQL conditions for the documents the user may see (beside the view permission itself)."""
    conditions: list[ColumnElement[bool]] = [CompanyDocument.is_active == true()]
    if not user.can(CONFIDENTIAL):
        conditions.append(CompanyDocument.is_confidential == false())
    if user.branch_ids is not None:
        conditions.append(CompanyDocument.branch_id.in_(sorted(user.branch_ids) or [0]))
    if user.principal_ids is not None:
        conditions.append(
            or_(
                CompanyDocument.principal_id.is_(None),
                CompanyDocument.principal_id.in_(sorted(user.principal_ids) or [0]),
            )
        )
    return conditions


def can_view(user: CurrentUser, row: CompanyDocument) -> bool:
    if not row.is_active or not user.can(*VIEW):
        return False
    if row.is_confidential and not user.can(CONFIDENTIAL):
        return False
    if user.branch_ids is not None and (row.branch_id is None or row.branch_id not in user.branch_ids):
        return False
    return row.principal_id is None or user.can_see_principal(row.principal_id)


def can_edit(user: CurrentUser, row: CompanyDocument) -> bool:
    return can_view(user, row) and user.can(MANAGE)


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC).replace(tzinfo=None)


def _like(text: str) -> str:
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


@dataclass(frozen=True)
class _Owner:
    company_id: int
    region_id: int | None
    branch_id: int | None
    principal_id: int | None
    asset_id: int | None


class CompanyDocumentService:
    def __init__(self, db: Session, user: CurrentUser, today: dt.date | None = None) -> None:
        self._db = db
        self._user = user
        self._today = today or dt.date.today()

    # ================================================================== document types
    def types(self, include_inactive: bool = False) -> list[DocumentTypeOut]:
        statement = select(DocumentType).order_by(DocumentType.document_group, DocumentType.name)
        if not include_inactive:
            statement = statement.where(DocumentType.is_active)
        rows = self._db.scalars(statement).all()
        superseded = select(CompanyDocument.supersedes_document_id).where(
            CompanyDocument.is_active, CompanyDocument.supersedes_document_id.is_not(None)
        )
        counts = dict(
            self._db.execute(
                select(CompanyDocument.document_type_id, func.count(CompanyDocument.id))
                .where(*visibility(self._user), CompanyDocument.id.not_in(superseded))
                .group_by(CompanyDocument.document_type_id)
            ).all()
        )
        return [self._type_out(r, counts.get(r.id, 0)) for r in rows]

    def create_type(self, data: DocumentTypeIn) -> DocumentTypeOut:
        self._check_type_code(data.code, None)
        row = DocumentType(created_by_user_id=self._user.id)
        self._fill_type(row, data)
        self._db.add(row)
        self._commit(row)
        return self._type_out(row, 0)

    def update_type(self, type_id: int, expected: bytes, data: DocumentTypeIn) -> DocumentTypeOut:
        row = self._db.get(DocumentType, type_id)
        if row is None:
            raise NotFound("Document type not found.")
        check_row_version(row.row_version, expected)
        if data.code.upper() != row.code:
            self._check_type_code(data.code, row.id)
        live = self._live_count(type_id)
        if live and data.applies_to != row.applies_to:
            raise ApiError(
                "Documents of this type already exist, so what it belongs to can't change.",
                errors={"appliesTo": [f"{live} documents use this type."]},
            )
        self._fill_type(row, data)
        row.updated_at = _now()
        row.updated_by_user_id = self._user.id
        self._commit(row)
        return self._type_out(row, live)

    def _check_type_code(self, code: str, own_id: int | None) -> None:
        statement = select(DocumentType.id).where(DocumentType.code == code.upper())
        if own_id is not None:
            statement = statement.where(DocumentType.id != own_id)
        if self._db.scalar(statement.limit(1)) is not None:
            raise AlreadyExists(f"Document type code '{code.upper()}' is already used.")

    def _live_count(self, type_id: int) -> int:
        return int(
            self._db.scalar(
                select(func.count(CompanyDocument.id)).where(
                    CompanyDocument.document_type_id == type_id, CompanyDocument.is_active
                )
            )
            or 0
        )

    @staticmethod
    def _fill_type(row: DocumentType, data: DocumentTypeIn) -> None:
        if not data.has_expiry and data.default_validity_months is not None:
            raise ApiError(
                "A document type without expiry has no validity period.",
                errors={"defaultValidityMonths": ["Leave blank when documents don't expire."]},
            )
        row.code = data.code.upper()
        row.name = data.name
        row.document_group = data.document_group
        row.applies_to = data.applies_to
        row.has_expiry = data.has_expiry
        row.default_validity_months = data.default_validity_months
        row.reminder_days = data.reminder_days
        row.is_confidential = data.is_confidential
        row.description = data.description or None
        row.is_active = data.is_active

    @staticmethod
    def _type_out(row: DocumentType, count: int) -> DocumentTypeOut:
        return DocumentTypeOut(
            id=row.id,
            code=row.code,
            name=row.name,
            document_group=row.document_group,
            applies_to=row.applies_to,
            has_expiry=row.has_expiry,
            default_validity_months=row.default_validity_months,
            reminder_days=row.reminder_days,
            is_confidential=row.is_confidential,
            description=row.description,
            document_count=count,
            is_active=row.is_active,
            row_version=row.row_version,
        )

    # ================================================================== reads
    def search(self, query: CompanyDocumentQuery) -> Page[CompanyDocumentListItem]:
        items = self.items(query)
        start = (query.page - 1) * query.page_size
        return Page(
            items=items[start : start + query.page_size], total=len(items), page=query.page, page_size=query.page_size
        )

    def items(self, query: CompanyDocumentQuery) -> list[CompanyDocumentListItem]:
        """Every document the user may see that matches the query, sorted, with its status: the register without
        paging (the compliance dashboard counts these)."""
        statement = select(CompanyDocument).where(*visibility(self._user))
        if query.document_type_id:
            statement = statement.where(CompanyDocument.document_type_id == query.document_type_id)
        if query.document_group:
            statement = statement.where(
                CompanyDocument.document_type_id.in_(
                    select(DocumentType.id).where(DocumentType.document_group == query.document_group)
                )
            )
        for column, value in (
            (CompanyDocument.company_id, query.company_id),
            (CompanyDocument.region_id, query.region_id),
            (CompanyDocument.branch_id, query.branch_id),
            (CompanyDocument.principal_id, query.principal_id),
        ):
            if value:
                statement = statement.where(column == value)
        if query.search:
            pattern = _like(query.search.strip())
            statement = statement.where(
                or_(
                    CompanyDocument.title.like(pattern, escape="\\"),
                    CompanyDocument.document_number.like(pattern, escape="\\"),
                    CompanyDocument.issuer.like(pattern, escape="\\"),
                )
            )
        if query.expires_within_days is not None:
            statement = statement.where(
                CompanyDocument.expiry_date >= self._today,
                CompanyDocument.expiry_date <= self._today + dt.timedelta(days=query.expires_within_days),
            )
        # Statuses come from today's date, so they are worked out here; a register holds hundreds of rows, not more.
        rows = self._db.scalars(statement).all()
        context = self._context(rows)
        items = [self._list_item(r, context) for r in rows]
        if not query.include_superseded and query.status != "Superseded":
            items = [i for i in items if i.status != "Superseded"]
        if query.status:
            items = [i for i in items if i.status == query.status]
        return self._sorted(items, query.sort)

    def get(self, document_id: int) -> CompanyDocumentDetail:
        row = self._visible(document_id)
        return self._detail(row)

    def form_options(self) -> CompanyDocumentFormOptions:
        user = self._user
        branches = select(Branch).where(Branch.is_active).order_by(Branch.name)
        if user.branch_ids is not None:
            branches = branches.where(Branch.id.in_(sorted(user.branch_ids) or [0]))
        branch_rows = self._db.scalars(branches).all()
        companies = select(Company).where(Company.is_active).order_by(Company.legal_name)
        if user.branch_ids is not None:
            companies = companies.where(Company.id.in_({b.company_id for b in branch_rows} or {0}))
        principals = select(Principal).where(Principal.is_active).order_by(Principal.name)
        if user.principal_ids is not None:
            principals = principals.where(Principal.id.in_(sorted(user.principal_ids) or [0]))
        employees = (
            select(Employee.id, Employee.first_name, Employee.last_name, Employee.employee_code, Employee.branch_id)
            .where(Employee.is_active)
            .order_by(Employee.first_name, Employee.last_name)
        )
        employee_rows = [
            r for r in self._db.execute(employees) if r.branch_id is None or user.can_use_branch(r.branch_id)
        ]
        return CompanyDocumentFormOptions(
            document_types=self.types(),
            companies=[CompanyDocumentOption(id=c.id, name=c.legal_name) for c in self._db.scalars(companies)],
            regions=[
                CompanyDocumentOption(id=r.id, name=r.name)
                for r in self._db.scalars(select(Region).where(Region.is_active).order_by(Region.name))
            ],
            branches=[
                CompanyDocumentBranchOption(
                    id=b.id,
                    name=b.name,
                    branch_type=b.branch_type,
                    company_id=b.company_id,
                    region_id=b.region_id,
                    premises_tenure=b.premises_tenure,  # type: ignore[attr-defined]
                )
                for b in branch_rows
            ],
            principals=[CompanyDocumentOption(id=p.id, name=p.name) for p in self._db.scalars(principals)],
            assets=self._asset_options(),
            employees=[
                CompanyDocumentEmployeeOption(
                    id=r.id, name=_person(r.first_name, r.last_name, r.employee_code), branch_id=r.branch_id
                )
                for r in employee_rows
            ],
            can_manage=user.can(MANAGE),
            can_see_confidential=user.can(CONFIDENTIAL),
        )

    def _asset_options(self) -> list[CompanyDocumentOption]:
        from trishul_api.modules.hr.assets.service import OUT_OF_USE
        from trishul_api.modules.hr.assets.service import visibility as asset_visibility

        rows = self._db.execute(
            select(Asset.id, Asset.asset_tag, Asset.description)
            .where(*asset_visibility(self._user), Asset.status.not_in(OUT_OF_USE))
            .order_by(Asset.asset_tag)
        ).all()
        return [
            CompanyDocumentOption(id=r.id, name=r.asset_tag + (f" · {r.description}" if r.description else ""))
            for r in rows
        ]

    # ================================================================== writes
    def create(self, data: CompanyDocumentIn) -> CompanyDocumentDetail:
        kind = self._active_type(data.document_type_id)
        owner = self._owner(kind, data)
        confidential = kind.is_confidential if data.is_confidential is None else data.is_confidential
        self._check_confidential(confidential)
        row = CompanyDocument(
            document_type_id=kind.id,
            company_id=owner.company_id,
            region_id=owner.region_id,
            branch_id=owner.branch_id,
            principal_id=owner.principal_id,
            asset_id=owner.asset_id,
            is_confidential=confidential,
            created_by_user_id=self._user.id,
        )
        self._fill(row, kind, data)
        self._check_scope(row)
        self._db.add(row)
        self._commit(row)
        return self._detail(row)

    def update(self, document_id: int, expected: bytes, data: CompanyDocumentUpdate) -> CompanyDocumentDetail:
        row = self._editable(document_id)
        check_row_version(row.row_version, expected)
        self._check_confidential(data.is_confidential)
        kind = self._db.get(DocumentType, row.document_type_id)
        assert kind is not None
        row.is_confidential = data.is_confidential
        self._fill(row, kind, data)
        self._touch(row)
        self._commit(row)
        return self._detail(row)

    def renew(self, document_id: int, data: CompanyDocumentRenewal) -> CompanyDocumentDetail:
        old = self._editable(document_id)
        if self._superseded_by(old.id) is not None:
            raise ApiError("This document has already been renewed. Renew the latest version instead.")
        kind = self._db.get(DocumentType, old.document_type_id)
        assert kind is not None
        if not kind.is_active:
            raise ApiError("This document type is no longer in use, so its documents can't be renewed.")
        new = CompanyDocument(
            document_type_id=old.document_type_id,
            company_id=old.company_id,
            region_id=old.region_id,
            branch_id=old.branch_id,
            principal_id=old.principal_id,
            asset_id=old.asset_id,
            is_confidential=old.is_confidential,
            supersedes_document_id=old.id,
            created_by_user_id=self._user.id,
        )
        values = data.model_dump()
        values["title"] = data.title or old.title
        if data.responsible_employee_id is None:
            values["responsible_employee_id"] = old.responsible_employee_id
        self._fill(new, kind, CompanyDocumentRenewal.model_construct(**values))
        if old.expiry_date is not None and new.expiry_date is not None and new.expiry_date <= old.expiry_date:
            raise ApiError(
                "The renewal must expire after the document it replaces.",
                errors={"expiryDate": [f"After {old.expiry_date.strftime('%d %b %Y')}."]},
            )
        self._db.add(new)
        self._commit(new)
        return self._detail(new)

    def remove(self, document_id: int) -> CompanyDocumentRemoved:
        """A document typed in by mistake. Removing a renewal brings back the version it replaced."""
        row = self._editable(document_id)
        if self._superseded_by(row.id) is not None:
            raise ApiError("This document has been renewed. Remove the newer version first.")
        row.is_active = False
        self._touch(row)
        self._db.commit()
        return CompanyDocumentRemoved(restored_document_id=row.supersedes_document_id)

    # ================================================================== validation
    def _active_type(self, type_id: int) -> DocumentType:
        kind = self._db.get(DocumentType, type_id)
        if kind is None or not kind.is_active:
            raise ApiError(
                "Choose a document type in use.", errors={"documentTypeId": [f"Unknown or inactive {type_id}"]}
            )
        return kind

    def _owner(self, kind: DocumentType, data: CompanyDocumentIn) -> _Owner:
        """Who the document belongs to, as its type requires. Fields the type doesn't use are refused, not
        silently dropped, so a form can't file a branch document as the company's."""
        allowed = {
            "Company": set(),
            "Region": {"regionId"},
            "Branch": {"branchId"},
            "Principal": {"principalId", "branchId"},
            "Asset": {"assetId"},
        }[kind.applies_to]
        given = {
            "regionId": data.region_id,
            "branchId": data.branch_id,
            "principalId": data.principal_id,
            "assetId": data.asset_id,
        }
        extra = [field for field, value in given.items() if value is not None and field not in allowed]
        if extra:
            raise ApiError(
                f"A {kind.name} belongs to the {kind.applies_to.lower()}, not to what was also given.",
                errors={field: [f"Not used for a {kind.applies_to} document."] for field in extra},
            )
        required = {"Region": "regionId", "Branch": "branchId", "Principal": "principalId", "Asset": "assetId"}.get(
            kind.applies_to
        )
        if required and given[required] is None:
            raise ApiError(
                f"Choose the {kind.applies_to.lower()} this document belongs to.", errors={required: ["Required."]}
            )

        branch = None
        if data.branch_id is not None:
            branch = self._db.get(Branch, data.branch_id)
            if branch is None or not branch.is_active:
                raise ApiError(
                    "Choose an active branch.", errors={"branchId": [f"Unknown or inactive {data.branch_id}"]}
                )
        if data.region_id is not None:
            region = self._db.get(Region, data.region_id)
            if region is None or not region.is_active:
                raise ApiError(
                    "Choose an active region.", errors={"regionId": [f"Unknown or inactive {data.region_id}"]}
                )
        if data.principal_id is not None:
            principal = self._db.get(Principal, data.principal_id)
            if principal is None or not principal.is_active:
                raise ApiError(
                    "Choose an active brand.", errors={"principalId": [f"Unknown or inactive {data.principal_id}"]}
                )
        if data.asset_id is not None:
            asset = self._db.get(Asset, data.asset_id)
            if asset is None or not asset.is_active:
                raise ApiError("Choose an asset in the register.", errors={"assetId": [f"Unknown {data.asset_id}"]})
            # An asset's papers belong to its company and branch, so branch users see them with the asset.
            asset_company: int | None = asset.company_id  # type: ignore[attr-defined]
            asset_branch: int | None = asset.branch_id  # type: ignore[attr-defined]
            if asset_company is None:
                raise ApiError("Record the asset's branch first.", errors={"assetId": ["The asset has no branch."]})
            return _Owner(asset_company, None, asset_branch, None, asset.id)

        if branch is not None:
            if data.company_id is not None and data.company_id != branch.company_id:
                raise ApiError(
                    "The branch belongs to another company.", errors={"companyId": ["Not the branch's company."]}
                )
            company_id = branch.company_id
        elif data.company_id is not None:
            company = self._db.get(Company, data.company_id)
            if company is None or not company.is_active:
                raise ApiError(
                    "Choose an active company.", errors={"companyId": [f"Unknown or inactive {data.company_id}"]}
                )
            company_id = company.id
        else:
            raise ApiError("Choose the company this document belongs to.", errors={"companyId": ["Required."]})
        return _Owner(company_id, data.region_id, data.branch_id, data.principal_id, data.asset_id)

    def _fill(
        self,
        row: CompanyDocument,
        kind: DocumentType,
        data: CompanyDocumentIn | CompanyDocumentUpdate | CompanyDocumentRenewal,
    ) -> None:
        if kind.has_expiry and data.expiry_date is None:
            raise ApiError(f"A {kind.name} expires: enter its expiry date.", errors={"expiryDate": ["Required."]})
        if not kind.has_expiry and (data.expiry_date is not None or data.renewal_due_date is not None):
            raise ApiError(
                f"A {kind.name} doesn't expire.",
                errors={"expiryDate": ["Leave blank for this document type."]},
            )
        expiry = data.expiry_date
        for field, value in (
            ("validFrom", data.valid_from),
            ("issueDate", data.issue_date),
            ("renewalDueDate", data.renewal_due_date),
        ):
            if value is not None and expiry is not None and value > expiry:
                raise ApiError("A date is after the expiry date.", errors={field: ["After the expiry date."]})
        if data.responsible_employee_id is not None:
            employee = self._db.get(Employee, data.responsible_employee_id)
            if employee is None or not employee.is_active:
                raise ApiError(
                    "Choose an active employee.",
                    errors={"responsibleEmployeeId": [f"Unknown or inactive {data.responsible_employee_id}"]},
                )
        row.title = data.title or row.title
        row.document_number = data.document_number or None
        row.issuer = data.issuer or None
        row.issue_date = data.issue_date
        row.valid_from = data.valid_from
        row.expiry_date = expiry
        row.renewal_due_date = data.renewal_due_date
        row.responsible_employee_id = data.responsible_employee_id
        row.remarks = data.remarks or None

    def _check_confidential(self, confidential: bool) -> None:
        if confidential and not self._user.can(CONFIDENTIAL):
            raise Forbidden("You may not add or mark confidential documents.")

    def _check_scope(self, row: CompanyDocument) -> None:
        """The user can see what they save: a branch-limited user files documents of their own branches only."""
        user = self._user
        if user.branch_ids is not None and (row.branch_id is None or row.branch_id not in user.branch_ids):
            raise Forbidden("You may add documents only for the branches you work in.")
        if row.principal_id is not None and not user.can_see_principal(row.principal_id):
            raise Forbidden("You do not have access to this brand.")

    # ================================================================== helpers
    def _visible(self, document_id: int) -> CompanyDocument:
        row = self._db.get(CompanyDocument, document_id)
        if row is None or not can_view(self._user, row):
            raise NotFound("Document not found.")
        return row

    def _editable(self, document_id: int) -> CompanyDocument:
        row = self._visible(document_id)
        if not self._user.can(MANAGE):
            raise Forbidden("You may not change company documents.")
        return row

    def _superseded_by(self, document_id: int) -> int | None:
        return self._db.scalar(
            select(CompanyDocument.id)
            .where(CompanyDocument.supersedes_document_id == document_id, CompanyDocument.is_active)
            .limit(1)
        )

    def _commit(self, row: CompanyDocument | DocumentType) -> None:
        """Commit and re-read, so the row_version sent back is the one the database now holds."""
        self._db.commit()
        self._db.refresh(row)

    def _touch(self, row: CompanyDocument) -> None:
        row.updated_at = _now()
        row.updated_by_user_id = self._user.id

    def _context(self, rows: Sequence[CompanyDocument]) -> "_Context":
        return _Context.load(self._db, rows)

    def _status(
        self, row: CompanyDocument, kind: DocumentType, superseded: bool
    ) -> tuple[DocumentStatus, dt.date | None]:
        due = renewal_due(row.expiry_date, row.renewal_due_date, kind.reminder_days)
        return document_status(row.valid_from, row.expiry_date, due, superseded, self._today), due

    def _list_item(self, row: CompanyDocument, c: "_Context") -> CompanyDocumentListItem:
        kind = c.types[row.document_type_id]
        status, due = self._status(row, kind, row.id in c.superseded)
        return CompanyDocumentListItem(
            id=row.id,
            document_type_id=kind.id,
            document_type_name=kind.name,
            document_group=kind.document_group,
            applies_to=kind.applies_to,
            title=row.title,
            document_number=row.document_number,
            owner_label=c.owner_label(row, kind),
            company_name=c.companies.get(row.company_id),
            branch_id=row.branch_id,
            branch_name=c.branches.get(row.branch_id) if row.branch_id else None,
            issue_date=row.issue_date,
            expiry_date=row.expiry_date,
            renewal_due_date=due,
            status=status,
            days_left=(row.expiry_date - self._today).days if row.expiry_date else None,
            responsible_employee_id=row.responsible_employee_id,
            responsible_name=c.employees.get(row.responsible_employee_id) if row.responsible_employee_id else None,
            is_confidential=row.is_confidential,
            file_count=c.files.get(row.id, 0),
            row_version=row.row_version,
        )

    def _detail(self, row: CompanyDocument) -> CompanyDocumentDetail:
        chain = self._chain(row)
        c = _Context.load(self._db, chain)
        item = self._list_item(row, c)
        kind = c.types[row.document_type_id]
        newer = self._superseded_by(row.id)
        return CompanyDocumentDetail(
            **dict(item),  # raw values: model_dump() would serialise row_version to base64 a second time
            company_id=row.company_id,
            region_id=row.region_id,
            region_name=c.regions.get(row.region_id) if row.region_id else None,
            principal_id=row.principal_id,
            principal_name=c.principals.get(row.principal_id) if row.principal_id else None,
            asset_id=row.asset_id,
            asset_label=c.assets.get(row.asset_id) if row.asset_id else None,
            issuer=row.issuer,
            valid_from=row.valid_from,
            entered_renewal_due_date=row.renewal_due_date,
            supersedes_document_id=row.supersedes_document_id,
            superseded_by_document_id=newer,
            remarks=row.remarks,
            created_at=row.created_at,
            can_edit=can_edit(self._user, row),
            history=[
                DocumentVersion(
                    id=v.id,
                    title=v.title,
                    document_number=v.document_number,
                    valid_from=v.valid_from,
                    expiry_date=v.expiry_date,
                    status=self._status(v, kind, v.id in c.superseded)[0],
                    file_count=c.files.get(v.id, 0),
                )
                for v in chain
            ],
        )

    def _chain(self, row: CompanyDocument) -> list[CompanyDocument]:
        """Every live version of the document, newest first: the renewals after it and the versions before it."""
        newer: list[CompanyDocument] = []
        current_id = row.id
        for _ in range(100):  # a chain is a handful of renewals; the bound guards against a loop in bad data
            next_id = self._superseded_by(current_id)
            if next_id is None:
                break
            found = self._db.get(CompanyDocument, next_id)
            assert found is not None
            newer.append(found)
            current_id = found.id
        older: list[CompanyDocument] = []
        previous = row.supersedes_document_id
        for _ in range(100):
            if previous is None:
                break
            found = self._db.get(CompanyDocument, previous)
            if found is None or not found.is_active:
                break
            older.append(found)
            previous = found.supersedes_document_id
        return [*reversed(newer), row, *older]

    @staticmethod
    def _sorted(items: list[CompanyDocumentListItem], sort: str | None) -> list[CompanyDocumentListItem]:
        text = sort or "expiryDate"
        key = text.lstrip("-")
        if key not in _SORT:
            raise ApiError(f"Can't sort by '{key}'.", errors={"sort": [f"One of {', '.join(sorted(_SORT))}."]})
        descending = text.startswith("-")
        far = dt.date.max
        keys = {
            # Documents without expiry go last either way round.
            "expiryDate": lambda i: (i.expiry_date is None, i.expiry_date or far, i.id),
            "title": lambda i: (i.title.lower(), i.id),
            "documentType": lambda i: (i.document_type_name.lower(), i.id),
            "status": lambda i: (i.status, i.id),
            "owner": lambda i: (i.owner_label.lower(), i.id),
            "createdAt": lambda i: (i.id,),
        }
        result = sorted(items, key=keys[key], reverse=descending)
        if key == "expiryDate" and descending:
            result = [i for i in result if i.expiry_date is not None] + [i for i in result if i.expiry_date is None]
        return result


def _person(first: str | None, last: str | None, code: str) -> str:
    return f"{' '.join(p for p in (first, last) if p) or code} ({code})"


@dataclass
class _Context:
    """Names, counts and renewals for a set of documents, read in a few queries instead of one per row."""

    types: dict[int, DocumentType]
    companies: dict[int, str]
    branches: dict[int, str]
    regions: dict[int, str]
    principals: dict[int, str]
    assets: dict[int, str]
    employees: dict[int, str]
    files: dict[int, int]
    superseded: set[int]

    @classmethod
    def load(cls, db: Session, rows: Sequence[CompanyDocument]) -> "_Context":
        def ids(values: Iterable[int | None]) -> list[int]:
            return sorted({v for v in values if v is not None}) or [0]

        doc_ids = ids(r.id for r in rows)
        # Fetch each result whole before the next query: SQL Server allows one open result per connection.
        types = {
            t.id: t
            for t in db.scalars(
                select(DocumentType).where(DocumentType.id.in_(ids(r.document_type_id for r in rows)))
            ).all()
        }
        return cls(
            types=types,
            companies=dict(
                db.execute(
                    select(Company.id, Company.legal_name).where(Company.id.in_(ids(r.company_id for r in rows)))
                ).all()
            ),
            branches=dict(
                db.execute(select(Branch.id, Branch.name).where(Branch.id.in_(ids(r.branch_id for r in rows)))).all()
            ),
            regions=dict(
                db.execute(select(Region.id, Region.name).where(Region.id.in_(ids(r.region_id for r in rows)))).all()
            ),
            principals=dict(
                db.execute(
                    select(Principal.id, Principal.name).where(Principal.id.in_(ids(r.principal_id for r in rows)))
                ).all()
            ),
            assets={
                a.id: f"{a.asset_tag}" + (f" · {a.description}" if a.description else "")
                for a in db.execute(
                    select(Asset.id, Asset.asset_tag, Asset.description).where(
                        Asset.id.in_(ids(r.asset_id for r in rows))
                    )
                ).all()
            },
            employees={
                e.id: _person(e.first_name, e.last_name, e.employee_code)
                for e in db.execute(
                    select(Employee.id, Employee.first_name, Employee.last_name, Employee.employee_code).where(
                        Employee.id.in_(ids(r.responsible_employee_id for r in rows))
                    )
                ).all()
            },
            files=dict(
                db.execute(
                    select(Attachment.entity_id, func.count(Attachment.id))
                    .where(
                        Attachment.entity_type == ENTITY_TYPE, Attachment.is_active, Attachment.entity_id.in_(doc_ids)
                    )
                    .group_by(Attachment.entity_id)
                ).all()
            ),
            superseded={
                i
                for i in db.scalars(
                    select(CompanyDocument.supersedes_document_id).where(
                        CompanyDocument.supersedes_document_id.in_(doc_ids), CompanyDocument.is_active
                    )
                ).all()
                if i is not None
            },
        )

    def owner_label(self, row: CompanyDocument, kind: DocumentType) -> str:
        if kind.applies_to == "Branch" and row.branch_id:
            return self.branches.get(row.branch_id, f"Branch {row.branch_id}")
        if kind.applies_to == "Region" and row.region_id:
            return self.regions.get(row.region_id, f"Region {row.region_id}")
        if kind.applies_to == "Principal" and row.principal_id:
            brand = self.principals.get(row.principal_id, f"Brand {row.principal_id}")
            return f"{brand} · {self.branches[row.branch_id]}" if row.branch_id in self.branches else brand
        if kind.applies_to == "Asset" and row.asset_id:
            return self.assets.get(row.asset_id, f"Asset {row.asset_id}")
        return self.companies.get(row.company_id, f"Company {row.company_id}")


__all__ = [
    "ENTITY_TYPE",
    "CompanyDocumentService",
    "can_edit",
    "can_view",
    "document_status",
    "renewal_due",
    "visibility",
]
