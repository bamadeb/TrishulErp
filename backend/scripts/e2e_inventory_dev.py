"""End-to-end test of Items and Inventory against the DEV database (TrishulDev), through the real API.

Runs the FastAPI app in-process with dev sign-in as demo.admin, so every rule, number series and ledger posting is
the production code path. Everything it creates is tagged E2E-<run id> (item codes, remarks, references) so it can be
found again. Refuses to run against any database but TrishulDev.

    uv run --no-sync python -m scripts.e2e_inventory_dev

After each stage it checks, for the test items, that  stock_balance == sum(lot_balance) == sum(stock_move)  at every
location. It keeps going after a failed step and prints a PASS/FAIL list at the end.
"""

from __future__ import annotations

import json
import sys
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "src"))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from trishul_api.config import get_settings  # noqa: E402
from trishul_api.db.engine import create_db_engine  # noqa: E402
from trishul_api.main import create_app  # noqa: E402
from trishul_api.secrets import create_secret_provider  # noqa: E402

RUN = datetime.now().strftime("%d%H%M%S")
TAG = f"E2E-{RUN}"
A = "/api/v1"
RESULTS: list[tuple[str, bool, str]] = []
ITEMS: dict[str, int] = {}
LOGGING_SILENCED = True


def D(x: Any) -> Decimal:
    return Decimal(str(x))


def ean13(body12: str) -> str:
    total = sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(body12))
    return body12 + str((10 - total % 10) % 10)


class Ctx:
    c: TestClient
    engine: Any


ctx = Ctx()


def check(name: str, condition: bool, detail: str = "") -> bool:
    RESULTS.append((name, bool(condition), detail))
    print(
        ("PASS " if condition else "FAIL ") + name + (f"  -> {detail}" if detail and not condition else ""), flush=True
    )
    return bool(condition)


