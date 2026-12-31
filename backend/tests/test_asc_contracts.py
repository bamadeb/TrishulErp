"""ASC master: plans, contracts, the register import, and ASC on service calls (route -> SQL, SQLite)."""

import datetime as dt
from collections.abc import Iterator
from decimal import Decimal
from io import BytesIO
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook
from sqlalchemy import Engine, func, select, update
from sqlalchemy.orm import Session

from trishul_api.auth import get_current_user, get_db
from trishul_api.config import Settings
from trishul_api.db import set_audit_context
from trishul_api.db.models import (
    ContractVisit,
    ContractVisitDay,
    Customer,
    MachineModel,
    MachineUnit,
    ServiceCall,
    ServiceContract,
    ServiceVisit,
)
from trishul_api.main import create_app
from trishul_api.modules.service.contracts.service import add_months, plan_end_date
from trishul_api.modules.service.contracts.visit_days import count_visit_day, india_date

from .conftest import make_user
from .sqlite_db import insert_row, sqlite_engine

TABLES = [
    "core.company",
    "core.branch",
    "core.principal",
    "core.customer",
    "core.machine_model",
    "core.machine_unit",
    "svc.machine_engineer",
    "core.machine_ownership",
    "core.customer_site",
    "core.employee",
    "core.lookup_type",
    "core.lookup_value",
    "core.number_series",
    "core.app_user",
    "core.system_setting",
    "core.audit_log",
    "hr.designation",
    "core.team",
    "core.team_member",
    "svc.service_call",
    "svc.service_report",
    "svc.service_part_request",
    "svc.service_visit",
    "trk.trackable_activity_module",
    "trk.trackable_activity",
    "trk.trip_type",
    "trk.trip_status",
    "trk.trip",
    "svc.call_status_log",
    "svc.call_assignment",
    "svc.contract_plan",
    "svc.service_contract",
    "svc.contract_coverage",
    "svc.contract_visit",
    "svc.contract_visit_day",
    "svc.sla_rule",
    "svc.sla_event",
    "core.alert_rule",
    "core.alert_rule_recipient",
    "core.alert",
    "core.alert_recipient",
]

COMPANY, BRANCH, OTHER_BRANCH, PRINCIPAL = 1, 1, 2, 1
CUSTOMER_ID, MACHINE_ID, PLAN_6M, PLAN_12M, ACTOR_ID = 100, 200, 10, 11, 1
URL = "/api/v1/svc/service-contracts"
PLANS = "/api/v1/svc/contract-plans"
MANAGE = {"svc.contract.view", "svc.contract.manage", "svc.contract.plan.manage", "svc.contract.import"}
TODAY = dt.date.today()


@pytest.fixture
def db() -> Engine:
    engine = sqlite_engine(TABLES)
    insert_row(engine, "core.company", id=COMPANY, code="TRISHUL", legal_name="Trishul", trade_name="Trishul")
    insert_row(engine, "core.branch", id=BRANCH, company_id=COMPANY, code="ANGUL", name="Angul")
    insert_row(engine, "core.branch", id=OTHER_BRANCH, company_id=COMPANY, code="JEYPORE", name="Jeypore")
    insert_row(engine, "core.principal", id=PRINCIPAL, code="TATA_HITACHI", name="Tata Hitachi")
    insert_row(engine, "core.customer", id=CUSTOMER_ID, company_id=COMPANY, code="88056", name="Prakash Ch Sahu",
               customer_type="Individual", primary_phone="9000000000")
    insert_row(engine, "core.machine_model", id=1, model_code="EX-200 SUPER", model_name="EX-200 SUPER",
               principal_id=PRINCIPAL, product_line="Excavator")
    insert_row(engine, "core.machine_model", id=2, model_code="EX-210 SUPER+", model_name="EX-210 SUPER+",
               principal_id=PRINCIPAL, product_line="Excavator")
    insert_row(engine, "core.machine_model", id=3, model_code="UNMAPPED", model_name="Model not yet identified",
               principal_id=PRINCIPAL, product_line="Other")
    insert_row(engine, "core.machine_unit", id=MACHINE_ID, serial_number="S200-54828", model_id=1,
               principal_id=PRINCIPAL, customer_id=CUSTOMER_ID, status="Sold")
    insert_row(engine, "svc.contract_plan", id=PLAN_6M, code="ASC6-20T", name="ASC 6 months - 20 Ton",
               principal_id=PRINCIPAL, contract_type="ASC", duration_months=6, visits_included=6,
               price=Decimal(28000), gst_pct=Decimal(18), machine_class="20 Ton", covers_labour=True,
               covers_parts=False, covers_travel=True, parts_discount_pct=Decimal(5), service_priority="High")
    insert_row(engine, "svc.contract_plan", id=PLAN_12M, code="ASC12-20T", name="ASC 12 months - 20 Ton",
               principal_id=PRINCIPAL, contract_type="ASC", duration_months=12, visits_included=12,
               price=Decimal(45000), gst_pct=Decimal(18), machine_class="20 Ton", covers_labour=True,
               covers_parts=False, covers_travel=True, parts_discount_pct=Decimal(5), service_priority="High")
    for branch, code in ((BRANCH, "ANGUL"), (OTHER_BRANCH, "JEYPORE")):
        insert_row(engine, "core.number_series", company_id=COMPANY, document_type="SERVICE_CONTRACT",
                   branch_id=branch, prefix=f"{code}/ASC/", next_number=1, padding=5)
    insert_row(engine, "core.number_series", company_id=COMPANY, document_type="SERVICE_CALL",
               prefix="SC-", next_number=1, padding=4)
    insert_row(engine, "core.lookup_type", id=1, code="CALL_SOURCE", name="Call Source", module="Service")
    insert_row(engine, "core.lookup_value", id=11, lookup_type_id=1, code="PHONE", label="Phone", sort_order=1)
    insert_row(engine, "core.lookup_type", id=2, code="CALL_TYPE", name="Call Type", module="Service")
    insert_row(engine, "core.lookup_value", id=21, lookup_type_id=2, code="BREAKDOWN", label="Breakdown", sort_order=1)
    insert_row(engine, "hr.designation", id=1, code="SERVICE_ENG", name="Service Engineer", can_take_service_calls=True)
    insert_row(engine, "core.employee", id=300, company_id=COMPANY, branch_id=BRANCH, employee_code="E300",
               first_name="Bidyadhar", last_name="Jena", designation_id=1, employee_type="Permanent", status="Active")
    insert_row(engine, "core.app_user", id=ACTOR_ID, username="admin@trishul.co", cognito_sub="sub-admin")
    return engine


