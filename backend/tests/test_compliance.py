"""Document compliance (client point 12.2): rules, the missing documents they reveal, exemptions, the dashboard,
and the document alerts with their "Responsible person" recipient."""

import datetime as dt
from collections.abc import Iterator
from contextlib import ExitStack
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from trishul_api.config import Settings
from trishul_api.modules.alerts.conditions import Scope
from trishul_api.modules.alerts.recipients import RecipientResolver, RecipientSpec
from trishul_api.modules.core.compliance.alerts import document_expiry, document_missing

from .sqlite_db import insert_row, sqlite_engine
from .test_company_documents import (
    ANGUL,
    BANK,
    BBSR,
    DEALER,
    EAST,
    EMPLOYEE,
    KASHI,
    KASHI_BRANCH,
    PAN,
    RENTAL,
    TATA,
    TRISHUL,
    URL,
    days,
    make_client,
    match,
)
from .test_company_documents import TABLES as DOCUMENT_TABLES

TABLES = [
    *DOCUMENT_TABLES,
    "core.branch_principal",
    "core.document_requirement",
    "core.document_exemption",
]
RULES = f"{URL}/document-requirements"
GAPS = f"{URL}/compliance/gaps"
SUMMARY = f"{URL}/compliance/summary"
EXEMPTIONS = f"{URL}/compliance/exemptions"
DOCS = f"{URL}/company-documents"
VEHICLE_RC = 6

DOC_ALL = {"core.company_document.view", "core.company_document.manage", "core.company_document.confidential"}
CONFIGURE = frozenset({"core.compliance.view", "core.compliance.configure", *DOC_ALL})
MANAGER = frozenset({"core.compliance.view", "core.company_document.view", "core.company_document.manage"})
VIEWER = frozenset({"core.compliance.view"})


@pytest.fixture
def db() -> Engine:
    engine = sqlite_engine(TABLES)
    insert_row(engine, "core.company", id=TRISHUL, code="TRISHUL", legal_name="Trishul Techno", trade_name="Trishul")
    insert_row(engine, "core.company", id=KASHI, code="KASHI", legal_name="Kashi Sales", trade_name="Kashi")
    insert_row(engine, "core.company", id=3, code="OEM", legal_name="OEM company (no branches)", trade_name="OEM")
    insert_row(engine, "core.state", id=1, name="Odisha")
    insert_row(engine, "core.region", id=EAST, code="EAST", name="Coastal")
    for branch_id, company, code, name, tenure in (
        (BBSR, TRISHUL, "BBSR", "Bhubaneswar", "Rented"),
        (ANGUL, TRISHUL, "ANGUL", "Angul", "Owned"),
        (KASHI_BRANCH, KASHI, "KSH", "Kashi Cuttack", None),
    ):
        insert_row(
            engine,
            "core.branch",
            id=branch_id,
            company_id=company,
            state_id=1,
            code=code,
            name=name,
            branch_type="Branch",
            region_id=EAST,
            premises_tenure=tenure,
        )
    insert_row(engine, "core.principal", id=TATA, code="TATA_HITACHI", name="Tata Hitachi")
    for row_id, branch_id in ((1, BBSR), (2, ANGUL)):
        insert_row(engine, "core.branch_principal", id=row_id, branch_id=branch_id, principal_id=TATA)
    insert_row(
        engine, "core.employee", id=EMPLOYEE, employee_code="E007", first_name="Asha", last_name="Rout", branch_id=BBSR
    )
    insert_row(engine, "core.app_user", id=1, username="admin@trishul.co")
    insert_row(engine, "core.app_user", id=2, username="asha@trishul.co", employee_id=EMPLOYEE)
    for type_id, code, name, group, applies, expiry, reminder, confidential in (
        (RENTAL, "RENTAL_AGREEMENT", "Rental agreement", "Property", "Branch", True, 60, False),
        (PAN, "COMPANY_PAN", "Company PAN", "Statutory", "Company", False, 30, False),
        (DEALER, "DEALERSHIP_AGREEMENT", "Dealership agreement", "Dealership", "Principal", True, 90, True),
        (BANK, "BANK_SANCTION", "Bank sanction letter", "Bank", "Company", True, 60, True),
        (VEHICLE_RC, "VEHICLE_RC", "Vehicle RC", "Vehicle", "Asset", True, 60, False),
    ):
        insert_row(
            engine,
            "core.document_type",
            id=type_id,
            code=code,
            name=name,
            document_group=group,
            applies_to=applies,
            has_expiry=expiry,
            reminder_days=reminder,
            is_confidential=confidential,
            is_active=True,
        )
    return engine


