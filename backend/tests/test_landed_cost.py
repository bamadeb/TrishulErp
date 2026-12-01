"""Landed cost (G7): freight and other charges of a receipt are spread over its lines by value into the batch
cost; the GRN line keeps the supplier's price. On an order receipt the order's charges are shared by value.

route -> service -> ledger -> SQL (SQLite), on the purchases test database of test_purchases_api.py.
"""

from datetime import date
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from trishul_api.config import Settings
from trishul_api.db.models import StockLot

from .test_purchases_api import (  # noqa: F401 - db and client are fixtures
    ALL,
    API,
    FILTER_ITEM,
    OIL_ITEM,
    STORE,
    SUPPLIER,
    approved,
    client,
    d,
    db,
    make_client,
    ok,
    receive,
)


def lot_costs(db: Engine) -> list[Decimal]:
    with Session(db) as s:
        return [d(c) for c in s.scalars(select(StockLot.unit_cost).order_by(StockLot.id))]


def test_charges_on_a_receipt_go_into_the_batch_cost(client: TestClient, db: Engine) -> None:
    body = {"locationId": STORE, "supplierId": SUPPLIER, "grnDate": date.today().isoformat(), "otherCharges": "150",
            "lines": [{"itemId": OIL_ITEM, "quantity": "3", "unitCost": "400"},     # 1200: 2/3 of the value
                      {"itemId": FILTER_ITEM, "quantity": "2", "unitCost": "300"}]}  # 600: 1/3  # fmt: skip
    grn = ok(client.post(f"{API}/grns", json=body), 201)
    assert d(grn["otherCharges"]) == 150
    # 100 of the charges on the oil (33.3333 a unit), 50 on the filters (25 a unit).
    assert [(d(li["unitCost"]), d(li["landedUnitCost"])) for li in grn["lines"]] == [
        (400, Decimal("433.3333")),
        (300, 325),
    ]
    assert d(grn["totalValue"]) == 1800  # the supplier's value: invoices match it
    assert lot_costs(db) == [Decimal("433.3333"), 325]


def test_an_order_receipt_takes_the_orders_share_of_its_charges(client: TestClient, db: Engine) -> None:
    po = approved(client)  # subtotal 11500 with 100 other charges
    grn = receive(client, po, {FILTER_ITEM: "4"})  # 4 x 900 = 3600: 3600 / 11500 of 100 = 31.30
    assert d(grn["otherCharges"]) == Decimal("31.30")
    assert d(grn["lines"][0]["landedUnitCost"]) == Decimal("907.8250")  # 900 + 31.30 / 4
    # Charges given on the receipt win over the order's share; 0 means none.
    none = receive(client, po, {FILTER_ITEM: "1"}, otherCharges="0")
    assert (d(none["otherCharges"]), d(none["lines"][0]["landedUnitCost"])) == (0, 900)


def test_purchases_report_values_grns_at_price_and_landed_cost(
    client: TestClient, settings: Settings, db: Engine
) -> None:
    body = {"locationId": STORE, "supplierId": SUPPLIER, "grnDate": date.today().isoformat(), "otherCharges": "60",
            "lines": [{"itemId": OIL_ITEM, "quantity": "3", "unitCost": "400"}]}  # fmt: skip
    grn = ok(client.post(f"{API}/grns", json=body), 201)
    viewer = make_client(settings, db, ALL | {"inv.stock.view"})  # not closed: shared db
    by_item = ok(viewer.get("/api/v1/inv/reports/purchases"))
    assert [(r["code"], d(r["qtyAccepted"]), d(r["value"]), d(r["landedValue"]), d(r["charges"]))
            for r in by_item["rows"]] == [("TL07110", 3, 1200, 1260, 60)]  # fmt: skip
    by_grn = ok(viewer.get("/api/v1/inv/reports/purchases", params={"groupBy": "grn"}))["rows"]
    assert [(r["code"], r["context"]) for r in by_grn] == [(grn["grnNo"], grn["supplierName"])]
    assert d(by_grn[0]["landedValue"]) == 1260