def make_client(settings: Settings, db: Engine, permissions: set[str]) -> TestClient:
    app = create_app(settings, engine=db)
    api = app.state.api_v1
    actor = make_user(id=ACTOR_ID, employee_id=None, permissions=frozenset(permissions),
                      default_branch_id=BRANCH, branch_ids=None, principal_ids=None)
    api.dependency_overrides[get_current_user] = lambda: actor

    def session() -> Iterator[Session]:
        with Session(db, expire_on_commit=False) as s:
            set_audit_context(s, user_id=ACTOR_ID, source="Web", ip_address="127.0.0.1")
            yield s

    api.dependency_overrides[get_db] = session
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def client(settings: Settings, db: Engine) -> Iterator[TestClient]:
    calls = {"svc.call.create", "svc.call.view", "svc.call.assign"}
    with make_client(settings, db, MANAGE | calls | {"svc.contract.visit"}) as test_client:
        yield test_client


def add_asc(client: TestClient, **changes: Any) -> Any:
    body = {"machineUnitId": MACHINE_ID, "contractPlanId": PLAN_6M, "startDate": str(TODAY)} | changes
    return client.post(URL, json=body)


# ------------------------------------------------------------------------------------------- dates


def test_plan_end_date_is_the_day_before_the_same_date_months_later() -> None:
    assert plan_end_date(dt.date(2026, 4, 5), 6) == dt.date(2026, 10, 4)
    assert plan_end_date(dt.date(2026, 4, 5), 12) == dt.date(2027, 4, 4)
    assert add_months(dt.date(2026, 1, 31), 1) == dt.date(2026, 2, 28)


# ------------------------------------------------------------------------------------------- plans


def test_plans_show_price_with_gst(client: TestClient) -> None:
    plans = {p["code"]: p for p in client.get(PLANS).json()}
    assert Decimal(str(plans["ASC6-20T"]["totalPrice"])) == Decimal(33040)  # 28000 + 18%
    assert Decimal(str(plans["ASC12-20T"]["totalPrice"])) == Decimal(53100)


def test_admin_adds_and_retires_a_plan(client: TestClient) -> None:
    created = client.post(PLANS, json={"code": "ASC12-TWL", "name": "ASC 12 months - TWL", "machineClass": "TWL",
                                       "durationMonths": 12, "visitsIncluded": 12, "price": 36000})
    assert created.status_code == 201, created.text
    assert Decimal(str(created.json()["totalPrice"])) == Decimal(42480)
    duplicate = client.post(PLANS, json={"code": "ASC12-TWL", "name": "x", "durationMonths": 12, "price": 1})
    assert duplicate.status_code == 409
    retired = client.post(f"{PLANS}/{created.json()['id']}/deactivate")
    assert retired.json()["isActive"] is False
    assert "ASC12-TWL" not in {p["code"] for p in client.get(PLANS).json()}


# ---------------------------------------------------------------------------------------- contracts


def test_add_asc_from_plan_fills_period_visits_and_value(client: TestClient) -> None:
    created = add_asc(client)
    assert created.status_code == 201, created.text
    asc = created.json()
    assert asc["contractNo"] == "ANGUL/ASC/00001"
    assert asc["state"] == "Active"
    assert asc["endDate"] == str(plan_end_date(TODAY, 6))
    assert asc["visitsIncluded"] == 6
    assert Decimal(str(asc["contractValue"])) == Decimal(33040)
    assert asc["customerName"] == "Prakash Ch Sahu"
    assert asc["machineSerialNo"] == "S200-54828"

    overlapping = add_asc(client, startDate=str(TODAY + dt.timedelta(days=30)))
    assert overlapping.status_code == 400
    assert "ANGUL/ASC/00001" in overlapping.json()["detail"]


