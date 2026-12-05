"""Sample set-up data so the Pre-Sales module can be tried in TrishulDev. Dev database only; safe to run again.

Everything it makes is labelled SAMPLE (or SMPL / sales.demo*) so it can be told apart from real data and replaced:

  * four sample salespeople (employees SMPL01-SMPL04) with dev sign-in users sales.demo1..3 (role SALESPERSON) and
    sales.manager.demo (role SALES_MANAGER), all at Bhadrak and with access to the Tata Hitachi brand
  * three sample regions (Coastal, West, South), each served from an existing warehouse (Bhubaneswar, Jharsuguda,
    Bhubaneswar), and every branch assigned to one of them: an ASSUMPTION about Odisha geography, to be corrected by
    someone who knows the branches
  * well-known competitors, financers and one campaign, so the pick-lists are not empty
  * sample machines in the item master (category MC), each linked to its machine model, so a deal's stock and price
    panel and the quotation prefill have something to find. They hold no stock and no price: add those in Inventory
  * a monthly sales target for each sample salesperson

    uv run --no-sync python -m scripts.seed_presales_sample
"""

from __future__ import annotations

import logging
import sys
from datetime import date
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "src"))
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "scripts"))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from trishul_api.config import get_settings  # noqa: E402
from trishul_api.db import set_audit_context  # noqa: E402
from trishul_api.db.engine import create_db_engine  # noqa: E402
from trishul_api.main import create_app  # noqa: E402
from trishul_api.secrets import create_secret_provider  # noqa: E402

A = "/api/v1"

# username, employee code, first name, last name, mobile, role, designation
PEOPLE = (
    ("sales.demo1", "SMPL01", "Demo", "Sales One", "9000010001", "SALESPERSON", 11),
    ("sales.demo2", "SMPL02", "Demo", "Sales Two", "9000010002", "SALESPERSON", 11),
    ("sales.demo3", "SMPL03", "Demo", "Sales Three", "9000010003", "SALESPERSON", 11),
    ("sales.manager.demo", "SMPL04", "Demo", "Sales Manager", "9000010004", "SALES_MANAGER", 10),
)
REGIONS = {
    "COASTAL": ("Coastal and north-east", "BBSR", ("BHADRAK", "HO", "BALASORE", "BARIPADA", "JAJPUR", "KEONJHAR", "PARADEEP", "BBSR", "NAYAGARH", "WORKSHOP")),
    "WEST": ("Western and central", "JHARSUGUDA", ("ANGUL", "ANGULMCL", "SAMBALPUR", "JHARSUGUDA", "ROURKELA", "BOLANGIR", "BARBIL", "KOIRA")),
    "SOUTH": ("Southern", "BBSR", ("BERHAMPUR", "GUNUPUR", "RAYAGADA", "JEYPORE", "MALKANGIRI", "DAMANJODI", "BHPT")),
}  # fmt: skip
COMPETITORS = ("JCB", "Caterpillar", "Komatsu", "Volvo CE", "Hyundai Construction Equipment", "SANY")
FINANCERS = (
    ("SBI", "State Bank of India", "Bank"),
    ("HDFC", "HDFC Bank", "Bank"),
    ("ICICI", "ICICI Bank", "Bank"),
    ("CHOLA", "Cholamandalam Investment and Finance", "NBFC"),
    ("SHRIRAM", "Shriram Finance", "NBFC"),
)  # fmt: skip
MACHINES = ("EX-70 PRIME", "EX-200 PRIME", "EX-210 PRIME", "ZX-80", "ZX-140")

done: list[str] = []


def say(message: str) -> None:
    done.append(message)
    print(message, flush=True)


