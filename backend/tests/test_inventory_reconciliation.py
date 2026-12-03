"""One traceable walk through GRN -> racks -> transfer -> adjustment -> reservation -> issue -> defective return,
checking after every step that the three views of stock agree:

    stock_balance.qty_on_hand  ==  sum(lot_balance.qty_on_hand)  ==  sum(stock_move.quantity)   (per item and place)

plus that rack history, the scan lookup, the batch ageing report and serial history tell the same story.
All data is sample data in the in-memory test database; nothing touches a real database.
"""

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select, update
from sqlalchemy.orm import Session

from trishul_api.config import Settings
from trishul_api.db.models import Item, LotBalance, StockBalance, StockMove

from .test_inventory_api import (
    API,
    BR_MAIN,
    DAMAGE,
    FILTER_ITEM,
    FOUND,
    OIL_ITEM,
    PUR,
    RACK_A1,
    RACK_A2,
    WH_MAIN,
    grn,
    line,
    ok,
)
from .test_inventory_completion import (  # noqa: F401 - fixtures
    CALL,
    ENGINEER,
    PERMISSIONS,
    api,
    db,
    make_client,
    setup,
)


def d(value: Any) -> Decimal:
    return Decimal(str(value))


def totals(engine: Engine) -> dict[tuple[int, int], tuple[Decimal, Decimal, Decimal]]:
    """(balance, lots, movements) per (item, location)."""
    with Session(engine) as s:
        out: dict[tuple[int, int], list[Decimal]] = {}
        for item, loc, qty in s.execute(
            select(StockBalance.item_id, StockBalance.location_id, func.sum(StockBalance.qty_on_hand)).group_by(
                StockBalance.item_id, StockBalance.location_id
            )
        ):
            out.setdefault((item, loc), [Decimal(0)] * 3)[0] = d(qty)
        for item, loc, qty in s.execute(
            select(LotBalance.item_id, LotBalance.location_id, func.sum(LotBalance.qty_on_hand)).group_by(
                LotBalance.item_id, LotBalance.location_id
            )
        ):
            out.setdefault((item, loc), [Decimal(0)] * 3)[1] = d(qty)
        for item, loc, qty in s.execute(
            select(StockMove.item_id, StockMove.location_id, func.sum(StockMove.quantity)).group_by(
                StockMove.item_id, StockMove.location_id
            )
        ):
            out.setdefault((item, loc), [Decimal(0)] * 3)[2] = d(qty)
        return {k: (v[0], v[1], v[2]) for k, v in out.items()}


def assert_consistent(engine: Engine, step: str) -> dict[tuple[int, int], Decimal]:
    result: dict[tuple[int, int], Decimal] = {}
    for key, (balance, lots, moves) in totals(engine).items():
        assert balance == lots == moves, (
            f"after {step}: item/location {key}: balance {balance}, lots {lots}, moves {moves}"
        )
        result[key] = balance
    return result


def test_stock_stays_consistent_across_the_whole_flow(settings: Settings, setup: Engine) -> None:  # noqa: F811
    perms = PERMISSIONS | {"inv.barcode.manage", "inv.barcode.link", "inv.report.view", "inv.stock.view"}
    with make_client(settings, setup, perms) as api:
        flow(api, setup)