def test_machine_option_and_new_call_show_the_asc(client: TestClient) -> None:
    add_asc(client)
    options = client.get("/api/v1/svc/service-calls/machine-options", params={"customerId": CUSTOMER_ID}).json()
    assert options[0]["asc"]["state"] == "Active"
    assert options[0]["asc"]["visitsIncluded"] == 6

    call = client.post("/api/v1/svc/service-calls", json={
        "customerId": CUSTOMER_ID, "principalId": PRINCIPAL, "machineUnitId": MACHINE_ID,
        "callTypeLookupId": 21, "callSourceLookupId": 11, "complaintDescription": "Hydraulic leak",
        "callerPhone": "9876543210",
    })
    assert call.status_code == 201, call.text
    assert call.json()["isAscPriority"] is True
    assert call.json()["coverageType"] == "Contract"
    detail = client.get(f"/api/v1/svc/service-calls/{call.json()['id']}").json()
    assert detail["asc"]["contractNo"] == "ANGUL/ASC/00001"


def test_expired_asc_shows_as_expired_and_gives_no_priority(client: TestClient) -> None:
    start = TODAY - dt.timedelta(days=400)
    assert add_asc(client, startDate=str(start)).status_code == 201
    options = client.get("/api/v1/svc/service-calls/machine-options", params={"customerId": CUSTOMER_ID}).json()
    assert options[0]["asc"]["state"] == "Expired"
    assert client.get(URL, params={"status": "expired"}).json()["total"] == 1
    assert client.get(URL).json()["total"] == 0  # "live" by default


def test_renew_starts_the_day_after_and_links_back(client: TestClient) -> None:
    old = add_asc(client, startDate=str(TODAY - dt.timedelta(days=150))).json()
    renewed = client.post(f"{URL}/{old['id']}/renew", json={"receiptNo": "MR/ANG-1/03.11.26"})
    assert renewed.status_code == 200, renewed.text
    new = renewed.json()
    assert new["startDate"] == str(dt.date.fromisoformat(old["endDate"]) + dt.timedelta(days=1))
    assert new["isRenewal"] is True
    assert new["renewedFromContractNo"] == old["contractNo"]
    assert client.get(f"{URL}/{old['id']}").json()["renewedByContractId"] == new["id"]


def test_cancelled_asc_no_longer_counts(client: TestClient) -> None:
    asc = add_asc(client).json()
    cancelled = client.post(f"{URL}/{asc['id']}/cancel").json()
    assert cancelled["state"] == "Cancelled"
    options = client.get("/api/v1/svc/service-calls/machine-options", params={"customerId": CUSTOMER_ID}).json()
    assert options[0]["asc"] is None
    assert add_asc(client).status_code == 201  # the dates are free again


def test_viewing_needs_permission_and_managing_needs_manage(settings: Settings, db: Engine) -> None:
    with make_client(settings, db, set()) as nobody, make_client(settings, db, {"svc.contract.view"}) as viewer:
        assert nobody.get(URL).status_code == 403
        assert viewer.get(URL).status_code == 200
        assert add_asc(viewer).status_code == 403
        assert viewer.post(f"{URL}/import/preview", files={"file": ("a.xlsx", b"x")}).status_code == 403


# --------------------------------------------------------------------------------------- visit counting


def log_call(client: TestClient) -> int:
    """A service call on the ASC machine."""
    created = client.post("/api/v1/svc/service-calls", json={
        "customerId": CUSTOMER_ID, "principalId": PRINCIPAL, "machineUnitId": MACHINE_ID,
        "callTypeLookupId": 21, "callSourceLookupId": 11, "complaintDescription": "Hydraulic leak",
        "callerPhone": "9876543210",
    })
    assert created.status_code == 201, created.text
    return created.json()["id"]


def set_call(db: Engine, call_id: int, status: str, **columns: Any) -> None:
    with Session(db) as s:
        s.execute(update(ServiceCall).where(ServiceCall.id == call_id).values(current_status=status, **columns))
        s.commit()


def completed_call(client: TestClient, db: Engine) -> int:
    call_id = log_call(client)
    set_call(db, call_id, "Completed", completed_at=dt.datetime.now())
    return call_id


def count_visits(client: TestClient, contract_id: int, call_id: int, visits: int, **fields: Any) -> Any:
    version = client.get(f"{URL}/{contract_id}").json()["rowVersion"]
    return client.put(
        f"{URL}/{contract_id}/call-visits/{call_id}", json={"visits": visits} | fields, headers={"If-Match": version}
    )


def test_two_visits_on_one_call_take_two_off_the_contract(client: TestClient, db: Engine) -> None:
    asc = add_asc(client).json()
    assert (asc["visitsUsed"], asc["visitsRemaining"]) == (0, 6)
    call_id = completed_call(client, db)

    listed = client.get(f"{URL}/{asc['id']}/call-visits").json()
    assert [(c["serviceCallId"], c["visits"], c["countable"]) for c in listed] == [(call_id, 0, True)]

    counted = count_visits(client, asc["id"], call_id, 2, remarks="Second trip for the seal kit")
    assert counted.status_code == 200, counted.text
    assert (counted.json()["visitsUsed"], counted.json()["visitsRemaining"]) == (2, 4)
    assert client.get(f"{URL}/{asc['id']}/call-visits").json()[0]["remarks"] == "Second trip for the seal kit"
    assert client.get(URL).json()["items"][0]["visitsRemaining"] == 4


