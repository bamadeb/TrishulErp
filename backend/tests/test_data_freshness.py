"""Data freshness (GET /rpt/data-freshness): stale service calls, leads, deals and follow-ups with who last updated
them and who is responsible, plus feed health (jobs service, biometric devices, trip GPS). SQLite."""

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
from trishul_api.modules.rpt import freshness

from .conftest import make_user
from .sqlite_db import insert_row, sqlite_engine

TABLES = [
    "core.company",
    "core.branch",
    "core.principal",
    "core.customer",
    "core.employee",
    "core.app_user",
    "svc.service_call",
    "svc.call_status_log",
    "svc.call_assignment",
    "svc.service_visit",
    "pre.lead_source",
    "pre.lead",
    "pre.sop_stage",
    "pre.opportunity",
    "pre.sales_activity",
    "pre.pipeline_snapshot",
    "core.alert_rule",
    "hr.biometric_device",
    "trk.trackable_activity",
    "trk.trip",
    "trk.trip_gps_point",
]

NOW = datetime(2026, 12, 21, 12, 0)
COMPANY, BBSR, CTC, HITACHI = 1, 1, 2, 1
ENGINEER, SALES, OTHER_SALES = 300, 400, 401
EDITOR_USER = 20
CUSTOMER = 100
URL = "/api/v1/rpt/data-freshness"

SERVICE_MANAGER = {"svc.call.view"}
TEAM_LEAD = {"svc.call.view.team", "core.alert.rule.view"}
SALES_MANAGER = {"pre.lead.view.team", "pre.opportunity.view.team", "pre.activity.view.team"}
ADMIN_FEEDS = {"core.alert.rule.view", "hr.biometric.view", "trk.trip.view.team"}


@pytest.fixture
def db() -> Engine:
    engine = sqlite_engine(TABLES)
    insert_row(engine, "core.company", id=COMPANY, code="TRISHUL", legal_name="Trishul", trade_name="Trishul")
    insert_row(engine, "core.branch", id=BBSR, company_id=COMPANY, code="BBSR", name="Bhubaneswar")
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
    for employee_id, first, last in (
        (ENGINEER, "Satyajit", "Tung"),
        (SALES, "Anita", "Das"),
        (OTHER_SALES, "Ravi", "K"),
    ):
        insert_row(
            engine,
            "core.employee",
            id=employee_id,
            company_id=COMPANY,
            branch_id=BBSR,
            employee_code=f"E{employee_id}",
            first_name=first,
            last_name=last,
        )
    insert_row(engine, "core.app_user", id=EDITOR_USER, username="back.office", cognito_sub="sub-bo")
    insert_row(engine, "pre.lead_source", id=1, code="WALKIN", name="Walk-in")
    insert_row(engine, "pre.sop_stage", id=1, sequence=1, code="DEMO", name="Demo", expected_days=5)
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
        "assigned_engineer_id": ENGINEER,
        "received_at": NOW - timedelta(hours=1),
        "received_by_user_id": EDITOR_USER,
        "complaint_description": "Engine not starting",
        "caller_phone": "9876543210",
        "is_machine_down": False,
    } | values
    return insert_row(db, "svc.service_call", **row)


def add_lead(db: Engine, lead_id: int, **values: Any) -> int:
    row = {
        "id": lead_id,
        "lead_no": f"LD-{lead_id:04d}",
        "branch_id": BBSR,
        "principal_id": HITACHI,
        "lead_source_id": 1,
        "prospect_name": "Mohan Rout",
        "phone": "9876500000",
        "status": "New",
        "assigned_to_employee_id": SALES,
        "created_at": NOW - timedelta(hours=1),
    } | values
    return insert_row(db, "pre.lead", **row)


def add_deal(db: Engine, deal_id: int, **values: Any) -> int:
    row = {
        "id": deal_id,
        "opportunity_no": f"OP-{deal_id:04d}",
        "principal_id": HITACHI,
        "branch_id": BBSR,
        "customer_id": CUSTOMER,
        "salesperson_employee_id": SALES,
        "status": "Open",
        "created_at": NOW - timedelta(hours=1),
    } | values
    return insert_row(db, "pre.opportunity", **row)


def add_activity(db: Engine, **values: Any) -> int:
    row = {"employee_id": SALES, "activity_type": "Call", "created_at": NOW - timedelta(days=1)} | values
    return insert_row(db, "pre.sales_activity", **row)


@pytest.fixture(autouse=True)
def frozen_now(monkeypatch: pytest.MonkeyPatch) -> None:
    import trishul_api.modules.rpt.router as router

    monkeypatch.setattr(router, "_utc_now", lambda: NOW)


