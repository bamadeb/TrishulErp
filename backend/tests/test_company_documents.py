"""Company documents (client point 12.1): document types, the register, renewals and their history, confidential
documents, branch-limited users, files through the common document module, and branch premises."""

import datetime as dt
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from trishul_api.auth import get_current_user, get_db
from trishul_api.config import Settings
from trishul_api.db import set_audit_context
from trishul_api.main import create_app
from trishul_api.modules.core.company_documents.service import document_status, renewal_due
from trishul_api.modules.core.documents import storage

from .conftest import make_user
from .sqlite_db import insert_row, sqlite_engine

TABLES = [
    "core.company",
    "core.state",
    "core.region",
    "core.branch",
    "core.principal",
    "core.employee",
    "core.app_user",
    "core.attachment",
    "core.audit_log",
    "hr.asset",
    "core.document_type",
    "core.company_document",
]
URL = "/api/v1/core"
DOCS = f"{URL}/company-documents"
TYPES = f"{URL}/document-types"
FILES = f"{URL}/documents"
PDF = b"%PDF-1.4\n%test\n"
STALE = {"If-Match": '"AAAAAAAAAAA="'}

TRISHUL, KASHI = 1, 2
EAST = 1
BBSR, ANGUL, KASHI_BRANCH = 10, 20, 30
TATA = 5
EMPLOYEE = 7
RENTAL, PAN, DEALER, BANK, OLD_TYPE = 1, 2, 3, 4, 5
TODAY = dt.date.today()

VIEW = "core.company_document.view"
MANAGE = "core.company_document.manage"
CONFIDENTIAL = "core.company_document.confidential"
ALL = frozenset({VIEW, MANAGE, CONFIDENTIAL})


def days(n: int) -> str:
    return (TODAY + dt.timedelta(days=n)).isoformat()


@pytest.fixture
def db() -> Engine:
    engine = sqlite_engine(TABLES)
    insert_row(engine, "core.company", id=TRISHUL, code="TRISHUL", legal_name="Trishul Techno", trade_name="Trishul")
    insert_row(engine, "core.company", id=KASHI, code="KASHI", legal_name="Kashi Sales", trade_name="Kashi")
    insert_row(engine, "core.state", id=1, name="Odisha")
    insert_row(engine, "core.region", id=EAST, code="EAST", name="Coastal")
    for branch_id, company, code, name in (
        (BBSR, TRISHUL, "BBSR", "Bhubaneswar"),
        (ANGUL, TRISHUL, "ANGUL", "Angul"),
        (KASHI_BRANCH, KASHI, "KSH", "Kashi Cuttack"),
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
        )
    insert_row(engine, "core.principal", id=TATA, code="TATA_HITACHI", name="Tata Hitachi")
    insert_row(
        engine, "core.employee", id=EMPLOYEE, employee_code="E007", first_name="Asha", last_name="Rout", branch_id=BBSR
    )
    insert_row(engine, "core.app_user", id=1, username="admin@trishul.co")
    for type_id, code, name, group, applies, expiry, reminder, confidential, active in (
        (RENTAL, "RENTAL_AGREEMENT", "Rental agreement", "Property", "Branch", True, 60, False, True),
        (PAN, "COMPANY_PAN", "Company PAN", "Statutory", "Company", False, 30, False, True),
        (DEALER, "DEALERSHIP_AGREEMENT", "Dealership agreement", "Dealership", "Principal", True, 90, True, True),
        (BANK, "BANK_SANCTION", "Bank sanction letter", "Bank", "Company", True, 60, True, True),
        (OLD_TYPE, "OLD", "Old licence", "Licence", "Branch", True, 30, False, False),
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
            is_active=active,
        )
    return engine


@pytest.fixture(autouse=True)
def storage_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(storage, "_ROOT", tmp_path / "attachments")
    return tmp_path


def make_client(
    settings: Settings,
    db: Engine,
    permissions: frozenset[str],
    branch_ids: frozenset[int] | None = None,
    principal_ids: frozenset[int] | None = None,
) -> TestClient:
    app = create_app(settings, engine=db)
    api = app.state.api_v1
    actor = make_user(id=1, permissions=permissions, branch_ids=branch_ids, principal_ids=principal_ids)
    api.dependency_overrides[get_current_user] = lambda: actor

    def session() -> Iterator[Session]:
        with Session(db, expire_on_commit=False) as s:
            set_audit_context(s, user_id=1, source="Web", ip_address="127.0.0.1")
            yield s

    api.dependency_overrides[get_db] = session
    return TestClient(app, raise_server_exceptions=False)


AsUser = Callable[..., TestClient]


