"""TA rates per company (client point 43): each company saves its own bike and car rate, and every trip,
employee total and month summary uses the rates of the employee's company."""

from collections.abc import Iterator
from datetime import datetime
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from trishul_api.config import Settings

from .sqlite_db import insert_row, sqlite_engine
from .test_customer_sites import make_client

TABLES = [
    "core.company",
    "core.branch",
    "core.employee",
    "core.app_user",
    "core.customer_site",
    "core.status_history",
    "core.attachment",
    "hr.designation",
    "hr.salary_component",
    "hr.salary_structure",
    "hr.salary_structure_line",
    "hr.tada_rate",
    "svc.service_call",
    "svc.service_visit",
    "trk.trackable_activity",
    "trk.trip",
]

TRISHUL, TREAD, NEW_CO = 1, 2, 3
RAVI, ANIL, SUNIL = 11, 12, 13  # Ravi and Sunil work for Trishul, Anil for Tread
URL = "/api/v1/hr/tada"
HR = {"core.employee.view", "core.employee.manage"}


@pytest.fixture
def db() -> Engine:
    engine = sqlite_engine(TABLES)
    for company_id, code in ((TRISHUL, "TRISHUL"), (TREAD, "TREAD"), (NEW_CO, "NEWCO")):
        insert_row(engine, "core.company", id=company_id, code=code, legal_name=code.title(), trade_name=code.title())
        insert_row(
            engine, "core.branch", id=company_id, company_id=company_id, code=f"B{company_id}", name="Head office"
        )
    for employee_id, company_id, name in ((RAVI, TRISHUL, "Ravi"), (ANIL, TREAD, "Anil"), (SUNIL, TRISHUL, "Sunil")):
        insert_row(
            engine,
            "core.employee",
            id=employee_id,
            company_id=company_id,
            branch_id=company_id,
            employee_code=f"E{employee_id}",
            first_name=name,
        )
    insert_row(engine, "hr.tada_rate", company_id=TRISHUL, bike_per_km=Decimal("3.00"), car_per_km=Decimal("5.50"))
    insert_row(engine, "hr.tada_rate", company_id=TREAD, bike_per_km=Decimal("2.00"), car_per_km=None)
    trips: list[tuple[int, int, str, str]] = [
        (1, RAVI, "Own bike", "10"),
        (2, RAVI, "Own car", "20"),
        (3, ANIL, "Own bike", "10"),
        (4, ANIL, "Own car", "20"),  # Tread has no car rate: no TA
        (5, SUNIL, "Own bike", "5"),
    ]
    for trip_id, employee_id, vehicle, km in trips:
        insert_row(
            engine, "trk.trackable_activity", id=trip_id, module_code="SVC", source_table="x", employee_id=employee_id
        )
        _trip(engine, trip_id, employee_id, vehicle_type=vehicle, gps_distance_km=Decimal(km))
    return engine


def _trip(engine: Engine, trip_id: int, employee_id: int, **more: Any) -> None:
    values: dict[str, Any] = {
        "id": trip_id,
        "trackable_activity_id": trip_id,
        "employee_id": employee_id,
        "trip_type": "To site",
        "start_at": datetime(2026, 12, 8, 9, 0),
        "start_latitude": 20.3,
        "start_longitude": 85.8,
        "status": "Completed",
        "is_distance_adjusted": False,
        "is_active": True,
    }
    insert_row(engine, "trk.trip", **(values | more))


@pytest.fixture
def hr(settings: Settings, db: Engine) -> Iterator[TestClient]:
    with make_client(settings, db, HR) as client:
        yield client


def test_each_trip_uses_the_rate_of_the_employees_company(hr: TestClient) -> None:
    report = hr.get(f"{URL}/report", params={"month": "2026-12", "pageSize": 50})
    assert report.status_code == 200, report.text
    body = report.json()
    lines = {t["id"]: (t["ratePerKm"], t["taAmount"]) for t in body["items"]}
    assert lines == {
        1: ("3.00", "30.00"),
        2: ("5.50", "110.00"),
        3: ("2.00", "20.00"),
        4: (None, None),
        5: ("3.00", "15.00"),
    }
    assert body["summary"]["bikeAllowance"] == "65.00"
    assert body["summary"]["carAllowance"] == "110.00"
    assert body["summary"]["totalTaPayable"] == "175.00"
    assert "rates" not in body

    # Sorting by TA amount uses each company's rate too.
    ordered = hr.get(f"{URL}/report", params={"month": "2026-12", "sort": "-taAmount", "vehicleType": "Own bike"})
    assert [t["id"] for t in ordered.json()["items"]] == [1, 3, 5]


