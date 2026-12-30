"""Who may do what in Service, checked in the API so web and mobile get the same answer.

Covers what the screens alone used to enforce, and records reached by their number: another brand's or branch's
machine, contract, plan or SLA rule must be "not found", not just missing from the list.
"""

import datetime as dt
import importlib.util
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from trishul_api.auth import get_current_user
from trishul_api.auth.deps import get_db
from trishul_api.config import Settings
from trishul_api.db import set_audit_context
from trishul_api.main import create_app

from .conftest import make_user
from .sqlite_db import insert_row, sqlite_engine

BRAND, OTHER_BRAND = 1, 2
BRANCH, OTHER_BRANCH = 1, 2
API = "/api/v1"
VERSIONS = Path(__file__).resolve().parents[1] / "migrations" / "versions"


def _migration(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, VERSIONS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _client(settings: Settings, engine: Engine, **user: Any) -> TestClient:
    app = create_app(settings, engine=engine)
    api = app.state.api_v1
    actor = make_user(
        **{"id": 1, "employee_id": None, "branch_ids": None, "principal_ids": None, "roles": frozenset({"X"})} | user
    )
    api.dependency_overrides[get_current_user] = lambda: actor

    def session() -> Iterator[Session]:
        with Session(engine, expire_on_commit=False) as s:
            set_audit_context(s, user_id=actor.id, source="Web", ip_address="127.0.0.1")
            yield s

    api.dependency_overrides[get_db] = session
    return TestClient(app, raise_server_exceptions=False)


# ---------------------------------------------------------------- permissions per role


def _role_after_the_change(role: str) -> frozenset[str]:
    """What the migrations leave a service role with, from what it holds today."""
    today = {
        "SERVICE_ENGINEER": {
            "core.machine.view",
            "svc.call.view.assigned",
            "svc.call.status.update",
            "svc.report.submit",
        },
        "TEAM_LEAD": {
            "core.customer.view",
            "core.machine.manage",
            "core.machine.view",
            "svc.call.assign",
            "svc.call.create",
            "svc.call.view",
            "svc.contract.manage",
            "svc.contract.view",
        },
        "MANAGEMENT": {"core.machine.view", "svc.call.view", "svc.contract.view"},
        "COORDINATOR": set(),
        "ASC_MANAGER": {"svc.call.view", "svc.contract.view", "svc.contract.visit"},
    }
    today["SERVICE_MANAGER"] = set(today["TEAM_LEAD"])
    grants = _migration("20261230_0110_service_access_grants").GRANTS
    removed = _migration("20261230_0111_service_access_tighten").REMOVED
    return frozenset((today[role] | set(grants[role])) - {code for r, code in removed if r == role})


MAY = {
    "set a call's site": ("POST", "/svc/service-calls/1/site"),
    "assign a call": ("PATCH", "/svc/service-calls/1"),
    "log a call": ("POST", "/svc/service-calls"),
    "add a contract": ("POST", "/svc/service-contracts"),
    "renew a contract": ("POST", "/svc/service-contracts/1/renew"),
    "cancel a contract": ("POST", "/svc/service-contracts/1/cancel"),
    "add a plan": ("POST", "/svc/contract-plans"),
    "change a plan": ("PATCH", "/svc/contract-plans/1"),
    "stop a plan": ("POST", "/svc/contract-plans/1/deactivate"),
    "view a contract": ("GET", "/svc/service-contracts/1"),
    "add a machine": ("POST", "/svc/machines"),
    "change a machine": ("PATCH", "/svc/machines/1"),
    "view a machine": ("GET", "/svc/machines/1"),
    "view insurance and loans": ("GET", "/svc/machines/1/cover"),
    "write a report": ("PATCH", "/svc/service-reports/1"),
    "change SLA rules": ("POST", "/svc/sla-rules"),
}
ALLOWED = {
    "SERVICE_ENGINEER": {"set a call's site", "view a machine", "write a report"},
    "TEAM_LEAD": {
        "set a call's site",
        "assign a call",
        "log a call",
        "view a contract",
        "add a machine",
        "view a machine",
        "view insurance and loans",
        "write a report",
    },
    "SERVICE_MANAGER": set(MAY),
    "COORDINATOR": {"set a call's site", "log a call", "view a contract", "view a machine"},
    "ASC_MANAGER": {"add a contract", "renew a contract", "cancel a contract", "view a contract", "view a machine"},
    "MANAGEMENT": {"view a contract", "view a machine", "view insurance and loans"},
}


@pytest.mark.parametrize("platform", ["web", "android"])
@pytest.mark.parametrize("role", list(ALLOWED))
def test_each_role_gets_exactly_its_actions(settings: Settings, role: str, platform: str) -> None:
    """403 is the permission check; anything else means it was passed (the record or body is then judged)."""
    client = _client(settings, sqlite_engine(["core.app_user"]), permissions=_role_after_the_change(role))
    headers = {"X-Client-Platform": platform, "If-Match": '"AAAAAAAAB9E="'}
    allowed = {
        action
        for action, (method, path) in MAY.items()
        if client.request(method, API + path, headers=headers, json=None if method == "GET" else {}).status_code != 403
    }
    assert allowed == ALLOWED[role]


# ---------------------------------------------------------------- records of another brand or branch


@pytest.fixture
def db() -> Engine:
    engine = sqlite_engine(
        [
            "core.company",
            "core.branch",
            "core.principal",
            "core.customer",
            "core.customer_site",
            "core.machine_model",
            "core.machine_unit",
            "core.machine_insurance",
            "core.machine_finance",
            "core.employee",
            "core.app_user",
            "core.audit_log",
            "hr.designation",
            "pre.financer",
            "svc.contract_plan",
            "svc.service_contract",
            "svc.sla_rule",
            "svc.checklist_template",
            "svc.checklist_template_item",
            "core.lookup_type",
            "core.lookup_value",
        ]
    )
    insert_row(engine, "core.app_user", id=1, username="user@trishul.co", cognito_sub="sub-1")
    insert_row(engine, "pre.financer", id=1, code="SBI", name="State Bank", financer_type="Bank")
    for n, code in ((1, "TATA_HITACHI"), (2, "ATLAS_COPCO")):
        insert_row(engine, "core.company", id=n, code=f"C{n}", legal_name=f"Company {n}")
        insert_row(engine, "core.branch", id=n, company_id=n, code=f"B{n}", name=f"Branch {n}")
        insert_row(engine, "core.principal", id=n, code=code, name=code)
        insert_row(engine, "core.customer", id=n, company_id=1, code=f"CU{n}", name=f"Customer {n}",
                   customer_type="Company", primary_phone="9000000000")  # fmt: skip
        insert_row(engine, "core.machine_model", id=n, model_code=f"M{n}", model_name=f"Model {n}",
                   product_line="Excavator", principal_id=n)  # fmt: skip
        insert_row(engine, "core.machine_unit", id=n, serial_number=f"SN-{n}", model_id=n, principal_id=n,
                   customer_id=n, status="Sold")  # fmt: skip
        insert_row(engine, "core.machine_insurance", id=n, machine_unit_id=n, insurer_name="Insurer",
                   end_date=dt.date(2027, 1, 1))  # fmt: skip
        insert_row(engine, "core.machine_finance", id=n, machine_unit_id=n, financer_id=1,
                   end_date=dt.date(2027, 1, 1))  # fmt: skip
        insert_row(engine, "svc.contract_plan", id=n, code=f"P{n}", name=f"Plan {n}", principal_id=n,
                   contract_type="ASC", duration_months=12, covers_labour=True,
                   covers_parts=False, covers_travel=True, service_priority="High")  # fmt: skip
        insert_row(engine, "svc.sla_rule", id=n, company_id=n, principal_id=n, resolution_hours=24,
                   clock_type="Calendar")  # fmt: skip
        insert_row(engine, "svc.checklist_template", id=n, name=f"Checklist {n}", principal_id=n)
    for contract, brand, branch in (
        (1, BRAND, BRANCH),
        (2, OTHER_BRAND, BRANCH),
        (3, BRAND, OTHER_BRANCH),
        (4, BRAND, None),
    ):
        insert_row(engine, "svc.service_contract", id=contract, company_id=1, contract_no=f"ASC-{contract}",
                   principal_id=brand, customer_id=1, contract_type="ASC", start_date=dt.date(2026, 1, 1),
                   end_date=dt.date(2026, 12, 31), status="Active", branch_id=branch)  # fmt: skip
    return engine


@pytest.fixture
def one_brand(settings: Settings, db: Engine) -> TestClient:
    """A Service Manager of one branch and one brand: every permission here, so only the data rules can refuse."""
    return _client(
        settings,
        db,
        permissions=_role_after_the_change("SERVICE_MANAGER") | {"svc.checklist.manage"},
        branch_ids=frozenset({BRANCH}),
        principal_ids=frozenset({BRAND}),
    )


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/svc/machines/{}/cover"),
        ("POST", "/svc/machines/{}/deactivate"),
        ("POST", "/svc/machine-insurance/{}/remove"),
        ("POST", "/svc/machine-finance/{}/remove"),
        ("POST", "/svc/contract-plans/{}/deactivate"),
        ("POST", "/svc/sla-rules/{}/deactivate"),
        ("GET", "/svc/checklist-templates/{}"),
    ],
)
def test_another_brands_record_is_not_found_by_its_number(one_brand: TestClient, method: str, path: str) -> None:
    refused = one_brand.request(method, API + path.format(OTHER_BRAND))
    assert refused.status_code == 404, refused.text
    own = one_brand.request(method, API + path.format(BRAND))
    assert own.status_code != 404 and own.status_code != 403, own.text


@pytest.mark.parametrize("path", ["", "/site-history", "/ownership-history", "/maintenance"])
def test_another_brands_machine_cannot_be_read(one_brand: TestClient, path: str) -> None:
    assert one_brand.get(f"{API}/svc/machines/{OTHER_BRAND}{path}").status_code == 404


@pytest.mark.parametrize("contract", [2, 3, 4], ids=["other brand", "other branch", "no branch"])
def test_contracts_outside_the_users_data_are_not_found(one_brand: TestClient, contract: int) -> None:
    assert one_brand.get(f"{API}/svc/service-contracts/{contract}").status_code == 404
    assert one_brand.post(f"{API}/svc/service-contracts/{contract}/cancel").status_code == 404


def test_lists_without_a_selected_brand_show_only_the_users_brands(one_brand: TestClient) -> None:
    plans = one_brand.get(f"{API}/svc/contract-plans", params={"status": "all"})
    assert [p["id"] for p in plans.json()] == [BRAND]
    assert [t["id"] for t in one_brand.get(f"{API}/svc/checklist-templates").json()] == [BRAND]
    assert [b["id"] for b in one_brand.get(f"{API}/svc/checklist-brands").json()] == [BRAND]