@pytest.fixture
def as_user(settings: Settings, db: Engine) -> Iterator[AsUser]:
    """Opens a client for another user. All of them close at the end of the test: closing one shuts the app down,
    which disposes the shared in-memory database."""
    with ExitStack() as stack:

        def open_client(permissions: frozenset[str], **scope: Any) -> TestClient:
            return stack.enter_context(make_client(settings, db, permissions, **scope))

        yield open_client


@pytest.fixture
def admin(as_user: AsUser) -> TestClient:
    return as_user(ALL)


def match(item: dict[str, Any]) -> dict[str, str]:
    return {"If-Match": f'"{item["rowVersion"]}"'}


def add(client: TestClient, **changes: Any) -> dict[str, Any]:
    body = {
        "documentTypeId": RENTAL,
        "branchId": BBSR,
        "title": "Bhubaneswar branch rent agreement",
        "documentNumber": "RA-2026-01",
        "issuer": "S. Mohanty (landlord)",
        "validFrom": days(-200),
        "expiryDate": days(165),
        "responsibleEmployeeId": EMPLOYEE,
    } | changes
    response = client.post(DOCS, json=body)
    assert response.status_code == 201, response.text
    created: dict[str, Any] = response.json()
    return created


def listed(client: TestClient, **query: Any) -> list[dict[str, Any]]:
    response = client.get(DOCS, params=query)
    assert response.status_code == 200, response.text
    items: list[dict[str, Any]] = response.json()["items"]
    return items


# ---------------------------------------------------------------- status rules


def test_status_rules() -> None:
    today = dt.date(2026, 12, 24)
    d = dt.date
    assert renewal_due(d(2027, 3, 1), None, 60) == d(2026, 12, 31)
    assert renewal_due(d(2027, 3, 1), d(2027, 1, 15), 60) == d(2027, 1, 15)
    assert renewal_due(None, None, 60) is None
    assert document_status(None, d(2027, 6, 1), d(2027, 4, 1), False, today) == "Active"
    assert document_status(None, d(2027, 2, 1), d(2026, 12, 24), False, today) == "Due for renewal"  # due today
    assert document_status(None, d(2026, 12, 23), d(2026, 11, 1), False, today) == "Expired"
    assert document_status(d(2027, 1, 1), d(2028, 1, 1), d(2027, 11, 1), False, today) == "Upcoming"
    assert document_status(None, None, None, False, today) == "Active"  # never expires
    assert document_status(None, d(2026, 1, 1), None, True, today) == "Superseded"  # renewed beats expired


# ---------------------------------------------------------------- the register


def test_add_branch_document_takes_the_branch_company(admin: TestClient) -> None:
    doc = add(admin)
    assert doc["companyId"] == TRISHUL
    assert doc["ownerLabel"] == "Bhubaneswar"
    assert doc["branchName"] == "Bhubaneswar"
    assert doc["status"] == "Active"
    assert doc["daysLeft"] == 165
    assert doc["renewalDueDate"] == days(105)  # 165 days less the type's 60 reminder days
    assert doc["enteredRenewalDueDate"] is None
    assert doc["responsibleName"] == "Asha Rout (E007)"
    assert doc["history"] == [
        {
            "id": doc["id"],
            "title": doc["title"],
            "documentNumber": "RA-2026-01",
            "validFrom": days(-200),
            "expiryDate": days(165),
            "status": "Active",
            "fileCount": 0,
        }
    ]
    assert doc["canEdit"] is True


