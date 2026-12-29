"""The asset register (client points 12.3 and 12.5): every company asset, where it is, who holds it, what it cost,
how old it is, its warranty and when it is due for replacement; with its assignment and location history.

Status changes only through the actions, each recorded:
  In store --assign--> Assigned --return--> In store (or Repair)
  In store <--repair--> Repair
  any --dispose--> Retired / Lost / Disposed   (an asset still held is taken back on the same day)
Where it is changes only by transfer, which writes hr.asset_movement.

Who may see what
  * hr.asset.view / hr.asset.manage   the register; .manage adds, corrects, assigns, moves and disposes.
  * Branches                          a user limited to some branches sees the assets of those branches only.
Row-level security is off in the database, so every read here applies these rules itself.
"""

import datetime as dt
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import ColumnElement, case, func, or_, select, true
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.concurrency import check_row_version
from trishul_api.common.errors import AlreadyExists, ApiError, Forbidden, NotFound
from trishul_api.common.schemas import Page
from trishul_api.db.models import (
    AppUser,
    Asset,
    AssetAmc,
    AssetAssignment,
    AssetCategory,
    AssetMaintenance,
    AssetMovement,
    Branch,
    Company,
    Department,
    Employee,
    Supplier,
)
from trishul_api.modules.hr.assets.schemas import (
    AmcStatus,
    AssetAmcIn,
    AssetAmcOut,
    AssetAssign,
    AssetAssignmentOut,
    AssetBranchOption,
    AssetCategoryIn,
    AssetCategoryOut,
    AssetDetail,
    AssetDispose,
    AssetFormOptions,
    AssetIn,
    AssetListItem,
    AssetMaintenanceIn,
    AssetMaintenanceOut,
    AssetMovementOut,
    AssetOption,
    AssetQuery,
    AssetRepair,
    AssetReturn,
    AssetTransfer,
    AssetUpdate,
    EmployeeAssetOut,
    ReplacementStatus,
    ServiceStatus,
    WarrantyStatus,
)

VIEW = ("hr.asset.view", "hr.asset.manage")
MANAGE = "hr.asset.manage"
OUT_OF_USE = ("Retired", "Lost", "Disposed")
WARRANTY_WARNING_DAYS = 30
REPLACEMENT_WARNING_DAYS = 90
_SORT = {"assetTag", "description", "category", "branch", "status", "purchaseDate", "purchaseValue", "warrantyEndDate"}


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC).replace(tzinfo=None)


def _like(text: str) -> str:
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _person(first: str | None, last: str | None, code: str) -> str:
    return f"{' '.join(p for p in (first, last) if p) or code} ({code})"


