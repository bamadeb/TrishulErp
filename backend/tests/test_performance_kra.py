from trishul_api.modules.hr.performance.kpa import EXCEL_COLUMNS
from trishul_api.modules.hr.performance.kra import (
    DIRECTIONS,
    FREQUENCIES,
    _optional_kra_weight,
    _overlaps,
    _weight,
    department_applies,
    kpi_weight_total,
)


def test_kpi_weights_ignore_inactive_and_the_row_being_edited() -> None:
    rows = [
        {"id": 1, "weight": 40, "isActive": True},
        {"id": 2, "weight": 60, "isActive": True},
        {"id": 3, "weight": 20, "isActive": False},
    ]
    assert kpi_weight_total(rows) == 100
    assert kpi_weight_total(rows, exclude_id=2) == 40


def test_designation_overlap_treats_empty_as_all_designations() -> None:
    assert _overlaps([], [1]) is True
    assert _overlaps([1, 2], [2, 3]) is True
    assert _overlaps([1], [2]) is False


def test_all_departments_applies_to_every_department() -> None:
    assert department_applies(None, 1) is True
    assert department_applies(1, None) is True
    assert department_applies(1, 1) is True
    assert department_applies(1, 2) is False


def test_weight_must_be_inside_one_to_one_hundred() -> None:
    assert _weight(25, "KRA weightage") == 25
    try:
        _weight(0, "KRA weightage")
        raise AssertionError("zero weight should fail")
    except Exception as exc:
        assert "KRA weightage" in str(exc)


class _WeightService:
    def __init__(self, weight: float | None = None) -> None:
        self.weight = weight

    def _one(self, _sql: str, _params: dict | None = None) -> dict | None:
        if self.weight is None:
            return None
        return {"weight": self.weight}


def test_kra_save_does_not_require_weightage() -> None:
    assert _optional_kra_weight(_WeightService(), None, None) == 0.0
    assert _optional_kra_weight(_WeightService(), None, "") == 0.0
    assert _optional_kra_weight(_WeightService(), None, 0) == 0.0
    assert _optional_kra_weight(_WeightService(25), 1, "") == 25
    assert _optional_kra_weight(_WeightService(0), 1, 0) == 0
    assert _optional_kra_weight(_WeightService(), None, 15) == 15


def test_supported_kpi_measure_choices() -> None:
    assert "Exact Target" in DIRECTIONS
    assert FREQUENCIES == ("Monthly", "Quarterly")


def test_kpa_excel_columns_match_the_client_format() -> None:
    assert EXCEL_COLUMNS == ["KRA", "KPA", "KPI", "Weightage Break Up", "Tracking Mechanism", "Score", "Remarks"]


def test_kpi_weights_under_one_kpa_cannot_hide_inactive_rows() -> None:
    rows = [
        {"id": 88, "weight": 50, "isActive": True, "kpaId": 1},
        {"id": 89, "weight": 50, "isActive": True, "kpaId": 1},
        {"id": 90, "weight": 25, "isActive": True, "kpaId": 2},
    ]
    under_first = [row for row in rows if row["kpaId"] == 1]
    assert kpi_weight_total(under_first) == 100
    assert kpi_weight_total(rows) == 125