def test_statuses_filters_and_sort(admin: TestClient) -> None:
    due = add(admin, title="Angul rent", branchId=ANGUL, expiryDate=days(40))
    expired = add(admin, title="Old rent", expiryDate=days(-5), validFrom=days(-400))
    active = add(admin, title="BBSR rent")
    pan = add(admin, documentTypeId=PAN, branchId=None, companyId=TRISHUL, title="PAN card", expiryDate=None)
    assert pan["status"] == "Active" and pan["daysLeft"] is None and pan["ownerLabel"] == "Trishul Techno"

    rows = listed(admin)
    assert [r["id"] for r in rows] == [expired["id"], due["id"], active["id"], pan["id"]]  # by expiry, none last
    assert [r["status"] for r in rows] == ["Expired", "Due for renewal", "Active", "Active"]
    assert [r["id"] for r in listed(admin, sort="-expiryDate")] == [active["id"], due["id"], expired["id"], pan["id"]]
    assert [r["id"] for r in listed(admin, status="Due for renewal")] == [due["id"]]
    assert [r["id"] for r in listed(admin, branchId=ANGUL)] == [due["id"]]
    assert [r["id"] for r in listed(admin, documentGroup="Statutory")] == [pan["id"]]
    assert [r["id"] for r in listed(admin, expiresWithinDays=60)] == [due["id"]]
    assert [r["id"] for r in listed(admin, search="angul")] == [due["id"]]  # title
    assert {r["id"] for r in listed(admin, search="mohanty")} == {
        due["id"],
        expired["id"],
        active["id"],
        pan["id"],
    }  # issuer
    assert admin.get(DOCS, params={"sort": "nonsense"}).status_code == 400


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"branchId": None}, "branchId"),  # a branch document needs its branch
        ({"regionId": EAST}, "regionId"),  # a branch document doesn't take a region as well
        ({"expiryDate": None}, "expiryDate"),  # rental agreements expire
        ({"validFrom": days(400)}, "validFrom"),  # after the expiry date
        ({"companyId": KASHI}, "companyId"),  # the branch belongs to Trishul
        ({"documentTypeId": OLD_TYPE}, "documentTypeId"),  # type no longer in use
        ({"responsibleEmployeeId": 999}, "responsibleEmployeeId"),
        ({"documentTypeId": PAN, "branchId": None, "companyId": TRISHUL}, "expiryDate"),  # a PAN doesn't expire
        ({"documentTypeId": PAN, "branchId": None}, "companyId"),  # a company document names its company
        ({"documentTypeId": DEALER, "branchId": None, "companyId": TRISHUL}, "principalId"),
    ],
)
def test_add_refuses(admin: TestClient, changes: dict[str, Any], field: str) -> None:
    body = {
        "documentTypeId": RENTAL,
        "branchId": BBSR,
        "title": "Rent",
        "expiryDate": days(100),
        "responsibleEmployeeId": EMPLOYEE,
    } | changes
    response = admin.post(DOCS, json=body)
    assert response.status_code == 400, response.text
    assert field in response.json()["errors"], response.json()


def test_dealership_agreement_for_a_brand_and_outlet(admin: TestClient) -> None:
    doc = add(
        admin,
        documentTypeId=DEALER,
        principalId=TATA,
        branchId=BBSR,
        title="Tata Hitachi dealership",
        expiryDate=days(700),
    )
    assert doc["ownerLabel"] == "Tata Hitachi · Bhubaneswar"
    assert doc["isConfidential"] is True  # the type is confidential
    assert doc["principalName"] == "Tata Hitachi"


def test_correct_a_document(admin: TestClient) -> None:
    doc = add(admin)
    body = {
        "title": "BBSR rent agreement (corrected)",
        "documentNumber": "RA-2026-01A",
        "expiryDate": days(170),
        "renewalDueDate": days(120),
        "isConfidential": False,
    }
    assert admin.put(f"{DOCS}/{doc['id']}", json=body, headers=STALE).status_code == 409
    response = admin.put(f"{DOCS}/{doc['id']}", json=body, headers=match(doc))
    assert response.status_code == 200, response.text
    fixed = response.json()
    assert fixed["title"] == "BBSR rent agreement (corrected)"
    assert fixed["renewalDueDate"] == days(120) and fixed["enteredRenewalDueDate"] == days(120)
    assert fixed["responsibleEmployeeId"] is None  # a correction sends every field


# ---------------------------------------------------------------- renewals


def test_renewal_supersedes_and_keeps_history(admin: TestClient) -> None:
    old = add(admin, expiryDate=days(20))
    response = admin.post(
        f"{DOCS}/{old['id']}/renew",
        json={"documentNumber": "RA-2027-01", "validFrom": days(21), "expiryDate": days(386)},
    )
    assert response.status_code == 200, response.text
    new = response.json()
    assert new["supersedesDocumentId"] == old["id"]
    assert new["title"] == old["title"]  # kept when not given
    assert new["responsibleEmployeeId"] == EMPLOYEE  # kept when not given
    assert new["status"] == "Upcoming"  # starts after today
    assert [(v["id"], v["status"]) for v in new["history"]] == [(new["id"], "Upcoming"), (old["id"], "Superseded")]

    again = admin.get(f"{DOCS}/{old['id']}").json()
    assert again["status"] == "Superseded"
    assert again["supersededByDocumentId"] == new["id"]
    assert [v["id"] for v in again["history"]] == [new["id"], old["id"]]

    assert [r["id"] for r in listed(admin)] == [new["id"]]  # renewed documents are hidden by default
    assert {r["id"] for r in listed(admin, includeSuperseded=True)} == {old["id"], new["id"]}
    assert [r["id"] for r in listed(admin, status="Superseded")] == [old["id"]]

    # Renewed once only, and the renewal must run past the old expiry.
    assert admin.post(f"{DOCS}/{old['id']}/renew", json={"expiryDate": days(800)}).status_code == 400
    assert admin.post(f"{DOCS}/{new['id']}/renew", json={"expiryDate": days(300)}).status_code == 400
    # The old version can't be removed while its renewal stands; removing the renewal brings it back.
    assert admin.post(f"{DOCS}/{old['id']}/remove").status_code == 400
    removed = admin.post(f"{DOCS}/{new['id']}/remove")
    assert removed.status_code == 200, removed.text
    assert removed.json() == {"restoredDocumentId": old["id"]}
    assert admin.get(f"{DOCS}/{new['id']}").status_code == 404
    assert admin.get(f"{DOCS}/{old['id']}").json()["status"] == "Due for renewal"


