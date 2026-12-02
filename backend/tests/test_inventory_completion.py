"""Serial numbers, reservations, stock issues, defective returns, delivery challans, movement classes and
reorder: route -> service -> ledger -> SQL (SQLite), on the inventory test database."""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select, update
from sqlalchemy.orm import Session

from trishul_api.config import Settings
from trishul_api.db.models import Item, SerialBatch, ServicePartRequest, StockReservation
from trishul_api.modules.alerts.conditions import Scope, reorder_due

from .sqlite_db import insert_row
from .test_inventory_api import (  # noqa: F401 - db and client are fixtures
    ALL_PERMISSIONS,
    API,
    BRANCH,
    BR_MAIN,
    COMPANY,
    DAMAGE,
    FILTER_ITEM,
    OIL_ITEM,
    SUPPLIER,
    WAREHOUSE,
    WH_MAIN,
    db,
    grn,
    line,
    make_client,
    ok,
    receive_all,
)

PERMISSIONS = ALL_PERMISSIONS | {
    "inv.reservation.manage",
    "inv.stock.issue",
    "inv.defective.manage",
    "pur.po.manage",
}
CUSTOMER, SITE, ORDER, CALL, ENGINEER, PART_REQUEST = 501, 502, 503, 504, 505, 506
BRAND = 10


@pytest.fixture
def setup(db: Engine) -> Engine:  # noqa: F811
    for code, direction in (("ISSUE_SERVICE", "Out"), ("ISSUE_INTERNAL", "Out"), ("ISSUE_RETURN", "In"),
                            ("SALE", "Out"), ("SALES_RETURN", "In")):  # fmt: skip
        insert_row(db, "inv.movement_type", code=code, name=code.title(), direction=direction)
    for code, name, minimum in (("F", "Fast moving", 3), ("S", "Slow moving", 1), ("N", "Non-moving", 0)):
        insert_row(db, "inv.movement_class", code=code, name=name, min_issues_per_year=minimum)
    insert_row(db, "core.state", id=1, gst_state_code="21", name="Odisha")
    insert_row(db, "core.customer", id=CUSTOMER, company_id=COMPANY, code="C1", name="Mahanadi Mines")
    insert_row(db, "core.customer_site", id=SITE, customer_id=CUSTOMER, site_name="Talcher pit", address="Talcher")
    insert_row(db, "sal.sales_order", id=ORDER, order_no="SO/0001", principal_id=BRAND, branch_id=WAREHOUSE,
               customer_id=CUSTOMER, order_date=date.today(), status="Approved")  # fmt: skip
    insert_row(db, "sal.sales_order_line", sales_order_id=ORDER, line_no=1, item_id=OIL_ITEM, quantity=Decimal(4),
               qty_delivered=Decimal(0), uom_id=1, unit_price=Decimal(100))  # fmt: skip
    insert_row(db, "core.employee", id=ENGINEER, employee_code="E1", first_name="Ravi", last_name="Das")
    insert_row(db, "svc.service_call", id=CALL, company_id=COMPANY, branch_id=BRANCH, principal_id=BRAND,
               call_no="BHADRAK/SC/0001", customer_id=CUSTOMER, assigned_engineer_id=ENGINEER,
               current_status="In progress", priority="Normal")  # fmt: skip
    insert_row(db, "svc.service_part_request", id=PART_REQUEST, service_call_id=CALL, item_id=OIL_ITEM,
               quantity=Decimal(2), status="Requested")  # fmt: skip
    insert_row(db, "core.number_series", company_id=COMPANY, document_type="PURCHASE_ORDER", prefix="PO/",
               next_number=1, padding=4)  # fmt: skip
    return db


@pytest.fixture
def api(settings: Settings, setup: Engine) -> Any:
    with make_client(settings, setup, PERMISSIONS) as test_client:
        yield test_client


def opening(client: TestClient, item: int, quantity: str, serials: list[str] | None = None, **extra: Any) -> Any:
    body_line = {"itemId": item, "quantity": quantity, "unitCost": "100", "grnNo": "OLD/1",
                 "grnDate": "2026-01-10", "serialNumbers": serials, **extra}  # fmt: skip
    return client.post(f"{API}/opening-stock", json={"locationId": WH_MAIN, "lines": [body_line]})


def serial_rows(db: Engine) -> dict[str, tuple[str, int | None]]:
    with Session(db) as s:
        return {r.serial_or_batch_no: (r.status, r.current_location_id) for r in s.scalars(select(SerialBatch))}


# ---------------------------------------------------------------- serial numbers


