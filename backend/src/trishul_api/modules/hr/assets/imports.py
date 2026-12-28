"""Load the existing asset list from Excel: the first filling of the register.

  template()   an .xlsx with the columns, an example row and the categories, branches and departments to pick from
  check()      reads every row and says what is wrong with each; nothing is written (the preview)
  apply()      the same check; only when no row has an error, every asset is created in ONE transaction (with its
               holder, when "Assigned to" names an employee). A file with errors creates nothing: fix it and load
               it again, so a half-loaded list never has to be untangled.

Masters are matched by code or name, case ignored. A blank asset tag takes the next one of the category.
"""

import datetime as dt
import io
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import select
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import ApiError
from trishul_api.db.models import (
    Asset,
    AssetAssignment,
    AssetCategory,
    Branch,
    Department,
    Employee,
    Supplier,
)
from trishul_api.db.models.asset import ASSET_CONDITIONS
from trishul_api.modules.hr.assets.schemas import AssetImportResult, AssetImportRow

MAX_ROWS = 2000
MAX_BYTES = 5 * 1024 * 1024
# header, required, help
COLUMNS: tuple[tuple[str, bool, str], ...] = (
    ("Category", True, "Code or name, e.g. IT or Computers and IT"),
    ("Asset tag", False, "Blank: the next tag of the category"),
    ("Description", True, "e.g. Dell Latitude 5440 laptop"),
    ("Make", False, ""),
    ("Model", False, ""),
    ("Serial no", False, ""),
    ("Branch", True, "Code or name of the branch, warehouse or head office"),
    ("Location", False, "Where in the branch: room, floor, bay"),
    ("Department", False, "Code or name"),
    ("Purchase date", False, "Date"),
    ("Purchase value", False, "Amount in rupees"),
    ("Supplier", False, "Code or name"),
    ("Invoice no", False, ""),
    ("Warranty end", False, "Date"),
    ("Expected life (months)", False, "Blank: the category's usual life"),
    ("Condition", False, "Good, Fair, Poor or Damaged"),
    ("Assigned to", False, "Employee code of whoever holds it now"),
    ("Notes", False, ""),
)
HEADERS = [c[0] for c in COLUMNS]


def template(db: Session) -> bytes:
    book = Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.title = "Assets"
    sheet.append(HEADERS)
    sheet.append(
        [
            "IT",
            "",
            "Dell Latitude 5440 laptop",
            "Dell",
            "Latitude 5440",
            "5CD1234XYZ",
            "BBSR",
            "Accounts room",
            "",
            "2025-04-15",
            68500,
            "",
            "INV-2231",
            "2028-04-14",
            "",
            "Good",
            "",
            "Example row: delete it",
        ]
    )
    bold, fill = Font(bold=True), PatternFill("solid", fgColor="DDEBF7")
    for index, (header, required, _help) in enumerate(COLUMNS, start=1):
        cell = sheet.cell(row=1, column=index)
        cell.font = bold
        if required:
            cell.fill = fill
        sheet.column_dimensions[get_column_letter(index)].width = max(14, len(header) + 4)
    guide = book.create_sheet("Read me")
    guide.append(["Column", "Required", "What to enter"])
    for header, required, help_text in COLUMNS:
        guide.append([header, "Yes" if required else "", help_text])
    guide.append([])
    guide.append(["Categories (code, name)"])
    for c in db.scalars(select(AssetCategory).where(AssetCategory.is_active).order_by(AssetCategory.name)).all():
        guide.append([c.code, c.name])
    guide.append([])
    guide.append(["Branches (code, name)"])
    for b in db.scalars(select(Branch).where(Branch.is_active).order_by(Branch.name)).all():
        guide.append([b.code, b.name])
    guide.column_dimensions["A"].width = 28
    guide.column_dimensions["C"].width = 50
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


@dataclass
class _Row:
    number: int
    values: dict[str, Any]
    errors: list[str] = field(default_factory=list)
    asset: dict[str, Any] = field(default_factory=dict)
    holder: Employee | None = None
    category_name: str | None = None
    branch_name: str | None = None


