"""Inventory masters: units of measure and conversions, item categories, locations and racks, suppliers,
and sales price lists."""

import datetime as dt
from decimal import Decimal
from typing import Literal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, RowVersion
from trishul_api.db.models import (
    BinBinType,
    BranchBranchType,
    ItemCategoryItemNature,
    LocationLocationType,
    PriceListPriceListType,
)

StatusFilter = Literal["active", "inactive", "all"]

_CODE = Field(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9][A-Za-z0-9_./-]*$")


class StatusQuery(ApiModel):
    status: StatusFilter = "active"


# ---------------------------------------------------------------- units of measure


class UomOut(ApiModel):
    id: int
    code: str
    name: str
    decimals: int = Field(description="Decimal places allowed in quantities (0 = whole numbers).")
    is_active: bool
    row_version: RowVersion


class UomCreate(InputModel):
    code: str = Field(min_length=1, max_length=10, pattern=r"^[A-Za-z0-9][A-Za-z0-9_./-]*$")
    name: str = Field(min_length=1, max_length=40)
    decimals: int = Field(0, ge=0, le=3)


class UomUpdate(InputModel):
    name: str | None = Field(None, min_length=1, max_length=40)
    decimals: int | None = Field(None, ge=0, le=3)
    is_active: bool | None = None


# ---------------------------------------------------------------- HSN / SAC codes

HsnCodeType = Literal["HSN", "SAC"]


class HsnOut(ApiModel):
    id: int
    code: str
    code_type: HsnCodeType = Field(description="HSN for goods, SAC for services.")
    description: str | None
    gst_pct: Decimal = Field(description="GST % that applies to this code (CGST + SGST, or IGST).")
    item_count: int = Field(description="Items using this code.")
    is_active: bool
    row_version: RowVersion


class HsnCreate(InputModel):
    code: str = Field(pattern=r"^\d{4,8}$", description="4, 6 or 8 digits.")
    code_type: HsnCodeType = "HSN"
    description: str | None = Field(None, max_length=300)
    gst_pct: Decimal = Field(ge=0, le=100, max_digits=5, decimal_places=2)


class HsnUpdate(InputModel):
    """Only the fields sent are changed. The code itself can't change (documents print it)."""

    code_type: HsnCodeType | None = None
    description: str | None = Field(None, max_length=300)
    gst_pct: Decimal | None = Field(None, ge=0, le=100, max_digits=5, decimal_places=2)
    is_active: bool | None = None


class ConversionQuery(StatusQuery):
    item_id: int | None = Field(None, description="Conversions for this item plus the general ones.")


class ConversionOut(ApiModel):
    """1 from-unit = factor to-units. itemId null: applies to every item."""

    id: int
    item_id: int | None
    item_code: str | None
    item_description: str | None
    from_uom_id: int
    from_uom_code: str
    to_uom_id: int
    to_uom_code: str
    factor: Decimal
    is_active: bool
    row_version: RowVersion


class ConversionCreate(InputModel):
    item_id: int | None = Field(None, description="Leave out for a conversion that applies to every item.")
    from_uom_id: int
    to_uom_id: int
    factor: Decimal = Field(gt=0, max_digits=18, decimal_places=6, description="1 from-unit = factor to-units.")


class ConversionUpdate(InputModel):
    factor: Decimal | None = Field(None, gt=0, max_digits=18, decimal_places=6)
    is_active: bool | None = None


# ---------------------------------------------------------------- item categories


class CategoryOut(ApiModel):
    id: int
    code: str
    name: str
    parent_category_id: int | None
    parent_name: str | None
    path: str = Field(description="Names from the top category down, e.g. 'Spare parts / Filters'.")
    level: int = Field(description="0 for a top category, 1 for a subcategory, ...")
    item_nature: ItemCategoryItemNature
    default_uom_id: int | None
    default_uom_code: str | None
    default_hsn_sac_id: int | None
    default_hsn_code: str | None
    item_count: int
    is_active: bool
    row_version: RowVersion


class CategoryCreate(InputModel):
    code: str = _CODE
    name: str = Field(min_length=1, max_length=100)
    parent_category_id: int | None = Field(None, description="Set to make this a subcategory.")
    item_nature: ItemCategoryItemNature = "Spare part"
    default_uom_id: int | None = None
    default_hsn_sac_id: int | None = Field(None, description="HSN / SAC a new item of this category starts with.")


class CategoryUpdate(InputModel):
    """Only the fields sent are changed; send parentCategoryId null to make it a top category."""

    name: str | None = Field(None, min_length=1, max_length=100)
    parent_category_id: int | None = None
    item_nature: ItemCategoryItemNature | None = None
    default_uom_id: int | None = None
    default_hsn_sac_id: int | None = None
    is_active: bool | None = None


# ---------------------------------------------------------------- locations and racks


