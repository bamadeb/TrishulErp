"""The asset register (client points 12.3 and 12.5): categories and tags, the assign / return / transfer / repair /
dispose life cycle with its history, branch visibility, age, warranty and replacement, the employee's holdings,
loading the list from Excel, and an asset's papers in the company document register."""

import datetime as dt
import io
from collections.abc import Iterator
from contextlib import ExitStack
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
from sqlalchemy import Engine

from trishul_api.config import Settings
from trishul_api.modules.hr.assets.service import add_months, months_between, replacement_due, warranty_status

from .sqlite_db import insert_row, sqlite_engine
from .test_company_documents import make_client, match

TABLES = [
    "core.company",
    "core.state",
    "core.region",
    "core.branch",
    "core.principal",
    "core.employee",
    "core.app_user",
    "core.supplier",
    "core.attachment",
    "core.audit_log",
    "hr.department",
    "hr.asset_category",
    "hr.asset",
    "hr.asset_assignment",
    "hr.asset_movement",
    "hr.asset_amc",
    "hr.asset_maintenance",
    "hr.asset_verification",
    "hr.asset_verification_line",
    "core.document_type",
    "core.company_document",
]
URL = "/api/v1/hr"
ASSETS = f"{URL}/assets"
TODAY = dt.date.today()
TRISHUL, BBSR, ANGUL = 1, 10, 20
IT, FURNITURE, OLD_KIND = 1, 2, 3
ASHA, RAVI = 7, 8
ACCOUNTS = 5
SUPPLIER = 4
VEHICLE_RC = 9

MANAGE = frozenset({"hr.asset.view", "hr.asset.manage"})
VIEW = frozenset({"hr.asset.view"})


def days(n: int) -> str:
    return (TODAY + dt.timedelta(days=n)).isoformat()


@pytest.fixture
def db() -> Engine:
    engine = sqlite_engine(TABLES)
    insert_row(engine, "core.company", id=TRISHUL, code="TRISHUL", legal_name="Trishul Techno", trade_name="Trishul")
    insert_row(engine, "core.state", id=1, name="Odisha")
    for branch_id, code, name in ((BBSR, "BBSR", "Bhubaneswar"), (ANGUL, "ANGUL", "Angul")):
        insert_row(
            engine,
            "core.branch",
            id=branch_id,
            company_id=TRISHUL,
            state_id=1,
            code=code,
            name=name,
            branch_type="Branch",
        )
    for employee_id, code, first in ((ASHA, "E007", "Asha"), (RAVI, "E008", "Ravi")):
        insert_row(
            engine,
            "core.employee",
            id=employee_id,
            employee_code=code,
            first_name=first,
            last_name="Rout",
            branch_id=BBSR,
        )
    insert_row(engine, "core.app_user", id=1, username="admin@trishul.co")
    insert_row(engine, "core.supplier", id=SUPPLIER, code="DELL", name="Dell India")
    insert_row(engine, "hr.department", id=ACCOUNTS, code="ACC", name="Accounts")
    for category_id, code, name, prefix, life, active in (
        (IT, "IT", "Computers and IT", "IT", 48, True),
        (FURNITURE, "FURNITURE", "Furniture", "FUR", 120, True),
        (OLD_KIND, "OLD", "Old kind", "OLD", None, False),
    ):
        insert_row(
            engine,
            "hr.asset_category",
            id=category_id,
            code=code,
            name=name,
            tag_prefix=prefix,
            default_life_months=life,
            is_active=active,
        )
    insert_row(
        engine,
        "core.document_type",
        id=VEHICLE_RC,
        code="VEHICLE_RC",
        name="Vehicle RC",
        document_group="Vehicle",
        applies_to="Asset",
        has_expiry=True,
        reminder_days=60,
        is_active=True,
    )
    return engine


@pytest.fixture
def clients(settings: Settings, db: Engine) -> Iterator[Any]:
    with ExitStack() as stack:

        def open_client(permissions: frozenset[str], **scope: Any) -> TestClient:
            return stack.enter_context(make_client(settings, db, permissions, **scope))

        yield open_client


