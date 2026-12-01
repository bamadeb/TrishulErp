"""Item changes that would strand stock (G3), and stock adjustments that wait for approval (G2).

route -> service -> ledger -> SQL (SQLite), on the inventory test database of test_inventory_api.py.
"""

from decimal import Decimal
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import Engine

from trishul_api.config import Settings

from .sqlite_db import insert_row
from .test_inventory_api import (  # noqa: F401 - db and client are fixtures
    ALL_PERMISSIONS,
    API,
    BR_MAIN,
    DAMAGE,
    FILTER_ITEM,
    FOUND,
    OIL_ITEM,
    RACK_A1,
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
)

#: A store keeper: may adjust stock but not approve adjustments.
CLERK = (ALL_PERMISSIONS - {"inv.adjustment.approve"}) | {"inv.stock.view"}


def item(client: TestClient, item_id: int) -> dict[str, Any]:
    result: dict[str, Any] = ok(client.get(f"{API}/items/{item_id}"))
    return result


def patch_item(client: TestClient, item_id: int, **changes: Any) -> Any:
    current = item(client, item_id)
    return client.patch(f"{API}/items/{item_id}", json=changes, headers={"If-Match": f'"{current["rowVersion"]}"'})


def remove(client: TestClient, item_id: int, quantity: str, location: int = WH_MAIN) -> dict[str, Any]:
    body = {"locationId": location, "reasonId": DAMAGE, "lines": [{"itemId": item_id, "qtyChange": f"-{quantity}"}]}
    result: dict[str, Any] = ok(client.post(f"{API}/adjustments", json=body), 201)
    return result


# ---------------------------------------------------------------- G3: item changes while stock is held


def test_an_item_with_stock_cant_be_deactivated_retyped_or_change_serial_tracking(client: TestClient) -> None:
    grn(client, line(quantity="3", cost="10"), grn_date=days_ago(5))

    for change, field in (
        ({"isActive": False}, "isActive"),
        ({"itemType": "Non stock"}, "itemType"),
        ({"isSerialized": True}, "isSerialized"),
    ):
        response = patch_item(client, FILTER_ITEM, **change)
        assert response.status_code == 400, response.text
        problem = response.json()
        assert "3 on hand" in problem["detail"]
        assert field in problem["errors"]
    detail = item(client, FILTER_ITEM)
    assert (detail["isActive"], detail["itemType"], detail["isSerialized"]) == (True, "Stock", False)

    # Other fields still change, and so may the same flags once the stock is gone.
    ok(patch_item(client, FILTER_ITEM, description="Fuel filter"))
    remove(client, FILTER_ITEM, "3")
    ok(patch_item(client, FILTER_ITEM, isSerialized=True))
    assert item(client, FILTER_ITEM)["isActive"] is True
    ok(patch_item(client, FILTER_ITEM, isActive=False))


def test_reserved_stock_also_keeps_the_item_active(client: TestClient, db: Engine) -> None:
    # No stock on hand, but a reservation still open: deactivating would strand the order.
    insert_row(
        db, "inv.stock_reservation", item_id=OIL_ITEM, location_id=WH_MAIN, quantity=Decimal(2),
        qty_consumed=Decimal(0), reserved_for_type="Sales order", status="Active",
    )  # fmt: skip
    response = patch_item(client, OIL_ITEM, isActive=False)
    assert response.status_code == 400, response.text
    assert "2 reserved" in response.json()["detail"]


def test_a_non_stock_item_may_become_a_stock_item(client: TestClient) -> None:
    ok(patch_item(client, OIL_ITEM, itemType="Non stock"))
    ok(patch_item(client, OIL_ITEM, itemType="Stock"))


# ---------------------------------------------------------------- G2: adjustments wait for approval


def test_an_adjustment_by_a_clerk_waits_and_moves_stock_only_when_approved(
    client: TestClient, settings: Settings, db: Engine
) -> None:
    grn(client, line(quantity="5", cost="10"), grn_date=days_ago(30))
    clerk = make_client(settings, db, CLERK)  # no `with`: it would dispose the shared db

    body = {
        "locationId": WH_MAIN,
        "reasonId": DAMAGE,
        "remarks": "Crushed",
        "lines": [
            {"itemId": FILTER_ITEM, "qtyChange": "-2"},
            {"itemId": OIL_ITEM, "qtyChange": "1", "unitCost": "40", "binId": RACK_A1},
        ],
    }
    waiting = ok(clerk.post(f"{API}/adjustments", json=body), 201)
    assert (waiting["status"], waiting["requestedBy"], waiting["postedBy"]) == (
        "Pending approval",
        "store.keeper",
        None,
    )
    assert d(waiting["estimatedValue"]) == -2 * 10 + 40
    assert d(waiting["valueChange"]) == 0
    assert [b[2] for b in batches(db, WH_MAIN)] == [5]  # nothing moved yet

    # The clerk can't decide; the list shows it waiting.
    assert clerk.post(f"{API}/adjustments/{waiting['id']}/approve", json={}).status_code == 403
    pending = ok(client.get(f"{API}/adjustments", params={"status": "Pending approval"}))
    assert [a["id"] for a in pending["items"]] == [waiting["id"]]

    approved = ok(client.post(f"{API}/adjustments/{waiting['id']}/approve", json={"remarks": "Seen the damage"}))
    assert (approved["status"], approved["decidedBy"], approved["decisionRemarks"]) == (
        "Posted",
        "store.keeper",
        "Seen the damage",
    )
    assert approved["estimatedValue"] is None
    assert d(approved["valueChange"]) == -20 + 40
    assert sorted(b[2] for b in batches(db, WH_MAIN)) == [1, 3]

    # Decided once only.
    assert client.post(f"{API}/adjustments/{waiting['id']}/approve", json={}).status_code == 409
    assert client.post(f"{API}/adjustments/{waiting['id']}/reject", json={"remarks": "x"}).status_code == 409


