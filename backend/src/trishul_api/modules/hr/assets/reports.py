"""Asset reports (client point 12.5): the register summed up by category and branch, by age, the assets that cost the
most to keep running against what they cost to buy, and the whole register as Excel.

Everything is worked out from the assets in use that the user may see (retired, lost and disposed ones are left
out), with the same visibility as the register.
"""

import datetime as dt
import io
from collections.abc import Callable, Iterable
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.db.models import AssetMaintenance
from trishul_api.modules.hr.assets.schemas import (
    AssetAgeBand,
    AssetCostRow,
    AssetListItem,
    AssetQuery,
    AssetReport,
    AssetReportGroup,
)
from trishul_api.modules.hr.assets.service import AssetService, money

ZERO = Decimal(0)
DATE_COLUMNS = {"Purchase date", "Warranty end", "AMC end", "Next service", "Replace by"}
AGE_BANDS = ("Under 1 year", "1 to 3 years", "3 to 5 years", "Over 5 years", "Date not known")


def age_band(months: int | None) -> str:
    if months is None:
        return "Date not known"
    if months < 12:
        return "Under 1 year"
    if months < 36:
        return "1 to 3 years"
    return "3 to 5 years" if months < 60 else "Over 5 years"


class AssetReports:
    def __init__(self, db: Session, user: CurrentUser, today: dt.date | None = None) -> None:
        self._db = db
        self._user = user
        self._today = today or dt.date.today()
        self._assets = AssetService(db, user, self._today)

    def _in_use(self) -> list[AssetListItem]:
        return self._assets.items(AssetQuery(page=1, page_size=1))

    def summary(self) -> AssetReport:
        items = self._in_use()
        recent = self._recent_cost([i.id for i in items])

        def group(name: str, members: list[AssetListItem], key: int | None) -> AssetReportGroup:
            return AssetReportGroup(
                id=key,
                name=name,
                asset_count=len(members),
                purchase_value=money(sum((i.purchase_value or ZERO for i in members), ZERO)),
                maintenance_cost=money(sum((i.maintenance_cost for i in members), ZERO)),
                maintenance_cost_12_months=money(sum((recent.get(i.id, ZERO) for i in members), ZERO)),
                in_repair=sum(1 for i in members if i.status == "Repair"),
                warranty_ending=sum(1 for i in members if i.warranty_status == "Ending soon"),
                amc_ending=sum(1 for i in members if i.amc_status == "Ending soon"),
                replacement_due=sum(1 for i in members if i.replacement_status is not None),
            )

        def grouped(by: Callable[[AssetListItem], tuple[int | None, str]]) -> list[AssetReportGroup]:
            buckets: dict[tuple[int | None, str], list[AssetListItem]] = {}
            for i in items:
                buckets.setdefault(by(i), []).append(i)
            rows = [group(name, members, key) for (key, name), members in buckets.items()]
            return sorted(rows, key=lambda r: (-r.purchase_value, r.name))

        bands = {band: [i for i in items if age_band(i.age_months) == band] for band in AGE_BANDS}
        costliest = sorted(
            (i for i in items if i.maintenance_cost > 0),
            key=lambda i: (
                -(i.maintenance_cost / i.purchase_value) if i.purchase_value else Decimal("-1"),
                -i.maintenance_cost,
            ),
        )[:20]
        return AssetReport(
            totals=group("All assets", items, None),
            by_category=grouped(lambda i: (i.asset_category_id, i.category_name or "No category")),
            by_branch=grouped(lambda i: (i.branch_id, i.branch_name or "No branch")),
            by_age=[
                AssetAgeBand(
                    band=band,
                    asset_count=len(members),
                    purchase_value=money(sum((i.purchase_value or ZERO for i in members), ZERO)),
                )
                for band, members in bands.items()
            ],
            costliest=[
                AssetCostRow(
                    asset_id=i.id,
                    asset_tag=i.asset_tag,
                    description=i.description,
                    branch_name=i.branch_name,
                    purchase_value=i.purchase_value,
                    maintenance_cost=i.maintenance_cost,
                    cost_ratio_percent=(int(i.maintenance_cost * 100 / i.purchase_value) if i.purchase_value else None),
                    age_months=i.age_months,
                )
                for i in costliest
            ],
        )

    def register_workbook(self) -> bytes:
        """The register as an .xlsx: one row per asset in use, with its cost, age, warranty, AMC and service."""
        items = self._in_use()
        book = Workbook()
        sheet = book.active
        assert sheet is not None
        sheet.title = "Asset register"
        columns: list[tuple[str, Callable[[AssetListItem], object]]] = [
            ("Asset tag", lambda i: i.asset_tag),
            ("Description", lambda i: i.description),
            ("Category", lambda i: i.category_name),
            ("Make", lambda i: i.make),
            ("Model", lambda i: i.model),
            ("Serial no", lambda i: i.serial_no),
            ("Company", lambda i: i.company_name),
            ("Branch", lambda i: i.branch_name),
            ("Location", lambda i: i.location_text),
            ("Department", lambda i: i.department_name),
            ("Status", lambda i: i.status),
            ("Condition", lambda i: i.condition),
            ("Held by", lambda i: i.holder_name),
            ("Purchase date", lambda i: i.purchase_date),
            ("Purchase value", lambda i: i.purchase_value),
            ("Age (months)", lambda i: i.age_months),
            ("Warranty end", lambda i: i.warranty_end_date),
            ("Warranty", lambda i: i.warranty_status),
            ("AMC end", lambda i: i.amc_end_date),
            ("AMC", lambda i: i.amc_status),
            ("Maintenance cost", lambda i: i.maintenance_cost),
            ("Next service", lambda i: i.next_service_date),
            ("Replace by", lambda i: i.replacement_due_date),
            ("Replacement", lambda i: i.replacement_status),
        ]
        sheet.append([name for name, _ in columns])
        for cell in sheet[1]:
            cell.font = Font(bold=True)
        for item in items:
            sheet.append([_cell(get(item)) for _, get in columns])
        for index, (name, _) in enumerate(columns, start=1):
            letter = get_column_letter(index)
            sheet.column_dimensions[letter].width = max(12, len(name) + 2)
            if name in DATE_COLUMNS:
                for cell in sheet[letter][1:]:
                    cell.number_format = "dd-mm-yyyy"
        sheet.freeze_panes = "B2"
        out = io.BytesIO()
        book.save(out)
        return out.getvalue()

    def _recent_cost(self, asset_ids: Iterable[int]) -> dict[int, Decimal]:
        ids = sorted(set(asset_ids)) or [0]
        since = self._today - dt.timedelta(days=365)
        rows = self._db.execute(
            select(AssetMaintenance.asset_id, func.sum(AssetMaintenance.cost))
            .where(
                AssetMaintenance.asset_id.in_(ids),
                AssetMaintenance.is_active,
                AssetMaintenance.maintenance_date > since,
            )
            .group_by(AssetMaintenance.asset_id)
        ).all()
        return {asset_id: total or ZERO for asset_id, total in rows}


def _cell(value: object) -> object:
    return float(value) if isinstance(value, Decimal) else value
