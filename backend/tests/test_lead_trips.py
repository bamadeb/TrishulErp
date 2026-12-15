"""Salesperson tracking on leads: the trips made for a lead, and who is travelling for it now.

A PRE trip is started by the salesperson's phone against a sales activity (the trk engine, see
test_trk_api); these tests cover the lead's side: which trips belong to a lead, who may see them, and the
"on a trip" flag of the lead list.
"""

from collections.abc import Iterator
from datetime import datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from trishul_api.auth import get_current_user, get_db
from trishul_api.config import Settings
from trishul_api.db import set_audit_context
from trishul_api.main import create_app

from .conftest import make_user
from .sqlite_db import insert_row, sqlite_engine

TABLES = [
    "core.branch",
    "core.employee",
    "core.user_device",
    "core.app_user",
    "core.audit_log",
    "core.status_history",
    "core.number_series",
    "core.machine_model",
    "core.customer",
    "pre.lead",
    "pre.lead_source",
    "pre.entity_rating",
    "pre.sales_activity",
    "pre.opportunity",
    "trk.trackable_activity",
    "trk.trip",
    "trk.trip_gps_point",
    "trk.trip_distance_adjustment",
    "trk.trip_vehicle_type",
]
ASHA, BINOD = 11, 12
LEAD, OTHER_LEAD, DEAL = 1, 2, 100
ACTIVITY_ASHA, ACTIVITY_BINOD, ACTIVITY_DEAL, ACTIVITY_OTHER = 21, 22, 23, 24
DONE, RUNNING, ON_DEAL, OTHER_LEAD_TRIP, SERVICE_TRIP, REMOVED = 31, 32, 33, 34, 35, 36
REVIEW = frozenset({"pre.lead.view.team", "trk.trip.view.team"})
SALESPERSON = frozenset({"pre.lead.view", "trk.trip.manage"})


def _trip(engine: Engine, trip_id: int, activity: int, employee: int, hour: int, **more: Any) -> None:
    values: dict[str, Any] = {
        "id": trip_id,
        "trackable_activity_id": activity,
        "employee_id": employee,
        "trip_type": "To site",
        "start_at": datetime(2026, 12, 8, hour, 0),
        "start_latitude": 20.3,
        "start_longitude": 85.8,
        "status": "Completed",
        "gps_distance_km": 12.5,
    }
    insert_row(engine, "trk.trip", **(values | more))


def _activity(engine: Engine, row_id: int, source_id: int, employee: int, module: str = "PRE") -> None:
    insert_row(
        engine,
        "trk.trackable_activity",
        id=row_id,
        module_code=module,
        source_schema="pre" if module == "PRE" else "svc",
        source_table="sales_activity" if module == "PRE" else "service_visit",
        source_id=source_id,
        employee_id=employee,
    )


@pytest.fixture
def db() -> Engine:
    engine = sqlite_engine(TABLES)
    insert_row(engine, "core.branch", id=1, company_id=1, code="BBSR", name="Bhubaneswar", branch_type="Branch")
    insert_row(
        engine, "core.number_series", company_id=1, branch_id=1, document_type="LEAD", prefix="BBSR/LD/",
        next_number=10, padding=5,
    )  # fmt: skip
    insert_row(engine, "core.app_user", id=5, username="asha", cognito_sub="x")
    insert_row(engine, "core.employee", id=ASHA, employee_code="E11", first_name="Asha", last_name="Rao", branch_id=1)
    insert_row(engine, "core.employee", id=BINOD, employee_code="E12", first_name="Binod", last_name="Das", branch_id=1)
    insert_row(engine, "pre.lead_source", id=1, code="WALK", name="Walk-in")
    for lead, no, assignee in ((LEAD, "BBSR/LD/00001", ASHA), (OTHER_LEAD, "BBSR/LD/00002", ASHA)):
        insert_row(
            engine, "pre.lead", id=lead, lead_no=no, branch_id=1, lead_source_id=1, prospect_name="Ravi",
            phone="9000000000", status="New", assigned_to_employee_id=assignee, created_by_user_id=5,
        )  # fmt: skip
    insert_row(engine, "pre.opportunity", id=DEAL, lead_id=LEAD, branch_id=1)
    # Asha and Binod each visit the lead; a third visit was planned for the deal the lead became.
    for row, lead, deal, employee in (
        (ACTIVITY_ASHA, LEAD, None, ASHA),
        (ACTIVITY_BINOD, LEAD, None, BINOD),
        (ACTIVITY_DEAL, None, DEAL, ASHA),
        (ACTIVITY_OTHER, OTHER_LEAD, None, ASHA),
    ):
        insert_row(
            engine, "pre.sales_activity", id=row, employee_id=employee, lead_id=lead, opportunity_id=deal,
            activity_type="Visit",
        )  # fmt: skip
        _activity(engine, row + 100, row, employee)
    _trip(engine, DONE, ACTIVITY_ASHA + 100, ASHA, 9)
    _trip(engine, RUNNING, ACTIVITY_BINOD + 100, BINOD, 10, status="In progress", gps_distance_km=None)
    _trip(engine, ON_DEAL, ACTIVITY_DEAL + 100, ASHA, 11)
    _trip(engine, OTHER_LEAD_TRIP, ACTIVITY_OTHER + 100, ASHA, 12)
    # A service trip whose visit has the same id as the lead's first activity must not be counted.
    _activity(engine, 200, ACTIVITY_ASHA, ASHA, module="SVC")
    _trip(engine, SERVICE_TRIP, 200, ASHA, 13)
    _trip(engine, REMOVED, ACTIVITY_ASHA + 100, ASHA, 14, is_active=False)
    return engine


