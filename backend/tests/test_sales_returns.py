"""Customer credit notes (G4): sales returns put goods back into the batches they were sold from; price
adjustments and discounts only credit. Both reduce the balance and settle the invoice.

route -> service -> ledger -> SQL (SQLite), on the sales test database of test_sales_api.py.
"""

from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import Engine

from trishul_api.config import Settings

from .test_sales_api import (  # noqa: F401 - db and client are fixtures
    ALL,
    API,
    BRANCH,
    BRAND,
    CUSTOMER,
    FILTER_ITEM,
    OIL_ITEM,
    STORE,
    approved,
    client,
    d,
    db,
    deliver,
    invoice_all,
    make_client,
    ok,
    stock,
)


def credit(client: TestClient, invoice: dict[str, Any], note_type: str, *lines: dict[str, Any]) -> Any:
    body = {"salesInvoiceId": invoice["id"], "noteType": note_type, "lines": list(lines)}
    return client.post(f"{API}/credit-notes", json=body)


def test_a_sales_return_puts_the_goods_back_and_reduces_what_the_customer_owes(client: TestClient, db: Engine) -> None:
    so = approved(client)
    deliver(client, so, {FILTER_ITEM: "8"})  # 6 from GRN/A, 2 from GRN/B
    invoice = invoice_all(client)  # 8 x 900 (1000 less 10%) = 7200 + 18% = 8496
    assert d(invoice["total"]) == 8496
    assert stock(db) == [("LOT1", 0), ("LOT2", 8), ("LOT3", 20)]

    returnable = ok(client.get(f"{API}/invoices/{invoice['id']}/returnable"))
    line = returnable["lines"][0]
    assert (d(line["qtyReturnable"]), d(line["unitPrice"]), line["isStock"]) == (8, 900, True)
    assert returnable["locationId"] == STORE  # where the delivery took it from

    back = {"salesInvoiceLineId": line["salesInvoiceLineId"], "quantity": "3"}
    note = ok(credit(client, invoice, "Sales return", back), 201)
    # 3 x 900 = 2700 + 18% = 486 -> 3186; set against the invoice at once.
    assert (note["creditNoteNo"], d(note["total"]), d(note["adjusted"])) == ("CN/001", 3186, 3186)
    assert note["lines"][0]["locationName"] == "Main store"
    # Back into the batch it left first (the oldest), so its GRN date and cost carry on.
    assert stock(db) == [("LOT1", 3), ("LOT2", 8), ("LOT3", 20)]

    after = ok(client.get(f"{API}/invoices/{invoice['id']}"))
    assert (d(after["outstanding"]), after["state"]) == (5310, "Partially paid")
    account = ok(client.get(f"{API}/customers/{CUSTOMER}"))
    assert (d(account["balance"]), d(account["credited"])) == (5310, 3186)
    statement = ok(client.get(f"{API}/customers/{CUSTOMER}/statement"))
    assert [(e["entryType"], d(e["balance"])) for e in statement["entries"] if e["balance"] is not None] == [
        ("Invoice", 8496),
        ("Credit note", 5310),
    ]

    # No more than invoiced less returned; an invoice with credit notes can't be cancelled.
    assert credit(client, invoice, "Sales return", {**back, "quantity": "6"}).status_code == 400
    assert d(ok(client.get(f"{API}/invoices/{invoice['id']}/returnable"))["lines"][0]["qtyReturnable"]) == 5
    assert client.post(f"{API}/invoices/{invoice['id']}/cancel", json={"reason": "Wrong customer"}).status_code == 409

    listed = ok(client.get(f"{API}/credit-notes", params={"salesInvoiceId": invoice["id"]}))
    assert [n["creditNoteNo"] for n in listed["items"]] == ["CN/001"]


