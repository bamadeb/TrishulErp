"""Maintenance schedule (client points 68 + 69): a model's periodic services, hour-meter readings, each machine's
step statuses, marking steps done / skipped, the due list, and readings taken from submitted service reports."""

import datetime as dt
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from trishul_api.config import Settings
from trishul_api.db.models import MachineMeterReading, MachineUnit, ServiceCall
from trishul_api.modules.service.machines.maintenance import _Mark, _Step, record_report_reading, step_statuses

from .sqlite_db import insert_row, sqlite_engine
from .test_customer_sites import ACTOR_ID, if_match, make_client
from .test_service_call_create import BRANCH, COMPANY, CUSTOMER_ID, MACHINE_ID, PRINCIPAL

TABLES = [
    "core.company",
    "core.branch",
    "core.principal",
    "core.customer",
    "core.customer_site",
    "core.machine_model",
    "core.machine_unit",
    "core.app_user",
    "core.employee",
    "core.lookup_type",
    "core.lookup_value",
    "svc.service_call",
    "svc.service_schedule_template",
    "svc.planned_service",
    "core.machine_meter_reading",
]
URL = "/api/v1/svc"
TODAY = dt.date.today()
OTHER_MACHINE, NO_SCHEDULE_MACHINE, MODEL, OTHER_MODEL = 2, 3, 1, 2

MANAGER = {"core.machine.view", "core.machine.manage", "svc.config.manage"}
VIEWER = {"core.machine.view"}


@pytest.fixture
def db() -> Engine:
    engine = sqlite_engine(TABLES)
    insert_row(engine, "core.company", id=COMPANY, code="TRISHUL", legal_name="Trishul", trade_name="Trishul")
    insert_row(engine, "core.branch", id=BRANCH, company_id=COMPANY, code="BBSR", name="Bhubaneswar")
    insert_row(engine, "core.principal", id=PRINCIPAL, code="TATA_HITACHI", name="Tata Hitachi")
    insert_row(
        engine,
        "core.customer",
        id=CUSTOMER_ID,
        company_id=COMPANY,
        code="C100",
        name="Blue Earth Movers",
        customer_type="Company",
        primary_phone="9000000000",
    )
    for model_id, code in ((MODEL, "EX200"), (OTHER_MODEL, "EX70")):
        insert_row(engine, "core.machine_model", id=model_id, model_code=code, model_name=code, principal_id=PRINCIPAL)
    for machine_id, model_id, serial in (
        (MACHINE_ID, MODEL, "SN-1"),
        (OTHER_MACHINE, MODEL, "SN-2"),
        (NO_SCHEDULE_MACHINE, OTHER_MODEL, "SN-3"),
    ):
        insert_row(
            engine,
            "core.machine_unit",
            id=machine_id,
            serial_number=serial,
            model_id=model_id,
            principal_id=PRINCIPAL,
            customer_id=CUSTOMER_ID,
            sold_by_branch_id=BRANCH,
            commissioning_date=TODAY - dt.timedelta(days=100),
            status="Sold",
        )
    insert_row(engine, "core.app_user", id=ACTOR_ID, username="desk@trishul.co", cognito_sub="sub-desk")
    return engine


@pytest.fixture
def manager(settings: Settings, db: Engine) -> Iterator[TestClient]:
    with make_client(settings, db, MANAGER) as client:
        yield client


@pytest.fixture
def viewer(settings: Settings, db: Engine) -> Iterator[TestClient]:
    with make_client(settings, db, VIEWER) as client:
        yield client


def add_step(client: TestClient, model_id: int = MODEL, **body: Any) -> list[dict[str, Any]]:
    response = client.post(f"{URL}/machine-models/{model_id}/service-schedule", json=body)
    assert response.status_code == 200, response.text
    steps: list[dict[str, Any]] = response.json()
    return steps


def standard_schedule(client: TestClient) -> dict[str, int]:
    """50 h first service (free, or 30 days), 250 h (free, or 120 days), 500 h. Returns step ids by name."""
    add_step(client, serviceName="500 Hr service", dueAtHmr=500, toleranceHmr=25)
    add_step(client, serviceName="50 Hr first service", dueAtHmr=50, dueAfterDays=30, toleranceHmr=10, isFree=True)
    steps = add_step(client, serviceName="250 Hr service", dueAtHmr=250, dueAfterDays=120, isFree=True)
    return {s["serviceName"]: s["id"] for s in steps}


def maintenance(client: TestClient, machine_id: int = MACHINE_ID) -> dict[str, Any]:
    response = client.get(f"{URL}/machines/{machine_id}/maintenance")
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def read_meter(client: TestClient, hours: str, machine_id: int = MACHINE_ID, **body: Any) -> Any:
    return client.post(f"{URL}/machines/{machine_id}/meter-readings", json={"readingHmr": hours} | body)


