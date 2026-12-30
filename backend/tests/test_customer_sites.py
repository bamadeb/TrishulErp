"""Customer sites for service: the site list on a customer, a machine's site and its move history, the site on a
call, and an engineer setting the call's site and saving its GPS location from the phone."""

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select, update
from sqlalchemy.orm import Session

from trishul_api.auth import get_current_user, get_db
from trishul_api.config import Settings
from trishul_api.db import set_audit_context
from trishul_api.db.models import Base, CustomerSite, MachineSiteHistory, MachineUnit, ServiceCall
from trishul_api.main import create_app

from .conftest import make_user
from .sqlite_db import insert_row, sqlite_engine
from .test_service_call_create import (
    BRANCH,
    CALL_SOURCE_ID,
    CALL_TYPE_BREAKDOWN,
    COMPANY,
    CUSTOMER_ID,
    ENGINEER_ID,
    MACHINE_ID,
    PRINCIPAL,
)
from .test_service_call_create import TABLES as CALL_TABLES

TABLES = [*CALL_TABLES, "core.state", "core.machine_ownership", "core.machine_site_history"]
OTHER_CUSTOMER = 101
ACTOR_ID = 1
CALLS = "/api/v1/svc/service-calls"
MACHINES = "/api/v1/svc/machines"

OFFICE = {"core.customer.view", "core.customer.manage", "core.machine.view", "core.machine.manage"}
CALL_DESK = {"svc.call.create", "svc.call.view", "svc.call.assign"}
ENGINEER = {"svc.call.view.assigned", "svc.call.site.update"}


@pytest.fixture
def db() -> Engine:
    engine = sqlite_engine(TABLES)
    insert_row(engine, "core.company", id=COMPANY, code="TRISHUL", legal_name="Trishul", trade_name="Trishul")
    insert_row(engine, "core.branch", id=BRANCH, company_id=COMPANY, code="BBSR", name="Bhubaneswar")
    insert_row(engine, "core.principal", id=PRINCIPAL, code="TATA_HITACHI", name="Tata Hitachi")
    for cid, code, name in ((CUSTOMER_ID, "C100", "Blue Earth Movers"), (OTHER_CUSTOMER, "C101", "Real Customer")):
        insert_row(
            engine,
            "core.customer",
            id=cid,
            company_id=COMPANY,
            code=code,
            name=name,
            customer_type="Company",
            primary_phone="9000000000",
        )
    insert_row(
        engine,
        "core.machine_model",
        id=1,
        model_code="EX200",
        model_name="EX200",
        product_line="Excavator",
        principal_id=PRINCIPAL,
    )
    insert_row(
        engine,
        "core.machine_unit",
        id=MACHINE_ID,
        serial_number="SN-1",
        model_id=1,
        principal_id=PRINCIPAL,
        customer_id=CUSTOMER_ID,
        status="Sold",
    )
    insert_row(engine, "hr.designation", id=1, code="SERVICE_ENG", name="Service Engineer", can_take_service_calls=True)
    insert_row(
        engine,
        "core.employee",
        id=ENGINEER_ID,
        company_id=COMPANY,
        branch_id=BRANCH,
        employee_code="E300",
        first_name="Satyajit",
        last_name="Tung",
        designation_id=1,
        employee_type="Permanent",
        status="Active",
    )
    insert_row(engine, "core.lookup_type", id=1, code="CALL_SOURCE", name="Call Source", module="Service")
    insert_row(engine, "core.lookup_value", id=CALL_SOURCE_ID, lookup_type_id=1, code="PHONE", label="Phone")
    insert_row(engine, "core.lookup_type", id=2, code="CALL_TYPE", name="Call Type", module="Service")
    insert_row(
        engine, "core.lookup_value", id=CALL_TYPE_BREAKDOWN, lookup_type_id=2, code="BREAKDOWN", label="Breakdown"
    )
    insert_row(
        engine,
        "core.number_series",
        id=1,
        company_id=COMPANY,
        document_type="SERVICE_CALL",
        prefix="SC-",
        next_number=1,
        padding=4,
    )
    insert_row(engine, "core.app_user", id=ACTOR_ID, username="desk@trishul.co", cognito_sub="sub-desk")
    insert_row(engine, "core.state", id=21, name="Odisha", gst_state_code="21")
    # Sales' billing branch of the customer, from before sites had a type: an Office.
    insert_row(
        engine,
        "core.customer_site",
        id=1,
        customer_id=CUSTOMER_ID,
        site_name="Head office",
        address="Bhubaneswar",
        is_default=True,
    )
    assert "core.machine_site_history" in Base.metadata.tables
    return engine


