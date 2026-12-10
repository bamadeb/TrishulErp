"""Regions (Coastal, West): which warehouses, and through them which branches, belong to each region.

The warehouse is the single source of truth: a branch's region is the region of the warehouse that supplies it, and
moving a warehouse to another region moves all its branches with it. That keeps the two fields from drifting apart and
makes the client's final mapping a few warehouse moves, with no code change.
"""

from datetime import UTC, datetime

from sqlalchemy import case, func, select, update
from sqlalchemy.orm import Session, aliased

from trishul_api.auth import CurrentUser
from trishul_api.common.concurrency import check_row_version
from trishul_api.common.errors import ApiError, NotFound
from trishul_api.db.models import Branch, Location, Region
from trishul_api.modules.core.warehouses.schemas import RegionBranch, RegionOut, WarehouseRegionUpdate


class RegionService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor

    def regions(self) -> list[RegionOut]:
        rows = self._db.scalars(select(Region).where(Region.is_active).order_by(Region.name)).all()
        counts = {
            region_id: (warehouses, sites)
            for region_id, warehouses, sites in self._db.execute(
                select(
                    Branch.region_id,
                    func.sum(func.iif(Branch.branch_type == "Warehouse", 1, 0)),
                    func.count(Branch.id),
                )
                .where(Branch.region_id.is_not(None), Branch.is_active)
                .group_by(Branch.region_id)
            ).all()
        }
        return [
            RegionOut(
                id=r.id,
                code=r.code,
                name=r.name,
                warehouse_count=int(counts.get(r.id, (0, 0))[0] or 0),
                branch_count=int(counts.get(r.id, (0, 0))[1] or 0) - int(counts.get(r.id, (0, 0))[0] or 0),
            )
            for r in rows
        ]

    def branches(self, region_id: int) -> list[RegionBranch]:
        region = self._db.get(Region, region_id)
        if region is None or not region.is_active:
            raise NotFound("Region not found.")
        return self._sites(Branch.region_id == region_id)

    def move_warehouse(self, warehouse_id: int, expected: bytes, data: WarehouseRegionUpdate) -> RegionBranch:
        warehouse = self._db.get(Branch, warehouse_id)
        if warehouse is None or warehouse.branch_type != "Warehouse":
            raise NotFound("Warehouse not found.")
        check_row_version(warehouse.row_version, expected)
        region = self._db.get(Region, data.region_id)
        if region is None or not region.is_active:
            raise ApiError(
                "Choose an active region.", errors={"regionId": [f"Unknown or inactive region {data.region_id}"]}
            )
        now = datetime.now(UTC).replace(tzinfo=None)
        warehouse.region_id = region.id
        warehouse.updated_at = now
        warehouse.updated_by_user_id = self._actor.id
        self._db.execute(
            update(Branch)
            .where(Branch.parent_warehouse_id == warehouse.id)
            .values(region_id=region.id, updated_at=now, updated_by_user_id=self._actor.id)
        )
        self._db.commit()
        self._db.refresh(warehouse)
        return self._sites(Branch.id == warehouse.id)[0]

    def _sites(self, condition) -> list[RegionBranch]:
        supplier = aliased(Branch)
        locations = (
            select(Location.branch_id, func.count(Location.id).label("n")).group_by(Location.branch_id).subquery()
        )
        rows = self._db.execute(
            select(Branch, supplier.name, func.coalesce(locations.c.n, 0))
            .outerjoin(supplier, supplier.id == Branch.parent_warehouse_id)
            .outerjoin(locations, locations.c.branch_id == Branch.id)
            .where(condition, Branch.is_active)
            .order_by(case((Branch.branch_type == "Warehouse", 0), else_=1), Branch.name)
        ).all()
        return [
            RegionBranch(
                id=b.id,
                code=b.code,
                name=b.name,
                branch_type=b.branch_type,
                warehouse_id=b.id if b.branch_type == "Warehouse" else b.parent_warehouse_id,
                warehouse_name=b.name if b.branch_type == "Warehouse" else warehouse_name,
                location_count=int(n),
                is_active=b.is_active,
                row_version=b.row_version,
            )
            for b, warehouse_name, n in rows
        ]