def client_for(db: Engine, permissions: set[str], **user: Any) -> Iterator[TestClient]:
    settings = Settings(environment="test", auth_mode="dev", dev_username="tester", _env_file=None)
    app = create_app(settings, engine=db)
    api = app.state.api_v1
    actor = make_user(
        id=user.pop("id", 7),
        employee_id=user.pop("employee_id", None),
        roles=user.pop("roles", frozenset({"ADMIN"})),
        permissions=frozenset(permissions),
        default_branch_id=user.pop("default_branch_id", None),
        branch_ids=user.pop("branch_ids", None),
        principal_ids=None,
    )
    api.dependency_overrides[get_current_user] = lambda: actor

    def session() -> Iterator[Session]:
        with Session(db) as s:
            yield s

    api.dependency_overrides[get_db] = session
    with TestClient(app, raise_server_exceptions=True) as client:
        yield client


def fetch(db: Engine, permissions: set[str], **user: Any) -> dict[str, Any]:
    for client in client_for(db, permissions, **user):
        response = client.get(URL)
        assert response.status_code == 200, response.text
        body: dict[str, Any] = response.json()
        return body
    raise AssertionError("unreachable")


def by_check(body: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for record in body["records"]:
        out.setdefault(record["check"], []).append(record)
    return out


def counts(body: dict[str, Any]) -> dict[str, int]:
    return {c["code"]: c["count"] for c in body["checks"]}


# ------------------------------------------------------------------ sections follow permissions


def test_user_without_any_view_permission_gets_empty_sections(db: Engine) -> None:
    add_call(db, 1, received_at=NOW - timedelta(days=10))
    body = fetch(db, set())
    assert body["service"] is False
    assert body["presales"] is False
    assert body["checks"] == []
    assert body["records"] == []
    assert body["feeds"] is None


# ------------------------------------------------------------------ service


def test_service_calls_flagged_by_rule_with_last_editor_and_responsible(db: Engine) -> None:
    add_call(db, 1, assigned_engineer_id=None, received_at=NOW - timedelta(hours=5))  # unassigned
    add_call(db, 2, assigned_engineer_id=None, received_at=NOW - timedelta(hours=2))  # unassigned, not yet late
    add_call(
        db,
        3,
        received_at=NOW - timedelta(days=4),
        updated_at=NOW - timedelta(days=3),
        updated_by_user_id=EDITOR_USER,
    )  # no progress for 3 days
    add_call(db, 4, received_at=NOW - timedelta(days=4))
    insert_row(db, "svc.call_status_log", service_call_id=4, to_status="Assigned", changed_at=NOW - timedelta(hours=3))
    add_call(db, 5, current_status="Awaiting parts", received_at=NOW - timedelta(days=20))
    insert_row(
        db, "svc.call_status_log", service_call_id=5, to_status="Awaiting parts", changed_at=NOW - timedelta(days=8)
    )
    add_call(db, 6, current_status="Awaiting parts", received_at=NOW - timedelta(days=20))
    insert_row(
        db, "svc.call_status_log", service_call_id=6, to_status="Awaiting parts", changed_at=NOW - timedelta(days=2)
    )
    add_call(db, 7, current_status="Closed", received_at=NOW - timedelta(days=30))  # finished: never stale

    body = fetch(db, SERVICE_MANAGER)
    found = by_check(body)
    assert body["service"] is True
    assert [r["recordId"] for r in found["SVC_UNASSIGNED"]] == [1]
    assert [r["recordId"] for r in found["SVC_NO_PROGRESS"]] == [3]
    assert [r["recordId"] for r in found["SVC_AWAITING_PARTS"]] == [5]

    unassigned = found["SVC_UNASSIGNED"][0]
    assert unassigned["responsibleName"] is None
    assert unassigned["lastUpdatedBy"] == "back.office"  # who logged it

    stale = found["SVC_NO_PROGRESS"][0]
    assert stale["responsibleName"] == "Satyajit Tung"
    assert stale["lastUpdatedBy"] == "back.office"
    assert stale["idleHours"] == 72
    assert stale["branchName"] == "Bhubaneswar"

    check = {c["code"]: c for c in body["checks"]}
    assert check["SVC_UNASSIGNED"]["unowned"] == 1
    assert check["SVC_NO_PROGRESS"]["unowned"] == 0
    # Longest idle first.
    assert body["records"][0]["recordId"] == 5


def test_service_follows_selected_branch(db: Engine) -> None:
    add_call(db, 1, assigned_engineer_id=None, received_at=NOW - timedelta(days=1))
    add_call(db, 2, branch_id=CTC, assigned_engineer_id=None, received_at=NOW - timedelta(days=1))
    body = fetch(db, SERVICE_MANAGER, default_branch_id=CTC, branch_ids=frozenset({BBSR, CTC}))
    assert [r["recordId"] for r in body["records"]] == [2]


def test_engineer_sees_only_own_calls(db: Engine) -> None:
    add_call(db, 1, received_at=NOW - timedelta(days=4))
    add_call(db, 2, assigned_engineer_id=SALES, received_at=NOW - timedelta(days=4))
    body = fetch(db, {"svc.call.view.assigned"}, employee_id=ENGINEER)
    assert [r["recordId"] for r in body["records"]] == [1]


# ------------------------------------------------------------------ pre-sales


def test_leads_not_contacted_and_idle(db: Engine) -> None:
    add_lead(db, 1, created_at=NOW - timedelta(days=3))  # new, never contacted
    add_lead(db, 2, created_at=NOW - timedelta(days=1))  # new, still in time
    add_lead(db, 3, status="Contacted", created_at=NOW - timedelta(days=30))
    add_activity(db, lead_id=3, ended_at=NOW - timedelta(days=20))  # idle 20 days
    add_lead(db, 4, status="Contacted", created_at=NOW - timedelta(days=30))
    add_activity(db, lead_id=4, ended_at=NOW - timedelta(days=2))  # active
    add_lead(db, 5, status="Lost", created_at=NOW - timedelta(days=60))  # closed: ignored
    add_lead(db, 6, assigned_to_employee_id=None, created_at=NOW - timedelta(days=5))

    body = fetch(db, SALES_MANAGER)
    found = by_check(body)
    assert body["presales"] is True
    assert sorted(r["recordId"] for r in found["PRE_LEAD_NOT_CONTACTED"]) == [1, 6]
    assert [r["recordId"] for r in found["PRE_LEAD_IDLE"]] == [3]
    assert found["PRE_LEAD_IDLE"][0]["responsibleName"] == "Anita Das"
    assert {c["code"]: c["unowned"] for c in body["checks"]}["PRE_LEAD_NOT_CONTACTED"] == 1


def test_salesperson_sees_only_own_leads(db: Engine) -> None:
    add_lead(db, 1, created_at=NOW - timedelta(days=3))
    add_lead(db, 2, created_at=NOW - timedelta(days=3), assigned_to_employee_id=OTHER_SALES)
    body = fetch(db, {"pre.lead.view"}, employee_id=SALES)
    assert [r["recordId"] for r in body["records"]] == [1]
    assert [c["code"] for c in body["checks"]] == ["PRE_LEAD_NOT_CONTACTED", "PRE_LEAD_IDLE"]


def test_deals_idle_stage_late_and_close_passed(db: Engine) -> None:
    add_deal(
        db,
        1,
        created_at=NOW - timedelta(days=40),
        current_sop_stage_id=1,
        stage_entered_at=NOW - timedelta(days=20),
        expected_close_date=date(2026, 12, 1),
    )  # all three
    add_deal(
        db,
        2,
        created_at=NOW - timedelta(days=40),
        current_sop_stage_id=1,
        stage_entered_at=NOW - timedelta(days=2),
    )  # fine
    add_deal(db, 3, created_at=NOW - timedelta(days=40), status="Won")  # closed
    body = fetch(db, SALES_MANAGER)
    c = counts(body)
    assert (c["PRE_DEAL_IDLE"], c["PRE_DEAL_STAGE_LATE"], c["PRE_DEAL_CLOSE_PASSED"]) == (1, 1, 1)
    deal = by_check(body)["PRE_DEAL_STAGE_LATE"][0]
    assert deal["recordNo"] == "OP-0001"
    assert deal["status"] == "Open · Demo"
    assert deal["responsibleName"] == "Anita Das"


def test_follow_up_missed_unless_a_later_activity_followed(db: Engine) -> None:
    add_lead(db, 1, status="Contacted", created_at=NOW - timedelta(days=5))
    add_activity(db, lead_id=1, ended_at=NOW - timedelta(days=4), next_follow_up_at=NOW - timedelta(days=3))
    add_lead(db, 2, status="Contacted", created_at=NOW - timedelta(days=5))
    add_activity(db, lead_id=2, ended_at=NOW - timedelta(days=4), next_follow_up_at=NOW - timedelta(days=3))
    add_activity(db, lead_id=2, ended_at=NOW - timedelta(days=2))  # followed up
    body = fetch(db, SALES_MANAGER)
    missed = by_check(body)["PRE_FOLLOW_UP_OVERDUE"]
    assert [(r["recordType"], r["recordId"]) for r in missed] == [("Lead", 1)]
    assert missed[0]["responsibleName"] == "Anita Das"


# ------------------------------------------------------------------ feeds


def test_feeds_jobs_biometric_and_trip_gps(db: Engine) -> None:
    insert_row(
        db,
        "core.alert_rule",
        company_id=COMPANY,
        code="R1",
        name="Rule",
        alert_type="SVC_STATUS_STALE",
        last_run_at=NOW - timedelta(hours=2),
    )
    insert_row(db, "pre.pipeline_snapshot", snapshot_date=date(2026, 12, 20), principal_id=HITACHI, branch_id=BBSR)
    insert_row(
        db, "hr.biometric_device", code="D1", name="Gate", is_sync_enabled=True, last_synced_at=NOW - timedelta(hours=1)
    )
    insert_row(
        db, "hr.biometric_device", code="D2", name="Store", is_sync_enabled=True, last_synced_at=NOW - timedelta(days=4)
    )
    insert_row(db, "hr.biometric_device", code="D3", name="Yard", is_sync_enabled=True, last_synced_at=None)
    insert_row(db, "hr.biometric_device", code="D4", name="Spare", is_sync_enabled=False)
    activity = insert_row(
        db,
        "trk.trackable_activity",
        module_code="SVC",
        source_schema="svc",
        source_table="service_visit",
        source_id=1,
        employee_id=ENGINEER,
        title="SC-0001 Blue Earth Movers",
    )
    trip = insert_row(
        db,
        "trk.trip",
        trackable_activity_id=activity,
        employee_id=ENGINEER,
        trip_type="SERVICE",
        start_at=NOW - timedelta(hours=3),
        start_latitude=20.3,
        start_longitude=85.8,
        status="In progress",
    )
    insert_row(
        db,
        "trk.trip_gps_point",
        trip_id=trip,
        recorded_at=NOW - timedelta(minutes=45),
        latitude=20.3,
        longitude=85.8,
        received_at=NOW - timedelta(minutes=45),
    )

    body = fetch(db, ADMIN_FEEDS)
    feeds = {f["name"]: f for f in body["feeds"]}
    assert feeds["Alert checks"]["health"] == "Silent"
    assert "may have stopped" in feeds["Alert checks"]["detail"]
    assert feeds["Nightly pipeline snapshot"]["health"] == "OK"
    assert feeds["Gate (D1)"]["health"] == "OK"
    assert feeds["Store (D2)"]["health"] == "Silent"
    assert feeds["Yard (D3)"]["health"] == "Never"
    assert feeds["Spare (D4)"]["health"] == "Off"
    gps = feeds["Satyajit Tung"]
    assert gps["source"] == "Trip GPS"
    assert gps["health"] == "Late"
    assert gps["responsible"] == "Satyajit Tung"


def test_jobs_feed_unknown_without_rules(db: Engine) -> None:
    body = fetch(db, {"core.alert.rule.view"})
    feeds = {f["name"]: f for f in body["feeds"]}
    assert feeds["Alert checks"]["health"] == "Unknown"
    assert feeds["Nightly pipeline snapshot"]["health"] == "Never"


def test_service_team_lead_does_not_see_the_jobs_service(db: Engine) -> None:
    body = fetch(db, TEAM_LEAD, roles=frozenset({"TEAM_LEAD"}))
    assert body["service"] is True
    assert body["feeds"] is None


def test_service_team_lead_with_another_role_still_sees_the_jobs_service(db: Engine) -> None:
    body = fetch(db, TEAM_LEAD, roles=frozenset({"TEAM_LEAD", "MANAGEMENT"}))
    assert {f["source"] for f in body["feeds"]} == {"Jobs service"}


def test_records_are_capped(db: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(freshness, "MAX_RECORDS", 2)
    for call_id in (1, 2, 3):
        add_call(db, call_id, assigned_engineer_id=None, received_at=NOW - timedelta(days=call_id))
    body = fetch(db, SERVICE_MANAGER)
    assert [r["recordId"] for r in body["records"]] == [3, 2]
    assert body["recordsTruncated"] is True
    assert counts(body)["SVC_UNASSIGNED"] == 3


def test_own_trip_permission_does_not_show_other_peoples_gps(db: Engine) -> None:
    # trk.trip.manage lets a field user run their own trips; it must not open the team's GPS feed.
    body = fetch(db, {"trk.trip.manage", "svc.call.view.assigned"}, employee_id=ENGINEER)
    assert body["feeds"] is None
