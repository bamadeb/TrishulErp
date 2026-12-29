"""Warehouses and which branch each one supplies, on core.branch.

A warehouse is a branch of type Warehouse; a branch points at its supplying warehouse through
parent_warehouse_id. A warehouse can itself be a branch. Warehouses and the head office have no supplier.
"""

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.concurrency import check_row_version
from trishul_api.common.errors import AlreadyExists, ApiError, NotFound
from trishul_api.db.models import Branch, Company
from trishul_api.modules.core.warehouses.schemas import (
    BranchPremises,
    BranchPremisesUpdate,
    BranchWarehouseUpdate,
    WarehouseBranch,
    WarehouseBranchCreate,
    WarehouseCompany,
    WarehouseCreate,
    WarehouseMap,
    WarehouseOut,
    WarehouseUpdate,
)

SUPPLIED_TYPES = ("Branch", "Service point")


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class WarehouseService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    def overview(self) -> WarehouseMap:
        # Fully fetch each result before the next query: SQL Server allows one open result per connection.
        warehouses = self._db.scalars(
            select(Branch).where(Branch.branch_type == "Warehouse").order_by(Branch.name)
        ).all()
        branches = self._db.scalars(
            select(Branch).where(Branch.branch_type.in_(SUPPLIED_TYPES)).order_by(Branch.name)
        ).all()
        counts = dict(
            self._db.execute(
                select(Branch.parent_warehouse_id, func.count(Branch.id))
                .where(Branch.parent_warehouse_id.is_not(None), Branch.is_active)
                .group_by(Branch.parent_warehouse_id)
            ).all()
        )
        companies = self._db.scalars(select(Company).where(Company.is_active).order_by(Company.legal_name)).all()
        names: dict[int, str | None] = {c.id: c.legal_name for c in companies}
        for company_id in {b.company_id for b in (*warehouses, *branches)} - set(names):
            other = self._db.get(Company, company_id)  # an inactive company still shows its name
            names[company_id] = other.legal_name if other else None
        return WarehouseMap(
            warehouses=[self._out(w, counts.get(w.id, 0), names) for w in warehouses],
            branches=[self._branch(b, names) for b in branches],
            companies=[WarehouseCompany(id=c.id, code=c.code, name=c.legal_name) for c in companies],
        )

    def create(self, data: WarehouseCreate) -> WarehouseOut:
        code = data.code.strip()
        self._check_code(code, None)
        owner = (
            self._db.scalars(
                select(Branch).where(Branch.branch_type == "Head office").order_by(Branch.id).limit(1)
            ).first()
            or self._db.scalars(select(Branch).order_by(Branch.id).limit(1)).first()
        )
        if owner is None:
            raise ApiError("There is no head office or branch to take the company and state from.")
        row = Branch(
            company_id=self._company(data.company_id).id if data.company_id is not None else owner.company_id,
            state_id=owner.state_id,
            code=code,
            name=data.name.strip(),
            branch_type="Warehouse",
            created_by_user_id=self._actor.id,
        )
        self._save(row)
        return self._out(row, self._supplied(row.id), self._names())

    def create_branch(self, data: WarehouseBranchCreate) -> WarehouseBranch:
        """Add a branch or service point. Company and state come from its warehouse, else the head office."""
        code = data.code.strip()
        self._check_code(code, None)
        warehouse = self._active_warehouse(data.warehouse_id) if data.warehouse_id is not None else None
        owner = warehouse or (
            self._db.scalars(
                select(Branch).where(Branch.branch_type == "Head office").order_by(Branch.id).limit(1)
            ).first()
            or self._db.scalars(select(Branch).order_by(Branch.id).limit(1)).first()
        )
        if owner is None:
            raise ApiError("There is no head office or warehouse to take the company and state from.")
        row = Branch(
            company_id=self._company(data.company_id).id if data.company_id is not None else owner.company_id,
            state_id=owner.state_id,
            code=code,
            name=data.name.strip(),
            branch_type=data.branch_type,
            parent_warehouse_id=warehouse.id if warehouse else None,
            region_id=warehouse.region_id if warehouse else None,
            created_by_user_id=self._actor.id,
        )
        self._save(row)
        return self._branch(row, self._names())

    def update(self, warehouse_id: int, expected: bytes, data: WarehouseUpdate) -> WarehouseOut:
        row = self._warehouse(warehouse_id)
        check_row_version(row.row_version, expected)
        if data.code is not None and data.code.strip() != row.code:
            self._check_code(data.code.strip(), row.id)
            row.code = data.code.strip()
        if data.name is not None:
            row.name = data.name.strip()
        if data.company_id is not None:
            row.company_id = self._company(data.company_id).id
        if data.is_active is not None:
            if not data.is_active and self._supplied(row.id):
                raise ApiError(
                    "This warehouse still supplies active branches. Move them to another warehouse first.",
                    errors={"isActive": ["Move its branches first."]},
                )
            row.is_active = data.is_active
        self._touch(row)
        self._save(row)
        return self._out(row, self._supplied(row.id), self._names())

    def assign_branch(self, branch_id: int, expected: bytes, data: BranchWarehouseUpdate) -> WarehouseBranch:
        row = self._db.get(Branch, branch_id)
        if row is None or row.branch_type not in SUPPLIED_TYPES:
            raise NotFound("Branch not found.")
        check_row_version(row.row_version, expected)
        if data.warehouse_id is not None:
            self._active_warehouse(data.warehouse_id)
        row.parent_warehouse_id = data.warehouse_id
        row.region_id = self._active_warehouse(data.warehouse_id).region_id if data.warehouse_id is not None else None
        self._touch(row)
        self._save(row)
        return self._branch(row, self._names())

    def update_premises(self, branch_id: int, expected: bytes, data: BranchPremisesUpdate) -> BranchPremises:
        """Owned, rented, leased or shared, for a warehouse, branch, service point or the head office."""
        row = self._db.get(Branch, branch_id)
        if row is None:
            raise NotFound("Branch not found.")
        check_row_version(row.row_version, expected)
        if data.lease_start and data.lease_end and data.lease_start > data.lease_end:
            raise ApiError("The lease starts after it ends.", errors={"leaseStart": ["After the lease end."]})
        rented = data.tenure in ("Rented", "Leased")
        if not rented and (data.owner_name or data.lease_start or data.lease_end):
            raise ApiError(
                "Landlord and lease dates are for rented or leased premises.",
                errors={"tenure": ["Choose Rented or Leased to record a lease."]},
            )
        row.premises_tenure = data.tenure  # type: ignore[attr-defined]
        row.premises_owner_name = data.owner_name or None  # type: ignore[attr-defined]
        row.lease_start = data.lease_start  # type: ignore[attr-defined]
        row.lease_end = data.lease_end  # type: ignore[attr-defined]
        self._touch(row)
        self._save(row)
        return _premises(row)

    def _company(self, company_id: int) -> Company:
        company = self._db.get(Company, company_id)
        if company is None or not company.is_active:
            raise ApiError(
                "Choose an active company.", errors={"companyId": [f"Unknown or inactive company {company_id}"]}
            )
        return company

    def _names(self) -> dict[int, str | None]:
        return {c.id: c.legal_name for c in self._db.scalars(select(Company)).all()}

    def _active_warehouse(self, warehouse_id: int) -> Branch:
        target = self._db.get(Branch, warehouse_id)
        if target is None or target.branch_type != "Warehouse" or not target.is_active:
            raise ApiError(
                "Choose an active warehouse.",
                errors={"warehouseId": [f"Location {warehouse_id} is not an active warehouse."]},
            )
        return target

    def _warehouse(self, warehouse_id: int) -> Branch:
        row = self._db.get(Branch, warehouse_id)
        if row is None or row.branch_type != "Warehouse":
            raise NotFound("Warehouse not found.")
        return row

    def _check_code(self, code: str, own_id: int | None) -> None:
        query = select(Branch.id).where(Branch.code == code)
        if own_id is not None:
            query = query.where(Branch.id != own_id)
        if self._db.scalar(query.limit(1)) is not None:
            raise AlreadyExists(f"Code '{code}' is already used by a branch or warehouse.")

    def _supplied(self, warehouse_id: int) -> int:
        return int(
            self._db.scalar(
                select(func.count(Branch.id)).where(Branch.parent_warehouse_id == warehouse_id, Branch.is_active)
            )
            or 0
        )

    def _touch(self, row: Branch) -> None:
        row.updated_at = _now()
        row.updated_by_user_id = self._actor.id

    def _save(self, row: Branch) -> None:
        self._db.add(row)
        try:
            self._db.flush()
            self._db.commit()
        except IntegrityError as error:
            self._db.rollback()
            raise AlreadyExists("The change could not be saved. The code may already be in use.") from error
        self._db.refresh(row)

    @staticmethod
    def _out(row: Branch, branch_count: int, names: dict[int, str | None]) -> WarehouseOut:
        return WarehouseOut(
            id=row.id,
            code=row.code,
            name=row.name,
            company_id=row.company_id,
            company_name=names.get(row.company_id),
            is_active=row.is_active,
            branch_count=branch_count,
            premises=_premises(row),
            row_version=row.row_version,
        )

    @staticmethod
    def _branch(row: Branch, names: dict[int, str | None]) -> WarehouseBranch:
        return WarehouseBranch(
            id=row.id,
            code=row.code,
            name=row.name,
            branch_type=row.branch_type,
            company_id=row.company_id,
            company_name=names.get(row.company_id),
            warehouse_id=row.parent_warehouse_id,
            is_active=row.is_active,
            premises=_premises(row),
            row_version=row.row_version,
        )


def _premises(row: Branch) -> BranchPremises:
    return BranchPremises(
        tenure=row.premises_tenure,  # type: ignore[attr-defined]
        owner_name=row.premises_owner_name,  # type: ignore[attr-defined]
        lease_start=row.lease_start,  # type: ignore[attr-defined]
        lease_end=row.lease_end,  # type: ignore[attr-defined]
    )
