"""SLA rules screen: /svc/sla-rules (list, add, change, stop, preview) and its effect on new calls."""

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from trishul_api.config import Settings

from .sqlite_db import insert_row
from .test_service_call_create import CALL_TYPE_BREAKDOWN, CALL_TYPE_PERIODIC, PRINCIPAL, create, db, make_client

__all__ = ["db"]  # the fixture, shared with the service-call tests

URL = "/api/v1/svc/sla-rules"


@pytest.fixture
def admin(settings: Settings, db: Engine) -> Iterator[TestClient]:
    with make_client(settings, db, {"svc.config.manage", "svc.call.create", "svc.call.view"}) as client:
        yield client


def add(client: TestClient, **fields: Any) -> dict[str, Any]:
    response = client.post(URL, json={"resolutionHours": 72} | fields)
    assert response.status_code == 201, response.text
    return response.json()


def test_only_service_config_managers_see_the_rules(settings: Settings, db: Engine) -> None:
    with make_client(settings, db, {"svc.call.view", "svc.call.assign"}) as team_lead:
        assert team_lead.get(URL).status_code == 403
        assert team_lead.post(URL, json={"resolutionHours": 24}).status_code == 403


def test_add_list_and_most_specific_first(admin: TestClient) -> None:
    catch_all = add(admin, alertBeforeMinutes=240)
    breakdown = add(admin, callTypeLookupId=CALL_TYPE_BREAKDOWN, resolutionHours=48)
    exact = add(admin, principalId=PRINCIPAL, callTypeLookupId=CALL_TYPE_BREAKDOWN, priority="Critical",
                resolutionHours=8, alertBeforeMinutes=120)

    assert exact["brandName"] == "Tata Hitachi"
    assert exact["callTypeName"] == "Breakdown"
    assert (exact["specificity"], breakdown["specificity"], catch_all["specificity"]) == (3, 1, 0)
    assert catch_all["brandName"] is None and catch_all["priority"] is None
    assert [r["id"] for r in admin.get(URL).json()] == [exact["id"], breakdown["id"], catch_all["id"]]

    options = admin.get(f"{URL}/form-options").json()
    assert options["brands"] == [{"id": PRINCIPAL, "name": "Tata Hitachi"}]
    assert [t["name"] for t in options["callTypes"]] == ["Breakdown", "Periodic service"]


def test_preview_picks_the_rule_a_call_would_get(admin: TestClient) -> None:
    assert admin.get(f"{URL}/preview").json() == {"ruleId": None, "resolutionHours": None, "warnBeforeMinutes": None}
    catch_all = add(admin)
    exact = add(admin, principalId=PRINCIPAL, callTypeLookupId=CALL_TYPE_BREAKDOWN, priority="Critical",
                resolutionHours=8, alertBeforeMinutes=120)

    hit = admin.get(f"{URL}/preview", params={"principalId": PRINCIPAL, "callTypeLookupId": CALL_TYPE_BREAKDOWN,
                                               "priority": "Critical"}).json()
    assert hit == {"ruleId": exact["id"], "resolutionHours": "8.0", "warnBeforeMinutes": 120}
    other = admin.get(f"{URL}/preview", params={"callTypeLookupId": CALL_TYPE_PERIODIC, "priority": "Low"}).json()
    assert other == {"ruleId": catch_all["id"], "resolutionHours": "72.0", "warnBeforeMinutes": 60}


def test_a_new_call_gets_its_due_time_from_the_rules_added_here(admin: TestClient) -> None:
    add(admin, principalId=PRINCIPAL, callTypeLookupId=CALL_TYPE_BREAKDOWN, priority="High", resolutionHours=8)
    call = create(admin, receivedAt="2026-11-02T06:00:00Z", priority="High").json()
    assert call["slaDueAt"] == "2026-11-02T14:00:00Z"


def test_duplicates_and_bad_values_are_refused(admin: TestClient) -> None:
    add(admin, callTypeLookupId=CALL_TYPE_BREAKDOWN)
    duplicate = admin.post(URL, json={"callTypeLookupId": CALL_TYPE_BREAKDOWN, "resolutionHours": 24})
    assert duplicate.status_code == 400 and "already exists" in duplicate.json()["detail"]

    assert "callTypeLookupId" in admin.post(URL, json={"callTypeLookupId": 11, "resolutionHours": 24}).json()["errors"]
    assert "principalId" in admin.post(URL, json={"principalId": 99, "resolutionHours": 24}).json()["errors"]
    late = admin.post(URL, json={"priority": "Low", "resolutionHours": 2, "alertBeforeMinutes": 120})
    assert "alertBeforeMinutes" in late.json()["errors"]
    assert admin.post(URL, json={"resolutionHours": 0}).status_code == 422
    assert admin.post(URL, json={"resolutionHours": 24, "clockType": "Working hours"}).status_code == 422


def test_change_needs_the_current_version_and_stop_frees_the_combination(admin: TestClient) -> None:
    rule = add(admin, priority="High", resolutionHours=24)
    body = {"priority": "High", "resolutionHours": 12, "alertBeforeMinutes": 90}
    assert admin.put(f"{URL}/{rule['id']}", json=body).status_code == 428  # no If-Match
    changed = admin.put(f"{URL}/{rule['id']}", json=body, headers={"If-Match": f'"{rule["rowVersion"]}"'})
    assert changed.status_code == 200, changed.text
    assert (changed.json()["resolutionHours"], changed.json()["alertBeforeMinutes"]) == ("12.0", 90)

    stopped = admin.post(f"{URL}/{rule['id']}/deactivate").json()
    assert stopped["isActive"] is False
    assert admin.get(URL).json() == []
    assert len(admin.get(URL, params={"status": "all"}).json()) == 1

    replacement = add(admin, priority="High", resolutionHours=6)  # the old rule no longer blocks it
    again = admin.post(f"{URL}/{rule['id']}/activate")
    assert again.status_code == 400  # now it would duplicate the replacement
    admin.post(f"{URL}/{replacement['id']}/deactivate")
    assert admin.post(f"{URL}/{rule['id']}/activate").json()["isActive"] is True


def test_rules_follow_the_selected_branch(settings: Settings, db: Engine) -> None:
    insert_row(db, "core.branch", id=2, company_id=1, code="CTC", name="Cuttack")
    with make_client(settings, db, {"svc.config.manage"}) as admin:
        assert admin.get(URL, headers={"X-Branch-Id": "2"}).status_code == 200