def test_changing_a_count_moves_the_total_by_the_difference(client: TestClient, db: Engine) -> None:
    asc = add_asc(client).json()
    call_id = completed_call(client, db)
    assert count_visits(client, asc["id"], call_id, 1).json()["visitsUsed"] == 1
    assert count_visits(client, asc["id"], call_id, 3).json()["visitsUsed"] == 3
    assert count_visits(client, asc["id"], call_id, 2).json()["visitsUsed"] == 2
    removed = count_visits(client, asc["id"], call_id, 0).json()
    assert (removed["visitsUsed"], removed["visitsRemaining"]) == (0, 6)
    assert count(db, ContractVisit) == 0
    assert client.get(f"{URL}/{asc['id']}/call-visits").json()[0]["visits"] == 0  # can be counted again


def test_visits_on_top_of_the_register_count_cannot_pass_the_limit(client: TestClient, db: Engine) -> None:
    asc = add_asc(client, visitsUsed=4).json()  # 4 of 6 done before Trishul
    first, second = completed_call(client, db), completed_call(client, db)
    assert count_visits(client, asc["id"], first, 2).json()["visitsRemaining"] == 0
    refused = count_visits(client, asc["id"], second, 1)
    assert refused.status_code == 400
    assert refused.json()["detail"] == "Only 0 of 6 visits are left on this ASC."
    too_many = count_visits(client, asc["id"], first, 3)  # +1 on the same call
    assert too_many.status_code == 400
    assert client.get(f"{URL}/{asc['id']}").json()["visitsUsed"] == 6
    assert count_visits(client, asc["id"], first, 1).json()["visitsRemaining"] == 1  # lowering always works
    assert count_visits(client, asc["id"], second, 1).json()["visitsUsed"] == 6


def test_counting_from_a_stale_page_is_refused(client: TestClient, db: Engine) -> None:
    asc = add_asc(client).json()
    url = f"{URL}/{asc['id']}/call-visits/{completed_call(client, db)}"
    assert client.put(url, json={"visits": 1}).status_code == 428  # If-Match required
    assert client.put(url, json={"visits": 1}, headers={"If-Match": '"AAAAAAAAAAA="'}).status_code == 409
    assert client.get(f"{URL}/{asc['id']}").json()["visitsUsed"] == 0


def test_an_asc_with_no_visit_limit_shows_none_remaining_and_takes_visits(client: TestClient, db: Engine) -> None:
    asc = client.post(URL, json={"machineUnitId": MACHINE_ID, "startDate": str(TODAY),
                                 "endDate": str(TODAY + dt.timedelta(days=90))}).json()
    assert asc["visitsRemaining"] is None
    counted = count_visits(client, asc["id"], completed_call(client, db), 5).json()
    assert (counted["visitsUsed"], counted["visitsRemaining"]) == (5, None)


def test_only_a_completed_or_closed_call_counts(client: TestClient, db: Engine) -> None:
    asc = add_asc(client).json()
    open_call = log_call(client)
    assert client.get(f"{URL}/{asc['id']}/call-visits").json() == []
    assert count_visits(client, asc["id"], open_call, 1).status_code == 400
    set_call(db, open_call, "Closed", closed_at=dt.datetime.now())
    assert count_visits(client, asc["id"], open_call, 1).status_code == 200


def test_a_reopened_call_keeps_its_count_but_cannot_change_until_finished(client: TestClient, db: Engine) -> None:
    asc = add_asc(client).json()
    call_id = completed_call(client, db)
    count_visits(client, asc["id"], call_id, 1)
    set_call(db, call_id, "Reopened")
    listed = client.get(f"{URL}/{asc['id']}/call-visits").json()
    assert (listed[0]["visits"], listed[0]["countable"]) == (1, False)
    assert count_visits(client, asc["id"], call_id, 2).status_code == 400
    set_call(db, call_id, "Completed")
    assert count_visits(client, asc["id"], call_id, 2).json()["visitsUsed"] == 2


def test_a_call_logged_before_the_asc_reached_trishul_can_be_counted(client: TestClient, db: Engine) -> None:
    call_id = completed_call(client, db)  # no ASC yet, so the call isn't linked to one
    asc = add_asc(client).json()
    assert [c["serviceCallId"] for c in client.get(f"{URL}/{asc['id']}/call-visits").json()] == [call_id]
    assert count_visits(client, asc["id"], call_id, 1).json()["visitsUsed"] == 1


def test_a_call_outside_the_contract_is_refused(client: TestClient, db: Engine) -> None:
    call_id = completed_call(client, db)  # logged today
    asc = add_asc(client, startDate=str(TODAY + dt.timedelta(days=30))).json()
    assert client.get(f"{URL}/{asc['id']}/call-visits").json() == []
    assert count_visits(client, asc["id"], call_id, 1).status_code == 404


def test_a_cancelled_asc_takes_no_visits(client: TestClient, db: Engine) -> None:
    asc = add_asc(client).json()
    call_id = completed_call(client, db)
    client.post(f"{URL}/{asc['id']}/cancel")
    assert count_visits(client, asc["id"], call_id, 1).status_code == 400


