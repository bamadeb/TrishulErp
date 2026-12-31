"""Service schedule from ASCs (phase 2): preview, create, list, move, assign, skip, automatic updates, who sees what."""

import datetime as dt
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select, text, update
from sqlalchemy.orm import Session

from trishul_api.auth import get_current_user, get_db
from trishul_api.config import Settings
from trishul_api.db.models import (
    Employee,
    PlannedService,
    PlannedServiceChange,
    ServiceContract,
)
from trishul_api.main import create_app
from trishul_api.modules.service.scheduling import generator
from trishul_api.modules.service.scheduling.generator import refresh_all, today_in_india
from trishul_api.modules.service.scheduling.repository import status_expression
from trishul_api.modules.service.scheduling.rules import current_status

from .conftest import make_user
from .sqlite_db import insert_row, sqlite_engine
from .test_asc_contracts import TABLES as ASC_TABLES
from .test_customer_sites import if_match
from .test_service_scheduling import migration  # noqa: F401 - fixture

TABLES = [*ASC_TABLES, "svc.planned_service", "svc.planned_service_change", "svc.service_schedule_template"]
URL = "/api/v1/svc/planned-services"
ASC_URL = "/api/v1/svc/service-contracts"
TODAY = today_in_india()
COMPANY, ANGUL, JEYPORE, BRAND = 1, 1, 2, 1
MACHINE, OTHER_MACHINE, ENGINEER, OTHER_ENGINEER, ADMIN_ID = 200, 201, 300, 301, 1
MANAGE = {"svc.schedule.view", "svc.schedule.manage", "svc.contract.view", "svc.contract.manage"}


def day(n: int) -> dt.date:
    return TODAY + dt.timedelta(days=n)


@pytest.fixture
def db(migration: Any) -> Engine:  # noqa: F811
    engine = sqlite_engine(TABLES)
    with engine.begin() as connection:
        for name, (columns, where) in migration.UNIQUE_INDEXES.items():
            rule = where.replace("N'", "'")
            connection.execute(text(f"CREATE UNIQUE INDEX svc.{name} ON planned_service ({columns}) WHERE {rule}"))
    insert_row(engine, "core.company", id=COMPANY, code="TRISHUL", legal_name="Trishul", trade_name="Trishul")
    insert_row(engine, "core.branch", id=ANGUL, company_id=COMPANY, code="ANGUL", name="Angul")
    insert_row(engine, "core.branch", id=JEYPORE, company_id=COMPANY, code="JEYPORE", name="Jeypore")
    insert_row(engine, "core.principal", id=BRAND, code="TATA_HITACHI", name="Tata Hitachi")
    insert_row(engine, "core.customer", id=100, company_id=COMPANY, code="C1", name="Prakash Sahu")
    insert_row(engine, "core.machine_model", id=1, model_code="EX200", model_name="EX 200", principal_id=BRAND)
    insert_row(engine, "hr.designation", id=1, code="SERVICE_ENG", name="Engineer", can_take_service_calls=True)
    insert_row(engine, "hr.designation", id=2, code="ACC", name="Accountant", can_take_service_calls=False)
    for employee, branch, name, title in (
        (ENGINEER, ANGUL, "Bidya", 1),
        (OTHER_ENGINEER, JEYPORE, "Rohit", 1),
        (302, ANGUL, "Asha", 2),
    ):
        insert_row(engine, "core.employee", id=employee, company_id=COMPANY, branch_id=branch, last_name="Jena",
                   employee_code=f"E{employee}", first_name=name, designation_id=title)  # fmt: skip
    insert_row(engine, "core.app_user", id=ADMIN_ID, username="admin@trishul.co", cognito_sub="s1")
    for branch in (ANGUL, JEYPORE):
        insert_row(engine, "core.number_series", company_id=COMPANY, document_type="SERVICE_CONTRACT",
                   branch_id=branch, prefix=f"{branch}/ASC/", next_number=1, padding=5)  # fmt: skip
    for machine_id, serial, branch in ((MACHINE, "S200-1", ANGUL), (OTHER_MACHINE, "S200-2", JEYPORE)):
        insert_row(engine, "core.machine_unit", id=machine_id, serial_number=serial, model_id=1, principal_id=BRAND,
                   customer_id=100, sold_by_branch_id=branch, status="Sold")  # fmt: skip
    return engine


