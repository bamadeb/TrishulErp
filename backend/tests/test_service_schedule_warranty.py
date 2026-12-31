"""Warranty (phase 4): the fields on a machine, filling them from the model, and the services planned from them."""

import datetime as dt
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select, text, update
from sqlalchemy.orm import Session

from trishul_api.config import Settings
from trishul_api.db.models import MachineUnit, PlannedService, ServiceCall
from trishul_api.modules.service.contracts.service import plan_end_date
from trishul_api.modules.service.scheduling.generator import refresh_all

from . import test_service_schedule_api as schedule
from .sqlite_db import insert_row
from .test_customer_sites import TABLES as SITE_TABLES
from .test_customer_sites import if_match
from .test_service_schedule_api import (
    ADMIN_ID,
    ANGUL,
    COMPANY,
    ENGINEER,
    JEYPORE,
    MACHINE,
    MANAGE,
    OTHER_ENGINEER,
    OTHER_MACHINE,
    TODAY,
    URL,
    add_asc,
    change,
    day,
    db,  # noqa: F401 - fixture
    generate,
    items,
    make_client,
    ok,
)
from .test_service_schedule_calls import CALLS, body_of, draft_of
from .test_service_scheduling import migration  # noqa: F401 - fixture

MACHINES = "/api/v1/svc/machines"
ALL = MANAGE | {
    "core.machine.view", "core.machine.manage", "svc.config.manage", "svc.call.create", "svc.call.view",
    "svc.call.assign", "svc.call.cancel",
}  # fmt: skip
SOLD = TODAY - dt.timedelta(days=20)
FIRST, SECOND, HOURS_ONLY = 1, 2, 3


@pytest.fixture(autouse=True)
def tables(monkeypatch: pytest.MonkeyPatch) -> None:
    extra = [*SITE_TABLES, "core.machine_meter_reading", "pre.financer"]
    monkeypatch.setattr(schedule, "TABLES", [*dict.fromkeys([*schedule.TABLES, *extra])])


@pytest.fixture
def client(tables: None, settings: Settings, db: Engine) -> Iterator[TestClient]:  # noqa: F811
    """Machine 200 was sold 20 days ago. Its model: 12 months or 2,000 h; services after 60 and 200 days and 1,500 h."""
    with db.begin() as c:
        c.execute(
            text(
                "UPDATE core.machine_model SET product_line = 'Excavator', default_warranty_months = 12,"
                " default_warranty_hours = 2000"
            )
        )
        c.execute(update(MachineUnit).values(sale_date=None, commissioning_date=None, warranty_start_date=None,
                                             warranty_end_date=None,
                                             warranty_hours_limit=None, current_hmr=None))  # fmt: skip
        c.execute(update(MachineUnit).where(MachineUnit.id == MACHINE).values(sale_date=SOLD))
    for step, name, days, hours in (
        (FIRST, "250 Hr service", 60, 250), (SECOND, "1000 Hr service", 200, 1000), (HOURS_ONLY, "1500 Hr", None, 1500),
    ):  # fmt: skip
        insert_row(db, "svc.service_schedule_template", id=step, machine_model_id=1, service_name=name,
                   due_after_days=days, due_at_hmr=hours, tolerance_hmr=25)  # fmt: skip
    insert_row(db, "svc.machine_engineer", machine_unit_id=MACHINE, engineer_employee_id=ENGINEER)
    with make_client(settings, db, ALL) as test_client:
        yield test_client


def fill(client: TestClient, **body: Any) -> Any:
    return ok(client.post(f"{MACHINES}/warranties", json=body))


def machine(client: TestClient, machine_id: int = MACHINE) -> dict[str, Any]:
    result: dict[str, Any] = ok(client.get(f"{MACHINES}/{machine_id}"))
    return result


def edit(client: TestClient, machine_id: int = MACHINE, **body: Any) -> Any:
    return client.patch(f"{MACHINES}/{machine_id}", json=body, headers=if_match(machine(client, machine_id)))


def add_machine(db: Engine, machine_id: int, **values: Any) -> None:  # noqa: F811
    row = {"model_id": 1, "principal_id": 1, "customer_id": 100, "sold_by_branch_id": ANGUL, "status": "Sold"} | values
    insert_row(db, "core.machine_unit", id=machine_id, serial_number=f"M{machine_id}", **row)


# ------------------------------------------------------------------------------------- filling the dates


