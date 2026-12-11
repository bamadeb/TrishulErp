"""Bulk import of leads from the client's lead list (Excel or CSV).

One call reads the file, checks every row and, unless it is a dry run, saves the good rows in one transaction.
The same file is sent twice: first as a preview (nothing saved), then to apply it.

Columns are found by their heading, in any order (see _HEADINGS): CUSTOMER NAME, CONTACT NUMBER, LOCATION, SOURCE,
MODEL, DATE, SALES PERSON, Billed/Loss, Month Expected, TELE CALLING (the requirement), CAMPAIGN, and the feedback
pairs "SO FEEDBACK DATE" + "SO FEEDBACK n" (a date column belongs to the feedback column right after it). Other
columns (Current Status, MONTH, ACTIVITY DONE ...) are ignored.

Nothing is guessed: a source that is not in the list is an error; a model, campaign or salesperson that is not found
is left out (the model goes into the requirement note) and said so in the row's warnings. A phone number that is
already on an open lead skips the row, so uploading the same file twice does not duplicate anything.
"""

import csv
import io
import re
from datetime import date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from trishul_api.auth import CurrentUser
from trishul_api.common.errors import ApiError
from trishul_api.common.numbering import next_document_no
from trishul_api.common.uploads import check_workbook_archive
from trishul_api.db.models import (
    Branch,
    Campaign,
    Employee,
    Lead,
    LeadFeedback,
    LeadSource,
    LookupType,
    LookupValue,
    MachineModel,
    StatusHistory,
)
from trishul_api.modules.presales.common import (
    LEAD_ASSIGN,
    LEAD_MANAGE,
    OPEN_LEAD_STATUSES,
    now,
    require,
    sales_team_employee_ids,
)
from trishul_api.modules.presales.lead_import_schemas import LeadImportResult, LeadImportRow
from trishul_api.modules.presales.lead_schemas import PHONE_PATTERN
from trishul_api.modules.presales.rating_service import refresh_quietly

MAX_BYTES = 10 * 1024 * 1024
MAX_ROWS = 2000
ENTITY = "pre.lead"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

