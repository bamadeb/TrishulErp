"""User management through the API: route → service → repository → SQL (SQLite) → audit log, with a
fake identity provider that records what would happen in Cognito."""

from collections.abc import Iterator
from typing import Any

import httpx2 as httpx
import pytest
from botocore.exceptions import ClientError
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.dialects import mssql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from trishul_api.auth import get_current_user, get_db
from trishul_api.auth.identity import (
    AccountExists,
    CognitoIdentityProvider,
    CreatedAccount,
    Delivery,
    SignInStatus,
)
from trishul_api.common.errors import ApiError
from trishul_api.config import Settings
from trishul_api.db import set_audit_context
from trishul_api.db.models import AppUser, AuditLog, Employee, Role
from trishul_api.main import create_app
from trishul_api.modules.core.users.repository import UserRepository

from .conftest import make_user
from .sqlite_db import insert_row, sqlite_engine

TABLES = [
    "core.app_user",
    "core.role",
    "core.user_role",
    "core.permission",
    "core.role_permission",
    "core.branch",
    "core.principal",
    "core.user_principal_access",
    "core.employee",
    "hr.department",
    "hr.designation",
    "core.designation_access",
    "core.access_review",
    "core.audit_log",
]
ADMIN, TEAM_LEAD = 1, 2
PUNE, MUMBAI = 1, 2
ATLAS, TATA = 1, 2
ACTOR_ID = 1
RAHUL, SNEHA, LEFT = 10, 11, 12  # employees


