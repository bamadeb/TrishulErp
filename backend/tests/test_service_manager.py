"""Service manager view (GET /rpt/service-manager, client points 11 and 13): open-call problems and the month's
finished calls by branch (with region) and by engineer, worst first, plus the problem calls. SQLite."""

from collections.abc import Iterator
from datetime import date, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from trishul_api.auth import get_current_user, get_db
from trishul_api.config import Settings
from trishul_api.main import create_app

from .conftest import make_user
from .sqlite_db import insert_row, sqlite_engine

TABLES = [
    "core.company",
    "core.region",
    "core.branch",
    "core.principal",
    "core.customer",
    "core.employee",
    "core.app_user",
    "core.team",
    "core.team_member",
    "svc.service_call",
    "svc.call_status_log",
    "svc.call_assignment",
    "svc.service_visit",
]

NOW = datetime(2026, 12, 21, 12, 0)
TODAY = date.today()  # visit days follow the server's date, as on the home dashboard
COMPANY, EAST, BBSR, CTC, HITACHI = 1, 1, 1, 2, 1
ASHOK, BINA, LEAD = 300, 301, 302  # Ashok works in BBSR, Bina in CTC; LEAD leads a team with Ashok only
CUSTOMER = 100
URL = "/api/v1/rpt/service-manager"
MANAGER = {"svc.call.view"}


@pytest.fixture
def db() -> Engine:
    engine = sqlite_engine(TABLES)
    insert_row(engine, "core.company", id=COMPANY, code="TRISHUL", legal_name="Trishul", trade_name="Trishul")
    insert_row(engine, "core.region", id=EAST, code="EAST", name="East")
    insert_row(engine, "core.branch", id=BBSR, company_id=COMPANY, code="BBSR", name="Bhubaneswar", region_id=EAST)
    insert_row(engine, "core.branch", id=CTC, company_id=COMPANY, code="CTC", name="Cuttack")
    insert_row(engine, "core.principal", id=HITACHI, code="TATA_HITACHI", name="Tata Hitachi")
    insert_row(
        engine,
        "core.customer",
        id=CUSTOMER,
        company_id=COMPANY,
        code="C100",
        name="Blue Earth Movers",
        customer_type="Company",
        primary_phone="9000000000",
    )
    for employee_id, branch_id, first in ((ASHOK, BBSR, "Ashok"), (BINA, CTC, "Bina"), (LEAD, BBSR, "Lata")):
        insert_row(
            engine,
            "core.employee",
            id=employee_id,
            company_id=COMPANY,
            branch_id=branch_id,
            employee_code=f"E{employee_id}",
            first_name=first,
            last_name="Das",
        )
    insert_row(
        engine, "core.team", id=1, branch_id=BBSR, name="BBSR service", team_lead_employee_id=LEAD, is_active=True
    )
    insert_row(engine, "core.team_member", team_id=1, employee_id=ASHOK, from_date=date(2026, 1, 1))
    return engine


def add_call(db: Engine, call_id: int, **values: Any) -> int:
    row = {
        "id": call_id,
        "company_id": COMPANY,
        "branch_id": BBSR,
        "principal_id": HITACHI,
        "call_no": f"SC-{call_id:04d}",
        "customer_id": CUSTOMER,
        "priority": "Normal",
        "current_status": "Assigned",
        "assigned_engineer_id": ASHOK,
        "received_at": NOW - timedelta(hours=1),
        "updated_at": NOW - timedelta(hours=1),
        "complaint_description": "Engine not starting",
        "caller_phone": "9876543210",
        "is_machine_down": False,
        "is_active": True,
    } | values
    return insert_row(db, "svc.service_call", **row)


def add_visit(db: Engine, call_id: int, engineer: int, day: date, status: str = "Planned") -> None:
    insert_row(
        db,
        "svc.service_visit",
        service_call_id=call_id,
        engineer_employee_id=engineer,
        planned_date=day,
        status=status,
        is_active=True,
    )


@pytest.fixture(autouse=True)
def frozen_now(monkeypatch: pytest.MonkeyPatch) -> None:
    import trishul_api.modules.rpt.router as router

    monkeypatch.setattr(router, "_utc_now", lambda: NOW)


def client_for(db: Engine, permissions: set[str], **user: Any) -> Iterator[TestClient]:
    settings = Settings(environment="test", auth_mode="dev", dev_username="tester", _env_file=None)
    app = create_app(settings, engine=db)
    api = app.state.api_v1
    actor = make_user(
        id=7,
        employee_id=user.pop("employee_id", None),
        permissions=frozenset(permissions),
        default_branch_id=None,
        branch_ids=None,
        principal_ids=None,
    )
    api.dependency_overrides[get_current_user] = lambda: actor

    def session() -> Iterator[Session]:
        with Session(db) as s:
            yield s

    api.dependency_overrides[get_db] = session
    with TestClient(app, raise_server_exceptions=True) as client:
        yield client


def fetch(db: Engine, permissions: set[str] = MANAGER, **params: Any) -> dict[str, Any]:
    employee_id = params.pop("employee_id", None)
    for client in client_for(db, permissions, employee_id=employee_id):
        response = client.get(URL, params={"month": "2026-12"} | params)
        assert response.status_code == 200, response.text
        body: dict[str, Any] = response.json()
        return body
    raise AssertionError("unreachable")