def test_the_form_cannot_pass_the_limit_or_drop_below_counted_visits(client: TestClient, db: Engine) -> None:
    assert add_asc(client, visitsUsed=7).status_code == 400  # plan gives 6
    asc = add_asc(client, visitsUsed=1).json()
    count_visits(client, asc["id"], completed_call(client, db), 2)
    fresh = client.get(f"{URL}/{asc['id']}").json()
    headers = {"If-Match": fresh["rowVersion"]}
    assert client.patch(f"{URL}/{asc['id']}", json={"visitsUsed": 7}, headers=headers).status_code == 400
    assert client.patch(f"{URL}/{asc['id']}", json={"visitsIncluded": 2}, headers=headers).status_code == 400
    assert client.patch(f"{URL}/{asc['id']}", json={"visitsUsed": 1}, headers=headers).status_code == 400
    saved = client.patch(f"{URL}/{asc['id']}", json={"visitsUsed": 3, "bookNo": "B1"}, headers=headers)
    assert saved.status_code == 200, saved.text  # the form sends visits unchanged with every save


def test_register_upload_leaves_the_total_of_a_contract_with_counted_visits(client: TestClient, db: Engine) -> None:
    upload(client, "import", register(register_rows()))
    with Session(db) as s:
        contract_id = s.scalars(select(ServiceContract.id).where(ServiceContract.customer_id == CUSTOMER_ID)).one()
    assert count_visits(client, contract_id, completed_call(client, db), 1).json()["visitsUsed"] == 3  # register: 2

    again = upload(client, "import", register(register_rows()))
    row = next(r for r in again.json()["rows"] if r["serialNumber"] == "S200-54828")
    assert any("Visit Done ignored" in m for m in row["messages"])
    assert client.get(f"{URL}/{contract_id}").json()["visitsUsed"] == 3


def test_counting_needs_its_own_permission(settings: Settings, db: Engine, client: TestClient) -> None:
    asc = add_asc(client).json()
    call_id = completed_call(client, db)
    with make_client(settings, db, MANAGE) as manager, make_client(
        settings, db, {"svc.contract.view", "svc.contract.visit"}
    ) as asc_manager:
        assert manager.get(f"{URL}/{asc['id']}/call-visits").status_code == 200
        assert count_visits(manager, asc["id"], call_id, 1).status_code == 403
        assert count_visits(asc_manager, asc["id"], call_id, 1).status_code == 200


# ------------------------------------------------------------------------- visits counted by day on site

ENGINEER, HELPER = 300, 301
# 05:00 UTC is 10:30 in India: the same date either way, so the tests don't depend on the clock.
MORNING = dt.datetime.combine(TODAY, dt.time(5, 0))


def add_helper(db: Engine) -> None:
    insert_row(db, "core.employee", id=HELPER, company_id=COMPANY, branch_id=BRANCH, employee_code="E301",
               first_name="Sanjay", last_name="Das", designation_id=1, employee_type="Permanent", status="Active")


def reach_site(db: Engine, call_id: int, engineer: int, at: dt.datetime) -> None:
    """What ending a trip to the site does: the visit gets its start time, then the day is counted."""
    with Session(db) as s:
        visit = ServiceVisit(service_call_id=call_id, visit_no=1, visit_purpose="Inspection",
                             engineer_employee_id=engineer, status="On site", service_started_at=at,
                             created_by_user_id=ACTOR_ID)
        s.add(visit)
        s.flush()
        count_visit_day(s, visit, ACTOR_ID)
        s.commit()


def used(client: TestClient, contract_id: int) -> tuple[int, int | None]:
    detail = client.get(f"{URL}/{contract_id}").json()
    return detail["visitsUsed"], detail["visitsRemaining"]


def test_india_date_is_utc_plus_five_thirty() -> None:
    assert india_date(dt.datetime(2026, 11, 16, 18, 29)) == dt.date(2026, 11, 16)
    assert india_date(dt.datetime(2026, 11, 16, 18, 30)) == dt.date(2026, 11, 17)


def test_two_engineers_on_one_day_use_one_visit_and_the_next_day_another(client: TestClient, db: Engine) -> None:
    add_helper(db)
    asc = add_asc(client).json()
    call_id = log_call(client)

    reach_site(db, call_id, ENGINEER, MORNING)
    reach_site(db, call_id, HELPER, MORNING + dt.timedelta(hours=2))
    reach_site(db, call_id, ENGINEER, MORNING + dt.timedelta(hours=4))  # back again the same day
    assert used(client, asc["id"]) == (1, 5)

    reach_site(db, call_id, HELPER, MORNING + dt.timedelta(days=1))
    assert used(client, asc["id"]) == (2, 4)
    with Session(db) as s:
        assert s.scalars(select(ContractVisit.visits).where(ContractVisit.service_call_id == call_id)).one() == 2

    days = client.get(f"{URL}/{asc['id']}/visit-days").json()
    assert [d["visitDate"] for d in days] == [str(TODAY + dt.timedelta(days=1)), str(TODAY)]
    assert [e["name"] for e in days[0]["engineers"]] == ["Sanjay Das"]
    assert [e["name"] for e in days[1]["engineers"]] == ["Bidyadhar Jena", "Sanjay Das"]
    assert days[1]["engineers"][0]["reachedAt"].startswith(MORNING.isoformat())  # first arrival
    assert days[1]["serviceCallId"] == call_id


