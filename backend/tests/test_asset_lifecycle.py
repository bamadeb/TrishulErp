"""Asset life cycle (client point 12.5): maintenance contracts and their renewals, the service log with its cost and
next service, the register's AMC / service columns, the asset reports and Excel export, and the asset alerts."""

import datetime as dt
import io
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from trishul_api.modules.alerts.conditions import Scope, evaluate
from trishul_api.modules.hr.assets.reports import age_band
from trishul_api.modules.hr.assets.service import amc_status, service_status

from . import test_assets as base
from .test_assets import (
    ANGUL,
    ASHA,
    ASSETS,
    BBSR,
    FURNITURE,
    SUPPLIER,
    TODAY,
    TRISHUL,
    URL,
    add,
    days,
    listed,
)
from .test_company_documents import match

# The asset register's fixtures, shared with these tests.
admin = base.admin
clients = base.clients
db = base.db

STALE = {"If-Match": '"AAAAAAAAAAA="'}


def ago(n: int) -> str:
    return (TODAY - dt.timedelta(days=n)).isoformat()


def post(client: TestClient, path: str, expect: int = 200, **body: Any) -> dict[str, Any]:
    response = client.post(path, json=body)
    assert response.status_code == expect, response.text
    result: dict[str, Any] = response.json()
    return result


def test_status_rules() -> None:
    d = dt.date
    today = d(2026, 12, 28)
    assert amc_status(None, d(2027, 1, 27), today) == "Ending soon"
    assert amc_status(d(2027, 2, 1), d(2028, 1, 31), today) == "Upcoming"
    assert amc_status(None, d(2026, 12, 27), today) == "Ended"
    assert amc_status(d(2026, 1, 1), d(2027, 6, 1), today) == "Active"
    assert service_status(d(2027, 1, 4), today) == "Due soon"
    assert service_status(d(2027, 1, 5), today) is None
    assert service_status(d(2026, 12, 27), today) == "Overdue"
    assert [age_band(m) for m in (None, 11, 12, 35, 36, 59, 60)] == [
        "Date not known",
        "Under 1 year",
        "1 to 3 years",
        "1 to 3 years",
        "3 to 5 years",
        "3 to 5 years",
        "Over 5 years",
    ]


def test_amc_contracts_and_renewal(admin: TestClient) -> None:
    ac = add(admin, assetCategoryId=FURNITURE, description="Split AC", warrantyEndDate=None)
    base = f"{ASSETS}/{ac['id']}/amc"
    post(admin, base, 400, endDate=days(300))  # no vendor
    post(admin, base, 400, vendorName="CoolCare", startDate=days(10), endDate=days(5))
    first = post(
        admin,
        base,
        supplierId=SUPPLIER,
        contractNo="AMC-1",
        startDate=ago(340),
        endDate=days(25),
        cost="12000",
        visitsIncluded=4,
    )
    [amc] = first["amcs"]
    assert (amc["vendor"], amc["status"], amc["daysLeft"], amc["visitsUsed"]) == ("Dell India", "Ending soon", 25, 0)
    assert (first["amcEndDate"], first["amcStatus"]) == (days(25), "Ending soon")

    renewed = post(admin, base, vendorName="CoolCare", contractNo="AMC-2", startDate=days(26), endDate=days(390))
    assert [a["contractNo"] for a in renewed["amcs"]] == ["AMC-2", "AMC-1"]
    assert (renewed["amcEndDate"], renewed["amcStatus"]) == (days(390), "Upcoming")  # the latest contract counts

    body = {"vendorName": "CoolCare Services", "contractNo": "AMC-2", "endDate": days(400)}
    assert admin.put(f"{URL}/asset-amcs/{renewed['amcs'][0]['id']}", json=body, headers=STALE).status_code == 409
    fixed = admin.put(f"{URL}/asset-amcs/{renewed['amcs'][0]['id']}", json=body, headers=match(renewed["amcs"][0]))
    assert fixed.status_code == 200 and fixed.json()["amcs"][0]["vendor"] == "CoolCare Services"

    # A contract that services were recorded under can't be removed; an unused one can.
    post(
        admin,
        f"{ASSETS}/{ac['id']}/maintenance",
        maintenanceDate=ago(30),
        maintenanceType="AMC visit",
        description="Gas top-up",
        assetAmcId=amc["id"],
    )
    post(admin, f"{URL}/asset-amcs/{amc['id']}/remove", 400)
    after = post(admin, f"{URL}/asset-amcs/{fixed.json()['amcs'][0]['id']}/remove")
    assert [a["contractNo"] for a in after["amcs"]] == ["AMC-1"]
    assert after["amcs"][0]["visitsUsed"] == 1