def test_employee_totals_use_their_company_rates(hr: TestClient) -> None:
    response = hr.get(f"{URL}/employees", params={"month": "2026-12"})
    assert response.status_code == 200, response.text
    body = response.json()
    people = {e["employeeId"]: e for e in body["items"]}
    assert (people[RAVI]["bikeTaAmount"], people[RAVI]["carTaAmount"], people[RAVI]["taAmount"]) == (
        "30.00",
        "110.00",
        "140.00",
    )
    assert (people[ANIL]["bikeTaAmount"], people[ANIL]["carTaAmount"], people[ANIL]["taAmount"]) == (
        "20.00",
        "0.00",
        "20.00",
    )
    assert people[SUNIL]["taAmount"] == "15.00"
    summary = body["summary"]
    assert (summary["bikeAllowance"], summary["carAllowance"], summary["totalTaPayable"]) == (
        "65.00",
        "110.00",
        "175.00",
    )
    assert summary["payableKm"] == "65.000"

    tread = hr.get(f"{URL}/employees", params={"month": "2026-12", "companyId": TREAD}).json()
    assert [e["employeeId"] for e in tread["items"]] == [ANIL]
    assert tread["summary"]["totalTaPayable"] == "20.00"


def test_rates_are_listed_and_saved_per_company(hr: TestClient) -> None:
    rates = {r["companyId"]: r for r in hr.get(f"{URL}/rates").json()}
    assert set(rates) == {TRISHUL, TREAD, NEW_CO}
    assert (rates[TREAD]["bikePerKm"], rates[TREAD]["carPerKm"], rates[TREAD]["carConfigured"]) == ("2.00", None, False)
    # A company without saved rates: the 2.50 bike default, no car rate.
    assert rates[NEW_CO]["bikePerKm"] == "2.50" and not rates[NEW_CO]["bikeConfigured"]

    saved = hr.post(f"{URL}/rates", json={"companyId": TREAD, "bikePerKm": "2.25", "carPerKm": "5.00"})
    assert saved.status_code == 201, saved.text
    assert saved.json()["companyName"] == "Tread" and saved.json()["carConfigured"]
    created = hr.post(f"{URL}/rates", json={"companyId": NEW_CO, "bikePerKm": "4.00", "carPerKm": "6.00"})
    assert created.status_code == 201, created.text

    # Only Tread's trips change: Anil's car trip now has TA, Ravi's are as before.
    lines = {t["id"]: t["taAmount"] for t in hr.get(f"{URL}/report", params={"month": "2026-12"}).json()["items"]}
    assert (lines[1], lines[3], lines[4]) == ("30.00", "22.50", "100.00")

    unknown = hr.post(f"{URL}/rates", json={"companyId": 99, "bikePerKm": "2.00", "carPerKm": "5.00"})
    assert unknown.status_code == 400 and "companyId" in unknown.json()["errors"]
    missing = hr.post(f"{URL}/rates", json={"bikePerKm": "2.00", "carPerKm": "5.00"})
    assert missing.status_code == 422


def test_trip_detail_shows_its_company_rate(hr: TestClient) -> None:
    detail = hr.get(f"{URL}/trips/3")
    assert detail.status_code == 200, detail.text
    assert (detail.json()["ratePerKm"], detail.json()["taAmount"]) == ("2.00", "20.00")


def test_only_hr_managers_save_rates(settings: Settings, db: Engine) -> None:
    with make_client(settings, db, {"core.employee.view"}) as viewer:
        assert viewer.get(f"{URL}/rates").status_code == 200
        refused = viewer.post(f"{URL}/rates", json={"companyId": TREAD, "bikePerKm": "2.00", "carPerKm": "5.00"})
        assert refused.status_code == 403