def test_two_calls_of_one_asc_on_the_same_day_use_one_visit(client: TestClient, db: Engine) -> None:
    asc = add_asc(client).json()
    first, second = log_call(client), log_call(client)
    reach_site(db, first, ENGINEER, MORNING)
    reach_site(db, second, ENGINEER, MORNING + dt.timedelta(hours=3))
    assert used(client, asc["id"]) == (1, 5)
    with Session(db) as s:
        assert s.scalars(select(ContractVisit.service_call_id)).all() == [first]  # the call that used it

    days = client.get(f"{URL}/{asc['id']}/visit-days").json()
    assert [(d["serviceCallId"], d["usesVisit"]) for d in days] == [(second, False), (first, True)]

    reach_site(db, second, ENGINEER, MORNING + dt.timedelta(days=1))  # next day: a visit again
    assert used(client, asc["id"]) == (2, 4)


def test_a_call_without_an_asc_uses_no_visit(client: TestClient, db: Engine) -> None:
    reach_site(db, log_call(client), ENGINEER, MORNING)  # no ASC on the machine
    assert count(db, ContractVisitDay) == 0


def test_a_call_logged_before_the_asc_uses_the_machines_asc(client: TestClient, db: Engine) -> None:
    call_id = log_call(client)  # not linked to an ASC
    asc = add_asc(client).json()
    reach_site(db, call_id, ENGINEER, MORNING)
    assert used(client, asc["id"]) == (1, 5)


def test_a_call_logged_before_the_asc_started_is_not_an_asc_call(client: TestClient, db: Engine) -> None:
    call_id = log_call(client)
    set_call(db, call_id, "Assigned", received_at=MORNING - dt.timedelta(days=40))
    asc = add_asc(client).json()  # starts today, so it didn't cover the machine when the call came in
    reach_site(db, call_id, ENGINEER, MORNING)
    assert used(client, asc["id"]) == (0, 6)


def test_a_day_outside_the_asc_or_on_a_cancelled_asc_uses_no_visit(client: TestClient, db: Engine) -> None:
    asc = add_asc(client).json()
    call_id = log_call(client)
    reach_site(db, call_id, ENGINEER, MORNING - dt.timedelta(days=3))  # before the ASC started
    assert used(client, asc["id"]) == (0, 6)
    client.post(f"{URL}/{asc['id']}/cancel")
    reach_site(db, call_id, ENGINEER, MORNING)
    assert used(client, asc["id"])[0] == 0


def test_visits_past_the_limit_are_still_counted(client: TestClient, db: Engine) -> None:
    asc = add_asc(client, visitsUsed=6).json()  # all 6 used before Trishul
    reach_site(db, log_call(client), ENGINEER, MORNING)
    assert used(client, asc["id"]) == (7, 0)


def test_a_hand_correction_still_works_and_new_days_add_to_it(client: TestClient, db: Engine) -> None:
    asc = add_asc(client).json()
    call_id = log_call(client)
    reach_site(db, call_id, ENGINEER, MORNING)
    set_call(db, call_id, "Completed", completed_at=dt.datetime.now())
    assert count_visits(client, asc["id"], call_id, 3).json()["visitsUsed"] == 3  # the ASC Manager says 3
    set_call(db, call_id, "Reopened")
    reach_site(db, call_id, ENGINEER, MORNING + dt.timedelta(days=1))
    assert used(client, asc["id"]) == (4, 2)


# ------------------------------------------------------------------------------------------- import

REGISTER_HEADERS =["Branch", "SE", "Dealer", "Customer", "Cust Code", "Cust Contact no", "Cust.Type", "Model",
                    "M/C Sl No", "DOC", "Cont. Amt.", "MR No.", "Invoice/Date", "Book No", "Enrol ID/Contract ID",
                    "Renew or New", "Start Date", "Exp- Date", "12Month/6Month", "Visit Done", "Visit Due"]


def register(rows: list[dict[str, Any]]) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "ASC-26-27 "
    sheet.append(REGISTER_HEADERS)
    sheet.append(["LIVE ASC", 0])  # a section row: skipped silently
    for row in rows:
        sheet.append([row.get(header) for header in REGISTER_HEADERS])
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def register_rows() -> list[dict[str, Any]]:
    start = TODAY - dt.timedelta(days=10)
    return [
        {  # the machine already in Trishul
            "Branch": "Angul", "SE": "Bidyadhar Jena", "Customer": "Prakash Ch Sahu", "Cust Code": 88056,
            "Model": "EX-200S", "M/C Sl No": "S200-54828", "Cont. Amt.": 33040, "MR No.": "MR/ANG-60/02.05.26",
            "Book No": "1199", "Renew or New": "Renew", "Start Date": dt.datetime.combine(start, dt.time()),
            "Exp- Date": dt.datetime.combine(plan_end_date(start, 6), dt.time()), "12Month/6Month": 6,
            "Visit Done": 2, "Visit Due": 4,
        },
        {  # a new customer and machine; the model is a short form of a master model
            "Branch": "Jeypore", "SE": "Ranjit Ojha", "Customer": "Shree Vinayak Enterprises", "Cust Code": 134250,
            "Cust Contact no": "8637232421", "Cust.Type": "KA", "Model": "EX-210SP", "M/C Sl No": "SP21-63379",
            "DOC": dt.datetime(2023, 5, 3), "Cont. Amt.": 53100, "Renew or New": "New",
            "Start Date": "22-11-2026", "12Month/6Month": "12months",
        },
        {  # a model not in the master, and a branch Trishul doesn't have
            "Branch": "Bhubaneswar", "Customer": "Mamata Rout", "Cust Code": 175008, "Model": "ZX-33U",
            "M/C Sl No": "ZX33-00092", "Start Date": dt.datetime.combine(start, dt.time()), "12Month/6Month": 6,
        },
        {"Branch": "Angul", "Customer": "No serial", "Start Date": dt.datetime(2026, 1, 1)},
    ]


