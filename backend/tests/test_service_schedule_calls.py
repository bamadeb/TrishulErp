"""Service calls of planned services (phase 3): raise one, then the plan follows the call."""

import datetime as dt
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select, text, update
from sqlalchemy.orm import Session

from trishul_api.config import Settings
from trishul_api.db.models import CallStatusLog, PlannedService, ServiceCall, ServiceContract, ServiceVisit
from trishul_api.modules.service.contracts.visit_days import count_visit_day
from trishul_api.modules.service.scheduling.generator import now

from . import test_service_schedule_api as schedule
from .sqlite_db import insert_row
from .test_customer_sites import if_match
from .test_service_call_create import TABLES as CALL_TABLES
from .test_service_schedule_api import (
    ANGUL,
    COMPANY,
    ENGINEER,
    JEYPORE,
    MACHINE,
    MANAGE,
    OTHER_ENGINEER,
    OTHER_MACHINE,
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
from .test_service_scheduling import migration  # noqa: F401 - fixture

CALLS = "/api/v1/svc/service-calls"
PERIODIC, PLANNED = 21, 11
OFFICE = MANAGE | {
    "svc.call.create", "svc.call.view", "svc.call.assign", "svc.call.close", "svc.call.cancel", "svc.call.reopen",
}  # fmt: skip


@pytest.fixture(autouse=True)
def tables(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(schedule, "TABLES", [*dict.fromkeys([*schedule.TABLES, *CALL_TABLES])])


@pytest.fixture
def client(tables: None, settings: Settings, db: Engine) -> Iterator[TestClient]:  # noqa: F811
    for type_id, code, value_id, value in ((1, "CALL_SOURCE", PLANNED, "PLANNED_SERVICE"),
                                           (2, "CALL_TYPE", PERIODIC, "PERIODIC_SERVICE")):  # fmt: skip
        insert_row(db, "core.lookup_type", id=type_id, code=code, name=code, module="Service")
        insert_row(db, "core.lookup_value", id=value_id, lookup_type_id=type_id, code=value, label=value, sort_order=1)
    insert_row(db, "core.number_series", company_id=COMPANY, document_type="SERVICE_CALL", prefix="SC-",
               next_number=1, padding=4)  # fmt: skip
    with db.begin() as c:
        c.execute(text("UPDATE core.customer SET primary_phone = '9000000000'"))
    with make_client(settings, db, OFFICE) as test_client:
        add_asc(db, 1, engineer_employee_id=ENGINEER)
        generate(test_client)
        yield test_client


def body_of(draft: dict[str, Any], **changes: Any) -> dict[str, Any]:
    """What the call form sends."""
    same = ("customerId", "callerPhone", "machineUnitId", "customerSiteId", "branchId", "principalId",
            "callTypeLookupId", "callSourceLookupId", "complaintDescription", "visitDate")  # fmt: skip
    return {key: draft[key] for key in same} | {"plannedServiceId": draft["service"]["id"]} | changes


def draft_of(client: TestClient, service: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = ok(client.get(f"{URL}/{service['id']}/call"))
    return result


def raise_call(client: TestClient, service: dict[str, Any], **changes: Any) -> dict[str, Any]:
    result: dict[str, Any] = ok(client.post(CALLS, json=body_of(draft_of(client, service), **changes)))
    return result


def planned(client: TestClient, service_id: int) -> dict[str, Any]:
    return next(r for r in items(client, status="all") if r["id"] == service_id)


def set_status(client: TestClient, call_id: int, status: str) -> Any:
    call = ok(client.get(f"{CALLS}/{call_id}"))
    return client.post(f"{CALLS}/{call_id}/status", json={"status": status, "remarks": "Test"}, headers=if_match(call))


def finish(client: TestClient, db: Engine, call_id: int, status: str = "Completed") -> None:  # noqa: F811
    """With a submitted report, as the rules ask."""
    with Session(db) as s:
        visit = s.scalars(select(ServiceVisit).where(ServiceVisit.service_call_id == call_id)).first()
        assert visit is not None
        visit.status = "Completed"
        visit_id = visit.id
        s.execute(update(ServiceCall).where(ServiceCall.id == call_id).values(current_status="Report submitted"))
        s.commit()
    insert_row(db, "svc.service_report", service_visit_id=visit_id, report_no=f"R-{call_id}", submitted_at=now())
    ok(set_status(client, call_id, status))


# ------------------------------------------------------------------------------------- raising the call


def test_the_new_call_is_filled_in_and_nothing_is_saved(client: TestClient, db: Engine) -> None:  # noqa: F811
    service = items(client)[1]
    draft = draft_of(client, service)
    assert (draft["customerName"], draft["callerPhone"], draft["machineUnitId"]) == (
        "Prakash Sahu", "9000000000", MACHINE)  # fmt: skip
    assert (draft["callTypeLookupId"], draft["callSourceLookupId"], draft["branchId"]) == (PERIODIC, PLANNED, ANGUL)
    assert (draft["visitDate"], draft["engineerProblem"]) == (service["dueDate"], None)
    due = dt.date.fromisoformat(service["dueDate"])
    assert draft["complaintDescription"] == f"Planned service, visit 2 of 6, ASC ASC-1, due {due:%d %b %Y}"
    assert planned(client, service["id"])["status"] == service["status"]
    with Session(db) as s:
        assert s.scalars(select(ServiceCall.id)).all() == []


def test_raising_a_call_links_assigns_and_plans_the_visit(client: TestClient, db: Engine) -> None:  # noqa: F811
    service = items(client)[1]
    call = raise_call(client, service)
    assert (call["currentStatus"], call["assignedEngineerName"], call["isAscPriority"]) == (
        "Assigned", "Bidya Jena", True)  # fmt: skip
    row = planned(client, service["id"])
    assert (row["status"], row["serviceCallId"], row["callNo"]) == ("Call raised", call["id"], call["callNo"])
    detail = ok(client.get(f"{CALLS}/{call['id']}"))
    assert detail["plannedService"] == {
        "id": service["id"], "status": "Call raised", "dueDate": service["dueDate"], "periodNo": 2,
        "visitsIncluded": 6, "contractNo": "ASC-1", "serviceName": None,
    }  # fmt: skip
    with Session(db) as s:
        visit = s.scalars(select(ServiceVisit)).one()
        assert (str(visit.planned_date), visit.visit_purpose) == (service["dueDate"], "Periodic service")
        assert s.scalar(select(ServiceCall.service_contract_id)) == 1
    history = ok(client.get(f"{URL}/{service['id']}/history"))
    assert (history[0]["action"], history[0]["reason"]) == ("Call raised", f"Service call {call['callNo']}")
    # The visit stays owed once: planning again changes nothing.
    again = generate(client)
    assert (again["create"], again["change"], again["cancel"]) == (0, 0, 0)


def test_a_service_gets_one_call(client: TestClient, db: Engine, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    service = items(client)[0]
    body = body_of(draft_of(client, service))
    ok(client.post(CALLS, json=body))
    second = client.post(CALLS, json=body)
    assert second.status_code == 409
    assert "already raised" in second.json()["detail"]
    assert client.get(f"{URL}/{service['id']}/call").status_code == 409
    # Two people at the same moment: both passed the check, the database lets one through.
    monkeypatch.setattr("trishul_api.modules.service.service.check_can_raise", lambda *_: None)
    assert client.post(CALLS, json=body).status_code == 409
    with Session(db) as s:
        assert len(s.scalars(select(ServiceCall.id)).all()) == 1


def test_an_overdue_service_has_no_visit_day_filled_in(client: TestClient, db: Engine) -> None:  # noqa: F811
    service = items(client)[0]
    with db.begin() as c:
        c.execute(update(PlannedService).where(PlannedService.id == service["id"]).values(due_date=day(-4)))
    assert draft_of(client, service)["visitDate"] is None
    call = raise_call(client, service, visitDate=str(day(2)))
    assert call["plannedVisitDate"] == str(day(2))
    assert (
        client.post(CALLS, json=body_of(draft_of(client, items(client)[1]), visitDate=str(day(-9)))).status_code == 400
    )


def test_a_refused_visit_day_saves_nothing(client: TestClient, db: Engine) -> None:  # noqa: F811
    service = items(client)[0]
    insert_row(db, "hr.leave_type", id=1, code="CL", name="Casual")
    insert_row(db, "hr.leave_request", employee_id=ENGINEER, leave_type_id=1, from_date=day(3), to_date=day(3),
               days=1, status="Approved", is_half_day=False)  # fmt: skip
    response = client.post(CALLS, json=body_of(draft_of(client, service), visitDate=str(day(3))))
    assert response.status_code == 400
    assert "visitDate" in response.json()["errors"]
    assert planned(client, service["id"])["status"] != "Call raised"


def test_a_busy_or_missing_engineer_leaves_the_call_for_the_team_lead(client: TestClient, db: Engine) -> None:  # noqa: F811
    services = items(client)
    for number in range(4):  # the limit is 3: one more than that is too many
        insert_row(db, "svc.service_call", id=900 + number, call_no=f"OLD-{number}", company_id=COMPANY,
                   branch_id=ANGUL, principal_id=1, customer_id=100, call_source_lookup_id=PLANNED,
                   call_type_lookup_id=PERIODIC, complaint_description="x", caller_phone="9000000000",
                   current_status="Assigned", assigned_engineer_id=ENGINEER, received_at=now())  # fmt: skip
        insert_row(db, "svc.call_assignment", service_call_id=900 + number, engineer_employee_id=ENGINEER,
                   assignment_type="Primary", assigned_at=now(), is_current=True)  # fmt: skip
    draft = draft_of(client, services[0])
    assert draft["engineerProblem"] == "Bidya has 4 pending calls (limit 3)."
    assert draft["visitDate"] is None
    call = raise_call(client, services[0], visitDate=str(day(5)))
    assert (call["currentStatus"], call["assignedEngineerName"]) == ("Logged", None)
    row = planned(client, services[0]["id"])
    assert (row["status"], row["engineerName"]) == ("Call raised", None)  # the call's engineer, not the planned one
    nobody = ok(change(client, services[1], "assign", engineerId=None))
    insert_row(db, "svc.machine_engineer", machine_unit_id=MACHINE, engineer_employee_id=OTHER_ENGINEER)
    assert raise_call(client, nobody)["assignedEngineerName"] is None  # nobody was chosen on purpose


def test_calls_can_come_before_a_later_asc_starts_but_not_after_it_is_over(
    client: TestClient,
    db: Engine,  # noqa: F811
) -> None:
    add_asc(db, 2, OTHER_MACHINE, JEYPORE, start_date=day(20), end_date=day(300), visits_included=2)
    generate(client)
    first, second = items(client, serviceContractId=2)
    call = raise_call(client, first)
    with Session(db) as s:
        assert s.get_one(ServiceCall, call["id"]).service_contract_id == 2
        s.execute(update(ServiceContract).where(ServiceContract.id == 2).values(status="Cancelled"))
        s.commit()
    response = client.get(f"{URL}/{second['id']}/call")
    assert response.status_code == 400
    assert "ASC is over" in response.json()["detail"]


def test_wrong_machine_or_service_is_refused(client: TestClient, db: Engine) -> None:  # noqa: F811
    body = body_of(draft_of(client, items(client)[0]))
    assert "machineUnitId" in client.post(CALLS, json=body | {"machineUnitId": OTHER_MACHINE}).json()["errors"]
    assert "machineUnitId" in client.post(CALLS, json=body | {"machineUnitId": None}).json()["errors"]
    assert "plannedServiceId" in client.post(CALLS, json=body | {"plannedServiceId": 999}).json()["errors"]


def test_who_may_raise_a_call(client: TestClient, settings: Settings, db: Engine) -> None:  # noqa: F811
    service = items(client)[0]
    body = body_of(draft_of(client, service))
    for missing in ("svc.schedule.manage", "svc.call.create"):
        other = make_client(settings, db, OFFICE - {missing})
        assert other.post(CALLS, json=body).status_code == 403
        assert other.get(f"{URL}/{service['id']}/call").status_code == 403
    elsewhere = make_client(settings, db, OFFICE, branch_ids=frozenset({JEYPORE}))
    elsewhere.headers["X-Branch-Id"] = str(JEYPORE)
    assert elsewhere.get(f"{URL}/{service['id']}/call").status_code == 404
    assert elsewhere.post(CALLS, json=body | {"branchId": JEYPORE}).status_code == 400


# ------------------------------------------------------------------------------------- the plan follows the call


@pytest.mark.parametrize("status", ["Completed", "Pending OEM closure"])
def test_finishing_the_call_marks_the_service_done(client: TestClient, db: Engine, status: str) -> None:  # noqa: F811
    service = items(client)[0]
    call = raise_call(client, service)
    finish(client, db, call["id"], status)
    assert planned(client, service["id"])["status"] == "Done"
    ok(set_status(client, call["id"], "Closed"))
    actions = [h["action"] for h in ok(client.get(f"{URL}/{service['id']}/history"))]
    assert actions == ["Done", "Call raised", "Created"]  # closing it later adds nothing
    ok(set_status(client, call["id"], "Reopened"))
    assert planned(client, service["id"])["status"] == "Call raised"
    with Session(db) as s:
        s.execute(update(ServiceCall).values(current_status="Report submitted"))
        s.commit()
    ok(set_status(client, call["id"], "Completed"))
    assert planned(client, service["id"])["status"] == "Done"


def test_a_cancelled_call_puts_the_service_back(client: TestClient) -> None:
    service = items(client)[1]
    first = raise_call(client, service)
    ok(set_status(client, first["id"], "Cancelled"))
    back = planned(client, service["id"])
    assert (back["status"], back["serviceCallId"], back["dueDate"], back["engineerName"]) == (
        "Upcoming", None, service["dueDate"], "Bidya Jena")  # fmt: skip
    assert ok(client.get(f"{CALLS}/{first['id']}"))["plannedService"] is None
    again = generate(client)
    assert (again["create"], again["cancel"]) == (0, 0)
    # Reopened while the service is still open: it takes it back.
    ok(set_status(client, first["id"], "Reopened"))
    assert planned(client, service["id"])["serviceCallId"] == first["id"]
    # Cancelled again, and another call raised: the first one no longer touches the service.
    ok(set_status(client, first["id"], "Cancelled"))
    second = raise_call(client, back | {"id": service["id"]})
    ok(set_status(client, first["id"], "Reopened"))
    ok(set_status(client, first["id"], "Cancelled"))
    row = planned(client, service["id"])
    assert (row["status"], row["serviceCallId"]) == ("Call raised", second["id"])


def test_a_reopened_call_leaves_a_skipped_service_alone(client: TestClient) -> None:
    service = items(client)[0]
    call = raise_call(client, service)
    ok(set_status(client, call["id"], "Cancelled"))
    ok(change(client, planned(client, service["id"]), "skip", reason="Not needed"))
    ok(set_status(client, call["id"], "Reopened"))
    assert planned(client, service["id"])["status"] == "Skipped"


def test_the_visit_is_used_once(client: TestClient, db: Engine) -> None:  # noqa: F811
    """The visit counts when the engineer reaches the site; the plan never counts it again."""
    service = items(client)[0]
    call = raise_call(client, service)
    with Session(db) as s:
        visit = s.scalars(select(ServiceVisit)).one()
        visit.service_started_at = now()
        s.flush()
        count_visit_day(s, visit, 1)
        s.commit()
        assert s.scalar(select(ServiceContract.visits_used)) == 1
    finish(client, db, call["id"])
    assert (generate(client)["create"], len(items(client))) == (0, 5)
    with Session(db) as s:
        assert s.scalar(select(ServiceContract.visits_used)) == 1


def test_two_services_done_on_one_day_still_make_six_in_all(client: TestClient, db: Engine) -> None:  # noqa: F811
    first, second = items(client)[:2]
    for service in (first, second):
        call = raise_call(client, service)
        with Session(db) as s:
            visit = s.scalars(select(ServiceVisit).where(ServiceVisit.service_call_id == call["id"])).one()
            visit.service_started_at = now()
            s.flush()
            count_visit_day(s, visit, 1)
            s.commit()
        finish(client, db, call["id"])
    with Session(db) as s:
        assert s.scalar(select(ServiceContract.visits_used)) == 1  # same day: one visit
    generate(client)
    assert len(items(client)) == 4  # 6 included: 2 done, 4 to come
    with db.begin() as c:  # corrected by hand below the services done
        c.execute(update(ServiceContract).values(visits_used=0))
    generate(client)
    assert len(items(client)) == 4


def test_the_machine_of_the_call_stays(client: TestClient) -> None:
    call = raise_call(client, items(client)[0])
    for machine in (OTHER_MACHINE, None):
        response = client.patch(f"{CALLS}/{call['id']}", json={"machineUnitId": machine}, headers=if_match(call))
        assert response.status_code == 400
        assert "Cancel it" in response.json()["detail"]


def test_an_engineer_sees_the_service_of_a_call_they_lead(
    client: TestClient,
    settings: Settings,
    db: Engine,  # noqa: F811
) -> None:
    service = items(client)[0]
    call = raise_call(client, service)
    ok(client.patch(f"{CALLS}/{call['id']}", json={"engineerId": OTHER_ENGINEER}, headers=if_match(call)))
    assert planned(client, service["id"])["engineerName"] == "Rohit Jena"
    view = {"svc.schedule.view", "svc.call.view.assigned"}
    rohit = make_client(settings, db, view, employee_id=OTHER_ENGINEER)
    assert [r["id"] for r in items(rohit)] == [service["id"]]
    assert len(items(make_client(settings, db, view, employee_id=ENGINEER))) == 5


# ------------------------------------------------------------------------------------- normal calls


def test_normal_calls_never_look_at_the_schedule(client: TestClient, db: Engine) -> None:  # noqa: F811
    """They must work on a database that does not have the schedule's new columns yet."""
    body = body_of(draft_of(client, items(client)[0])) | {"plannedServiceId": None, "visitDate": None}
    with db.begin() as c:
        c.execute(text("DROP TABLE svc.planned_service_change"))
        c.execute(text("DROP TABLE svc.planned_service"))
    call = ok(client.post(CALLS, json=body))
    ok(client.patch(f"{CALLS}/{call['id']}", json={"engineerId": ENGINEER, "visitDate": str(day(1))},
                    headers=if_match(call)))  # fmt: skip
    ok(set_status(client, call["id"], "Cancelled"))
    ok(set_status(client, call["id"], "Reopened"))
    assert ok(client.get(f"{CALLS}/{call['id']}"))["plannedService"] is None
    with Session(db) as s:
        assert s.scalars(select(ServiceVisit.visit_purpose)).one() == "Inspection"
        assert s.scalars(select(CallStatusLog.to_status)).all()[-1] == "Reopened"
    assert client.post(CALLS, json=body | {"visitDate": str(day(1))}).status_code == 400
