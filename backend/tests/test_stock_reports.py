"""Stock summary (F2), stock valuation on a date (F1) and the movement register (F3), all from the ledger.

route -> service -> SQL (SQLite), on the inventory test database of test_inventory_api.py.
"""

from datetime import date, datetime, timedelta
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import Engine, update

from trishul_api.db.models import StockMove

from .test_inventory_api import (  # noqa: F401 - db and client are fixtures
    API,
    BR_MAIN,
    DAMAGE,
    FILTER_ITEM,
    OIL_ITEM,
    RACK_A1,
    RACK_A2,
    WH_MAIN,
    client,
    d,
    days_ago,
    db,
    grn,
    line,
    ok,
    receive_all,
)

TEN_DAYS_AGO = datetime.combine(date.today() - timedelta(days=10), datetime.min.time())


def history(client: TestClient, db: Engine) -> None:
    """Ten days ago 5 filters came in at 10; today 2 went to the branch (received) and 1 was written off."""
    grn(client, line(quantity="5", cost="10"), grn_date=days_ago(10))
    with db.begin() as c:
        c.execute(update(StockMove).values(move_at=TEN_DAYS_AGO))
    body = {"fromLocationId": WH_MAIN, "toLocationId": BR_MAIN, "lines": [{"itemId": FILTER_ITEM, "quantity": "2"}]}
    receive_all(client, ok(client.post(f"{API}/transfers", json=body), 201))
    write_off = {"locationId": WH_MAIN, "reasonId": DAMAGE, "lines": [{"itemId": FILTER_ITEM, "qtyChange": "-1"}]}
    ok(client.post(f"{API}/adjustments", json=write_off), 201)


def amounts(row: dict[str, Any], *names: str) -> tuple[Any, ...]:
    return tuple(d(row[name]) for name in names)


QTY = ("openingQty", "inQty", "outQty", "transferQty", "closingQty")


def test_the_summary_of_a_period_runs_opening_to_closing(client: TestClient, db: Engine) -> None:
    history(client, db)
    period = {"fromDate": days_ago(5).isoformat(), "toDate": date.today().isoformat()}
    report = ok(client.get(f"{API}/reports/stock-summary", params=period))
    assert [r["itemCode"] for r in report["rows"]] == ["FLT-01"]
    # Across the company the transfer nets out: it is neither received nor issued.
    assert amounts(report["rows"][0], *QTY) == (5, 0, 1, 0, 4)
    assert amounts(report["totals"], "openingValue", "outValue", "closingValue") == (50, 10, 40)

    by_place = ok(client.get(f"{API}/reports/stock-summary", params={**period, "groupBy": "location"}))["rows"]
    assert {r["locationName"]: amounts(r, *QTY) for r in by_place} == {
        "BR-MAIN store": (0, 0, 0, 2, 2),
        "WH-MAIN store": (5, 0, 1, -2, 2),
    }

    # The GRN falls before the period: with activity only, a quiet period shows nothing for it.
    quiet = {"fromDate": days_ago(20).isoformat(), "toDate": days_ago(15).isoformat(), "withActivityOnly": True}
    assert ok(client.get(f"{API}/reports/stock-summary", params=quiet))["rows"] == []


def test_the_valuation_on_a_date_counts_what_was_there_then(client: TestClient, db: Engine) -> None:
    history(client, db)
    then = ok(client.get(f"{API}/reports/stock-summary", params={"toDate": days_ago(5).isoformat()}))
    assert amounts(then["totals"], "closingQty", "closingValue") == (5, 50)
    now = ok(client.get(f"{API}/reports/stock-summary"))
    assert amounts(now["totals"], "closingQty", "closingValue") == (4, 40)
    before = ok(client.get(f"{API}/reports/stock-summary", params={"toDate": days_ago(11).isoformat()}))
    assert before["rows"] == [] and d(before["totals"]["closingQty"]) == 0


def test_the_movement_register_filters_by_type_and_direction(client: TestClient, db: Engine) -> None:
    history(client, db)
    out = ok(client.get(f"{API}/movements", params={"direction": "Out"}))["items"]
    assert sorted(m["movementCode"] for m in out) == ["ADJUST_OUT", "TRANSFER_OUT"]
    grns = ok(client.get(f"{API}/movements", params={"movementCode": "GRN"}))["items"]
    assert [d(m["quantity"]) for m in grns] == [5]
    recent = ok(client.get(f"{API}/movements", params={"fromDate": days_ago(5).isoformat()}))["total"]
    assert recent == 3  # out, in at the branch, write-off
    types = ok(client.get(f"{API}/movement-types"))
    assert {"GRN", "TRANSFER_OUT"} <= {t["code"] for t in types}


def test_rack_history_lists_where_an_item_is_and_has_been(client: TestClient, db: Engine) -> None:
    grn(client, line(quantity="5", binId=RACK_A1), grn_date=days_ago(9))
    grn(client, line(quantity="3", binId=RACK_A2), grn_date=days_ago(3))
    empty_a1 = {"locationId": WH_MAIN, "reasonId": DAMAGE, "lines": [
        {"itemId": FILTER_ITEM, "qtyChange": "-5", "binId": RACK_A1}]}  # fmt: skip
    ok(client.post(f"{API}/adjustments", json=empty_a1), 201)

    history = ok(client.get(f"{API}/items/{FILTER_ITEM}/rack-history", params={"locationId": WH_MAIN}))
    # The rack holding stock now comes first; the emptied one follows with what happened there last.
    assert [(h["binCode"], d(h["qtyOnHand"]), h["moveCount"]) for h in history] == [("A2", 3, 1), ("A1", 0, 2)]
    assert history[1]["lastMovement"] == "Adjust_Out"  # the movement type's name
    # Another location, another item: nothing.
    assert ok(client.get(f"{API}/items/{FILTER_ITEM}/rack-history", params={"locationId": BR_MAIN})) == []
    assert ok(client.get(f"{API}/items/{OIL_ITEM}/rack-history", params={"locationId": WH_MAIN})) == []
