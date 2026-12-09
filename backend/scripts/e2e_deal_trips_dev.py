"""End-to-end test of salesperson trips on DEALS against the DEV database (TrishulDev), through the real API.

Creates a lead and a deal owned by sales.demo1, plans a visit on the deal, runs a trip on it as the mobile app does and
checks the deal's trip history, the deal list's "on a trip" flag, who may see what, and that the lead's own history
still includes the deal's trip. Removes everything again and restores the number series. Refuses to run on any
database but TrishulDev.

    uv run --no-sync python -m scripts.e2e_deal_trips_dev
"""

from __future__ import annotations

import logging
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "src"))
sys.path.insert(0, str(BACKEND))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

import scripts.e2e_lead_trips_dev as base  # noqa: E402
from scripts.e2e_lead_trips_dev import MANAGER, OTHER, SALES, call, check, sql, status  # noqa: E402
from trishul_api.config import get_settings  # noqa: E402
from trishul_api.db.engine import create_db_engine  # noqa: E402
from trishul_api.main import create_app  # noqa: E402
from trishul_api.secrets import create_secret_provider  # noqa: E402

MADE: dict[str, Any] = {"trips": [], "opps": [], "series": {}}


def walk() -> None:
    emp, branch = sql("select u.employee_id, e.branch_id from core.app_user u join core.employee e on e.id=u.employee_id where u.username=:u", u=SALES)[0]  # noqa: E501
    opts = call("demo.admin", "GET", "/pre/form-options")
    customer = sql("select top 1 id from core.customer where is_active=1 order by id")[0][0]
    model = opts["models"][0]
    for d in ("LEAD", "OPPORTUNITY"):
        row = sql("select next_number from core.number_series where document_type=:d and branch_id=:b", d=d, b=branch)
        MADE["series"][d] = row[0][0] if row else None
    MADE["branch"] = branch
    lead = call("demo.admin", "POST", "/pre/leads", {
        "leadSourceId": opts["sources"][0]["id"], "prospectName": "ZZ E2E Deal Trip", "phone": "9000000077",
        "branchId": branch, "principalId": model["principalId"], "interestedModelId": model["id"], "quantity": 1,
        "assignedToEmployeeId": emp,
    })  # fmt: skip
    if not lead:
        return
    MADE["lead"] = lead["id"]
    call("demo.admin", "POST", f"/pre/leads/{lead['id']}/qualify", {})
    deal = call("demo.admin", "POST", f"/pre/leads/{lead['id']}/convert", {"existingCustomerId": customer, "salespersonEmployeeId": emp})  # noqa: E501
    if not deal:
        return
    MADE["opps"].append(deal["id"])
    did = deal["id"]
    check("deal with no trips yet has an empty history", call(SALES, "GET", f"/pre/opportunities/{did}/trips") == [])

    act = call(SALES, "POST", "/pre/sales-activities", {"activityType": "Visit", "opportunityId": did, "notes": "E2E deal trip"})  # noqa: E501
    if not act:
        return
    now = datetime.now(UTC)
    trip = call(SALES, "POST", "/trk/trips", {
        "clientUuid": str(uuid.uuid4()), "module": "PRE", "referenceId": act["id"], "startLatitude": 20.2961,
        "startLongitude": 85.8245, "startedAt": (now - timedelta(minutes=10)).isoformat(),
    })  # fmt: skip
    if not trip:
        return
    MADE["trips"].append(trip["id"])
    tid = trip["id"]

    listed = call(SALES, "GET", "/pre/opportunities", params={"leadId": lead["id"]})
    row = next((i for i in (listed or {}).get("items", []) if i["id"] == did), None)
    check("deal list shows who is on a trip", row is not None and row["ongoingTripBy"] is not None, str(row))
    live = call(SALES, "GET", f"/pre/opportunities/{did}/trips") or []
    check("deal history shows the running trip", len(live) == 1 and live[0]["status"] == "In progress" and live[0]["opportunityId"] == did, str(live))  # noqa: E501
    lead_live = call(SALES, "GET", f"/pre/leads/{lead['id']}/trips") or []
    check("lead history also includes the deal's trip", [t["id"] for t in lead_live] == [tid], str(lead_live))
    lead_row = next((i for i in (call(SALES, "GET", "/pre/leads", params={"search": "ZZ E2E Deal"}) or {}).get("items", []) if i["id"] == lead["id"]), None)  # noqa: E501
    check("lead list shows the deal's trip too", lead_row is not None and lead_row["ongoingTripBy"] is not None, str(lead_row))  # noqa: E501

    pts = [{"recordedAt": (now - timedelta(minutes=9 - i)).isoformat(), "latitude": 20.2961 + 0.002 * i,
            "longitude": 85.8245 + 0.001 * i, "accuracyM": 8, "batteryPct": 80 - i} for i in range(8)]  # fmt: skip
    call(SALES, "POST", f"/trk/trips/{tid}/gps-points", {"points": pts})
    call(SALES, "POST", f"/trk/trips/{tid}/stop", {"endLatitude": 20.3141, "endLongitude": 85.8335, "endedAt": now.isoformat(), "remarks": "E2E deal done"})  # noqa: E501
    done = call(SALES, "GET", f"/pre/opportunities/{did}/trips") or []
    t = done[0] if done else {}
    check("stopped trip is in the deal history with distance", t.get("status") == "Completed" and (t.get("gpsDistanceKm") or 0) > 1.0, str(t))  # noqa: E501
    listed = call(SALES, "GET", "/pre/opportunities", params={"leadId": lead["id"]})
    row = next((i for i in (listed or {}).get("items", []) if i["id"] == did), None)
    check("deal list flag clears after stop", row is not None and row["ongoingTripBy"] is None, str(row))
    route = call(SALES, "GET", f"/trk/trips/{tid}/route")
    check("route has the GPS points for the map", route is not None and len(route["points"]) >= 2)

    check("a manager sees the deal's trip", len(call(MANAGER, "GET", f"/pre/opportunities/{did}/trips") or []) == 1)
    check("another salesperson cannot open the deal's trips", status(OTHER, f"/pre/opportunities/{did}/trips") in (403, 404))  # noqa: E501
    check("unknown deal is 404", status(SALES, "/pre/opportunities/99999999/trips") == 404)