def test_a_rejected_adjustment_moves_nothing_and_needs_a_reason(
    client: TestClient, settings: Settings, db: Engine
) -> None:
    grn(client, line(quantity="5", cost="10"), grn_date=days_ago(30))
    clerk = make_client(settings, db, CLERK)
    waiting = remove(clerk, FILTER_ITEM, "4")
    assert waiting["status"] == "Pending approval"

    assert client.post(f"{API}/adjustments/{waiting['id']}/reject", json={}).status_code == 400
    rejected = ok(client.post(f"{API}/adjustments/{waiting['id']}/reject", json={"remarks": "Recount first"}))
    assert (rejected["status"], rejected["decisionRemarks"]) == ("Rejected", "Recount first")
    assert [b[2] for b in batches(db, WH_MAIN)] == [5]


def test_a_waiting_removal_must_be_possible_now_and_is_checked_again_on_approval(
    client: TestClient, settings: Settings, db: Engine
) -> None:
    grn(client, line(quantity="3", cost="10"), grn_date=days_ago(30))
    clerk = make_client(settings, db, CLERK)
    too_much = {"locationId": WH_MAIN, "reasonId": DAMAGE, "lines": [{"itemId": FILTER_ITEM, "qtyChange": "-4"}]}
    assert clerk.post(f"{API}/adjustments", json=too_much).status_code == 400

    waiting = remove(clerk, FILTER_ITEM, "3")
    remove(client, FILTER_ITEM, "2")  # the approver's own adjustment posts at once and uses the stock up
    response = client.post(f"{API}/adjustments/{waiting['id']}/approve", json={})
    assert response.status_code == 400, response.text
    assert ok(client.get(f"{API}/adjustments/{waiting['id']}"))["status"] == "Pending approval"


def test_adjustments_within_the_approval_limit_post_at_once(client: TestClient, settings: Settings, db: Engine) -> None:
    grn(client, line(quantity="5", cost="10"), grn_date=days_ago(30))
    clerk = make_client(settings, db, CLERK)
    assert d(ok(client.get(f"{API}/adjustment-settings"))["approvalLimit"]) == 0
    assert clerk.put(f"{API}/adjustment-settings", json={"approvalLimit": "100"}).status_code == 403
    ok(client.put(f"{API}/adjustment-settings", json={"approvalLimit": "25"}))

    assert remove(clerk, FILTER_ITEM, "2")["status"] == "Posted"  # worth 20
    assert remove(clerk, FILTER_ITEM, "3")["status"] == "Pending approval"  # worth 30
    found = {"locationId": BR_MAIN, "reasonId": FOUND, "lines": [{"itemId": OIL_ITEM, "qtyChange": "2"}]}
    assert ok(clerk.post(f"{API}/adjustments", json=found), 201)["status"] == "Posted"  # 2 x 12.50 standard cost


def test_serial_numbers_wait_with_the_adjustment(client: TestClient, settings: Settings, db: Engine) -> None:
    ok(patch_item(client, OIL_ITEM, isSerialized=True))
    clerk = make_client(settings, db, CLERK)
    body = {
        "locationId": WH_MAIN,
        "reasonId": FOUND,
        "lines": [{"itemId": OIL_ITEM, "qtyChange": "2", "serialNumbers": ["sn-1", "SN-2"]}],
    }
    short = {**body, "lines": [{**body["lines"][0], "serialNumbers": ["SN-1"]}]}  # type: ignore[dict-item]
    assert clerk.post(f"{API}/adjustments", json=short).status_code == 400  # checked before it waits

    waiting = ok(clerk.post(f"{API}/adjustments", json=body), 201)
    ok(client.post(f"{API}/adjustments/{waiting['id']}/approve", json={}))
    serials = ok(client.get(f"{API}/serials", params={"itemId": OIL_ITEM}))["items"]
    assert sorted(s["serialNo"] for s in serials) == ["SN-1", "SN-2"]