# ---------------------------------------------------------------- who sees what


def test_viewer_reads_but_cannot_change(as_user: AsUser, admin: TestClient) -> None:
    doc = add(admin)
    viewer = as_user(frozenset({VIEW}))
    assert [r["id"] for r in listed(viewer)] == [doc["id"]]
    detail = viewer.get(f"{DOCS}/{doc['id']}").json()
    assert detail["canEdit"] is False
    assert viewer.post(DOCS, json={"documentTypeId": RENTAL, "branchId": BBSR, "title": "x"}).status_code == 403
    assert viewer.post(f"{DOCS}/{doc['id']}/remove").status_code == 403
    assert viewer.post(TYPES, json={}).status_code == 403
    nobody = as_user(frozenset())
    assert nobody.get(DOCS).status_code == 403


def test_confidential_documents_need_their_permission(as_user: AsUser, admin: TestClient) -> None:
    secret = add(
        admin, documentTypeId=BANK, branchId=None, companyId=TRISHUL, title="SBI sanction", expiryDate=days(300)
    )
    plain = add(admin)
    assert secret["isConfidential"] is True
    manager = as_user(frozenset({VIEW, MANAGE}))
    assert [r["id"] for r in listed(manager)] == [plain["id"]]
    assert manager.get(f"{DOCS}/{secret['id']}").status_code == 404
    response = manager.post(
        DOCS, json={"documentTypeId": BANK, "companyId": TRISHUL, "title": "HDFC sanction", "expiryDate": days(100)}
    )
    assert response.status_code == 403  # the type makes it confidential
    assert (
        manager.put(
            f"{DOCS}/{plain['id']}",
            json={"title": "x", "expiryDate": days(100), "isConfidential": True},
            headers=match(plain),
        ).status_code
        == 403
    )
    assert [t["documentCount"] for t in manager.get(TYPES).json() if t["id"] == BANK] == [0]
    assert [t["documentCount"] for t in admin.get(TYPES).json() if t["id"] == BANK] == [1]


def test_branch_limited_user_sees_only_their_branches(as_user: AsUser, admin: TestClient) -> None:
    mine = add(admin)
    other = add(admin, branchId=ANGUL, title="Angul rent")
    company = add(admin, documentTypeId=PAN, branchId=None, companyId=TRISHUL, title="PAN", expiryDate=None)
    local = as_user(frozenset({VIEW, MANAGE}), branch_ids=frozenset({BBSR}))
    assert [r["id"] for r in listed(local)] == [mine["id"]]
    assert local.get(f"{DOCS}/{other['id']}").status_code == 404
    assert local.get(f"{DOCS}/{company['id']}").status_code == 404  # company-wide papers: all-branch users only
    assert (
        local.post(
            DOCS, json={"documentTypeId": RENTAL, "branchId": ANGUL, "title": "x", "expiryDate": days(10)}
        ).status_code
        == 403
    )
    assert local.post(DOCS, json={"documentTypeId": PAN, "companyId": TRISHUL, "title": "x"}).status_code == 403
    options = local.get(f"{DOCS}/form-options").json()
    assert [b["id"] for b in options["branches"]] == [BBSR]
    assert [c["id"] for c in options["companies"]] == [TRISHUL]
    assert options["canManage"] is True and options["canSeeConfidential"] is False


# ---------------------------------------------------------------- files