def make_client(settings: Settings, db: Engine, permissions: set[str], **user: Any) -> TestClient:
    app = create_app(settings, engine=db)
    values = {"id": ADMIN_ID, "employee_id": None, "branch_ids": None, "principal_ids": None}
    actor = make_user(permissions=frozenset(permissions), default_branch_id=ANGUL, **(values | user))
    app.state.api_v1.dependency_overrides[get_current_user] = lambda: actor

    def session() -> Iterator[Session]:
        with Session(db, expire_on_commit=False) as s:
            yield s

    app.state.api_v1.dependency_overrides[get_db] = session
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def client(settings: Settings, db: Engine) -> Iterator[TestClient]:
    with make_client(settings, db, MANAGE) as c:
        yield c


def add_asc(db: Engine, contract_id: int, machine_id: int = MACHINE, branch: int = ANGUL, **changes: Any) -> int:
    values = {"start_date": TODAY, "end_date": day(364), "visits_included": 6, "visits_used": 0, "status": "Active"}
    insert_row(db, "svc.service_contract", id=contract_id, contract_no=f"ASC-{contract_id}", contract_type="ASC",
               company_id=COMPANY, principal_id=BRAND, customer_id=100, branch_id=branch,
               **(values | changes))  # fmt: skip
    insert_row(db, "svc.contract_coverage", service_contract_id=contract_id, machine_unit_id=machine_id)
    return contract_id


def ok(response: Any) -> Any:
    assert response.status_code in (200, 201), response.text
    return response.json()


def generate(client: TestClient, **body: Any) -> Any:
    return ok(client.post(f"{URL}/generate", json=body))


def items(client: TestClient, **query: Any) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = ok(client.get(URL, params=query))["items"]
    return result


# ------------------------------------------------------------------------------------- preview and create


def test_preview_shows_what_creating_does_and_saves_nothing(client: TestClient, db: Engine) -> None:
    add_asc(db, 1, engineer_employee_id=ENGINEER)
    add_asc(db, 2, OTHER_MACHINE, JEYPORE, visits_included=None)
    preview = ok(client.get(f"{URL}/preview"))
    assert (preview["machines"], preview["create"], preview["cancel"], preview["withoutEngineer"]) == (2, 6, 0, 0)
    assert sum(m["visits"] for m in preview["months"]) == 6
    assert preview["changes"][0]["contractNo"] == "ASC-1"
    assert [(r["code"], r["contractNo"], r["serialNumber"]) for r in preview["reviews"]] == [
        ("NO_VISIT_COUNT", "ASC-2", "S200-2")
    ]
    assert items(client) == []


def test_creating_twice_adds_nothing(client: TestClient, db: Engine) -> None:
    add_asc(db, 1, engineer_employee_id=ENGINEER)
    assert generate(client)["create"] == 6
    again = generate(client)
    assert (again["create"], again["change"], again["cancel"]) == (0, 0, 0)
    rows = items(client)
    assert [r["periodNo"] for r in rows] == [1, 2, 3, 4, 5, 6]
    first = rows[0]
    assert (first["serialNumber"], first["contractNo"], first["engineerName"], first["branchName"]) == (
        "S200-1", "ASC-1", "Bidya Jena", "Angul")  # fmt: skip
    assert first["source"] == "ASC"
    assert first["changedByHand"] is False
    with Session(db) as s:
        assert s.scalar(select(func.count()).select_from(PlannedServiceChange)) == 6


