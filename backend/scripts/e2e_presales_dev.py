"""End-to-end test of the Pre-Sales workflow against the DEV database (TrishulDev), through the real HTTP API.

Runs the FastAPI app in-process with dev sign-in as demo.admin, so every route, response model, rule and number series
is the production code path. It walks one salesperson's journey:

    lead -> qualify -> deal -> second deal with two machines -> tasks -> ratings -> quotation sent -> customer
    acceptance -> dashboards and their drill-downs

Everything it creates is removed again afterwards (and the one existing quotation it uses is put back exactly as it
was); counts are printed so a leftover is visible. Audit-log entries are never deleted. Refuses to run against any database but TrishulDev.

    uv run --no-sync python -m scripts.e2e_presales_dev
"""

from __future__ import annotations

import logging
import sys
from datetime import date, datetime, timedelta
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
PHONE = "9000000077"
RESULTS: list[tuple[str, bool, str]] = []
MADE: dict[str, Any] = {"opps": [], "activities": []}


class Ctx:
    c: TestClient
    engine: Any


ctx = Ctx()


def check(name: str, condition: bool, detail: str = "") -> bool:
    RESULTS.append((name, bool(condition), detail))
    print(("PASS " if condition else "FAIL ") + name + (f"  -> {detail}" if detail and not condition else ""), flush=True)
    return bool(condition)


def call(
    method: str, path: str, body: Any = None, *, params: dict[str, Any] | None = None, version: str | None = None,
    expect: tuple[int, ...] = (200, 201), name: str | None = None,
) -> Any:  # fmt: skip
    headers = {"If-Match": f'"{version}"'} if version else None
    r = ctx.c.request(method, A + path, json=body, params=params, headers=headers)
    good = r.status_code in expect
    if name is not None or not good:
        check(name or f"{method} {path}", good, f"{r.status_code} {r.text[:300]}")
    try:
        data = r.json() if r.content else None
    except ValueError:
        data = None
    return data if good else None


def sql(query: str, **params: Any) -> list[Any]:
    with ctx.engine.connect() as c:
        return list(c.execute(text(query), params).fetchall())


def setup() -> None:
    settings = get_settings().model_copy(update={"auth_mode": "dev", "dev_username": "demo.admin"})
    engine = create_db_engine(settings, create_secret_provider(settings))
    with engine.connect() as c:
        name = c.execute(text("SELECT DB_NAME()")).scalar()
    if name != "TrishulDev":
        raise SystemExit(f"Refusing to run: database is {name}, not TrishulDev.")
    app = create_app(settings, engine=engine)
    ctx.c = TestClient(
        app, raise_server_exceptions=False, headers={"Authorization": "Bearer dev:demo.admin"}
    ).__enter__()
    ctx.engine = engine
    logging.disable(logging.CRITICAL)