def flow(api: TestClient, setup: Engine) -> None:
    old, recent = date.today() - timedelta(days=400), date.today() - timedelta(days=30)

    # --- sample items: one with a manufacturer barcode, one serialized without any barcode
    with setup.begin() as c:
        c.execute(update(Item).where(Item.id == FILTER_ITEM).values(is_serialized=True))
    code = ok(
        api.post(
            f"{API}/items/{OIL_ITEM}/barcodes",
            json={"barcode": "8901234567890", "barcodeType": "EAN13", "packQty": "1", "isPrimary": True},
        )
    )
    assert code["barcode"] == "8901234567890"

    # --- GRN with rack choice: oil into A1 (old) and A2 (recent); serialized filters need serials
    no_serials = api.post(
        f"{PUR}/grns",
        json={
            "locationId": WH_MAIN,
            "supplierId": 51,
            "grnDate": old.isoformat(),
            "lines": [line(FILTER_ITEM, "2", binId=RACK_A1)],
        },
    )
    assert no_serials.status_code == 400  # serialized item without serial numbers
    g1 = grn(
        api,
        line(OIL_ITEM, "10", "100", binId=RACK_A1),
        line(FILTER_ITEM, "2", "50", binId=RACK_A1, serialNumbers=["F-1", "F-2"]),
        grn_date=old,
    )
    g2 = grn(api, line(OIL_ITEM, "6", "120", binId=RACK_A2), grn_date=recent)
    assert g1["status"] == "Posted" and g2["grnNo"] != g1["grnNo"]
    after_grn = assert_consistent(setup, "GRN")
    assert after_grn[(OIL_ITEM, WH_MAIN)] == 16 and after_grn[(FILTER_ITEM, WH_MAIN)] == 2

    # --- rack history shows both racks with their own quantities
    racks = {
        r["binCode"]: r for r in ok(api.get(f"{API}/items/{OIL_ITEM}/rack-history", params={"locationId": WH_MAIN}))
    }
    assert (d(racks["A1"]["qtyOnHand"]), d(racks["A2"]["qtyOnHand"])) == (10, 6)
    assert racks["A1"]["lastMovement"].upper() == "GRN"

    # --- scan the barcode: finds the item, its batches oldest first with the right age
    scan = ok(api.get(f"{API}/scan", params={"code": "8901234567890"}))
    assert scan["matches"][0]["code"] == "OIL-15W40"
    ages = [b["ageDays"] for b in scan["batches"]]
    assert ages == sorted(ages, reverse=True) and ages[0] >= 400 and ages[-1] == 30
    assert [d(b["qtyAvailable"]) for b in scan["batches"]] == [10, 6]

    # --- adjustment: damage -1 from the oldest oil, found +2 as a new batch
    ok(
        api.post(
            f"{API}/adjustments",
            json={"locationId": WH_MAIN, "reasonId": DAMAGE, "lines": [{"itemId": OIL_ITEM, "qtyChange": "-1"}]},
        ),
        201,
    )
    ok(
        api.post(
            f"{API}/adjustments",
            json={
                "locationId": WH_MAIN,
                "reasonId": FOUND,
                "lines": [{"itemId": OIL_ITEM, "qtyChange": "2", "binId": RACK_A2, "unitCost": "110"}],
            },
        ),
        201,
    )
    assert assert_consistent(setup, "adjustments")[(OIL_ITEM, WH_MAIN)] == 17

    # --- transfer 3 oil to the branch, received in full
    sent = ok(
        api.post(
            f"{API}/transfers",
            json={"fromLocationId": WH_MAIN, "toLocationId": BR_MAIN, "lines": [{"itemId": OIL_ITEM, "quantity": "3"}]},
        ),
        201,
    )
    ok(
        api.post(
            f"{API}/transfers/{sent['id']}/receive",
            json={"lines": [{"lineId": li["id"], "qtyReceived": li["quantity"]} for li in sent["lines"]]},
        )
    )
    state = assert_consistent(setup, "transfer")
    assert (state[(OIL_ITEM, WH_MAIN)], state[(OIL_ITEM, BR_MAIN)]) == (14, 3)

    # --- reserve 2 for the service call, issue them to the engineer, then 1 internal issue
    ok(
        api.post(
            f"{API}/reservations",
            json={
                "itemId": OIL_ITEM,
                "locationId": WH_MAIN,
                "quantity": "2",
                "reservedForType": "Service call",
                "serviceCallId": CALL,
            },
        ),
        201,
    )
    ok(
        api.post(
            f"{API}/stock-issues",
            json={
                "fromLocationId": WH_MAIN,
                "issueType": "Service",
                "serviceCallId": CALL,
                "issuedToEmployeeId": ENGINEER,
                "lines": [{"itemId": OIL_ITEM, "quantity": "2"}],
            },
        ),
        201,
    )
    ok(
        api.post(
            f"{API}/stock-issues",
            json={"fromLocationId": WH_MAIN, "issueType": "Internal", "lines": [{"itemId": OIL_ITEM, "quantity": "1"}]},
        ),
        201,
    )
    assert assert_consistent(setup, "issues")[(OIL_ITEM, WH_MAIN)] == 11

    # --- serialized filter issued, returned defective, scrapped
    serial = next(
        s for s in ok(api.get(f"{API}/serials", params={"itemId": FILTER_ITEM}))["items"] if s["serialNo"] == "F-1"
    )
    ok(
        api.post(
            f"{API}/stock-issues",
            json={
                "fromLocationId": WH_MAIN,
                "issueType": "Internal",
                "lines": [{"itemId": FILTER_ITEM, "quantity": "1", "serialIds": [serial["id"]]}],
            },
        ),
        201,
    )
    assert assert_consistent(setup, "serial issue")[(FILTER_ITEM, WH_MAIN)] == 1
    back = ok(
        api.post(
            f"{API}/defective-returns",
            json={
                "receivedLocationId": WH_MAIN,
                "itemId": FILTER_ITEM,
                "quantity": "1",
                "serialId": serial["id"],
                "faultDescription": "Cracked",
            },
        ),
        201,
    )
    ok(api.post(f"{API}/defective-returns/{back['id']}/decide", json={"disposition": "Scrap"}))
    assert_consistent(setup, "defective return")

    # --- ageing report (all places) agrees with the ledger, valued at each batch's own GRN cost
    rows = {r["code"]: r for r in ok(api.get(f"{API}/reports/ageing", params={"groupBy": "item"}))["rows"]}
    everywhere = sum(v for (item, _), v in assert_consistent(setup, "end").items() if item == OIL_ITEM)
    oil = rows["OIL-15W40"]
    assert d(oil["qty"]) == everywhere == 14  # 11 in the warehouse + 3 at the branch
    assert d(oil["value"]) == 6 * 100 + 6 * 120 + 2 * 110  # old batch, GRN 2, the found batch
    assert oil["oldestAgeDays"] == 400
    assert d(rows["FLT-01"]["qty"]) == 1  # F-2 only: F-1 was scrapped

    # --- every movement is traceable to a document
    with Session(setup) as s:
        untraceable = s.scalar(
            select(func.count())
            .select_from(StockMove)
            .where((StockMove.source_document_type == "") | (StockMove.reference.is_(None)))
        )
        assert untraceable == 0
