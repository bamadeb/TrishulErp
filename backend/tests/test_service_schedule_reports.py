"""Planned services (phase 5): reminders, the ASC-ending alert, the report, the month view, Excel, Maintenance due."""

import datetime as dt
import importlib.util
import io
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import Engine, event, select, update
from sqlalchemy.dialects import mssql
from sqlalchemy.orm import Session

from trishul_api.auth import RequestScope
from trishul_api.config import Settings
from trishul_api.db.models import Alert, AlertRecipient, Customer, MachineUnit, PlannedService, ServiceContract
from trishul_api.modules.alerts.catalogue import CATALOGUE
from trishul_api.modules.alerts.engine import AlertEngine
from trishul_api.modules.service.machines.maintenance import Maintenance
from trishul_api.modules.service.scheduling.reminders import reminder
from trishul_api.modules.service.scheduling.repository import ScheduleRepository
from trishul_api.modules.service.scheduling.schemas import PlannedServiceFilter

from . import test_service_schedule_api as schedule
from .conftest import make_user
from .sqlite_db import insert_row
from .test_service_schedule_api import (
    ANGUL,
    BRAND,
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
    db,  # noqa: F401 - fixture
    make_client,
    ok,
)
from .test_service_scheduling import migration  # noqa: F401 - fixture

VERSIONS = Path(__file__).parents[1] / "migrations" / "versions"
NOW = dt.datetime.combine(TODAY, dt.time(6, 0))  # 11:30 in India, the same day
TEAM_LEAD, ASC_MANAGER = 1, 2
LEAD_ANGUL, LEAD_JEYPORE, MANAGER, ENGINEER_USER, HELPER_USER = 10, 11, 12, 13, 14


@pytest.fixture(autouse=True)
def tables(monkeypatch: pytest.MonkeyPatch) -> None:
    extra = [
        "core.role", "core.user_role", "core.user_principal_access", "core.alert_rule", "core.alert_rule_recipient",
        "core.alert", "core.alert_recipient", "svc.sla_event", "svc.call_assignment", "svc.service_visit",
        "core.machine_meter_reading",
    ]  # fmt: skip
    monkeypatch.setattr(schedule, "TABLES", [*dict.fromkeys([*schedule.TABLES, *extra])])


def add_service(db: Engine, service_id: int, days: int | None, **values: Any) -> int:  # noqa: F811
    row = {
        "machine_unit_id": MACHINE, "source": "Warranty", "status": "Upcoming", "branch_id": ANGUL,
        "engineer_employee_id": ENGINEER, "changed_by_hand": False,
        "due_date": TODAY + dt.timedelta(days=days) if days is not None else None,
    } | values  # fmt: skip
    insert_row(db, "svc.planned_service", id=service_id, **row)
    return service_id