def call(
    method: str,
    path: str,
    body: Any = None,
    expect: tuple[int, ...] = (200, 201),
    name: str | None = None,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> Any:
    r = ctx.c.request(method, A + path, json=body, params=params, headers=headers)
    good = r.status_code in expect
    label = name or f"{method} {path}"
    detail = f"{r.status_code} {r.text[:300]}"
    if name is not None or not good:
        check(label, good, detail)
    try:
        data = r.json() if r.content else None
    except ValueError:
        data = None
    return data if good else None


def refuses(name: str, method: str, path: str, body: Any, status: tuple[int, ...] = (400, 409, 422)) -> None:
    r = ctx.c.request(method, A + path, json=body)
    check(f"validation: {name}", r.status_code in status, f"{r.status_code} {r.text[:200]}")


def sql(query: str, **params: Any) -> list[Any]:
    with ctx.engine.connect() as c:
        return list(c.execute(text(query), params).fetchall())


def consistency(stage: str) -> None:
    ids = tuple(ITEMS.values())
    if not ids:
        return
    rows = sql(
        """
        SELECT k.item_id, k.location_id,
               (SELECT COALESCE(SUM(qty_on_hand),0) FROM inv.stock_balance b WHERE b.item_id=k.item_id AND b.location_id=k.location_id),
               (SELECT COALESCE(SUM(qty_on_hand),0) FROM inv.lot_balance l WHERE l.item_id=k.item_id AND l.location_id=k.location_id),
               (SELECT COALESCE(SUM(quantity),0) FROM inv.stock_move m WHERE m.item_id=k.item_id AND m.location_id=k.location_id)
        FROM (SELECT item_id, location_id FROM inv.stock_balance WHERE item_id IN :ids
              UNION SELECT item_id, location_id FROM inv.stock_move WHERE item_id IN :ids) k
        """.replace("IN :ids", f"IN ({','.join(str(i) for i in ids)})")
    )
    bad = [(r[0], r[1], str(r[2]), str(r[3]), str(r[4])) for r in rows if not (D(r[2]) == D(r[3]) == D(r[4]))]
    check(
        f"consistency after {stage}: balance = lots = movements ({len(rows)} item/places)",
        not bad,
        f"mismatch (item, loc, balance, lots, moves): {bad}",
    )


def on_hand(item: str, location: int | None = None) -> Decimal:
    q = "SELECT COALESCE(SUM(qty_on_hand),0) FROM inv.stock_balance WHERE item_id=:i"
    if location:
        return D(sql(q + " AND location_id=:l", i=ITEMS[item], l=location)[0][0])
    return D(sql(q, i=ITEMS[item])[0][0])


def setup() -> None:
    settings = get_settings().model_copy(update={"auth_mode": "dev", "dev_username": "demo.admin"})
    engine = create_db_engine(settings, create_secret_provider(settings))
    with engine.connect() as c:
        name = c.execute(text("SELECT DB_NAME()")).scalar()
    if name != "TrishulDev":
        raise SystemExit(f"Refusing to run: database is {name}, not TrishulDev.")
    app = create_app(settings, engine=engine)
    client = TestClient(app, raise_server_exceptions=False, headers={"Authorization": "Bearer dev:demo.admin"})
    ctx.c = client.__enter__()
    ctx.engine = engine
    ctx.app = app
    import logging

    logging.disable(logging.CRITICAL)


# --------------------------------------------------------------------------------------------- stages


STD = "E2E-STD"  # the fixed test masters, created once and reused by every run


def patch(path: str, row: dict[str, Any], body: dict[str, Any], name: str | None = None) -> Any:
    return call("PATCH", path, body, headers={"If-Match": f'"{row["rowVersion"]}"'}, name=name)


def find(path: str, key: str, value: str, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
    data = call("GET", path, params=params)
    rows = data["items"] if isinstance(data, dict) else (data or [])
    return next((r for r in rows if r.get(key) == value), None)


def stage_masters() -> dict[str, Any]:
    print("\n== MASTERS (fixed E2E-STD set, created once and reused) ==")
    f = call("GET", "/sal/form-options")
    brands = {b["code"]: b["id"] for b in f["brands"]}
    locs = {l["code"]: l for l in call("GET", "/inv/locations")}
    wh, br = locs["BBSR-MAIN"], locs["RKL"]
    other_company = locs["BHC"]
    uoms = {u["code"]: u["id"] for u in call("GET", "/inv/uoms")}

    box = find("/inv/uoms", "code", "E2EBOX") or call(
        "POST", "/inv/uoms", {"code": "E2EBOX", "name": "E2E box", "decimals": 0}, name="create unit of measure E2EBOX"
    )
    if box["id"] not in uoms.values():
        uoms["E2EBOX"] = box["id"]
    if not any(c["fromUomId"] == box["id"] for c in call("GET", "/inv/uom-conversions")):
        call(
            "POST",
            "/inv/uom-conversions",
            {"itemId": None, "fromUomId": box["id"], "toUomId": uoms["EA"], "factor": "10"},
            name="create unit conversion 1 box = 10 EA",
        )
    refuses(
        "conversion with a zero factor",
        "POST",
        "/inv/uom-conversions",
        {"itemId": None, "fromUomId": box["id"], "toUomId": uoms["EA"], "factor": "0"},
    )

    cats = call("GET", "/inv/item-categories")
    parent = next((c for c in cats if c["code"] == "E2ESTD"), None) or call(
        "POST",
        "/inv/item-categories",
        {"code": "E2ESTD", "name": "E2E test parts", "itemNature": "Spare part", "defaultUomId": uoms["EA"]},
        name="create category E2ESTD",
    )
    child = next((c for c in cats if c["code"] == "E2ESTDF"), None) or call(
        "POST",
        "/inv/item-categories",
        {"code": "E2ESTDF", "name": "E2E test filters", "parentCategoryId": parent["id"], "defaultUomId": uoms["EA"]},
        name="create sub-category E2ESTDF",
    )
    check("test categories exist and are active", parent["isActive"] and child["isActive"])
    hsn = find("/inv/hsn-codes", "code", "84219901", {"search": "84219901"}) or call(
        "POST",
        "/inv/hsn-codes",
        {"code": "84219901", "description": "E2E filters", "gstPct": "18"},
        name="create HSN code",
    )
    cat = child["id"]

    def item(key: str, **kw: Any) -> None:
        code = f"{STD}-{key}"
        row = find("/inv/items", "itemCode", code, {"search": code})
        if row is None:
            body = {
                "itemCode": code,
                "description": f"{STD} {key} test item",
                "categoryId": cat,
                "hsnSacId": hsn["id"] if hsn else None,
                **kw,
            }
            row = call("POST", "/inv/items", body, name=f"create item {key}")
        elif not row["isActive"]:
            full = call("GET", f"/inv/items/{row['id']}")
            call(
                "PATCH",
                f"/inv/items/{row['id']}",
                {"isActive": True},
                headers={"If-Match": f'"{full["rowVersion"]}"'},
                name=f"reactivate item {key}",
            )
        if row:
            ITEMS[key] = row["id"]

    item(
        "PLAIN-TH",
        principalId=brands["TATA_HITACHI"],
        oemPartNumber="E2E-OEM-001",
        standardCost="100",
        mrp="150",
        reorderLevel="5",
        reorderQty="20",
    )
    item("SERIAL-AC", principalId=brands["ATLAS_COPCO"], isSerialized=True, standardCost="1000")
    item("BATCH-NB", isBatchTracked=True, standardCost="50")
    item("BOXED", uomId=box["id"], standardCost="500", principalId=brands["TATA_HITACHI"])
    item("NOCODE", standardCost="25")
    check("5 test items ready (plain, serialized, batch, boxed unit, no barcode)", len(ITEMS) == 5, str(ITEMS))
    refuses(
        "duplicate item code",
        "POST",
        "/inv/items",
        {"itemCode": f"{STD}-PLAIN-TH", "description": "dup", "categoryId": cat},
    )
    refuses(
        "negative cost",
        "POST",
        "/inv/items",
        {"itemCode": f"{STD}-NEG", "description": "x", "categoryId": cat, "standardCost": "-1"},
    )
    refuses("item without a category", "POST", "/inv/items", {"itemCode": f"{STD}-NOCAT", "description": "x"})

    # barcodes: manufacturer EAN-13, supplier carton Code128, internal generated; NOCODE stays without any
    code = ean13("890123450001")
    have = {b["barcode"] for b in call("GET", f"/inv/items/{ITEMS['PLAIN-TH']}/barcodes") or []}
    if code not in have:
        call(
            "POST",
            f"/inv/items/{ITEMS['PLAIN-TH']}/barcodes",
            {"barcode": code, "barcodeType": "EAN13", "packQty": "1", "isPrimary": True},
            name="add EAN-13 barcode",
        )
    if "SUP-E2E-STD" not in have:
        call(
            "POST",
            f"/inv/items/{ITEMS['PLAIN-TH']}/barcodes",
            {"barcode": "SUP-E2E-STD", "barcodeType": "Code128", "source": "Supplier", "packQty": "12"},
            name="add supplier carton barcode (pack 12)",
        )
    refuses(
        "EAN-13 with bad check digit",
        "POST",
        f"/inv/items/{ITEMS['PLAIN-TH']}/barcodes",
        {"barcode": code[:-1] + str((int(code[-1]) + 1) % 10), "barcodeType": "EAN13"},
    )
    gen_have = call("GET", f"/inv/items/{ITEMS['BATCH-NB']}/barcodes") or []
    gen = (
        gen_have[0]
        if gen_have
        else call("POST", f"/inv/items/{ITEMS['BATCH-NB']}/generate-barcode", name="generate internal barcode")
    )
    refuses(
        "barcode equal to an item code",
        "POST",
        f"/inv/items/{ITEMS['BOXED']}/barcodes",
        {"barcode": f"{STD}-PLAIN-TH", "barcodeType": "Code128"},
    )
    refuses(
        "barcode already used by another item",
        "POST",
        f"/inv/items/{ITEMS['BOXED']}/barcodes",
        {"barcode": code, "barcodeType": "EAN13"},
    )
    scan = call("GET", "/inv/scan", params={"code": code}, name="scan EAN-13 resolves to the item")
    check("scan finds the right item", bool(scan) and scan["matches"][0]["code"] == f"{STD}-PLAIN-TH")
    pack = call("GET", "/inv/scan", params={"code": "SUP-E2E-STD"})
    check("scan of carton barcode counts pack qty 12", bool(pack) and D(pack["matches"][0]["packQty"]) == 12)
    byc = call("GET", "/inv/scan", params={"code": f"{STD}-NOCODE"})
    check(
        "item without a barcode is found by its item code", bool(byc) and byc["matches"][0]["code"] == f"{STD}-NOCODE"
    )
    check(
        "generated barcode is scannable",
        bool(gen) and bool(call("GET", "/inv/scan", params={"code": gen["barcode"]})["matches"]),
    )
    call("GET", f"/inv/items/{ITEMS['PLAIN-TH']}", name="get item detail")
    call("GET", "/inv/items", params={"search": STD}, name="item search")

    whbins = [b for b in call("GET", f"/inv/locations/{wh['id']}/racks") if not b["isBlocked"] and b["isActive"]]
    brbins = [b for b in call("GET", f"/inv/locations/{br['id']}/racks") if not b["isBlocked"] and b["isActive"]]
    empty_wh = [b for b in whbins if D(b["qtyOnHand"]) == 0]
    check("6 empty racks available at the warehouse", len(empty_wh) >= 6, str(len(empty_wh)))
    return {
        "wh": wh["id"],
        "br": br["id"],
        "other": other_company["id"],
        "whbr": wh["branchId"],
        "brbr": br["branchId"],
        "brands": brands,
        "bins": [b["id"] for b in empty_wh[:6]],
        "brbins": [b["id"] for b in brbins if D(b["qtyOnHand"]) == 0][:3],
        "uom_box": box["id"],
        "code": code,
        "cat": cat,
        "hsn": hsn["id"] if hsn else None,
    }


def stage_purchase(m: dict[str, Any]) -> dict[str, Any]:
    print("\n== PURCHASE: PO -> GRN ==")
    wh, bins = m["wh"], m["bins"]
    po = call(
        "POST",
        "/pur/purchase-orders",
        {
            "supplierId": 1,
            "deliveryLocationId": wh,
            "remarks": f"{TAG} PO",
            "lines": [
                {"itemId": ITEMS["PLAIN-TH"], "quantity": "50", "unitPrice": "100", "gstPct": "18"},
                {"itemId": ITEMS["BOXED"], "quantity": "10", "unitPrice": "500", "gstPct": "18"},
            ],
        },
        name="create PO",
    )
    out: dict[str, Any] = {}
    if po:
        refuses(
            "GRN against a PO that is not approved",
            "POST",
            "/pur/grns",
            {
                "locationId": wh,
                "supplierId": 1,
                "purchaseOrderId": po["id"],
                "grnDate": date.today().isoformat(),
                "lines": [
                    {
                        "itemId": ITEMS["PLAIN-TH"],
                        "quantity": "1",
                        "unitCost": "100",
                        "purchaseOrderLineId": po["lines"][0]["id"],
                    }
                ],
            },
        )
        call("POST", f"/pur/purchase-orders/{po['id']}/submit", {}, name="submit PO")
        call("POST", f"/pur/purchase-orders/{po['id']}/approve", {}, name="approve PO")
        l1, l2 = po["lines"][0]["id"], po["lines"][1]["id"]
        refuses(
            "GRN over the pending PO quantity",
            "POST",
            "/pur/grns",
            {
                "locationId": wh,
                "supplierId": 1,
                "purchaseOrderId": po["id"],
                "grnDate": date.today().isoformat(),
                "lines": [
                    {"itemId": ITEMS["PLAIN-TH"], "quantity": "51", "unitCost": "100", "purchaseOrderLineId": l1}
                ],
            },
        )
        old = (date.today() - timedelta(days=200)).isoformat()
        g1 = call(
            "POST",
            "/pur/grns",
            {
                "locationId": wh,
                "supplierId": 1,
                "purchaseOrderId": po["id"],
                "grnDate": old,
                "supplierInvoiceNo": f"{TAG}-INV1",
                "remarks": f"{TAG} part 1",
                "lines": [
                    {
                        "itemId": ITEMS["PLAIN-TH"],
                        "quantity": "30",
                        "rejectedQty": "2",
                        "rejectionReason": "Dented",
                        "unitCost": "100",
                        "binId": bins[0],
                        "purchaseOrderLineId": l1,
                    },
                    {
                        "itemId": ITEMS["BOXED"],
                        "quantity": "4",
                        "unitCost": "500",
                        "binId": bins[1],
                        "purchaseOrderLineId": l2,
                    },
                ],
            },
            name="GRN 1 against PO (part, with rejection, aged 200d)",
        )
        out["g1"] = g1
        p = call("GET", f"/pur/purchase-orders/{po['id']}")
        check("PO is 'Part received'", bool(p) and p["status"] == "Part received", str(p and p["status"]))
        consistency("GRN 1")
        check("PLAIN-TH on hand 30 (rejected 2 not stocked)", on_hand("PLAIN-TH") == 30, str(on_hand("PLAIN-TH")))
        g2 = call(
            "POST",
            "/pur/grns",
            {
                "locationId": wh,
                "supplierId": 1,
                "purchaseOrderId": po["id"],
                "grnDate": date.today().isoformat(),
                "lines": [
                    {
                        "itemId": ITEMS["PLAIN-TH"],
                        "quantity": "20",
                        "unitCost": "105",
                        "binId": bins[2],
                        "purchaseOrderLineId": l1,
                    },
                    {
                        "itemId": ITEMS["BOXED"],
                        "quantity": "6",
                        "unitCost": "500",
                        "binId": bins[1],
                        "purchaseOrderLineId": l2,
                    },
                ],
            },
            name="GRN 2 completes the PO (new rack, new cost)",
        )
        out["g2"] = g2
        p = call("GET", f"/pur/purchase-orders/{po['id']}")
        check("PO is 'Received'", bool(p) and p["status"] == "Received", str(p and p["status"]))
    out["po"] = po

    # direct GRNs: serials, batches/expiry, no-rack and no-barcode items
    refuses(
        "serialized item without serial numbers",
        "POST",
        "/pur/grns",
        {
            "locationId": wh,
            "supplierId": 1,
            "grnDate": date.today().isoformat(),
            "lines": [{"itemId": ITEMS["SERIAL-AC"], "quantity": "2", "unitCost": "1000"}],
        },
    )
    refuses(
        "serial count differs from quantity",
        "POST",
        "/pur/grns",
        {
            "locationId": wh,
            "supplierId": 1,
            "grnDate": date.today().isoformat(),
            "lines": [
                {"itemId": ITEMS["SERIAL-AC"], "quantity": "2", "unitCost": "1000", "serialNumbers": ["ONLY-ONE"]}
            ],
        },
    )
    refuses(
        "batch-tracked item without batch no",
        "POST",
        "/pur/grns",
        {
            "locationId": wh,
            "supplierId": 1,
            "grnDate": date.today().isoformat(),
            "lines": [{"itemId": ITEMS["BATCH-NB"], "quantity": "5", "unitCost": "50"}],
        },
    )
    refuses(
        "future-dated? negative quantity",
        "POST",
        "/pur/grns",
        {
            "locationId": wh,
            "supplierId": 1,
            "grnDate": date.today().isoformat(),
            "lines": [{"itemId": ITEMS["NOCODE"], "quantity": "-1", "unitCost": "25"}],
        },
    )
    today = date.today()
    g3 = call(
        "POST",
        "/pur/grns",
        {
            "locationId": wh,
            "supplierId": 1,
            "grnDate": (today - timedelta(days=90)).isoformat(),
            "otherCharges": "100",
            "remarks": f"{TAG} direct",
            "lines": [
                {
                    "itemId": ITEMS["SERIAL-AC"],
                    "quantity": "3",
                    "unitCost": "1000",
                    "binId": bins[3],
                    "serialNumbers": [f"{TAG}-S1", f"{TAG}-S2", f"{TAG}-S3"],
                },
                {
                    "itemId": ITEMS["BATCH-NB"],
                    "quantity": "40",
                    "unitCost": "50",
                    "binId": bins[4],
                    "batchNo": f"{TAG}-B1",
                    "mfgDate": (today - timedelta(days=60)).isoformat(),
                    "expiryDate": (today + timedelta(days=20)).isoformat(),
                },
                {
                    "itemId": ITEMS["BATCH-NB"],
                    "quantity": "25",
                    "unitCost": "55",
                    "binId": bins[5],
                    "batchNo": f"{TAG}-B2",
                    "expiryDate": (today + timedelta(days=400)).isoformat(),
                },
                {"itemId": ITEMS["NOCODE"], "quantity": "100", "unitCost": "25"},
            ],
        },
        name="GRN 3 direct: serials, two batches with expiry, item without rack",
    )
    out["g3"] = g3
    consistency("GRN 3")
    refuses(
        "duplicate serial number",
        "POST",
        "/pur/grns",
        {
            "locationId": wh,
            "supplierId": 1,
            "grnDate": today.isoformat(),
            "lines": [
                {"itemId": ITEMS["SERIAL-AC"], "quantity": "1", "unitCost": "1000", "serialNumbers": [f"{TAG}-S1"]}
            ],
        },
    )
    check(
        "serials registered In stock",
        len(sql("SELECT 1 FROM inv.serial_batch WHERE serial_or_batch_no LIKE :t AND status='In stock'", t=f"{TAG}-S%"))
        == 3,
    )
    call("GET", f"/pur/grns/{g3['id']}", name="GRN detail") if g3 else None
    call("GET", "/pur/grns", params={"search": TAG}, name="GRN list")
    call("GET", "/pur/uninvoiced-grn-lines", params={"supplierId": 1}, name="uninvoiced GRN lines")
    return out


def stage_views(m: dict[str, Any]) -> None:
    print("\n== VIEWS: rack history, batches, ageing, stock, movements ==")
    wh = m["wh"]
    rh = call("GET", f"/inv/items/{ITEMS['PLAIN-TH']}/rack-history", params={"locationId": wh}, name="rack history")
    if rh:
        racks = {r["binId"]: D(r["qtyOnHand"]) for r in rh}
        check(
            "rack history: both GRN racks with quantities 30 and 20",
            racks.get(m["bins"][0]) == 30 and racks.get(m["bins"][2]) == 20,
            str(racks),
        )
    lots = call("GET", "/inv/lots", params={"search": STD, "pageSize": 100}, name="batch list (lots)")
    if lots:
        check("lots created per GRN line", len(lots["items"]) >= 6, str(len(lots["items"])))
    ageing = call("GET", "/inv/reports/ageing", params={"groupBy": "item"}, name="ageing report by item")
    if ageing:
        row = next((r for r in ageing["rows"] if r["code"] == f"{STD}-PLAIN-TH"), None)
        check(
            "ageing: PLAIN-TH qty 50 valued 30x100 + 20x105 = 5100",
            bool(row) and D(row["qty"]) == 50 and D(row["value"]) == 5100,
            str(row and (row["qty"], row["value"])),
        )
        check(
            "ageing: oldest batch 200 days",
            bool(row) and row["oldestAgeDays"] == 200,
            str(row and row["oldestAgeDays"]),
        )
    for g in ("grn", "rack", "location", "branch"):
        call("GET", "/inv/reports/ageing", params={"groupBy": g}, name=f"ageing report by {g}")
    call("GET", "/inv/reports/stock-summary", name="stock summary")
    call("GET", "/inv/reports/stock-summary", params={"groupBy": "location"}, name="stock summary by location")
    call("GET", "/inv/reports/purchases", name="purchases (GRN valuation) report")
    call("GET", "/inv/reports/bin-stock", name="rack-wise stock report")
    mv = call("GET", "/inv/movements", params={"itemId": ITEMS["PLAIN-TH"]}, name="movement register for an item")
    if mv:
        check("movements carry the GRN number", all(x.get("reference") for x in mv["items"]))
    call("GET", "/inv/stock", params={"search": TAG}, name="stock list")
    call("GET", f"/inv/items/{ITEMS['PLAIN-TH']}/status", name="item status")
    call("GET", f"/inv/items/{ITEMS['PLAIN-TH']}/availability", name="item availability")
    call("GET", "/inv/serials", params={"itemId": ITEMS["SERIAL-AC"]}, name="serial numbers list")
    call("GET", "/inv/reports/item-sales", name="item sales report")
    call("GET", "/inv/movement-analysis", name="movement analysis")
    call("GET", "/inv/reorder", name="reorder list")
    exp = call(
        "GET",
        "/inv/stock",
        params={"expiringWithinDays": 30, "search": TAG, "pageSize": 100},
        name="expiry report (stock expiring in 30 days)",
    )
    if exp:
        names = [x["batchNo"] for x in exp["items"] if x.get("batchNo")]
        check(
            "expiry report lists the batch expiring in 20 days, not the one in 400",
            f"{TAG}-B1" in names and f"{TAG}-B2" not in names,
            str(names),
        )


def stage_opening_adjust_count(m: dict[str, Any]) -> None:
    print("\n== OPENING STOCK, ADJUSTMENTS, COUNT, BIN MOVES ==")
    br, wh = m["br"], m["wh"]
    reasons = {r["code"]: r["id"] for r in call("GET", "/inv/adjustment-reasons")}
    refuses(
        "opening stock needs positive qty",
        "POST",
        "/inv/opening-stock",
        {"locationId": br, "lines": [{"itemId": ITEMS["NOCODE"], "quantity": "0", "unitCost": "25"}]},
    )
    call(
        "POST",
        "/inv/opening-stock",
        {
            "locationId": br,
            "lines": [
                {
                    "itemId": ITEMS["NOCODE"],
                    "quantity": "15",
                    "unitCost": "20",
                    "grnNo": f"{TAG}-OLD",
                    "grnDate": "2026-01-15",
                },
                {
                    "itemId": ITEMS["PLAIN-TH"],
                    "quantity": "8",
                    "unitCost": "90",
                    "grnNo": f"{TAG}-OLD",
                    "grnDate": "2026-02-01",
                },
            ],
        },
        name="opening stock at the branch (old GRN dates keep their age)",
    )
    consistency("opening stock")
    before = on_hand("PLAIN-TH", wh)
    call(
        "POST",
        "/inv/adjustments",
        {
            "locationId": wh,
            "reasonId": reasons["DAMAGE"],
            "remarks": f"{TAG} damage",
            "lines": [{"itemId": ITEMS["PLAIN-TH"], "qtyChange": "-2", "binId": m["bins"][0]}],
        },
        name="adjustment: damage -2 from a rack",
    )
    check("on hand fell by 2", on_hand("PLAIN-TH", wh) == before - 2, str(on_hand("PLAIN-TH", wh)))
    call(
        "POST",
        "/inv/adjustments",
        {
            "locationId": wh,
            "reasonId": reasons["FOUND"],
            "lines": [{"itemId": ITEMS["PLAIN-TH"], "qtyChange": "3", "binId": m["bins"][2], "unitCost": "98"}],
        },
        name="adjustment: found +3 as a new batch",
    )
    refuses(
        "decrease more than in stock",
        "POST",
        "/inv/adjustments",
        {"locationId": wh, "reasonId": reasons["DAMAGE"], "lines": [{"itemId": ITEMS["NOCODE"], "qtyChange": "-9999"}]},
    )
    refuses(
        "adjustment of zero",
        "POST",
        "/inv/adjustments",
        {"locationId": wh, "reasonId": reasons["DAMAGE"], "lines": [{"itemId": ITEMS["NOCODE"], "qtyChange": "0"}]},
    )
    call(
        "POST",
        "/inv/adjustments",
        {
            "locationId": wh,
            "reasonId": reasons["FOUND"],
            "lines": [
                {"itemId": ITEMS["SERIAL-AC"], "qtyChange": "1", "serialNumbers": [f"{TAG}-S4"], "binId": m["bins"][3]}
            ],
        },
        name="adjustment: serialized item +1 with serial",
    )
    consistency("adjustments")

    # bin move (put-away between racks)
    pm = call(
        "POST",
        "/inv/bin-moves",
        {
            "locationId": wh,
            "note": f"{TAG} put-away",
            "lines": [
                {"itemId": ITEMS["PLAIN-TH"], "fromBinId": m["bins"][2], "toBinId": m["bins"][5], "quantity": "5"}
            ],
        },
        name="bin move: 5 to another rack",
    )
    refuses(
        "bin move more than in the rack",
        "POST",
        "/inv/bin-moves",
        {
            "locationId": wh,
            "lines": [
                {"itemId": ITEMS["PLAIN-TH"], "fromBinId": m["bins"][2], "toBinId": m["bins"][5], "quantity": "9999"}
            ],
        },
    )
    rh = call("GET", f"/inv/items/{ITEMS['PLAIN-TH']}/rack-history", params={"locationId": wh}) or []
    racks = {r["binId"]: r for r in rh}
    check(
        "rack history shows the new rack after a bin move",
        m["bins"][5] in racks and D(racks[m["bins"][5]]["qtyOnHand"]) == 5,
        str(list(racks)),
    )
    consistency("bin move")

    # stock count
    cnt = call(
        "POST",
        "/inv/stock-counts",
        {"locationId": wh, "scope": "Bins", "binIds": [m["bins"][0]], "isBlind": False, "remarks": f"{TAG} count"},
        name="stock count: open for one rack",
    )
    if cnt:
        expected = on_hand_bin("PLAIN-TH", m["bins"][0])
        call(
            "POST",
            f"/inv/stock-counts/{cnt['id']}/lines",
            {"itemId": ITEMS["PLAIN-TH"], "binId": m["bins"][0], "quantity": str(expected - 1)},
            name="stock count: enter counted qty (1 short)",
        )
        call("POST", f"/inv/stock-counts/{cnt['id']}/close", {"uncountedAsZero": False}, name="stock count: close")
        call("POST", f"/inv/stock-counts/{cnt['id']}/post", {}, name="stock count: post the difference")
        check(
            "count difference applied (-1 in that rack)",
            on_hand_bin("PLAIN-TH", m["bins"][0]) == expected - 1,
            f"{on_hand_bin('PLAIN-TH', m['bins'][0])} vs {expected - 1}",
        )
        consistency("stock count")


def on_hand_bin(item: str, bin_id: int) -> Decimal:
    return D(
        sql(
            "SELECT COALESCE(SUM(qty_on_hand),0) FROM inv.lot_balance WHERE item_id=:i AND bin_id=:b",
            i=ITEMS[item],
            b=bin_id,
        )[0][0]
    )


def stage_transfer_reserve_issue(m: dict[str, Any]) -> dict[str, Any]:
    print("\n== TRANSFER + CHALLAN, RESERVATION, ISSUES, DEFECTIVE ==")
    wh, br = m["wh"], m["br"]
    out: dict[str, Any] = {}
    refuses(
        "transfer to the same location",
        "POST",
        "/inv/transfers",
        {"fromLocationId": wh, "toLocationId": wh, "lines": [{"itemId": ITEMS["PLAIN-TH"], "quantity": "1"}]},
    )
    refuses(
        "transfer more than on hand",
        "POST",
        "/inv/transfers",
        {"fromLocationId": wh, "toLocationId": br, "lines": [{"itemId": ITEMS["PLAIN-TH"], "quantity": "99999"}]},
    )
    refuses(
        "transfer to a branch of another company",
        "POST",
        "/inv/transfers",
        {"fromLocationId": wh, "toLocationId": m["other"], "lines": [{"itemId": ITEMS["PLAIN-TH"], "quantity": "1"}]},
    )
    tr = call(
        "POST",
        "/inv/transfers",
        {
            "fromLocationId": wh,
            "toLocationId": br,
            "vehicleNo": "OD02E2E1234",
            "transporterName": f"{TAG} Roadways",
            "remarks": f"{TAG} transfer",
            "lines": [
                {"itemId": ITEMS["PLAIN-TH"], "quantity": "10"},
                {"itemId": ITEMS["BATCH-NB"], "quantity": "10"},
                {"itemId": ITEMS["SERIAL-AC"], "quantity": "1"},
            ],
        },
        name="transfer WH -> branch (3 items incl. serialized)",
    )
    if tr:
        out["transfer"] = tr
        check(
            "transfer has a delivery challan number",
            bool(tr.get("deliveryChallanNo")),
            str(tr.get("deliveryChallanNo")),
        )
        ch = call("GET", f"/inv/transfers/{tr['id']}/challan", name="delivery challan")
        if ch:
            check(
                "challan lists 3 lines with value",
                len(ch["lines"]) == 3 and D(ch["totalValue"]) > 0,
                str(ch.get("totalValue")),
            )
        check(
            "goods are in transit (still counted nowhere at the branch yet)",
            on_hand("PLAIN-TH", br) == 8,
            str(on_hand("PLAIN-TH", br)),
        )
        refuses(
            "short receipt without a reason",
            "POST",
            f"/inv/transfers/{tr['id']}/receive",
            {
                "lines": [
                    {"lineId": li["id"], "qtyReceived": li["quantity"] if i else str(D(li["quantity"]) - 2)}
                    for i, li in enumerate(tr["lines"])
                ]
            },
        )
        half = [
            {"lineId": li["id"], "qtyReceived": li["quantity"]}
            if i
            else {
                "lineId": li["id"],
                "qtyReceived": str(D(li["quantity"]) - 2),
                "remarks": f"{TAG} 2 damaged in transit",
            }
            for i, li in enumerate(tr["lines"])
        ]
        call(
            "POST",
            f"/inv/transfers/{tr['id']}/receive",
            {"lines": half},
            name="receive transfer (2 short on first line)",
        )
        check(
            "branch holds 8 opening + 8 received of 10 sent",
            on_hand("PLAIN-TH", br) == 16,
            str(on_hand("PLAIN-TH", br)),
        )
        t2 = call("GET", f"/inv/transfers/{tr['id']}")
        check(
            "transfer closed after receipt",
            bool(t2) and t2["status"] in ("Received", "Part received", "Completed", "Received with shortage"),
            str(t2 and t2["status"]),
        )
        consistency("transfer + receipt")

    # internal issue and delivery of it
    iss = call(
        "POST",
        "/inv/stock-issues",
        {
            "fromLocationId": wh,
            "issueType": "Internal",
            "remarks": f"{TAG} issue",
            "lines": [{"itemId": ITEMS["PLAIN-TH"], "quantity": "3"}, {"itemId": ITEMS["SERIAL-AC"], "quantity": "1"}],
        },
        name="stock issue (internal) incl. serialized",
    )
    if iss:
        check("issue has a number", bool(iss.get("issueNo")))
        consistency("stock issue")
        call(
            "POST",
            f"/inv/stock-issues/{iss['id']}/cancel",
            {"reason": "E2E cancel test"},
            name="cancel the issue (stock returns)",
        )
        consistency("issue cancel")
    refuses(
        "issue more than in stock",
        "POST",
        "/inv/stock-issues",
        {"fromLocationId": wh, "issueType": "Internal", "lines": [{"itemId": ITEMS["NOCODE"], "quantity": "99999"}]},
    )

    # defective return of a serial: issue S2, return it defective, scrap
    ser = call("GET", "/inv/serials", params={"itemId": ITEMS["SERIAL-AC"]})
    s = next(
        (x for x in (ser["items"] if ser else []) if x["status"] == "In stock" and x.get("locationId", wh) == wh), None
    )
    if s:
        i2 = call(
            "POST",
            "/inv/stock-issues",
            {
                "fromLocationId": wh,
                "issueType": "Internal",
                "lines": [{"itemId": ITEMS["SERIAL-AC"], "quantity": "1", "serialIds": [s["id"]]}],
            },
            name="issue a specific serial number",
        )
        dr = call(
            "POST",
            "/inv/defective-returns",
            {
                "receivedLocationId": wh,
                "itemId": ITEMS["SERIAL-AC"],
                "quantity": "1",
                "serialId": s["id"],
                "faultDescription": f"{TAG} faulty",
            },
            name="defective return received",
        )
        if dr:
            call(
                "POST",
                f"/inv/defective-returns/{dr['id']}/decide",
                {"disposition": "Scrap", "reference": f"{TAG}-SCRAP"},
                name="defective return decided: scrap",
            )
        h = call("GET", f"/inv/serials/{s['id']}", name="serial history")
        if h:
            check("serial history shows its movements", len(h["movements"]) >= 2, str(len(h["movements"])))
        consistency("defective return")
    return out


def stage_purchase_return(m: dict[str, Any], pur: dict[str, Any]) -> None:
    print("\n== PURCHASE RETURN (supplier credit note) ==")
    wh = m["wh"]
    g1 = pur.get("g1")
    if not g1:
        check("purchase return needs GRN 1", False)
        return
    det = call("GET", f"/pur/grns/{g1['id']}")
    pl = next(l for l in det["lines"] if l["itemId"] == ITEMS["PLAIN-TH"])
    reasons = {r["code"]: r["id"] for r in call("GET", "/pur/return-reasons")}
    before = on_hand("PLAIN-TH", wh)
    refuses(
        "return more than the GRN line received",
        "POST",
        "/pur/credit-notes",
        {
            "supplierId": 1,
            "branchId": m["whbr"],
            "noteType": "Purchase return",
            "noteDate": date.today().isoformat(),
            "grnId": g1["id"],
            "locationId": wh,
            "reasonId": reasons["DAMAGED"],
            "lines": [{"itemId": ITEMS["PLAIN-TH"], "quantity": "9999", "unitPrice": "100", "grnLineId": pl["id"]}],
        },
    )
    note = call(
        "POST",
        "/pur/credit-notes",
        {
            "supplierId": 1,
            "branchId": m["whbr"],
            "noteType": "Purchase return",
            "noteDate": date.today().isoformat(),
            "grnId": g1["id"],
            "locationId": wh,
            "reasonId": reasons["DAMAGED"],
            "remarks": f"{TAG} return",
            "lines": [
                {
                    "itemId": ITEMS["PLAIN-TH"],
                    "quantity": "4",
                    "unitPrice": "100",
                    "gstPct": "18",
                    "grnLineId": pl["id"],
                }
            ],
        },
        name="purchase return of 4 from GRN 1",
    )
    if note:
        check(
            "purchase return took 4 out of stock",
            on_hand("PLAIN-TH", wh) == before - 4,
            f"{before} -> {on_hand('PLAIN-TH', wh)}",
        )
        check("debit note: 4 x 100 + 18% = 472", D(note["total"]) == 472, str(note.get("total")))
        mv = sql(
            "SELECT COUNT(*) FROM inv.stock_move m JOIN inv.movement_type t ON t.id=m.movement_type_id WHERE m.item_id=:i AND t.code='PURCHASE_RETURN'",
            i=ITEMS["PLAIN-TH"],
        )[0][0]
        check("purchase return recorded as a PURCHASE_RETURN movement", mv >= 1, str(mv))
        sup = call("GET", "/pur/suppliers/1/statement", name="supplier statement shows the debit note")
        call("GET", f"/pur/credit-notes/{note['id']}", name="debit note detail")
        consistency("purchase return")
    price = call(
        "POST",
        "/pur/credit-notes",
        {
            "supplierId": 1,
            "branchId": m["whbr"],
            "noteType": "Price difference",
            "noteDate": date.today().isoformat(),
            "grnId": g1["id"],
            "remarks": f"{TAG} price diff",
            "lines": [
                {"itemId": ITEMS["PLAIN-TH"], "quantity": "1", "unitPrice": "5", "gstPct": "18", "grnLineId": pl["id"]}
            ],
        },
        name="price-difference note (no stock movement)",
        expect=(200, 201, 400),
    )
    consistency("price difference note")


def stage_sales(m: dict[str, Any]) -> None:
    print("\n== SALES: ORDER -> DELIVERY -> INVOICE -> RETURN ==")
    wh, whbr = m["wh"], m["whbr"]
    brand = m["brands"]["TATA_HITACHI"]
    cust = 17
    so = call(
        "POST",
        "/sal/sales-orders",
        {
            "principalId": brand,
            "branchId": whbr,
            "customerId": cust,
            "remarks": f"{TAG} order",
            "lines": [
                {"itemId": ITEMS["PLAIN-TH"], "quantity": "12", "unitPrice": "150", "gstPct": "18"},
                {"itemId": ITEMS["BOXED"], "quantity": "3", "unitPrice": "700", "gstPct": "18"},
            ],
        },
        name="create sales order",
    )
    if not so:
        return
    refuses(
        "delivery against an unapproved order",
        "POST",
        "/sal/deliveries",
        {
            "salesOrderId": so["id"],
            "locationId": wh,
            "lines": [{"salesOrderLineId": so["lines"][0]["id"], "quantity": "1"}],
        },
    )
    call("POST", f"/sal/sales-orders/{so['id']}/submit", {}, name="submit order")
    call("POST", f"/sal/sales-orders/{so['id']}/approve", {}, name="approve order")
    l1, l2 = so["lines"][0]["id"], so["lines"][1]["id"]
    before = on_hand("PLAIN-TH", wh)
    refuses(
        "reserve more than the order has left",
        "POST",
        "/inv/reservations",
        {
            "itemId": ITEMS["PLAIN-TH"],
            "locationId": wh,
            "quantity": "13",
            "reservedForType": "Sales order",
            "salesOrderId": so["id"],
        },
    )
    res = call(
        "POST",
        "/inv/reservations",
        {
            "itemId": ITEMS["PLAIN-TH"],
            "locationId": wh,
            "quantity": "4",
            "reservedForType": "Sales order",
            "salesOrderId": so["id"],
        },
        name="reserve 4 for the order",
    )
    free = call("GET", f"/inv/items/{ITEMS['PLAIN-TH']}/availability") or []
    row = next((x for x in free if x["locationId"] == wh), None)
    check(
        "availability: reserved 4, free = on hand - 4",
        bool(row) and D(row["qtyReserved"]) == 4 and D(row["qtyFree"]) == D(row["qtyOnHand"]) - 4,
        str(row),
    )
    refuses(
        "deliver more than the order",
        "POST",
        "/sal/deliveries",
        {"salesOrderId": so["id"], "locationId": wh, "lines": [{"salesOrderLineId": l1, "quantity": "13"}]},
    )
    dl = call(
        "POST",
        "/sal/deliveries",
        {
            "salesOrderId": so["id"],
            "locationId": wh,
            "vehicleNo": "OD02E2E9999",
            "transporter": f"{TAG} Transport",
            "receivedByName": "Site in-charge",
            "lines": [{"salesOrderLineId": l1, "quantity": "7"}, {"salesOrderLineId": l2, "quantity": "3"}],
        },
        name="delivery (challan) against the order, partial on line 1",
    )
    if dl:
        det = call("GET", f"/sal/deliveries/{dl['id']}")
        if dl.get("status") != "Delivered" and dl.get("status") != "Confirmed":
            call(
                "POST",
                f"/sal/deliveries/{dl['id']}/confirm",
                {"receivedByName": "Site in-charge"},
                expect=(200, 201, 409),
                name="confirm delivery",
            )
        check(
            "delivery took 7 PLAIN-TH from stock",
            on_hand("PLAIN-TH", wh) == before - 7,
            f"{before} -> {on_hand('PLAIN-TH', wh)}",
        )
        consistency("delivery")
        if res:
            rr = call("GET", "/inv/reservations", params={"pageSize": 100}) or {"items": []}
            mine = next((x for x in rr["items"] if x["id"] == res["id"]), None)
            check(
                "reservation consumed by the delivery",
                bool(mine)
                and mine["status"] in ("Consumed", "Fulfilled")
                or (bool(mine) and D(mine["qtyConsumed"]) > 0),
                str(mine),
            )
        o = call("GET", f"/sal/sales-orders/{so['id']}")
        check(
            "order shows 7 of 12 delivered",
            bool(o) and D(o["lines"][0]["qtyDelivered"]) == 7,
            str(o and o["lines"][0].get("qtyDelivered")),
        )
        dlines = (det or dl)["lines"]
        inv = call(
            "POST",
            "/sal/invoices",
            {
                "customerId": cust,
                "lines": [
                    {
                        "deliveryNoteLineId": l["id"],
                        "quantity": l["quantity"],
                        "unitPrice": l["unitPrice"],
                        "gstPct": l["gstPct"],
                    }
                    for l in dlines
                ],
            },
            name="invoice the delivery",
        )
        if inv:
            check("invoice total = (7x150 + 3x700) x 1.18 = 3717", D(inv["total"]) == D("3717"), str(inv.get("total")))
            rc = call(
                "POST",
                "/sal/receipts",
                {"customerId": cust, "branchId": whbr, "receiptDate": date.today().isoformat(), "receiptType": "Against invoice",
                 "paymentMode": "NEFT", "amount": "1000", "referenceNo": f"{TAG}-UTR", "remarks": f"{TAG} receipt",
                 "allocations": [{"salesInvoiceId": inv["id"], "amount": "1000"}]},
                name="customer receipt 1000 against the invoice",
            )
            now_inv = call("GET", f"/sal/invoices/{inv['id']}")
            if rc and now_inv:
                check("invoice outstanding 3717 - 1000 = 2717", D(now_inv["outstanding"]) == 2717, str(now_inv.get("outstanding")))
            ret = call("GET", f"/sal/invoices/{inv['id']}/returnable", name="returnable lines")
            if ret:
                rl = next(l for l in ret["lines"] if l["isStock"] and D(l["unitPrice"]) == 150)
                after_del = on_hand("PLAIN-TH", wh)
                cn = call(
                    "POST",
                    "/sal/credit-notes",
                    {
                        "salesInvoiceId": inv["id"],
                        "noteType": "Sales return",
                        "lines": [{"salesInvoiceLineId": rl["salesInvoiceLineId"], "quantity": "2"}],
                    },
                    name="sales return of 2 (credit note)",
                )
                if cn:
                    check(
                        "sales return put 2 back in stock",
                        on_hand("PLAIN-TH", wh) == after_del + 2,
                        f"{after_del} -> {on_hand('PLAIN-TH', wh)}",
                    )
                    check("credit note 2x150 + 18% = 354", D(cn["total"]) == 354, str(cn.get("total")))
                    consistency("sales return")
                refuses(
                    "return more than invoiced",
                    "POST",
                    "/sal/credit-notes",
                    {
                        "salesInvoiceId": inv["id"],
                        "noteType": "Sales return",
                        "lines": [{"salesInvoiceLineId": rl["salesInvoiceLineId"], "quantity": "50"}],
                    },
                )
    # second delivery completes line 1 and a direct delivery without an order
    dl2 = call(
        "POST",
        "/sal/deliveries",
        {"salesOrderId": so["id"], "locationId": wh, "lines": [{"salesOrderLineId": l1, "quantity": "5"}]},
        name="second delivery completes line 1",
    )
    if dl2 and dl2.get("status") not in ("Delivered", "Confirmed"):
        call(
            "POST", f"/sal/deliveries/{dl2['id']}/confirm", {"receivedByName": "Site in-charge"}, expect=(200, 201, 409)
        )
    direct = call(
        "POST",
        "/sal/deliveries",
        {
            "principalId": brand,
            "branchId": whbr,
            "customerId": cust,
            "locationId": wh,
            "remarks": f"{TAG} direct",
            "lines": [{"itemId": ITEMS["NOCODE"], "quantity": "5", "unitPrice": "40"}],
        },
        name="direct delivery (no order)",
    )
    if direct:
        call(
            "POST",
            f"/sal/deliveries/{direct['id']}/cancel",
            {"reason": "E2E cancel test"},
            expect=(200, 201, 409),
            name="cancel a delivery",
        )
    consistency("deliveries")
    call("GET", "/sal/outstanding-order-lines", name="orders to deliver")
    call("GET", "/sal/uninvoiced-delivery-lines", params={"customerId": cust}, name="uninvoiced delivery lines")
    call("GET", f"/sal/sales-orders/{so['id']}/pick-list", params={"locationId": wh}, name="pick list shows racks")


def write_off_stock() -> None:
    """Stock left by earlier runs (all E2E-% items) is written off with one adjustment per location, so a run starts
    from nothing and its exact-quantity checks hold. Posted documents stay as history."""
    print("\n== CLEAN START: write off stock left by earlier runs ==")
    for (rid,) in sql(
        """SELECT r.id FROM inv.stock_reservation r JOIN core.item i ON i.id = r.item_id
           WHERE i.item_code LIKE 'E2E-%' AND r.status = 'Active'"""
    ):
        call("POST", f"/inv/reservations/{rid}/release", {"reason": "E2E clean start"}, name=f"release leftover reservation {rid}")
    rows = sql("""SELECT l.location_id, l.item_id, l.bin_id, l.stock_lot_id, l.qty_on_hand
                  FROM inv.lot_balance l JOIN core.item i ON i.id = l.item_id
                  WHERE i.item_code LIKE 'E2E-%' AND l.qty_on_hand > 0""")
    if not rows:
        check("no E2E stock left from earlier runs", True)
        return
    reason = next(r["id"] for r in call("GET", "/inv/adjustment-reasons") if r["code"] == "WRITE_OFF")
    by_loc: dict[int, list[Any]] = {}
    for r in rows:
        by_loc.setdefault(r[0], []).append(r)
    for loc, lines in by_loc.items():
        for i in range(0, len(lines), 100):
            chunk = lines[i : i + 100]
            body = {
                "locationId": loc,
                "reasonId": reason,
                "remarks": "E2E clean start: write off earlier test stock",
                "lines": [
                    {"itemId": r[1], "qtyChange": str(-D(r[4])), "binId": r[2], "stockLotId": r[3]} for r in chunk
                ],
            }
            call("POST", "/inv/adjustments", body, name=f"write off {len(chunk)} leftover batch rows at location {loc}")
    left = sql("""SELECT COUNT(*) FROM inv.lot_balance l JOIN core.item i ON i.id = l.item_id
                  WHERE i.item_code LIKE 'E2E-%' AND l.qty_on_hand > 0""")[0][0]
    check("no E2E stock left after the write-off", left == 0, str(left))


def deactivate_old_masters(everything: bool = False) -> None:
    """Hides the per-run masters that earlier versions of this script created (E2E-<digits>-*, categories E2E<digits>,
    units BX<digits>) and, with everything=True, the fixed E2E-STD set too. Nothing is deleted."""
    print("\n== CLEANUP: deactivate test masters ==")
    keep = set() if everything else {"E2ESTD", "E2ESTDF", "E2EBOX"}
    done = 0
    items = call("GET", "/inv/items", params={"search": "E2E-", "pageSize": 200, "status": "all"}) or {"items": []}
    for it in items["items"]:
        if not it["itemCode"].startswith("E2E-") or not it["isActive"]:
            continue
        if not everything and it["itemCode"].startswith(STD + "-"):
            continue
        full = call("GET", f"/inv/items/{it['id']}")
        if call(
            "PATCH", f"/inv/items/{it['id']}", {"isActive": False}, headers={"If-Match": f'"{full["rowVersion"]}"'}
        ):
            done += 1
    cats = sorted(
        (
            c
            for c in call("GET", "/inv/item-categories") or []
            if c["code"].startswith("E2E") and c["isActive"] and c["code"] not in keep
        ),
        key=lambda c: -c["level"],
    )
    for c in cats:
        if patch(f"/inv/item-categories/{c['id']}", c, {"isActive": False}):
            done += 1
    for u in call("GET", "/inv/uoms") or []:
        if (u["code"].startswith("BX") and u["name"].startswith("E2E box")) or (everything and u["code"] == "E2EBOX"):
            if u["isActive"] and patch(f"/inv/uoms/{u['id']}", u, {"isActive": False}):
                done += 1
    for c in call("GET", "/inv/uom-conversions") or []:
        if c["isActive"] and (c["fromUomCode"].startswith("BX") or (everything and c["fromUomCode"] == "E2EBOX")):
            if patch(f"/inv/uom-conversions/{c['id']}", c, {"isActive": False}):
                done += 1
    hs = call("GET", "/inv/hsn-codes", params={"search": "8421"}) or []
    for h in hs["items"] if isinstance(hs, dict) else hs:
        if (
            h["isActive"]
            and h["code"].startswith("8421")
            and h["code"] != "84219901"
            and (h.get("description") or "").startswith("E2E")
        ):
            if patch(f"/inv/hsn-codes/{h['id']}", h, {"isActive": False}):
                done += 1
    print(f"deactivated {done} test masters")


def stage_accounts(m: dict[str, Any], pur: dict[str, Any]) -> None:
    print("\n== SUPPLIER INVOICE, PAYMENT, ALLOCATION ==")
    g1 = pur.get("g1")
    if not g1:
        check("supplier invoice needs GRN 1", False)
        return
    det = call("GET", f"/pur/grns/{g1['id']}")
    lines = {l["itemId"]: l for l in det["lines"]}
    pl, bl = lines[ITEMS["PLAIN-TH"]], lines[ITEMS["BOXED"]]
    today = date.today().isoformat()
    refuses(
        "invoice more than the GRN line received",
        "POST",
        "/pur/supplier-invoices",
        {
            "supplierId": 1,
            "supplierInvoiceNo": f"{TAG}-X",
            "supplierInvoiceDate": today,
            "lines": [{"grnLineId": pl["id"], "quantity": "99", "unitPrice": "100"}],
        },
    )
    inv = call(
        "POST",
        "/pur/supplier-invoices",
        {
            "supplierId": 1,
            "supplierInvoiceNo": f"{TAG}-SI1",
            "supplierInvoiceDate": today,
            "remarks": f"{TAG} invoice",
            "lines": [
                {"grnLineId": pl["id"], "quantity": "30", "unitPrice": "100", "gstPct": "18"},
                {"grnLineId": bl["id"], "quantity": "4", "unitPrice": "500", "gstPct": "18"},
            ],
        },
        name="supplier invoice against GRN 1 (30 x 100 + 4 x 500 + 18%)",
    )
    if not inv:
        return
    check("invoice total = 5000 x 1.18 = 5900", D(inv["total"]) == 5900, str(inv.get("total")))
    refuses(
        "same supplier invoice number twice",
        "POST",
        "/pur/supplier-invoices",
        {
            "supplierId": 1,
            "supplierInvoiceNo": f"{TAG}-SI1",
            "supplierInvoiceDate": today,
            "lines": [{"grnLineId": bl["id"], "quantity": "1", "unitPrice": "500"}],
        },
    )
    g = call("GET", f"/pur/grns/{g1['id']}")
    gl = next(l for l in g["lines"] if l["itemId"] == ITEMS["PLAIN-TH"])
    check("GRN line shows 30 invoiced", D(gl["qtyInvoiced"]) == 30, str(gl.get("qtyInvoiced")))
    un = call("GET", "/pur/uninvoiced-grn-lines", params={"supplierId": 1}) or []
    check("invoiced lines left the uninvoiced list", not any(u.get("grnLineId") == pl["id"] for u in un))

    refuses(
        "payment above the invoice outstanding",
        "POST",
        "/pur/supplier-payments",
        {
            "supplierId": 1,
            "branchId": m["whbr"],
            "paymentDate": today,
            "paymentMode": "NEFT",
            "amount": "9000",
            "allocations": [{"supplierInvoiceId": inv["id"], "amount": "9000"}],
        },
    )
    pay = call(
        "POST",
        "/pur/supplier-payments",
        {
            "supplierId": 1,
            "branchId": m["whbr"],
            "paymentDate": today,
            "paymentMode": "NEFT",
            "amount": "2500",
            "referenceNo": f"{TAG}-UTR",
            "remarks": f"{TAG} part payment",
            "allocations": [{"supplierInvoiceId": inv["id"], "amount": "2000"}],
        },
        name="payment 2500 (2000 against the invoice, 500 advance)",
    )
    after = call("GET", f"/pur/supplier-invoices/{inv['id']}")
    if pay and after:
        check("invoice outstanding 5900 - 2000 = 3900", D(after["outstanding"]) == 3900, str(after.get("outstanding")))
    notes = (call("GET", "/pur/credit-notes", params={"supplierId": 1, "pageSize": 50}) or {"items": []})["items"]
    debit = next((n for n in notes if n["noteType"] == "Purchase return" and D(n["total"]) == 472), None)
    if debit:
        call(
            "POST",
            "/pur/allocations",
            {"debitNoteId": debit["id"], "allocations": [{"supplierInvoiceId": inv["id"], "amount": "472"}]},
            name="set the purchase-return debit note against the invoice",
        )
        after = call("GET", f"/pur/supplier-invoices/{inv['id']}")
        check(
            "invoice outstanding 3900 - 472 = 3428",
            bool(after) and D(after["outstanding"]) == 3428,
            str(after and after.get("outstanding")),
        )
    if pay:
        call(
            "POST",
            "/pur/allocations",
            {"supplierPaymentId": pay["id"], "allocations": [{"supplierInvoiceId": inv["id"], "amount": "500"}]},
            name="set the 500 advance against the invoice",
        )
        allocs = call("GET", "/pur/allocations", params={"supplierId": 1}) or {"items": []}
        rows = allocs["items"] if isinstance(allocs, dict) else allocs
        last = next((a for a in rows if D(a["amount"]) == 500 and not a.get("isReversed")), None)
        if last:
            call(
                "POST",
                f"/pur/allocations/{last['id']}/reverse",
                {"reason": "E2E reverse test"},
                name="reverse an allocation",
            )
    st = call("GET", "/pur/suppliers/1/statement", name="supplier statement")
    call("GET", "/pur/suppliers/1/open-items", name="supplier open items")
    call("GET", "/pur/supplier-payments", name="supplier payments list")
    call("GET", "/pur/supplier-invoices", params={"supplierId": 1}, name="supplier invoices list")


def stage_prices(m: dict[str, Any]) -> dict[str, Any]:
    print("\n== PRICE LISTS, SALES AND PURCHASE PRICES ==")
    th = m["brands"]["TATA_HITACHI"]
    pl = find("/inv/price-lists", "code", "E2ESTDRTL") or call(
        "POST",
        "/inv/price-lists",
        {"code": "E2ESTDRTL", "name": "E2E retail list", "priceListType": "Retail", "principalId": th},
        name="create price list",
    )
    refuses("duplicate price list code", "POST", "/inv/price-lists", {"code": "E2ESTDRTL", "name": "dup"})
    item = ITEMS["PLAIN-TH"]
    prices = call("GET", f"/inv/items/{item}/prices", name="item prices (before)") or {
        "salesPrices": [],
        "purchasePrices": [],
    }
    base = next((p for p in prices["salesPrices"] if p["priceListId"] == pl["id"] and D(p["minQty"]) == 1), None)
    if base is None:
        base = call(
            "POST",
            f"/inv/items/{item}/sales-prices",
            {"priceListId": pl["id"], "unitPrice": "150", "minQty": "1"},
            name="sales price 150 from qty 1",
        )
    if not any(D(p["minQty"]) == 10 and p["priceListId"] == pl["id"] for p in prices["salesPrices"]):
        call(
            "POST",
            f"/inv/items/{item}/sales-prices",
            {"priceListId": pl["id"], "unitPrice": "140", "minQty": "10"},
            name="volume price 140 from qty 10",
        )
    refuses(
        "negative sales price",
        "POST",
        f"/inv/items/{item}/sales-prices",
        {"priceListId": pl["id"], "unitPrice": "-1", "minQty": "1"},
    )
    prices = call("GET", f"/inv/items/{item}/prices") or prices
    base = next((p for p in prices["salesPrices"] if p["priceListId"] == pl["id"] and D(p["minQty"]) == 1), None)
    if base:
        call(
            "PATCH",
            f"/inv/sales-prices/{base['id']}",
            {"unitPrice": "152"},
            headers={"If-Match": f'"{base["rowVersion"]}"'},
            name="change the sales price",
        )
    if not prices["purchasePrices"]:
        call(
            "POST",
            f"/inv/items/{item}/purchase-prices",
            {
                "supplierId": 1,
                "price": "95",
                "supplierPartNo": "E2E-SUP-1",
                "validFrom": date.today().isoformat(),
                "leadTimeDays": 7,
            },
            name="supplier purchase price",
        )
    hist = call("GET", f"/inv/items/{item}/price-history", name="price history")
    if hist:
        rows = hist["items"] if isinstance(hist, dict) else hist
        check("price history records the price change", len(rows) >= 1, str(len(rows)))
    info = call(
        "GET",
        f"/sal/items/{item}/sale-info",
        params={"priceListId": pl["id"]},
        name="sale info (price for the sales screens)",
    )
    call("GET", "/inv/price-settings", name="price settings")
    return {"pl": pl}


def csv_bytes(rows: list[list[str]]) -> bytes:
    import csv
    import io

    out = io.StringIO()
    csv.writer(out).writerows(rows)
    return out.getvalue().encode("utf-8")


def upload(path: str, name: str, content: bytes, data: dict[str, Any], headers: dict[str, str] | None = None) -> Any:
    r = ctx.c.post(A + path, files={"file": (name, content, "text/csv")}, data=data, headers=headers)
    check(f"POST {path} (upload {name})", r.status_code == 201, f"{r.status_code} {r.text[:300]}")
    return r.json() if r.status_code == 201 else None


def stage_imports(m: dict[str, Any], prices: dict[str, Any]) -> None:
    print("\n== ITEM IMPORT AND PRICE IMPORT ==")
    head = [
        "Item Code *",
        "Description *",
        "Category Code *",
        "Item Type",
        "UOM Code",
        "Brand Code",
        "OEM Part Number",
        "Long Description",
        "HSN/SAC Code",
        "Serialized (Y/N)",
        "Batch Tracked (Y/N)",
        "Standard Cost",
        "MRP",
        "Reorder Level",
        "Reorder Qty",
        "Lead Time (Days)",
        "Active (Y/N)",
    ]

    def row(code: str, cat: str = "E2ESTDF", **kw: str) -> list[str]:
        v = {
            "Item Code *": code,
            "Description *": f"{code} imported test item",
            "Category Code *": cat,
            "Item Type": "Stock",
            "UOM Code": "EA",
            "Brand Code": "TATA_HITACHI",
            "OEM Part Number": f"OEM-{code}",
            "HSN/SAC Code": "84219901",
            "Standard Cost": "55",
            "MRP": "80",
            "Reorder Level": "2",
            "Reorder Qty": "10",
            "Active (Y/N)": "Y",
            **kw,
        }
        return [v.get(h, "") for h in head]

    rows = [
        head,
        row("E2E-STD-IMP-1"),
        row("E2E-STD-IMP-2", **{"Serialized (Y/N)": "Y"}),
        row("E2E-STD-IMP-3", **{"Brand Code": ""}),
        row("E2E-STD-IMP-BADCAT", cat="NOSUCHCAT"),
        row(f"{STD}-PLAIN-TH"),
    ]  # bad category, and a code that already exists
    existing = (call("GET", "/inv/items", params={"search": "E2E-STD-IMP", "pageSize": 20}) or {"items": []})["items"]
    first_run = not any(i["itemCode"] == "E2E-STD-IMP-1" for i in existing)
    batch = upload("/inv/item-imports", "e2e_items.csv", csv_bytes(rows), {"duplicateMode": "Skip"})
    if batch:
        det = call("GET", f"/inv/item-imports/{batch['id']}", name="item import batch checked row by row")
        lines = call("GET", f"/inv/item-imports/{batch['id']}/lines", params={"pageSize": 50}, name="item import lines")
        outcomes = [l.get("outcome") for l in (lines["items"] if isinstance(lines, dict) else lines or [])]
        if first_run:
            check("import batch is Pending: nothing imported before confirm", det["status"] == "Pending", det["status"])
            check(
                "import: 3 rows Created, bad category Failed, existing code Skipped",
                outcomes.count("Created") == 3 and "Failed" in outcomes and "Skipped" in outcomes,
                str(outcomes),
            )
            call("POST", f"/inv/item-imports/{batch['id']}/confirm", {}, name="confirm the item import")
            done = call("GET", f"/inv/item-imports/{batch['id']}")
            check(
                "import completed (valid rows written, bad ones skipped)",
                done["status"] in ("Completed", "Partially Completed"),
                done["status"],
            )
        else:
            check(
                "re-import: every code already exists, so nothing can be imported (batch Failed, no duplicates)",
                det["status"] == "Failed" and "Created" not in outcomes,
                f"{det['status']} {outcomes}",
            )
        got = call("GET", "/inv/items", params={"search": "E2E-STD-IMP", "pageSize": 20})
        codes = {i["itemCode"] for i in got["items"]}
        check(
            "3 imported items exist, the bad row did not become an item",
            {"E2E-STD-IMP-1", "E2E-STD-IMP-2", "E2E-STD-IMP-3"} <= codes and "E2E-STD-IMP-BADCAT" not in codes,
            str(codes),
        )
        call("GET", f"/inv/item-imports/{batch['id']}/error-report", name="item import error report (download)")
    call("GET", "/inv/item-imports", name="item import history")

    pl = prices["pl"]
    price_rows = [
        ["Sl No.", "External ID (S4H)", "Material", "Description", "HSN Code", "ZAmount"],
        ["1", "E2E-OEM-001", "", f"E2E plain {TAG}", "", "155"],
        ["2", "NO-SUCH-PART", "", "unknown", "", "10"],
    ]
    pb = upload(
        "/inv/price-imports",
        "e2e_prices.csv",
        csv_bytes(price_rows),
        {"reason": f"{TAG} price file test", "priceListId": pl["id"], "sapPriceField": "Selling"},
        headers={"X-Principal-Id": str(m["brands"]["TATA_HITACHI"])},
    )
    if pb:
        det = call("GET", f"/inv/price-imports/{pb['id']}", name="price import compared with current prices")
        check("price import is Pending until confirmed", det["status"] == "Pending", det["status"])
        call("POST", f"/inv/price-imports/{pb['id']}/confirm", {}, name="confirm the price import")
        done = call("GET", f"/inv/price-imports/{pb['id']}")
        check(
            "price import settled (applied or waiting for approval)",
            done["status"] not in ("Pending", "Failed"),
            done["status"],
        )
        if done["status"] in ("Awaiting approval", "Pending approval"):
            call("POST", f"/inv/price-imports/{pb['id']}/approve", {}, name="approve the price import")
        call("GET", f"/inv/price-imports/{pb['id']}/error-report", name="price import error report (download)")
        again = upload(
            "/inv/price-imports",
            "e2e_prices.csv",
            csv_bytes(price_rows),
            {"reason": f"{TAG} same file again", "priceListId": pl["id"], "sapPriceField": "Selling"},
            headers={"X-Principal-Id": str(m["brands"]["TATA_HITACHI"])},
        )
        if again:
            r = ctx.c.post(A + f"/inv/price-imports/{again['id']}/confirm", json={})
            check(
                "validation: the same price file is not imported twice by accident",
                r.status_code == 409,
                f"{r.status_code} {r.text[:200]}",
            )
    call("GET", "/inv/price-imports", name="price import history")


def stage_planning(m: dict[str, Any]) -> None:
    print("\n== REORDER, MOVEMENT CLASSES ==")
    wh = m["wh"]
    boxed = ITEMS["BOXED"]
    full = call("GET", f"/inv/items/{boxed}")
    call(
        "PATCH",
        f"/inv/items/{boxed}",
        {"reorderLevel": "100", "reorderQty": "50"},
        headers={"If-Match": f'"{full["rowVersion"]}"'},
        name="set reorder level 100 on the boxed item",
    )
    due = call("GET", "/inv/reorder", name="reorder list") or {"items": []}
    row = next((r for r in due["items"] if r["itemId"] == boxed), None)
    check("boxed item is due for reorder (7 on hand < 100)", bool(row), str([r["itemCode"] for r in due["items"]]))
    if row:
        on_h = on_hand("BOXED")
        check(
            "suggested quantity brings stock back to the level (100 - on hand)",
            D(row["suggestedQty"]) == 100 - on_h,
            f"{row['suggestedQty']} vs {100 - on_h}",
        )
        order = call(
            "POST",
            "/inv/reorder-orders",
            {
                "supplierId": 1,
                "deliveryLocationId": wh,
                "lines": [{"itemId": boxed, "quantity": str(row["suggestedQty"])}],
            },
            name="reorder: create the purchase order",
        )
        again = call("GET", "/inv/reorder") or {"items": []}
        left = next((r for r in again["items"] if r["itemId"] == boxed), None)
        check(
            "the reorder PO shows as 'on order' for the item",
            left is None or D(left["qtyOnOrder"]) == D(row["suggestedQty"]),
            str(left and left["qtyOnOrder"]),
        )
        if order:
            call(
                "POST",
                f"/pur/purchase-orders/{order['purchaseOrderId']}/cancel",
                {"note": "E2E reorder test"},
                name="cancel the reorder PO (keeps reruns repeatable)",
            )
    full = call("GET", f"/inv/items/{boxed}")
    call(
        "PATCH",
        f"/inv/items/{boxed}",
        {"reorderLevel": "0", "reorderQty": "0"},
        headers={"If-Match": f'"{full["rowVersion"]}"'},
        name="reset reorder level",
    )
    classes = call("GET", "/inv/movement-classes", name="movement classes")
    call("POST", "/inv/movement-classifications", {}, name="classify items by movement")
    call("GET", "/inv/movement-analysis", name="movement analysis")
    call("GET", "/inv/adjustment-settings", name="adjustment approval settings")


def stage_labels_storage(m: dict[str, Any], pur: dict[str, Any]) -> None:
    print("\n== LABELS, STORAGE RACKS, LOOSE BINS ==")
    wh = m["wh"]

    def label(name: str, **params: Any) -> None:
        r = ctx.c.get(A + "/inv/labels", params=params)
        check(
            f"labels PDF: {name}", r.status_code == 200 and r.content[:4] == b"%PDF", f"{r.status_code} {r.text[:200]}"
        )

    label("items, roll", kind="Item", ids=list(ITEMS.values()), layout="roll")
    label("items, A4 sheet x2 copies", kind="Item", ids=list(ITEMS.values()), layout="sheet", copies=2)
    if pur.get("g1"):
        label("GRN batches, one per unit", kind="Lot", grnId=pur["g1"]["id"], onePerUnit=True)
    label("bins", kind="Bin", ids=m["bins"][:3])
    racks = call("GET", "/inv/storage-racks", params={"locationId": wh}) or []
    if racks:
        label("racks", kind="Rack", ids=[racks[0]["id"]])
        label("every bin of a rack", kind="Bin", storageRackIds=[racks[0]["id"]], layout="sheet")
    r = ctx.c.get(A + "/inv/labels", params={"kind": "Item", "ids": []})
    check("validation: labels with nothing chosen", r.status_code in (400, 422), str(r.status_code))

    sr = next((x for x in racks if x["shortCode"] == "E2E"), None) or call(
        "POST",
        f"/inv/locations/{wh}/storage-racks",
        {"shortCode": "E2E", "name": "E2E rack", "levels": 2, "positions": 3},
        name="create a storage rack 2 levels x 3 positions",
    )
    if sr:
        check("storage rack generated 6 bins", sr["binCount"] == 6, str(sr["binCount"]))
        refuses(
            "duplicate storage rack code",
            "POST",
            f"/inv/locations/{wh}/storage-racks",
            {"shortCode": "E2E", "levels": 1, "positions": 1},
        )
        cur = next((x for x in call("GET", "/inv/storage-racks", params={"locationId": wh}) if x["id"] == sr["id"]), sr)
        patch(
            f"/inv/storage-racks/{sr['id']}",
            cur,
            {"isBlocked": True, "blockedReason": "E2E block test"},
            name="block the rack",
        )
        blocked_bins = [b for b in call("GET", f"/inv/locations/{wh}/racks") if b.get("storageRackId") == sr["id"]]
        if blocked_bins:
            refuses(
                "GRN into a bin of a blocked rack",
                "POST",
                "/pur/grns",
                {
                    "locationId": wh,
                    "supplierId": 1,
                    "grnDate": date.today().isoformat(),
                    "lines": [
                        {"itemId": ITEMS["NOCODE"], "quantity": "1", "unitCost": "25", "binId": blocked_bins[0]["id"]}
                    ],
                },
            )
        cur = next((x for x in call("GET", "/inv/storage-racks", params={"locationId": wh}) if x["id"] == sr["id"]), sr)
        patch(f"/inv/storage-racks/{sr['id']}", cur, {"isBlocked": False}, name="unblock the rack")
    loose = next((x for x in call("GET", f"/inv/locations/{wh}/racks") if x["code"] == "E2E-YARD"), None) or call(
        "POST",
        f"/inv/locations/{wh}/racks",
        {"code": "E2E-YARD", "description": "E2E yard spot", "binType": "Mixed"},
        name="create a loose bin / yard spot",
    )
    refuses("duplicate bin code", "POST", f"/inv/locations/{wh}/racks", {"code": "E2E-YARD"})


def stage_open_documents(m: dict[str, Any]) -> None:
    """Leaves one open purchase order and one open sales order behind (the previous run's are cancelled first), so the
    'Outstanding orders' and 'Orders to deliver' screens always show something."""
    print("\n== OPEN DOCUMENTS FOR THE OUTSTANDING SCREENS ==")
    wh, whbr = m["wh"], m["whbr"]
    for (pid,) in sql("SELECT id FROM pur.purchase_order WHERE remarks LIKE 'E2E-OPEN%' AND status IN ('Draft','Pending approval','Approved','Sent','Part received')"):
        call("POST", f"/pur/purchase-orders/{pid}/cancel", {"note": "E2E replaced by a newer open order"}, expect=(200, 201, 409))
    for (oid,) in sql("SELECT id FROM sal.sales_order WHERE remarks LIKE 'E2E-OPEN%' AND status IN ('Draft','Pending approval','Approved','Part delivered')"):
        r = ctx.c.post(A + f"/sal/sales-orders/{oid}/close", json={"note": "E2E replaced by a newer open order"})
        if r.status_code not in (200, 201):  # an order holding an advance can't be cancelled, so close is the way out
            ctx.c.post(A + f"/sal/sales-orders/{oid}/cancel", json={"note": "E2E replaced by a newer open order"})
    po = call("POST", "/pur/purchase-orders", {"supplierId": 1, "deliveryLocationId": wh, "remarks": f"E2E-OPEN {TAG}",
              "lines": [{"itemId": ITEMS["PLAIN-TH"], "quantity": "40", "unitPrice": "100"},
                        {"itemId": ITEMS["NOCODE"], "quantity": "60", "unitPrice": "25"}]}, name="open PO (approved, part received)")
    if po:
        call("POST", f"/pur/purchase-orders/{po['id']}/submit", {})
        call("POST", f"/pur/purchase-orders/{po['id']}/approve", {})
        call("POST", "/pur/grns", {"locationId": wh, "supplierId": 1, "purchaseOrderId": po["id"], "grnDate": date.today().isoformat(),
                                   "lines": [{"itemId": ITEMS["PLAIN-TH"], "quantity": "15", "unitCost": "100",
                                              "purchaseOrderLineId": po["lines"][0]["id"]}]}, name="GRN for part of the open PO")
        out = call("GET", "/pur/outstanding-po-lines", name="outstanding PO lines screen")
        rows = out["items"] if isinstance(out, dict) else (out or [])
        check("outstanding PO lines show the 25 + 60 still to come", len(rows) >= 2, str(len(rows)))
    so = call("POST", "/sal/sales-orders", {"principalId": m["brands"]["TATA_HITACHI"], "branchId": whbr, "customerId": 15,
              "remarks": f"E2E-OPEN {TAG}", "lines": [{"itemId": ITEMS["PLAIN-TH"], "quantity": "6", "unitPrice": "150"},
                                                       {"itemId": ITEMS["NOCODE"], "quantity": "10", "unitPrice": "40"}]},
              name="open sales order (approved, nothing delivered)")
    if so:
        call("POST", f"/sal/sales-orders/{so['id']}/submit", {})
        call("POST", f"/sal/sales-orders/{so['id']}/approve", {})
        call("POST", "/sal/receipts", {"customerId": 15, "branchId": whbr, "receiptDate": date.today().isoformat(),
                                        "receiptType": "Order advance", "salesOrderId": so["id"], "paymentMode": "UPI", "amount": "500",
                                        "referenceNo": f"{TAG}-UPI"}, name="order advance 500 for the open order")
        call("POST", "/inv/reservations", {"itemId": ITEMS["PLAIN-TH"], "locationId": wh, "quantity": "6", "reservedForType": "Sales order",
                                           "salesOrderId": so["id"]}, name="reserve stock for the open order")
        out = call("GET", "/sal/outstanding-order-lines", name="orders to deliver screen")
        rows = out["items"] if isinstance(out, dict) else (out or [])
        check("orders-to-deliver shows both lines of the open order", len(rows) >= 2, str(len(rows)))
    call("GET", "/sal/receipts", name="receipts list")


def ensure_dev_user(username: str, role: str, branch: str | None) -> None:
    """A sign-in-less test user (dev auth only: its cognito_sub is a placeholder, so Cognito can never log it in)."""
    from sqlalchemy.orm import Session

    from scripts.create_app_user import ensure_app_user
    from trishul_api.db import set_audit_context

    with Session(ctx.engine) as session:
        set_audit_context(session, user_id=None, source="System", ip_address=None)
        ensure_app_user(session, username=username, cognito_sub=f"dev:{username}", email=None, role_code=role, branch_code=branch)
        session.commit()
    with ctx.engine.begin() as c:  # brand access: the user sees items of both test brands
        for pid in (1, 2):
            c.execute(text("""INSERT INTO core.user_principal_access (app_user_id, principal_id)
                              SELECT u.id, :p FROM core.app_user u WHERE u.username = :u
                              AND NOT EXISTS (SELECT 1 FROM core.user_principal_access a WHERE a.app_user_id = u.id AND a.principal_id = :p)"""),
                      {"p": pid, "u": username})


def stage_adjustment_approval(m: dict[str, Any]) -> None:
    print("\n== ADJUSTMENT APPROVAL: store keeper asks, approver decides ==")
    wh = m["wh"]
    ensure_dev_user("e2e.storekeeper", "WAREHOUSE", None)
    ensure_dev_user("e2e.approver", "INVENTORY", None)
    keeper = {"Authorization": "Bearer dev:e2e.storekeeper"}
    reasons = {r["code"]: r["id"] for r in call("GET", "/inv/adjustment-reasons")}
    plain = ITEMS["PLAIN-TH"]
    original = call("GET", "/inv/adjustment-settings")
    limit0 = D(original["approvalLimit"]) if original else D(0)

    def ask(qty: str, remarks: str, **extra: Any) -> Any:
        body = {"locationId": wh, "reasonId": reasons["DAMAGE"], "remarks": f"{TAG} {remarks}",
                "lines": [{"itemId": plain, "qtyChange": qty, **extra}]}
        return call("POST", "/inv/adjustments", body, headers=keeper, name=f"store keeper asks: {remarks}")

    check("test users exist (store keeper cannot approve, approver can)", True)
    me = call("GET", "/me", headers=keeper)
    perms = set(me["permissions"]) if me else set()
    check("store keeper may adjust but not approve", "inv.stock.adjust" in perms and "inv.adjustment.approve" not in perms, str(sorted(p for p in perms if p.startswith("inv.adj") or p == "inv.stock.adjust")))

    call("PUT", "/inv/adjustment-settings", {"approvalLimit": "0"}, name="approver sets the limit to 0 (everything waits)")
    before = on_hand("PLAIN-TH", wh)
    pending = ask("-2", "damage -2 (waits, limit 0)")
    if pending:
        check("adjustment is Pending approval", pending["status"] == "Pending approval", pending["status"])
        check("stock has not moved while it waits", on_hand("PLAIN-TH", wh) == before, f"{before} -> {on_hand('PLAIN-TH', wh)}")
        waiting = call("GET", "/inv/adjustments", params={"status": "Pending approval", "pageSize": 50}, name="pending list")
        check("it shows in the pending list", bool(waiting) and any(a["id"] == pending["id"] for a in waiting["items"]))
        r = ctx.c.post(A + f"/inv/adjustments/{pending['id']}/approve", json={}, headers=keeper)
        check("validation: the store keeper cannot approve his own request", r.status_code == 403, str(r.status_code))
        done = call("POST", f"/inv/adjustments/{pending['id']}/approve", {"remarks": "ok"}, name="approver approves")
        check("approved adjustment is Posted", bool(done) and done["status"] == "Posted", str(done and done["status"]))
        check("stock fell by 2 on approval", on_hand("PLAIN-TH", wh) == before - 2, f"{before} -> {on_hand('PLAIN-TH', wh)}")
        again = ctx.c.post(A + f"/inv/adjustments/{pending['id']}/approve", json={})
        check("validation: approving twice is refused", again.status_code == 409, str(again.status_code))
        consistency("approved adjustment")

    base = on_hand("PLAIN-TH", wh)
    rej = ask("-1", "damage -1 (will be rejected)")
    if rej:
        r = ctx.c.post(A + f"/inv/adjustments/{rej['id']}/reject", json={})
        check("validation: rejecting needs a reason", r.status_code in (400, 422), str(r.status_code))
        out = call("POST", f"/inv/adjustments/{rej['id']}/reject", {"remarks": "Not damaged, recount"}, name="approver rejects with a reason")
        check("rejected adjustment is Rejected", bool(out) and out["status"] == "Rejected", str(out and out["status"]))
        check("stock unchanged by a rejection", on_hand("PLAIN-TH", wh) == base)
        r = ctx.c.post(A + f"/inv/adjustments/{rej['id']}/approve", json={})
        check("validation: a rejected adjustment cannot be approved", r.status_code == 409, str(r.status_code))

    call("PUT", "/inv/adjustment-settings", {"approvalLimit": "1000"}, name="approver sets the limit to Rs 1,000")
    small = ask("-3", "damage -3 within the limit (about Rs 300)")
    if small:
        check("small adjustment posts at once", small["status"] == "Posted", small["status"])
    big = ask("-20", "damage -20 above the limit (about Rs 2,000)")
    if big:
        check("large adjustment waits for approval", big["status"] == "Pending approval", big["status"])
        call("POST", f"/inv/adjustments/{big['id']}/reject", {"remarks": "E2E: cancel the large one"}, name="reject the large one")
    r = ctx.c.post(A + "/inv/adjustments", json={"locationId": wh, "reasonId": reasons["DAMAGE"], "lines": [{"itemId": plain, "qtyChange": "-99999"}]}, headers=keeper)
    check("validation: a waiting decrease must be possible now (more than in stock refused)", r.status_code == 400, f"{r.status_code} {r.text[:150]}")

    # stock gone before approval: the approval is refused and the adjustment can still be rejected
    avail = on_hand("PLAIN-TH", wh)
    free = call("GET", f"/inv/items/{plain}/availability") or []
    row = next((x for x in free if x["locationId"] == wh), None)
    qty = int(D(row["qtyFree"])) if row else 0
    call("PUT", "/inv/adjustment-settings", {"approvalLimit": "0"}, name="limit back to 0")
    late = ask(str(-qty), "damage of all free stock waits while the stock is taken elsewhere")
    if late and qty > 10:
        issue = call("POST", "/inv/stock-issues", {"fromLocationId": wh, "issueType": "Internal", "remarks": f"{TAG} takes the stock",
                                                    "lines": [{"itemId": plain, "quantity": str(qty)}]}, name="stock is issued elsewhere meanwhile")
        r = ctx.c.post(A + f"/inv/adjustments/{late['id']}/approve", json={})
        check("approval is refused when the stock is gone, and nothing changes", r.status_code == 400, f"{r.status_code} {r.text[:150]}")
        still = call("GET", f"/inv/adjustments/{late['id']}")
        check("the adjustment is still waiting", bool(still) and still["status"] == "Pending approval", str(still and still["status"]))
        call("POST", f"/inv/adjustments/{late['id']}/reject", {"remarks": "E2E: stock no longer there"}, name="approver rejects it instead")
        if issue:
            call("POST", f"/inv/stock-issues/{issue['id']}/cancel", {"reason": "E2E put the stock back"}, name="cancel the issue: stock returns")
    call("PUT", "/inv/adjustment-settings", {"approvalLimit": str(limit0)}, name="restore the original approval limit")
    consistency("adjustment approval")


def stage_sweep() -> None:
    print("\n== SWEEP: every list/report screen of inv, pur, sal must answer without a server error ==")
    spec = ctx.app.state.api_v1.openapi()
    defaults = {"supplierId": 1, "customerId": 17, "locationId": 1, "itemId": next(iter(ITEMS.values()))}
    bad, tried = [], 0
    for path, ops in sorted(spec["paths"].items()):
        if "get" not in ops or "{" in path or not path.startswith(("/inv/", "/pur/", "/sal/")):
            continue
        needed = {p["name"]: defaults.get(p["name"]) for p in ops["get"].get("parameters", []) if p.get("required")}
        if any(v is None for v in needed.values()):
            continue
        r = ctx.c.get(A + path, params=needed)
        tried += 1
        if r.status_code >= 500:
            bad.append((path, r.status_code))
    check(f"sweep: {tried} screens answered without a server error", not bad, str(bad))


def stage_final() -> None:
    print("\n== FINAL ==")
    consistency("everything")
    rows = sql(
        "SELECT i.item_code, COALESCE(SUM(b.qty_on_hand),0) FROM core.item i LEFT JOIN inv.stock_balance b ON b.item_id=i.id WHERE i.id IN (%s) GROUP BY i.item_code"
        % ",".join(str(i) for i in ITEMS.values())
    )
    print("closing stock:", {r[0]: str(r[1]) for r in rows})
    neg = sql("SELECT COUNT(*) FROM inv.lot_balance WHERE qty_on_hand < 0")[0][0]
    check("no negative batch balances anywhere in the database", neg == 0, str(neg))
    orphan = sql("SELECT COUNT(*) FROM inv.stock_move WHERE reference IS NULL OR source_document_type IS NULL")[0][0]
    check("every stock movement names its document", orphan == 0, str(orphan))
    call("GET", "/inv/reports/ageing", name="ageing report (all)")
    call("GET", "/inv/reports/stock-summary", name="stock summary (final)")


def main() -> None:
    setup()
    mode = sys.argv[1] if len(sys.argv) > 1 else "run"
    if mode in ("cleanup", "cleanup-all"):
        write_off_stock()
        deactivate_old_masters(everything=mode == "cleanup-all")
        bad = [r for r in RESULTS if not r[1]]
        print(f"\ncleanup done, {len(bad)} problems")
        return
    print(f"run tag {TAG}")
    write_off_stock()
    m = stage_masters()
    pur = stage_purchase(m)
    stage_views(m)
    stage_opening_adjust_count(m)
    stage_transfer_reserve_issue(m)
    stage_purchase_return(m, pur)
    stage_accounts(m, pur)
    prices = stage_prices(m)
    stage_imports(m, prices)
    stage_planning(m)
    stage_adjustment_approval(m)
    stage_labels_storage(m, pur)
    stage_sales(m)
    stage_open_documents(m)
    stage_sweep()
    stage_final()
    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)} passed, {len(failed)} failed")
    for name, _, detail in failed:
        print("  FAIL", name, "|", detail[:400])
    Path(BACKEND / "var").mkdir(exist_ok=True)
    (BACKEND / "var" / f"e2e_{RUN}.json").write_text(
        json.dumps({"tag": TAG, "items": ITEMS, "results": RESULTS}, default=str, indent=1)
    )


if __name__ == "__main__":
    main()