def test_the_preview_shows_who_gets_a_warranty_and_saves_nothing(client: TestClient, db: Engine) -> None:  # noqa: F811
    insert_row(db, "core.machine_model", id=2, model_code="OLD", model_name="Old", principal_id=1,
               default_warranty_months=None)  # fmt: skip
    add_machine(db, 210, sale_date=SOLD, warranty_end_date=day(5))  # entered by hand
    add_machine(db, 211, sale_date=day(-500))  # over by date
    add_machine(db, 212, sale_date=SOLD, current_hmr=2500)  # over by hours
    add_machine(db, 213, sale_date=SOLD, model_id=2)
    add_machine(db, 214, sale_date=SOLD, is_active=False)
    add_machine(db, 215, sale_date=SOLD, status="Scrapped")
    add_machine(db, 216, sale_date=SOLD, commissioning_date=day(-3))
    plan = ok(client.get(f"{MACHINES}/warranty-preview"))
    assert {k: plan[k] for k in ("machines", "alreadySet", "over", "noStart", "modelNotSet")} == {
        "machines": 2, "alreadySet": 1, "over": 2, "noStart": 1, "modelNotSet": 1}  # fmt: skip
    assert plan["models"] == [
        {"modelId": 1, "modelCode": "EX200", "months": 12, "hours": 2000, "machines": 2, "services": 3}
    ]
    assert [(m["machineId"], m["warrantyStartDate"]) for m in plan["shown"]] == [
        (MACHINE, str(SOLD)),
        (216, str(day(-3))),
    ]
    assert plan["shown"][0]["warrantyEndDate"] == str(plan_end_date(SOLD, 12))
    assert machine(client)["warrantyEndDate"] is None


def test_filling_keeps_what_was_entered_and_runs_once(client: TestClient, db: Engine) -> None:  # noqa: F811
    add_machine(db, 210, sale_date=SOLD, warranty_end_date=day(5))
    add_machine(db, 211, sale_date=SOLD, warranty_hours_limit=3000)
    assert fill(client)["machines"] == 2
    m = machine(client)
    assert (m["warrantyStartDate"], m["warrantyEndDate"], m["warrantyHoursLimit"], m["warrantyType"]) == (
        str(SOLD), str(plan_end_date(SOLD, 12)), 2000, "Standard")  # fmt: skip
    kept = machine(client, 210)
    assert (kept["warrantyStartDate"], kept["warrantyEndDate"], kept["warrantyType"]) == (None, str(day(5)), None)
    assert machine(client, 211)["warrantyHoursLimit"] == 3000
    assert fill(client)["machines"] == 0


def test_filling_one_model_and_who_may_do_it(client: TestClient, settings: Settings, db: Engine) -> None:  # noqa: F811
    assert ok(client.get(f"{MACHINES}/warranty-preview", params={"modelId": 99}))["machines"] == 0
    viewer = make_client(settings, db, ALL - {"core.machine.manage"})
    assert viewer.get(f"{MACHINES}/warranty-preview").status_code == 403
    assert viewer.post(f"{MACHINES}/warranties", json={}).status_code == 403
    other_brand = make_client(settings, db, ALL, principal_ids=frozenset({2}))
    assert ok(other_brand.get(f"{MACHINES}/warranty-preview"))["machines"] == 0


# ------------------------------------------------------------------------------------- the machine's fields


def test_warranty_fields_are_saved_and_checked(client: TestClient) -> None:
    saved = ok(edit(client, warrantyStartDate=str(SOLD), warrantyEndDate=str(day(700)), warrantyHoursLimit=4000,
                    warrantyType="Extended"))  # fmt: skip
    assert (saved["warrantyHoursLimit"], saved["warrantyType"]) == (4000, "Extended")
    wrong = edit(client, warrantyEndDate=str(day(-100)))
    assert wrong.status_code == 400
    assert "warrantyEndDate" in wrong.json()["errors"]
    assert edit(client, warrantyType="Lifetime").status_code == 422
    models = ok(client.get(f"{MACHINES}/form-options"))["models"]
    assert (models[0]["defaultWarrantyMonths"], models[0]["defaultWarrantyHours"]) == (12, 2000)


# ------------------------------------------------------------------------------------- the schedule


def test_warranty_services_are_planned(client: TestClient) -> None:
    assert generate(client)["create"] == 0  # no warranty dates yet
    fill(client)
    preview = ok(client.get(f"{URL}/preview"))
    assert (preview["machines"], preview["create"], preview["withoutEngineer"]) == (1, 3, 0)
    assert [(c["serviceName"], c["dueDate"], c["dueHmr"], c["contractNo"]) for c in preview["changes"]] == [
        ("250 Hr service", str(day(40)), 250, None),
        ("1000 Hr service", str(day(180)), 1000, None),
        ("1500 Hr", None, 1500, None),
    ]
    assert generate(client)["create"] == 3
    again = generate(client)
    assert (again["create"], again["change"], again["cancel"]) == (0, 0, 0)
    first = next(r for r in items(client) if r["serviceName"] == "250 Hr service")
    assert (first["source"], first["branchName"], first["engineerName"], first["dueHmr"]) == (
        "Warranty", "Angul", "Bidya Jena", 250)  # fmt: skip
    assert first["warrantyEnd"] == str(plan_end_date(SOLD, 12))
    assert len(items(client, source="Warranty")) == 3
    assert items(client, source="ASC") == []