def test_serial_numbers_come_in_with_stock_and_follow_it_out(api: TestClient, setup: Engine) -> None:
    with setup.begin() as c:
        c.execute(update(Item).where(Item.id == FILTER_ITEM).values(is_serialized=True))

    missing = opening(api, FILTER_ITEM, "3")
    assert missing.status_code == 400 and "serial number" in missing.json()["detail"]
    assert opening(api, FILTER_ITEM, "2.5", ["A", "B"]).status_code == 400  # whole units only
    assert opening(api, FILTER_ITEM, "2", ["S1", "s1"]).status_code == 400  # entered twice
    ok(opening(api, FILTER_ITEM, "3", ["s1", "S2", "S3"]), 201)
    assert opening(api, FILTER_ITEM, "1", ["S2"]).status_code == 400  # already registered
    assert serial_rows(setup) == {n: ("In stock", WH_MAIN) for n in ("S1", "S2", "S3")}

    serials = ok(api.get(f"{API}/serials", params={"itemId": FILTER_ITEM, "sort": "serialNo"}))["items"]
    ids = {s["serialNo"]: s["id"] for s in serials}

    # A transfer to another branch moves the units it names.
    body = {"fromLocationId": WH_MAIN, "toLocationId": BR_MAIN,
            "lines": [{"itemId": FILTER_ITEM, "quantity": "1", "serialIds": [ids["S2"]]}]}  # fmt: skip
    sent = ok(api.post(f"{API}/transfers", json=body), 201)
    assert serial_rows(setup)["S2"] == ("In transit", WH_MAIN)
    assert [s["serialNo"] for s in sent["lines"][0]["serials"]] == ["S2"]
    wrong_place = {**body, "lines": [{"itemId": FILTER_ITEM, "quantity": "1", "serialIds": [ids["S2"]]}]}
    assert api.post(f"{API}/transfers", json=wrong_place).status_code == 400  # S2 is no longer in stock there
    receive_all(api, sent)
    assert serial_rows(setup)["S2"] == ("In stock", BR_MAIN)

    # A decrease naming no serial number scraps the oldest one in the batch.
    adjustment = {"locationId": WH_MAIN, "reasonId": DAMAGE, "lines": [{"itemId": FILTER_ITEM, "qtyChange": "-1"}]}
    ok(api.post(f"{API}/adjustments", json=adjustment), 201)
    assert serial_rows(setup)["S1"] == ("Scrapped", WH_MAIN)
    assert serial_rows(setup)["S3"] == ("In stock", WH_MAIN)

    history = ok(api.get(f"{API}/serials/{ids['S2']}"))
    assert [Decimal(m["quantity"]) for m in history["movements"]] == [1, -1, 1]  # opening, out, in


# ---------------------------------------------------------------- reservations


def test_reserved_stock_is_kept_for_its_order(api: TestClient) -> None:
    grn(api, line(OIL_ITEM, "5"), grn_date=date(2026, 5, 1))
    reserve = {"itemId": OIL_ITEM, "locationId": WH_MAIN, "quantity": "4", "reservedForType": "Sales order",
               "salesOrderId": ORDER}  # fmt: skip
    created = ok(api.post(f"{API}/reservations", json=reserve), 201)
    assert (created["status"], created["orderNo"], Decimal(created["qtyRemaining"])) == ("Active", "SO/0001", 4)
    over = api.post(f"{API}/reservations", json={**reserve, "quantity": "1"})
    assert over.status_code == 400  # the order has nothing left to reserve
    not_on_order = api.post(f"{API}/reservations", json={**reserve, "itemId": FILTER_ITEM, "quantity": "1"})
    assert not_on_order.status_code == 400

    availability = ok(api.get(f"{API}/items/{OIL_ITEM}/availability"))
    main = next(a for a in availability if a["locationId"] == WH_MAIN)
    assert (Decimal(main["qtyOnHand"]), Decimal(main["qtyReserved"]), Decimal(main["qtyFree"])) == (5, 4, 1)

    # Only the free unit may leave for another branch.
    transfer = {"fromLocationId": WH_MAIN, "toLocationId": BR_MAIN, "lines": [{"itemId": OIL_ITEM, "quantity": "2"}]}
    refused = api.post(f"{API}/transfers", json=transfer)
    assert refused.status_code == 400 and "reserved" in refused.json()["detail"]
    ok(api.post(f"{API}/transfers", json={**transfer, "lines": [{"itemId": OIL_ITEM, "quantity": "1"}]}), 201)

    released = ok(api.post(f"{API}/reservations/{created['id']}/release", json={"reason": "Customer postponed"}))
    assert released["status"] == "Released"
    assert api.post(f"{API}/reservations/{created['id']}/release", json={}).status_code == 409
    ok(api.post(f"{API}/transfers", json=transfer), 201)

    listed = ok(api.get(f"{API}/reservations", params={"status": "Released"}))
    assert [r["id"] for r in listed["items"]] == [created["id"]]


# ---------------------------------------------------------------- stock issues


