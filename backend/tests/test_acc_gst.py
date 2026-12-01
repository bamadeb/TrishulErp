"""Step 1.4 of the accounting module: GST registrations and the branches that invoice under them."""

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from trishul_api.auth import get_current_user, get_db
from trishul_api.config import Settings
from trishul_api.db import set_audit_context
from trishul_api.main import create_app
from trishul_api.modules.acc.gst_service import gstin_check_char

from .conftest import make_user
from .sqlite_db import insert_row, sqlite_engine

TABLES = [
    "core.company",
    "core.state",
    "core.branch",
    "core.app_user",
    "core.audit_log",
    "acc.gstin_registration",
]
TREAD, OTHER = 1, 2
ODISHA, BENGAL = 21, 19
HO, ANGUL, KOLKATA, KASHI_BRANCH = 10, 11, 12, 20
ACTOR_ID = 5
URL = "/api/v1/acc"
PAN = "AAACT1234F"


def gstin(state_code: str, pan: str = PAN, entity: str = "1") -> str:
    first14 = f"{state_code}{pan}{entity}Z"
    return first14 + gstin_check_char(first14)


@pytest.fixture
def db() -> Engine:
    engine = sqlite_engine(TABLES)
    insert_row(engine, "core.state", id=ODISHA, gst_state_code="21", name="Odisha")
    insert_row(engine, "core.state", id=BENGAL, gst_state_code="19", name="West Bengal")
    insert_row(
        engine, "core.company", id=TREAD, code="TREAD", legal_name="Trishul Tread Pvt Ltd", pan=PAN, state_id=ODISHA
    )
    insert_row(engine, "core.company", id=OTHER, code="KASHI", legal_name="Kashi Sales")
    for branch_id, company, code, name, state in (
        (HO, TREAD, "HO", "Head office", ODISHA),
        (ANGUL, TREAD, "ANGUL", "Angul", ODISHA),
        (KOLKATA, TREAD, "KOL", "Kolkata", BENGAL),
        (KASHI_BRANCH, OTHER, "KS", "Kashi", ODISHA),
    ):
        insert_row(
            engine,
            "core.branch",
            id=branch_id,
            company_id=company,
            code=code,
            name=name,
            state_id=state,
            branch_type="Branch",
        )
    insert_row(engine, "core.app_user", id=ACTOR_ID, username="asha@trishul.co", cognito_sub="x")
    return engine


def sign_in(api: Any, **user: Any) -> None:
    permissions = frozenset({"acc.report.view", "acc.setup.manage"})
    actor = make_user(**({"id": ACTOR_ID, "permissions": permissions, "branch_ids": None} | user))
    api.dependency_overrides[get_current_user] = lambda: actor


@pytest.fixture
def api_client(settings: Settings, db: Engine) -> Iterator[tuple[TestClient, Any]]:
    app = create_app(settings, engine=db)
    api = app.state.api_v1

    def session() -> Iterator[Session]:
        with Session(db, expire_on_commit=False) as s:
            set_audit_context(s, user_id=ACTOR_ID, source="Web", ip_address="127.0.0.1")
            yield s

    api.dependency_overrides[get_db] = session
    sign_in(api)
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client, api


@pytest.fixture
def client(api_client: tuple[TestClient, Any]) -> TestClient:
    return api_client[0]


def register(client: TestClient, number: str, company: int = TREAD, **extra: Any) -> Any:
    return client.post(f"{URL}/gstins", json={"companyId": company, "gstin": number} | extra)


def test_check_digit() -> None:
    # A published sample GSTIN (Reserve Bank of India's): 27AAACR5055K1Z7.
    assert gstin_check_char("27AAACR5055K1Z") == "7"