def add_months(day: dt.date, months: int) -> dt.date:
    month = day.month - 1 + months
    year, month = day.year + month // 12, month % 12 + 1
    last = (dt.date(year + month // 12, month % 12 + 1, 1) - dt.timedelta(days=1)).day
    return dt.date(year, month, min(day.day, last))


def months_between(start: dt.date, end: dt.date) -> int:
    months = (end.year - start.year) * 12 + end.month - start.month
    return max(0, months - (1 if end.day < start.day else 0))


def warranty_status(end: dt.date | None, today: dt.date) -> WarrantyStatus | None:
    if end is None:
        return None
    if end < today:
        return "Expired"
    return "Ending soon" if (end - today).days <= WARRANTY_WARNING_DAYS else "Under warranty"


def replacement_due(
    entered: dt.date | None, purchase: dt.date | None, life: int | None, category_life: int | None
) -> dt.date | None:
    if entered is not None:
        return entered
    months = life or category_life
    return add_months(purchase, months) if purchase is not None and months else None


def replacement_status(due: dt.date | None, status: str, today: dt.date) -> ReplacementStatus | None:
    if due is None or status in OUT_OF_USE:
        return None
    if due <= today:
        return "Due"
    return "Due soon" if (due - today).days <= REPLACEMENT_WARNING_DAYS else None


def money(amount: Decimal) -> Decimal:
    """Rupees and paise, as DECIMAL(18,2) holds them (SQLite in the tests drops the trailing zeros)."""
    return amount.quantize(Decimal("0.01"))


AMC_WARNING_DAYS = 30
SERVICE_WARNING_DAYS = 7


def amc_status(start: dt.date | None, end: dt.date, today: dt.date) -> AmcStatus:
    if end < today:
        return "Ended"
    if start is not None and start > today:
        return "Upcoming"
    return "Ending soon" if (end - today).days <= AMC_WARNING_DAYS else "Active"


def service_status(next_due: dt.date | None, today: dt.date) -> ServiceStatus | None:
    if next_due is None:
        return None
    if next_due < today:
        return "Overdue"
    return "Due soon" if (next_due - today).days <= SERVICE_WARNING_DAYS else None


def visibility(user: CurrentUser) -> list[ColumnElement[bool]]:
    conditions: list[ColumnElement[bool]] = [Asset.is_active == true()]
    if user.branch_ids is not None:
        conditions.append(Asset.branch_id.in_(sorted(user.branch_ids) or [0]))  # type: ignore[attr-defined]
    return conditions


def can_view(user: CurrentUser, row: Asset) -> bool:
    if not row.is_active or not user.can(*VIEW):
        return False
    branch_id: int | None = row.branch_id  # type: ignore[attr-defined]
    return user.branch_ids is None or (branch_id is not None and branch_id in user.branch_ids)


class AssetService:
    def __init__(self, db: Session, user: CurrentUser, today: dt.date | None = None) -> None:
        self._db = db
        self._user = user
        self._today = today or dt.date.today()

    # ================================================================== categories
    def categories(self, include_inactive: bool = False) -> list[AssetCategoryOut]:
        statement = select(AssetCategory).order_by(AssetCategory.name)
        if not include_inactive:
            statement = statement.where(AssetCategory.is_active)
        rows = self._db.scalars(statement).all()
        counts = dict(
            self._db.execute(
                select(Asset.asset_category_id, func.count(Asset.id))  # type: ignore[attr-defined]
                .where(*visibility(self._user), Asset.status.not_in(OUT_OF_USE))
                .group_by(Asset.asset_category_id)  # type: ignore[attr-defined]
            ).all()
        )
        return [self._category_out(c, counts.get(c.id, 0)) for c in rows]

    def create_category(self, data: AssetCategoryIn) -> AssetCategoryOut:
        self._check_category_code(data.code, None)
        row = AssetCategory(created_by_user_id=self._user.id)
        self._fill_category(row, data)
        self._db.add(row)
        self._commit(row)
        return self._category_out(row, 0)

    def update_category(self, category_id: int, expected: bytes, data: AssetCategoryIn) -> AssetCategoryOut:
        row = self._db.get(AssetCategory, category_id)
        if row is None:
            raise NotFound("Asset category not found.")
        check_row_version(row.row_version, expected)
        if data.code.upper() != row.code:
            self._check_category_code(data.code, row.id)
        self._fill_category(row, data)
        row.updated_at = _now()
        row.updated_by_user_id = self._user.id
        self._commit(row)
        return self._category_out(row, 0)

    def _check_category_code(self, code: str, own_id: int | None) -> None:
        statement = select(AssetCategory.id).where(AssetCategory.code == code.upper())
        if own_id is not None:
            statement = statement.where(AssetCategory.id != own_id)
        if self._db.scalar(statement.limit(1)) is not None:
            raise AlreadyExists(f"Asset category code '{code.upper()}' is already used.")

    @staticmethod
    def _fill_category(row: AssetCategory, data: AssetCategoryIn) -> None:
        row.code = data.code.upper()
        row.name = data.name
        row.tag_prefix = data.tag_prefix.upper()
        row.default_life_months = data.default_life_months
        row.amc_expected = data.amc_expected
        row.description = data.description or None
        row.is_active = data.is_active

    @staticmethod
    def _category_out(row: AssetCategory, count: int) -> AssetCategoryOut:
        return AssetCategoryOut(
            id=row.id,
            code=row.code,
            name=row.name,
            tag_prefix=row.tag_prefix,
            default_life_months=row.default_life_months,
            amc_expected=row.amc_expected,
            description=row.description,
            asset_count=count,
            is_active=row.is_active,
            row_version=row.row_version,
        )

    # ================================================================== reads
    def search(self, query: AssetQuery) -> Page[AssetListItem]:
        items = self.items(query)
        start = (query.page - 1) * query.page_size
        return Page(
            items=items[start : start + query.page_size], total=len(items), page=query.page, page_size=query.page_size
        )

    def items(self, query: AssetQuery) -> list[AssetListItem]:
        """Every asset the user may see that matches the query, sorted: the register without paging (reports)."""
        statement = select(Asset).where(*visibility(self._user))
        a = Asset
        if not query.include_disposed and query.status not in OUT_OF_USE:
            statement = statement.where(a.status.not_in(OUT_OF_USE))
        if query.status:
            statement = statement.where(a.status == query.status)
        for column, value in (
            (a.asset_category_id, query.asset_category_id),  # type: ignore[attr-defined]
            (a.branch_id, query.branch_id),  # type: ignore[attr-defined]
            (a.department_id, query.department_id),  # type: ignore[attr-defined]
        ):
            if value:
                statement = statement.where(column == value)
        if query.holder_employee_id:
            statement = statement.where(
                a.id.in_(
                    select(AssetAssignment.asset_id).where(
                        AssetAssignment.employee_id == query.holder_employee_id,
                        AssetAssignment.returned_on.is_(None),
                        AssetAssignment.is_active,
                    )
                )
            )
        if query.warranty_within_days is not None:
            statement = statement.where(
                a.warranty_end_date >= self._today,  # type: ignore[attr-defined]
                a.warranty_end_date <= self._today + dt.timedelta(days=query.warranty_within_days),  # type: ignore[attr-defined]
            )
        if query.search:
            pattern = _like(query.search.strip())
            statement = statement.where(
                or_(
                    a.asset_tag.like(pattern, escape="\\"),
                    a.description.like(pattern, escape="\\"),
                    a.serial_no.like(pattern, escape="\\"),
                    a.make.like(pattern, escape="\\"),  # type: ignore[attr-defined]
                    a.model.like(pattern, escape="\\"),  # type: ignore[attr-defined]
                )
            )
        rows = self._db.scalars(statement).all()
        context = _Context.load(self._db, rows)
        items = [self._item(r, context) for r in rows]
        if query.replacement:
            wanted = {"Due"} if query.replacement == "Due" else {"Due", "Due soon"}
            items = [i for i in items if i.replacement_status in wanted]
        return self._sorted(items, query.sort)

    def get(self, asset_id: int) -> AssetDetail:
        return self._detail(self._visible(asset_id))

    def employee_assets(self, employee_id: int) -> list[EmployeeAssetOut]:
        employee = self._db.get(Employee, employee_id)
        if employee is None or not self._user.can_use_branch(employee.branch_id):
            raise NotFound("Employee not found.")
        rows = self._db.execute(
            select(AssetAssignment, Asset, AssetCategory.name)
            .join(Asset, Asset.id == AssetAssignment.asset_id)
            .outerjoin(AssetCategory, AssetCategory.id == Asset.asset_category_id)  # type: ignore[attr-defined]
            .where(AssetAssignment.employee_id == employee_id, AssetAssignment.is_active, Asset.is_active)
            # T-SQL can't order by a predicate: current holdings (no return date) first via CASE.
            .order_by(case((AssetAssignment.returned_on.is_(None), 0), else_=1), AssetAssignment.assigned_on.desc())
        ).all()
        return [
            EmployeeAssetOut(
                asset_id=asset.id,
                asset_tag=asset.asset_tag,
                description=asset.description,
                category_name=category,
                serial_no=asset.serial_no,
                purchase_value=asset.purchase_value,
                assigned_on=assignment.assigned_on,
                returned_on=assignment.returned_on,
                condition_on_return=assignment.condition_on_return,
            )
            for assignment, asset, category in rows
        ]

    def form_options(self) -> AssetFormOptions:
        user = self._user
        branches = select(Branch).where(Branch.is_active).order_by(Branch.name)
        if user.branch_ids is not None:
            branches = branches.where(Branch.id.in_(sorted(user.branch_ids) or [0]))
        employees = (
            select(Employee.id, Employee.first_name, Employee.last_name, Employee.employee_code, Employee.branch_id)
            .where(Employee.is_active)
            .order_by(Employee.first_name, Employee.last_name)
        )
        return AssetFormOptions(
            categories=self.categories(),
            branches=[
                AssetBranchOption(id=b.id, name=b.name, company_id=b.company_id) for b in self._db.scalars(branches)
            ],
            departments=[
                AssetOption(id=d.id, name=d.name)
                for d in self._db.scalars(select(Department).where(Department.is_active).order_by(Department.name))
            ],
            employees=[
                AssetOption(id=r.id, name=_person(r.first_name, r.last_name, r.employee_code))
                for r in self._db.execute(employees)
                if r.branch_id is None or user.can_use_branch(r.branch_id)
            ],
            suppliers=[
                AssetOption(id=s.id, name=s.name)
                for s in self._db.scalars(select(Supplier).where(Supplier.is_active).order_by(Supplier.name))
            ],
            can_manage=user.can(MANAGE),
        )

    # ================================================================== writes
    def create(self, data: AssetIn) -> AssetDetail:
        category = self._active_category(data.asset_category_id)
        branch = self._branch(data.branch_id)
        row = Asset(status="In store", created_by_user_id=self._user.id)
        row.asset_category_id = category.id  # type: ignore[attr-defined]
        row.company_id = branch.company_id  # type: ignore[attr-defined]
        row.branch_id = branch.id  # type: ignore[attr-defined]
        row.location_text = data.location_text or None  # type: ignore[attr-defined]
        row.department_id = self._department(data.department_id)  # type: ignore[attr-defined]
        row.asset_tag = self._tag(data.asset_tag, category, None)
        self._fill(row, data)
        self._db.add(row)
        self._commit(row)
        return self._detail(row)

    def update(self, asset_id: int, expected: bytes, data: AssetUpdate) -> AssetDetail:
        row = self._editable(asset_id)
        check_row_version(row.row_version, expected)
        category = self._active_category(data.asset_category_id, current=row.asset_category_id)  # type: ignore[attr-defined]
        row.asset_category_id = category.id  # type: ignore[attr-defined]
        if data.asset_tag.strip().upper() != row.asset_tag:
            row.asset_tag = self._tag(data.asset_tag, category, row.id)
        self._fill(row, data)
        self._touch(row)
        self._commit(row)
        return self._detail(row)

    def assign(self, asset_id: int, data: AssetAssign) -> AssetDetail:
        row = self._editable(asset_id)
        if row.status != "In store":
            raise ApiError(f"Only an asset in the store can be given out; this one is {row.status.lower()}.")
        employee = self._db.get(Employee, data.employee_id)
        if employee is None or not employee.is_active:
            raise ApiError(
                "Choose an active employee.", errors={"employeeId": [f"Unknown or inactive {data.employee_id}"]}
            )
        self._not_future(data.assigned_on, "assignedOn")
        self._db.add(
            AssetAssignment(
                asset_id=row.id,
                employee_id=employee.id,
                assigned_on=data.assigned_on,
                condition_on_issue=data.condition_on_issue or None,
                remarks=data.remarks or None,
                issued_by_user_id=self._user.id,
                created_by_user_id=self._user.id,
            )
        )
        row.status = "Assigned"
        self._touch(row)
        self._commit(row)
        return self._detail(row)

    def take_back(self, asset_id: int, data: AssetReturn) -> AssetDetail:
        row = self._editable(asset_id)
        current = self._open_assignment(row.id)
        if row.status != "Assigned" or current is None:
            raise ApiError("This asset is not given out to anyone.")
        if data.returned_on < current.assigned_on:
            raise ApiError(
                "It can't come back before it was given out.", errors={"returnedOn": ["Before the issue date."]}
            )
        self._not_future(data.returned_on, "returnedOn")
        current.returned_on = data.returned_on
        current.condition_on_return = data.condition_on_return or None
        current.updated_at = _now()
        current.updated_by_user_id = self._user.id
        row.status = "Repair" if data.to_repair else "In store"
        if data.condition is not None:
            row.condition = data.condition  # type: ignore[attr-defined]
        self._touch(row)
        self._commit(row)
        return self._detail(row)

    def transfer(self, asset_id: int, data: AssetTransfer) -> AssetDetail:
        row = self._editable(asset_id)
        if row.status in OUT_OF_USE:
            raise ApiError(f"A {row.status.lower()} asset can't be moved.")
        branch = self._branch(data.branch_id)
        department = self._department(data.department_id)
        self._not_future(data.moved_on, "movedOn")
        same = (
            branch.id == row.branch_id  # type: ignore[attr-defined]
            and (data.location_text or None) == row.location_text  # type: ignore[attr-defined]
            and department == row.department_id  # type: ignore[attr-defined]
        )
        if same:
            raise ApiError("The asset is already there.", errors={"branchId": ["Same branch, place and department."]})
        self._db.add(
            AssetMovement(
                asset_id=row.id,
                moved_on=data.moved_on,
                from_branch_id=row.branch_id,  # type: ignore[attr-defined]
                to_branch_id=branch.id,
                from_location_text=row.location_text,  # type: ignore[attr-defined]
                to_location_text=data.location_text or None,
                from_department_id=row.department_id,  # type: ignore[attr-defined]
                to_department_id=department,
                reason=data.reason or None,
                moved_by_user_id=self._user.id,
                created_by_user_id=self._user.id,
            )
        )
        row.branch_id = branch.id  # type: ignore[attr-defined]
        row.company_id = branch.company_id  # type: ignore[attr-defined]
        row.location_text = data.location_text or None  # type: ignore[attr-defined]
        row.department_id = department  # type: ignore[attr-defined]
        self._touch(row)
        self._commit(row)
        return self._detail(row)

    def repair(self, asset_id: int, data: AssetRepair) -> AssetDetail:
        row = self._editable(asset_id)
        if data.in_repair and row.status != "In store":
            raise ApiError("Only an asset in the store can go for repair; take it back from its holder first.")
        if not data.in_repair and row.status != "Repair":
            raise ApiError("This asset is not in repair.")
        row.status = "Repair" if data.in_repair else "In store"
        if data.note:
            row.notes = ((row.notes + "\n") if row.notes else "") + f"{self._today:%d %b %Y}: {data.note}"  # type: ignore[attr-defined]
            row.notes = row.notes[-500:]  # type: ignore[attr-defined]
        self._touch(row)
        self._commit(row)
        return self._detail(row)

    def dispose(self, asset_id: int, data: AssetDispose) -> AssetDetail:
        row = self._editable(asset_id)
        if row.status in OUT_OF_USE:
            raise ApiError(f"This asset is already {row.status.lower()}.")
        self._not_future(data.disposal_date, "disposalDate")
        current = self._open_assignment(row.id)
        if current is not None:
            if data.disposal_date < current.assigned_on:
                raise ApiError("It was given out after that date.", errors={"disposalDate": ["Before the issue date."]})
            current.returned_on = data.disposal_date
            current.condition_on_return = f"{data.status}: {data.disposal_reason}"[:200]
            current.updated_at = _now()
            current.updated_by_user_id = self._user.id
        row.status = data.status  # type: ignore[assignment]  # Lost / Disposed since 0102
        row.disposal_date = data.disposal_date  # type: ignore[attr-defined]
        row.disposal_value = data.disposal_value  # type: ignore[attr-defined]
        row.disposal_reason = data.disposal_reason  # type: ignore[attr-defined]
        self._touch(row)
        self._commit(row)
        return self._detail(row)

    # ================================================================== maintenance contracts and services
    def add_amc(self, asset_id: int, data: AssetAmcIn) -> AssetDetail:
        row = self._editable(asset_id)
        amc = AssetAmc(asset_id=row.id, created_by_user_id=self._user.id)
        self._fill_amc(amc, data)
        self._db.add(amc)
        self._db.commit()
        return self._detail(row)

    def update_amc(self, amc_id: int, expected: bytes, data: AssetAmcIn) -> AssetDetail:
        amc, row = self._amc(amc_id)
        check_row_version(amc.row_version, expected)
        self._fill_amc(amc, data)
        amc.updated_at = _now()
        amc.updated_by_user_id = self._user.id
        self._db.commit()
        return self._detail(row)

    def remove_amc(self, amc_id: int) -> AssetDetail:
        amc, row = self._amc(amc_id)
        used = self._db.scalar(
            select(func.count(AssetMaintenance.id)).where(
                AssetMaintenance.asset_amc_id == amc.id, AssetMaintenance.is_active
            )
        )
        if used:
            raise ApiError(f"{used} services were recorded under this contract. Change or remove them first.")
        amc.is_active = False
        amc.updated_at = _now()
        amc.updated_by_user_id = self._user.id
        self._db.commit()
        return self._detail(row)

    def add_maintenance(self, asset_id: int, data: AssetMaintenanceIn) -> AssetDetail:
        row = self._editable(asset_id)
        record = AssetMaintenance(asset_id=row.id, created_by_user_id=self._user.id)
        self._fill_maintenance(record, row.id, data)
        self._db.add(record)
        self._db.commit()
        return self._detail(row)

    def update_maintenance(self, maintenance_id: int, expected: bytes, data: AssetMaintenanceIn) -> AssetDetail:
        record, row = self._maintenance(maintenance_id)
        check_row_version(record.row_version, expected)
        self._fill_maintenance(record, row.id, data)
        record.updated_at = _now()
        record.updated_by_user_id = self._user.id
        self._db.commit()
        return self._detail(row)

    def remove_maintenance(self, maintenance_id: int) -> AssetDetail:
        record, row = self._maintenance(maintenance_id)
        record.is_active = False
        record.updated_at = _now()
        record.updated_by_user_id = self._user.id
        self._db.commit()
        return self._detail(row)

    def _amc(self, amc_id: int) -> tuple[AssetAmc, Asset]:
        amc = self._db.get(AssetAmc, amc_id)
        if amc is None or not amc.is_active:
            raise NotFound("Maintenance contract not found.")
        return amc, self._editable(amc.asset_id)

    def _maintenance(self, maintenance_id: int) -> tuple[AssetMaintenance, Asset]:
        record = self._db.get(AssetMaintenance, maintenance_id)
        if record is None or not record.is_active:
            raise NotFound("Service record not found.")
        return record, self._editable(record.asset_id)

    def _vendor(self, supplier_id: int | None, vendor_name: str | None) -> None:
        if supplier_id is not None:
            supplier = self._db.get(Supplier, supplier_id)
            if supplier is None or not supplier.is_active:
                raise ApiError(
                    "Choose an active supplier.", errors={"supplierId": [f"Unknown or inactive {supplier_id}"]}
                )
        elif not (vendor_name and vendor_name.strip()):
            raise ApiError("Say who the vendor is.", errors={"vendorName": ["Choose a supplier or type the vendor."]})

    def _fill_amc(self, amc: AssetAmc, data: AssetAmcIn) -> None:
        self._vendor(data.supplier_id, data.vendor_name)
        if data.start_date is not None and data.start_date > data.end_date:
            raise ApiError("The contract starts after it ends.", errors={"startDate": ["After the end date."]})
        amc.supplier_id = data.supplier_id
        amc.vendor_name = None if data.supplier_id else (data.vendor_name or None)
        amc.contract_no = data.contract_no or None
        amc.start_date = data.start_date
        amc.end_date = data.end_date
        amc.cost = data.cost
        amc.visits_included = data.visits_included
        amc.coverage = data.coverage or None
        amc.remarks = data.remarks or None

    def _fill_maintenance(self, record: AssetMaintenance, asset_id: int, data: AssetMaintenanceIn) -> None:
        if data.supplier_id or data.vendor_name:  # a vendor is optional for a service done in-house
            self._vendor(data.supplier_id, data.vendor_name)
        self._not_future(data.maintenance_date, "maintenanceDate")
        if data.next_due_date is not None and data.next_due_date < data.maintenance_date:
            raise ApiError(
                "The next service can't be before this one.", errors={"nextDueDate": ["Before the service date."]}
            )
        if data.asset_amc_id is not None:
            amc = self._db.get(AssetAmc, data.asset_amc_id)
            if amc is None or not amc.is_active or amc.asset_id != asset_id:
                raise ApiError(
                    "Choose a contract of this asset.", errors={"assetAmcId": [f"Unknown {data.asset_amc_id}"]}
                )
        record.maintenance_date = data.maintenance_date
        record.maintenance_type = data.maintenance_type
        record.supplier_id = data.supplier_id
        record.vendor_name = None if data.supplier_id else (data.vendor_name or None)
        record.cost = data.cost
        record.downtime_days = data.downtime_days
        record.description = data.description
        record.next_due_date = data.next_due_date
        record.asset_amc_id = data.asset_amc_id

    def _amc_outs(self, asset_id: int) -> list[AssetAmcOut]:
        rows = self._db.scalars(
            select(AssetAmc)
            .where(AssetAmc.asset_id == asset_id, AssetAmc.is_active)
            .order_by(AssetAmc.end_date.desc(), AssetAmc.id.desc())
        ).all()
        used = dict(
            self._db.execute(
                select(AssetMaintenance.asset_amc_id, func.count(AssetMaintenance.id))
                .where(AssetMaintenance.asset_id == asset_id, AssetMaintenance.is_active)
                .group_by(AssetMaintenance.asset_amc_id)
            ).all()
        )
        suppliers = self._supplier_names(r.supplier_id for r in rows)
        return [
            AssetAmcOut(
                id=r.id,
                supplier_id=r.supplier_id,
                vendor=suppliers.get(r.supplier_id) if r.supplier_id else r.vendor_name,
                vendor_name=r.vendor_name,
                contract_no=r.contract_no,
                start_date=r.start_date,
                end_date=r.end_date,
                cost=r.cost,
                visits_included=r.visits_included,
                visits_used=used.get(r.id, 0),
                coverage=r.coverage,
                remarks=r.remarks,
                status=amc_status(r.start_date, r.end_date, self._today),
                days_left=(r.end_date - self._today).days,
                row_version=r.row_version,
            )
            for r in rows
        ]

    def _maintenance_outs(self, asset_id: int) -> list[AssetMaintenanceOut]:
        rows = self._db.scalars(
            select(AssetMaintenance)
            .where(AssetMaintenance.asset_id == asset_id, AssetMaintenance.is_active)
            .order_by(AssetMaintenance.maintenance_date.desc(), AssetMaintenance.id.desc())
        ).all()
        suppliers = self._supplier_names(r.supplier_id for r in rows)
        contracts = dict(
            self._db.execute(
                select(AssetAmc.id, AssetAmc.contract_no).where(AssetAmc.id.in_(_ids(r.asset_amc_id for r in rows)))
            ).all()
        )
        return [
            AssetMaintenanceOut(
                id=r.id,
                maintenance_date=r.maintenance_date,
                maintenance_type=r.maintenance_type,
                supplier_id=r.supplier_id,
                vendor=suppliers.get(r.supplier_id) if r.supplier_id else r.vendor_name,
                vendor_name=r.vendor_name,
                cost=r.cost,
                downtime_days=r.downtime_days,
                description=r.description,
                next_due_date=r.next_due_date,
                asset_amc_id=r.asset_amc_id,
                amc_contract_no=contracts.get(r.asset_amc_id) if r.asset_amc_id else None,
                row_version=r.row_version,
            )
            for r in rows
        ]

    def _supplier_names(self, ids: Iterable[int | None]) -> dict[int, str]:
        return dict(self._db.execute(select(Supplier.id, Supplier.name).where(Supplier.id.in_(_ids(ids)))).all())

    # ================================================================== validation
    def _fill(self, row: Asset, data: AssetIn | AssetUpdate) -> None:
        if data.purchase_date is not None and data.purchase_date > self._today:
            raise ApiError("The purchase date is in the future.", errors={"purchaseDate": ["After today."]})
        if data.purchase_date and data.warranty_end_date and data.warranty_end_date < data.purchase_date:
            raise ApiError("The warranty ends before the purchase.", errors={"warrantyEndDate": ["Before purchase."]})
        if data.purchase_date and data.replacement_due_date and data.replacement_due_date < data.purchase_date:
            raise ApiError(
                "Replacement is due before the purchase.", errors={"replacementDueDate": ["Before purchase."]}
            )
        if data.supplier_id is not None:
            supplier = self._db.get(Supplier, data.supplier_id)
            if supplier is None or not supplier.is_active:
                raise ApiError(
                    "Choose an active supplier.", errors={"supplierId": [f"Unknown or inactive {data.supplier_id}"]}
                )
        if data.responsible_employee_id is not None:
            employee = self._db.get(Employee, data.responsible_employee_id)
            if employee is None or not employee.is_active:
                raise ApiError(
                    "Choose an active employee.",
                    errors={"responsibleEmployeeId": [f"Unknown or inactive {data.responsible_employee_id}"]},
                )
        row.description = data.description
        row.make = data.make or None  # type: ignore[attr-defined]
        row.model = data.model or None  # type: ignore[attr-defined]
        row.serial_no = data.serial_no or None
        row.supplier_id = data.supplier_id  # type: ignore[attr-defined]
        row.invoice_no = data.invoice_no or None  # type: ignore[attr-defined]
        row.purchase_date = data.purchase_date
        row.purchase_value = data.purchase_value
        row.warranty_end_date = data.warranty_end_date  # type: ignore[attr-defined]
        row.expected_life_months = data.expected_life_months  # type: ignore[attr-defined]
        row.replacement_due_date = data.replacement_due_date  # type: ignore[attr-defined]
        if isinstance(data, AssetIn) or data.condition is not None:
            row.condition = data.condition  # type: ignore[attr-defined]
        row.responsible_employee_id = data.responsible_employee_id  # type: ignore[attr-defined]
        row.notes = data.notes or None  # type: ignore[attr-defined]

    def _tag(self, wanted: str | None, category: AssetCategory, own_id: int | None) -> str:
        """The tag as given (unique), or the next one of the category: PREFIX-00001, PREFIX-00002 ..."""
        if wanted and wanted.strip():
            tag = wanted.strip().upper()
            clash = select(Asset.id).where(Asset.asset_tag == tag)
            if own_id is not None:
                clash = clash.where(Asset.id != own_id)
            if self._db.scalar(clash.limit(1)) is not None:
                raise AlreadyExists(f"Asset tag {tag} is already used.")
            return tag
        prefix = f"{category.tag_prefix}-"
        tags = self._db.scalars(select(Asset.asset_tag).where(Asset.asset_tag.like(prefix + "%"))).all()
        numbers = [int(m.group(1)) for t in tags if (m := re.fullmatch(re.escape(prefix) + r"(\d+)", t))]
        return f"{prefix}{(max(numbers) if numbers else 0) + 1:05d}"

    def _active_category(self, category_id: int, current: int | None = None) -> AssetCategory:
        category = self._db.get(AssetCategory, category_id)
        if category is None or (not category.is_active and category_id != current):
            raise ApiError(
                "Choose a category in use.", errors={"assetCategoryId": [f"Unknown or inactive {category_id}"]}
            )
        return category

    def _branch(self, branch_id: int) -> Branch:
        branch = self._db.get(Branch, branch_id)
        if branch is None or not branch.is_active:
            raise ApiError("Choose an active branch.", errors={"branchId": [f"Unknown or inactive {branch_id}"]})
        if not self._user.can_use_branch(branch.id):
            raise Forbidden("You may keep assets only at the branches you work in.")
        return branch

    def _department(self, department_id: int | None) -> int | None:
        if department_id is None:
            return None
        department = self._db.get(Department, department_id)
        if department is None or not department.is_active:
            raise ApiError(
                "Choose an active department.", errors={"departmentId": [f"Unknown or inactive {department_id}"]}
            )
        return department.id

    def _not_future(self, day: dt.date, field: str) -> None:
        if day > self._today:
            raise ApiError("That date is in the future.", errors={field: ["After today."]})

    # ================================================================== helpers
    def _visible(self, asset_id: int) -> Asset:
        row = self._db.get(Asset, asset_id)
        if row is None or not can_view(self._user, row):
            raise NotFound("Asset not found.")
        return row

    def _editable(self, asset_id: int) -> Asset:
        row = self._visible(asset_id)
        if not self._user.can(MANAGE):
            raise Forbidden("You may not change assets.")
        return row

    def _open_assignment(self, asset_id: int) -> AssetAssignment | None:
        return self._db.scalars(
            select(AssetAssignment)
            .where(
                AssetAssignment.asset_id == asset_id,
                AssetAssignment.returned_on.is_(None),
                AssetAssignment.is_active,
            )
            .order_by(AssetAssignment.id.desc())
            .limit(1)
        ).first()

    def _touch(self, row: Asset) -> None:
        row.updated_at = _now()
        row.updated_by_user_id = self._user.id

    def _commit(self, row: Asset | AssetCategory) -> None:
        try:
            self._db.commit()
        except IntegrityError as error:
            self._db.rollback()
            raise AlreadyExists(
                "The change could not be saved: the asset tag or code may already be in use."
            ) from error
        self._db.refresh(row)

    def _item(self, row: Asset, c: "_Context") -> AssetListItem:
        category = c.categories.get(row.asset_category_id) if row.asset_category_id else None  # type: ignore[attr-defined]
        due = replacement_due(
            row.replacement_due_date,  # type: ignore[attr-defined]
            row.purchase_date,
            row.expected_life_months,  # type: ignore[attr-defined]
            category.default_life_months if category else None,
        )
        holder = c.holders.get(row.id)
        amc = c.amcs.get(row.id)
        return AssetListItem(
            id=row.id,
            asset_tag=row.asset_tag,
            description=row.description,
            asset_category_id=row.asset_category_id,  # type: ignore[attr-defined]
            category_name=category.name if category else None,
            make=row.make,  # type: ignore[attr-defined]
            model=row.model,  # type: ignore[attr-defined]
            serial_no=row.serial_no,
            status=row.status,
            condition=row.condition,  # type: ignore[attr-defined]
            company_name=c.companies.get(row.company_id) if row.company_id else None,  # type: ignore[attr-defined]
            branch_id=row.branch_id,  # type: ignore[attr-defined]
            branch_name=c.branches.get(row.branch_id) if row.branch_id else None,  # type: ignore[attr-defined]
            location_text=row.location_text,  # type: ignore[attr-defined]
            department_name=c.departments.get(row.department_id) if row.department_id else None,  # type: ignore[attr-defined]
            holder_employee_id=holder[0] if holder else None,
            holder_name=holder[1] if holder else None,
            purchase_date=row.purchase_date,
            purchase_value=row.purchase_value,
            age_months=months_between(row.purchase_date, self._today) if row.purchase_date else None,
            warranty_end_date=row.warranty_end_date,  # type: ignore[attr-defined]
            warranty_status=warranty_status(row.warranty_end_date, self._today),  # type: ignore[attr-defined]
            replacement_due_date=due,
            replacement_status=replacement_status(due, row.status, self._today),
            amc_end_date=amc[1] if amc else None,
            amc_status=amc_status(amc[0], amc[1], self._today) if amc else None,
            maintenance_cost=money(c.maintenance_cost.get(row.id, Decimal(0))),
            next_service_date=c.next_service.get(row.id),
            service_status=(
                service_status(c.next_service.get(row.id), self._today) if row.status not in OUT_OF_USE else None
            ),
            row_version=row.row_version,
        )

    def _detail(self, row: Asset) -> AssetDetail:
        c = _Context.load(self._db, [row])
        item = self._item(row, c)
        assignments = self._db.execute(
            select(AssetAssignment, Employee.first_name, Employee.last_name, Employee.employee_code)
            .join(Employee, Employee.id == AssetAssignment.employee_id)
            .where(AssetAssignment.asset_id == row.id, AssetAssignment.is_active)
            .order_by(AssetAssignment.assigned_on.desc(), AssetAssignment.id.desc())
        ).all()
        movements = self._db.scalars(
            select(AssetMovement)
            .where(AssetMovement.asset_id == row.id, AssetMovement.is_active)
            .order_by(AssetMovement.moved_on.desc(), AssetMovement.id.desc())
        ).all()
        users = self._user_names(
            {a.issued_by_user_id for a, *_ in assignments if a.issued_by_user_id}  # type: ignore[attr-defined]
            | {m.moved_by_user_id for m in movements if m.moved_by_user_id}
        )
        places = _Places.load(self._db, movements)
        maintenance = self._db.scalars(
            select(AssetMaintenance).where(AssetMaintenance.asset_id == row.id, AssetMaintenance.is_active)
        ).all()
        supplier = self._db.get(Supplier, row.supplier_id) if row.supplier_id else None  # type: ignore[attr-defined]
        responsible = row.responsible_employee_id  # type: ignore[attr-defined]
        return AssetDetail(
            **dict(item),  # raw values: model_dump() would serialise row_version to base64 a second time
            company_id=row.company_id,  # type: ignore[attr-defined]
            department_id=row.department_id,  # type: ignore[attr-defined]
            supplier_id=row.supplier_id,  # type: ignore[attr-defined]
            supplier_name=supplier.name if supplier else None,
            invoice_no=row.invoice_no,  # type: ignore[attr-defined]
            expected_life_months=row.expected_life_months,  # type: ignore[attr-defined]
            entered_replacement_due_date=row.replacement_due_date,  # type: ignore[attr-defined]
            responsible_employee_id=responsible,
            responsible_name=self._employee_names({responsible}).get(responsible) if responsible else None,
            disposal_date=row.disposal_date,  # type: ignore[attr-defined]
            disposal_value=row.disposal_value,  # type: ignore[attr-defined]
            disposal_reason=row.disposal_reason,  # type: ignore[attr-defined]
            notes=row.notes,  # type: ignore[attr-defined]
            created_at=row.created_at,
            can_edit=self._user.can(MANAGE),
            assignments=[
                AssetAssignmentOut(
                    id=a.id,
                    employee_id=a.employee_id,
                    employee_name=_person(first, last, code),
                    assigned_on=a.assigned_on,
                    returned_on=a.returned_on,
                    condition_on_issue=a.condition_on_issue,  # type: ignore[attr-defined]
                    condition_on_return=a.condition_on_return,
                    remarks=a.remarks,  # type: ignore[attr-defined]
                    issued_by_name=users.get(a.issued_by_user_id) if a.issued_by_user_id else None,  # type: ignore[attr-defined]
                )
                for a, first, last, code in assignments
            ],
            amcs=self._amc_outs(row.id),
            maintenance=self._maintenance_outs(row.id),
            maintenance_cost_12_months=money(
                sum(
                    (
                        m.cost or Decimal(0)
                        for m in maintenance
                        if m.maintenance_date > self._today - dt.timedelta(days=365)
                    ),
                    Decimal(0),
                )
            ),
            movements=[
                AssetMovementOut(
                    id=m.id,
                    moved_on=m.moved_on,
                    from_text=places.text(m.from_branch_id, m.from_location_text, m.from_department_id),
                    to_text=places.text(m.to_branch_id, m.to_location_text, m.to_department_id),
                    reason=m.reason,
                    moved_by_name=users.get(m.moved_by_user_id) if m.moved_by_user_id else None,
                    created_at=m.created_at,
                )
                for m in movements
            ],
        )

    @staticmethod
    def _sorted(items: list[AssetListItem], sort: str | None) -> list[AssetListItem]:
        text = sort or "assetTag"
        key = text.lstrip("-")
        if key not in _SORT:
            raise ApiError(f"Can't sort by '{key}'.", errors={"sort": [f"One of {', '.join(sorted(_SORT))}."]})
        far, zero = dt.date.max, 0
        keys = {
            "assetTag": lambda i: (i.asset_tag,),
            "description": lambda i: ((i.description or "").lower(), i.asset_tag),
            "category": lambda i: ((i.category_name or "").lower(), i.asset_tag),
            "branch": lambda i: ((i.branch_name or "").lower(), i.asset_tag),
            "status": lambda i: (i.status, i.asset_tag),
            "purchaseDate": lambda i: (i.purchase_date or far, i.asset_tag),
            "purchaseValue": lambda i: (i.purchase_value or zero, i.asset_tag),
            "warrantyEndDate": lambda i: (i.warranty_end_date or far, i.asset_tag),
        }
        return sorted(items, key=keys[key], reverse=text.startswith("-"))

    def _employee_names(self, ids: Iterable[int]) -> dict[int, str]:
        wanted = {i for i in ids if i}
        if not wanted:
            return {}
        return {
            e.id: _person(e.first_name, e.last_name, e.employee_code)
            for e in self._db.execute(
                select(Employee.id, Employee.first_name, Employee.last_name, Employee.employee_code).where(
                    Employee.id.in_(wanted)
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


def _ids(values: Iterable[int | None]) -> list[int]:
    return sorted({v for v in values if v is not None}) or [0]


@dataclass
class _Context:
    """Names and current holders for a set of assets, read in a few queries instead of one per row."""

    categories: dict[int, AssetCategory]
    companies: dict[int, str]
    branches: dict[int, str]
    departments: dict[int, str]
    holders: dict[int, tuple[int, str]]
    amcs: dict[int, tuple[dt.date | None, dt.date]]
    """The latest contract of each asset: (start, end)."""
    maintenance_cost: dict[int, Decimal]
    next_service: dict[int, dt.date]
    """The next service due, as set at each asset's latest service."""

    @classmethod
    def load(cls, db: Session, rows: Sequence[Asset]) -> "_Context":
        # Fetch each result whole before the next query: SQL Server allows one open result per connection.
        categories = {
            c.id: c
            for c in db.scalars(
                select(AssetCategory).where(AssetCategory.id.in_(_ids(r.asset_category_id for r in rows)))  # type: ignore[attr-defined]
            ).all()
        }
        holders = {
            r.asset_id: (r.employee_id, _person(r.first_name, r.last_name, r.employee_code))
            for r in db.execute(
                select(
                    AssetAssignment.asset_id,
                    AssetAssignment.employee_id,
                    Employee.first_name,
                    Employee.last_name,
                    Employee.employee_code,
                )
                .join(Employee, Employee.id == AssetAssignment.employee_id)
                .where(
                    AssetAssignment.asset_id.in_(_ids(r.id for r in rows)),
                    AssetAssignment.returned_on.is_(None),
                    AssetAssignment.is_active,
                )
            ).all()
        }
        asset_ids = _ids(r.id for r in rows)
        amcs: dict[int, tuple[dt.date | None, dt.date]] = {}
        for asset_id, start, end in db.execute(
            select(AssetAmc.asset_id, AssetAmc.start_date, AssetAmc.end_date)
            .where(AssetAmc.asset_id.in_(asset_ids), AssetAmc.is_active)
            .order_by(AssetAmc.end_date)
        ).all():
            amcs[asset_id] = (start, end)  # ordered by end date: the last one wins
        cost: dict[int, Decimal] = {}
        next_service: dict[int, dt.date] = {}
        for asset_id, amount, due in db.execute(
            select(AssetMaintenance.asset_id, AssetMaintenance.cost, AssetMaintenance.next_due_date)
            .where(AssetMaintenance.asset_id.in_(asset_ids), AssetMaintenance.is_active)
            .order_by(AssetMaintenance.maintenance_date, AssetMaintenance.id)
        ).all():
            cost[asset_id] = cost.get(asset_id, Decimal(0)) + (amount or Decimal(0))
            if due is not None:
                next_service[asset_id] = due
            else:
                next_service.pop(asset_id, None)  # the latest service set no next date
        return cls(
            categories=categories,
            companies=dict(
                db.execute(
                    select(Company.id, Company.legal_name).where(Company.id.in_(_ids(r.company_id for r in rows)))  # type: ignore[attr-defined]
                ).all()
            ),
            branches=dict(
                db.execute(select(Branch.id, Branch.name).where(Branch.id.in_(_ids(r.branch_id for r in rows)))).all()  # type: ignore[attr-defined]
            ),
            departments=dict(
                db.execute(
                    select(Department.id, Department.name).where(
                        Department.id.in_(_ids(r.department_id for r in rows))  # type: ignore[attr-defined]
                    )
                ).all()
            ),
            holders=holders,
            amcs=amcs,
            maintenance_cost=cost,
            next_service=next_service,
        )


@dataclass
class _Places:
    branches: dict[int, str]
    departments: dict[int, str]

    @classmethod
    def load(cls, db: Session, movements: Sequence[AssetMovement]) -> "_Places":
        branch_ids = _ids(i for m in movements for i in (m.from_branch_id, m.to_branch_id))
        department_ids = _ids(i for m in movements for i in (m.from_department_id, m.to_department_id))
        return cls(
            branches=dict(db.execute(select(Branch.id, Branch.name).where(Branch.id.in_(branch_ids))).all()),
            departments=dict(
                db.execute(select(Department.id, Department.name).where(Department.id.in_(department_ids))).all()
            ),
        )

    def text(self, branch_id: int | None, place: str | None, department_id: int | None) -> str:
        parts = [
            self.branches.get(branch_id, "") if branch_id else "",
            place or "",
            self.departments.get(department_id, "") if department_id else "",
        ]
        return " · ".join(p for p in parts if p) or "—"
