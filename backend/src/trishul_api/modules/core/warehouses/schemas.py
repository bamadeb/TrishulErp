import datetime as dt
from typing import Literal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, RowVersion

PremisesTenure = Literal["Owned", "Rented", "Leased", "Shared"]


class BranchPremises(ApiModel):
    """Whether the premises are owned or rented, and the lease: what the document rules ask about."""

    tenure: PremisesTenure | None = Field(description="Blank: not recorded yet.")
    owner_name: str | None = Field(description="Landlord, for rented or leased premises.")
    lease_start: dt.date | None
    lease_end: dt.date | None


class BranchPremisesUpdate(InputModel):
    tenure: PremisesTenure | None = Field(description="Blank: not recorded.")
    owner_name: str | None = Field(None, max_length=120)
    lease_start: dt.date | None = None
    lease_end: dt.date | None = None


class WarehouseCompany(ApiModel):
    """A company a warehouse or branch can belong to."""

    id: int
    code: str
    name: str


class WarehouseOut(ApiModel):
    """A warehouse: a core.branch row of type Warehouse."""

    id: int
    code: str
    name: str
    company_id: int
    company_name: str | None
    is_active: bool
    branch_count: int = Field(description="Active branches this warehouse supplies.")
    premises: BranchPremises
    row_version: RowVersion


class WarehouseBranch(ApiModel):
    """A branch or service point, and the warehouse that supplies it (if any)."""

    id: int
    code: str
    name: str
    branch_type: str
    company_id: int
    company_name: str | None
    warehouse_id: int | None
    is_active: bool
    premises: BranchPremises
    row_version: RowVersion


class WarehouseMap(ApiModel):
    warehouses: list[WarehouseOut]
    branches: list[WarehouseBranch]
    companies: list[WarehouseCompany]


class WarehouseCreate(InputModel):
    code: str = Field(min_length=1, max_length=10)
    name: str = Field(min_length=1, max_length=120)
    company_id: int | None = Field(
        None, gt=0, description="The company it belongs to; blank = the head office's company."
    )


class WarehouseUpdate(InputModel):
    """Only the fields sent are changed."""

    code: str | None = Field(None, min_length=1, max_length=10)
    name: str | None = Field(None, min_length=1, max_length=120)
    company_id: int | None = Field(None, gt=0, description="Move the warehouse to another company.")
    is_active: bool | None = None


class BranchWarehouseUpdate(InputModel):
    warehouse_id: int | None = Field(description="The supplying warehouse; null for none.")


class WarehouseBranchCreate(InputModel):
    """A new branch (or service point), optionally supplied by a warehouse straight away."""

    code: str = Field(min_length=1, max_length=10)
    name: str = Field(min_length=1, max_length=120)
    branch_type: Literal["Branch", "Service point"] = "Branch"
    warehouse_id: int | None = Field(None, gt=0, description="The supplying warehouse; blank for none yet.")
    company_id: int | None = Field(
        None, gt=0, description="The company it belongs to; blank = the warehouse's company."
    )


class RegionOut(ApiModel):
    """A region (Coastal, West): the dealer grouping of warehouses and the branches they supply."""

    id: int
    code: str
    name: str
    warehouse_count: int = Field(description="Active warehouses in the region.")
    branch_count: int = Field(description="Active branches and service points in the region.")


class RegionBranch(ApiModel):
    """A warehouse, branch or service point in a region, with the warehouse that supplies it."""

    id: int
    code: str
    name: str
    branch_type: str
    warehouse_id: int | None
    warehouse_name: str | None
    location_count: int = Field(description="Stock locations the site holds.")
    is_active: bool
    row_version: RowVersion


class WarehouseRegionUpdate(InputModel):
    region_id: int = Field(gt=0, description="The region the warehouse, and every branch it supplies, moves to.")
