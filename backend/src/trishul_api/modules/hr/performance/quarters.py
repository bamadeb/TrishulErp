"""Financial-year quarters. HR does not create these periods."""

from __future__ import annotations

from datetime import date
from typing import Any

QUARTERS = (
    ("Q1", "April – June", 4, 1, 6, 30, 0),
    ("Q2", "July – September", 7, 1, 9, 30, 0),
    ("Q3", "October – December", 10, 1, 12, 31, 0),
    ("Q4", "January – March", 1, 1, 3, 31, 1),
)


def financial_start_year(value: date | None = None) -> int:
    today = value or date.today()
    return today.year if today.month >= 4 else today.year - 1


def year_label(start_year: int) -> str:
    return f"{start_year}-{str(start_year + 1)[-2:]}"


def parse_start_year(label: str | None) -> int:
    text = str(label or "").strip()
    if len(text) >= 4 and text[:4].isdigit():
        return int(text[:4])
    return financial_start_year()


def quarters_for_year(label: str | None) -> list[dict[str, Any]]:
    start_year = parse_start_year(label)
    financial_year = year_label(start_year)
    rows = []
    for code, period, start_month, start_day, end_month, end_day, end_year_offset in QUARTERS:
        rows.append(
            {
                "code": code,
                "name": code,
                "period": period,
                "financialYear": financial_year,
                "periodStart": date(start_year + (1 if start_month < 4 else 0), start_month, start_day).isoformat(),
                "periodEnd": date(start_year + end_year_offset, end_month, end_day).isoformat(),
                "availability": "Always available",
            }
        )
    return rows


def financial_years(service: Any | None = None) -> list[str]:
    current = financial_start_year()
    years = {year_label(current - 1), year_label(current), year_label(current + 1)}
    if service is not None:
        rows = service._rows(
            """
            SELECT DISTINCT financial_year
            FROM hr.performance_cycle
            WHERE financial_year IS NOT NULL AND LTRIM(RTRIM(financial_year)) <> N''
            """
        )
        for row in rows:
            label = str(row.get("financialYear") or "").strip()
            if label:
                years.add(label)
        fiscal = service._rows(
            """
            SELECT start_date
            FROM acc.fiscal_year
            WHERE is_active = 1 AND start_date IS NOT NULL
            """
        )
        for row in fiscal:
            start = row.get("startDate")
            if start:
                years.add(year_label(parse_start_year(str(start)[:4])))
    return sorted(years, reverse=True)


def quarters_for_years(years: list[str]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for year in years:
        rows.extend(quarters_for_year(year))
    return rows


def quarter_for_dates(period_start: Any, period_end: Any) -> dict[str, Any] | None:
    start = str(period_start or "")[:10]
    end = str(period_end or "")[:10]
    if not start or not end:
        return None
    year = parse_start_year(start)
    if start[5:7] in {"01", "02", "03"}:
        year -= 1
    for row in quarters_for_year(year_label(year)):
        if row["periodStart"] == start and row["periodEnd"] == end:
            return row
    return None