def test_only_an_end_date_is_enough(client: TestClient) -> None:
    ok(edit(client, warrantyEndDate=str(day(100))))
    assert generate(client)["create"] == 2  # at 60 days and at 1,500 h; 200 days is after the end


def test_a_service_above_the_hours_limit_is_not_planned(client: TestClient) -> None:
    ok(edit(client, warrantyEndDate=str(day(340)), warrantyHoursLimit=1000))
    assert generate(client)["create"] == 2
    assert {r["serviceName"] for r in items(client)} == {"250 Hr service", "1000 Hr service"}


def test_a_service_due_only_by_hours_is_listed_last_until_it_is_reached(client: TestClient, db: Engine) -> None:  # noqa: F811
    fill(client)
    generate(client)
    assert [r["serviceName"] for r in items(client)] == ["250 Hr service", "1000 Hr service", "1500 Hr"]
    with db.begin() as c:
        c.execute(update(PlannedService).where(PlannedService.due_hmr < 1500).values(due_hmr=None))
        c.execute(update(MachineUnit).where(MachineUnit.id == MACHINE).values(current_hmr=1490))
    assert next(r["serviceName"] for r in items(client)) == "1500 Hr"


def test_a_warranty_and_an_asc_visit_become_one_service(client: TestClient, db: Engine) -> None:  # noqa: F811
    fill(client)
    add_asc(db, 1, branch=JEYPORE, engineer_employee_id=OTHER_ENGINEER, visits_included=6)
    generate(client)
    rows = items(client)
    both = [r for r in rows if r["contractNo"] and r["serviceName"]]
    assert len(rows) == 6 + 3 - len(both)
    assert both, "a warranty service within 15 days of a visit joins it"
    # The ASC's branch and engineer look after the machine, for the warranty services too.
    assert {(r["branchName"], r["engineerName"]) for r in rows} == {("Jeypore", "Rohit Jena")}


def test_a_warranty_that_ends_takes_its_open_services_away(client: TestClient, db: Engine) -> None:  # noqa: F811
    fill(client)
    generate(client)
    rows = {r["serviceName"]: r for r in items(client)}
    ok(change(client, rows["250 Hr service"], "skip", reason="Not needed"))
    with db.begin() as c:
        c.execute(update(MachineUnit).where(MachineUnit.id == MACHINE).values(current_hmr=2100))  # limit 2,000 h
    result = generate(client)
    assert (result["create"], result["cancel"]) == (0, 2)
    assert {c["reason"] for c in result["changes"]} == {"The warranty is over."}
    assert items(client) == []
    assert ok(client.get(f"{URL}/counts"))["skipped"] == 1


def test_passed_services_are_not_created(client: TestClient, db: Engine) -> None:  # noqa: F811
    with db.begin() as c:
        c.execute(update(MachineUnit).where(MachineUnit.id == MACHINE)
                  .values(sale_date=day(-100), current_hmr=1100))  # fmt: skip
    fill(client)
    assert [c["serviceName"] for c in generate(client)["changes"]] == ["1500 Hr"]


def test_models_without_services_are_counted(client: TestClient, settings: Settings, db: Engine) -> None:  # noqa: F811
    insert_row(db, "core.machine_model", id=2, model_code="NEW", model_name="New", principal_id=1)
    add_machine(db, 210, sale_date=SOLD, model_id=2, warranty_end_date=day(300))
    add_machine(db, 211, sale_date=SOLD, model_id=2, warranty_end_date=day(300), sold_by_branch_id=JEYPORE)
    assert ok(client.get(f"{URL}/preview"))["warrantyWithoutServices"] == 2
    assert ok(client.get(f"{URL}/preview", params={"branchId": JEYPORE}))["warrantyWithoutServices"] == 1
    lead = make_client(settings, db, MANAGE, branch_ids=frozenset({ANGUL}))
    assert ok(lead.get(f"{URL}/preview"))["warrantyWithoutServices"] == 1


def test_a_team_lead_plans_only_what_their_branch_sold(client: TestClient, settings: Settings, db: Engine) -> None:  # noqa: F811
    with db.begin() as c:
        c.execute(update(MachineUnit).values(sale_date=SOLD))
    add_machine(db, 210, sale_date=SOLD, sold_by_branch_id=None)
    assert fill(client)["machines"] == 3
    lead = make_client(settings, db, MANAGE, branch_ids=frozenset({ANGUL}))
    assert ok(lead.post(f"{URL}/generate", json={}))["machines"] == 1
    assert {r["machineId"] for r in items(lead)} == {MACHINE}
    assert ok(client.get(f"{URL}/preview", params={"branchId": JEYPORE}))["machines"] == 1
    generate(client)
    assert {r["machineId"] for r in items(client, pageSize=100)} == {MACHINE, OTHER_MACHINE, 210}


