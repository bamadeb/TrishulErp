"""Transfers between branches travel (G1): dispatched, in transit, then received (or short) at the other
branch, or called back. Within one branch a transfer still moves the stock at once.

route -> service -> ledger -> SQL (SQLite), on the inventory test database of test_inventory_api.py.
"""

from datetime import date
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import Engine, update
from sqlalchemy.orm import Session

from trishul_api.config import Settings
from trishul_api.db.models import Item, SerialBatch

from .test_inventory_api import (  # noqa: F401 - db and client are fixtures
    API,
    BR_MAIN,
    FILTER_ITEM,
    OIL_ITEM,
    RACK_A1,
    RACK_A2,
    RACK_B1,
    WAREHOUSE,
    WH_MAIN,
    batches,
    client,
    d,
    days_ago,
    db,
    grn,
    line,
    make_client,
    ok,
    receive_all,
)


def send(client: TestClient, *lines: dict[str, Any], to: int = BR_MAIN) -> dict[str, Any]:
    body = {"fromLocationId": WH_MAIN, "toLocationId": to, "lines": list(lines)}
    result: dict[str, Any] = ok(client.post(f"{API}/transfers", json=body), 201)
    return result


def receive(client: TestClient, transfer: dict[str, Any], *lines: dict[str, Any], **extra: Any) -> Any:
    return client.post(f"{API}/transfers/{transfer['id']}/receive", json={"lines": list(lines), **extra})


def test_stock_is_in_transit_until_the_other_branch_receives_it(client: TestClient, db: Engine) -> None:
    grn(client, line(quantity="5", cost="10"), grn_date=days_ago(60))
    sent = send(client, {"itemId": FILTER_ITEM, "quantity": "4"})
    assert sent["status"] == "Dispatched" and sent["deliveryChallanNo"]

    # Gone from the warehouse, not yet at the branch: the item status shows it on the way.
    assert [b[2] for b in batches(db, WH_MAIN)] == [1]
    assert batches(db, BR_MAIN) == []
    status = ok(client.get(f"{API}/items/{FILTER_ITEM}/status"))
    assert d(status["inTransit"]) == 4

    in_transit = ok(client.get(f"{API}/transfers", params={"status": "Dispatched"}))
    assert [t["id"] for t in in_transit["items"]] == [sent["id"]]

    received = receive_all(client, sent)
    assert (received["status"], d(received["lines"][0]["qtyReceived"])) == ("Received", 4)
    assert [(b[1], b[2]) for b in batches(db, BR_MAIN)] == [(days_ago(60), 4)]  # GRN date carried over
    assert d(ok(client.get(f"{API}/items/{FILTER_ITEM}/status"))["inTransit"]) == 0

    # Received once only; a received transfer can't be called back.
    assert receive_all_status(client, sent) == 409
    assert client.post(f"{API}/transfers/{sent['id']}/cancel", json={"reason": "x"}).status_code == 409


def receive_all_status(client: TestClient, transfer: dict[str, Any]) -> int:
    lines = [{"lineId": li["id"], "qtyReceived": li["quantity"]} for li in transfer["lines"]]
    return client.post(f"{API}/transfers/{transfer['id']}/receive", json={"lines": lines}).status_code


def test_a_transfer_within_one_branch_still_moves_at_once(client: TestClient, db: Engine) -> None:
    grn(client, line(quantity="3", binId=RACK_A1), grn_date=days_ago(5))
    body = {"fromLocationId": WH_MAIN, "toLocationId": WH_MAIN,
            "lines": [{"itemId": FILTER_ITEM, "quantity": "2", "fromBinId": RACK_A1, "toBinId": RACK_A2}]}  # fmt: skip
    moved = ok(client.post(f"{API}/transfers", json=body), 201)
    assert (moved["status"], moved["deliveryChallanNo"], moved["canReceive"]) == ("Received", None, False)
    assert sorted((b[3], b[2]) for b in batches(db, WH_MAIN)) == [(RACK_A1, 1), (RACK_A2, 2)]


