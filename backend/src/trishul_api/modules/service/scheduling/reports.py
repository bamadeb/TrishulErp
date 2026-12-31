"""The service schedule in figures: per branch, engineer, source and month, a month's days, and Excel.

Every figure covers the services this user sees on the list, by the date they are due. Cancelled services are left out:
the ASC or the warranty they came from no longer asks for them.
"""

import datetime as dt
import io
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from trishul_api.auth import CurrentUser, RequestScope
from trishul_api.common.errors import ApiError
from trishul_api.modules.service.scheduling.repository import ScheduleRepository, Tally
from trishul_api.modules.service.scheduling.schemas import (
    PlannedServiceItem,
    ScheduleCalendar,
    ScheduleCalendarQuery,
    ScheduleDay,
    ScheduleExportQuery,
    ScheduleFigures,
    ScheduleReport,
    ScheduleReportQuery,
)

EXPORT_LIMIT = 20_000
SOURCES = {"ASC": "ASC contract", "Warranty": "Warranty", "Model": "Marked on the machine"}


@dataclass
class _Sum:
    key: int | None
    name: str
    by_status: dict[str, int] = field(default_factory=lambda: defaultdict(int))

    def figures(self) -> ScheduleFigures:
        n = self.by_status
        completed, skipped = n["Done"], n["Skipped"]
        pending = n["Upcoming"] + n["Due"] + n["Call raised"]
        overdue = n["Overdue"]
        # A skipped service was not to be done, so it doesn't lower the share.
        asked = completed + pending + overdue
        return ScheduleFigures(
            id=self.key,
            name=self.name,
            scheduled=asked + skipped,
            completed=completed,
            pending=pending,
            overdue=overdue,
            skipped=skipped,
            call_raised=n["Call raised"],
            completed_percent=round(completed * 100 / asked) if asked else None,
        )


def month_of(day: dt.date) -> tuple[dt.date, dt.date]:
    first = day.replace(day=1)
    return first, (first + dt.timedelta(days=32)).replace(day=1) - dt.timedelta(days=1)