def test_moving_and_putting_back_stay_inside_the_warranty(client: TestClient, db: Engine) -> None:  # noqa: F811
    fill(client)
    generate(client)
    row = items(client)[0] if items(client)[0]["dueDate"] else items(client)[1]
    late = change(client, row, "reschedule", dueDate=str(day(400)), reason="Later")
    assert late.status_code == 400
    assert "warranty ends" in late.json()["detail"]
    moved = ok(change(client, row, "reschedule", dueDate=str(day(50)), reason="Customer asked"))
    assert generate(client)["change"] == 0
    skipped = ok(change(client, moved, "skip", reason="Not needed"))
    with db.begin() as c:
        c.execute(update(MachineUnit).values(warranty_end_date=day(-1)))
    assert change(client, skipped, "undo-skip").status_code == 400


def test_the_schedule_follows_the_machine_once_switched_on(client: TestClient, db: Engine) -> None:  # noqa: F811
    fill(client)
    assert items(client) == []  # still off
    ok(client.put(f"{URL}/settings", json={"automatic": True}))
    ok(edit(client, warrantyType="Extended"))
    assert len(items(client)) == 3
    ok(edit(client, engineerEmployeeId=OTHER_ENGINEER))
    assert {r["engineerName"] for r in items(client)} == {"Rohit Jena"}
    ok(edit(client, warrantyEndDate=str(day(100))))
    assert len(items(client)) == 2
    ok(client.post(f"{MACHINES}/{MACHINE}/deactivate"))
    assert items(client) == []
    ok(client.post(f"{MACHINES}/{MACHINE}/activate"))
    assert len(items(client)) == 2
    # The nightly check picks up the hour meter.
    with db.begin() as c:
        c.execute(update(MachineUnit).values(current_hmr=2100))
    with Session(db) as s:
        assert refresh_all(s, ADMIN_ID) == 2
    assert items(client) == []


# ------------------------------------------------------------------------------------- machine page and calls


def test_marking_a_planned_service_on_the_machine_page(client: TestClient, db: Engine) -> None:  # noqa: F811
    fill(client)
    generate(client)
    step = f"{MACHINES}/{MACHINE}/service-steps/{FIRST}"
    ok(client.post(f"{step}/decision", json={"status": "Done"}))
    row = next(r for r in items(client, status="all") if r["serviceName"] == "250 Hr service")
    assert (row["status"], row["dueDate"], row["source"]) == ("Done", str(day(40)), "Warranty")
    ok(client.post(f"{step}/reopen"))
    rows = [r for r in items(client, status="all") if r["serviceName"] == "250 Hr service"]
    assert [(r["id"], r["status"]) for r in rows] == [(row["id"], "Upcoming")]
    actions = [h["action"] for h in ok(client.get(f"{URL}/{row['id']}/history"))]
    assert actions == ["Reopened", "Done", "Created"]
    with db.begin() as c:
        c.execute(update(PlannedService).where(PlannedService.id == row["id"]).values(status="Call raised"))
    assert "finish or cancel the call" in client.post(f"{step}/decision", json={"status": "Done"}).json()["detail"]
    # A cancelled plan is history: marking the service writes a row of its own.
    with db.begin() as c:
        c.execute(update(PlannedService).where(PlannedService.id == row["id"]).values(status="Cancelled"))
    ok(client.post(f"{step}/decision", json={"status": "Done"}))
    with Session(db) as s:
        assert s.get_one(PlannedService, row["id"]).status == "Cancelled"


def test_the_call_of_a_warranty_service_is_under_warranty(client: TestClient, db: Engine) -> None:  # noqa: F811
    for type_id, code, value_id, value in ((1, "CALL_SOURCE", 11, "PLANNED_SERVICE"),
                                           (2, "CALL_TYPE", 21, "PERIODIC_SERVICE")):  # fmt: skip
        insert_row(db, "core.lookup_type", id=type_id, code=code, name=code, module="Service")
        insert_row(db, "core.lookup_value", id=value_id, lookup_type_id=type_id, code=value, label=value, sort_order=1)
    insert_row(db, "core.number_series", company_id=COMPANY, document_type="SERVICE_CALL", prefix="SC-",
               next_number=1, padding=4)  # fmt: skip
    fill(client)
    generate(client)
    row = next(r for r in items(client) if r["serviceName"] == "250 Hr service")
    draft = draft_of(client, row)
    assert draft["complaintDescription"].startswith("Planned service: 250 Hr service, under warranty, due ")
    ok(client.post(CALLS, json=body_of(draft) | {"callerPhone": "9000000000"}))
    with Session(db) as s:
        assert s.scalar(select(ServiceCall.coverage_type)) == "Warranty"