@pytest.fixture
def rule(tables: None, db: Engine) -> Engine:  # noqa: F811
    """Two Team Leads, an ASC Manager and two engineers with logins, and the rule as migration 0114 adds it."""
    spec = importlib.util.spec_from_file_location("reminders", VERSIONS / "20261231_0114_service_reminders.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for role_id, code in ((TEAM_LEAD, "TEAM_LEAD"), (ASC_MANAGER, "ASC_MANAGER")):
        assert code in module.ROLES
        insert_row(db, "core.role", id=role_id, code=code, name=code)
    for user_id, role_id, branch, employee in (
        (LEAD_ANGUL, TEAM_LEAD, ANGUL, None), (LEAD_JEYPORE, TEAM_LEAD, JEYPORE, None),
        (MANAGER, ASC_MANAGER, None, None),
        (ENGINEER_USER, None, None, ENGINEER), (HELPER_USER, None, None, OTHER_ENGINEER),
    ):  # fmt: skip
        insert_row(db, "core.app_user", id=user_id, username=f"u{user_id}", cognito_sub=f"s{user_id}",
                   employee_id=employee, is_locked=False)  # fmt: skip
        insert_row(db, "core.user_principal_access", app_user_id=user_id, principal_id=BRAND)
        if role_id is not None:
            insert_row(db, "core.user_role", app_user_id=user_id, role_id=role_id, branch_id=branch)
    assert CATALOGUE[module.ALERT_TYPE].entity_type == module.ENTITY_TYPE
    add_rule(db, module.ALERT_TYPE, json.loads(module.PARAMETERS))
    return db


def add_rule(db: Engine, alert_type: str, parameters: dict[str, Any], rule_id: int = 1) -> None:  # noqa: F811
    insert_row(db, "core.alert_rule", id=rule_id, company_id=COMPANY, code=alert_type, name=alert_type,
               alert_type=alert_type, severity="Warning", parameters=json.dumps(parameters),
               reraise_policy="After resolution", cooldown_minutes=0)  # fmt: skip
    insert_row(db, "core.alert_rule_recipient", alert_rule_id=rule_id, channel="In-app",
               recipient_type="Assigned engineer")  # fmt: skip
    for role_id in (TEAM_LEAD, ASC_MANAGER):
        insert_row(db, "core.alert_rule_recipient", alert_rule_id=rule_id, channel="In-app", recipient_type="Role",
                   role_id=role_id)  # fmt: skip


def run(db: Engine, days: int = 0) -> tuple[int, int]:  # noqa: F811
    with Session(db) as session:
        summary = AlertEngine(session, NOW + dt.timedelta(days=days)).run_scheduled()
    assert all(r.error is None for r in summary.rules), summary.rules
    return summary.raised, summary.resolved


def open_alerts(db: Engine) -> list[Alert]:  # noqa: F811
    with Session(db) as session:
        return list(session.scalars(select(Alert).where(Alert.status != "Resolved").order_by(Alert.id)))


def told(db: Engine, alert: Alert) -> set[int]:  # noqa: F811
    with Session(db) as session:
        return set(session.scalars(select(AlertRecipient.app_user_id).where(AlertRecipient.alert_id == alert.id)))


# ------------------------------------------------------------------------------------------------ reminders


def test_reminders_before_on_the_date_and_every_week_while_overdue(rule: Engine) -> None:
    add_service(rule, 1, 16)
    assert run(rule) == (0, 0)
    assert run(rule, 1) == (1, 0)  # 15 days before
    assert run(rule, 9) == (0, 0)
    seen = []
    for days in range(10, 32):
        raised, resolved = run(rule, days)
        assert raised == resolved  # one open alert at a time
        if raised:
            (alert,) = open_alerts(rule)
            seen.append((days, alert.title.split(":")[0]))
    due = f"{TODAY + dt.timedelta(days=16):%d %b %Y}"
    assert seen == [(16, f"Service due on {due}"), (23, f"Service overdue since {due}"),
                    (30, f"Service overdue since {due}")]  # fmt: skip


def test_who_is_reminded(rule: Engine) -> None:
    # A call with the same number as the service has a second engineer: that engineer is not told about the service.
    insert_row(rule, "svc.call_assignment", service_call_id=1, engineer_employee_id=OTHER_ENGINEER,
               assignment_type="Support", assigned_by_user_id=LEAD_ANGUL, is_current=True)  # fmt: skip
    add_service(rule, 1, 3)
    add_service(rule, 2, 3, machine_unit_id=OTHER_MACHINE, branch_id=JEYPORE, engineer_employee_id=None)
    assert run(rule) == (2, 0)
    first, second = open_alerts(rule)
    assert told(rule, first) == {LEAD_ANGUL, MANAGER, ENGINEER_USER}
    assert told(rule, second) == {LEAD_JEYPORE, MANAGER}
    assert (first.entity_type, first.entity_id) == ("svc.planned_service", 1)
    assert "No engineer is planned." in second.message and "No engineer" not in first.message


def test_only_open_services_of_the_schedule_are_reminded(rule: Engine) -> None:
    for number, status in enumerate(("Done", "Skipped", "Cancelled", "Call raised"), start=1):
        add_service(rule, number, -2, status=status)
    add_service(rule, 5, -2, source="Model")
    add_service(rule, 6, 2, is_active=False)
    assert run(rule) == (0, 0)


def test_a_rule_reminds_of_its_own_company_only(rule: Engine) -> None:
    add_service(rule, 1, 3)
    with rule.begin() as c:
        c.execute(update(Customer).values(company_id=COMPANY + 1))
    assert run(rule) == (0, 0)


def test_moving_or_finishing_a_service_ends_the_reminder(rule: Engine) -> None:
    add_service(rule, 1, 3)
    add_service(rule, 2, 4)
    assert run(rule) == (2, 0)
    with rule.begin() as c:
        c.execute(update(PlannedService).where(PlannedService.id == 1).values(due_date=TODAY + dt.timedelta(days=8)))
        c.execute(update(PlannedService).where(PlannedService.id == 2).values(status="Call raised"))
    assert run(rule) == (1, 2)  # the new date is a new reminder
    with rule.begin() as c:
        c.execute(update(PlannedService).where(PlannedService.id == 2).values(status="Upcoming"))
    assert run(rule) == (1, 0)  # its call was cancelled


def test_a_service_due_by_hours(rule: Engine) -> None:
    insert_row(rule, "svc.service_schedule_template", id=1, machine_model_id=1, service_name="500 Hr", due_at_hmr=500,
               tolerance_hmr=25)  # fmt: skip
    add_service(rule, 1, None, due_hmr=500, schedule_template_id=1)
    titles = []
    for reading in (300, 480, 510, 530):
        with rule.begin() as c:
            c.execute(update(MachineUnit).where(MachineUnit.id == MACHINE).values(current_hmr=reading))
        run(rule)
        titles.append([a.title for a in open_alerts(rule)])
    near, late = ["Service due by hours: S200-1"], ["Service overdue by hours: S200-1"]
    assert titles == [[], near, near, late]
    (alert,) = open_alerts(rule)
    assert alert.message == "EX 200 S200-1 of Prakash Sahu: 500 Hr, due at 500 h (now 530 h)."


def test_the_week_starts_on_the_date_itself() -> None:
    due = TODAY - dt.timedelta(days=6)
    assert reminder(due, False, False, TODAY, 7)[0] == "due:0"
    assert reminder(due - dt.timedelta(days=1), False, False, TODAY, 7)[0] == "due:1"


def test_an_asc_that_ends_is_announced_to_its_branch(rule: Engine) -> None:
    add_rule(rule, "MACHINE_COVERAGE_EXPIRY", {"daysBefore": 30, "coverage": ["AMC"]}, rule_id=2)
    end = TODAY + dt.timedelta(days=20)
    add_asc(rule, 1, end_date=end)
    add_asc(rule, 2, OTHER_MACHINE, JEYPORE, end_date=end)  # renewed
    add_asc(rule, 3, OTHER_MACHINE, JEYPORE, start_date=end, renewed_from_contract_id=2)
    add_asc(rule, 4, end_date=end, status="Cancelled")
    assert run(rule) == (1, 0)
    (alert,) = open_alerts(rule)
    assert alert.title == "ASC ending: ASC-1"
    assert told(rule, alert) == {LEAD_ANGUL, MANAGER}
    with rule.begin() as c:
        c.execute(update(ServiceContract).where(ServiceContract.id == 3).values(status="Cancelled"))
    assert run(rule) == (1, 0)


# ------------------------------------------------------------------------------------------- Maintenance due


def test_maintenance_due_leaves_planned_machines_to_the_schedule(db: Engine) -> None:  # noqa: F811
    insert_row(db, "svc.service_schedule_template", id=1, machine_model_id=1, service_name="First", due_after_days=30)
    with db.begin() as c:
        c.execute(update(MachineUnit).values(commissioning_date=TODAY - dt.timedelta(days=25)))
    add_service(db, 1, 5, schedule_template_id=1)

    def due() -> list[int]:
        with Session(db) as session:
            return [i.machine_id for i in Maintenance(session, 1, TODAY).due(RequestScope(None, None))]

    assert due() == [OTHER_MACHINE]
    with db.begin() as c:
        c.execute(update(PlannedService).values(status="Cancelled"))
    assert sorted(due()) == [MACHINE, OTHER_MACHINE]


# --------------------------------------------------------------------------------- report, month view, Excel


@pytest.fixture
def client(tables: None, settings: Settings, db: Engine) -> Iterator[TestClient]:  # noqa: F811
    """January 2026 (long past): 2 done, 1 skipped, 1 overdue in Angul; 1 with a call and 1 overdue in Jeypore."""
    january = {"due_date": dt.date(2026, 1, 10)}
    other = {"machine_unit_id": OTHER_MACHINE, "branch_id": JEYPORE, "engineer_employee_id": None, "source": "ASC"}
    add_asc(db, 1, OTHER_MACHINE, JEYPORE, start_date=dt.date(2026, 1, 1))
    for number, values in enumerate(
        (
            january | {"status": "Done"}, {"due_date": dt.date(2026, 1, 31), "status": "Done"},
            january | {"status": "Skipped"}, january, january | {"status": "Cancelled"},
            january | other | {"status": "Call raised", "period_no": 1, "service_contract_id": 1},
            other | {"due_date": dt.date(2026, 1, 20), "period_no": 2, "service_contract_id": 1},
            {"due_date": dt.date(2026, 2, 1)}, {"due_date": None, "due_hmr": 500},
        ), start=1,
    ):  # fmt: skip
        add_service(db, number, None, **values)
    with make_client(settings, db, MANAGE) as test_client:
        yield test_client


JANUARY = {"dueFrom": "2026-01-01", "dueTo": "2026-01-31"}


def figures(row: dict[str, Any]) -> tuple[Any, ...]:
    return tuple(
        row[k] for k in ("scheduled", "completed", "pending", "overdue", "skipped", "callRaised", "completedPercent")
    )


def test_report(client: TestClient) -> None:
    report = ok(client.get(f"{URL}/report", params=JANUARY))
    assert figures(report["totals"]) == (6, 2, 1, 2, 1, 1, 40)
    assert [(r["name"], figures(r)) for r in report["byBranch"]] == [
        ("Jeypore", (2, 0, 1, 1, 0, 1, 0)), ("Angul", (4, 2, 0, 1, 1, 0, 67))]  # fmt: skip
    assert [r["name"] for r in report["byEngineer"]] == ["No engineer", "Bidya Jena"]
    assert {r["name"]: r["scheduled"] for r in report["bySource"]} == {"ASC contract": 2, "Warranty": 4}
    assert [(r["name"], r["scheduled"]) for r in report["byMonth"]] == [("Jan 2026", 6)]
    assert report["withoutDate"] == 1
    longer = ok(client.get(f"{URL}/report", params=JANUARY | {"dueTo": "2026-02-28", "branchId": ANGUL}))
    assert [(r["name"], r["scheduled"]) for r in longer["byMonth"]] == [("Jan 2026", 4), ("Feb 2026", 1)]


def test_report_period(client: TestClient) -> None:
    first = TODAY.replace(day=1)
    report = ok(client.get(f"{URL}/report"))
    assert report["dueFrom"] == str(first) and report["dueTo"][:7] == str(first)[:7]
    assert figures(report["totals"]) == (0, 0, 0, 0, 0, 0, None)
    past = ok(client.get(f"{URL}/report", params={"dueTo": "2026-01-31"}))
    assert (past["dueFrom"], past["dueTo"]) == ("2026-01-31", "2026-01-31")
    refused = client.get(f"{URL}/report", params={"dueFrom": "2026-02-01", "dueTo": "2026-01-01"})
    assert refused.status_code == 400 and "dueTo" in refused.json()["errors"]


def test_month_view(client: TestClient) -> None:
    month = ok(client.get(f"{URL}/calendar", params={"month": "2026-01"}))
    keys = ("day", "overdue", "due", "upcoming", "callRaised", "done", "skipped")
    assert [tuple(d[k] for k in keys) for d in month["days"]] == [
        ("2026-01-10", 1, 0, 0, 1, 1, 1),
        ("2026-01-20", 1, 0, 0, 0, 0, 0),
        ("2026-01-31", 0, 0, 0, 0, 1, 0),
    ]
    assert len(ok(client.get(f"{URL}/calendar", params={"month": "2026-01", "source": "ASC"}))["days"]) == 2
    for wrong in ("2026-13", "2026-1", "x"):
        assert client.get(f"{URL}/calendar", params={"month": wrong}).status_code == 422


def test_excel(client: TestClient, db: Engine) -> None:  # noqa: F811
    with db.begin() as c:
        c.execute(update(MachineUnit).where(MachineUnit.id == MACHINE).values(serial_number="=1+1"))
    response = client.get(f"{URL}/export", params=JANUARY)
    assert response.status_code == 200 and "planned-services.xlsx" in response.headers["content-disposition"]
    book = load_workbook(io.BytesIO(response.content))
    rows = list(book["Services"].iter_rows(values_only=True))
    assert rows[0][:4] == ("Due date", "Due hours", "First planned", "Serial no")
    assert len(rows) == 8  # the list has the cancelled one too
    assert book["Services"]["D2"].value == "=1+1" and book["Services"]["D2"].data_type == "s"
    summary = list(book["Summary"].iter_rows(values_only=True))
    assert summary[1][:5] == ("Jeypore", 2, 0, 1, 1) and summary[3][:5] == ("Total", 6, 2, 1, 2)
    overdue = client.get(f"{URL}/export", params={"status": "Overdue"})
    assert len(list(load_workbook(io.BytesIO(overdue.content))["Services"].iter_rows())) == 4


def test_everyone_gets_their_own_figures(client: TestClient, settings: Settings, db: Engine) -> None:  # noqa: F811
    lead = make_client(settings, db, MANAGE, id=2, branch_ids=frozenset({ANGUL}))
    assert ok(lead.get(f"{URL}/report", params=JANUARY))["totals"]["scheduled"] == 4
    engineer = make_client(settings, db, {"svc.schedule.view", "svc.call.view.assigned"}, id=3, employee_id=ENGINEER)
    assert ok(engineer.get(f"{URL}/report", params=JANUARY))["totals"]["scheduled"] == 4
    assert len(ok(engineer.get(f"{URL}/calendar", params={"month": "2026-01"}))["days"]) == 2
    nobody = make_client(settings, db, {"svc.contract.view"}, id=4)
    for path in ("report", "calendar?month=2026-01", "export"):
        assert nobody.get(f"{URL}/{path}").status_code == 403


def test_one_service_from_its_alert(client: TestClient) -> None:
    page = ok(client.get(URL, params={"serviceId": 7, "status": "all"}))
    assert [r["id"] for r in page["items"]] == [7]


def test_sql_server_can_group_the_figures(client: TestClient, db: Engine) -> None:  # noqa: F811
    """SQLite accepts a parameter inside GROUP BY; SQL Server does not."""
    statements: list[Any] = []

    def keep(_c: Any, element: Any, *_: Any) -> None:
        statements.append(element)

    event.listen(db, "before_execute", keep)
    with Session(db) as session:
        repo, actor = ScheduleRepository(session, TODAY), make_user(permissions=frozenset(MANAGE))
        repo.tallies(actor, RequestScope(None, None), PlannedServiceFilter())
        repo.per_day(actor, RequestScope(None, None), PlannedServiceFilter())
    event.remove(db, "before_execute", keep)
    grouped = [
        str(s.compile(dialect=mssql.dialect())).rsplit("GROUP BY", 1) for s in statements if "GROUP BY" in str(s)
    ]  # type: ignore[no-untyped-call]
    assert len(grouped) == 2
    assert all(":" not in tail and "%(" not in tail and "?" not in tail for _, tail in grouped)