@pytest.fixture
def admin(clients: Any) -> TestClient:
    client: TestClient = clients(MANAGE | {"core.company_document.view", "core.company_document.manage"})
    return client


def add(client: TestClient, **changes: Any) -> dict[str, Any]:
    body = {
        "assetCategoryId": IT,
        "description": "Dell Latitude laptop",
        "make": "Dell",
        "serialNo": "5CD1",
        "branchId": BBSR,
        "purchaseDate": (TODAY - dt.timedelta(days=400)).isoformat(),
        "purchaseValue": "68500.00",
        "supplierId": SUPPLIER,
        "warrantyEndDate": days(20),
    } | changes
    response = client.post(ASSETS, json=body)
    assert response.status_code == 201, response.text
    asset: dict[str, Any] = response.json()
    return asset


def act(client: TestClient, asset: dict[str, Any], action: str, expect: int = 200, **body: Any) -> dict[str, Any]:
    response = client.post(f"{ASSETS}/{asset['id']}/{action}", json=body)
    assert response.status_code == expect, response.text
    result: dict[str, Any] = response.json()
    return result


def listed(client: TestClient, **query: Any) -> list[dict[str, Any]]:
    response = client.get(ASSETS, params=query)
    assert response.status_code == 200, response.text
    items: list[dict[str, Any]] = response.json()["items"]
    return items


# ---------------------------------------------------------------- rules


def test_date_rules() -> None:
    d = dt.date
    assert add_months(d(2024, 1, 31), 1) == d(2024, 2, 29)
    assert add_months(d(2025, 4, 15), 48) == d(2029, 4, 15)
    assert months_between(d(2025, 4, 15), d(2026, 4, 14)) == 11
    assert months_between(d(2025, 4, 15), d(2026, 4, 15)) == 12
    assert replacement_due(None, d(2025, 4, 15), None, 48) == d(2029, 4, 15)  # the category's life
    assert replacement_due(None, d(2025, 4, 15), 24, 48) == d(2027, 4, 15)  # the asset's own life wins
    assert replacement_due(d(2026, 1, 1), d(2025, 4, 15), 24, 48) == d(2026, 1, 1)  # as entered
    assert replacement_due(None, None, 24, 48) is None
    today = d(2026, 12, 28)
    assert warranty_status(d(2027, 1, 27), today) == "Ending soon"
    assert warranty_status(d(2027, 3, 1), today) == "Under warranty"
    assert warranty_status(d(2026, 12, 27), today) == "Expired"


# ---------------------------------------------------------------- register


def test_add_assets_with_tags_age_and_warranty(admin: TestClient) -> None:
    first = add(admin)
    assert first["assetTag"] == "IT-00001"
    assert (first["status"], first["condition"], first["companyName"]) == ("In store", "Good", "Trishul Techno")
    assert first["ageMonths"] == months_between(TODAY - dt.timedelta(days=400), TODAY)
    assert first["warrantyStatus"] == "Ending soon"
    assert first["supplierName"] == "Dell India"
    assert first["replacementDueDate"] == add_months(TODAY - dt.timedelta(days=400), 48).isoformat()
    assert add(admin, serialNo="5CD2")["assetTag"] == "IT-00002"
    assert (
        add(admin, assetCategoryId=FURNITURE, description="Office chair", warrantyEndDate=None)["assetTag"]
        == "FUR-00001"
    )
    assert add(admin, assetTag="it-9000", serialNo="X")["assetTag"] == "IT-9000"
    assert add(admin)["assetTag"] == "IT-09001"  # numbering continues after the highest
    assert (
        admin.post(
            ASSETS, json={"assetCategoryId": IT, "assetTag": "IT-9000", "description": "x", "branchId": BBSR}
        ).status_code
        == 409
    )

    assert [a["assetTag"] for a in listed(admin, assetCategoryId=FURNITURE)] == ["FUR-00001"]
    assert len(listed(admin, warrantyWithinDays=30)) == 4
    assert [a["assetTag"] for a in listed(admin, search="chair")] == ["FUR-00001"]
    assert listed(admin, sort="-assetTag")[0]["assetTag"] == "IT-9000"


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"assetCategoryId": OLD_KIND}, "assetCategoryId"),
        ({"branchId": 999}, "branchId"),
        ({"purchaseDate": days(1)}, "purchaseDate"),
        ({"warrantyEndDate": (TODAY - dt.timedelta(days=500)).isoformat()}, "warrantyEndDate"),
        ({"supplierId": 999}, "supplierId"),
        ({"departmentId": 999}, "departmentId"),
    ],
)
def test_add_refuses(admin: TestClient, changes: dict[str, Any], field: str) -> None:
    response = admin.post(
        ASSETS,
        json={
            "assetCategoryId": IT,
            "description": "x",
            "branchId": BBSR,
            "purchaseDate": (TODAY - dt.timedelta(days=400)).isoformat(),
        }
        | changes,
    )
    assert response.status_code == 400, response.text
    assert field in response.json()["errors"]