def test_files_follow_the_document(as_user: AsUser, admin: TestClient) -> None:
    doc = add(admin)
    secret = add(
        admin, documentTypeId=BANK, branchId=None, companyId=TRISHUL, title="SBI sanction", expiryDate=days(300)
    )
    for target in (doc, secret):
        response = admin.post(
            FILES,
            data={"entityType": "core.company_document", "entityId": str(target["id"]), "category": "Document"},
            files={"file": ("scan.pdf", PDF, "application/octet-stream")},
        )
        assert response.status_code == 201, response.text
    assert listed(admin)[0]["fileCount"] == 1
    assert admin.get(f"{DOCS}/{doc['id']}").json()["history"][0]["fileCount"] == 1

    viewer = as_user(frozenset({VIEW}))
    files = viewer.get(FILES, params={"entityType": "core.company_document", "entityId": doc["id"]})
    assert files.status_code == 200 and len(files.json()) == 1
    assert files.json()[0]["canDelete"] is False
    assert (
        viewer.get(FILES, params={"entityType": "core.company_document", "entityId": secret["id"]}).status_code == 404
    )

    # A documents administrator without the confidential permission sees neither the file nor its name.
    librarian = as_user(frozenset({"core.document.view", "core.document.manage"}))
    library = librarian.get(f"{FILES}/library", params={"entityType": "core.company_document"})
    assert library.status_code == 200, library.text
    assert [i["entityId"] for i in library.json()["items"]] == [doc["id"]]
    assert (
        librarian.get(FILES, params={"entityType": "core.company_document", "entityId": secret["id"]}).status_code
        == 404
    )


# ---------------------------------------------------------------- document types


def test_document_types(admin: TestClient) -> None:
    body = {
        "code": "fire_noc",
        "name": "Fire NOC",
        "documentGroup": "Licence",
        "appliesTo": "Branch",
        "hasExpiry": True,
        "defaultValidityMonths": 12,
        "reminderDays": 45,
    }
    response = admin.post(TYPES, json=body)
    assert response.status_code == 201, response.text
    created = response.json()
    assert created["code"] == "FIRE_NOC" and created["documentCount"] == 0
    assert admin.post(TYPES, json=body).status_code == 409
    assert (
        admin.post(TYPES, json=body | {"code": "X", "hasExpiry": False}).status_code == 400
    )  # validity without expiry

    names = [t["name"] for t in admin.get(TYPES).json()]
    assert "Old licence" not in names and "Fire NOC" in names
    assert "Old licence" in [t["name"] for t in admin.get(TYPES, params={"includeInactive": True}).json()]

    add(admin)  # a rental agreement now uses RENTAL
    rental = next(t for t in admin.get(TYPES).json() if t["id"] == RENTAL)
    change = {
        "code": rental["code"],
        "name": "Rent agreement",
        "documentGroup": "Property",
        "appliesTo": "Company",
        "reminderDays": 30,
    }
    assert admin.put(f"{TYPES}/{RENTAL}", json=change, headers=match(rental)).status_code == 400
    response = admin.put(f"{TYPES}/{RENTAL}", json=change | {"appliesTo": "Branch"}, headers=match(rental))
    assert response.status_code == 200, response.text
    assert response.json()["name"] == "Rent agreement" and response.json()["documentCount"] == 1


# ---------------------------------------------------------------- branch premises


def test_branch_premises(as_user: AsUser) -> None:
    client = as_user(frozenset({"core.warehouse.view", "core.warehouse.manage"}))
    branch = next(b for b in client.get(f"{URL}/warehouses").json()["branches"] if b["id"] == BBSR)
    assert branch["premises"] == {"tenure": None, "ownerName": None, "leaseStart": None, "leaseEnd": None}
    body = {"tenure": "Rented", "ownerName": "S. Mohanty", "leaseStart": days(-200), "leaseEnd": days(165)}
    assert client.put(f"{URL}/branches/{BBSR}/premises", json=body, headers=STALE).status_code == 409
    response = client.put(f"{URL}/branches/{BBSR}/premises", json=body, headers=match(branch))
    assert response.status_code == 200, response.text
    assert response.json() == body

    branch = next(b for b in client.get(f"{URL}/warehouses").json()["branches"] if b["id"] == BBSR)
    assert branch["premises"]["tenure"] == "Rented"
    bad = {"tenure": "Owned", "ownerName": "Someone"}
    assert client.put(f"{URL}/branches/{BBSR}/premises", json=bad, headers=match(branch)).status_code == 400
    backwards = body | {"leaseStart": days(10), "leaseEnd": days(1)}
    assert client.put(f"{URL}/branches/{BBSR}/premises", json=backwards, headers=match(branch)).status_code == 400
    assert client.put(f"{URL}/branches/999/premises", json=body, headers=STALE).status_code == 404

    reader = as_user(frozenset({"core.company_document.view"}))
    options = reader.get(f"{DOCS}/form-options").json()
    assert next(b for b in options["branches"] if b["id"] == BBSR)["premisesTenure"] == "Rented"