@pytest.fixture
def api_client(settings: Settings, db: Engine) -> Iterator[tuple[TestClient, Any]]:
    app = create_app(settings, engine=db)
    api = app.state.api_v1

    def session() -> Iterator[Session]:
        with Session(db, expire_on_commit=False) as s:
            set_audit_context(s, user_id=5, source="Web", ip_address="127.0.0.1")
            yield s

    api.dependency_overrides[get_db] = session
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client, api


def sign_in(api: Any, employee: int, permissions: frozenset[str]) -> None:
    user = make_user(
        id=5, employee_id=employee, permissions=permissions, roles=frozenset(), branch_ids=None, principal_ids=None
    )
    api.dependency_overrides[get_current_user] = lambda: user


def trip_ids(client: TestClient, lead: int) -> list[int]:
    response = client.get(f"/api/v1/pre/leads/{lead}/trips")
    assert response.status_code == 200, response.text
    return [t["id"] for t in response.json()]


def test_a_reviewer_sees_every_salespersons_trips_for_the_lead_and_its_deals(
    api_client: tuple[TestClient, Any],
) -> None:
    client, api = api_client
    sign_in(api, BINOD, REVIEW)
    # Oldest first; the other lead's trip, the service trip and the removed trip are not the lead's.
    assert trip_ids(client, LEAD) == [DONE, RUNNING, ON_DEAL]
    assert trip_ids(client, OTHER_LEAD) == [OTHER_LEAD_TRIP]


def test_a_salesperson_sees_only_their_own_trips(api_client: tuple[TestClient, Any]) -> None:
    client, api = api_client
    sign_in(api, ASHA, SALESPERSON)
    assert trip_ids(client, LEAD) == [DONE, ON_DEAL]


def test_each_trip_says_who_travelled_and_for_which_activity(api_client: tuple[TestClient, Any]) -> None:
    client, api = api_client
    sign_in(api, BINOD, REVIEW)
    trips = {t["id"]: t for t in client.get(f"/api/v1/pre/leads/{LEAD}/trips").json()}
    assert trips[RUNNING]["engineerName"] == "Binod Das"
    assert trips[RUNNING]["status"] == "In progress"
    assert trips[RUNNING]["activityId"] == ACTIVITY_BINOD
    assert trips[RUNNING]["activityType"] == "Visit"
    assert trips[ON_DEAL]["opportunityId"] == DEAL
    assert trips[DONE]["effectiveDistanceKm"] == 12.5


def test_a_lead_the_user_may_not_see_has_no_trips_to_show(api_client: tuple[TestClient, Any]) -> None:
    client, api = api_client
    # Neither assigned to nor created by Binod, and no team view of leads.
    user = make_user(
        id=99, employee_id=BINOD, permissions=SALESPERSON, roles=frozenset(), branch_ids=None, principal_ids=None
    )
    api.dependency_overrides[get_current_user] = lambda: user
    assert client.get(f"/api/v1/pre/leads/{LEAD}/trips").status_code == 404


def test_the_lead_list_names_the_salesperson_on_a_trip(api_client: tuple[TestClient, Any]) -> None:
    client, api = api_client
    sign_in(api, ASHA, REVIEW)
    response = client.get("/api/v1/pre/leads")
    assert response.status_code == 200, response.text
    by_no = {row["leadNo"]: row for row in response.json()["items"]}
    assert by_no["BBSR/LD/00001"]["ongoingTripBy"] == "Binod Das"
    assert by_no["BBSR/LD/00002"]["ongoingTripBy"] is None