def test_assign_return_and_history(admin: TestClient) -> None:
    asset = add(admin)
    assigned = act(admin, asset, "assign", employeeId=ASHA, assignedOn=days(-30), conditionOnIssue="New")
    assert (assigned["status"], assigned["holderName"]) == ("Assigned", "Asha Rout (E007)")
    act(admin, asset, "assign", 400, employeeId=RAVI, assignedOn=days(0))  # held already
    act(admin, asset, "repair", 400, inRepair=True)  # take it back first
    assert [a["assetTag"] for a in listed(admin, holderEmployeeId=ASHA)] == [asset["assetTag"]]

    act(admin, asset, "return", 400, returnedOn=days(-31))  # before it was given out
    back = act(
        admin,
        asset,
        "return",
        returnedOn=days(-1),
        conditionOnReturn="Screen scratched",
        condition="Fair",
        toRepair=True,
    )
    assert (back["status"], back["condition"], back["holderName"]) == ("Repair", "Fair", None)
    act(admin, asset, "repair", inRepair=False)
    again = act(admin, asset, "assign", employeeId=RAVI, assignedOn=days(0))
    assert [(a["employeeName"], a["returnedOn"]) for a in again["assignments"]] == [
        ("Ravi Rout (E008)", None),
        ("Asha Rout (E007)", days(-1)),
    ]
    assert again["assignments"][1]["conditionOnReturn"] == "Screen scratched"

    held = admin.get(f"{URL}/employees/{ASHA}/assets").json()
    assert [(h["assetTag"], h["returnedOn"]) for h in held] == [(asset["assetTag"], days(-1))]


def test_transfer_keeps_location_history(admin: TestClient) -> None:
    asset = add(admin, locationText="Accounts room")
    moved = act(
        admin,
        asset,
        "transfer",
        movedOn=days(0),
        branchId=ANGUL,
        locationText="Store",
        departmentId=ACCOUNTS,
        reason="New branch",
    )
    assert (moved["branchName"], moved["locationText"], moved["departmentName"]) == ("Angul", "Store", "Accounts")
    assert [(m["fromText"], m["toText"]) for m in moved["movements"]] == [
        ("Bhubaneswar · Accounts room", "Angul · Store · Accounts")
    ]
    act(admin, asset, "transfer", 400, movedOn=days(0), branchId=ANGUL, locationText="Store", departmentId=ACCOUNTS)
    assert [a["id"] for a in listed(admin, branchId=ANGUL)] == [asset["id"]]