def walk(quote: Any) -> None:
    qid = quote.id
    opts = call("GET", "/pre/form-options", name="form options")
    check("form options carry regions and SOP stages", opts is not None and "regions" in opts and len(opts["stages"]) > 0)
    models = [m for m in opts["models"] if m["principalId"] == quote.principal_id]
    other_brand = next((m for m in opts["models"] if m["principalId"] != quote.principal_id), None)

    # 1. a lead, qualified
    lead = call("POST", "/pre/leads", {
        "leadSourceId": opts["sources"][0]["id"], "prospectName": "ZZ E2E Prospect", "phone": PHONE,
        "branchId": quote.branch_id, "principalId": quote.principal_id, "interestedModelId": models[0]["id"], "quantity": 1,
        "assignedToEmployeeId": opts["employees"][0]["id"],
    }, name="create lead")  # fmt: skip
    if not lead:
        return
    MADE["lead"] = lead["id"]
    lead = call("POST", f"/pre/leads/{lead['id']}/qualify", {}, name="qualify lead")

    owner = opts["employees"][0]["id"]  # the dev sign-in has no employee record of its own
    # 2. first deal, then a second one for the same customer with two machines
    d1 = call("POST", f"/pre/leads/{lead['id']}/convert", {"existingCustomerId": quote.customer_id, "salespersonEmployeeId": owner}, name="first deal")
    if not d1:
        return
    MADE["opps"].append(d1["id"])
    check("first deal has the lead's machine as line 1", [i["lineNo"] for i in d1["items"]] == [1])
    d2 = call("POST", f"/pre/leads/{lead['id']}/convert", {
        "salespersonEmployeeId": owner, "items": [{"machineModelId": models[0]["id"], "quantity": 2, "expectedUnitPrice": 1000},
                  {"machineModelId": models[-1]["id"], "quantity": 1, "expectedUnitPrice": 500}],
    }, name="second deal for the same lead")  # fmt: skip
    if not d2:
        return
    MADE["opps"].append(d2["id"])
    check("second deal is the same customer and lead", d2["customerId"] == d1["customerId"] and d2["leadId"] == d1["leadId"])
    check("second deal has two machines", len(d2["items"]) == 2 and d2["quantity"] == 2)
    if other_brand:
        r = ctx.c.post(A + f"/pre/leads/{lead['id']}/convert", json={"items": [
            {"machineModelId": models[0]["id"], "quantity": 1}, {"machineModelId": other_brand["id"], "quantity": 1}]})
        check("a deal cannot mix brands", r.status_code in (400, 422), f"{r.status_code}")
    listed = call("GET", "/pre/opportunities", params={"leadId": lead["id"]}, name="list the lead's deals")
    check("both deals listed, '+1 more' shown", listed is not None and listed["total"] == 2
          and any("+1 more" in (i["machineModelName"] or "") for i in listed["items"]))  # fmt: skip
    got = call("GET", f"/pre/opportunities/{d2['id']}", name="open the deal")
    upd = call("PUT", f"/pre/opportunities/{d2['id']}", {
        "contactId": got["contactId"], "items": [{"machineModelId": models[0]["id"], "quantity": 3, "expectedUnitPrice": 1000}],
        "probabilityPct": 60,
    }, version=got["rowVersion"], name="replace the machine lines")  # fmt: skip
    check("value worked out from the line prices", upd is not None and float(upd["estimatedValue"]) == 3000.0)
    av = call("GET", f"/pre/opportunities/{d1['id']}/availability", name="stock and price")
    check("availability has a line per machine", av is not None and len(av["lines"]) == 1)

    # 3. a task, with its history
    task_types = call("GET", "/pre/task-types")
    tt = task_types[0]
    act = call("POST", "/pre/sales-activities", {
        "activityType": "Task", "taskTypeId": tt["id"], "opportunityId": d1["id"], "priority": "High", "employeeId": owner,
        "plannedAt": (datetime.now() + timedelta(days=1)).isoformat(),
    }, name="plan a task")  # fmt: skip
    if act:
        MADE["activities"].append(act["id"])
        check("task shows its category and status", act["status"] in ("Pending", "In Progress") and act["categoryName"])
        moved = call("PUT", f"/pre/sales-activities/{act['id']}", {
            "activityType": "Task", "taskTypeId": tt["id"], "priority": "Low", "notes": "rescheduled by e2e",
            "plannedAt": (datetime.now() + timedelta(days=3)).isoformat(),
        }, version=act["rowVersion"], name="reschedule the task")  # fmt: skip
        check("rescheduled task keeps its new priority and note", moved is not None and moved["priority"] == "Low" and moved["notes"] == "rescheduled by e2e")  # fmt: skip
        act = moved or act
        act = call("POST", f"/pre/sales-activities/{act['id']}/start", {}, version=act["rowVersion"], name="start the task") or act
        done = call("POST", f"/pre/sales-activities/{act['id']}/complete", {"notes": "e2e"}, version=act["rowVersion"], name="complete the task")
        check("completed task has a history of 3 steps", done is not None and len(call("GET", f"/pre/sales-activities/{act['id']}/history") or []) >= 3)  # fmt: skip

    # 4. ratings
    crit = call("GET", f"/pre/ratings/leads/{lead['id']}", name="lead rating")
    if crit and crit["criteria"]:
        c0 = crit["criteria"][0]
        assessed = call("PUT", f"/pre/ratings/leads/{lead['id']}/assessment", {"answers": [{"criterionId": c0["criterionId"], "score": 5}]}, name="assess the lead")
        check("assessment used", assessed is not None and assessed["criteria"][0]["usedFrom"] == "Manual")
        ov = call("POST", f"/pre/ratings/leads/{lead['id']}/override", {"stars": 2, "reason": "e2e check"}, name="manager override")
        check("override wins", ov is not None and ov["stars"] == 2 and ov["source"] == "Manual")
        back = call("DELETE", f"/pre/ratings/leads/{lead['id']}/override", name="clear the override")
        check("calculated rating returns", back is not None and back["source"] != "Manual")
    leads = call("GET", "/pre/leads", params={"search": "ZZ E2E"}, name="lead list carries stars")
    check("lead row has a stars field", leads is not None and leads["items"] and "stars" in leads["items"][0])

    # 5. quotation: link, send, outstanding, accept
    call("PUT", f"/pre/opportunities/{d1['id']}/quotations/{qid}", name="link the quotation")
    sent = call("POST", f"/sal/quotations/{qid}/send", {"sentVia": "Email", "sentTo": "buyer@example.com"}, name="mark quotation sent")
    check("quotation is Sent with who and when", sent is not None and sent["state"] == "Sent" and sent["sentAt"] and sent["sentBy"])
    out = call("GET", "/pre/quotations/outstanding", name="quotations waiting for the customer")
    check("it is waiting", out is not None and any(o["id"] == qid for o in out))
    bad = ctx.c.post(A + f"/sal/quotations/{qid}/accept", json={"acceptedOn": (date.today() + timedelta(days=2)).isoformat()})
    check("acceptance in the future is refused", bad.status_code in (400, 422), str(bad.status_code))
    acc = call("POST", f"/sal/quotations/{qid}/accept", {
        "acceptanceMode": "Purchase order", "acceptedByName": "E2E Buyer", "customerReference": "PO-E2E"}, name="record acceptance")  # fmt: skip
    check("acceptance is on record", acc is not None and acc["acceptanceMode"] == "Purchase order" and acc["customerReference"] == "PO-E2E")
    dq = call("GET", f"/pre/opportunities/{d1['id']}/quotations", name="deal's quotations")
    check("the deal shows how it was sent and accepted", dq is not None and dq[0]["sentVia"] == "Email" and dq[0]["acceptedOn"] is not None)
    out2 = call("GET", "/pre/quotations/outstanding")
    check("accepted quotation is no longer waiting", out2 is not None and all(o["id"] != qid for o in out2))

    # 6. dashboards and drill-downs
    call("GET", "/pre/reports/overview", name="landing tiles")
    call("GET", "/pre/follow-ups", name="follow-ups due")
    dash = call("GET", "/pre/performance/dashboard", name="performance dashboard")
    check("team row has a completion percentage field", dash is not None and "taskCompletionPct" in dash["team"])
    for kind in ("tasks", "leads", "opportunities", "quotations", "orders"):
        call("GET", "/pre/performance/drill", params={"kind": kind}, name=f"drill {kind}")
    d = call("GET", "/pre/performance/drill", params={"kind": "tasks", "status": "Completed"}, name="drill completed tasks")
    check("only completed tasks", d is not None and all(r["status"] == "Completed" for r in d["rows"]))
    call("GET", "/pre/performance/rating-analysis", name="rating analysis")
    call("GET", "/pre/pipeline-board" if False else "/pre/opportunities/board", name="pipeline board")