def test_a_shortage_needs_a_reason_and_only_what_arrived_goes_into_stock(client: TestClient, db: Engine) -> None:
    grn(client, line(quantity="3", cost="10"), grn_date=days_ago(90))
    grn(client, line(quantity="3", cost="30"), grn_date=days_ago(20))
    sent = send(client, {"itemId": FILTER_ITEM, "quantity": "5"})
    line_id = sent["lines"][0]["id"]

    assert receive(client, sent, {"lineId": line_id, "qtyReceived": "6"}).status_code == 400  # more than sent
    assert receive(client, sent, {"lineId": line_id, "qtyReceived": "4"}).status_code == 400  # no reason
    assert receive(client, sent).status_code == 422  # every line is required

    short = {"lineId": line_id, "qtyReceived": "4", "toBinId": RACK_B1, "remarks": "1 carton crushed"}
    received = ok(receive(client, sent, short, remarks="Truck late"))
    assert received["lines"][0]["receiptRemarks"] == "1 carton crushed"
    assert (received["receiptRemarks"], received["lines"][0]["toBinCode"]) == ("Truck late", "B1")
    # Oldest batch first, as it was sent: 3 of the 90-day batch, then 1 of the 20-day one.
    assert [(b[1], b[2], b[3]) for b in batches(db, BR_MAIN)] == [
        (days_ago(90), 3, RACK_B1),
        (days_ago(20), 1, RACK_B1),
    ]
    assert [b[2] for b in batches(db, WH_MAIN)] == [1]


def test_serial_numbers_that_did_not_arrive_are_missing(client: TestClient, db: Engine) -> None:
    with db.begin() as c:
        c.execute(update(Item).where(Item.id == OIL_ITEM).values(is_serialized=True))
    opening = {"locationId": WH_MAIN, "lines": [{"itemId": OIL_ITEM, "quantity": "3", "unitCost": "100",
               "grnNo": "OLD/1", "grnDate": days_ago(30).isoformat(), "serialNumbers": ["A", "B", "C"]}]}  # fmt: skip
    ok(client.post(f"{API}/opening-stock", json=opening), 201)
    sent = send(client, {"itemId": OIL_ITEM, "quantity": "3"})
    serials = {s["serialNo"]: s["id"] for s in sent["lines"][0]["serials"]}
    assert set(serials) == {"A", "B", "C"}
    assert statuses(db) == {"A": "In transit", "B": "In transit", "C": "In transit"}

    line_id = sent["lines"][0]["id"]
    short = {"lineId": line_id, "qtyReceived": "2", "remarks": "Lost on the way"}
    assert receive(client, sent, short).status_code == 400  # which two arrived?
    ok(receive(client, sent, {**short, "serialIds": [serials["A"], serials["C"]]}))
    assert statuses(db) == {"A": "In stock", "B": "Missing", "C": "In stock"}
    assert [b[2] for b in batches(db, BR_MAIN)] == [2]


def statuses(db: Engine) -> dict[str, str]:
    with Session(db) as s:
        return {row.serial_or_batch_no: row.status for row in s.query(SerialBatch)}


def test_a_transfer_in_transit_can_be_called_back(client: TestClient, db: Engine) -> None:
    grn(client, line(quantity="4", cost="10", binId=RACK_A1), grn_date=days_ago(45))
    sent = send(client, {"itemId": FILTER_ITEM, "quantity": "3", "fromBinId": RACK_A1})
    assert sent["canCancel"] is True
    assert client.post(f"{API}/transfers/{sent['id']}/cancel", json={"reason": ""}).status_code == 422

    cancelled = ok(client.post(f"{API}/transfers/{sent['id']}/cancel", json={"reason": "Wrong branch"}))
    assert (cancelled["status"], cancelled["cancelReason"]) == ("Cancelled", "Wrong branch")
    # Back in the same rack and batch: its GRN date (and age) unchanged.
    assert [(b[1], b[2], b[3]) for b in batches(db, WH_MAIN)] == [(days_ago(45), 4, RACK_A1)]
    assert receive_all_status(client, sent) == 409


def test_only_the_receiving_branch_receives_and_only_the_sending_branch_calls_back(
    client: TestClient, settings: Settings, db: Engine
) -> None:
    grn(client, line(quantity="2"), grn_date=date.today())
    sent = send(client, {"itemId": FILTER_ITEM, "quantity": "2"})

    warehouse_only = make_client(settings, db, branch_ids=frozenset({WAREHOUSE}))  # no `with`: shared db
    seen = ok(warehouse_only.get(f"{API}/transfers/{sent['id']}"))
    assert (seen["canReceive"], seen["canCancel"]) == (False, True)
    assert receive_all_status(warehouse_only, sent) == 403

    viewer = make_client(settings, db, {"inv.stock.view"})
    assert receive_all_status(viewer, sent) == 403
    assert (ok(viewer.get(f"{API}/transfers/{sent['id']}"))["canReceive"]) is False