def test_dispose_takes_it_back_and_hides_it(admin: TestClient) -> None:
    asset = add(admin)
    act(admin, asset, "assign", employeeId=ASHA, assignedOn=days(-10))
    gone = act(admin, asset, "dispose", status="Lost", disposalDate=days(0), disposalReason="Stolen from car")
    assert (gone["status"], gone["holderName"], gone["disposalReason"]) == ("Lost", None, "Stolen from car")
    assert gone["assignments"][0]["conditionOnReturn"] == "Lost: Stolen from car"
    assert listed(admin) == []
    assert [a["status"] for a in listed(admin, includeDisposed=True)] == ["Lost"]
    act(admin, asset, "dispose", 400, status="Disposed", disposalDate=days(0), disposalReason="Again")
    act(admin, asset, "transfer", 400, movedOn=days(0), branchId=ANGUL)


def test_correct_details(admin: TestClient) -> None:
    asset = add(admin)
    body = {
        "assetCategoryId": IT,
        "assetTag": "IT-LAP-1",
        "description": "Dell Latitude 5440",
        "condition": "Poor",
        "expectedLifeMonths": 24,
    }
    assert admin.put(f"{ASSETS}/{asset['id']}", json=body, headers={"If-Match": '"AAAAAAAAAAA="'}).status_code == 409
    response = admin.put(f"{ASSETS}/{asset['id']}", json=body, headers=match(asset))
    assert response.status_code == 200, response.text
    fixed = response.json()
    assert (fixed["assetTag"], fixed["condition"], fixed["expectedLifeMonths"]) == ("IT-LAP-1", "Poor", 24)
    assert fixed["replacementStatus"] is None  # 400 days into 24 months
    assert fixed["supplierId"] is None  # a correction sends every field


def test_replacement_due_filter(admin: TestClient) -> None:
    old = add(admin, purchaseDate=(TODAY - dt.timedelta(days=5 * 365)).isoformat(), warrantyEndDate=None)
    soon = add(
        admin, purchaseDate=add_months(TODAY, -48).isoformat(), replacementDueDate=days(30), warrantyEndDate=None
    )
    add(admin)
    assert [a["id"] for a in listed(admin, replacement="Due")] == [old["id"]]
    assert {a["id"] for a in listed(admin, replacement="Due soon")} == {old["id"], soon["id"]}


def test_branch_limited_and_view_only_users(clients: Any, admin: TestClient) -> None:
    mine = add(admin)
    other = add(admin, branchId=ANGUL)
    local = clients(MANAGE, branch_ids=frozenset({BBSR}))
    assert [a["id"] for a in listed(local)] == [mine["id"]]
    assert local.get(f"{ASSETS}/{other['id']}").status_code == 404
    assert local.post(ASSETS, json={"assetCategoryId": IT, "description": "x", "branchId": ANGUL}).status_code == 403
    act(local, mine, "transfer", 403, movedOn=days(0), branchId=ANGUL)
    viewer = clients(VIEW)
    assert viewer.get(f"{ASSETS}/{mine['id']}").json()["canEdit"] is False
    act(viewer, mine, "assign", 403, employeeId=ASHA, assignedOn=days(0))
    assert clients(frozenset({"core.employee.view"})).get(f"{URL}/employees/{ASHA}/assets").status_code == 200
    assert clients(frozenset()).get(ASSETS).status_code == 403


def test_categories(admin: TestClient) -> None:
    add(admin)
    categories = admin.get(f"{URL}/asset-categories").json()
    assert [(c["code"], c["assetCount"]) for c in categories] == [("IT", 1), ("FURNITURE", 0)]
    body = {"code": "ac", "name": "Air conditioners", "tagPrefix": "ac", "defaultLifeMonths": 96, "amcExpected": True}
    created = admin.post(f"{URL}/asset-categories", json=body)
    assert created.status_code == 201 and created.json()["tagPrefix"] == "AC"
    assert admin.post(f"{URL}/asset-categories", json=body).status_code == 409


# ---------------------------------------------------------------- import


def _sheet(rows: list[list[Any]]) -> bytes:
    from trishul_api.modules.hr.assets.imports import HEADERS

    book = Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.append(HEADERS)
    for row in rows:
        sheet.append(row)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def _row(**values: Any) -> list[Any]:
    from trishul_api.modules.hr.assets.imports import HEADERS

    defaults = {"Category": "IT", "Description": "Laptop", "Branch": "BBSR"}
    merged = defaults | values
    return [merged.get(h) for h in HEADERS]