def test_two_people_creating_at_once_get_a_clear_answer(
    client: TestClient, db: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_asc(db, 1)
    save = generator.ScheduleGenerator.save

    def someone_else_first(self: Any, planned: Any) -> None:
        insert_row(db, "svc.planned_service", machine_unit_id=MACHINE, service_contract_id=1, period_no=3,
                   source="ASC", status="Upcoming", branch_id=ANGUL)  # fmt: skip
        save(self, planned)

    monkeypatch.setattr(generator.ScheduleGenerator, "save", someone_else_first)
    response = client.post(f"{URL}/generate", json={})
    assert response.status_code == 409


def test_an_inactive_engineer_is_not_planned(client: TestClient, db: Engine) -> None:
    add_asc(db, 1, engineer_employee_id=ENGINEER)
    with db.begin() as c:
        c.execute(update(Employee).where(Employee.id == ENGINEER).values(is_active=False))
    assert generate(client)["withoutEngineer"] == 6
    assert ok(client.get(f"{URL}/counts"))["unassigned"] == 6
    assert len(items(client, engineerId=0)) == 6


def test_a_removed_machine_keeps_no_open_services(client: TestClient, db: Engine) -> None:
    add_asc(db, 1)
    generate(client)
    with db.begin() as c:
        c.execute(text("UPDATE core.machine_unit SET is_active = 0"))
    assert generate(client)["cancel"] == 6
    assert items(client) == []
    assert len(items(client, status="Cancelled")) == 6


# ------------------------------------------------------------------------------------- list


def test_list_filters_and_counts(client: TestClient, db: Engine) -> None:
    add_asc(db, 1, engineer_employee_id=ENGINEER)
    add_asc(db, 2, OTHER_MACHINE, JEYPORE, visits_included=1)
    generate(client)
    with db.begin() as c:
        c.execute(update(PlannedService).where(PlannedService.period_no == 1, PlannedService.service_contract_id == 1)
                  .values(due_date=day(-3)))  # fmt: skip
        c.execute(update(PlannedService).where(PlannedService.period_no == 2).values(due_date=day(15)))
    counts = ok(client.get(f"{URL}/counts"))
    assert (counts["open"], counts["overdue"], counts["due"], counts["upcoming"]) == (7, 1, 1, 5)
    assert [r["periodNo"] for r in items(client, status="Overdue")] == [1]
    assert [r["periodNo"] for r in items(client, status="Due")] == [2]
    assert len(items(client, branchId=JEYPORE)) == 1
    assert len(items(client, machineUnitId=OTHER_MACHINE)) == 1
    assert len(items(client, serviceContractId=1)) == 6
    assert len(items(client, search="ASC-2")) == 1
    assert len(items(client, dueFrom=str(day(-5)), dueTo=str(day(20)))) == 2
    assert items(client, source="Warranty") == []


@pytest.mark.parametrize("days", [None, -1, 0, 15, 16])
@pytest.mark.parametrize("hours", [None, "449.9", "450", "510", "510.1"])
@pytest.mark.parametrize("tolerance", [10, 60])
def test_the_lists_status_is_the_rules_status(db: Engine, days: int | None, hours: str | None, tolerance: int) -> None:
    from decimal import Decimal

    from trishul_api.db.models import MachineUnit, ServiceScheduleTemplate

    hmr = Decimal(hours) if hours else None
    due = None if days is None else day(days)
    insert_row(db, "svc.service_schedule_template", id=1, machine_model_id=1, tolerance_hmr=tolerance)
    insert_row(db, "svc.planned_service", machine_unit_id=MACHINE, schedule_template_id=1, status="Upcoming",
               due_hmr=500, due_date=due)  # fmt: skip
    with Session(db) as s:
        s.execute(update(MachineUnit).where(MachineUnit.id == MACHINE).values(current_hmr=hmr))
        shown = s.scalar(
            select(status_expression(TODAY))
            .select_from(PlannedService)
            .join(MachineUnit, MachineUnit.id == PlannedService.machine_unit_id)
            .join(ServiceScheduleTemplate, ServiceScheduleTemplate.id == PlannedService.schedule_template_id)
        )
    assert shown == current_status("Upcoming", due, 500, TODAY, hmr, tolerance)


# ------------------------------------------------------------------------------------- one service


def change(client: TestClient, item: dict[str, Any], action: str, **body: Any) -> Any:
    return client.post(f"{URL}/{item['id']}/{action}", json=body, headers=if_match(item))


@pytest.fixture
def visit(client: TestClient, db: Engine) -> dict[str, Any]:
    add_asc(db, 1, engineer_employee_id=ENGINEER)
    generate(client)
    return items(client)[1]


def test_a_moved_service_keeps_its_first_date_reason_and_place(
    client: TestClient, db: Engine, visit: dict[str, Any]
) -> None:
    moved = ok(change(client, visit, "reschedule", dueDate=str(day(100)), reason="Customer asked"))
    assert (moved["dueDate"], moved["originalDueDate"]) == (str(day(100)), visit["dueDate"])
    assert (moved["rescheduleReason"], moved["changedByHand"]) == ("Customer asked", True)
    history = ok(client.get(f"{URL}/{visit['id']}/history"))
    assert [(h["action"], h["fromDate"], h["toDate"], h["reason"]) for h in history] == [
        ("Moved", visit["dueDate"], str(day(100)), "Customer asked"),
        ("Created", None, visit["dueDate"], None),
    ]
    assert history[0]["byName"] == "admin@trishul.co"
    # A breakdown visit spreads the others again; this one stays.
    with db.begin() as c:
        c.execute(update(ServiceContract).values(visits_used=1))
    generate(client)
    after = items(client)
    assert len(after) == 5
    assert next(r for r in after if r["id"] == visit["id"])["dueDate"] == str(day(100))


@pytest.mark.parametrize("when", [-1, 365])
def test_a_date_in_the_past_or_after_the_asc_is_refused(client: TestClient, visit: dict[str, Any], when: int) -> None:
    response = change(client, visit, "reschedule", dueDate=str(day(when)), reason="Later")
    assert response.status_code == 400
    assert "dueDate" in response.json()["errors"]


def test_a_day_the_machine_already_has_a_service_is_refused(client: TestClient, visit: dict[str, Any]) -> None:
    other = items(client)[2]
    response = change(client, visit, "reschedule", dueDate=other["dueDate"], reason="Later")
    assert response.status_code == 400
    assert "already has a service" in response.json()["detail"]


def test_a_reason_is_needed_and_an_old_page_is_refused(client: TestClient, visit: dict[str, Any]) -> None:
    assert change(client, visit, "reschedule", dueDate=str(day(100)), reason=" ").status_code == 422
    assert client.post(f"{URL}/{visit['id']}/skip", json={"reason": "Not needed"}).status_code == 428
    with_old = visit | {"rowVersion": "AAAAAAAAAAE="}
    assert change(client, with_old, "skip", reason="Not needed").status_code == 409


def test_assign_to_an_engineer_or_nobody(client: TestClient, visit: dict[str, Any]) -> None:
    given = ok(change(client, visit, "assign", engineerId=OTHER_ENGINEER))
    assert (given["engineerName"], given["changedByHand"]) == ("Rohit Jena", True)
    history = ok(client.get(f"{URL}/{visit['id']}/history"))
    assert (history[0]["action"], history[0]["reason"]) == ("Assigned", "Bidya Jena to Rohit Jena")
    nobody = ok(change(client, given, "assign", engineerId=None))
    assert nobody["engineerName"] is None
    assert change(client, nobody, "assign", engineerId=302).status_code == 400  # an accountant
    generate(client)
    assert next(r for r in items(client) if r["id"] == visit["id"])["engineerId"] is None


def test_skip_and_undo(client: TestClient, visit: dict[str, Any]) -> None:
    skipped = ok(change(client, visit, "skip", reason="Machine is away"))
    assert skipped["status"] == "Skipped"
    assert change(client, skipped, "reschedule", dueDate=str(day(90)), reason="Again").status_code == 400
    assert generate(client)["create"] == 0
    back = ok(change(client, skipped, "undo-skip"))
    assert back["status"] == "Upcoming"
    assert generate(client)["create"] == 0
    assert change(client, back, "undo-skip").status_code == 400


def test_a_service_with_a_call_is_changed_on_the_call(client: TestClient, db: Engine, visit: dict[str, Any]) -> None:
    with db.begin() as c:
        c.execute(update(PlannedService).where(PlannedService.id == visit["id"]).values(status="Call raised"))
    response = change(client, visit, "assign", engineerId=None)
    assert response.status_code == 400
    assert "on the call" in response.json()["detail"]


# ------------------------------------------------------------------------------------- who may do what


def test_viewers_cannot_change_and_others_see_nothing(settings: Settings, db: Engine, visit: dict[str, Any]) -> None:
    with make_client(settings, db, {"svc.schedule.view", "svc.call.view"}) as viewer:
        assert len(items(viewer)) == 6
        assert change(viewer, visit, "skip", reason="Not needed").status_code == 403
        assert viewer.get(f"{URL}/preview").status_code == 403
        assert viewer.post(f"{URL}/generate", json={}).status_code == 403
    with make_client(settings, db, {"svc.contract.manage"}) as other:
        assert other.get(URL).status_code == 403


def test_an_engineer_sees_only_their_own(settings: Settings, db: Engine, client: TestClient) -> None:
    add_asc(db, 1, engineer_employee_id=ENGINEER)
    add_asc(db, 2, OTHER_MACHINE, ANGUL, engineer_employee_id=OTHER_ENGINEER)
    generate(client)
    theirs = items(client, serviceContractId=2)[0]
    with make_client(settings, db, {"svc.schedule.view", "svc.call.view.assigned"}, employee_id=ENGINEER) as engineer:
        assert {r["contractNo"] for r in items(engineer)} == {"ASC-1"}
        assert ok(engineer.get(f"{URL}/counts"))["open"] == 6
        assert engineer.get(f"{URL}/{theirs['id']}/history").status_code == 404


def test_a_team_lead_works_in_their_own_branch(settings: Settings, db: Engine, client: TestClient) -> None:
    add_asc(db, 1)
    add_asc(db, 2, OTHER_MACHINE, JEYPORE)
    with make_client(settings, db, MANAGE, branch_ids=frozenset({ANGUL})) as lead:
        assert lead.get(f"{URL}/preview", params={"branchId": JEYPORE}).status_code == 400
        assert generate(lead)["create"] == 6
        assert {r["branchName"] for r in items(lead)} == {"Angul"}
        assert lead.put(f"{URL}/settings", json={"automatic": True}).status_code == 403
        generate(client)
        theirs = items(client, branchId=JEYPORE)[0]
        assert change(lead, theirs, "skip", reason="Not needed").status_code == 404
        assert [e["name"] for e in ok(lead.get(f"{URL}/engineers"))] == ["Bidya Jena"]


# ------------------------------------------------------------------------------------- automatic updates


def new_asc(client: TestClient, **changes: Any) -> Any:
    body = {"machineUnitId": MACHINE, "branchId": ANGUL, "startDate": str(TODAY), "endDate": str(day(364)),
            "visitsIncluded": 6} | changes  # fmt: skip
    return ok(client.post(ASC_URL, json=body))


def test_nothing_happens_by_itself_until_switched_on(client: TestClient, db: Engine) -> None:
    assert ok(client.get(f"{URL}/settings")) == {"automatic": False, "canSwitch": True}
    new_asc(client)
    with Session(db) as s:
        assert refresh_all(s, ADMIN_ID) == 0
    assert items(client) == []


def test_the_schedule_follows_the_asc_once_switched_on(client: TestClient) -> None:
    assert ok(client.put(f"{URL}/settings", json={"automatic": True}))["automatic"] is True
    asc = new_asc(client)
    assert len(items(client)) == 6

    longer = ok(client.patch(f"{ASC_URL}/{asc['id']}", json={"endDate": str(day(700))}, headers=if_match(asc)))
    assert items(client)[-1]["dueDate"] > str(day(600))

    renewed = ok(client.post(f"{ASC_URL}/{asc['id']}/renew", json={"endDate": str(day(900)), "visitsIncluded": 3}))
    assert len(items(client, serviceContractId=renewed["id"])) == 3

    ok(client.post(f"{ASC_URL}/{longer['id']}/cancel"))
    assert items(client, serviceContractId=asc["id"]) == []
    assert len(items(client)) == 3


def test_the_asc_is_saved_even_if_planning_fails(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, db: Engine
) -> None:
    ok(client.put(f"{URL}/settings", json={"automatic": True}))
    with db.begin() as c:
        c.execute(text("DROP TABLE svc.planned_service_change"))
    asc = new_asc(client)
    assert ok(client.get(f"{ASC_URL}/{asc['id']}"))["contractNo"] == asc["contractNo"]
    assert items(client) == []


def test_the_nightly_check_counts_visits_and_ends_old_ascs(client: TestClient, db: Engine) -> None:
    add_asc(db, 1)
    add_asc(db, 2, OTHER_MACHINE, JEYPORE)
    generate(client)
    ok(client.put(f"{URL}/settings", json={"automatic": True}))
    with db.begin() as c:
        c.execute(update(ServiceContract).where(ServiceContract.id == 1).values(visits_used=2))
        c.execute(update(ServiceContract).where(ServiceContract.id == 2).values(end_date=day(-1)))
    with Session(db) as s:
        assert refresh_all(s, ADMIN_ID) > 0
        assert refresh_all(s, ADMIN_ID) == 0
    assert [r["periodNo"] for r in items(client)] == [3, 4, 5, 6]