@pytest.fixture
def calls(db: Engine) -> Engine:
    # BBSR (Ashok): one SLA breached and machine down, one not progressing, one fine, one with an overdue visit.
    add_call(db, 1, sla_due_at=NOW - timedelta(hours=3), is_machine_down=True)
    add_call(db, 2, received_at=NOW - timedelta(days=4), updated_at=NOW - timedelta(days=3))
    add_call(db, 3)
    add_call(db, 4)
    add_visit(db, 4, ASHOK, TODAY - timedelta(days=2))
    add_visit(db, 3, ASHOK, TODAY)
    # Waiting for parts is not "not progressing".
    add_call(
        db, 5, current_status="Awaiting parts", received_at=NOW - timedelta(days=9), updated_at=NOW - timedelta(days=9)
    )
    # CTC: unassigned for 6 hours (late), and one only 2 hours old (fine).
    add_call(db, 6, branch_id=CTC, assigned_engineer_id=None, received_at=NOW - timedelta(hours=6))
    add_call(db, 7, branch_id=CTC, assigned_engineer_id=None, received_at=NOW - timedelta(hours=2))
    # December's finished calls: Ashok one within SLA, Bina one late and one reopened.
    add_call(
        db,
        8,
        current_status="Completed",
        received_at=datetime(2026, 12, 1, 8),
        completed_at=datetime(2026, 12, 1, 18),
        sla_due_at=datetime(2026, 12, 2, 8),
    )
    add_call(
        db,
        9,
        branch_id=CTC,
        assigned_engineer_id=BINA,
        current_status="Closed",
        received_at=datetime(2026, 12, 3, 8),
        closed_at=datetime(2026, 12, 5, 8),
        sla_due_at=datetime(2026, 12, 4, 8),
        last_reopened_at=datetime(2026, 12, 4, 9),
    )
    add_call(db, 10, current_status="Completed", received_at=datetime(2026, 11, 3), completed_at=datetime(2026, 11, 4))
    return db


def test_totals_count_each_problem_and_the_months_finished_calls(calls: Engine) -> None:
    body = fetch(calls)
    assert body["scope"] == "all" and body["month"] == "2026-12"
    totals = body["totals"]
    assert {k: totals[k] for k in ("openCalls", "machineDown", "slaBreached", "notAssigned")} == {
        "openCalls": 7,
        "machineDown": 1,
        "slaBreached": 1,
        "notAssigned": 1,
    }
    assert (totals["visitOverdue"], totals["notProgressing"], totals["problemCalls"]) == (1, 1, 4)
    assert (totals["completed"], totals["completedWithSla"], totals["completedInSla"]) == (2, 2, 1)
    assert totals["slaMetPercent"] == 50
    assert totals["averageCloseHours"] == 29.0  # 10 h and 48 h
    assert totals["reopened"] == 1
    assert len(body["rules"]) == 4


def test_branches_with_region_and_engineers_worst_first(calls: Engine) -> None:
    body = fetch(calls)
    branches = {b["branchName"]: b for b in body["branches"]}
    assert [b["branchName"] for b in body["branches"]] == ["Bhubaneswar", "Cuttack"]
    assert branches["Bhubaneswar"]["regionName"] == "East" and branches["Cuttack"]["regionName"] is None
    assert branches["Bhubaneswar"]["problemCalls"] == 3 and branches["Cuttack"]["notAssigned"] == 1
    assert branches["Cuttack"]["slaMetPercent"] == 0

    engineers = {e["name"]: e for e in body["engineers"]}
    assert [e["name"] for e in body["engineers"]] == ["Ashok Das", "Bina Das"]
    ashok = engineers["Ashok Das"]
    assert (ashok["openCalls"], ashok["problemCalls"], ashok["visitsToday"], ashok["branchName"]) == (
        5,
        3,
        1,
        "Bhubaneswar",
    )
    assert (engineers["Bina Das"]["completed"], engineers["Bina Das"]["reopened"]) == (1, 1)


def test_problem_calls_list_machine_down_and_breached_first(calls: Engine) -> None:
    problems = fetch(calls)["problems"]
    assert [(p["callNo"], p["problems"]) for p in problems] == [
        ("SC-0001", ["SLA breached"]),
        ("SC-0002", ["Not progressing"]),
        ("SC-0006", ["Not assigned"]),
        ("SC-0004", ["Visit overdue"]),
    ]
    first = problems[0]
    assert first["isMachineDown"] and first["branchName"] == "Bhubaneswar" and first["engineerName"] == "Ashok Das"
    assert problems[2]["engineerId"] is None
    assert problems[3]["plannedVisitDate"] == (TODAY - timedelta(days=2)).isoformat()


def test_selected_branch_and_month(calls: Engine) -> None:
    for client in client_for(calls, MANAGER):
        body = client.get(URL, params={"month": "2026-11"}, headers={"X-Branch-Id": str(BBSR)}).json()
    assert [b["branchName"] for b in body["branches"]] == ["Bhubaneswar"]
    assert body["totals"]["completed"] == 1 and body["totals"]["reopened"] == 0


def test_team_lead_sees_their_team_and_unassigned_calls(calls: Engine) -> None:
    body = fetch(calls, {"svc.call.view.team"}, employee_id=LEAD)
    assert body["scope"] == "team"
    assert [e["name"] for e in body["engineers"]] == ["Ashok Das"]
    assert {p["callNo"] for p in body["problems"]} == {"SC-0001", "SC-0002", "SC-0004", "SC-0006"}
    assert body["totals"]["completed"] == 1  # Bina's call is not the team's


def test_needs_a_call_view_permission(calls: Engine) -> None:
    for client in client_for(calls, {"svc.call.view.assigned"}):
        assert client.get(URL).status_code == 403
    for client in client_for(calls, MANAGER):
        assert client.get(URL, params={"month": "2026-13"}).status_code == 422