class FakeIdentity:
    """Records calls; behaves like Cognito for the cases the service handles."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, ...]] = []
        self.accounts: dict[str, str] = {"admin@trishul.co": "sub-admin"}
        self.disabled: set[str] = set()
        self.subject_override: str | None = None

    def create_account(self, email: str, delivery: Delivery) -> CreatedAccount:
        self.calls.append(("create", email, delivery))
        if email in self.accounts:
            raise AccountExists("exists")
        self.accounts[email] = self.subject_override or f"sub-{email}"
        return CreatedAccount(self.accounts[email], "Temp#Pass12345" if delivery == "show" else None)

    def find_subject(self, email: str) -> str | None:
        return self.accounts.get(email)

    def delete_account(self, email: str) -> None:
        self.calls.append(("delete", email))
        self.accounts.pop(email, None)

    def status(self, email: str) -> SignInStatus:
        if email in self.disabled:
            return "disabled"
        return "password-change-required" if email in self.accounts else "missing"

    def disable(self, email: str) -> None:
        self.calls.append(("disable", email))
        self.disabled.add(email)

    def enable(self, email: str) -> None:
        self.calls.append(("enable", email))
        self.disabled.discard(email)

    def reset_password(self, email: str, delivery: Delivery) -> str | None:
        self.calls.append(("reset", email, delivery))
        return "Temp#Reset12345" if delivery == "show" else None

    def change_own_password(self, access_token: str, current_password: str, new_password: str) -> None:
        self.calls.append(("change-own", access_token, current_password, new_password))
        if current_password != "Old#Pass12345":
            raise ApiError("The current password is not correct.", errors={"currentPassword": ["Not correct."]})


# ------------------------------------------------------------------------------ own password


def test_a_user_changes_their_own_password(client: TestClient, identity: FakeIdentity) -> None:
    url = "/api/v1/me/password"
    headers = {"Authorization": "Bearer token-abc"}
    body = {"currentPassword": "Old#Pass12345", "newPassword": "New#Pass67890"}
    assert client.post(url, json=body, headers=headers).status_code == 204
    assert identity.calls[-1] == ("change-own", "token-abc", "Old#Pass12345", "New#Pass67890")

    wrong = client.post(url, json=body | {"currentPassword": "nope"}, headers=headers)
    assert wrong.status_code == 400 and "currentPassword" in wrong.json()["errors"]
    same = client.post(url, json=body | {"newPassword": "Old#Pass12345"}, headers=headers)
    assert same.status_code == 400 and "newPassword" in same.json()["errors"]
    assert client.post(url, json=body | {"newPassword": "short"}, headers=headers).status_code == 422


class StubCognito:
    """Stands in for the boto3 client: records change_password and fails with the given Cognito code."""

    def __init__(self, code: str | None = None, message: str = "") -> None:
        self.code = code
        self.message = message
        self.sent: dict[str, str] | None = None

    def change_password(self, **kwargs: str) -> None:
        self.sent = kwargs
        if self.code:
            raise ClientError({"Error": {"Code": self.code, "Message": self.message}}, "ChangePassword")


def test_cognito_change_password_sends_the_token_and_maps_errors(settings: Settings) -> None:
    ok = StubCognito()
    CognitoIdentityProvider(settings, client=ok).change_own_password("tok", "Old#1", "New#2")  # type: ignore[arg-type]
    assert ok.sent == {"PreviousPassword": "Old#1", "ProposedPassword": "New#2", "AccessToken": "tok"}

    for code, message, field in (
        ("NotAuthorizedException", "Incorrect username or password.", "currentPassword"),
        ("InvalidPasswordException", "Password does not conform to policy: Password not long enough", "newPassword"),
    ):
        provider = CognitoIdentityProvider(settings, client=StubCognito(code, message))  # type: ignore[arg-type]
        with pytest.raises(ApiError) as raised:
            provider.change_own_password("tok", "a", "b")
        assert raised.value.status == 400 and field in (raised.value.errors or {})


@pytest.fixture
def db() -> Engine:
    engine = sqlite_engine(TABLES)
    insert_row(engine, "core.role", id=ADMIN, code="ADMIN", name="Administrator")
    insert_row(engine, "core.role", id=TEAM_LEAD, code="TEAM_LEAD", name="Service Team Lead")
    insert_row(engine, "core.branch", id=PUNE, code="PUN", name="Pune")
    insert_row(engine, "core.branch", id=MUMBAI, code="MUM", name="Mumbai")
    insert_row(engine, "core.principal", id=ATLAS, code="ATLAS_COPCO", name="Atlas Copco")
    insert_row(engine, "core.principal", id=TATA, code="TATA_HITACHI", name="Tata Hitachi")
    insert_row(engine, "core.app_user", id=ACTOR_ID, username="admin@trishul.co", cognito_sub="sub-admin")
    insert_row(engine, "hr.department", id=1, code="SVC", name="Service")
    insert_row(engine, "hr.designation", id=1, code="TL", name="Team Lead", department_id=1)
    employee = {"company_id": 1, "branch_id": PUNE, "employee_type": "Permanent"}
    insert_row(
        engine,
        "core.employee",
        id=RAHUL,
        employee_code="E010",
        first_name="Rahul",
        last_name="Patil",
        mobile="9822000010",
        department_id=1,
        designation_id=1,
        **employee,
    )
    insert_row(engine, "core.employee", id=SNEHA, employee_code="E011", first_name="Sneha", **employee)
    insert_row(engine, "core.employee", id=LEFT, employee_code="E012", first_name="Old", is_active=False, **employee)
    return engine


@pytest.fixture
def identity() -> FakeIdentity:
    return FakeIdentity()


@pytest.fixture
def client(settings: Settings, db: Engine, identity: FakeIdentity) -> Iterator[TestClient]:
    app = create_app(settings, engine=db, identity_provider=identity)
    api = app.state.api_v1
    actor = make_user(
        id=ACTOR_ID,
        roles=frozenset({"ADMIN"}),
        permissions=frozenset({"core.user.view", "core.user.manage"}),
        branch_ids=None,
        principal_ids=None,
    )
    api.dependency_overrides[get_current_user] = lambda: actor

    def session() -> Iterator[Session]:  # SQLite has no SESSION_CONTEXT; same audit context as get_db
        with Session(db, expire_on_commit=False) as s:
            set_audit_context(s, user_id=ACTOR_ID, source="Web", ip_address="127.0.0.1")
            yield s

    api.dependency_overrides[get_db] = session
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


URL = "/api/v1/core/users"


def create(client: TestClient, **changes: Any) -> httpx.Response:
    body = {
        "email": "Rahul.Patil@Trishul.co",
        "mobile": "9876543210",
        "defaultBranchId": PUNE,
        "roles": [{"roleId": TEAM_LEAD, "branchId": PUNE}],
        "principalIds": [ATLAS],
    } | changes
    return client.post(URL, json=body)


def if_match(user: dict[str, Any]) -> dict[str, str]:
    return {"If-Match": f'"{user["rowVersion"]}"'}


def test_create_sends_an_invitation_and_saves_roles_and_brands(client: TestClient, identity: FakeIdentity) -> None:
    response = create(client)
    assert response.status_code == 201, response.text
    user = response.json()
    assert user["username"] == "rahul.patil@trishul.co"  # sign-in names are lower case
    assert response.headers["location"] == f"users/{user['id']}"
    assert [(r["roleCode"], r["branchName"]) for r in user["roles"]] == [("TEAM_LEAD", "Pune")]
    assert user["principalIds"] == [ATLAS]
    assert user["signInStatus"] == "password-change-required"
    assert user["temporaryPassword"] is None
    assert identity.calls == [("create", "rahul.patil@trishul.co", "email")]


def test_create_can_return_a_temporary_password(client: TestClient) -> None:
    user = create(client, delivery="show").json()
    assert user["temporaryPassword"] == "Temp#Pass12345"


def test_duplicate_email_is_rejected_before_cognito(client: TestClient, identity: FakeIdentity) -> None:
    assert create(client).status_code == 201
    second = create(client, email="rahul.patil@trishul.co")
    assert second.status_code == 409
    assert second.json()["detail"] == "A user with this email already exists."
    assert len([c for c in identity.calls if c[0] == "create"]) == 1


def test_unknown_role_is_rejected_before_cognito(client: TestClient, identity: FakeIdentity) -> None:
    response = create(client, roles=[{"roleId": 99}])
    assert response.status_code == 400
    assert "roles" in response.json()["errors"]
    assert identity.calls == []


def test_invalid_input_is_rejected(client: TestClient) -> None:
    assert create(client, email="not-an-email").status_code == 422
    assert create(client, mobile="12345").status_code == 422
    assert create(client, roles=[]).status_code == 422
    assert create(client, principalIds=[]).status_code == 422
    assert create(client, isActive=False).status_code == 422  # unknown fields are refused


def test_a_failed_save_removes_the_new_cognito_account(
    client: TestClient, identity: FakeIdentity, monkeypatch: pytest.MonkeyPatch
) -> None:
    # As SQL Server's unique index would when two admins add the same email at the same moment.
    def duplicate(_self: UserRepository) -> None:
        raise IntegrityError("INSERT core.app_user", None, Exception("UX_core_app_user_username"))

    monkeypatch.setattr(UserRepository, "flush", duplicate)
    response = create(client)
    assert response.status_code == 409
    assert ("delete", "rahul.patil@trishul.co") in identity.calls
    assert "rahul.patil@trishul.co" not in identity.accounts


def test_create_round_trips_the_row_version(client: TestClient) -> None:
    created = create(client).json()
    fetched = client.get(f"{URL}/{created['id']}").json()
    assert created["rowVersion"] == fetched["rowVersion"]


def test_list_search_and_status_filter(client: TestClient) -> None:
    create(client)
    create(client, email="sneha@trishul.co", roles=[{"roleId": ADMIN}])
    everyone = client.get(URL).json()
    assert everyone["total"] == 3
    found = client.get(URL, params={"search": "sneha"}).json()["items"]
    assert [(u["username"], [r["roleCode"] for r in u["roles"]]) for u in found] == [("sneha@trishul.co", ["ADMIN"])]
    by_role = client.get(URL, params={"roleId": TEAM_LEAD}).json()["items"]
    assert [u["username"] for u in by_role] == ["rahul.patil@trishul.co"]
    assert client.get(URL, params={"status": "inactive"}).json()["total"] == 0


def test_a_user_keeps_at_least_one_brand(client: TestClient) -> None:
    user = create(client).json()
    url = f"{URL}/{user['id']}"
    assert client.patch(url, json={"principalIds": []}, headers=if_match(user)).status_code == 422
    assert client.get(url).json()["principalIds"] == [ATLAS]


def test_update_replaces_roles_and_brands_with_a_row_version_check(client: TestClient) -> None:
    user = create(client).json()
    url = f"{URL}/{user['id']}"
    change = {"roles": [{"roleId": ADMIN}], "principalIds": [ATLAS, TATA], "mobile": None}

    assert client.patch(url, json=change).status_code == 428  # If-Match missing
    stale = {"If-Match": '"AAAAAAAAAAA="'}
    assert client.patch(url, json=change, headers=stale).status_code == 409

    response = client.patch(url, json=change, headers=if_match(user))
    assert response.status_code == 200, response.text
    updated = response.json()
    assert [(r["roleCode"], r["branchId"]) for r in updated["roles"]] == [("ADMIN", None)]
    assert updated["principalIds"] == [ATLAS, TATA]
    assert updated["mobile"] is None
    assert updated["defaultBranchId"] == PUNE  # not sent, so unchanged


def test_deactivate_blocks_sign_in_and_activate_restores_it(client: TestClient, identity: FakeIdentity) -> None:
    user = create(client).json()
    deactivated = client.post(f"{URL}/{user['id']}/deactivate")
    assert deactivated.status_code == 200
    assert deactivated.json()["isActive"] is False
    assert deactivated.json()["signInStatus"] == "disabled"
    assert ("disable", user["username"]) in identity.calls
    assert user["id"] not in [u["id"] for u in client.get(URL).json()["items"]]  # default filter: active

    activated = client.post(f"{URL}/{user['id']}/activate").json()
    assert activated["isActive"] is True
    assert ("enable", user["username"]) in identity.calls


def test_users_cannot_deactivate_themselves(client: TestClient) -> None:
    response = client.post(f"{URL}/{ACTOR_ID}/deactivate")
    assert response.status_code == 400
    assert response.json()["detail"] == "You can't deactivate your own account."


def test_reset_password(client: TestClient, identity: FakeIdentity) -> None:
    user = create(client).json()
    url = f"{URL}/{user['id']}/reset-password"
    shown = client.post(url, json={"delivery": "show"}).json()
    assert shown["temporaryPassword"] == "Temp#Reset12345"
    emailed = client.post(url, json={"delivery": "email"}).json()
    assert emailed["temporaryPassword"] is None
    assert ("reset", user["username"], "email") in identity.calls

    client.post(f"{URL}/{user['id']}/deactivate")
    assert client.post(url, json={"delivery": "email"}).status_code == 400  # inactive users first


def test_unknown_user_is_404(client: TestClient) -> None:
    assert client.get(f"{URL}/999").status_code == 404
    assert client.post(f"{URL}/999/deactivate").status_code == 404


def test_changes_are_audited(client: TestClient, db: Engine) -> None:
    create(client)
    with Session(db) as session:
        entries = {(row.entity_type, row.action) for row in session.scalars(select(AuditLog))}
    assert {
        ("core.app_user", "Insert"),
        ("core.user_role", "Insert"),
        ("core.user_principal_access", "Insert"),
    } <= entries


def test_a_linked_employee_supplies_names_and_phone(client: TestClient) -> None:
    created = create(client, employeeId=RAHUL, mobile=None)
    assert created.status_code == 201, created.text
    user = created.json()
    assert (user["employeeCode"], user["firstName"], user["lastName"]) == ("E010", "Rahul", "Patil")
    assert user["displayName"] == "Rahul Patil"
    assert (user["designation"], user["department"]) == ("Team Lead", "Service")
    assert (user["mobile"], user["phone"]) == (None, "9822000010")  # no own mobile, so the employee's

    [listed] = client.get(URL, params={"search": "E010"}).json()["items"]
    assert (listed["id"], listed["firstName"], listed["phone"]) == (user["id"], "Rahul", "9822000010")

    url = f"{URL}/{user['id']}"
    own = client.patch(url, json={"mobile": "9123456780"}, headers=if_match(user)).json()
    assert own["phone"] == "9123456780"  # the user's own mobile wins
    unlinked = client.patch(url, json={"employeeId": None}, headers=if_match(own)).json()
    assert (unlinked["employeeId"], unlinked["firstName"], unlinked["displayName"]) == (
        None,
        None,
        "rahul.patil@trishul.co",
    )


def test_an_employee_can_be_linked_to_one_user_only(client: TestClient, identity: FakeIdentity) -> None:
    rahul = create(client, employeeId=RAHUL).json()
    second = create(client, email="other@trishul.co", employeeId=RAHUL)
    assert second.status_code == 409
    assert second.json()["detail"] == "This employee is already linked to user rahul.patil@trishul.co."
    assert ("create", "other@trishul.co", "email") not in identity.calls  # refused before Cognito

    sneha = create(client, email="sneha@trishul.co", employeeId=SNEHA).json()
    moved = client.patch(f"{URL}/{sneha['id']}", json={"employeeId": RAHUL}, headers=if_match(sneha))
    assert moved.status_code == 409
    same = client.patch(f"{URL}/{rahul['id']}", json={"employeeId": RAHUL}, headers=if_match(rahul))
    assert same.status_code == 200  # re-saving your own link is fine


def test_unknown_or_inactive_employee_is_rejected(client: TestClient, identity: FakeIdentity) -> None:
    for employee_id in (999, LEFT):
        response = create(client, employeeId=employee_id)
        assert response.status_code == 400
        assert "employeeId" in response.json()["errors"]
    assert identity.calls == []


def test_employee_picker_searches_active_employees_and_shows_links(client: TestClient) -> None:
    url = "/api/v1/core/users/employee-options"
    rahul = create(client, employeeId=RAHUL).json()
    options = client.get(url).json()
    assert [(e["employeeCode"], e["linkedUserId"]) for e in options] == [("E010", rahul["id"]), ("E011", None)]
    found = client.get(url, params={"search": "sneha"}).json()
    assert [e["firstName"] for e in found] == ["Sneha"]
    assert found[0]["branchName"] == "Pune"


def test_employee_picker_suggests_the_role_of_the_job_title(client: TestClient, db: Engine) -> None:
    url = "/api/v1/core/users/employee-options"

    def suggestion(employee_id: int) -> tuple[str, int | None, bool]:
        (option,) = client.get(url, params={"employeeId": employee_id}).json()
        return option["suggestedAccess"], option["suggestedRoleId"], option["isDepartmentHead"]

    assert suggestion(RAHUL) == ("Manual", None, False)
    insert_row(db, "core.designation_access", id=1, designation_id=1, access="Role", role_id=TEAM_LEAD)
    insert_row(db, "hr.department", id=2, code="PARTS", name="Parts", head_employee_id=RAHUL)
    assert suggestion(RAHUL) == ("Role", TEAM_LEAD, True)
    assert suggestion(SNEHA) == ("Manual", None, False)  # no job title
    assert client.get(url, params={"employeeId": LEFT}).json() == []

    with Session(db) as session:  # a role deactivated later is no longer suggested
        session.get_one(Role, TEAM_LEAD).is_active = False
        session.commit()
    assert suggestion(RAHUL) == ("Manual", None, True)


def test_existence_checks_are_valid_sql_server_syntax() -> None:
    # The tests run on SQLite, which accepts `SELECT EXISTS(...)`; SQL Server does not. The repository's
    # existence checks must compile to the `SELECT TOP 1 ... WHERE ...` form, with no EXISTS in the SELECT.
    statements = [
        select(AppUser.id).where(AppUser.username == "x").limit(1),
        select(AppUser.id).where(AppUser.cognito_sub == "x").limit(1),
        select(Employee.id).where(Employee.id == 1, Employee.is_active).limit(1),
    ]
    for statement in statements:
        sql = str(statement.compile(dialect=mssql.dialect())).upper()  # type: ignore[no-untyped-call]
        assert sql.startswith("SELECT TOP"), sql
        assert "EXISTS (" not in sql, sql


def test_roles_for_the_form(client: TestClient) -> None:
    roles = client.get("/api/v1/core/roles").json()
    assert [r["code"] for r in roles] == ["ADMIN", "TEAM_LEAD"]  # sorted by name


REVIEWS = "/api/v1/core/access-reviews"


def _reviews(client: TestClient, status: str = "open") -> list[dict[str, Any]]:
    response = client.get(REVIEWS, params={"status": status})
    assert response.status_code == 200, response.text
    return response.json()


def _keep(client: TestClient, item: dict[str, Any]) -> httpx.Response:
    return client.post(f"{REVIEWS}/{item['userId']}/keep", json={"reviewKey": item["reviewKey"]})


def _move(db: Engine, **position: int) -> None:
    """Change the employee directly, as a transfer or rehire does."""
    with Session(db) as session:
        employee = session.get_one(Employee, RAHUL)
        for field, value in position.items():
            setattr(employee, field, value)
        session.commit()


def test_a_changed_job_title_or_branch_asks_for_a_review(client: TestClient, db: Engine) -> None:
    insert_row(db, "hr.designation", id=50, code="LEAD", name="New lead")
    user = create(client, employeeId=RAHUL, roles=[{"roleId": TEAM_LEAD, "branchId": PUNE}]).json()
    assert _reviews(client) == []

    _move(db, designation_id=50, branch_id=MUMBAI)
    (item,) = _reviews(client)
    assert item["reasons"] == ["JobTitleChanged", "BranchChanged"]
    assert (item["designation"], item["branchName"], item["previousBranchName"]) == ("New lead", "Mumbai", "Pune")

    # Saving something else re-sends the same roles: still to be reviewed.
    same = {"mobile": "9822000099", "roles": [{"roleId": TEAM_LEAD, "branchId": PUNE}]}
    user = client.patch(f"{URL}/{user['id']}", json=same, headers=if_match(user)).json()
    assert len(_reviews(client)) == 1
    changed = {"roles": [{"roleId": TEAM_LEAD, "branchId": MUMBAI}]}
    assert client.patch(f"{URL}/{user['id']}", json=changed, headers=if_match(user)).status_code == 200
    assert _reviews(client) == []

    _move(db, branch_id=PUNE)
    (item,) = _reviews(client)
    assert _keep(client, item).status_code == 204
    assert _reviews(client) == [] and _reviews(client, "kept") == []  # nothing differs any more
    assert _keep(client, item).status_code == 404


def test_a_role_that_differs_can_be_marked_as_intended(client: TestClient, db: Engine) -> None:
    insert_row(db, "core.designation_access", id=1, designation_id=1, access="Role", role_id=TEAM_LEAD)
    user = create(client, employeeId=RAHUL, roles=[{"roleId": ADMIN}]).json()
    (item,) = _reviews(client)
    assert (item["reasons"], item["suggestedRoleId"], item["kept"]) == (["RoleDiffers"], TEAM_LEAD, False)
    assert _keep(client, item).status_code == 204
    assert _reviews(client) == []
    (kept,) = _reviews(client, "kept")
    assert kept["kept"] and kept["reviewedBy"] and kept["reviewedAt"]
    assert client.get(f"{URL}/{user['id']}").json()["roles"] == user["roles"]  # access did not move

    # Other roles are a new difference, and an old screen can't approve them unseen.
    both = {"roles": [{"roleId": ADMIN}, {"roleId": TEAM_LEAD}]}
    assert client.patch(f"{URL}/{user['id']}", json=both, headers=if_match(user)).status_code == 200
    assert [r["reasons"] for r in _reviews(client)] == [["RoleDiffers"]]
    assert _keep(client, item).status_code == 409


def test_matching_unsuggested_and_no_login_titles(client: TestClient, db: Engine) -> None:
    user = create(client, employeeId=RAHUL, roles=[{"roleId": TEAM_LEAD}]).json()
    assert _reviews(client) == []  # no suggestion for the title
    insert_row(db, "core.designation_access", id=1, designation_id=1, access="NoLogin", role_id=None)
    assert [r["reasons"] for r in _reviews(client)] == [["NoLoginNeeded"]]
    assert client.post(f"{URL}/{user['id']}/deactivate").status_code == 200
    assert _reviews(client) == []


def test_nobody_reviews_their_own_access(client: TestClient) -> None:
    response = client.post(f"{REVIEWS}/{ACTOR_ID}/keep", json={"reviewKey": "x"})
    assert response.status_code == 400
    assert "your own access" in response.json()["detail"]


# ---------------------------------------------------------------- who may give which role


HOD = 3


@pytest.fixture
def hod(client: TestClient, db: Engine) -> TestClient:
    """The same client, signed in as a HOD (user 50) who manages logins but is not an Administrator."""
    insert_row(db, "core.role", id=HOD, code="HOD", name="HOD")
    insert_row(db, "core.app_user", id=50, username="hod@trishul.co", cognito_sub="sub-hod")
    insert_row(db, "core.user_role", app_user_id=50, role_id=HOD, branch_id=PUNE)
    insert_row(db, "core.user_role", app_user_id=ACTOR_ID, role_id=ADMIN)
    insert_row(db, "core.user_principal_access", app_user_id=50, principal_id=ATLAS)
    sign_in(client, id=50, roles=frozenset({"HOD"}))
    return client


def sign_in(client: TestClient, **user: Any) -> None:
    actor = make_user(
        permissions=frozenset({"core.user.view", "core.user.manage"}), branch_ids=None, principal_ids=None, **user
    )
    client.app.state.api_v1.dependency_overrides[get_current_user] = lambda: actor  # type: ignore[attr-defined]


def test_hod_cannot_give_a_protected_role(hod: TestClient) -> None:
    refused = create(hod, roles=[{"roleId": ADMIN}])
    assert refused.status_code == 403, refused.text
    user = create(hod).json()  # an ordinary role is fine
    promoted = hod.patch(f"{URL}/{user['id']}", json={"roles": [{"roleId": ADMIN}]}, headers=if_match(user))
    assert promoted.status_code == 403


def test_a_role_that_can_change_roles_is_protected_too(hod: TestClient, db: Engine) -> None:
    insert_row(db, "core.permission", id=1, code="core.role.manage", module="Core")
    insert_row(db, "core.role", id=9, code="CUSTOM", name="Custom")
    insert_row(db, "core.role_permission", role_id=9, permission_id=1)
    assert create(hod, roles=[{"roleId": 9}]).status_code == 403


def test_hod_cannot_take_over_an_administrators_login(hod: TestClient, identity: FakeIdentity) -> None:
    admin = f"{URL}/{ACTOR_ID}"
    assert hod.post(f"{admin}/reset-password", json={"delivery": "show"}).status_code == 403
    assert hod.post(f"{admin}/deactivate").status_code == 403
    row = hod.get(admin).json()
    assert hod.patch(admin, json={"mobile": "9876543210"}, headers=if_match(row)).status_code == 403
    assert identity.calls == []


def test_nobody_changes_their_own_roles(hod: TestClient) -> None:
    me = hod.get(f"{URL}/50").json()
    raised = hod.patch(f"{URL}/50", json={"roles": [{"roleId": TEAM_LEAD}]}, headers=if_match(me))
    assert raised.status_code == 403
    more_brands = hod.patch(f"{URL}/50", json={"principalIds": [ATLAS, TATA]}, headers=if_match(me))
    assert more_brands.status_code == 403
    # The form sends the unchanged roles and brands with every save.
    same = {"mobile": "9876543210", "roles": [{"roleId": HOD, "branchId": PUNE}], "principalIds": [ATLAS]}
    assert hod.patch(f"{URL}/50", json=same, headers=if_match(me)).status_code == 200

    sign_in(hod, id=ACTOR_ID, roles=frozenset({"ADMIN"}))
    admin = hod.get(f"{URL}/{ACTOR_ID}").json()
    own = hod.patch(f"{URL}/{ACTOR_ID}", json={"roles": [{"roleId": TEAM_LEAD}]}, headers=if_match(admin))
    assert own.status_code == 403