def add_call(db: Engine, call_id: int, machine_id: int = MACHINE_ID, status: str = "Closed") -> None:
    insert_row(
        db,
        "svc.service_call",
        id=call_id,
        company_id=COMPANY,
        branch_id=BRANCH,
        principal_id=PRINCIPAL,
        call_no=f"SC-{call_id:04d}",
        customer_id=CUSTOMER_ID,
        machine_unit_id=machine_id,
        priority="Normal",
        current_status=status,
        received_at=dt.datetime(2026, 1, 1),
        received_by_user_id=ACTOR_ID,
        complaint_description="Service",
        caller_phone="9876543210",
    )


def statuses(body: dict[str, Any]) -> list[tuple[str, str]]:
    return [(s["serviceName"], s["status"]) for s in body["steps"]]


# ---------------------------------------------------------------- the rules (no database)


def step(step_id: int, hmr: int | None, days: int | None = None, tolerance: int | None = None) -> _Step:
    return _Step(step_id, f"S{step_id}", hmr, days, tolerance, False)


def test_status_by_hours_with_tolerance() -> None:
    steps = [step(1, 250, tolerance=20)]
    start = TODAY - dt.timedelta(days=10)

    def status(hmr: str | None) -> str:
        return step_statuses(steps, {}, Decimal(hmr) if hmr else None, start, TODAY)[0].status

    assert status(None) == "Upcoming"
    assert status("150") == "Upcoming"
    assert status("200") == "Due"  # within DUE_SOON_HOURS (50) of 250
    assert status("270") == "Due"  # inside the 20 h tolerance
    assert status("270.1") == "Overdue"


def test_whichever_comes_first_hours_or_days() -> None:
    steps = [step(1, 250, days=120)]
    start = TODAY - dt.timedelta(days=125)
    first = step_statuses(steps, {}, Decimal("40"), start, TODAY)[0]
    assert first.status == "Overdue" and first.due_date == start + dt.timedelta(days=120)
    assert first.reason == f"Due at 250 h, now 40 h; due on {first.due_date:%d %b %Y}."
    # Hours past due while the date is far off: still overdue.
    late = step_statuses(steps, {}, Decimal("300"), TODAY - dt.timedelta(days=5), TODAY)[0]
    assert late.status == "Overdue"
    # Ten days before the date: due (DUE_SOON_DAYS = 15), and the alert's own window can narrow it.
    soon = step_statuses(steps, {}, None, TODAY - dt.timedelta(days=110), TODAY)
    assert soon[0].status == "Due"
    assert step_statuses(steps, {}, None, TODAY - dt.timedelta(days=110), TODAY, due_soon_days=5)[0].status == (
        "Upcoming"
    )
    # No reading and no start date: nothing to go by.
    blank = step_statuses(steps, {}, None, None, TODAY)[0]
    assert blank.status == "Upcoming" and "no commissioning or sale date" in blank.reason


def test_earlier_open_steps_are_missed_once_a_later_one_is_done() -> None:
    steps = [step(1, 50), step(2, 250), step(3, 500)]
    marks = {2: _Mark("Done", TODAY, None, None)}
    out = step_statuses(steps, marks, Decimal("460"), None, TODAY)
    assert [s.status for s in out] == ["Missed", "Done", "Due"]
    # A skipped step does not make earlier ones missed.
    out = step_statuses(steps, {2: _Mark("Skipped", TODAY, None, None)}, Decimal("460"), None, TODAY)
    assert [s.status for s in out] == ["Overdue", "Skipped", "Due"]


def test_only_the_latest_overdue_step_is_due_the_earlier_ones_are_missed() -> None:
    # Commissioned 200 days ago, nothing marked, no readings: the 30- and 90-day services have both passed.
    steps = [step(1, 50, days=30), step(2, 250, days=90), step(3, 500, days=180), step(4, 1000, days=365)]
    out = step_statuses(steps, {}, None, TODAY - dt.timedelta(days=200), TODAY)
    assert [s.status for s in out] == ["Missed", "Missed", "Overdue", "Upcoming"]
    assert out[0].reason == "A later service is already due (S3)."
    # The hour meter says the same: 600 h is past 50, 250 and 500 h.
    out = step_statuses(steps, {}, Decimal("600"), TODAY - dt.timedelta(days=10), TODAY)
    assert [s.status for s in out] == ["Missed", "Missed", "Overdue", "Upcoming"]
    # A done step still makes the open steps before it missed; after it, only the latest overdue one is due.
    out = step_statuses(steps, {1: _Mark("Done", TODAY, None, None)}, None, TODAY - dt.timedelta(days=200), TODAY)
    assert [s.status for s in out] == ["Done", "Missed", "Overdue", "Upcoming"]


