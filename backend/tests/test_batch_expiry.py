"""Batch / expiry tracking (G5): a batch-tracked item carries the manufacturer's batch and expiry on each stock
batch; it goes out earliest expiry first, and expired stock is never sold or issued.

route -> service -> ledger -> SQL (SQLite), on the inventory test database of test_inventory_api.py.
"""

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, update
from sqlalchemy.orm import Session

from trishul_api.common.errors import ApiError
from trishul_api.db.models import Item
from trishul_api.modules.inv.ledger import Source, StockLedger

from .sqlite_db import insert_row
from .test_inventory_api import (  # noqa: F401 - db and client are fixtures
    API,
    COMPANY,
    DAMAGE,
    OIL_ITEM,
    PUR,
    SUPPLIER,
    WH_MAIN,
    batches,
    client,
    d,
    days_ago,
    db,
    ok,
)

IN_20, IN_200 = date.today() + timedelta(days=20), date.today() + timedelta(days=200)
YESTERDAY = date.today() - timedelta(days=1)


def batch_tracked(db: Engine) -> None:
    with db.begin() as c:
        c.execute(update(Item).where(Item.id == OIL_ITEM).values(is_batch_tracked=True))


def receive(client: TestClient, grn_date: date, **line: Any) -> Any:
    body = {"locationId": WH_MAIN, "supplierId": SUPPLIER, "grnDate": grn_date.isoformat(),
            "lines": [{"itemId": OIL_ITEM, "quantity": "5", "unitCost": "100", **line}]}  # fmt: skip
    return client.post(f"{PUR}/grns", json=body)


def test_a_batch_tracked_item_needs_its_batch_number_and_shows_it(client: TestClient, db: Engine) -> None:
    batch_tracked(db)
    assert receive(client, days_ago(10)).status_code == 400  # no batch number
    late = {"batchNo": "B1", "mfgDate": date.today().isoformat(), "expiryDate": YESTERDAY.isoformat()}
    assert receive(client, days_ago(10), **late).status_code == 400  # expires before it was made
    grn = ok(receive(client, days_ago(10), batchNo=" b-77 ", expiryDate=IN_200.isoformat()), 201)
    assert (grn["lines"][0]["batchNo"], grn["lines"][0]["expiryDate"]) == ("b-77", IN_200.isoformat())
    row = ok(client.get(f"{API}/stock", params={"itemId": OIL_ITEM}))["items"][0]
    assert (row["batchNo"], row["expiryDate"]) == ("b-77", IN_200.isoformat())
    assert ok(client.get(f"{API}/stock", params={"search": "b-77"}))["total"] == 1


def test_stock_goes_out_earliest_expiry_first(client: TestClient, db: Engine) -> None:
    batch_tracked(db)
    ok(receive(client, days_ago(90), batchNo="OLD", expiryDate=IN_200.isoformat()), 201)  # older GRN, later expiry
    ok(receive(client, days_ago(5), batchNo="SOON", expiryDate=IN_20.isoformat()), 201)
    body = {"locationId": WH_MAIN, "reasonId": DAMAGE, "lines": [{"itemId": OIL_ITEM, "qtyChange": "-6"}]}
    ok(client.post(f"{API}/adjustments", json=body), 201)
    # All 5 of SOON first, then 1 of OLD (FIFO by GRN date would have taken OLD first).
    assert [(b[1], b[2]) for b in batches(db, WH_MAIN)] == [(days_ago(90), 4)]


def test_expired_stock_is_not_sold_and_shows_on_the_expiry_report(client: TestClient, db: Engine) -> None:
    batch_tracked(db)
    ok(receive(client, days_ago(400), batchNo="GONE", expiryDate=YESTERDAY.isoformat()), 201)
    ok(receive(client, days_ago(30), batchNo="SOON", expiryDate=IN_20.isoformat()), 201)
    ok(receive(client, days_ago(10), batchNo="LATER", expiryDate=IN_200.isoformat()), 201)

    report = ok(client.get(f"{API}/stock", params={"expiringWithinDays": 30, "sort": "expiryDate"}))["items"]
    assert [r["batchNo"] for r in report] == ["GONE", "SOON"]

    insert_row(db, "inv.movement_type", code="SALE", name="Sale", direction="Out")
    with Session(db) as s:
        item = s.get(Item, OIL_ITEM)
        assert item is not None
        ledger = StockLedger(s, company_id=COMPANY, user_id=1, at=datetime.now())
        taken = ledger.take(item=item, location_id=WH_MAIN, bin_id=None, quantity=Decimal(5), movement="SALE",
                            source=Source("SALES_INVOICE", 1, "SI/1"))  # fmt: skip
        assert [t.lot.batch_no for t in taken] == ["SOON"]  # the expired batch is passed over
        with pytest.raises(ApiError, match="expired batches left out"):
            ledger.take(item=item, location_id=WH_MAIN, bin_id=None, quantity=Decimal(6), movement="SALE",
                        source=Source("SALES_INVOICE", 1, "SI/1"))  # fmt: skip
        s.rollback()

    # Scrapping it by adjustment is how it leaves.
    lot_id = ok(client.get(f"{API}/stock", params={"search": "GONE"}))["items"][0]["stockLotId"]
    scrap = {"locationId": WH_MAIN, "reasonId": DAMAGE,
             "lines": [{"itemId": OIL_ITEM, "qtyChange": "-5", "stockLotId": lot_id}]}  # fmt: skip
    ok(client.post(f"{API}/adjustments", json=scrap), 201)
    assert ok(client.get(f"{API}/stock", params={"search": "GONE"}))["total"] == 0