def cleanup() -> None:
    e = base.app_engine
    with e.begin() as c:
        for tid in MADE["trips"]:
            act = c.execute(text("select trackable_activity_id from trk.trip where id=:t"), {"t": tid}).scalar()
            for tb in ("trk.trip_gps_point", "trk.trip_distance_adjustment", "trk.trip_gps_diagnostic"):
                c.execute(text(f"delete from {tb} where trip_id=:t"), {"t": tid})
            c.execute(text("delete from trk.trip where id=:t"), {"t": tid})
            if act and not c.execute(text("select 1 from trk.trip where trackable_activity_id=:a"), {"a": act}).first():
                c.execute(text("delete from trk.trackable_activity where id=:a"), {"a": act})
        for o in MADE["opps"]:
            for t in ("pre.opportunity_item", "pre.sop_progress", "pre.opportunity_stage_log", "pre.finance_application"):
                c.execute(text(f"delete from {t} where opportunity_id=:o"), {"o": o})
            for t in ("pre.rating_assessment", "pre.rating_history", "pre.entity_rating"):
                c.execute(text(f"delete from {t} where subject='Opportunity' and entity_id=:o"), {"o": o})
            c.execute(text("delete from pre.sales_activity where opportunity_id=:o"), {"o": o})
            c.execute(text("delete from core.status_history where entity_type='pre.opportunity' and entity_id=:o"), {"o": o})  # noqa: E501
            c.execute(text("delete from pre.opportunity where id=:o"), {"o": o})
        lead = MADE.get("lead")
        if lead:
            c.execute(text("delete from pre.sales_activity where lead_id=:l"), {"l": lead})
            c.execute(text("delete from core.status_history where entity_type='pre.lead' and entity_id=:l"), {"l": lead})
            for tb in ("pre.rating_assessment", "pre.rating_history", "pre.entity_rating"):
                c.execute(text(f"delete from {tb} where subject='Lead' and entity_id=:l"), {"l": lead})
            c.execute(text("delete from core.contact where phone=:p"), {"p": "9000000077"})
            c.execute(text("delete from pre.lead where id=:l"), {"l": lead})
        for d, n in MADE["series"].items():
            if n is not None:
                c.execute(text("update core.number_series set next_number=:n where document_type=:d and branch_id=:b"), {"n": n, "d": d, "b": MADE["branch"]})  # noqa: E501


def main() -> None:
    settings = get_settings().model_copy(update={"auth_mode": "dev", "dev_username": "demo.admin"})
    base.app_engine = create_db_engine(settings, create_secret_provider(settings))
    if sql("select DB_NAME()")[0][0] != "TrishulDev":
        raise SystemExit("Refusing to run: not TrishulDev.")
    base.client = TestClient(create_app(settings, engine=base.app_engine), raise_server_exceptions=False).__enter__()
    logging.disable(logging.CRITICAL)
    tables = ("pre.lead", "pre.opportunity", "pre.sales_activity", "trk.trip", "trk.trackable_activity", "trk.trip_gps_point")  # noqa: E501
    before = {t: sql(f"select count(*) from {t}")[0][0] for t in tables}
    try:
        walk()
    finally:
        cleanup()
    after = {t: sql(f"select count(*) from {t}")[0][0] for t in tables}
    check("test data removed again", before == after, f"{before} -> {after}")
    failed = [n for n, ok in base.RESULTS if not ok]
    print(f"\n{len(base.RESULTS) - len(failed)} passed, {len(failed)} failed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