def test_a_deal_lists_only_the_trips_of_its_own_activities(api_client: tuple[TestClient, Any]) -> None:
    client, api = api_client
    sign_in(api, BINOD, frozenset({"pre.opportunity.view.team", "trk.trip.view.team"}))
    response = client.get(f"/api/v1/pre/opportunities/{DEAL}/trips")
    assert response.status_code == 200, response.text
    # The lead's own visits stay on the lead; the deal shows just the one planned for it.
    assert [t["id"] for t in response.json()] == [ON_DEAL]
    assert response.json()[0]["opportunityId"] == DEAL


def test_the_lead_list_summarises_the_trips_the_user_may_see(api_client: tuple[TestClient, Any]) -> None:
    client, api = api_client
    # DONE (12.5 km) and ON_DEAL (12.5 km) are Asha's; RUNNING is Binod's with no distance yet.
    sign_in(api, BINOD, REVIEW)
    rows = {r["leadNo"]: r for r in client.get("/api/v1/pre/leads").json()["items"]}
    first = rows["BBSR/LD/00001"]
    assert (first["tripCount"], first["tripKm"]) == (3, 25.0)
    assert first["lastTripAt"].startswith("2026-12-08T11:00")
    assert (rows["BBSR/LD/00002"]["tripCount"], rows["BBSR/LD/00002"]["tripKm"]) == (1, 12.5)
    # A salesperson's figures match their own trip history.
    sign_in(api, ASHA, frozenset({"pre.lead.view", "trk.trip.manage"}))
    own = {r["leadNo"]: r for r in client.get("/api/v1/pre/leads").json()["items"]}["BBSR/LD/00001"]
    assert (own["tripCount"], own["tripKm"]) == (2, 25.0)


def test_the_lead_detail_carries_the_trip_summary(api_client: tuple[TestClient, Any]) -> None:
    client, api = api_client
    sign_in(api, BINOD, REVIEW)
    detail = client.get(f"/api/v1/pre/leads/{LEAD}")
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert (body["tripCount"], body["tripKm"]) == (3, 25.0)
    assert body["lastTripBy"] == "Asha Rao"
    assert body["ongoingTripBy"] == "Binod Das"


def test_a_lead_with_no_trips_has_a_zero_summary(api_client: tuple[TestClient, Any], db: Engine) -> None:
    client, api = api_client
    sign_in(api, BINOD, REVIEW)
    insert_row(  # a third lead nobody travelled to
        db,
        "pre.lead", id=3, lead_no="BBSR/LD/00003", branch_id=1, lead_source_id=1, prospect_name="Mira",
        phone="9000000003", status="New", assigned_to_employee_id=ASHA, created_by_user_id=5,
    )  # fmt: skip
    body = client.get("/api/v1/pre/leads/3").json()
    assert (body["tripCount"], body["tripKm"], body["lastTripAt"], body["ongoingTripBy"]) == (0, 0.0, None, None)


def _capture(client: TestClient, activity: int | None) -> Any:
    body: dict[str, Any] = {"leadSourceId": 1, "prospectName": "Nita", "phone": "9111111111", "branchId": 1}
    if activity is not None:
        body["sourceActivityId"] = activity
    return client.post("/api/v1/pre/leads", json=body)


def test_a_lead_captured_from_a_visit_takes_over_the_visit_and_its_trips(
    api_client: tuple[TestClient, Any], db: Engine
) -> None:
    client, api = api_client
    # Asha made a visit that is not on any lead yet, travelled for it, and then captured the lead.
    insert_row(db, "pre.sales_activity", id=40, employee_id=ASHA, activity_type="Visit")
    _activity(db, 140, 40, ASHA)
    _trip(db, 41, 140, ASHA, 15)
    sign_in(api, ASHA, frozenset({"pre.lead.view", "pre.lead.manage", "trk.trip.manage"}))
    response = _capture(client, 40)
    assert response.status_code == 201, response.text
    created = response.json()
    assert (created["tripCount"], created["tripKm"]) == (1, 12.5)
    assert trip_ids(client, created["id"]) == [41]


def test_a_visit_that_is_not_yours_or_already_on_a_lead_cannot_be_taken(
    api_client: tuple[TestClient, Any],
) -> None:
    client, api = api_client
    sign_in(api, ASHA, frozenset({"pre.lead.view", "pre.lead.manage", "trk.trip.manage"}))
    assert _capture(client, ACTIVITY_BINOD).status_code == 400  # Binod's visit
    assert _capture(client, ACTIVITY_ASHA).status_code == 400  # already on a lead
    assert _capture(client, 99999).status_code == 400  # no such visit