@pytest.fixture
def clients(settings: Settings, db: Engine) -> Iterator[Any]:
    with ExitStack() as stack:

        def open_client(permissions: frozenset[str], **scope: Any) -> TestClient:
            return stack.enter_context(make_client(settings, db, permissions, **scope))

        yield open_client


@pytest.fixture
def admin(clients: Any) -> TestClient:
    client: TestClient = clients(CONFIGURE)
    return client


def add_rule(client: TestClient, **changes: Any) -> dict[str, Any]:
    body = {"documentTypeId": RENTAL, "premisesTenure": "Rented", "responsibleEmployeeId": EMPLOYEE} | changes
    response = client.post(RULES, json=body)
    assert response.status_code == 201, response.text
    rule: dict[str, Any] = response.json()
    return rule


def add_doc(client: TestClient, **changes: Any) -> dict[str, Any]:
    body = {"documentTypeId": RENTAL, "branchId": BBSR, "title": "BBSR rent", "expiryDate": days(200)} | changes
    response = client.post(DOCS, json=body)
    assert response.status_code == 201, response.text
    doc: dict[str, Any] = response.json()
    return doc


def gaps(client: TestClient, **query: Any) -> list[dict[str, Any]]:
    response = client.get(GAPS, params=query)
    assert response.status_code == 200, response.text
    items: list[dict[str, Any]] = response.json()["items"]
    return items


# ---------------------------------------------------------------- rules and gaps


def test_rented_branch_needs_a_rental_agreement(admin: TestClient) -> None:
    rule = add_rule(admin)
    assert rule["scopeText"] == "Rented branches and warehouses"
    assert (rule["targetCount"], rule["gapCount"], rule["coveredCount"]) == (1, 1, 0)  # only BBSR is rented

    [gap] = gaps(admin)
    assert (gap["targetLabel"], gap["state"], gap["targetKey"]) == ("Bhubaneswar", "Missing", f"B:{BBSR}")
    assert gap["responsibleName"] == "Asha Rout (E007)"
    assert gap["canUpload"] is True

    # Only an expired agreement: still a gap, now Expired, pointing at that document.
    old = add_doc(admin, validFrom=days(-400), expiryDate=days(-10))
    [gap] = gaps(admin)
    assert (gap["state"], gap["documentId"]) == ("Expired", old["id"])

    # A renewal that starts later: Not yet valid until it does.
    admin.post(f"{DOCS}/{old['id']}/renew", json={"validFrom": days(5), "expiryDate": days(370)})
    [gap] = gaps(admin)
    assert gap["state"] == "Not yet valid"

    # A current agreement covers the branch.
    add_doc(admin, title="Interim rent agreement", validFrom=days(-5), expiryDate=days(20))
    assert gaps(admin) == []
    [rule] = admin.get(RULES).json()
    assert (rule["coveredCount"], rule["gapCount"]) == (1, 0)


def test_gap_filters_search_and_mine(clients: Any, admin: TestClient) -> None:
    rental = add_rule(admin)
    add_rule(admin, documentTypeId=PAN, premisesTenure=None, responsibleEmployeeId=None)
    # Companies with branches need a PAN; the OEM company without branches does not.
    assert {g["targetLabel"] for g in gaps(admin, documentTypeId=PAN)} == {"Trishul Techno", "Kashi Sales"}
    assert [g["targetLabel"] for g in gaps(admin, documentRequirementId=rental["id"])] == ["Bhubaneswar"]
    assert [g["targetLabel"] for g in gaps(admin, mine=True)] == ["Bhubaneswar"]
    assert [g["targetLabel"] for g in gaps(admin, search="kashi")] == ["Kashi Sales"]
    assert [g["targetLabel"] for g in gaps(admin, branchId=BBSR)] == ["Bhubaneswar"]
    assert len(gaps(admin, state="Expired")) == 0

    # A branch-limited user sees their branch's gaps only, not company-wide ones.
    local = clients(MANAGER, branch_ids=frozenset({ANGUL, BBSR}))
    assert [g["targetLabel"] for g in gaps(local)] == ["Bhubaneswar"]
    viewer = clients(VIEWER)
    assert all(g["canUpload"] is False for g in gaps(viewer))
    assert clients(frozenset({"core.company_document.view"})).get(GAPS).status_code == 403