class AssetImporter:
    def __init__(self, db: Session, user: CurrentUser, today: dt.date | None = None) -> None:
        self._db = db
        self._user = user
        self._today = today or dt.date.today()

    def check(self, raw: bytes) -> AssetImportResult:
        rows = self._validate(self._read(raw))
        return self._result(rows, created=0)

    def apply(self, raw: bytes) -> AssetImportResult:
        rows = self._validate(self._read(raw))
        if any(r.errors for r in rows):
            return self._result(rows, created=0)
        for r in rows:
            asset = Asset(status="Assigned" if r.holder else "In store", created_by_user_id=self._user.id)
            for key, value in r.asset.items():
                setattr(asset, key, value)
            self._db.add(asset)
            if r.holder is not None:
                self._db.flush()
                self._db.add(
                    AssetAssignment(
                        asset_id=asset.id,
                        employee_id=r.holder.id,
                        assigned_on=r.asset.get("purchase_date") or self._today,
                        remarks="Loaded with the asset list",
                        issued_by_user_id=self._user.id,
                        created_by_user_id=self._user.id,
                    )
                )
        self._db.commit()
        return self._result(rows, created=len(rows))

    # ------------------------------------------------------------------ reading
    def _read(self, raw: bytes) -> list[_Row]:
        if not raw:
            raise ApiError("The file is empty.")
        if len(raw) > MAX_BYTES:
            raise ApiError("The file must be 5 MB or smaller.")
        if not raw.startswith(b"PK\x03\x04"):
            raise ApiError("Upload the asset list as an Excel workbook (.xlsx): start from the template.")
        try:
            book = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        except Exception as exc:  # openpyxl raises many kinds of error on a damaged file
            raise ApiError("The workbook could not be read. Save it again as .xlsx and retry.") from exc
        sheet = book.worksheets[0]
        lines = sheet.iter_rows(values_only=True)
        header = [str(v).strip() if v is not None else "" for v in next(lines, ())]
        positions = {h.lower(): i for i, h in enumerate(header) if h}
        missing = [h for h, required, _ in COLUMNS if required and h.lower() not in positions]
        if missing:
            raise ApiError(f"The first row must have the template's headings; missing: {', '.join(missing)}.")
        rows: list[_Row] = []
        for number, line in enumerate(lines, start=2):
            values = {
                h: (line[positions[h.lower()]] if h.lower() in positions and positions[h.lower()] < len(line) else None)
                for h in HEADERS
            }
            if all(v is None or str(v).strip() == "" for v in values.values()):
                continue
            rows.append(_Row(number, values))
            if len(rows) > MAX_ROWS:
                raise ApiError(f"Load at most {MAX_ROWS} assets at a time; split the file.")
        if not rows:
            raise ApiError("The sheet has no asset rows.")
        return rows

    # ------------------------------------------------------------------ checking
    def _validate(self, rows: list[_Row]) -> list[_Row]:
        categories = self._lookup(select(AssetCategory).where(AssetCategory.is_active), "code", "name")
        branches = self._lookup(select(Branch).where(Branch.is_active), "code", "name")
        departments = self._lookup(select(Department).where(Department.is_active), "code", "name")
        suppliers = self._lookup(select(Supplier).where(Supplier.is_active), "code", "name")
        employees = {
            e.employee_code.lower(): e for e in self._db.scalars(select(Employee).where(Employee.is_active)).all()
        }
        used_tags = {t.upper() for t in self._db.scalars(select(Asset.asset_tag)).all()}
        next_number: dict[str, int] = {}
        file_tags: set[str] = set()

        for r in rows:
            v = r.values
            category = self._match(r, categories, v["Category"], "Category", required=True)
            branch = self._match(r, branches, v["Branch"], "Branch", required=True)
            department = self._match(r, departments, v["Department"], "Department")
            supplier = self._match(r, suppliers, v["Supplier"], "Supplier")
            if branch is not None and not self._user.can_use_branch(branch.id):
                r.errors.append(f"You may not keep assets at {branch.name}.")
            description = self._text(v["Description"], 200)
            if not description:
                r.errors.append("Description is required.")
            purchase = self._date(r, v["Purchase date"], "Purchase date")
            warranty = self._date(r, v["Warranty end"], "Warranty end")
            if purchase and purchase > self._today:
                r.errors.append("Purchase date is in the future.")
            if purchase and warranty and warranty < purchase:
                r.errors.append("Warranty ends before the purchase.")
            value = self._money(r, v["Purchase value"])
            life = self._int(r, v["Expected life (months)"], "Expected life", 1, 600)
            condition = self._text(v["Condition"], 20)
            if condition:
                match = next((c for c in ASSET_CONDITIONS if c.lower() == condition.lower()), None)
                if match is None:
                    r.errors.append(f"Condition must be one of {', '.join(ASSET_CONDITIONS)}.")
                condition = match
            holder_code = self._text(v["Assigned to"], 30)
            if holder_code:
                r.holder = employees.get(holder_code.lower())
                if r.holder is None:
                    r.errors.append(f"No active employee with code {holder_code}.")

            tag = (self._text(v["Asset tag"], 30) or "").upper()
            if tag:
                if tag in used_tags:
                    r.errors.append(f"Asset tag {tag} is already in the register.")
                elif tag in file_tags:
                    r.errors.append(f"Asset tag {tag} is in the file twice.")
            elif category is not None:
                prefix = f"{category.tag_prefix}-"
                if prefix not in next_number:
                    numbers = [
                        int(m.group(1)) for t in used_tags if (m := re.fullmatch(re.escape(prefix) + r"(\d+)", t))
                    ]
                    next_number[prefix] = max(numbers, default=0)
                next_number[prefix] += 1
                tag = f"{prefix}{next_number[prefix]:05d}"
            if tag:
                file_tags.add(tag)

            r.category_name = category.name if category else None
            r.branch_name = branch.name if branch else None
            r.asset = {
                "asset_tag": tag,
                "description": description,
                "asset_category_id": category.id if category else None,
                "company_id": branch.company_id if branch else None,
                "branch_id": branch.id if branch else None,
                "location_text": self._text(v["Location"], 120),
                "department_id": department.id if department else None,
                "make": self._text(v["Make"], 60),
                "model": self._text(v["Model"], 80),
                "serial_no": self._text(v["Serial no"], 60),
                "supplier_id": supplier.id if supplier else None,
                "invoice_no": self._text(v["Invoice no"], 40),
                "purchase_date": purchase,
                "purchase_value": value,
                "warranty_end_date": warranty,
                "expected_life_months": life,
                "condition": condition or "Good",
                "notes": self._text(v["Notes"], 500),
            }
        return rows

    def _lookup(self, statement: Any, *keys: str) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for row in self._db.scalars(statement).all():
            for key in keys:
                value = getattr(row, key, None)
                if value:
                    out.setdefault(str(value).strip().lower(), row)
        return out

    def _match(self, r: _Row, table: dict[str, Any], value: Any, label: str, *, required: bool = False) -> Any:
        text = self._text(value, 200)
        if not text:
            if required:
                r.errors.append(f"{label} is required.")
            return None
        found = table.get(text.lower())
        if found is None:
            r.errors.append(f"{label} '{text}' is not known.")
        return found

    @staticmethod
    def _text(value: Any, limit: int) -> str | None:
        if value is None:
            return None
        text = str(value).strip()
        if isinstance(value, float) and value.is_integer():
            text = str(int(value))
        return text[:limit] or None

    @staticmethod
    def _date(r: _Row, value: Any, label: str) -> dt.date | None:
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        if isinstance(value, dt.datetime):
            return value.date()
        if isinstance(value, dt.date):
            return value
        text = str(value).strip()
        for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y"):
            try:
                return dt.datetime.strptime(text, fmt).date()
            except ValueError:
                continue
        r.errors.append(f"{label} '{text}' is not a date (use 15-04-2025).")
        return None

    @staticmethod
    def _money(r: _Row, value: Any) -> Decimal | None:
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        try:
            amount = Decimal(str(value).replace(",", "").strip()).quantize(Decimal("0.01"))
        except InvalidOperation:
            r.errors.append(f"Purchase value '{value}' is not an amount.")
            return None
        if amount < 0:
            r.errors.append("Purchase value can't be negative.")
            return None
        return amount

    @staticmethod
    def _int(r: _Row, value: Any, label: str, low: int, high: int) -> int | None:
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        try:
            number = int(float(str(value).strip()))
        except ValueError:
            r.errors.append(f"{label} '{value}' is not a whole number.")
            return None
        if not low <= number <= high:
            r.errors.append(f"{label} must be {low} to {high}.")
            return None
        return number

    @staticmethod
    def _result(rows: list[_Row], created: int) -> AssetImportResult:
        return AssetImportResult(
            rows=[
                AssetImportRow(
                    row=r.number,
                    asset_tag=r.asset.get("asset_tag") or None,
                    description=r.asset.get("description"),
                    category_name=r.category_name,
                    branch_name=r.branch_name,
                    holder_name=(
                        " ".join(p for p in (r.holder.first_name, r.holder.last_name) if p) if r.holder else None
                    ),
                    errors=r.errors,
                )
                for r in rows
            ],
            valid=sum(1 for r in rows if not r.errors),
            invalid=sum(1 for r in rows if r.errors),
            created=created,
        )