class LocationQuery(StatusQuery):
    branch_id: int | None = None


class LocationOut(ApiModel):
    id: int
    branch_id: int
    branch_code: str
    branch_name: str
    branch_type: BranchBranchType
    code: str
    name: str
    location_type: LocationLocationType
    address: str | None
    is_stock_location: bool
    requires_bin: bool = Field(description="Every movement here must name a bin; off = a bin is optional.")
    rack_count: int = Field(description="Active bins (rack bins, loose bins and spots).")
    storage_rack_count: int = Field(0, description="Active racks.")
    is_active: bool
    row_version: RowVersion


class LocationCreate(InputModel):
    branch_id: int = Field(description="The branch or warehouse the location belongs to.")
    code: str = Field(min_length=1, max_length=10, pattern=r"^[A-Za-z0-9][A-Za-z0-9_./-]*$")
    name: str = Field(min_length=1, max_length=120)
    location_type: LocationLocationType = "Main store"
    address: str | None = Field(None, max_length=500)
    is_stock_location: bool = True
    requires_bin: bool = False


class LocationUpdate(InputModel):
    name: str | None = Field(None, min_length=1, max_length=120)
    location_type: LocationLocationType | None = None
    address: str | None = Field(None, max_length=500)
    is_stock_location: bool | None = None
    requires_bin: bool | None = None
    is_active: bool | None = None


class RackQuery(StatusQuery):
    storage_rack_id: int | None = Field(None, description="Only the bins of this rack.")
    loose: bool = Field(False, description="Only bins that belong to no rack (loose bins, yard spots).")


class RackOut(ApiModel):
    """A bin: a position in a rack, or a loose bin / yard spot of the location (no rack)."""

    id: int
    location_id: int
    location_code: str
    code: str = Field(description="Unique across every location.")
    rack: str | None
    shelf: str | None
    description: str | None
    storage_rack_id: int | None
    storage_rack_code: str | None
    level_no: int | None
    position_no: int | None
    bin_type: BinBinType
    max_qty: Decimal | None
    is_blocked: bool
    blocked_reason: str | None
    is_receiving: bool = Field(False, description="GRNs put stock here before put-away.")
    item_count: int = Field(0, description="Items with stock in the bin.")
    qty_on_hand: Decimal = Field(Decimal(0), description="Total quantity in the bin, all items.")
    is_active: bool
    row_version: RowVersion


_QTY_LIMIT = Field(None, gt=0, max_digits=18, decimal_places=3)


class RackCreate(InputModel):
    """A loose bin or yard spot (rack bins are generated by their rack)."""

    code: str = Field(min_length=1, max_length=30, pattern=r"^[A-Za-z0-9][A-Za-z0-9_./-]*$")
    rack: str | None = Field(None, max_length=10)
    shelf: str | None = Field(None, max_length=10)
    description: str | None = Field(None, max_length=100)
    bin_type: BinBinType = "Mixed"
    max_qty: Decimal | None = _QTY_LIMIT
    is_receiving: bool = False


class RackUpdate(InputModel):
    code: str | None = Field(None, min_length=1, max_length=30, pattern=r"^[A-Za-z0-9][A-Za-z0-9_./-]*$")
    rack: str | None = Field(None, max_length=10)
    shelf: str | None = Field(None, max_length=10)
    description: str | None = Field(None, max_length=100)
    bin_type: BinBinType | None = None
    max_qty: Decimal | None = _QTY_LIMIT
    is_blocked: bool | None = None
    blocked_reason: str | None = Field(None, max_length=200)
    is_receiving: bool | None = None
    is_active: bool | None = None


# ---------------------------------------------------------------- sales price lists


class PriceListOut(ApiModel):
    id: int
    code: str
    name: str
    price_list_type: PriceListPriceListType
    principal_id: int | None
    principal_code: str | None
    includes_tax: bool
    valid_from: dt.date | None
    valid_to: dt.date | None
    item_count: int
    is_active: bool
    row_version: RowVersion


class PriceListCreate(InputModel):
    code: str = _CODE
    name: str = Field(min_length=1, max_length=80)
    price_list_type: PriceListPriceListType = "Retail"
    principal_id: int | None = Field(None, description="Brand; leave out for a list of common items.")
    includes_tax: bool = False
    valid_from: dt.date | None = None
    valid_to: dt.date | None = None


class PriceListUpdate(InputModel):
    name: str | None = Field(None, min_length=1, max_length=80)
    price_list_type: PriceListPriceListType | None = None
    includes_tax: bool | None = None
    valid_from: dt.date | None = None
    valid_to: dt.date | None = None
    is_active: bool | None = None


class BranchOption(ApiModel):
    id: int
    code: str
    name: str
    branch_type: BranchBranchType


class LookupOption(ApiModel):
    id: int
    code: str
    label: str