def test_brand_documents_per_outlet(admin: TestClient) -> None:
    rule = add_rule(admin, documentTypeId=DEALER, premisesTenure=None, principalId=TATA, perOutlet=True)
    assert rule["scopeText"].startswith("Tata Hitachi, each outlet")
    assert {g["targetLabel"] for g in gaps(admin)} == {"Tata Hitachi · Bhubaneswar", "Tata Hitachi · Angul"}
    add_doc(admin, documentTypeId=DEALER, principalId=TATA, branchId=ANGUL, title="Angul dealership")
    assert [g["targetKey"] for g in gaps(admin)] == [f"P:{TATA}:B:{BBSR}"]
    # A brand-wide rule (not per outlet) is met by any dealership document of the brand.
    add_rule(admin, documentTypeId=DEALER, premisesTenure=None, principalId=TATA, perOutlet=False)
    assert [g["targetKey"] for g in gaps(admin, documentRequirementId=rule["id"] + 1)] == []


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"documentTypeId": VEHICLE_RC, "premisesTenure": None}, "documentTypeId"),  # asset rules: phase 3
        ({"documentTypeId": PAN}, "premisesTenure"),  # a company document has no premises
        ({"principalId": TATA}, "principalId"),  # brand filter on a branch document
        ({"documentTypeId": PAN, "premisesTenure": None, "regionId": EAST}, "regionId"),
        ({"responsibleEmployeeId": 999}, "responsibleEmployeeId"),
    ],
)
def test_rule_refuses(admin: TestClient, changes: dict[str, Any], field: str) -> None:
    response = admin.post(RULES, json={"documentTypeId": RENTAL, "premisesTenure": "Rented"} | changes)
    assert response.status_code == 400, response.text
    assert field in response.json()["errors"]


def test_rule_needs_configure_permission(clients: Any, admin: TestClient) -> None:
    rule = add_rule(admin)
    manager = clients(MANAGER)
    assert manager.post(RULES, json={"documentTypeId": RENTAL}).status_code == 403
    assert manager.get(RULES).status_code == 200
    body = {"documentTypeId": RENTAL, "premisesTenure": "Leased", "isActive": False}
    response = admin.put(f"{RULES}/{rule['id']}", json=body, headers=match(rule))
    assert response.status_code == 200, response.text
    assert response.json()["isActive"] is False and response.json()["targetCount"] == 0
    assert gaps(admin) == []


# ---------------------------------------------------------------- exemptions


def test_exemption_request_approve_and_withdraw(clients: Any, admin: TestClient) -> None:
    rule = add_rule(admin)
    manager = clients(MANAGER)
    request = {
        "documentRequirementId": rule["id"],
        "targetKey": f"B:{BBSR}",
        "reason": "Rent-free premises of a group firm",
    }
    response = manager.post(EXEMPTIONS, json=request)
    assert response.status_code == 201, response.text
    exemption = response.json()
    assert (exemption["status"], exemption["targetLabel"], exemption["canDecide"]) == ("Pending", "Bhubaneswar", False)
    assert manager.post(EXEMPTIONS, json=request).status_code == 409  # one live request per rule and target
    assert gaps(admin)[0]["exemptionId"] == exemption["id"]  # still a gap while pending

    assert manager.post(f"{EXEMPTIONS}/{exemption['id']}/approve", json={}).status_code == 403
    assert admin.post(f"{EXEMPTIONS}/{exemption['id']}/reject", json={}).status_code == 400  # say why
    approved = admin.post(f"{EXEMPTIONS}/{exemption['id']}/approve", json={"note": "Agreed"})
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "Approved" and approved.json()["decisionNote"] == "Agreed"
    assert gaps(admin) == []
    assert admin.get(RULES).json()[0]["exemptCount"] == 1
    assert admin.get(SUMMARY).json()["counts"]["exempt"] == 1

    assert manager.post(f"{EXEMPTIONS}/{exemption['id']}/withdraw").status_code == 403  # approved: admins only
    ended = admin.post(f"{EXEMPTIONS}/{exemption['id']}/withdraw")
    assert ended.status_code == 200 and ended.json()["status"] == "Withdrawn"
    assert [g["state"] for g in gaps(admin)] == ["Missing"]
    listed = admin.get(EXEMPTIONS, params={"status": "Withdrawn"}).json()["items"]
    assert [e["id"] for e in listed] == [exemption["id"]]