def test_issue_to_a_service_call_uses_its_reservation_and_can_be_cancelled(api: TestClient, setup: Engine) -> None:
    grn(api, line(OIL_ITEM, "3"), grn_date=date(2026, 5, 1))
    reserve = {"itemId": OIL_ITEM, "locationId": WH_MAIN, "quantity": "2", "reservedForType": "Service call",
               "serviceCallId": CALL, "servicePartRequestId": PART_REQUEST}  # fmt: skip
    reservation = ok(api.post(f"{API}/reservations", json=reserve), 201)
    with Session(setup) as s:
        assert s.get(ServicePartRequest, PART_REQUEST).status == "Reserved"  # type: ignore[union-attr]

    context = ok(api.get(f"{API}/service-calls/{CALL}/issue-context"))
    assert [e["name"] for e in context["engineers"]] == ["Ravi Das"]
    assert [p["id"] for p in context["partRequests"]] == [PART_REQUEST]

    # An internal issue can't take the call's reserved units.
    internal = {"fromLocationId": WH_MAIN, "issueType": "Internal", "lines": [{"itemId": OIL_ITEM, "quantity": "2"}]}
    assert api.post(f"{API}/stock-issues", json=internal).status_code == 400

    body = {"fromLocationId": WH_MAIN, "issueType": "Service", "serviceCallId": CALL, "issuedToEmployeeId": ENGINEER,
            "lines": [{"itemId": OIL_ITEM, "quantity": "2", "servicePartRequestId": PART_REQUEST}]}  # fmt: skip
    issue = ok(api.post(f"{API}/stock-issues", json=body), 201)
    assert (issue["status"], issue["issueNo"], issue["issuedToName"]) == ("Issued", "BBSR/SI/0001", "Ravi Das")
    assert Decimal(issue["totalValue"]) == 20  # 2 x 10
    with Session(setup) as s:
        assert s.get(StockReservation, reservation["id"]).status == "Consumed"  # type: ignore[union-attr]
        assert s.get(ServicePartRequest, PART_REQUEST).status == "Issued"  # type: ignore[union-attr]

    dispatched = ok(api.post(f"{API}/stock-issues/{issue['id']}/dispatch",
                             json={"dispatchMode": "Courier", "courierName": "DTDC", "docketNo": "D1"}))  # fmt: skip
    assert dispatched["status"] == "Dispatched"
    cancelled = ok(api.post(f"{API}/stock-issues/{issue['id']}/cancel", json={"reason": "Wrong part"}))
    assert cancelled["status"] == "Cancelled"
    assert api.post(f"{API}/stock-issues/{issue['id']}/deliver", json={}).status_code == 409
    main = next(a for a in ok(api.get(f"{API}/items/{OIL_ITEM}/availability")) if a["locationId"] == WH_MAIN)
    assert Decimal(main["qtyOnHand"]) == 3  # back where it came from

    # Issue again and deliver it to the customer's site.
    again = ok(api.post(f"{API}/stock-issues", json={**body, "lines": [{"itemId": OIL_ITEM, "quantity": "1"}]}), 201)
    delivered = ok(api.post(f"{API}/stock-issues/{again['id']}/deliver",
                            json={"deliveredToSiteId": SITE, "receivedByName": "Site in-charge"}))  # fmt: skip
    assert (delivered["status"], delivered["deliveredToSiteName"]) == ("Delivered", "Talcher pit")
    assert ok(api.get(f"{API}/stock-issues", params={"status": "Delivered"}))["total"] == 1


# ---------------------------------------------------------------- defective returns


def test_defective_part_waits_for_a_decision(api: TestClient, setup: Engine) -> None:
    with setup.begin() as c:
        c.execute(update(Item).where(Item.id == FILTER_ITEM).values(is_serialized=True))
    ok(opening(api, FILTER_ITEM, "1", ["X1"]), 201)
    serial_id = ok(api.get(f"{API}/serials"))["items"][0]["id"]
    issue = {"fromLocationId": WH_MAIN, "issueType": "Internal",
             "lines": [{"itemId": FILTER_ITEM, "quantity": "1", "serialIds": [serial_id]}]}  # fmt: skip
    ok(api.post(f"{API}/stock-issues", json=issue), 201)
    assert serial_rows(setup)["X1"][0] == "Issued"

    body = {"receivedLocationId": WH_MAIN, "itemId": FILTER_ITEM, "quantity": "1", "serialId": serial_id,
            "serviceCallId": CALL, "faultDescription": "Torn element"}  # fmt: skip
    received = ok(api.post(f"{API}/defective-returns", json=body), 201)
    assert (received["disposition"], received["serialNo"], received["returnNo"]) == ("Pending", "X1", "BBSR/DR/0001")
    assert serial_rows(setup)["X1"][0] == "Returned"
    assert api.post(f"{API}/defective-returns", json=body).status_code == 201  # a later return of the same unit

    decided = ok(api.post(f"{API}/defective-returns/{received['id']}/decide",
                          json={"disposition": "Scrap", "reference": "SCRAP/12"}))  # fmt: skip
    assert (decided["disposition"], decided["dispositionReference"]) == ("Scrap", "SCRAP/12")
    assert serial_rows(setup)["X1"][0] == "Scrapped"
    again = api.post(f"{API}/defective-returns/{received['id']}/decide", json={"disposition": "Repair"})
    assert again.status_code == 409
    assert api.post(f"{API}/defective-returns/{received['id']}/decide", json={"disposition": "Pending"}).status_code == 422


