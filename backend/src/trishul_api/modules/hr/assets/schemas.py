import datetime as dt
from decimal import Decimal
from typing import Literal

from pydantic import Field

from trishul_api.common.schemas import ApiModel, InputModel, PageQuery, RowVersion, UtcDateTime
from trishul_api.db.models.asset import AssetCondition, AssetStatusFull, MaintenanceType, VerificationResult

WarrantyStatus = Literal["Under warranty", "Ending soon", "Expired"]
AmcStatus = Literal["Upcoming", "Active", "Ending soon", "Ended"]
ServiceStatus = Literal["Due soon", "Overdue"]
ReplacementStatus = Literal["Due", "Due soon"]


# ---------------------------------------------------------------- categories


class AssetCategoryOut(ApiModel):
    id: int
    code: str
    name: str
    tag_prefix: str = Field(description="New asset tags of this kind start with it, e.g. IT-00042.")
    default_life_months: int | None
    amc_expected: bool
    description: str | None
    asset_count: int = Field(description="Assets of this kind still in use.")
    is_active: bool
    row_version: RowVersion


class AssetCategoryIn(InputModel):
    code: str = Field(min_length=1, max_length=30, pattern=r"^[A-Za-z0-9_]+$")
    name: str = Field(min_length=1, max_length=80)
    tag_prefix: str = Field(min_length=1, max_length=10, pattern=r"^[A-Za-z0-9]+$")
    default_life_months: int | None = Field(None, ge=1, le=600)
    amc_expected: bool = False
    description: str | None = Field(None, max_length=200)
    is_active: bool = True


# ---------------------------------------------------------------- assets


class AssetQuery(PageQuery):
    """Filters of the asset register. Search looks in the tag, description, serial number, make and model."""

    asset_category_id: int | None = Field(None, gt=0)
    branch_id: int | None = Field(None, gt=0)
    department_id: int | None = Field(None, gt=0)
    status: AssetStatusFull | None = None
    holder_employee_id: int | None = Field(None, gt=0, description="Assets this employee holds now.")
    warranty_within_days: int | None = Field(
        None, ge=0, le=3650, description="Warranty ends between today and this many days from now."
    )
    replacement: ReplacementStatus | None = Field(
        None, description="Due: past replacement date; Due soon: within 90 days."
    )
    include_disposed: bool = Field(False, description="Also list retired, lost and disposed assets.")


class AssetListItem(ApiModel):
    id: int
    asset_tag: str
    description: str | None
    asset_category_id: int | None
    category_name: str | None
    make: str | None
    model: str | None
    serial_no: str | None
    status: AssetStatusFull
    condition: AssetCondition | None
    company_name: str | None
    branch_id: int | None
    branch_name: str | None
    location_text: str | None
    department_name: str | None
    holder_employee_id: int | None = Field(description="Who holds it now (Assigned).")
    holder_name: str | None
    purchase_date: dt.date | None
    purchase_value: Decimal | None
    age_months: int | None = Field(description="Whole months since purchase.")
    warranty_end_date: dt.date | None
    warranty_status: WarrantyStatus | None
    replacement_due_date: dt.date | None = Field(
        description="As entered, else purchase date plus the expected life (the asset's, else its category's)."
    )
    replacement_status: ReplacementStatus | None
    amc_end_date: dt.date | None = Field(description="End of the latest maintenance contract.")
    amc_status: AmcStatus | None
    maintenance_cost: Decimal = Field(description="Spent on services and repairs so far.")
    next_service_date: dt.date | None = Field(description="As set at the last service.")
    service_status: ServiceStatus | None = Field(description="Due soon: within 7 days.")
    row_version: RowVersion


class AssetAmcOut(ApiModel):
    """A maintenance contract on an asset."""

    id: int
    supplier_id: int | None
    vendor: str | None = Field(description="The supplier's name, else the vendor name as typed.")
    vendor_name: str | None
    contract_no: str | None
    start_date: dt.date | None
    end_date: dt.date
    cost: Decimal | None
    visits_included: int | None
    visits_used: int = Field(description="Services recorded under this contract.")
    coverage: str | None
    remarks: str | None
    status: AmcStatus
    days_left: int = Field(description="Days to the end date; negative once ended.")
    row_version: RowVersion