def make_client(settings: Settings, db: Engine, permissions: set[str], employee_id: int | None = 7) -> TestClient:
    app = create_app(settings, engine=db)
    api = app.state.api_v1
    actor = make_user(
        id=ACTOR_ID,
        employee_id=employee_id,
        permissions=frozenset(permissions),
        default_branch_id=BRANCH,
        branch_ids=None,
        principal_ids=None,
    )
    api.dependency_overrides[get_current_user] = lambda: actor

    def session() -> Iterator[Session]:
        with Session(db, expire_on_commit=False) as s:
            set_audit_context(s, user_id=ACTOR_ID, source="Web", ip_address="127.0.0.1")
            yield s

    api.dependency_overrides[get_db] = session
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def office(settings: Settings, db: Engine) -> Iterator[TestClient]:
    with make_client(settings, db, OFFICE | CALL_DESK) as client:
        yield client


def add_site(client: TestClient, customer_id: int = CUSTOMER_ID, **changes: Any) -> dict[str, Any]:
    body = {"siteName": "Talcher mine", "address": "Talcher, Angul", "stateId": 21} | changes
    response = client.post(f"/api/v1/core/customers/{customer_id}/sites", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def if_match(item: dict[str, Any]) -> dict[str, str]:
    return {"If-Match": f'"{item["rowVersion"]}"'}


def log_call(client: TestClient, **changes: Any) -> dict[str, Any]:
    body = {
        "customerId": CUSTOMER_ID,
        "principalId": PRINCIPAL,
        "machineUnitId": MACHINE_ID,
        "callTypeLookupId": CALL_TYPE_BREAKDOWN,
        "callSourceLookupId": CALL_SOURCE_ID,
        "complaintDescription": "Hydraulic leak",
        "callerPhone": "9876543210",
    } | changes
    response = client.post(CALLS, json=body)
    assert response.status_code == 201, response.text
    return response.json()


def history(db: Engine, machine_id: int = MACHINE_ID) -> list[tuple[int | None, bool, str]]:
    """(site, still current, source) of each stay of the machine, oldest first."""
    with Session(db) as s:
        rows = s.scalars(
            select(MachineSiteHistory)
            .where(MachineSiteHistory.machine_unit_id == machine_id)
            .order_by(MachineSiteHistory.id)
        )
        return [(r.customer_site_id, r.to_at is None, r.source) for r in rows]


def machine_site(db: Engine, machine_id: int = MACHINE_ID) -> int | None:
    with Session(db) as s:
        return s.scalar(select(MachineUnit.customer_site_id).where(MachineUnit.id == machine_id))


# ------------------------------------------------------------------ the customer's sites


def test_sites_list_operating_sites_first_and_sales_branches_as_offices(office: TestClient) -> None:
    add_site(office, latitude=20.95, longitude=85.21)
    add_site(office, siteName="Angul ring road", siteType="Project", address="Angul")
    sites = office.get(f"/api/v1/core/customers/{CUSTOMER_ID}/sites").json()
    assert [(s["siteName"], s["siteType"]) for s in sites] == [
        ("Talcher mine", "Site"),
        ("Angul ring road", "Project"),
        ("Head office", "Office"),
    ]
    mine = sites[0]
    assert (mine["latitude"], mine["longitude"], mine["stateName"]) == (20.95, 85.21, "Odisha")
    assert mine["locationSetAt"] is not None and mine["locationSetByName"] == "desk@trishul.co"
    assert sites[1]["latitude"] is None and sites[1]["locationSetAt"] is None


def test_site_names_are_unique_per_customer_and_coordinates_come_in_pairs(office: TestClient) -> None:
    add_site(office)
    same = office.post(f"/api/v1/core/customers/{CUSTOMER_ID}/sites", json={"siteName": "Talcher mine", "address": "x"})
    assert same.status_code == 400 and "siteName" in same.json()["errors"]
    add_site(office, customer_id=OTHER_CUSTOMER)  # another customer may use the name
    half = office.post(
        f"/api/v1/core/customers/{CUSTOMER_ID}/sites", json={"siteName": "Pit 2", "address": "x", "latitude": 20.1}
    )
    assert half.status_code == 400 and "latitude" in half.json()["errors"]


def test_a_site_with_machines_cannot_be_deactivated(office: TestClient, db: Engine) -> None:
    site = add_site(office)
    machine = office.get(f"{MACHINES}/{MACHINE_ID}").json()
    office.patch(f"{MACHINES}/{MACHINE_ID}", json={"customerSiteId": site["id"]}, headers=if_match(machine))
    blocked = office.patch(
        f"/api/v1/core/customer-sites/{site['id']}", json={"isActive": False}, headers=if_match(site)
    )
    assert blocked.status_code == 400 and "isActive" in blocked.json()["errors"]


def test_seeing_sites_needs_a_customer_machine_or_call_permission(settings: Settings, db: Engine) -> None:
    # Not entered with `with`: closing a client's app would drop the shared in-memory database.
    nobody = make_client(settings, db, {"hr.leave.view"})
    assert nobody.get(f"/api/v1/core/customers/{CUSTOMER_ID}/sites").status_code == 403
    desk = make_client(settings, db, {"svc.call.create"})
    assert desk.get(f"/api/v1/core/customers/{CUSTOMER_ID}/sites").status_code == 200


# ------------------------------------------------------------------ where a machine works


def test_moving_a_machine_keeps_its_history(office: TestClient, db: Engine) -> None:
    mine, pit = add_site(office), add_site(office, siteName="Pit 2", address="Talcher")
    machine = office.get(f"{MACHINES}/{MACHINE_ID}").json()
    moved = office.patch(f"{MACHINES}/{MACHINE_ID}", json={"customerSiteId": mine["id"]}, headers=if_match(machine))
    assert moved.status_code == 200, moved.text
    assert (moved.json()["customerSiteId"], moved.json()["siteName"]) == (mine["id"], "Talcher mine")
    again = office.patch(
        f"{MACHINES}/{MACHINE_ID}",
        json={"customerSiteId": pit["id"], "siteMoveReason": "Shifted to the new pit"},
        headers=if_match(moved.json()),
    )
    assert again.status_code == 200, again.text
    assert history(db) == [(mine["id"], False, "Office"), (pit["id"], True, "Office")]
    shown = office.get(f"{MACHINES}/{MACHINE_ID}/site-history").json()
    assert [(h["siteName"], h["toAt"] is None, h["reason"]) for h in shown] == [
        ("Pit 2", True, "Shifted to the new pit"),
        ("Talcher mine", False, None),
    ]


def test_a_machine_can_only_be_at_its_owners_site_and_a_new_owner_takes_it_off(office: TestClient, db: Engine) -> None:
    theirs = add_site(office, customer_id=OTHER_CUSTOMER)
    machine = office.get(f"{MACHINES}/{MACHINE_ID}").json()
    wrong = office.patch(f"{MACHINES}/{MACHINE_ID}", json={"customerSiteId": theirs["id"]}, headers=if_match(machine))
    assert wrong.status_code == 400 and "customerSiteId" in wrong.json()["errors"]

    mine = add_site(office)
    placed = office.patch(f"{MACHINES}/{MACHINE_ID}", json={"customerSiteId": mine["id"]}, headers=if_match(machine))
    sold = office.patch(
        f"{MACHINES}/{MACHINE_ID}", json={"customerId": OTHER_CUSTOMER}, headers=if_match(placed.json())
    )
    assert sold.status_code == 200, sold.text
    assert sold.json()["customerSiteId"] is None
    assert history(db) == [(mine["id"], False, "Office"), (None, True, "Office")]


def test_a_new_machine_can_be_added_at_a_site(office: TestClient, db: Engine) -> None:
    mine = add_site(office)
    created = office.post(
        MACHINES, json={"serialNumber": "SN-9", "modelId": 1, "customerId": CUSTOMER_ID, "customerSiteId": mine["id"]}
    )
    assert created.status_code == 201, created.text
    assert created.json()["siteName"] == "Talcher mine"
    assert history(db, created.json()["id"]) == [(mine["id"], True, "Office")]


# ------------------------------------------------------------------ the site on a call


def test_a_call_takes_the_site_of_its_machine(office: TestClient, db: Engine) -> None:
    mine = add_site(office, latitude=20.95, longitude=85.21)
    with Session(db) as s:
        s.execute(update(MachineUnit).where(MachineUnit.id == MACHINE_ID).values(customer_site_id=mine["id"]))
        s.commit()
    call = log_call(office)
    detail = office.get(f"{CALLS}/{call['id']}").json()
    assert (detail["customerSiteId"], detail["siteName"], detail["siteType"]) == (mine["id"], "Talcher mine", "Site")
    assert (detail["siteLatitude"], detail["siteLongitude"]) == (20.95, 85.21)


def test_logging_a_call_at_a_site_places_a_machine_that_had_none(office: TestClient, db: Engine) -> None:
    mine = add_site(office)
    call = log_call(office, customerSiteId=mine["id"])
    assert machine_site(db) == mine["id"]
    assert history(db) == [(mine["id"], True, "Office")]
    other = add_site(office, customer_id=OTHER_CUSTOMER, siteName="Elsewhere")
    with pytest.raises(AssertionError):
        log_call(office, customerSiteId=other["id"])  # not this customer's site
    assert call["id"]


def test_triage_changes_the_site_and_a_new_customer_drops_the_old_one(office: TestClient, db: Engine) -> None:
    mine = add_site(office)
    call = log_call(office, machineUnitId=None)
    changed = office.patch(f"{CALLS}/{call['id']}", json={"customerSiteId": mine["id"]}, headers=if_match(call))
    assert changed.status_code == 200, changed.text
    relinked = office.patch(
        f"{CALLS}/{call['id']}", json={"customerId": OTHER_CUSTOMER}, headers=if_match(changed.json())
    )
    assert relinked.status_code == 200, relinked.text
    with Session(db) as s:
        assert s.get(ServiceCall, call["id"]).customer_site_id is None  # type: ignore[union-attr]


# ------------------------------------------------------------------ the engineer at the site


def engineer_on(settings: Settings, db: Engine, office: TestClient) -> tuple[TestClient, dict[str, Any]]:
    call = log_call(office)
    assigned = office.patch(f"{CALLS}/{call['id']}", json={"engineerId": ENGINEER_ID}, headers=if_match(call))
    assert assigned.status_code == 200, assigned.text
    return make_client(settings, db, ENGINEER, employee_id=ENGINEER_ID), call


def test_engineer_adds_the_site_saves_its_location_and_the_machine_moves_there(
    settings: Settings, db: Engine, office: TestClient
) -> None:
    engineer, call = engineer_on(settings, db, office)
    assert [s["siteName"] for s in engineer.get(f"{CALLS}/{call['id']}/sites").json()] == ["Head office"]
    result = engineer.post(
        f"{CALLS}/{call['id']}/site",
        json={
            "newSite": {"siteName": "Pit 3", "address": "Lingaraj OCP"},
            "location": {"latitude": 20.9412345, "longitude": 85.1987654, "accuracyM": 12.4},
        },
    )
    assert result.status_code == 200, result.text
    body = result.json()
    assert (body["siteName"], body["siteType"], body["locationSaved"], body["machineMoved"]) == (
        "Pit 3",
        "Site",
        True,
        True,
    )
    assert (body["siteLatitude"], body["siteLongitude"]) == (20.941235, 85.198765)
    assert history(db) == [(body["customerSiteId"], True, "Engineer")]
    with Session(db) as s:
        site = s.get(CustomerSite, body["customerSiteId"])
        assert float(site.location_accuracy_m) == 12.4  # type: ignore[union-attr, attr-defined, arg-type]
        assert s.get(ServiceCall, call["id"]).customer_site_id == body["customerSiteId"]  # type: ignore[union-attr]


def test_a_saved_location_is_kept_unless_replacing_and_a_poor_fix_is_refused(
    settings: Settings, db: Engine, office: TestClient
) -> None:
    mine = add_site(office, latitude=20.95, longitude=85.21)
    engineer, call = engineer_on(settings, db, office)
    url = f"{CALLS}/{call['id']}/site"
    here = {"latitude": 20.96, "longitude": 85.22, "accuracyM": 8}
    kept = engineer.post(url, json={"customerSiteId": mine["id"], "location": here}).json()
    assert (kept["locationSaved"], kept["locationKept"], kept["siteLatitude"]) == (False, True, 20.95)
    replaced = engineer.post(url, json={"customerSiteId": mine["id"], "location": here, "replaceLocation": True})
    assert replaced.json()["siteLatitude"] == 20.96
    poor = engineer.post(url, json={"customerSiteId": mine["id"], "location": here | {"accuracyM": 250}})
    assert poor.status_code == 400 and "accuracyM" in poor.json()["errors"]
    both = engineer.post(url, json={"customerSiteId": mine["id"], "newSite": {"siteName": "X", "address": "Y"}})
    assert both.status_code == 400


def test_an_engineer_not_on_the_call_cannot_set_its_site(settings: Settings, db: Engine, office: TestClient) -> None:
    mine = add_site(office)
    call = log_call(office)
    engineer = make_client(settings, db, ENGINEER, employee_id=ENGINEER_ID)
    response = engineer.post(f"{CALLS}/{call['id']}/site", json={"customerSiteId": mine["id"]})
    assert response.status_code == 404
    assert machine_site(db) is None
