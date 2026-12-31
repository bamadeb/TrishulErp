"""Machine models master: list by brand, add, change, retire and bring back; the rules that keep machines right."""

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from trishul_api.config import Settings

from .sqlite_db import insert_row, sqlite_engine
from .test_customer_sites import ACTOR_ID, if_match, make_client
from .test_service_call_create import BRANCH, COMPANY, PRINCIPAL

TABLES = [
    "core.system_setting",
    "core.company",
    "core.branch",
    "core.principal",
    "core.machine_model",
    "core.machine_unit",
    "core.app_user",
    # for the machine form and machine save
    "core.employee",
    "hr.designation",
    "svc.machine_engineer",
    "core.customer",
    "core.machine_ownership",
    "core.customer_site",
    "core.machine_site_history",
    "pre.financer",
    "core.audit_log",
]
URL = "/api/v1/svc/machine-models"
OTHER_BRAND = PRINCIPAL + 1
USED_MODEL, FREE_MODEL, UNMAPPED_MODEL, OTHER_BRAND_MODEL = 1, 2, 3, 4

CONFIGURER = {"core.machine.view", "core.machine.manage", "svc.config.manage"}
MACHINE_DESK = {"core.machine.view", "core.machine.manage"}


@pytest.fixture
def db() -> Engine:
    engine = sqlite_engine(TABLES)
    insert_row(engine, "core.company", id=COMPANY, code="TRISHUL", legal_name="Trishul", trade_name="Trishul")
    insert_row(engine, "core.branch", id=BRANCH, company_id=COMPANY, code="BBSR", name="Bhubaneswar")
    insert_row(engine, "core.principal", id=PRINCIPAL, code="TATA_HITACHI", name="Tata Hitachi")
    insert_row(engine, "core.principal", id=OTHER_BRAND, code="ELGI", name="ELGi")
    for model_id, code, name, brand, line in (
        (USED_MODEL, "EX-200", "EX 200 Infra", PRINCIPAL, "Excavator"),
        (FREE_MODEL, "TH-76", "TH 76 Backhoe", PRINCIPAL, "Backhoe loader"),
        (UNMAPPED_MODEL, "UNMAPPED", "Model not yet identified", PRINCIPAL, "Other"),
        (OTHER_BRAND_MODEL, "EG-30", "EG 30 compressor", OTHER_BRAND, "Air compressor"),
    ):
        insert_row(
            engine,
            "core.machine_model",
            id=model_id,
            model_code=code,
            model_name=name,
            principal_id=brand,
            product_line=line,
        )
    insert_row(
        engine,
        "core.machine_unit",
        id=1,
        serial_number="SN-1",
        model_id=USED_MODEL,
        principal_id=PRINCIPAL,
        status="Sold",
    )
    insert_row(engine, "core.app_user", id=ACTOR_ID, username="desk@trishul.co", cognito_sub="sub-desk")
    return engine


@pytest.fixture
def admin(settings: Settings, db: Engine) -> Iterator[TestClient]:
    with make_client(settings, db, CONFIGURER) as client:
        yield client


@pytest.fixture
def desk(settings: Settings, db: Engine) -> Iterator[TestClient]:
    with make_client(settings, db, MACHINE_DESK) as client:
        yield client


def body(**changes: Any) -> dict[str, Any]:
    return {
        "modelCode": "ex-210 lc",
        "modelName": "EX 210 LC",
        "productLine": "Excavator",
        "principalId": PRINCIPAL,
        "defaultWarrantyMonths": 12,
        "defaultWarrantyHours": 2000,
    } | changes


def model(client: TestClient, model_id: int) -> dict[str, Any]:
    items: list[dict[str, Any]] = client.get(URL, params={"status": "all"}).json()
    return next(m for m in items if m["id"] == model_id)


def test_list_by_brand_with_machine_counts_and_search(admin: TestClient) -> None:
    items = admin.get(URL).json()
    # No brand selected: every brand, by product line then code.
    assert [m["modelCode"] for m in items] == ["EG-30", "TH-76", "EX-200", "UNMAPPED"]
    used = next(m for m in items if m["id"] == USED_MODEL)
    assert (used["machineCount"], used["brandName"]) == (1, "Tata Hitachi")

    elgi = admin.get(URL, headers={"X-Principal-Id": str(OTHER_BRAND)}).json()
    assert [m["modelCode"] for m in elgi] == ["EG-30"]
    assert [m["modelCode"] for m in admin.get(URL, params={"q": "backhoe"}).json()] == ["TH-76"]

    options = admin.get(f"{URL}/form-options").json()
    assert [b["name"] for b in options["brands"]] == ["ELGi", "Tata Hitachi"]
    assert "Wheel loader" in options["productLines"]


