from trishul_api.common.errors import ApiError
from trishul_api.modules.hr.performance.goal_template import (
    SCORING_METHODS,
    STATUSES,
    validate_kpi_scoring,
    validate_template_weights,
)
from trishul_api.modules.hr.performance.hierarchy import kpi_visible_without_kpa


def test_template_statuses_cover_draft_active_and_inactive() -> None:
    assert STATUSES == ("Draft", "Active", "Inactive")
    assert "fixed_slabs" in SCORING_METHODS
    assert "manual" in SCORING_METHODS


def test_eighty_twenty_allocation_requires_matching_behaviour_weight() -> None:
    allocation = {"totalWeight": 100, "performanceWeight": 80, "behaviourWeight": 10}
    try:
        validate_template_weights(allocation, [{"weight": 80, "kpas": [{"kpis": [{"weight": 80}]}]}], [{"weight": 10}])
        raise AssertionError("80/10 should fail the 80/20 client rule")
    except ApiError as exc:
        assert "20" in str(exc)


def test_kra_weights_must_equal_performance_allocation() -> None:
    allocation = {"totalWeight": 100, "performanceWeight": 80, "behaviourWeight": 20}
    try:
        validate_template_weights(allocation, [{"weight": 40, "kpas": [{"kpis": [{"weight": 40}]}]}], [{"weight": 20}])
        raise AssertionError("KRA total 40 should fail when performance allocation is 80")
    except ApiError as exc:
        assert "80" in str(exc)


def test_template_accepts_direct_kra_kpi_and_kpa_kpi_rows() -> None:
    allocation = {"totalWeight": 100, "performanceWeight": 80, "behaviourWeight": 20}
    validate_template_weights(
        allocation,
        [
            {"kraName": "Financial", "weight": 50, "kpis": [{"weight": 20}], "kpas": [{"kpis": [{"weight": 30}]}]},
            {"kraName": "Customer", "weight": 30, "kpis": [{"weight": 30}], "kpas": []},
        ],
        [{"weight": 10}, {"weight": 10}],
    )


def test_kpi_weights_must_equal_kra_weightage() -> None:
    allocation = {"totalWeight": 100, "performanceWeight": 80, "behaviourWeight": 20}
    try:
        validate_template_weights(allocation, [{"kraName": "Financial", "weight": 80, "kpas": [{"kpis": [{"weight": 60}, {"weight": 50}]}]}], [{"weight": 20}])
        raise AssertionError("KPI total 110 should fail")
    except ApiError as exc:
        assert "80" in str(exc)


def test_fixed_slabs_and_quarter_targets_are_validated() -> None:
    validate_kpi_scoring(
        {
            "kpiName": "ASC Target",
            "scoringMethod": "fixed_slabs",
            "scoringSlabs": [
                {"label": "Above 90%", "score": 10},
                {"label": "76-90%", "score": 8},
                {"label": "61-75%", "score": 6},
                {"label": "51-60%", "score": 4},
                {"label": "Up to 50%", "score": 0},
            ],
            "quarterTargets": {"Q1": 22, "Q2": 18, "Q3": 25, "Q4": 35},
        }
    )
    try:
        validate_kpi_scoring({"kpiName": "ASC Target", "scoringMethod": "fixed_slabs", "scoringSlabs": []})
        raise AssertionError("Missing slabs should fail")
    except ApiError as exc:
        assert "scoring slabs" in str(exc).lower()
    try:
        validate_kpi_scoring(
            {
                "kpiName": "ASC Target",
                "scoringMethod": "percent_slabs",
                "scoringSlabs": [{"label": "Above 90%", "score": 10}],
                "quarterTargets": {"Q1": 22, "Q2": 18, "Q3": 25, "Q4": 20},
            }
        )
        raise AssertionError("Quarter totals other than 100 should fail")
    except ApiError as exc:
        assert "100%" in str(exc)


def test_kpi_can_be_selected_without_a_kpa() -> None:
    assert kpi_visible_without_kpa(True, True) is True
    assert kpi_visible_without_kpa(False, True) is False
    assert kpi_visible_without_kpa(True, False) is False
