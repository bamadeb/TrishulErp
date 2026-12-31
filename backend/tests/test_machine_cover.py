"""Insurance and finance on a machine: add, renew, correct, pay off and remove, with each row's status from
today's date, and who may see or change them."""

import datetime as dt
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from trishul_api.config import Settings
from trishul_api.modules.service.machines.cover import finance_status, insurance_status

from .sqlite_db import insert_row, sqlite_engine
from .test_customer_sites import ACTOR_ID, if_match, make_client
from .test_service_call_create import BRANCH, COMPANY, CUSTOMER_ID, MACHINE_ID, PRINCIPAL

TABLES = [
    "core.company",
    "core.system_setting",
    "core.branch",
    "core.principal",
    "core.customer",
    "core.customer_site",
    "core.machine_model",
    "core.machine_unit",
    "core.app_user",
    "core.employee",
    "hr.designation",
    "pre.financer",
    "core.machine_insurance",
    "core.machine_finance",
]
MACHINES = "/api/v1/svc/machines"
SBI, OLD_BANK = 2, 3
TODAY = dt.date.today()

MANAGER = {"core.machine.view", "core.machine.manage"}
VIEWER = {"core.machine.view", "core.machine.cover.view"}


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
    insert_row(engine, "core.app_user", id=ACTOR_ID, username="desk@trishul.co", cognito_sub="sub-desk")
    insert_row(engine, "pre.financer", id=SBI, code="SBI", name="State Bank of India", financer_type="Bank")
    insert_row(engine, "pre.financer", id=OLD_BANK, code="OLD", name="Old Bank", financer_type="Bank", is_active=False)
    return engine


@pytest.fixture
def manager(settings: Settings, db: Engine) -> Iterator[TestClient]:
    with make_client(settings, db, MANAGER) as client:
        yield client


def days(n: int) -> str:
    return (TODAY + dt.timedelta(days=n)).isoformat()