class AssetAmcIn(InputModel):
    supplier_id: int | None = Field(None, gt=0, description="The vendor, if a supplier; else give vendorName.")
    vendor_name: str | None = Field(None, max_length=120)
    contract_no: str | None = Field(None, max_length=60)
    start_date: dt.date | None = None
    end_date: dt.date
    cost: Decimal | None = Field(None, ge=0, max_digits=18, decimal_places=2)
    visits_included: int | None = Field(None, ge=0, le=365)
    coverage: str | None = Field(None, max_length=200)
    remarks: str | None = Field(None, max_length=300)


class AssetMaintenanceOut(ApiModel):
    """A service or repair of an asset."""

    id: int
    maintenance_date: dt.date
    maintenance_type: MaintenanceType
    supplier_id: int | None
    vendor: str | None
    vendor_name: str | None
    cost: Decimal | None
    downtime_days: int | None
    description: str
    next_due_date: dt.date | None
    asset_amc_id: int | None
    amc_contract_no: str | None
    row_version: RowVersion


class AssetMaintenanceIn(InputModel):
    maintenance_date: dt.date
    maintenance_type: MaintenanceType
    supplier_id: int | None = Field(None, gt=0)
    vendor_name: str | None = Field(None, max_length=120)
    cost: Decimal | None = Field(None, ge=0, max_digits=18, decimal_places=2)
    downtime_days: int | None = Field(None, ge=0, le=3650, description="Days the asset was out of use.")
    description: str = Field(min_length=1, max_length=500)
    next_due_date: dt.date | None = Field(None, description="When the next service is due.")
    asset_amc_id: int | None = Field(None, gt=0, description="The contract it was done under, if any.")


class AssetAssignmentOut(ApiModel):
    id: int
    employee_id: int
    employee_name: str
    assigned_on: dt.date
    returned_on: dt.date | None
    condition_on_issue: str | None
    condition_on_return: str | None
    remarks: str | None
    issued_by_name: str | None


class AssetMovementOut(ApiModel):
    id: int
    moved_on: dt.date
    from_text: str = Field(description="Where it was: branch · place · department.")
    to_text: str
    reason: str | None
    moved_by_name: str | None
    created_at: UtcDateTime


class AssetDetail(AssetListItem):
    company_id: int | None
    department_id: int | None
    supplier_id: int | None
    supplier_name: str | None
    invoice_no: str | None
    expected_life_months: int | None
    entered_replacement_due_date: dt.date | None
    responsible_employee_id: int | None
    responsible_name: str | None
    disposal_date: dt.date | None
    disposal_value: Decimal | None
    disposal_reason: str | None
    notes: str | None
    created_at: UtcDateTime
    can_edit: bool
    assignments: list[AssetAssignmentOut] = Field(description="Who has held it, latest first.")
    movements: list[AssetMovementOut] = Field(description="Where it has been, latest first.")
    amcs: list[AssetAmcOut] = Field(description="Maintenance contracts, latest first.")
    maintenance: list[AssetMaintenanceOut] = Field(description="Services and repairs, latest first.")
    maintenance_cost_12_months: Decimal = Field(description="Spent on services and repairs in the last 12 months.")


class AssetIn(InputModel):
    """A new asset, In store at its branch. Leave the tag blank for the next one of its category (e.g. IT-00042)."""

    asset_category_id: int = Field(gt=0)
    asset_tag: str | None = Field(None, min_length=1, max_length=30)
    description: str = Field(min_length=1, max_length=200)
    make: str | None = Field(None, max_length=60)
    model: str | None = Field(None, max_length=80)
    serial_no: str | None = Field(None, max_length=60)
    branch_id: int = Field(gt=0, description="Where it is; the company is the branch's.")
    location_text: str | None = Field(None, max_length=120, description="Where in the branch: room, floor, bay.")
    department_id: int | None = Field(None, gt=0)
    supplier_id: int | None = Field(None, gt=0)
    invoice_no: str | None = Field(None, max_length=40)
    purchase_date: dt.date | None = None
    purchase_value: Decimal | None = Field(None, ge=0, max_digits=18, decimal_places=2)
    warranty_end_date: dt.date | None = None
    expected_life_months: int | None = Field(None, ge=1, le=600, description="Blank: the category's usual life.")
    replacement_due_date: dt.date | None = Field(None, description="Blank: purchase date plus the expected life.")
    condition: AssetCondition | None = "Good"
    responsible_employee_id: int | None = Field(None, gt=0)
    notes: str | None = Field(None, max_length=500)