def upload(client: TestClient, path: str, content: bytes) -> Any:
    files = {"file": ("ASC DETAILS.xlsx", content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
    return client.post(f"{URL}/{path}", files=files, data={"branchId": str(BRANCH)})


def count(db: Engine, model: Any) -> int:
    with Session(db) as s:
        return s.scalar(select(func.count()).select_from(model)) or 0


def test_import_preview_writes_nothing(client: TestClient, db: Engine) -> None:
    response = upload(client, "import/preview", register(register_rows()))
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["applied"] is False
    assert result["summary"]["sheetName"] == "ASC-26-27"
    assert (result["summary"]["inserts"], result["summary"]["skips"]) == (3, 1)
    assert (result["summary"]["newMachines"], result["summary"]["newCustomers"], result["summary"]["newModels"]) == (
        2, 2, 1)
    assert count(db, ServiceContract) == 0
    assert count(db, MachineUnit) == 1


def test_import_creates_masters_and_contracts_and_reupload_updates(client: TestClient, db: Engine) -> None:
    applied = upload(client, "import", register(register_rows()))
    assert applied.status_code == 201, applied.text
    rows = {r["serialNumber"]: r for r in applied.json()["rows"]}
    assert rows["S200-54828"]["action"] == "insert" and not rows["S200-54828"]["newMachine"]
    assert rows["SP21-63379"]["newMachine"] and rows["SP21-63379"]["newCustomer"]
    assert not rows["SP21-63379"]["newModel"]  # EX-210SP = EX-210 SUPER+
    assert rows["ZX33-00092"]["newModel"]
    assert any("Bhubaneswar" in m for m in rows["ZX33-00092"]["messages"])
    assert rows["SP21-63379"]["contractNo"] == "JEYPORE/ASC/00001"

    with Session(db) as s:
        machine = s.scalars(select(MachineUnit).where(MachineUnit.serial_number == "SP21-63379")).one()
        assert s.get(MachineModel, machine.model_id).model_code == "EX-210 SUPER+"
        assert machine.commissioning_date == dt.date(2023, 5, 3)
        customer = s.get(Customer, machine.customer_id)
        assert (customer.code, customer.primary_phone, customer.priority_tier) == ("134250", "8637232421", "Key")
        assert customer.is_asc_customer
        mini = s.scalars(select(MachineModel).where(MachineModel.model_code == "ZX-33U")).one()
        assert mini.product_line == "Mini excavator"
        existing = s.scalars(
            select(ServiceContract).where(ServiceContract.customer_id == CUSTOMER_ID)
        ).one()
        assert (existing.visits_included, existing.visits_used, existing.contract_plan_id) == (6, 2, PLAN_6M)
        assert existing.engineer_employee_id == 300
        assert existing.is_renewal
        new = s.scalars(select(ServiceContract).where(ServiceContract.contract_no == "JEYPORE/ASC/00001")).one()
        assert new.end_date == dt.date(2027, 11, 21)
        assert new.contract_plan_id == PLAN_12M

    again = upload(client, "import", register(register_rows()))
    assert (again.json()["summary"]["inserts"], again.json()["summary"]["updates"]) == (0, 3)
    assert count(db, ServiceContract) == 3
    assert count(db, MachineUnit) == 3


def test_import_rejects_a_sheet_that_is_not_the_register(client: TestClient) -> None:
    workbook = Workbook()
    workbook.active.append(["C4C Ticket ID", "Subject"])
    buffer = BytesIO()
    workbook.save(buffer)
    response = upload(client, "import/preview", buffer.getvalue())
    assert response.status_code == 400
    assert "ASC register" in response.json()["detail"]


BYD_REGISTER_HEADERS = ["Branch", "SE", "Dealer Bhubaneswar/Jharsuguda", "Name of Customer", "Customer BP Code",
                        "Cust Contact no", "Cust.Type KA/NON KA", "Model", "Machine Seriel Number",
                        "Date of Commissioning", "Contract Amount", "Tally Invoice Number", "Book No",
                        "ByD Contract ID", "Renew or New", "Start Date", "Exp- Date", "12Month/6Month", "Visit Done",
                        "Visit Due"]


def test_import_reads_the_byd_era_register_and_takes_the_machines_engineer_for_a_short_name(
    client: TestClient, db: Engine
) -> None:
    insert_row(db, "svc.machine_engineer", id=1, machine_unit_id=MACHINE_ID, engineer_employee_id=300)
    start = TODAY - dt.timedelta(days=10)
    workbook = Workbook()
    sheet = workbook.active
    sheet.append([None, None, 3])  # a stray first row above the headings
    sheet.append(BYD_REGISTER_HEADERS)
    sheet.append(["Angul", "B Jena", "Trishul-B", "Prakash Ch Sahu", 88056, 9439477300, "NON - KA", "EX-200S",
                  "S200-54828", dt.datetime(2011, 9, 16), 33040, 1013279177, "1969", 36212, "Renew",
                  dt.datetime.combine(start, dt.time()), dt.datetime.combine(plan_end_date(start, 6), dt.time()), 6, 2,
                  4])
    sheet.append(["Jeypore", "Nobody Known", "Trishul-J", "Shree Vinayak Enterprises", 134250, 8637232421, "KA",
                  "EX-210SP", "SP21-63379", dt.datetime(2023, 5, 3), 53100, None, "2207", "#N/A", "New",
                  dt.datetime.combine(start, dt.time()), None, 12, 0, 12])
    buffer = BytesIO()
    workbook.save(buffer)

    applied = upload(client, "import", buffer.getvalue())
    assert applied.status_code == 201, applied.text
    assert applied.json()["summary"]["inserts"] == 2
    with Session(db) as s:
        existing = s.scalars(select(ServiceContract).where(ServiceContract.customer_id == CUSTOMER_ID)).one()
        assert (existing.engineer_name, existing.engineer_employee_id) == ("B Jena", 300)  # the machine's engineer
        assert (existing.oem_contract_id, existing.invoice_ref, existing.book_no) == ("36212", "1013279177", "1969")
        assert (existing.visits_included, existing.visits_used) == (6, 2)
        machine = s.scalars(select(MachineUnit).where(MachineUnit.serial_number == "SP21-63379")).one()
        assert machine.commissioning_date == dt.date(2023, 5, 3)
        customer = s.get(Customer, machine.customer_id)
        assert (customer.code, customer.primary_phone, customer.priority_tier) == ("134250", "8637232421", "Key")
        new = s.scalars(select(ServiceContract).where(ServiceContract.customer_id == customer.id)).one()
        assert new.engineer_employee_id is None and new.oem_contract_id is None


def put_asc(db: Engine, contract_id: int, start: dt.date, end: dt.date, *, branch: int = BRANCH,
            status: str = "Active") -> None:
    insert_row(db, "svc.service_contract", id=contract_id, company_id=COMPANY, contract_no=f"ASC-{contract_id}",
               principal_id=PRINCIPAL, customer_id=CUSTOMER_ID, contract_type="ASC", branch_id=branch,
               start_date=start, end_date=end, status=status, visits_used=0)


def test_count_tiles_and_their_lists(client: TestClient, db: Engine) -> None:
    """All / expiring in 7, 15, 30 days / expired in the last 30 days / inactive: each tile's count is what its
    list shows."""
    days = dt.timedelta
    put_asc(db, 1, TODAY - days(300), TODAY + days(3))  # ends in 3 days: in 7, 15 and 30
    put_asc(db, 2, TODAY - days(300), TODAY + days(10))  # in 15 and 30
    put_asc(db, 3, TODAY - days(300), TODAY + days(25))  # in 30
    put_asc(db, 4, TODAY - days(100), TODAY + days(200))  # running, not expiring
    put_asc(db, 5, TODAY + days(5), TODAY + days(20))  # starts later: not "expiring"
    put_asc(db, 6, TODAY - days(400), TODAY - days(1))  # ended yesterday: expired in the last 30 days
    put_asc(db, 9, TODAY - days(400), TODAY - days(40))  # ended 40 days ago: inactive only
    put_asc(db, 7, TODAY - days(10), TODAY + days(2), status="Cancelled")  # cancelled
    put_asc(db, 8, TODAY - days(300), TODAY + days(4), branch=OTHER_BRANCH)  # other branch, in 7

    counts = client.get(f"{URL}/counts")
    assert counts.status_code == 200, counts.text
    assert counts.json() == {
        "all": 9, "expiring7": 2, "expiring15": 3, "expiring30": 4, "expired30": 1, "inactive": 3
    }
    for tile, status in (("all", "all"), ("expiring7", "expiring_7"), ("expiring15", "expiring_15"),
                         ("expiring30", "expiring"), ("expired30", "expired_30"), ("inactive", "inactive")):
        assert client.get(URL, params={"status": status}).json()["total"] == counts.json()[tile], tile

    one_branch = client.get(f"{URL}/counts", params={"branchId": BRANCH}).json()
    assert one_branch == {
        "all": 8, "expiring7": 1, "expiring15": 2, "expiring30": 3, "expired30": 1, "inactive": 3
    }
    assert client.get(f"{URL}/counts", params={"search": "ASC-6"}).json()["inactive"] == 1
    soonest = client.get(URL, params={"status": "expiring_7", "branchId": BRANCH}).json()["items"]
    assert [a["contractNo"] for a in soonest] == ["ASC-1"]