class ScheduleReports:
    def __init__(self, repo: ScheduleRepository, actor: CurrentUser, scope: RequestScope, today: dt.date) -> None:
        self._repo = repo
        self._actor = actor
        self._scope = scope
        self._today = today

    def report(self, query: ScheduleReportQuery) -> ScheduleReport:
        first, last = month_of(self._today)
        start = query.due_from or (min(first, query.due_to) if query.due_to else first)
        end = query.due_to or max(last, start)
        if end < start:
            raise ApiError("The period ends before it starts.", errors={"dueTo": ["Must be after the start."]})
        period = query.model_copy(update={"due_from": start, "due_to": end})
        tallies = self._repo.tallies(self._actor, self._scope, period)
        return ScheduleReport(
            due_from=start,
            due_to=end,
            totals=_total(tallies),
            by_branch=_group(tallies, lambda t: (t.branch_id, t.branch_name or "No branch")),
            by_engineer=_group(tallies, lambda t: (t.engineer_id, t.engineer_name or "No engineer")),
            by_source=_group(tallies, lambda t: (None, SOURCES.get(t.source, t.source))),
            by_month=[s.figures() for _, s in sorted(_sums(tallies, _month).items())],
            without_date=self._repo.without_date(self._actor, self._scope, query),
        )

    def calendar(self, query: ScheduleCalendarQuery) -> ScheduleCalendar:
        year, month = (int(part) for part in query.month.split("-"))
        first, last = month_of(dt.date(year, month, 1))
        period = query.model_copy(update={"due_from": first, "due_to": last})
        days: dict[dt.date, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        for day, status, count in self._repo.per_day(self._actor, self._scope, period):
            days[day][status] += count
        return ScheduleCalendar(
            month=query.month,
            days=[
                ScheduleDay(
                    day=day,
                    overdue=n["Overdue"],
                    due=n["Due"],
                    upcoming=n["Upcoming"],
                    call_raised=n["Call raised"],
                    done=n["Done"],
                    skipped=n["Skipped"],
                )
                for day, n in sorted(days.items())
            ],
        )

    def workbook(self, query: ScheduleExportQuery) -> bytes:
        rows = self._repo.rows(self._actor, self._scope, query, EXPORT_LIMIT + 1)
        if len(rows) > EXPORT_LIMIT:
            raise ApiError(f"More than {EXPORT_LIMIT:,} services: choose a shorter period or a branch.")
        book = Workbook()
        sheet = book.active
        assert sheet is not None
        _services(sheet, rows)
        tallies = self._repo.tallies(self._actor, self._scope, query, status=query.status)
        summary = book.create_sheet("Summary")
        _summary(
            summary,
            (
                ("Branch", _group(tallies, lambda t: (t.branch_id, t.branch_name or "No branch"))),
                ("Engineer", _group(tallies, lambda t: (t.engineer_id, t.engineer_name or "No engineer"))),
                ("Planned under", _group(tallies, lambda t: (None, SOURCES.get(t.source, t.source)))),
            ),
            _total(tallies),
        )
        out = io.BytesIO()
        book.save(out)
        return out.getvalue()


def _month(tally: Tally) -> tuple[int, str]:
    if tally.year is None or tally.month is None:  # never in a report, whose services have a date
        return 0, "No date"
    return tally.year * 100 + tally.month, f"{dt.date(tally.year, tally.month, 1):%b %Y}"


def _sums[K](tallies: Iterable[Tally], by: Callable[[Tally], tuple[K, str]]) -> dict[tuple[K, str], _Sum]:
    sums: dict[tuple[K, str], _Sum] = {}
    for tally in tallies:
        key, name = by(tally)
        item = sums.setdefault((key, name), _Sum(key if isinstance(key, int) else None, name))
        item.by_status[tally.status] += tally.count
    return sums


def _group(tallies: Iterable[Tally], by: Callable[[Tally], tuple[int | None, str]]) -> list[ScheduleFigures]:
    """The most overdue first."""
    rows = [s.figures() for s in _sums(tallies, by).values()]
    return sorted(rows, key=lambda r: (-r.overdue, -r.pending, r.name))


def _total(tallies: Iterable[Tally]) -> ScheduleFigures:
    total = _Sum(None, "Total")
    for tally in tallies:
        total.by_status[tally.status] += tally.count
    return total.figures()


# ------------------------------------------------------------------------------------------------ Excel


def service_text(item: PlannedServiceItem) -> str:
    visit = None
    if item.period_no is not None:
        visit = f"Visit {item.period_no}" + (f" of {item.visits_included}" if item.visits_included else "")
    return ", ".join(p for p in (visit, item.service_name) if p) or "Service"


_COLUMNS: tuple[tuple[str, int, Callable[[PlannedServiceItem], object]], ...] = (
    ("Due date", 13, lambda i: i.due_date),
    ("Due hours", 11, lambda i: i.due_hmr),
    ("First planned", 14, lambda i: i.original_due_date),
    ("Serial no", 18, lambda i: i.serial_number),
    ("Model", 18, lambda i: i.model_name),
    ("Customer", 32, lambda i: i.customer_name),
    ("Site", 22, lambda i: i.site_name),
    ("Service", 28, service_text),
    ("Planned under", 15, lambda i: SOURCES.get(i.source, i.source)),
    ("ASC no", 18, lambda i: i.contract_no),
    ("Branch", 16, lambda i: i.branch_name),
    ("Engineer", 24, lambda i: i.engineer_name),
    ("Status", 13, lambda i: i.status),
    ("Call no", 16, lambda i: i.call_no),
    ("Why moved", 30, lambda i: i.reschedule_reason),
)
_FIGURES: tuple[tuple[str, Callable[[ScheduleFigures], object]], ...] = (
    ("Scheduled", lambda f: f.scheduled),
    ("Completed", lambda f: f.completed),
    ("Pending", lambda f: f.pending),
    ("Overdue", lambda f: f.overdue),
    ("Skipped", lambda f: f.skipped),
    ("Completed %", lambda f: f.completed_percent),
)


def _services(sheet: Worksheet, rows: Sequence[PlannedServiceItem]) -> None:
    sheet.title = "Services"
    _append(sheet, [name for name, _, _ in _COLUMNS], bold=True)
    for item in rows:
        _append(sheet, [get(item) for _, _, get in _COLUMNS])
    for index, (_, width, _) in enumerate(_COLUMNS, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions


def _summary(sheet: Worksheet, groups: Iterable[tuple[str, list[ScheduleFigures]]], total: ScheduleFigures) -> None:
    for title, rows in groups:
        _append(sheet, [title, *(name for name, _ in _FIGURES)], bold=True)
        for row in rows:
            _append(sheet, [row.name, *(get(row) for _, get in _FIGURES)])
        _append(sheet, ["Total", *(get(total) for _, get in _FIGURES)], bold=True)
        sheet.append([])
    sheet.column_dimensions["A"].width = 32
    for index in range(2, len(_FIGURES) + 2):
        sheet.column_dimensions[get_column_letter(index)].width = 13


def _append(sheet: Worksheet, values: Sequence[object], *, bold: bool = False) -> None:
    sheet.append(list(values))
    for cell in sheet[sheet.max_row]:
        if cell.data_type == "f":  # a name that starts with "=" is text, never a formula
            cell.data_type = "s"
        if isinstance(cell.value, dt.date):
            cell.number_format = "dd-mm-yyyy"
        if bold:
            cell.font = Font(bold=True)
