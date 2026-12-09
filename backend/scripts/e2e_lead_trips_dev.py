"""End-to-end test of salesperson trips on leads against the DEV database (TrishulDev), through the real API.

A salesperson (sales.demo1) is given a lead and a visit; they start a trip, send GPS fixes and stop it, as the mobile
app does. It then checks the lead's trip history, the "on a trip" flag of the lead list, who may see what, and that a
service call's trip history is untouched. Everything it creates is removed again afterwards (audit-log entries stay).
Refuses to run against any database but TrishulDev.

    uv run --no-sync python -m scripts.e2e_lead_trips_dev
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

from trishul_api.config import get_settings  # noqa: E402
from trishul_api.db.engine import create_db_engine  # noqa: E402
from trishul_api.main import create_app  # noqa: E402
from trishul_api.secrets import create_secret_provider  # noqa: E402

A = "/api/v1"
SALES, OTHER, MANAGER = "sales.demo1", "sales.demo2", "sales.manager.demo"
RESULTS: list[tuple[str, bool]] = []
MADE: dict[str, Any] = {"trips": [], "extra_leads": []}
app_engine: Any = None
client: TestClient


def check(name: str, ok: bool, detail: str = "") -> bool:
    RESULTS.append((name, bool(ok)))
    print(("PASS " if ok else "FAIL ") + name + (f"  -> {detail}" if detail and not ok else ""), flush=True)
    return bool(ok)


def call(user: str, method: str, path: str, body: Any = None, params: Any = None, expect: tuple[int, ...] = (200, 201)) -> Any:
    r = client.request(method, A + path, json=body, params=params, headers={"Authorization": f"Bearer dev:{user}"})
    if r.status_code not in expect:
        check(f"{user} {method} {path}", False, f"{r.status_code} {r.text[:300]}")
        return None
    return r.json() if r.content else None


def status(user: str, path: str) -> int:
    return client.get(A + path, headers={"Authorization": f"Bearer dev:{user}"}).status_code


def sql(query: str, **p: Any) -> list[Any]:
    with app_engine.connect() as c:
        return list(c.execute(text(query), p).fetchall())


def walk() -> None:
    emp, branch = sql("select u.employee_id, e.branch_id from core.app_user u join core.employee e on e.id=u.employee_id where u.username=:u", u=SALES)[0]
    source = sql("select top 1 id from pre.lead_source where is_active=1 order by id")[0][0]
    lead = call("demo.admin", "POST", "/pre/leads", {
        "leadSourceId": source, "prospectName": "ZZ E2E Trip Prospect", "phone": "9000000066", "branchId": branch,
        "assignedToEmployeeId": emp,
    })  # fmt: skip
    if not lead:
        return
    MADE["lead"] = lead["id"]
    lid = lead["id"]
    act = call(SALES, "POST", "/pre/sales-activities", {"activityType": "Visit", "leadId": lid, "notes": "E2E trip"})
    if not act:
        return
    MADE["activity"] = act["id"]
    check("trips of a lead with none yet is empty", call(SALES, "GET", f"/pre/leads/{lid}/trips") == [])

    now = datetime.now(UTC)
    trip = call(SALES, "POST", "/trk/trips", {
        "clientUuid": str(uuid.uuid4()), "module": "PRE", "referenceId": act["id"], "startLatitude": 20.2961,
        "startLongitude": 85.8245, "startedAt": (now - timedelta(minutes=12)).isoformat(),
    })  # fmt: skip
    if not trip:
        return
    MADE["trips"].append(trip["id"])
    tid = trip["id"]
    check("trip started for the salesperson's lead activity", trip["module"] == "PRE" and trip["status"] == "In progress", str(trip))  # noqa: E501

    ongoing = call(SALES, "GET", "/pre/leads", params={"search": "ZZ E2E Trip"})
    row = next((i for i in (ongoing or {}).get("items", []) if i["id"] == lid), None)
    check("lead list shows who is on a trip", row is not None and row["ongoingTripBy"] is not None, str(row))

    pts = [{"recordedAt": (now - timedelta(minutes=11 - i)).isoformat(), "latitude": 20.2961 + 0.002 * i,
            "longitude": 85.8245 + 0.001 * i, "accuracyM": 8, "batteryPct": 80 - i} for i in range(10)]  # fmt: skip
    call(SALES, "POST", f"/trk/trips/{tid}/gps-points", {"points": pts})
    live = call(SALES, "GET", f"/pre/leads/{lid}/trips") or []
    check("history shows the trip while it is on", len(live) == 1 and live[0]["status"] == "In progress" and live[0]["activityId"] == act["id"], str(live))  # noqa: E501

    call(SALES, "POST", f"/trk/trips/{tid}/stop", {"endLatitude": 20.3141, "endLongitude": 85.8335, "endedAt": now.isoformat(), "remarks": "E2E done"})  # noqa: E501
    done = call(SALES, "GET", f"/pre/leads/{lid}/trips") or []
    t = done[0] if done else {}
    check("stopped trip is in the history with distance", t.get("status") == "Completed" and (t.get("gpsDistanceKm") or 0) > 1.5 and t.get("remarks") == "E2E done", str(t))  # noqa: E501
    check("trip carries the salesperson and activity", t.get("engineerEmployeeId") == emp and t.get("activityType") == "Visit")
    after = call(SALES, "GET", "/pre/leads", params={"search": "ZZ E2E Trip"})
    row = next((i for i in (after or {}).get("items", []) if i["id"] == lid), None)
    check("on-a-trip flag is cleared after stop", row is not None and row["ongoingTripBy"] is None, str(row))
    route = call(SALES, "GET", f"/trk/trips/{tid}/route")
    check("route has the GPS points for the map", route is not None and len(route["points"]) >= 2)

    row = next((i for i in (call(SALES, "GET", "/pre/leads", params={"search": "ZZ E2E Trip"}) or {}).get("items", []) if i["id"] == lid), None)  # noqa: E501
    check("lead list summarises the trips", row is not None and row["tripCount"] == 1 and row["tripKm"] > 1.5 and row["lastTripAt"], str(row))  # noqa: E501
    detail = call(SALES, "GET", f"/pre/leads/{lid}") or {}
    check("lead detail carries the same summary", detail.get("tripCount") == 1 and detail.get("tripKm", 0) > 1.5 and detail.get("lastTripBy"), str(detail.get("tripCount")))  # noqa: E501
    check("a manager sees the trip", len(call(MANAGER, "GET", f"/pre/leads/{lid}/trips") or []) == 1)
    check("another salesperson cannot open the lead's trips", status(OTHER, f"/pre/leads/{lid}/trips") in (403, 404))
    check("unknown lead is 404", status(SALES, "/pre/leads/99999999/trips") == 404)

    # Option A: the visit and trip come first, the lead is captured afterwards and takes the visit over.
    visit = call(SALES, "POST", "/pre/sales-activities", {"activityType": "Visit", "title": "ZZ E2E visit before the lead"})
    if visit:
        trip2 = call(SALES, "POST", "/trk/trips", {
            "clientUuid": str(uuid.uuid4()), "module": "PRE", "referenceId": visit["id"], "startLatitude": 20.2961,
            "startLongitude": 85.8245, "startedAt": (now - timedelta(minutes=30)).isoformat(),
        })  # fmt: skip
        if trip2:
            MADE["trips"].append(trip2["id"])
            call(SALES, "POST", f"/trk/trips/{trip2['id']}/stop", {"endLatitude": 20.3141, "endLongitude": 85.8335, "endedAt": now.isoformat()})  # noqa: E501
            lead2 = call(SALES, "POST", "/pre/leads", {
                "leadSourceId": source, "prospectName": "ZZ E2E Visit First", "phone": "9000000088", "branchId": branch,
                "assignedToEmployeeId": emp, "sourceActivityId": visit["id"],
            })  # fmt: skip
            if lead2:
                MADE["extra_leads"].append(lead2["id"])
                got = call(SALES, "GET", f"/pre/leads/{lead2['id']}/trips") or []
                check("a lead captured from a visit shows that visit's trip", [t["id"] for t in got] == [trip2["id"]], str(got))  # noqa: E501
                check("its summary counts the trip", lead2["tripCount"] == 1, str(lead2.get("tripCount")))
                again = call(SALES, "POST", "/pre/leads", {
                    "leadSourceId": source, "prospectName": "ZZ E2E Visit Twice", "phone": "9000000089", "branchId": branch,
                    "assignedToEmployeeId": emp, "sourceActivityId": visit["id"],
                }, expect=(400,))  # fmt: skip
                check("a visit that is already on a lead cannot be taken again", again is not None and again.get("status") == 400, str(again))

    svc = sql("select top 1 service_call_id from svc.service_visit v join trk.trackable_activity a on a.source_id=v.id and a.source_table='service_visit' join trk.trip tr on tr.trackable_activity_id=a.id where tr.is_active=1")  # noqa: E501
    if svc:
        got = call("demo.admin", "GET", f"/svc/service-calls/{svc[0][0]}/trips")
        check("service call trip history still works", isinstance(got, list) and len(got) >= 1 and "visitNo" in got[0] and "activityId" not in got[0])  # noqa: E501
    else:
        print("SKIP no service trip in dev to compare")


def cleanup() -> None:
    with app_engine.begin() as c:
        for tid in MADE["trips"]:
            act = c.execute(text("select trackable_activity_id from trk.trip where id=:t"), {"t": tid}).scalar()
            for tb in ("trk.trip_gps_point", "trk.trip_distance_adjustment", "trk.trip_gps_diagnostic"):
                c.execute(text(f"delete from {tb} where trip_id=:t"), {"t": tid})
            c.execute(text("delete from trk.trip where id=:t"), {"t": tid})
            if act and not c.execute(text("select 1 from trk.trip where trackable_activity_id=:a"), {"a": act}).first():
                c.execute(text("delete from trk.trackable_activity where id=:a"), {"a": act})
        c.execute(text("delete from pre.sales_activity where title like 'ZZ E2E visit%'"))
        for extra in MADE["extra_leads"]:
            c.execute(text("delete from pre.sales_activity where lead_id=:l"), {"l": extra})
            c.execute(text("delete from core.status_history where entity_type='pre.lead' and entity_id=:l"), {"l": extra})
            for tb in ("pre.rating_assessment", "pre.rating_history", "pre.entity_rating"):
                c.execute(text(f"delete from {tb} where subject='Lead' and entity_id=:l"), {"l": extra})
            c.execute(text("delete from pre.lead where id=:l"), {"l": extra})
        lead = MADE.get("lead")
        if lead:
            c.execute(text("delete from pre.sales_activity where lead_id=:l"), {"l": lead})
            c.execute(text("delete from core.status_history where entity_type='pre.lead' and entity_id=:l"), {"l": lead})
            for tb in ("pre.rating_assessment", "pre.rating_history", "pre.entity_rating"):
                c.execute(text(f"delete from {tb} where subject='Lead' and entity_id=:l"), {"l": lead})
            c.execute(text("delete from pre.lead where id=:l"), {"l": lead})


def main() -> None:
    global app_engine, client
    settings = get_settings().model_copy(update={"auth_mode": "dev", "dev_username": "demo.admin"})
    app_engine = create_db_engine(settings, create_secret_provider(settings))
    if sql("select DB_NAME()")[0][0] != "TrishulDev":
        raise SystemExit("Refusing to run: not TrishulDev.")
    client = TestClient(create_app(settings, engine=app_engine), raise_server_exceptions=False).__enter__()
    logging.disable(logging.CRITICAL)
    before = {t: sql(f"select count(*) from {t}")[0][0] for t in ("pre.lead", "pre.sales_activity", "trk.trip", "trk.trackable_activity", "trk.trip_gps_point")}  # noqa: E501
    try:
        walk()
    finally:
        cleanup()
    after = {t: sql(f"select count(*) from {t}")[0][0] for t in before}
    check("test data removed again", before == after, f"{before} -> {after}")
    failed = [n for n, ok in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(failed)} passed, {len(failed)} failed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