# ---------------------------------------------------------------- delivery challans


def test_transfer_to_another_branch_travels_on_a_delivery_challan(api: TestClient) -> None:
    hsn = ok(api.post(f"{API}/hsn-codes", json={"code": "27101980", "gstPct": "18"}), 201)
    item = ok(api.get(f"{API}/items/{OIL_ITEM}"))
    ok(api.patch(f"{API}/items/{OIL_ITEM}", json={"hsnSacId": hsn["id"]},
                 headers={"If-Match": f'"{item["rowVersion"]}"'}))  # fmt: skip
    grn(api, line(OIL_ITEM, "4"), grn_date=date(2026, 5, 1))
    body = {"fromLocationId": WH_MAIN, "toLocationId": BR_MAIN, "vehicleNo": "OD02AB1234",
            "transporterName": "Utkal Roadways", "lines": [{"itemId": OIL_ITEM, "quantity": "3"}]}  # fmt: skip
    transfer = ok(api.post(f"{API}/transfers", json=body), 201)
    assert transfer["deliveryChallanNo"] == "BBSR/DC/0001"
    assert transfer["lines"][0]["hsnCode"] == "27101980"

    challan = ok(api.get(f"{API}/transfers/{transfer['id']}/challan"))
    assert (challan["consignor"]["branchName"], challan["consignee"]["branchName"]) == ("Bhubaneswar", "Bhadrak")
    assert (challan["vehicleNo"], Decimal(challan["totalValue"])) == ("OD02AB1234", 30)
    assert challan["lines"][0]["hsnCode"] == "27101980"


# ---------------------------------------------------------------- movement classes and reorder


def test_items_are_classified_by_movement_and_reordered(api: TestClient, setup: Engine) -> None:
    grn(api, line(OIL_ITEM, "6"), line(FILTER_ITEM, "2"), grn_date=date(2026, 5, 1))
    for _ in range(3):
        internal = {"fromLocationId": WH_MAIN, "issueType": "Internal",
                    "lines": [{"itemId": OIL_ITEM, "quantity": "1"}]}  # fmt: skip
        ok(api.post(f"{API}/stock-issues", json=internal), 201)

    result = ok(api.post(f"{API}/movement-classifications", json={}), 201)
    assert result["byClass"] == {"F": 1, "S": 0, "N": 1}
    rows = {r["itemCode"]: r for r in ok(api.get(f"{API}/movement-analysis"))["items"]}
    assert (rows["OIL-15W40"]["classCode"], rows["OIL-15W40"]["issueCount"]) == ("F", 3)
    assert rows["FLT-01"]["classCode"] == "N"
    classes = {c["code"]: c for c in ok(api.get(f"{API}/movement-classes"))}
    lower = api.put(f"{API}/movement-classes/{classes['F']['id']}", json={"minIssuesPerYear": 1},
                    headers={"If-Match": f'"{classes["F"]["rowVersion"]}"'})  # fmt: skip
    assert lower.status_code == 400  # must stay above slow moving

    # 3 oil left; level 5, reorder qty 10: due, and 10 is suggested.
    with setup.begin() as c:
        c.execute(update(Item).where(Item.id == OIL_ITEM).values(reorder_level=Decimal(5), reorder_qty=Decimal(10)))
    due = ok(api.get(f"{API}/reorder"))["items"]
    assert [(r["itemCode"], Decimal(r["qtyAvailable"]), Decimal(r["suggestedQty"])) for r in due] == [
        ("OIL-15W40", 3, 10)
    ]
    assert due[0]["lastSupplierId"] == SUPPLIER

    alerts = reorder_due(Session(setup), Scope(company_id=COMPANY), {}, datetime.now(UTC).replace(tzinfo=None))
    assert [a.entity_id for a in alerts] == [OIL_ITEM]

    order = ok(api.post(f"{API}/reorder-orders", json={"supplierId": SUPPLIER, "deliveryLocationId": WH_MAIN,
                                                        "lines": [{"itemId": OIL_ITEM, "quantity": "10"}]}), 201)  # fmt: skip
    assert order["poNo"] == "PO/0001"
    assert ok(api.get(f"{API}/reorder"))["items"] == []  # 10 on order covers it