# normalised heading (lower case, letters and digits only) -> field
_HEADINGS: dict[str, str] = {
    "customername": "name", "name": "name", "prospect": "name", "prospectname": "name", "customer": "name",
    "contactnumber": "phone", "phone": "phone", "mobile": "phone", "mobileno": "phone", "phonenumber": "phone",
    "contact": "phone",
    "location": "location", "place": "location", "area": "location", "town": "location",
    "source": "source", "leadsource": "source",
    "model": "model", "machine": "model", "machinemodel": "model",
    "date": "date", "leaddate": "date",
    "campaign": "campaign",
    "salesperson": "salesperson", "salesman": "salesperson", "assignedto": "salesperson",
    "billedloss": "outcome",
    "monthexpected": "expected", "expectedmonth": "expected", "expectedpurchasemonth": "expected",
    "telecalling": "requirement", "tellecalling": "requirement", "requirement": "requirement",
    "sofeedbackdate": "feedback_date",
}  # fmt: skip
# A kind of machine, not a model: the "any model" entries of migration 0088 (code ANY-...), by the product line.
_GENERIC_BY_LINE = {
    "Backhoe loader": "ANY-BHL",
    "Wheel loader": "ANY-WL",
    "Mini excavator": "ANY-MINI",
    "Excavator": "ANY-EXC",
}
_GENERIC_ALIASES = {
    "bhl": "ANY-BHL",
    "backhoe": "ANY-BHL",
    "backhoeloader": "ANY-BHL",
    "wheelloader": "ANY-WL",
    "miniexcavator": "ANY-MINI",
    "excavator": "ANY-EXC",
}
_FEEDBACK = re.compile(r"^sofeedback(\d+)$")
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MONTH_TOKEN = re.compile(
    r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?(?:[\s\-/']*(\d{4}|\d{2})(?!\d))?"
)
_DATE_FORMATS = ("%d.%m.%Y", "%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d.%m.%y", "%d/%m/%y")


def _key(value: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value or "").lower())


def _text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    cleaned = re.sub(r"\s+", " ", str(value)).strip()
    return cleaned or None


def _source_key(value: Any) -> str:
    return _key(value).replace("telle", "tele")


class _Row:
    def __init__(self, number: int) -> None:
        self.number = number
        self.messages: list[str] = []
        self.warnings: list[str] = []
        self.skip = False
        self.name: str | None = None
        self.phone: str | None = None
        self.alt_phone: str | None = None
        self.values: dict[str, Any] = {}
        self.feedback: list[tuple[date, str]] = []
        self.lead_no: str | None = None

    @property
    def status(self) -> str:
        if self.messages:
            return "Skipped" if self.skip else "Error"
        return "Ready"


class LeadImportService:
    def __init__(self, db: Session, actor: CurrentUser) -> None:
        self._db = db
        self._actor = actor
        self._refs: _References | None = None

    # ------------------------------------------------------------------ the sample file

    @staticmethod
    def template() -> bytes:
        from openpyxl import Workbook

        book = Workbook()
        sheet = book.active
        sheet.title = "Leads"
        sheet.append(
            ["CUSTOMER NAME", "CONTACT NUMBER", "LOCATION", "SOURCE", "MODEL", "DATE", "SALES PERSON",
             "Billed/Loss", "Month Expected", "TELE CALLING", "SO FEEDBACK DATE", "SO FEEDBACK 1",
             "SO FEEDBACK DATE", "SO FEEDBACK 2"]
        )  # fmt: skip
        sheet.append(
            ["Ranjan Ransingh", "9861087222", "Bhubaneswar", "Indiamart", "EX210", "17.04.2026", "Subhas Chandra Benya",
             "", "OCT", "Requirement of EX210", "18.06.2026", "After Rain.", "24.08.2026", "Planning in Oct."]
        )  # fmt: skip
        notes = book.create_sheet("Help")
        for line in (
            "One lead per row. CUSTOMER NAME, CONTACT NUMBER and SOURCE are needed; the rest is optional.",
            "SOURCE must be a lead source of the system (Indiamart, Tele calling, THCM, Expo, Demo ...).",
            "DATE is the day the enquiry came in (dd.mm.yyyy). Month Expected: OCT, Jan-27, OCT/NOV.",
            "Billed/Loss: 'Loss' imports the lead as lost; 'Billed' is noted, convert the lead to record the sale.",
            "Each 'SO FEEDBACK DATE' belongs to the 'SO FEEDBACK n' column right after it.",
            "A phone number that is already on an open lead is skipped.",
        ):
            notes.append([line])
        out = io.BytesIO()
        book.save(out)
        return out.getvalue()

    # ------------------------------------------------------------------ the import

    def run(self, file_name: str, raw: bytes, dry_run: bool, branch_id: int | None) -> LeadImportResult:
        require(self._actor, LEAD_MANAGE, "Importing leads needs the lead permission.")
        require(self._actor, LEAD_ASSIGN, "Importing leads needs the lead assign permission.")
        branch = self._branch(branch_id)
        records = self._read(file_name, raw)
        refs = self._refs = _References(self._db)
        today = date.today()
        rows = [self._check(number, cells, refs, today) for number, cells in records]
        self._flag_existing_phones(rows)

        created: list[tuple[_Row, Lead]] = []
        if not dry_run:
            for row in rows:
                if row.status == "Ready":
                    created.append((row, self._create(row, branch)))
            self._commit()
            for _, lead in created:
                refresh_quietly(self._db, "Lead", lead.id)

        ready = [r for r in rows if r.status == "Ready"]
        notes = refs.notes(len(rows))
        return LeadImportResult(
            dry_run=dry_run,
            file_name=file_name,
            total_rows=len(rows),
            ready=len(ready),
            skipped=sum(r.status == "Skipped" for r in rows),
            errors=sum(r.status == "Error" for r in rows),
            feedback_remarks=sum(len(r.feedback) for r in ready),
            notes=notes,
            rows=[
                LeadImportRow(
                    row_number=r.number,
                    prospect_name=r.name,
                    phone=r.phone,
                    status="Imported" if (not dry_run and r.status == "Ready") else r.status,
                    lead_no=r.lead_no,
                    messages=r.messages,
                    warnings=r.warnings,
                )
                for r in rows
            ],
        )

    def _branch(self, branch_id: int | None) -> Branch:
        branch_id = branch_id or self._actor.default_branch_id
        if branch_id is None:
            raise ApiError("Choose the branch the leads belong to.")
        branch = self._db.get(Branch, branch_id)
        if branch is None or not self._actor.can_use_branch(branch_id):
            raise ApiError("You can't use that branch.")
        return branch

    # ------------------------------------------------------------------ reading the file

    def _read(self, file_name: str, raw: bytes) -> list[tuple[int, dict[str, list[Any]]]]:
        if len(raw) > MAX_BYTES:
            raise ApiError("The file is too large (10 MB at most).")
        grid = self._grid(file_name, raw)
        header_at = next(
            (i for i, line in enumerate(grid[:15]) if {"name", "phone"} <= {_HEADINGS.get(_key(c)) for c in line}), None
        )
        if header_at is None:
            raise ApiError("The heading row was not found. It needs at least CUSTOMER NAME and CONTACT NUMBER.")
        columns: list[tuple[int, str]] = []  # (column, field or "feedback:<n>")
        for index, heading in enumerate(grid[header_at]):
            field = _HEADINGS.get(_key(heading))
            match = _FEEDBACK.match(_key(heading))
            if match:
                field = f"feedback:{int(match.group(1))}"
            if field:
                columns.append((index, field))
        records: list[tuple[int, dict[str, list[Any]]]] = []
        for offset, line in enumerate(grid[header_at + 1 :], start=header_at + 2):
            if not any(_text(c) for c in line):
                continue
            cells: dict[str, list[Any]] = {}
            for position, (index, field) in enumerate(columns):
                value = line[index] if index < len(line) else None
                cells.setdefault(field, []).append(value)
                if field.startswith("feedback:"):
                    # The date column right before a feedback column is that feedback's date.
                    before = columns[position - 1] if position else None
                    has_date = before is not None and before[1] == "feedback_date" and before[0] < len(line)
                    date_value = line[before[0]] if before is not None and has_date else None
                    cells.setdefault(field + ":date", []).append(date_value)
            records.append((offset, cells))
        if len(records) > MAX_ROWS:
            raise ApiError(f"The file has {len(records)} rows; import at most {MAX_ROWS} at a time.")
        if not records:
            raise ApiError("The file has no lead rows under the heading.")
        return records

    @staticmethod
    def _grid(file_name: str, raw: bytes) -> list[list[Any]]:
        name = file_name.lower()
        if name.endswith(".csv"):
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = raw.decode("cp1252", errors="replace")
            return [list(line) for line in csv.reader(io.StringIO(text))]
        if not name.endswith(".xlsx"):
            raise ApiError("Upload an .xlsx or .csv file.")
        check_workbook_archive(raw)
        try:
            from openpyxl import load_workbook

            book = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
            sheet = book.worksheets[0]
            grid = [list(line) for line in sheet.iter_rows(values_only=True)]
            book.close()
            return grid
        except Exception as error:
            raise ApiError("The file could not be read as an Excel workbook.") from error

    # ------------------------------------------------------------------ checking one row

    def _check(self, number: int, cells: dict[str, list[Any]], refs: "_References", today: date) -> _Row:
        row = _Row(number)

        def first(field: str) -> Any:
            return cells.get(field, [None])[0]

        row.name = _text(first("name"))
        if row.name is None:
            row.messages.append("The customer name is missing.")
        elif len(row.name) > 120:
            row.messages.append("The customer name is longer than 120 characters.")
        numbers = [p for p in re.split(r"[,/;]", _text(first("phone")) or "") if p.strip()]
        cleaned = [re.sub(r"[\s\-.()]", "", p) for p in numbers]
        row.phone = cleaned[0] if cleaned else None
        row.alt_phone = cleaned[1] if len(cleaned) > 1 else None
        for label, value in (("phone number", row.phone), ("second phone number", row.alt_phone)):
            if value is not None and not re.match(PHONE_PATTERN, value):
                row.messages.append(f"The {label} '{value}' is not valid (8 to 14 digits).")
        if row.phone is None:
            row.messages.append("The phone number is missing.")

        source_cell = _text(first("source"))
        source = refs.source(source_cell)
        if source_cell is None:
            row.messages.append("The source is missing.")
        elif source is None:
            row.messages.append(f"Source '{source_cell}' is not a lead source. Add it under Pre-sales lists or fix it.")

        lead_date = self._date(first("date"), row, "lead date", today) or today
        if _text(first("date")) is None:
            row.warnings.append("No date: today's date is used.")

        model_cell = _text(first("model"))
        model, keep_text = refs.model(model_cell)
        requirement = _text(first("requirement"))
        if model_cell and model is None:
            row.warnings.append(f"Model '{model_cell}' is not in the model list; kept in the requirement note.")
        elif model_cell and keep_text:
            row.warnings.append(
                f"Model '{model_cell}' fits several models: '{model.model_name}' is used and '{model_cell}' is kept "
                "in the requirement note. Pick the exact model on the lead."
            )
        if model_cell and keep_text:
            requirement = f"{requirement} | Model: {model_cell}" if requirement else f"Model: {model_cell}"
        if requirement and len(requirement) > 300:
            requirement = requirement[:300]
            row.warnings.append("The requirement was cut to 300 characters.")

        expected_text = _text(first("expected"))
        month = self._month(first("expected"), lead_date)
        if expected_text and month is None:
            row.warnings.append(f"Month Expected '{expected_text}' was not understood; kept as text only.")

        owner_cell = _text(first("salesperson"))
        owner = refs.salesperson(owner_cell)
        if owner_cell and owner is None:
            row.warnings.append(f"Salesperson '{owner_cell}' is not in the sales team; the lead is left unassigned.")

        outcome = _key(first("outcome"))
        lost = outcome.startswith("loss") or outcome.startswith("lost")
        billed = outcome.startswith("billed")
        if lost and refs.not_recorded_reason is None:
            row.messages.append("'Loss' needs the lost reason 'Not recorded' (run migration 0087).")

        campaign_cell = _text(first("campaign"))
        campaign = refs.campaign(campaign_cell)

        for n in sorted({int(f.split(":")[1]) for f in cells if f.startswith("feedback:") and f.count(":") == 1}):
            text = _text(cells[f"feedback:{n}"][0])
            if text is None:
                continue
            when = self._date(cells[f"feedback:{n}:date"][0], row, f"date of feedback {n}", today)
            if when is None:
                when = lead_date
                row.warnings.append(f"Feedback {n} has no usable date: the lead date is used.")
            if len(text) > 500:
                text = text[:500]
                row.warnings.append(f"Feedback {n} was cut to 500 characters.")
            row.feedback.append((when, text))
        if billed:
            row.warnings.append("Billed: imported as an open lead. Convert it to record the sale.")
            row.feedback.append(
                (lead_date, "Marked Billed in the client's lead list. Convert the lead to record the sale.")
            )

        row.values = {
            "source": source,
            "model": model,
            "campaign": campaign,
            "owner": owner,
            "lead_date": lead_date,
            "month": month,
            "expected_note": expected_text[:60] if expected_text else None,
            "requirement": requirement,
            "location": (_text(first("location")) or "")[:200] or None,
            "lost": lost,
        }
        return row

    def _flag_existing_phones(self, rows: list[_Row]) -> None:
        """A phone on an open lead, or on a lead of the same day (an earlier upload of this file), skips the row."""
        phones = list({r.phone for r in rows if r.phone and not r.messages})
        open_leads: dict[str, str] = {}
        same_day: dict[tuple[str, date | None], str] = {}
        for start in range(0, len(phones), 500):
            chunk = phones[start : start + 500]
            for phone, lead_no, status, lead_date in self._db.execute(
                select(Lead.phone, Lead.lead_no, Lead.status, Lead.lead_date).where(
                    Lead.phone.in_(chunk), Lead.is_active
                )
            ):
                if status in OPEN_LEAD_STATUSES:
                    open_leads.setdefault(phone, lead_no)
                same_day.setdefault((phone, lead_date), lead_no)
        for row in rows:
            if row.messages or row.phone is None:
                continue
            found = open_leads.get(row.phone) or same_day.get((row.phone, row.values["lead_date"]))
            if found:
                row.skip = True
                row.messages.append(f"Lead {found} already has this phone number.")

    @staticmethod
    def _date(value: Any, row: _Row, label: str, today: date) -> date | None:
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        parsed: date | None = None
        if isinstance(value, datetime):
            parsed = value.date()
        elif isinstance(value, date):
            parsed = value
        else:
            text = str(value).strip()
            for fmt in _DATE_FORMATS:
                try:
                    parsed = datetime.strptime(text, fmt).date()
                    break
                except ValueError:
                    continue
        if parsed is None:
            row.warnings.append(f"The {label} '{value}' is not a date.")
            return None
        if parsed > today:
            row.warnings.append(f"The {label} {parsed:%d.%m.%Y} is in the future: today's date is used.")
            return today
        return parsed

    @staticmethod
    def _month(value: Any, base: date) -> date | None:
        """The first month named in the cell, as its first day: 'OCT' (the next October from `base`), 'Jan-27'."""
        if isinstance(value, datetime | date):
            return date(value.year, value.month, 1)
        match = _MONTH_TOKEN.search(str(value or "").lower())
        if match is None:
            return None
        month = _MONTHS.index(match.group(1)) + 1
        if match.group(2):
            year = int(match.group(2))
            return date(year + 2000 if year < 100 else year, month, 1)
        return date(base.year + (month < base.month), month, 1)

    # ------------------------------------------------------------------ saving

    def _create(self, row: _Row, branch: Branch) -> Lead:
        v = row.values
        model: MachineModel | None = v["model"]
        owner: Employee | None = v["owner"]
        lost = bool(v["lost"])
        lead = Lead(
            lead_no=next_document_no(self._db, company_id=branch.company_id, document_type="LEAD", branch_id=branch.id),
            branch_id=branch.id,
            status="Lost" if lost else "New",
            created_by_user_id=self._actor.id,
            principal_id=model.principal_id if model else None,
            lead_source_id=v["source"].id,
            campaign_id=v["campaign"].id if v["campaign"] else None,
            prospect_name=row.name,
            phone=row.phone,
            alternate_phone=row.alt_phone,
            interested_model_id=model.id if model else None,
            expected_purchase_month=v["month"],
            assigned_to_employee_id=owner.id if owner else None,
            lost_reason_lookup_id=self._lost_reason() if lost else None,
        )
        lead.lead_date = v["lead_date"]
        lead.location_text = v["location"]
        lead.requirement_note = v["requirement"]
        lead.expected_purchase_note = v["expected_note"]
        self._db.add(lead)
        self._db.flush()
        self._db.add(
            StatusHistory(
                entity_type=ENTITY,
                entity_id=lead.id,
                from_status=None,
                to_status=lead.status,
                changed_by_user_id=self._actor.id,
                changed_at=now(),
                remarks="Imported from the lead list",
            )
        )
        for sequence, (when, text) in enumerate(row.feedback, start=1):
            self._db.add(
                LeadFeedback(
                    lead_id=lead.id,
                    sequence_no=sequence,
                    feedback_date=when,
                    feedback_text=text,
                    created_by_user_id=self._actor.id,
                )
            )
        row.lead_no = lead.lead_no
        return lead

    def _lost_reason(self) -> int | None:
        assert self._refs is not None
        return self._refs.not_recorded_reason

    def _commit(self) -> None:
        try:
            self._db.flush()
            self._db.commit()
        except IntegrityError as error:
            self._db.rollback()
            raise ApiError("The leads could not be saved. Nothing was imported; try again.") from error


class _References:
    """The sources, models, campaigns and salespeople a row can name, looked up by their written-out names."""

    def __init__(self, db: Session) -> None:
        self._sources: dict[str, LeadSource] = {}
        for s in db.scalars(select(LeadSource).where(LeadSource.is_active)):
            for k in (_source_key(s.name), _source_key(s.code)):
                self._sources.setdefault(k, s)
        self._models = list(db.scalars(select(MachineModel).where(MachineModel.is_active)))
        self._generic_codes = set(_GENERIC_BY_LINE.values())
        self._generic = {m.model_code: m for m in self._models if m.model_code in self._generic_codes}
        self._campaigns = {_key(c.name): c for c in db.scalars(select(Campaign).where(Campaign.is_active))}
        team = select(Employee).where(Employee.id.in_(sales_team_employee_ids()), Employee.is_active)
        self._people = {_key(f"{e.first_name}{e.last_name or ''}"): e for e in db.scalars(team)}
        self.not_recorded_reason: int | None = db.scalar(
            select(LookupValue.id)
            .join(LookupType, LookupType.id == LookupValue.lookup_type_id)
            .where(LookupType.code == "LOST_REASON", LookupValue.code == "NOT_RECORDED", LookupValue.is_active)
        )
        self._unmatched_models: dict[str, int] = {}
        self._unmatched_campaigns: dict[str, int] = {}

    def source(self, text: str | None) -> LeadSource | None:
        return self._sources.get(_source_key(text)) if text else None

    def model(self, text: str | None) -> tuple[MachineModel | None, bool]:
        """(the model, whether the written text should be kept in the requirement note).

        A kind of machine (BHL, Wheel loader) takes its "any model" entry. A model written without its variant (EX210
        for EX-210 INFRA, PRIME, SUPER ...) takes the "any" entry of its product line, and the text is kept."""
        if not text:
            return None, False
        wanted = _key(text)
        if wanted in _GENERIC_ALIASES and (generic := self._generic.get(_GENERIC_ALIASES[wanted])):
            return generic, False
        real = [m for m in self._models if m.model_code not in self._generic_codes]
        exact = [m for m in real if wanted in (_key(m.model_code), _key(m.model_name))]
        if len(exact) == 1:
            return exact[0], False
        starts = [m for m in real if _key(m.model_code).startswith(wanted)] if len(wanted) >= 3 else []
        if not exact and len(starts) == 1:
            return starts[0], False
        lines = {m.product_line for m in starts}
        if not exact and len(starts) > 1 and len(lines) == 1:
            generic = self._generic.get(_GENERIC_BY_LINE.get(lines.pop(), ""))
            if generic is not None:
                return generic, True
        self._unmatched_models[text] = self._unmatched_models.get(text, 0) + 1
        return None, True

    def campaign(self, text: str | None) -> Campaign | None:
        if not text:
            return None
        found = self._campaigns.get(_key(text))
        if found is None:
            self._unmatched_campaigns[text] = self._unmatched_campaigns.get(text, 0) + 1
        return found

    def salesperson(self, text: str | None) -> Employee | None:
        return self._people.get(_key(text)) if text else None

    def notes(self, rows: int) -> list[str]:
        notes = [f"{rows} row{'s' if rows != 1 else ''} read."]
        if self._unmatched_models:
            listed = ", ".join(f"{name} ({n})" for name, n in sorted(self._unmatched_models.items()))
            notes.append(f"Models not in the model list, kept in the requirement note: {listed}.")
        if self._unmatched_campaigns:
            listed = ", ".join(f"{name} ({n})" for name, n in sorted(self._unmatched_campaigns.items()))
            notes.append(f"Campaigns not found, left blank: {listed}. Add them under Pre-sales lists to link leads.")
        return notes