def cleanup(quote: Any) -> None:
    with ctx.engine.begin() as c:
        c.execute(text(
            "update sal.quotation set status=:s, opportunity_id=null, sent_at=null, sent_by_user_id=null, sent_via=null, "
            "sent_to=null, accepted_on=null, accepted_by_name=null, acceptance_mode=null, customer_reference=null, "
            "responded_at=:ra, responded_by_user_id=:rb, response_note=:rn, updated_at=:ua, updated_by_user_id=:ub where id=:i"),
            {"s": quote.orig[0], "ra": quote.orig[2], "rb": quote.orig[3], "rn": quote.orig[4], "ua": quote.orig[5], "ub": quote.orig[6], "i": quote.id})  # fmt: skip
        lead = MADE.get("lead")
        for o in MADE["opps"]:
            for t in ("pre.opportunity_item", "pre.sop_progress", "pre.opportunity_stage_log", "pre.finance_application"):
                c.execute(text(f"delete from {t} where opportunity_id=:o"), {"o": o})
            c.execute(text("delete from pre.rating_assessment where subject='Opportunity' and entity_id=:o"), {"o": o})
            c.execute(text("delete from pre.rating_history where subject='Opportunity' and entity_id=:o"), {"o": o})
            c.execute(text("delete from pre.entity_rating where subject='Opportunity' and entity_id=:o"), {"o": o})
            c.execute(text("delete from pre.sales_activity where opportunity_id=:o"), {"o": o})
            c.execute(text("delete from core.status_history where entity_type='pre.opportunity' and entity_id=:o"), {"o": o})
            c.execute(text("delete from pre.opportunity where id=:o"), {"o": o})
        if lead:
            c.execute(text("delete from pre.sales_activity where lead_id=:l"), {"l": lead})
            c.execute(text("delete from core.status_history where entity_type='pre.lead' and entity_id=:l"), {"l": lead})
            for t in ("pre.rating_assessment", "pre.rating_history", "pre.entity_rating"):
                c.execute(text(f"delete from {t} where subject='Lead' and entity_id=:l"), {"l": lead})
            c.execute(text("delete from core.contact where phone=:p and customer_id=:cu"), {"p": PHONE, "cu": quote.customer_id})
            c.execute(text("delete from pre.lead where id=:l"), {"l": lead})
        for d, n in quote.series.items():
            c.execute(text("update core.number_series set next_number=:n where document_type=:d and branch_id=:b"), {"n": n, "d": d, "b": quote.branch_id})  # fmt: skip