def test_exemption_refuses(clients: Any, admin: TestClient) -> None:
    rule = add_rule(admin)
    base = {"documentRequirementId": rule["id"], "reason": "Does not apply here"}
    assert admin.post(EXEMPTIONS, json=base | {"targetKey": f"B:{ANGUL}"}).status_code == 400  # Angul is owned
    assert admin.post(EXEMPTIONS, json=base | {"targetKey": f"B:{BBSR}", "validUntil": days(-1)}).status_code == 400
    assert clients(VIEWER).post(EXEMPTIONS, json=base | {"targetKey": f"B:{BBSR}"}).status_code == 403
    pending = admin.post(EXEMPTIONS, json=base | {"targetKey": f"B:{BBSR}"}).json()
    rejected = admin.post(f"{EXEMPTIONS}/{pending['id']}/reject", json={"note": "Get the agreement signed"})
    assert rejected.json()["status"] == "Rejected"
    assert admin.post(f"{EXEMPTIONS}/{pending['id']}/approve", json={}).status_code == 400  # already decided
    # A rejected request frees the slot for a new one.
    assert admin.post(EXEMPTIONS, json=base | {"targetKey": f"B:{BBSR}"}).status_code == 201


# ---------------------------------------------------------------- dashboard


def test_summary_counts_branches_and_my_tasks(admin: TestClient) -> None:
    add_rule(admin)
    add_doc(admin, documentTypeId=PAN, branchId=None, companyId=TRISHUL, title="PAN", expiryDate=None)
    add_doc(
        admin,
        branchId=ANGUL,
        title="Angul old rent",
        validFrom=days(-400),
        expiryDate=days(-3),
        responsibleEmployeeId=EMPLOYEE,
    )
    add_doc(admin, branchId=ANGUL, title="Angul store rent", expiryDate=days(20), responsibleEmployeeId=EMPLOYEE)
    summary = admin.get(SUMMARY).json()
    counts = summary["counts"]
    assert (counts["available"], counts["dueForRenewal"], counts["expired"], counts["missing"]) == (2, 1, 1, 1)
    assert summary["branchesWithoutPremises"] == 1  # Kashi Cuttack
    angul = next(b for b in summary["branches"] if b["branchId"] == ANGUL)
    assert (angul["available"], angul["dueForRenewal"], angul["expired"], angul["gaps"]) == (1, 1, 1, 0)
    bbsr = next(b for b in summary["branches"] if b["branchId"] == BBSR)
    assert (bbsr["gaps"], bbsr["premisesTenure"]) == (1, "Rented")
    assert summary["branches"][0]["branchId"] == ANGUL  # worst first: 1 expired + 0 gaps ties BBSR; then due
    assert [t["kind"] for t in summary["myTasks"]] == ["Replace", "Add", "Renew"]
    property_row = next(g for g in summary["groups"] if g["documentGroup"] == "Property")
    assert (property_row["available"], property_row["gaps"]) == (1, 1)


# ---------------------------------------------------------------- alerts


def test_document_alert_conditions_and_responsible_person(db: Engine, admin: TestClient) -> None:
    add_rule(admin)
    due = add_doc(admin, branchId=ANGUL, title="Angul rent", expiryDate=days(20), responsibleEmployeeId=EMPLOYEE)
    gone = add_doc(admin, branchId=ANGUL, title="Angul yard", validFrom=days(-400), expiryDate=days(-1))
    add_doc(admin, documentTypeId=BANK, branchId=None, companyId=TRISHUL, title="SBI sanction", expiryDate=days(5))
    now = dt.datetime.combine(dt.date.today(), dt.time(9))
    with Session(db) as session:
        expiring = document_expiry(session, Scope(company_id=TRISHUL), {"includeExpired": True}, now)
        by_id = {c.entity_id: c for c in expiring}
        assert by_id[due["id"]].dedupe_key.endswith(f":due:{days(20)}")
        assert by_id[due["id"]].responsible_employee_id == EMPLOYEE
        assert by_id[gone["id"]].title == "Document expired: Angul yard"
        secret = next(c for c in expiring if c.entity_id not in (due["id"], gone["id"]))
        assert "SBI" not in secret.title + secret.message  # confidential documents are not named
        assert {
            c.entity_id for c in document_expiry(session, Scope(company_id=TRISHUL), {"includeExpired": False}, now)
        } == {
            due["id"],
            secret.entity_id,
        }
        assert document_expiry(session, Scope(company_id=KASHI), {}, now) == []

        [missing] = document_missing(session, Scope(company_id=TRISHUL), {"states": ["Missing"]}, now)
        assert (missing.entity_type, missing.branch_id, missing.responsible_employee_id) == (
            "core.document_requirement",
            BBSR,
            EMPLOYEE,
        )
        assert missing.title == "Rental agreement missing: Bhubaneswar"
        assert document_missing(session, Scope(company_id=TRISHUL, branch_id=ANGUL), {}, now) == []

        users = RecipientResolver(session).resolve([RecipientSpec("Responsible person")], missing)
        assert users == {2}  # the login of employee E007
