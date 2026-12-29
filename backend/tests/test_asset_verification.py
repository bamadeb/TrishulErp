"""QR labels and physical verification of assets (client point 12.4): label PDFs, verification rounds at a branch,
scanning (found, damaged, moved, twice), marking by hand, closing, and who may do what."""

from typing import Any

from fastapi.testclient import TestClient

from trishul_api.modules.hr.assets.verification import tag_from_code

from . import test_assets as base
from .test_assets import ANGUL, ASHA, ASSETS, BBSR, URL, add, days

# The asset register's fixtures, shared with these tests.
admin = base.admin
clients = base.clients
db = base.db

ROUNDS = f"{URL}/asset-verifications"
VERIFY = frozenset({"hr.asset.view", "hr.asset.verify"})


def post(client: TestClient, path: str, expect: int = 200, **body: Any) -> dict[str, Any]:
    response = client.post(path, json=body)
    assert response.status_code == expect, response.text
    result: dict[str, Any] = response.json()
    return result


def test_tag_from_code() -> None:
    assert tag_from_code(" it-00001 ") == "IT-00001"
    assert tag_from_code("https://erp.example/compliance/assets/IT-00001") == "IT-00001"
    assert tag_from_code("ASSET:IT-00001") == "IT-00001"


def test_labels_pdf(admin: TestClient) -> None:
    first = add(admin)
    add(admin, branchId=ANGUL)
    for params in ({"assetIds": [first["id"]], "layout": "roll"}, {"branchId": BBSR}, {"assetCategoryId": 1}):
        response = admin.get(f"{URL}/asset-labels", params=params)
        assert response.status_code == 200, response.text
        assert response.headers["content-type"] == "application/pdf" and response.content.startswith(b"%PDF")
    assert admin.get(f"{URL}/asset-labels").status_code == 400  # nothing chosen
    assert admin.get(f"{URL}/asset-labels", params={"branchId": 999}).status_code == 400  # nothing to print


def test_verification_round(clients: Any, admin: TestClient) -> None:
    here = add(admin, serialNo="A")
    damaged = add(admin, serialNo="B")
    missing = add(admin, serialNo="C")
    elsewhere = add(admin, serialNo="D", branchId=ANGUL)
    gone = add(admin, serialNo="E")
    post(admin, f"{ASSETS}/{gone['id']}/dispose", status="Disposed", disposalDate=days(0), disposalReason="Sold")
    post(admin, f"{ASSETS}/{here['id']}/assign", employeeId=ASHA, assignedOn=days(0))

    checker = clients(VERIFY)
    started = post(checker, ROUNDS, 201, branchId=BBSR)
    assert started["title"].startswith("Bhubaneswar · ")
    assert started["counts"] == {"expected": 3, "found": 0, "damaged": 0, "notFound": 0, "moved": 0, "unchecked": 3}
    assert started["canScan"] is True
    post(checker, ROUNDS, 409, branchId=BBSR)  # one open round per branch
    scan = f"{ROUNDS}/{started['id']}/scan"

    found = post(checker, scan, code=here["assetTag"].lower(), latitude="20.296100", longitude="85.824500")
    assert (found["line"]["result"], found["line"]["holderName"], found["alreadyChecked"]) == (
        "Found",
        "Asha Rout",
        False,
    )
    again = post(checker, scan, code=here["assetTag"])
    assert again["alreadyChecked"] is True and "checked again" in again["message"]
    post(checker, scan, code=damaged["assetTag"], result="Damaged", note="Cracked lid")
    moved = post(checker, scan, code=f"https://erp/compliance/assets/{elsewhere['assetTag']}")
    assert (moved["line"]["result"], moved["line"]["expected"], moved["line"]["registeredBranchName"]) == (
        "Moved",
        False,
        "Angul",
    )
    assert "registered at Angul" in moved["message"]
    post(checker, scan, 400, code="NO-SUCH-TAG")
    post(checker, scan, 400, code=gone["assetTag"])  # disposed in the register
    assert moved["counts"] == {"expected": 3, "found": 1, "damaged": 1, "notFound": 0, "moved": 1, "unchecked": 1}

    detail = checker.get(f"{ROUNDS}/{started['id']}").json()
    assert detail["lines"][0]["assetTag"] == missing["assetTag"]  # unchecked first
    moved_line = next(line for line in detail["lines"] if line["result"] == "Moved")
    post(checker, f"{URL}/asset-verification-lines/{moved_line['id']}/mark", 400, result="Found")
    found_line = next(line for line in detail["lines"] if line["assetTag"] == here["assetTag"])
    post(checker, f"{URL}/asset-verification-lines/{found_line['id']}/mark", 400, result="Moved")

    closed = post(checker, f"{ROUNDS}/{started['id']}/close", notes="Store room locked")
    assert closed["status"] == "Closed" and closed["canScan"] is False
    assert closed["counts"]["notFound"] == 1 and closed["counts"]["unchecked"] == 0
    assert next(line for line in closed["lines"] if line["assetTag"] == missing["assetTag"])["result"] == "Not found"
    post(checker, scan, 400, code=missing["assetTag"])  # closed
    # The round reports; the register is unchanged.
    assert admin.get(f"{ASSETS}/{elsewhere['id']}").json()["branchName"] == "Angul"

    listed = checker.get(ROUNDS, params={"status": "Closed"}).json()["items"]
    assert [r["id"] for r in listed] == [started["id"]]
    assert post(checker, ROUNDS, 201, branchId=BBSR)["counts"]["expected"] == 3  # a new round once closed


def test_who_may_verify(clients: Any, admin: TestClient) -> None:
    add(admin)
    viewer = clients(frozenset({"hr.asset.view"}))
    assert viewer.post(ROUNDS, json={"branchId": BBSR}).status_code == 403
    started = post(admin, ROUNDS, 201, branchId=BBSR)
    assert viewer.get(f"{ROUNDS}/{started['id']}").json()["canScan"] is False
    local = clients(VERIFY, branch_ids=frozenset({ANGUL}))
    assert local.get(f"{ROUNDS}/{started['id']}").status_code == 404
    assert local.post(ROUNDS, json={"branchId": BBSR}).status_code == 403
    assert local.get(ROUNDS).json()["total"] == 0