class Quote:
    pass


def main() -> None:
    setup()
    q = Quote()
    row = sql("select id, customer_id, principal_id, branch_id from sal.quotation where status='Submitted' and opportunity_id is null order by id desc")
    if not row:
        raise SystemExit("Needs one submitted, unlinked quotation to use for the send/accept step.")
    q.id, q.customer_id, q.principal_id, q.branch_id = row[0]
    q.orig = sql("select status, opportunity_id, responded_at, responded_by_user_id, response_note, updated_at, updated_by_user_id from sal.quotation where id=:i", i=q.id)[0]  # fmt: skip
    q.series = {d: sql("select next_number from core.number_series where document_type=:d and branch_id=:b", d=d, b=q.branch_id)[0][0] for d in ("LEAD", "OPPORTUNITY")}  # fmt: skip
    before = {t: sql(f"select count(*) from {t}")[0][0] for t in ("pre.lead", "pre.opportunity", "pre.opportunity_item", "pre.sales_activity", "pre.entity_rating", "core.contact")}  # fmt: skip
    try:
        walk(q)
    finally:
        cleanup(q)
        after = {t: sql(f"select count(*) from {t}")[0][0] for t in before}
        check("everything created was removed", before == after, f"before {before} after {after}")
        back = sql("select status, opportunity_id, sent_via, acceptance_mode from sal.quotation where id=:i", i=q.id)[0]
        check("the quotation is back as it was", tuple(back) == (q.orig[0], None, None, None), str(tuple(back)))
    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)} passed, {len(failed)} failed")
    for name, _, detail in failed:
        print(f"  FAIL {name}: {detail}")
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    main()