def main() -> None:
    settings = get_settings().model_copy(update={"auth_mode": "dev", "dev_username": "demo.admin"})
    engine = create_db_engine(settings, create_secret_provider(settings))
    with engine.connect() as c:
        name = c.execute(text("SELECT DB_NAME()")).scalar()
    if name != "TrishulDev":
        raise SystemExit(f"Refusing to run: database is {name}, not TrishulDev.")
    logging.disable(logging.CRITICAL)
    app = create_app(settings, engine=engine)
    client = TestClient(app, raise_server_exceptions=False, headers={"Authorization": "Bearer dev:demo.admin"})
    client.__enter__()

    def call(method: str, path: str, body: Any = None, ok: tuple[int, ...] = (200, 201)) -> Any:
        r = client.request(method, A + path, json=body)
        if r.status_code not in ok:
            raise SystemExit(f"{method} {path} -> {r.status_code} {r.text[:300]}")
        return r.json() if r.content else None

    def sql(query: str, **params: Any) -> list[Any]:
        with engine.connect() as c:
            return list(c.execute(text(query), params).fetchall())

    branch = sql("select id, company_id from core.branch where code='BHADRAK'")[0]
    sales_dept = sql("select id from hr.department where name='SALES'")[0][0]
    brand = sql("select id from core.principal where code='TATA_HITACHI'")[0][0]

    # 1. sample salespeople
    from create_app_user import ensure_app_user  # noqa: E402

    employee_ids: dict[str, int] = {}
    for username, code, first, last, mobile, role, designation in PEOPLE:
        found = sql("select id from core.employee where employee_code=:c", c=code)
        if found:
            employee_ids[username] = found[0][0]
        else:
            created = call("POST", "/core/employees", {
                "employeeCode": code, "firstName": first, "lastName": last, "mobile": mobile,
                "companyId": branch[1], "branchId": branch[0], "departmentId": sales_dept, "designationId": designation,
                "employeeType": "Permanent", "gender": "Male", "dateOfBirth": "1990-01-01",
                "personalEmail": f"{code.lower()}@example.com", "currentAddress": "SAMPLE address, Bhadrak",
                "permanentAddress": "SAMPLE address, Bhadrak", "emergencyContactName": "SAMPLE contact",
                "emergencyContactPhone": "9000019999",
            })  # fmt: skip
            employee_ids[username] = created["id"]
            say(f"employee {code} {first} {last}")
        with Session(engine) as session:
            set_audit_context(session, user_id=None, source="System", ip_address=None)
            ensure_app_user(
                session, username=username, cognito_sub=f"dev:{username}", email=None, role_code=role, branch_code="BHADRAK"
            )
            session.execute(
                text("update core.app_user set employee_id=:e where username=:u and employee_id is null"),
                {"e": employee_ids[username], "u": username},
            )
            # Without a brand a user can't make a lead or a deal: give them Tata Hitachi (as the real users have).
            session.execute(
                text(
                    "insert into core.user_principal_access (app_user_id, principal_id) "
                    "select u.id, :p from core.app_user u where u.username=:u and not exists "
                    "(select 1 from core.user_principal_access a where a.app_user_id=u.id and a.principal_id=:p)"
                ),
                {"p": brand, "u": username},
            )
            session.commit()

    # 2. regions
    with Session(engine) as session:
        set_audit_context(session, user_id=None, source="System", ip_address=None)
        for code, (label, warehouse, branch_codes) in REGIONS.items():
            row = session.execute(text("select id from core.region where code=:c"), {"c": code}).first()
            if row is None:
                session.execute(
                    text("insert into core.region (code, name, warehouse_id) select :c, :n, id from core.branch where code=:w"),
                    {"c": code, "n": f"SAMPLE: {label}", "w": warehouse},
                )
                row = session.execute(text("select id from core.region where code=:c"), {"c": code}).first()
                say(f"region {code}")
            for b in branch_codes:
                session.execute(
                    text("update core.branch set region_id=:r where code=:b and region_id is null"), {"r": row[0], "b": b}
                )
        session.commit()

    # 3. competitors, financers, a campaign
    have = {c["name"] for c in call("GET", "/pre/competitors", ok=(200,))}
    for name in COMPETITORS:
        if name not in have:
            call("POST", "/pre/competitors", {"name": name, "notes": "SAMPLE"})
            say(f"competitor {name}")
    have = {f["code"] for f in call("GET", "/pre/financers", ok=(200,))}
    for code, name, kind in FINANCERS:
        if code not in have:
            call("POST", "/pre/financers", {"code": code, "name": name, "financerType": kind})
            say(f"financer {name}")
    if "SAMPLE: Dealer demo day" not in {c["name"] for c in call("GET", "/pre/campaigns", ok=(200,))}:
        call("POST", "/pre/campaigns", {"name": "SAMPLE: Dealer demo day", "campaignType": "Demo", "notes": "SAMPLE"})
        say("campaign SAMPLE: Dealer demo day")

    # 4. sample machines in the item master, each linked to its model
    cats = call("GET", "/inv/item-categories", ok=(200,))
    cat = next((c for c in cats if c["code"] == "MC"), None)
    if cat is None:
        uom = next(u for u in call("GET", "/inv/uoms", ok=(200,)) if u["code"] == "EA")
        cat = call("POST", "/inv/item-categories", {"code": "MC", "name": "Machines", "itemNature": "Machine", "defaultUomId": uom["id"]})
        say("item category MC Machines")
    options = call("GET", "/inv/items/form-options", ok=(200,))
    models = {m["name"]: m for m in options["machineModels"]}
    for model_name in MACHINES:
        model = models.get(model_name)
        if model is None:
            continue
        code = "MC-" + model_name.replace(" ", "").replace("+", "P")
        if sql("select 1 from core.item where item_code=:c", c=code):
            continue
        call("POST", "/inv/items", {
            "itemCode": code, "description": f"SAMPLE machine {model_name}", "categoryId": cat["id"],
            "principalId": model["principalId"], "machineModelId": model["id"], "isSerialized": True,
        })  # fmt: skip
        say(f"machine item {code}")

    # 5. this month's targets for the sample salespeople
    month = date.today().replace(day=1).isoformat()
    existing = {t["employeeId"] for t in call("GET", "/pre/sales-targets", params=None, ok=(200,))} if False else set()
    for username, *_ in PEOPLE[:3]:
        eid = employee_ids[username]
        r = client.get(A + "/pre/sales-targets", params={"month": month, "employeeId": eid})
        if r.status_code == 200 and r.json():
            continue
        call("PUT", "/pre/sales-targets", {"employeeId": eid, "principalId": brand, "periodMonth": month, "targetUnits": 2, "targetValue": "5000000"})
        say(f"target for {username}")

    print(f"\n{len(done)} things added." if done else "\nNothing to add: the sample data is already there.")
    for username, *_ in PEOPLE:
        print(f"  dev sign-in: {username}")


if __name__ == "__main__":
    main()