def add_policy(client: TestClient, **changes: Any) -> dict[str, Any]:
    body = {
        "insurerName": "New India Assurance",
        "policyNumber": "P-1",
        "coverType": "Comprehensive",
        "startDate": days(-300),
        "endDate": days(65),
        "insuredValue": "4500000.00",
        "premium": "38000.50",
    } | changes
    response = client.post(f"{MACHINES}/{MACHINE_ID}/insurance", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def add_loan(client: TestClient, **changes: Any) -> dict[str, Any]:
    body = {
        "financerId": SBI,
        "loanAccountNo": "LN-77",
        "loanAmount": "3000000",
        "emiAmount": "98000",
        "startDate": days(-700),
        "endDate": days(20),
    } | changes
    response = client.post(f"{MACHINES}/{MACHINE_ID}/finance", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def test_status_rules() -> None:
    today = dt.date(2026, 12, 21)
    d = dt.date
    assert insurance_status(d(2026, 1, 1), d(2027, 6, 1), today) == "Active"
    assert insurance_status(None, d(2027, 1, 20), today) == "Expiring soon"  # 30 days left
    assert insurance_status(None, d(2027, 1, 21), today) == "Active"  # 31 days left
    assert insurance_status(None, d(2026, 12, 20), today) == "Expired"
    assert insurance_status(d(2027, 1, 1), d(2028, 1, 1), today) == "Upcoming"  # renewal entered early
    assert finance_status(None, d(2027, 1, 10), None, today) == "Ending soon"
    assert finance_status(None, d(2027, 1, 10), d(2026, 12, 1), today) == "Closed"
    assert finance_status(None, d(2026, 11, 1), None, today) == "Ended"
    assert finance_status(None, d(2029, 1, 1), None, today) == "Running"


def test_add_policy_and_renewal_keeps_history(manager: TestClient) -> None:
    first = add_policy(manager)["insurance"]
    assert len(first) == 1
    assert first[0]["status"] == "Active"
    assert first[0]["daysLeft"] == 65
    assert first[0]["insuredValue"] == "4500000.00"

    renewed = add_policy(manager, policyNumber="P-2", startDate=days(66), endDate=days(430))["insurance"]
    assert [p["policyNumber"] for p in renewed] == ["P-2", "P-1"]  # latest first
    assert [p["status"] for p in renewed] == ["Upcoming", "Active"]


def test_correct_and_remove_policy(manager: TestClient) -> None:
    policy = add_policy(manager)["insurance"][0]
    body = {"insurerName": "New India Assurance", "policyNumber": "P-1A", "endDate": days(10)}
    response = manager.put(f"/api/v1/svc/machine-insurance/{policy['id']}", json=body, headers=if_match(policy))
    assert response.status_code == 200, response.text
    fixed = response.json()["insurance"][0]
    assert (fixed["policyNumber"], fixed["status"], fixed["premium"]) == ("P-1A", "Expiring soon", None)

    # (A stale If-Match is refused with 409 on SQL Server; SQLite does not bump the row version.)
    no_version = manager.put(f"/api/v1/svc/machine-insurance/{policy['id']}", json=body)
    assert no_version.status_code == 428

    removed = manager.post(f"/api/v1/svc/machine-insurance/{policy['id']}/remove")
    assert removed.status_code == 200
    assert removed.json()["insurance"] == []
    again = manager.post(f"/api/v1/svc/machine-insurance/{policy['id']}/remove")
    assert again.status_code == 404


def test_policy_dates_must_be_in_order(manager: TestClient) -> None:
    body = {"insurerName": "X", "startDate": days(10), "endDate": days(5)}
    response = manager.post(f"{MACHINES}/{MACHINE_ID}/insurance", json=body)
    assert response.status_code == 400
    assert "startDate" in response.json()["errors"]


def test_loan_from_financer_list_and_paid_off(manager: TestClient) -> None:
    loan = add_loan(manager)["finance"][0]
    assert (loan["financerName"], loan["status"], loan["daysLeft"]) == ("State Bank of India", "Ending soon", 20)

    body = {"financerId": SBI, "loanAccountNo": "LN-77", "endDate": days(20), "closedOn": days(-1)}
    response = manager.put(f"/api/v1/svc/machine-finance/{loan['id']}", json=body, headers=if_match(loan))
    assert response.status_code == 200, response.text
    assert response.json()["finance"][0]["status"] == "Closed"


def test_inactive_or_unknown_financer_refused(manager: TestClient) -> None:
    for financer in (OLD_BANK, 999):
        response = manager.post(f"{MACHINES}/{MACHINE_ID}/finance", json={"financerId": financer, "endDate": days(9)})
        assert response.status_code == 400, response.text
        assert "financerId" in response.json()["errors"]


def test_form_options_list_active_financers(manager: TestClient) -> None:
    response = manager.get(f"{MACHINES}/form-options")
    assert response.status_code == 200, response.text
    assert [f["name"] for f in response.json()["financers"]] == ["State Bank of India"]


def test_viewer_sees_cover_but_cannot_change_it(settings: Settings, db: Engine, manager: TestClient) -> None:
    add_policy(manager)
    add_loan(manager)
    viewer = make_client(settings, db, VIEWER)
    cover = viewer.get(f"{MACHINES}/{MACHINE_ID}/cover")
    assert cover.status_code == 200, cover.text
    assert (len(cover.json()["insurance"]), len(cover.json()["finance"])) == (1, 1)
    refused = viewer.post(f"{MACHINES}/{MACHINE_ID}/insurance", json={"insurerName": "X", "endDate": days(9)})
    assert refused.status_code == 403


def test_unknown_machine(manager: TestClient) -> None:
    assert manager.get(f"{MACHINES}/9999/cover").status_code == 404
    assert manager.post(f"{MACHINES}/9999/insurance", json={"insurerName": "X", "endDate": days(9)}).status_code == 404