class AssetUpdate(InputModel):
    """Correct an asset's details. Where it is, who holds it and its status change through the actions."""

    asset_category_id: int = Field(gt=0)
    asset_tag: str = Field(min_length=1, max_length=30)
    description: str = Field(min_length=1, max_length=200)
    make: str | None = Field(None, max_length=60)
    model: str | None = Field(None, max_length=80)
    serial_no: str | None = Field(None, max_length=60)
    supplier_id: int | None = Field(None, gt=0)
    invoice_no: str | None = Field(None, max_length=40)
    purchase_date: dt.date | None = None
    purchase_value: Decimal | None = Field(None, ge=0, max_digits=18, decimal_places=2)
    warranty_end_date: dt.date | None = None
    expected_life_months: int | None = Field(None, ge=1, le=600)
    replacement_due_date: dt.date | None = None
    condition: AssetCondition | None = None
    responsible_employee_id: int | None = Field(None, gt=0)
    notes: str | None = Field(None, max_length=500)


class AssetAssign(InputModel):
    employee_id: int = Field(gt=0)
    assigned_on: dt.date
    condition_on_issue: str | None = Field(None, max_length=200)
    remarks: str | None = Field(None, max_length=300)


class AssetReturn(InputModel):
    returned_on: dt.date
    condition_on_return: str | None = Field(None, max_length=200)
    condition: AssetCondition | None = Field(None, description="The asset's condition now (blank: unchanged).")
    to_repair: bool = Field(False, description="Send it for repair instead of back to the store.")


class AssetTransfer(InputModel):
    """Move an asset to another branch, place or department. The company follows the branch."""

    moved_on: dt.date
    branch_id: int = Field(gt=0)
    location_text: str | None = Field(None, max_length=120)
    department_id: int | None = Field(None, gt=0)
    reason: str | None = Field(None, max_length=200)


class AssetRepair(InputModel):
    """Send an asset in the store for repair, or bring it back from repair."""

    in_repair: bool
    note: str | None = Field(None, max_length=200)


class AssetDispose(InputModel):
    """Take an asset out of use for good. One still held is taken back from its holder on the same day."""

    status: Literal["Retired", "Lost", "Disposed"]
    disposal_date: dt.date
    disposal_value: Decimal | None = Field(None, ge=0, max_digits=18, decimal_places=2)
    disposal_reason: str = Field(min_length=3, max_length=200)


class EmployeeAssetOut(ApiModel):
    """An asset an employee holds or held."""

    asset_id: int
    asset_tag: str
    description: str | None
    category_name: str | None
    serial_no: str | None
    purchase_value: Decimal | None
    assigned_on: dt.date
    returned_on: dt.date | None
    condition_on_return: str | None


# ---------------------------------------------------------------- options and import


class AssetOption(ApiModel):
    id: int
    name: str


class AssetBranchOption(ApiModel):
    id: int
    name: str
    company_id: int


class AssetFormOptions(ApiModel):
    categories: list[AssetCategoryOut]
    branches: list[AssetBranchOption]
    departments: list[AssetOption]
    employees: list[AssetOption]
    suppliers: list[AssetOption]
    can_manage: bool


class AssetImportRow(ApiModel):
    row: int = Field(description="Row number in the sheet (2 is the first data row).")
    asset_tag: str | None = Field(description="As given, or the one that will be assigned.")
    description: str | None
    category_name: str | None
    branch_name: str | None
    holder_name: str | None
    errors: list[str]


class AssetImportResult(ApiModel):
    rows: list[AssetImportRow]
    valid: int
    invalid: int
    created: int = Field(description="Assets created (0 for a preview, or when any row has errors).")


# ---------------------------------------------------------------- reports


class AssetReportGroup(ApiModel):
    """Totals for a category or a branch."""

    id: int | None
    name: str
    asset_count: int
    purchase_value: Decimal
    maintenance_cost: Decimal
    maintenance_cost_12_months: Decimal
    in_repair: int
    warranty_ending: int = Field(description="Warranty ends within 30 days.")
    amc_ending: int = Field(description="Maintenance contract ends within 30 days.")
    replacement_due: int = Field(description="Due now or within 90 days.")