def test_register_a_gstin_takes_state_and_names(client: TestClient) -> None:
    made = register(client, gstin("21").lower(), eInvoiceFrom="2026-04-01")
    assert made.status_code == 201, made.text
    item = made.json()
    assert item["gstin"] == gstin("21")
    assert (item["stateName"], item["stateCode"]) == ("Odisha", "21")
    assert item["legalName"] == "Trishul Tread Pvt Ltd"
    assert (item["registrationType"], item["eInvoiceFrom"], item["branchCount"]) == ("Regular", "2026-04-01", 0)
    assert [g["gstin"] for g in client.get(f"{URL}/gstins", params={"companyId": TREAD}).json()] == [gstin("21")]


def test_wrong_numbers_are_refused(client: TestClient) -> None:
    good = gstin("21")
    bad_check = good[:14] + ("A" if good[14] != "A" else "B")
    assert register(client, bad_check).status_code == 400
    assert register(client, gstin("21", pan="AAACX9999X")).status_code == 400  # another PAN
    assert register(client, "21AAACT1234F1ZZ1").status_code == 422  # format
    assert register(client, gstin("21")).status_code == 201
    assert register(client, gstin("21")).status_code == 409  # same number again
    assert register(client, gstin("21", entity="2")).status_code == 409  # second for the same state


def test_link_branches_of_the_same_state(client: TestClient) -> None:
    odisha = register(client, gstin("21")).json()
    bengal = register(client, gstin("19")).json()

    linked = client.post(f"{URL}/gstins/{odisha['id']}/link-branches", json={"branchIds": [HO, ANGUL]})
    assert linked.status_code == 200, linked.text
    by_code = {b["code"]: b for b in linked.json()}
    assert by_code["HO"]["gstin"] == odisha["gstin"] and by_code["ANGUL"]["gstin"] == odisha["gstin"]
    assert by_code["KOL"]["gstin"] is None
    assert client.get(f"{URL}/gstins/{odisha['id']}").json()["branchCount"] == 2

    wrong_state = client.post(f"{URL}/gstins/{odisha['id']}/link-branches", json={"branchIds": [KOLKATA]})
    assert wrong_state.status_code == 400 and "Kolkata" in wrong_state.json()["detail"]
    assert (client.post(f"{URL}/gstins/{bengal['id']}/link-branches", json={"branchIds": [KOLKATA]})).status_code == 200
    other_company = client.post(f"{URL}/gstins/{odisha['id']}/link-branches", json={"branchIds": [KASHI_BRANCH]})
    assert other_company.status_code == 400

    # A GSTIN with branches can't be deactivated until they are unlinked.
    assert client.post(f"{URL}/gstins/{odisha['id']}/deactivate").status_code == 409
    client.post(f"{URL}/gstins/{odisha['id']}/unlink-branches", json={"branchIds": [HO, ANGUL]})
    off = client.post(f"{URL}/gstins/{odisha['id']}/deactivate")
    assert off.status_code == 200 and off.json()["isActive"] is False


def test_edit_names_and_dates(client: TestClient) -> None:
    item = register(client, gstin("21")).json()
    changed = client.patch(
        f"{URL}/gstins/{item['id']}",
        json={"tradeName": "Trishul", "registrationType": "Composition", "effectiveFrom": "2020-07-01"},
        headers={"If-Match": f'"{item["rowVersion"]}"'},
    )
    assert changed.status_code == 200, changed.text
    assert (changed.json()["tradeName"], changed.json()["registrationType"]) == ("Trishul", "Composition")
    bad = client.patch(
        f"{URL}/gstins/{item['id']}",
        json={"eInvoiceFrom": "2019-01-01"},
        headers={"If-Match": f'"{changed.json()["rowVersion"]}"'},
    )
    assert bad.status_code == 400


def test_only_setup_users_change_gst(api_client: tuple[TestClient, Any]) -> None:
    client, api = api_client
    sign_in(api, permissions=frozenset({"acc.report.view"}))
    assert client.get(f"{URL}/gstins", params={"companyId": TREAD}).status_code == 200
    assert register(client, gstin("21")).status_code == 403
    sign_in(api, branch_ids=frozenset({KASHI_BRANCH}))
    assert client.get(f"{URL}/gst-branches", params={"companyId": TREAD}).status_code == 404