def test_import_preview_then_load(admin: TestClient) -> None:
    template = admin.get(f"{URL}/asset-imports/template")
    assert template.status_code == 200
    assert load_workbook(io.BytesIO(template.content)).sheetnames == ["Assets", "Read me"]

    bad = _sheet(
        [
            _row(),
            _row(Category="Spaceship"),
            _row(Branch="Mars", **{"Purchase date": "31-02-2025"}),
            _row(**{"Assigned to": "E999", "Condition": "Shiny"}),
        ]
    )
    files = {"file": ("assets.xlsx", bad, "application/octet-stream")}
    preview = admin.post(f"{URL}/asset-imports/preview", files=files).json()
    assert (preview["valid"], preview["invalid"], preview["created"]) == (1, 3, 0)
    assert preview["rows"][1]["errors"] == ["Category 'Spaceship' is not known."]
    assert len(preview["rows"][2]["errors"]) == 2 and len(preview["rows"][3]["errors"]) == 2
    refused = admin.post(f"{URL}/asset-imports", files=files)
    assert refused.status_code == 201 and refused.json()["created"] == 0
    assert listed(admin) == []  # nothing loaded while any row has an error

    good = _sheet(
        [
            _row(**{"Purchase value": 68500, "Purchase date": dt.datetime(2025, 4, 15), "Assigned to": "E007"}),
            _row(Category="Furniture", Description="Chair", Branch="Angul", Department="ACC"),
            _row(**{"Asset tag": "IT-LEGACY-7"}),
        ]
    )
    loaded = admin.post(f"{URL}/asset-imports", files={"file": ("assets.xlsx", good, "application/octet-stream")})
    assert loaded.status_code == 201, loaded.text
    result = loaded.json()
    assert (result["created"], [r["assetTag"] for r in result["rows"]]) == (3, ["IT-00001", "FUR-00001", "IT-LEGACY-7"])
    assert result["rows"][0]["holderName"] == "Asha Rout"
    held = {a["assetTag"]: a for a in listed(admin)}
    assert (held["IT-00001"]["status"], held["IT-00001"]["holderName"]) == ("Assigned", "Asha Rout (E007)")
    assert held["FUR-00001"]["departmentName"] == "Accounts"

    again = admin.post(
        f"{URL}/asset-imports/preview",
        files={"file": ("a.xlsx", _sheet([_row(**{"Asset tag": "IT-LEGACY-7"})]), "application/octet-stream")},
    ).json()
    assert again["rows"][0]["errors"] == ["Asset tag IT-LEGACY-7 is already in the register."]
    notexcel = admin.post(f"{URL}/asset-imports/preview", files={"file": ("a.csv", b"a,b\n1,2", "text/csv")})
    assert notexcel.status_code == 400


# ---------------------------------------------------------------- papers


def test_asset_documents_in_the_company_register(clients: Any, admin: TestClient) -> None:
    van = add(admin, assetCategoryId=FURNITURE, description="Service van", branchId=ANGUL)
    options = admin.get("/api/v1/core/company-documents/form-options").json()
    assert [a["id"] for a in options["assets"]] == [van["id"]]
    response = admin.post(
        "/api/v1/core/company-documents",
        json={"documentTypeId": VEHICLE_RC, "assetId": van["id"], "title": "Van RC", "expiryDate": days(900)},
    )
    assert response.status_code == 201, response.text
    rc = response.json()
    assert (rc["ownerLabel"], rc["branchId"], rc["companyId"]) == (f"{van['assetTag']} · Service van", ANGUL, TRISHUL)
    angul = clients(frozenset({"core.company_document.view"}), branch_ids=frozenset({ANGUL}))
    assert [d["id"] for d in angul.get("/api/v1/core/company-documents").json()["items"]] == [rc["id"]]