class AssetAgeBand(ApiModel):
    band: Literal["Under 1 year", "1 to 3 years", "3 to 5 years", "Over 5 years", "Date not known"]
    asset_count: int
    purchase_value: Decimal


class AssetCostRow(ApiModel):
    """An asset that has cost much to keep running, against what it cost to buy."""

    asset_id: int
    asset_tag: str
    description: str | None
    branch_name: str | None
    purchase_value: Decimal | None
    maintenance_cost: Decimal
    cost_ratio_percent: int | None = Field(description="Maintenance cost as a share of the purchase cost.")
    age_months: int | None


class AssetReport(ApiModel):
    """The asset register summed up: by category and branch, by age, and the costliest to keep."""

    totals: AssetReportGroup
    by_category: list[AssetReportGroup]
    by_branch: list[AssetReportGroup]
    by_age: list[AssetAgeBand]
    costliest: list[AssetCostRow] = Field(description="Up to 20, by maintenance cost against purchase cost.")


# ---------------------------------------------------------------- labels and physical verification


class AssetLabelQuery(ApiModel):
    """Which assets to print QR labels for: the ones named, else those of a branch or category (in use only)."""

    asset_ids: list[int] = Field(default_factory=list, max_length=500, description="Repeat for each asset.")
    branch_id: int | None = Field(None, gt=0)
    asset_category_id: int | None = Field(None, gt=0)
    layout: Literal["roll", "sheet"] = Field(
        "sheet", description="roll: one 50 x 25 mm label a page; sheet: A4, 3 x 8 labels of 70 x 37 mm."
    )


VerificationStatus = Literal["Open", "Closed"]


class VerificationCounts(ApiModel):
    expected: int = Field(description="Assets on the register at the branch when the round started.")
    found: int
    damaged: int
    not_found: int
    moved: int = Field(description="Found here but registered at another branch.")
    unchecked: int


class AssetVerificationQuery(PageQuery):
    branch_id: int | None = Field(None, gt=0)
    status: VerificationStatus | None = None


class AssetVerificationOut(ApiModel):
    id: int
    branch_id: int
    branch_name: str
    title: str
    status: VerificationStatus
    started_at: UtcDateTime
    started_by_name: str | None
    closed_at: UtcDateTime | None
    closed_by_name: str | None
    notes: str | None
    counts: VerificationCounts
    row_version: RowVersion


class AssetVerificationLineOut(ApiModel):
    id: int
    asset_id: int
    asset_tag: str
    description: str | None
    category_name: str | None
    registered_branch_name: str | None = Field(description="Where the register says it is (for Moved lines).")
    location_text: str | None
    holder_name: str | None
    expected: bool
    result: VerificationResult | None
    checked_at: UtcDateTime | None
    checked_by_name: str | None
    note: str | None


class AssetVerificationDetail(AssetVerificationOut):
    lines: list[AssetVerificationLineOut]
    can_scan: bool


class AssetVerificationStart(InputModel):
    branch_id: int = Field(gt=0)
    title: str | None = Field(None, max_length=120, description="Blank: e.g. Bhubaneswar · Dec 2026.")
    notes: str | None = Field(None, max_length=500)


class AssetScan(InputModel):
    """A scanned or typed QR code (the asset tag)."""

    code: str = Field(min_length=1, max_length=200)
    result: Literal["Found", "Damaged"] = "Found"
    note: str | None = Field(None, max_length=200)
    latitude: Decimal | None = Field(None, ge=-90, le=90, max_digits=9, decimal_places=6)
    longitude: Decimal | None = Field(None, ge=-180, le=180, max_digits=9, decimal_places=6)


class AssetScanResult(ApiModel):
    line: AssetVerificationLineOut
    counts: VerificationCounts
    message: str = Field(description="What the scan did, in words, to show and read out.")
    already_checked: bool = Field(description="The asset had been checked before in this round.")


class AssetVerificationMark(InputModel):
    """Set a line by hand: e.g. Not found after a search, or Damaged."""

    result: VerificationResult
    note: str | None = Field(None, max_length=200)


class AssetVerificationClose(InputModel):
    notes: str | None = Field(None, max_length=500)
