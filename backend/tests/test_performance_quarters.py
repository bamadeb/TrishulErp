from datetime import date

from trishul_api.modules.hr.performance.quarters import (
    financial_start_year,
    quarter_for_dates,
    quarters_for_year,
    year_label,
)


def test_financial_year_starts_in_april() -> None:
    assert financial_start_year(date(2026, 4, 1)) == 2026
    assert financial_start_year(date(2026, 3, 31)) == 2025
    assert year_label(2026) == "2026-27"


def test_every_financial_year_has_four_default_quarters() -> None:
    rows = quarters_for_year("2026-27")
    assert [row["code"] for row in rows] == ["Q1", "Q2", "Q3", "Q4"]
    assert rows[0]["periodStart"] == "2026-04-01" and rows[0]["periodEnd"] == "2026-06-30"
    assert rows[1]["periodStart"] == "2026-07-01" and rows[1]["periodEnd"] == "2026-09-30"
    assert rows[2]["periodStart"] == "2026-10-01" and rows[2]["periodEnd"] == "2026-12-31"
    assert rows[3]["periodStart"] == "2027-01-01" and rows[3]["periodEnd"] == "2027-03-31"
    assert all(row["availability"] == "Always available" for row in rows)


def test_quarter_lookup_matches_standard_period_dates() -> None:
    match = quarter_for_dates("2026-07-01", "2026-09-30")
    assert match is not None
    assert match["code"] == "Q2"
    assert match["financialYear"] == "2026-27"