def test_a_price_adjustment_credits_value_without_moving_stock(client: TestClient, db: Engine) -> None:
    body = {"customerId": CUSTOMER, "principalId": BRAND, "branchId": BRANCH, "locationId": STORE,
            "lines": [{"itemId": OIL_ITEM, "quantity": "3", "unitPrice": "450", "gstPct": "18"}]}  # fmt: skip
    invoice = ok(client.post(f"{API}/invoices", json=body), 201)  # 1350 + 243 = 1593
    line_id = ok(client.get(f"{API}/invoices/{invoice['id']}/returnable"))["lines"][0]["salesInvoiceLineId"]

    assert (
        credit(client, invoice, "Price adjustment", {"salesInvoiceLineId": line_id, "quantity": "3"}).status_code == 400
    )
    too_much = {"salesInvoiceLineId": line_id, "quantity": "3", "unitPrice": "451"}
    assert credit(client, invoice, "Price adjustment", too_much).status_code == 400  # above the invoiced price

    note = ok(credit(client, invoice, "Price adjustment", {"salesInvoiceLineId": line_id, "quantity": "3",
                                                           "unitPrice": "50"}), 201)  # fmt: skip
    assert (d(note["taxableValue"]), d(note["taxAmount"]), d(note["total"])) == (150, 27, 177)
    assert stock(db)[2] == ("LOT3", 17)  # no goods came back
    assert d(ok(client.get(f"{API}/customers/{CUSTOMER}"))["balance"]) == 1593 - 177

    # The value credited per line never goes above the line: 1350 - 150 = 1200 is left.
    over = {"salesInvoiceLineId": line_id, "quantity": "3", "unitPrice": "401"}
    assert credit(client, invoice, "Discount", over).status_code == 400
    ok(credit(client, invoice, "Discount", {**over, "unitPrice": "400"}), 201)


def test_credit_notes_need_their_permission(client: TestClient, settings: Settings, db: Engine) -> None:
    body = {"customerId": CUSTOMER, "principalId": BRAND, "branchId": BRANCH, "locationId": STORE,
            "lines": [{"itemId": OIL_ITEM, "quantity": "1", "unitPrice": "450", "gstPct": "18"}]}  # fmt: skip
    invoice = ok(client.post(f"{API}/invoices", json=body), 201)
    clerk = make_client(settings, db, ALL - {"sal.credit_note.manage"})  # not closed: shared db
    line = {"salesInvoiceLineId": 1, "quantity": "1"}
    assert credit(clerk, invoice, "Sales return", line).status_code == 403
    assert clerk.get(f"{API}/credit-notes").status_code == 200  # still sees them (sal.account.view)


def test_item_sales_report_nets_returns_and_shows_the_margin(client: TestClient, settings: Settings, db: Engine) -> None:
    so = approved(client)
    deliver(client, so, {FILTER_ITEM: "8"})  # cost (6 x 800 + 2 x 900) / 8 = 825 a unit
    invoice = invoice_all(client)  # 8 x 900 = 7200 before GST
    line_id = ok(client.get(f"{API}/invoices/{invoice['id']}/returnable"))["lines"][0]["salesInvoiceLineId"]
    ok(credit(client, invoice, "Sales return", {"salesInvoiceLineId": line_id, "quantity": "2"}), 201)

    viewer = make_client(settings, db, ALL | {"inv.stock.view"})  # not closed: shared db
    report = ok(viewer.get("/api/v1/inv/reports/item-sales"))
    row = report["rows"][0]
    assert row["code"] == "KF70500"
    # 8 sold, 2 back: 6 x 900 = 5400 net sales; cost 6 x 825 = 4950; margin 450.
    assert [d(row[k]) for k in ("qtySold", "qtyReturned", "netQty", "netSales", "cost", "margin")] == [
        8, 2, 6, 5400, 4950, 450,
    ]  # fmt: skip
    assert d(row["marginPct"]) == d("8.33")
    by_customer = ok(viewer.get("/api/v1/inv/reports/item-sales", params={"groupBy": "customer"}))["rows"]
    assert [(r["code"], d(r["netSales"])) for r in by_customer] == [("C1", 5400)]
    assert client.get("/api/v1/inv/reports/item-sales").status_code == 403  # needs inv.stock.view
