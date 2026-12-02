"""Reading a bank statement file (.csv, .xlsx, .xls) with a column map (step 3.3).

Banks put a few lines of account details above the real header, and opening balance / totals lines around the
transactions, so the header row is found by its content and rows without a readable date are skipped (and listed).
Columns are mapped by their header text, so a bank adding a column does not break a saved map.

Amounts come one of three ways: separate Debit (withdrawal) and Credit (deposit) columns; one signed amount column
(negative = withdrawal); or an amount plus a Dr/Cr column.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from itertools import islice
from pathlib import Path
from typing import Any, Literal

from openpyxl import load_workbook

from trishul_api.common.errors import ApiError

MAX_BYTES = 10 * 1024 * 1024
MAX_ROWS = 20_000
HEADER_SCAN = 40
EXTENSIONS = (".csv", ".xlsx", ".xls")

AmountMode = Literal["Debit and credit", "Signed amount", "Amount and Dr/Cr"]
DateOrder = Literal["DMY", "MDY", "YMD"]

# Normalised header text -> field. First match wins, so the more specific names come first.
_GUESS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("value_date", ("valuedate", "valuedt", "valdate")),
    ("date", ("txndate", "transactiondate", "trandate", "postingdate", "postdate", "bookingdate", "date", "txndt")),
    ("reference", ("chqrefno", "refnochequeno", "chequeno", "chqno", "chequenumber", "refno", "reference",
                   "referenceno", "utr", "instrumentno", "chqrefnumber")),
    ("description", ("narration", "description", "particulars", "transactionremarks", "remarks", "details",
                     "transactiondetails", "transactiondescription")),
    ("debit", ("withdrawalamt", "withdrawalamount", "withdrawal", "withdrawals", "debit", "debitamount", "dr",
               "debitamt", "withdrawalinr", "withdrawalamountinr")),
    ("credit", ("depositamt", "depositamount", "deposit", "deposits", "credit", "creditamount", "cr", "creditamt",
                "depositinr", "depositamountinr")),
    ("balance", ("closingbalance", "balance", "bal", "runningbalance", "balanceinr", "availablebalance")),
    ("drcr", ("drcr", "crdr", "debitcredit", "type", "txntype")),
    ("amount", ("amount", "transactionamount", "txnamount", "amountinr")),
)  # fmt: skip
_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                        "dec"), start=1)}  # fmt: skip


def norm(label: Any) -> str:
    """'Withdrawal Amt.' -> 'withdrawalamt'; 'Balance (INR )' -> 'balanceinr'."""
    return re.sub(r"[^a-z0-9]", "", str(label or "").lower())


@dataclass
class ColumnMap:
    header_row: int  # 1-based row of the header in the sheet
    date: str
    description: str | None = None
    reference: str | None = None
    value_date: str | None = None
    amount_mode: AmountMode = "Debit and credit"
    debit: str | None = None
    credit: str | None = None
    amount: str | None = None
    drcr: str | None = None
    balance: str | None = None
    date_order: DateOrder = "DMY"


@dataclass
class StatementRow:
    row_number: int
    statement_date: dt.date
    value_date: dt.date | None
    description: str | None
    reference: str | None
    debit: Decimal
    credit: Decimal
    balance: Decimal | None


@dataclass
class ParsedStatement:
    rows: list[StatementRow] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)  # "Row 7: no readable date (Opening Balance)"


# ---------------------------------------------------------------------- the file


def check_file(file_name: str, raw: bytes) -> str:
    extension = Path(file_name).suffix.lower()
    if extension not in EXTENSIONS:
        raise ApiError("Upload the bank statement as Excel (.xlsx, .xls) or CSV (.csv).")
    if not raw:
        raise ApiError("The file is empty.")
    if len(raw) > MAX_BYTES:
        raise ApiError("The file must be 10 MB or smaller.")
    return extension


def read_grid(extension: str, raw: bytes) -> list[list[Any]]:
    """Every row of the first sheet as a list of cells (dates as dt.date / dt.datetime where the file has them)."""
    limit = MAX_ROWS + HEADER_SCAN + 500
    if extension == ".csv":
        text = _decode(raw)
        try:
            dialect: Any = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        return [list(r) for r in islice(csv.reader(io.StringIO(text), dialect), limit)]
    if extension == ".xls":
        import xlrd  # type: ignore[import-untyped]

        try:
            book = xlrd.open_workbook(file_contents=raw, on_demand=True)
        except Exception as exc:  # xlrd raises several error types on a bad file
            raise ApiError("That file could not be read as an Excel (.xls) workbook.") from exc
        try:
            sheet = book.sheet_by_index(0)
            grid = []
            for r in range(min(sheet.nrows, limit)):
                cells = []
                for c in range(sheet.ncols):
                    cell = sheet.cell(r, c)
                    if cell.ctype == xlrd.XL_CELL_DATE:
                        cells.append(xlrd.xldate.xldate_as_datetime(cell.value, book.datemode))
                    else:
                        cells.append(cell.value)
                grid.append(cells)
            return grid
        finally:
            book.release_resources()
    try:
        workbook = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    except Exception as exc:  # openpyxl raises a grab-bag of errors on a bad file
        raise ApiError("That file could not be read as an Excel (.xlsx) workbook.") from exc
    try:
        return [list(r) for r in islice(workbook.worksheets[0].iter_rows(values_only=True), limit)]
    finally:
        workbook.close()


def _decode(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ApiError("The CSV file's text could not be read.")


def headers_at(grid: list[list[Any]], header_row: int) -> list[str]:
    if header_row < 1 or header_row > len(grid):
        raise ApiError(f"Row {header_row} is not in the file.")
    return [text(c) or "" for c in grid[header_row - 1]]


# ---------------------------------------------------------------------- guessing the map


def guess_map(grid: list[list[Any]]) -> ColumnMap | None:
    """The first row (of the top HEADER_SCAN) that has a date column and amount columns, mapped by its headers."""
    for index, cells in enumerate(grid[:HEADER_SCAN]):
        labels = [text(c) or "" for c in cells]
        found: dict[str, str] = {}
        for label in labels:
            key = norm(label)
            if not key:
                continue
            for field_name, names in _GUESS:
                if field_name not in found and key in names:
                    found[field_name] = label
                    break
        date = found.get("date") or found.get("value_date")
        if not date:
            continue

        mapped = ColumnMap(
            header_row=index + 1,
            date=date,
            value_date=found.get("value_date") if found.get("date") else None,
            description=found.get("description"),
            reference=found.get("reference"),
            balance=found.get("balance"),
        )
        if found.get("debit") and found.get("credit"):
            mapped.debit, mapped.credit = found["debit"], found["credit"]
            return mapped
        if found.get("amount"):
            mapped.amount = found["amount"]
            mapped.amount_mode = "Signed amount"
            if found.get("drcr"):
                mapped.amount_mode, mapped.drcr = "Amount and Dr/Cr", found["drcr"]
            return mapped
    return None


# ---------------------------------------------------------------------- reading rows with a map


def parse(grid: list[list[Any]], mapping: ColumnMap) -> ParsedStatement:
    headers = headers_at(grid, mapping.header_row)
    index = {h: i for i, h in reversed(list(enumerate(headers))) if h}

    def column(name: str | None, label: str, required: bool = False) -> int | None:
        if not name:
            if required:
                raise ApiError(f"Pick the {label} column.", errors={label: ["Required."]})
            return None
        if name not in index:
            raise ApiError(
                f"The file has no column '{name}' in row {mapping.header_row}.", errors={label: ["Not in file."]}
            )
        return index[name]

    c_date = column(mapping.date, "date", True)
    c_value = column(mapping.value_date, "valueDate")
    c_desc = column(mapping.description, "description")
    c_ref = column(mapping.reference, "reference")
    c_bal = column(mapping.balance, "balance")
    if mapping.amount_mode == "Debit and credit":
        c_dr, c_cr = column(mapping.debit, "debit", True), column(mapping.credit, "credit", True)
        c_amt = c_sign = None
    else:
        c_amt = column(mapping.amount, "amount", True)
        c_sign = column(mapping.drcr, "drcr", True) if mapping.amount_mode == "Amount and Dr/Cr" else None
        c_dr = c_cr = None

    def cell(cells: list[Any], i: int | None) -> Any:
        return cells[i] if i is not None and i < len(cells) else None

    out = ParsedStatement()
    for offset, cells in enumerate(grid[mapping.header_row :]):
        number = mapping.header_row + 1 + offset
        if not any(text(c) for c in cells):
            continue
        when = to_date(cell(cells, c_date), mapping.date_order)
        if when is None:
            what = " ".join(t for t in (text(c) for c in cells[:4]) if t)[:60]
            out.skipped.append(f"Row {number}: no readable date ({what})")
            continue
        try:
            if c_dr is not None:
                debit, credit = to_amount(cell(cells, c_dr)) or Decimal(0), to_amount(cell(cells, c_cr)) or Decimal(0)
                debit, credit = abs(debit), abs(credit)
            else:
                amount = to_amount(cell(cells, c_amt)) or Decimal(0)
                if c_sign is not None:
                    flag = norm(cell(cells, c_sign))
                    if flag == "c" or flag.startswith(("cr", "credit", "deposit")):
                        debit, credit = Decimal(0), abs(amount)
                    elif flag == "d" or flag.startswith(("dr", "debit", "withdraw")):
                        debit, credit = abs(amount), Decimal(0)
                    else:
                        raise ValueError(f"Dr/Cr column says '{text(cell(cells, c_sign)) or ''}'")
                else:
                    debit, credit = (-amount, Decimal(0)) if amount < 0 else (Decimal(0), amount)
            balance = to_amount(cell(cells, c_bal)) if c_bal is not None else None
        except ValueError as exc:
            out.skipped.append(f"Row {number}: {exc}")
            continue
        if not debit and not credit:
            out.skipped.append(f"Row {number}: no amount")
            continue
        if debit and credit:
            out.skipped.append(f"Row {number}: both a withdrawal and a deposit")
            continue
        description, reference = text(cell(cells, c_desc)), text(cell(cells, c_ref))
        if len(out.rows) >= MAX_ROWS:
            raise ApiError(f"The file has more than {MAX_ROWS:,} transactions. Split it into smaller periods.")
        out.rows.append(
            StatementRow(
                row_number=number,
                statement_date=when,
                value_date=to_date(cell(cells, c_value), mapping.date_order) if c_value is not None else None,
                description=description[:300] if description else None,
                reference=reference[:60] if reference else None,
                debit=debit.quantize(Decimal("0.01")),
                credit=credit.quantize(Decimal("0.01")),
                balance=balance.quantize(Decimal("0.01")) if balance is not None else None,
            )
        )
    return out


# ---------------------------------------------------------------------- cells


def text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, dt.datetime) and value.time() == dt.time():
        value = value.date()
    result = " ".join(str(value).split())
    return result or None


def to_amount(value: Any) -> Decimal | None:
    """'1,23,456.50' / '1234.50 Cr' / '(500)' / '-500' / 500.0 -> Decimal; blank / '-' -> None."""
    if value is None:
        return None
    if isinstance(value, int | float | Decimal) and not isinstance(value, bool):
        return Decimal(str(value))
    raw = str(value).strip()
    if raw in ("", "-", "--", "0", "0.00"):
        return Decimal(0) if raw.startswith("0") else None
    negative = (raw.startswith("(") and raw.endswith(")")) or raw.startswith("-")
    lowered = raw.lower()
    if lowered.endswith("dr"):
        negative = True
    cleaned = re.sub(r"(?i)\b(cr|dr|inr|rs)\b\.?|[₹,()\s]|-", "", raw)
    try:
        number = Decimal(cleaned)
    except InvalidOperation:
        raise ValueError(f"'{raw}' is not an amount") from None
    return -number if negative else number


def to_date(value: Any, order: DateOrder = "DMY") -> dt.date | None:
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    raw = str(value).strip()
    if not raw:
        return None
    raw = raw.split(" ")[0] if re.match(r"^\d{1,4}[-/.]\d{1,2}[-/.]\d{2,4}\s+\d", raw) else raw
    month_name = re.match(r"^(\d{1,2})[-/ .]([A-Za-z]{3,9})[-/ .,]*(\d{2,4})$", raw)
    try:
        if month_name:
            day, name, year = month_name.groups()
            month = _MONTHS.get(name[:3].lower())
            if month is None:
                return None
            return dt.date(_year(year), month, int(day))
        parts = re.split(r"[-/.]", raw)
        if len(parts) != 3 or not all(p.isdigit() for p in parts):
            return None
        a, b, c = parts
        if len(a) == 4 or order == "YMD":
            return dt.date(int(a), int(b), int(c))
        if order == "MDY":
            return dt.date(_year(c), int(a), int(b))
        return dt.date(_year(c), int(b), int(a))
    except ValueError:
        return None


def _year(text_year: str) -> int:
    year = int(text_year)
    return year + 2000 if year < 100 else year