def test_add_model_shows_in_machine_form_dropdown(admin: TestClient) -> None:
    response = admin.post(URL, json=body())
    assert response.status_code == 201, response.text
    created = response.json()
    assert (created["modelCode"], created["machineCount"], created["isActive"]) == ("EX-210 LC", 0, True)

    dropdown = admin.get("/api/v1/svc/machines/form-options").json()["models"]
    assert "EX-210 LC" in {m["modelCode"] for m in dropdown}


def test_codes_are_unique_across_brands_without_case(admin: TestClient) -> None:
    response = admin.post(URL, json=body(modelCode="eg-30"))
    assert response.status_code == 409
    assert "already in use" in response.json()["detail"]

    current = model(admin, FREE_MODEL)
    clash = admin.put(f"{URL}/{FREE_MODEL}", json=body(modelCode="EX-200"), headers=if_match(current))
    assert clash.status_code == 409


def test_change_model_with_if_match(admin: TestClient) -> None:
    current = model(admin, FREE_MODEL)
    assert admin.put(f"{URL}/{FREE_MODEL}", json=body()).status_code == 428

    changed = admin.put(
        f"{URL}/{FREE_MODEL}",
        json=body(modelCode="TH-76", modelName="TH 76 Smart", productLine="Backhoe loader", principalId=OTHER_BRAND),
        headers=if_match(current),
    )
    assert changed.status_code == 200, changed.text
    assert (changed.json()["modelName"], changed.json()["brandName"]) == ("TH 76 Smart", "ELGi")


def test_brand_of_a_used_model_cannot_change(admin: TestClient) -> None:
    current = model(admin, USED_MODEL)
    response = admin.put(
        f"{URL}/{USED_MODEL}",
        json=body(modelCode="EX-200", principalId=OTHER_BRAND),
        headers=if_match(current),
    )
    assert response.status_code == 400
    assert "principalId" in response.json()["errors"]

    renamed = admin.put(
        f"{URL}/{USED_MODEL}", json=body(modelCode="EX-200", modelName="EX 200 Super"), headers=if_match(current)
    )
    assert renamed.status_code == 200, renamed.text


def test_retire_and_bring_back(admin: TestClient) -> None:
    retired = admin.post(f"{URL}/{USED_MODEL}/deactivate")
    assert retired.status_code == 200 and retired.json()["isActive"] is False
    assert USED_MODEL not in {m["id"] for m in admin.get(URL).json()}
    assert USED_MODEL in {m["id"] for m in admin.get(URL, params={"status": "inactive"}).json()}
    assert USED_MODEL not in {m["id"] for m in admin.get("/api/v1/svc/machines/form-options").json()["models"]}

    # The machine of a retired model can still be saved with its model unchanged.
    machine = admin.get("/api/v1/svc/machines/1").json()
    saved = admin.patch(
        "/api/v1/svc/machines/1", json={"modelId": USED_MODEL, "serialNumber": "SN-1"}, headers=if_match(machine)
    )
    assert saved.status_code == 200, saved.text

    assert admin.post(f"{URL}/{USED_MODEL}/activate").json()["isActive"] is True


def test_unmapped_model_is_protected(admin: TestClient) -> None:
    assert admin.post(f"{URL}/{UNMAPPED_MODEL}/deactivate").status_code == 400
    current = model(admin, UNMAPPED_MODEL)
    response = admin.put(
        f"{URL}/{UNMAPPED_MODEL}", json=body(modelCode="UNKNOWN", productLine="Other"), headers=if_match(current)
    )
    assert response.status_code == 400
    assert "modelCode" in response.json()["errors"]


def test_validation_and_not_found(admin: TestClient) -> None:
    assert admin.post(URL, json=body(productLine="Crane")).status_code == 422
    assert admin.post(URL, json=body(modelCode="")).status_code == 422
    assert admin.post(URL, json=body(principalId=999)).status_code == 400
    assert admin.post(f"{URL}/999/deactivate").status_code == 404


def test_machine_desk_can_list_but_not_change(desk: TestClient) -> None:
    assert desk.get(URL).status_code == 200
    assert desk.post(URL, json=body()).status_code == 403
    assert desk.get(f"{URL}/form-options").status_code == 403
    assert desk.post(f"{URL}/{FREE_MODEL}/deactivate").status_code == 403