def test_service_log_cost_and_next_service(admin: TestClient) -> None:
    laptop = add(admin)
    base = f"{ASSETS}/{laptop['id']}/maintenance"
    post(admin, base, 400, maintenanceDate=days(1), maintenanceType="Breakdown", description="x")  # in the future
    post(admin, base, 400, maintenanceDate=ago(5), maintenanceType="Breakdown", description="x", nextDueDate=ago(6))
    post(admin, base, 422, maintenanceDate=ago(5), maintenanceType="Repaint", description="x")  # unknown kind
    post(
        admin,
        base,
        maintenanceDate=ago(400),
        maintenanceType="Breakdown",
        description="Keyboard",
        cost="2500",
        vendorName="Local shop",
        downtimeDays=3,
    )
    latest = post(
        admin,
        base,
        maintenanceDate=ago(30),
        maintenanceType="Preventive",
        description="Clean-up",
        cost="800",
        supplierId=SUPPLIER,
        nextDueDate=days(5),
    )
    assert [m["description"] for m in latest["maintenance"]] == ["Clean-up", "Keyboard"]
    assert latest["maintenance"][0]["vendor"] == "Dell India"
    assert (latest["maintenanceCost"], latest["maintenanceCost12Months"]) == ("3300.00", "800.00")
    assert (latest["nextServiceDate"], latest["serviceStatus"]) == (days(5), "Due soon")
    row = listed(admin)[0]
    assert (row["maintenanceCost"], row["serviceStatus"]) == ("3300.00", "Due soon")

    record = latest["maintenance"][0]
    body = {
        "maintenanceDate": ago(30),
        "maintenanceType": "Preventive",
        "description": "Clean-up and RAM",
        "cost": "1800",
        "nextDueDate": None,
    }
    fixed = admin.put(f"{URL}/asset-maintenance/{record['id']}", json=body, headers=match(record))
    assert fixed.status_code == 200, fixed.text
    assert (fixed.json()["maintenanceCost"], fixed.json()["nextServiceDate"]) == ("4300.00", None)
    gone = post(admin, f"{URL}/asset-maintenance/{record['id']}/remove")
    assert [m["description"] for m in gone["maintenance"]] == ["Keyboard"]


def test_reports_and_export(admin: TestClient) -> None:
    old = add(admin, purchaseDate=ago(6 * 365), purchaseValue="40000", warrantyEndDate=None)
    add(
        admin,
        assetCategoryId=FURNITURE,
        description="Desk",
        purchaseDate=None,
        purchaseValue=None,
        warrantyEndDate=None,
        branchId=ANGUL,
    )
    new = add(admin, purchaseDate=ago(100), purchaseValue="70000")
    post(
        admin,
        f"{ASSETS}/{old['id']}/maintenance",
        maintenanceDate=ago(30),
        maintenanceType="Breakdown",
        description="Board",
        cost="20000",
    )
    post(
        admin,
        f"{ASSETS}/{new['id']}/maintenance",
        maintenanceDate=ago(500),
        maintenanceType="Inspection",
        description="Check",
        cost="1000",
    )
    gone = add(admin, purchaseValue="999999")
    post(admin, f"{ASSETS}/{gone['id']}/dispose", status="Disposed", disposalDate=days(0), disposalReason="Sold")

    report = admin.get(f"{URL}/asset-reports/summary").json()
    totals = report["totals"]
    assert (totals["assetCount"], totals["purchaseValue"], totals["maintenanceCost"]) == (3, "110000.00", "21000.00")
    assert totals["maintenanceCost12Months"] == "20000.00"
    assert (totals["replacementDue"], totals["warrantyEnding"]) == (1, 1)  # the 6-year-old laptop; the new one
    assert [(g["name"], g["assetCount"]) for g in report["byCategory"]] == [("Computers and IT", 2), ("Furniture", 1)]
    assert [(g["name"], g["assetCount"]) for g in report["byBranch"]] == [("Bhubaneswar", 2), ("Angul", 1)]
    assert {b["band"]: b["assetCount"] for b in report["byAge"]} == {
        "Under 1 year": 1,
        "1 to 3 years": 0,
        "3 to 5 years": 0,
        "Over 5 years": 1,
        "Date not known": 1,
    }
    assert [(c["assetTag"], c["costRatioPercent"]) for c in report["costliest"]] == [
        (old["assetTag"], 50),
        (new["assetTag"], 1),
    ]

    export = admin.get(f"{URL}/asset-reports/register-export")
    assert export.status_code == 200
    sheet = load_workbook(io.BytesIO(export.content)).active
    assert sheet is not None
    rows = list(sheet.iter_rows(values_only=True))
    assert rows[0][:3] == ("Asset tag", "Description", "Category") and len(rows) == 4