# ---------------------------------------------------------------- schedules per model


def test_schedule_is_kept_in_hour_order_and_can_be_changed_and_removed(manager: TestClient) -> None:
    ids = standard_schedule(manager)
    steps = manager.get(f"{URL}/machine-models/{MODEL}/service-schedule").json()
    assert [s["serviceName"] for s in steps] == ["50 Hr first service", "250 Hr service", "500 Hr service"]
    assert steps[0]["isFree"] is True and steps[0]["dueAfterDays"] == 30 and steps[0]["toleranceHmr"] == 10

    first = steps[0]
    response = manager.put(
        f"{URL}/service-schedule-steps/{first['id']}",
        json={"serviceName": "100 Hr first service", "dueAtHmr": 100, "isFree": True},
        headers=if_match(first),
    )
    assert response.status_code == 200, response.text
    assert response.json()[0] == response.json()[0] | {"serviceName": "100 Hr first service", "dueAfterDays": None}
    assert (
        manager.put(f"{URL}/service-schedule-steps/{first['id']}", json={"serviceName": "X", "dueAtHmr": 1}).status_code
        == 428
    )

    response = manager.post(f"{URL}/service-schedule-steps/{ids['500 Hr service']}/remove")
    assert response.status_code == 200
    assert [s["serviceName"] for s in response.json()] == ["100 Hr first service", "250 Hr service"]

    models = {m["modelCode"]: m["steps"] for m in manager.get(f"{URL}/service-schedules").json()}
    assert models == {"EX200": 2, "EX70": 0}


def test_a_step_needs_hours_or_days(manager: TestClient) -> None:
    response = manager.post(f"{URL}/machine-models/{MODEL}/service-schedule", json={"serviceName": "Check"})
    assert response.status_code == 422
    assert (
        manager.post(f"{URL}/machine-models/99/service-schedule", json={"serviceName": "X", "dueAtHmr": 5}).status_code
        == 404
    )


def test_machine_viewer_can_read_but_not_change_schedules(manager: TestClient, viewer: TestClient) -> None:
    standard_schedule(manager)
    assert viewer.get(f"{URL}/machine-models/{MODEL}/service-schedule").status_code == 200
    assert maintenance(viewer)["hasSchedule"] is True
    body = {"serviceName": "1000 Hr", "dueAtHmr": 1000}
    assert viewer.post(f"{URL}/machine-models/{MODEL}/service-schedule", json=body).status_code == 403
    assert read_meter(viewer, "10").status_code == 403


# ---------------------------------------------------------------- one machine


