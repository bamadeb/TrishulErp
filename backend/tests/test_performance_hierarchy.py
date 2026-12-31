from trishul_api.common.errors import ApiError
from trishul_api.modules.hr.performance.hierarchy import (
    kpi_visible,
    kpa_visible,
    kra_visible,
    require_active_kpa,
    require_active_kpi,
    require_active_kra,
)


class _FakeService:
    def __init__(self, rows: dict[str, dict]) -> None:
        self.rows = rows

    def _one(self, sql: str, params: dict | None = None) -> dict | None:
        key = "kpi" if "performance_rating_config" in sql else "kpa" if "performance_kpa" in sql else "kra"
        return self.rows.get(key)


def test_only_fully_active_hierarchy_is_visible() -> None:
    assert kra_visible(True) is True
    assert kpa_visible(True, True) is True
    assert kpi_visible(True, True, True) is True


def test_inactive_parent_or_child_is_hidden() -> None:
    assert kpi_visible(True, False, True) is False
    assert kpi_visible(True, True, False) is False
    assert kpi_visible(False, True, True) is False
    assert kpi_visible(False, False, True) is False
    assert kpa_visible(False, True) is False
    assert kpa_visible(True, False) is False
    assert kra_visible(False) is False


def test_save_validation_accepts_only_the_fully_active_hierarchy() -> None:
    service = _FakeService(
        {
            "kra": {"id": 1, "name": "Customer Focus", "departmentId": 1, "isActive": True},
            "kpa": {"id": 1, "name": "Shinarai", "kraId": 1, "departmentId": 1, "isActive": True, "kraIsActive": True},
            "kpi": {"id": 111, "name": "KPI", "kpaId": 1, "kraId": 1, "isActive": True, "kpaIsActive": True, "kraIsActive": True},
        }
    )
    assert require_active_kra(service, 1)["id"] == 1
    assert require_active_kpa(service, 1)["id"] == 1
    assert require_active_kpi(service, 111)["id"] == 111


def test_save_validation_rejects_inactive_parent_or_child() -> None:
    cases = [
        {"kra": False, "kpa": True, "kpi": True},
        {"kra": True, "kpa": False, "kpi": True},
        {"kra": True, "kpa": True, "kpi": False},
        {"kra": False, "kpa": False, "kpi": True},
    ]
    for case in cases:
        service = _FakeService(
            {
                "kra": {"id": 1, "name": "Customer Focus", "departmentId": 1, "isActive": case["kra"]},
                "kpa": {
                    "id": 1,
                    "name": "Shinarai",
                    "kraId": 1,
                    "departmentId": 1,
                    "isActive": case["kpa"],
                    "kraIsActive": case["kra"],
                },
                "kpi": {
                    "id": 111,
                    "name": "KPI",
                    "kpaId": 1,
                    "kraId": 1,
                    "isActive": case["kpi"],
                    "kpaIsActive": case["kpa"],
                    "kraIsActive": case["kra"],
                },
            }
        )
        if not case["kra"]:
            try:
                require_active_kra(service, 1)
                raise AssertionError("inactive KRA should fail")
            except ApiError as exc:
                assert "active KRA" in str(exc)
        try:
            require_active_kpa(service, 1)
            if case["kra"] and case["kpa"]:
                pass
            else:
                raise AssertionError("inactive KPA hierarchy should fail")
        except ApiError as exc:
            assert "active KPA" in str(exc)
        try:
            require_active_kpi(service, 111)
            raise AssertionError("inactive KPI hierarchy should fail")
        except ApiError as exc:
            assert "active KPI" in str(exc)