def test_asset_alert_conditions(db: Engine, admin: TestClient) -> None:
    laptop = add(admin, warrantyEndDate=days(20), responsibleEmployeeId=ASHA)
    add(admin, description="Old PC", purchaseDate=ago(6 * 365), warrantyEndDate=None)
    ac = add(admin, assetCategoryId=FURNITURE, description="AC", warrantyEndDate=None, branchId=ANGUL)
    post(admin, f"{ASSETS}/{ac['id']}/amc", vendorName="CoolCare", endDate=days(10))
    post(
        admin,
        f"{ASSETS}/{laptop['id']}/maintenance",
        maintenanceDate=ago(170),
        maintenanceType="Preventive",
        description="Service",
        nextDueDate=ago(2),
    )
    now = dt.datetime.combine(TODAY, dt.time(9))
    scope = Scope(company_id=TRISHUL)
    with Session(db) as session:
        warranty = evaluate(session, "ASSET_WARRANTY_EXPIRY", scope, {"daysBefore": 30}, now)
        assert [(c.entity_id, c.responsible_employee_id) for c in warranty] == [(laptop["id"], ASHA)]
        assert warranty[0].dedupe_key == f"hr.asset:{laptop['id']}:warranty:{days(20)}"
        assert evaluate(session, "ASSET_WARRANTY_EXPIRY", scope, {"daysBefore": 10}, now) == []

        [amc] = evaluate(session, "ASSET_AMC_EXPIRY", scope, {"daysBefore": 30}, now)
        assert (amc.entity_id, amc.branch_id) == (ac["id"], ANGUL)
        assert (
            evaluate(session, "ASSET_AMC_EXPIRY", Scope(company_id=TRISHUL, branch_id=BBSR), {"daysBefore": 30}, now)
            == []
        )

        [service] = evaluate(session, "ASSET_SERVICE_DUE", scope, {"daysBefore": 7}, now)
        assert service.title.startswith("Service overdue")

        [replace] = evaluate(session, "ASSET_REPLACEMENT_DUE", scope, {"daysBefore": 90}, now)
        assert "Old PC" in replace.message
        assert (
            evaluate(
                session, "ASSET_REPLACEMENT_DUE", Scope(company_id=TRISHUL, principal_id=1), {"daysBefore": 90}, now
            )
            == []
        )

    # Renewing the contract and recording the service clear their conditions.
    post(admin, f"{ASSETS}/{ac['id']}/amc", vendorName="CoolCare", startDate=days(11), endDate=days(376))
    post(
        admin,
        f"{ASSETS}/{laptop['id']}/maintenance",
        maintenanceDate=days(0),
        maintenanceType="Preventive",
        description="Service",
        nextDueDate=days(180),
    )
    with Session(db) as session:
        assert evaluate(session, "ASSET_AMC_EXPIRY", scope, {"daysBefore": 30}, now) == []
        assert evaluate(session, "ASSET_SERVICE_DUE", scope, {"daysBefore": 7}, now) == []


@pytest.mark.parametrize("path", ["/amc", "/maintenance"])
def test_view_only_users_cannot_record(clients: Any, admin: TestClient, path: str) -> None:
    asset = add(admin)
    viewer = clients(frozenset({"hr.asset.view"}))
    body = (
        {"vendorName": "X", "endDate": days(10)}
        if path == "/amc"
        else {"maintenanceDate": days(0), "maintenanceType": "Inspection", "description": "x"}
    )
    assert viewer.post(f"{ASSETS}/{asset['id']}{path}", json=body).status_code == 403
    assert viewer.get(f"{URL}/asset-reports/summary").status_code == 200