def test_machine_maintenance_follows_readings_and_marks(manager: TestClient, db: Engine) -> None:
    ids = standard_schedule(manager)
    body = maintenance(manager)
    assert body["startDate"] == (TODAY - dt.timedelta(days=100)).isoformat()
    assert body["startDateSource"] == "Commissioning" and body["currentHmr"] is None
    # 100 days in: the 30-day first service is overdue whatever the hours.
    assert statuses(body) == [
        ("50 Hr first service", "Overdue"),
        ("250 Hr service", "Upcoming"),
        ("500 Hr service", "Upcoming"),
    ]
    assert body["nextStep"]["stepId"] == ids["50 Hr first service"]

    response = read_meter(manager, "230.5")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["currentHmr"] == "230.5" and body["readings"][0]["source"] == "Customer"
    assert statuses(body)[1] == ("250 Hr service", "Due")

    add_call(db, 40, MACHINE_ID, "Closed")
    response = manager.post(
        f"{URL}/machines/{MACHINE_ID}/service-steps/{ids['250 Hr service']}/decision",
        json={"status": "Done", "serviceCallId": 40},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert statuses(body) == [
        ("50 Hr first service", "Missed"),
        ("250 Hr service", "Done"),
        ("500 Hr service", "Upcoming"),
    ]
    assert body["steps"][1]["callNo"] == "SC-0040" and body["steps"][1]["reason"] == "Marked done with call SC-0040"
    assert body["nextStep"]["stepId"] == ids["500 Hr service"]

    # Marking it again changes the same row; reopening puts it back.
    response = manager.post(
        f"{URL}/machines/{MACHINE_ID}/service-steps/{ids['250 Hr service']}/decision", json={"status": "Skipped"}
    )
    assert statuses(response.json())[:2] == [("50 Hr first service", "Overdue"), ("250 Hr service", "Skipped")]
    response = manager.post(f"{URL}/machines/{MACHINE_ID}/service-steps/{ids['250 Hr service']}/reopen")
    assert statuses(response.json())[1] == ("250 Hr service", "Due")


def test_decisions_are_checked(manager: TestClient, db: Engine) -> None:
    ids = standard_schedule(manager)
    other = add_step(manager, OTHER_MODEL, serviceName="EX70 100 Hr", dueAtHmr=100)[0]["id"]
    url = f"{URL}/machines/{MACHINE_ID}/service-steps"
    response = manager.post(f"{url}/{other}/decision", json={"status": "Done"})
    assert response.status_code == 400 and "stepId" in response.json()["errors"]
    add_call(db, 41, OTHER_MACHINE, "Closed")
    response = manager.post(f"{url}/{ids['250 Hr service']}/decision", json={"status": "Done", "serviceCallId": 41})
    assert response.status_code == 400 and "serviceCallId" in response.json()["errors"]
    assert manager.post(f"{url}/999/decision", json={"status": "Done"}).status_code == 404
    assert manager.get(f"{URL}/machines/999/maintenance").status_code == 404


def test_readings_cannot_go_back_or_be_in_the_future(manager: TestClient) -> None:
    assert read_meter(manager, "300").status_code == 200
    response = read_meter(manager, "250")
    assert response.status_code == 400 and "readingHmr" in response.json()["errors"]
    # An older reading, lower than the current one, is kept but does not replace it.
    earlier = (dt.datetime.now(dt.UTC) - dt.timedelta(days=30)).isoformat()
    response = read_meter(manager, "120", readingAt=earlier)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["currentHmr"] == "300.0" and [r["readingHmr"] for r in body["readings"]] == ["300.0", "120.0"]
    future = (dt.datetime.now(dt.UTC) + dt.timedelta(days=1)).isoformat()
    response = read_meter(manager, "400", readingAt=future)
    assert response.status_code == 400 and "readingAt" in response.json()["errors"]


# ---------------------------------------------------------------- due list


def test_due_list_has_each_machines_next_service_overdue_first(manager: TestClient, db: Engine) -> None:
    ids = standard_schedule(manager)
    # Machine 1: first service done, now 240 h -> 250 h service due. Machine 2: nothing done -> first overdue.
    manager.post(
        f"{URL}/machines/{MACHINE_ID}/service-steps/{ids['50 Hr first service']}/decision", json={"status": "Done"}
    )
    read_meter(manager, "240")
    response = manager.get(f"{URL}/maintenance-due")
    assert response.status_code == 200, response.text
    rows = [(r["serialNumber"], r["serviceName"], r["status"]) for r in response.json()]
    assert rows == [("SN-2", "50 Hr first service", "Overdue"), ("SN-1", "250 Hr service", "Due")]
    first = response.json()[1]
    assert first["customerName"] == "Blue Earth Movers" and first["currentHmr"] == "240.0"
    # Machine 3's model has no schedule, so it never shows.
    assert "SN-3" not in {r["serialNumber"] for r in response.json()}

    # Machine 2 past its whole schedule (500 h): finished, nothing next to plan, so it leaves the list.
    with Session(db) as session:
        session.get(MachineUnit, OTHER_MACHINE).current_hmr = Decimal("900")  # type: ignore[union-attr]
        session.commit()
    rows = [(r["serialNumber"], r["serviceName"], r["status"]) for r in manager.get(f"{URL}/maintenance-due").json()]
    assert rows == [("SN-1", "250 Hr service", "Due")]

    # Another brand selected: nothing.
    insert_row(db, "core.principal", id=PRINCIPAL + 1, code="BYD", name="BYD")
    assert manager.get(f"{URL}/maintenance-due", headers={"X-Principal-Id": str(PRINCIPAL + 1)}).json() == []


# ---------------------------------------------------------------- readings from service reports


def test_service_report_reading_goes_on_the_machine_once(db: Engine) -> None:
    add_call(db, 42, MACHINE_ID, "Report submitted")
    at = dt.datetime(2026, 12, 1, 10, 0)
    with Session(db) as s:
        call = s.get(ServiceCall, 42)
        assert call is not None
        record_report_reading(s, call, Decimal("812.5"), ACTOR_ID, at)
        s.commit()
        record_report_reading(s, call, Decimal("812.5"), ACTOR_ID, at)  # a second report, same reading
        record_report_reading(s, call, None, ACTOR_ID, at)
        s.commit()
        readings = s.scalars(select(MachineMeterReading)).all()
        assert [(r.reading_hmr, r.source, r.service_call_id) for r in readings] == [
            (Decimal("812.5"), "Service report", 42)
        ]
        machine = s.get(MachineUnit, MACHINE_ID)
        assert machine is not None and machine.current_hmr == Decimal("812.5") and machine.hmr_updated_at == at
