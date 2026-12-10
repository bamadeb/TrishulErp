"""Regions (Coastal, West): the region dropdown, a region's branches, and moving a warehouse with its branches."""

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from trishul_api.config import Settings

from .sqlite_db import insert_row, sqlite_engine
from .test_warehouses import STALE, URL, make_client, match

TABLES = [
    "core.company",
    "core.state",
    "core.region",
    "core.branch",
    "core.location",
    "core.app_user",
    "core.audit_log",
]
COASTAL, WEST, SOUTH = 12, 13, 14
HO, BBSR, JSG, ROURKELA, ANGUL, WORKSHOP = 1, 10, 11, 20, 21, 22


@pytest.fixture
def db() -> Engine:
    engine = sqlite_engine(TABLES)
    insert_row(engine, "core.company", id=1, code="TRISHUL", legal_name="Trishul", trade_name="Trishul")
    insert_row(engine, "core.state", id=1, name="Odisha")
    insert_row(engine, "core.app_user", id=1, username="admin@trishul.co")
    for region_id, code, name, active in (
        (COASTAL, "COASTAL", "Coastal Region", 1),
        (WEST, "WEST", "Western Region", 1),
        (SOUTH, "SOUTH", "Southern", 0),
    ):
        insert_row(engine, "core.region", id=region_id, code=code, name=name, is_active=active)
    rows = (
        (HO, "HO", "Head office", "Head office", None, COASTAL),
        (BBSR, "BBSR", "Bhubaneswar", "Warehouse", None, COASTAL),
        (JSG, "JHARSUGUDA", "Jharsuguda", "Warehouse", None, WEST),
        (ANGUL, "ANGUL", "Angul", "Branch", BBSR, COASTAL),
        (WORKSHOP, "WORKSHOP", "Workshop", "Service point", BBSR, COASTAL),
        (ROURKELA, "ROURKELA", "Rourkela", "Branch", JSG, WEST),
    )
    for branch_id, code, name, kind, parent, region in rows:
        insert_row(
            engine,
            "core.branch",
            id=branch_id,
            company_id=1,
            state_id=1,
            code=code,
            name=name,
            branch_type=kind,
            parent_warehouse_id=parent,
            region_id=region,
        )
    insert_row(engine, "core.location", id=1, branch_id=BBSR, code="BBSR-MAIN", name="Main", location_type="Main store")
    insert_row(
        engine, "core.location", id=2, branch_id=ROURKELA, code="RKL", name="Rourkela", location_type="Main store"
    )
    return engine


@pytest.fixture
def client(settings: Settings, db: Engine) -> Iterator[TestClient]:
    yield from make_client(settings, db, frozenset({"core.warehouse.view", "core.warehouse.manage"}))


@pytest.fixture
def viewer(settings: Settings, db: Engine) -> Iterator[TestClient]:
    yield from make_client(settings, db, frozenset({"core.warehouse.view"}))


def region_branches(client: TestClient, region_id: int) -> list[dict[str, Any]]:
    response = client.get(f"{URL}/regions/{region_id}/branches")
    assert response.status_code == 200, response.text
    return response.json()


def test_the_dropdown_lists_only_the_active_regions_with_their_counts(client: TestClient) -> None:
    body = client.get(f"{URL}/regions").json()
    assert [(r["code"], r["warehouseCount"], r["branchCount"]) for r in body] == [
        ("COASTAL", 1, 3),  # Bhubaneswar; Angul, Workshop and the head office
        ("WEST", 1, 1),
    ]


def test_a_regions_branches_show_their_warehouse_and_locations(client: TestClient) -> None:
    west = region_branches(client, WEST)
    assert [(b["code"], b["branchType"], b["warehouseName"], b["locationCount"]) for b in west] == [
        ("JHARSUGUDA", "Warehouse", "Jharsuguda", 0),
        ("ROURKELA", "Branch", "Jharsuguda", 1),
    ]
    assert [b["code"] for b in region_branches(client, COASTAL)] == ["BBSR", "ANGUL", "HO", "WORKSHOP"]


def test_an_inactive_or_unknown_region_has_no_branch_list(client: TestClient) -> None:
    assert client.get(f"{URL}/regions/{SOUTH}/branches").status_code == 404
    assert client.get(f"{URL}/regions/999/branches").status_code == 404


def test_moving_a_warehouse_moves_every_branch_it_supplies(client: TestClient) -> None:
    warehouse = next(b for b in region_branches(client, COASTAL) if b["id"] == BBSR)
    moved = client.put(f"{URL}/warehouses/{BBSR}/region", json={"regionId": WEST}, headers=match(warehouse))
    assert moved.status_code == 200, moved.text
    assert sorted(b["code"] for b in region_branches(client, WEST)) == [
        "ANGUL", "BBSR", "JHARSUGUDA", "ROURKELA", "WORKSHOP",
    ]  # fmt: skip
    assert [b["code"] for b in region_branches(client, COASTAL)] == ["HO"]


def test_a_warehouse_only_moves_to_an_active_region_and_only_a_warehouse_moves(client: TestClient) -> None:
    warehouse = next(b for b in region_branches(client, COASTAL) if b["id"] == BBSR)
    for region in (SOUTH, 999):
        bad = client.put(f"{URL}/warehouses/{BBSR}/region", json={"regionId": region}, headers=match(warehouse))
        assert bad.status_code == 400, region
    assert client.put(f"{URL}/warehouses/{ANGUL}/region", json={"regionId": WEST}, headers=STALE).status_code == 404
    assert client.put(f"{URL}/warehouses/{BBSR}/region", json={"regionId": WEST}, headers=STALE).status_code == 409


def test_a_branch_reassigned_to_a_warehouse_takes_its_region(client: TestClient) -> None:
    got = client.get(f"{URL}/warehouses").json()["branches"]
    angul = next(b for b in got if b["id"] == ANGUL)
    done = client.put(f"{URL}/branches/{ANGUL}/warehouse", json={"warehouseId": JSG}, headers=match(angul))
    assert done.status_code == 200, done.text
    assert "ANGUL" in [b["code"] for b in region_branches(client, WEST)]


def test_a_new_branch_starts_in_its_warehouses_region(client: TestClient) -> None:
    created = client.post(f"{URL}/branches", json={"code": "NEW", "name": "New", "warehouseId": JSG})
    assert created.status_code == 201, created.text
    assert "NEW" in [b["code"] for b in region_branches(client, WEST)]


def test_viewing_needs_view_and_moving_needs_manage(viewer: TestClient) -> None:
    assert viewer.get(f"{URL}/regions").status_code == 200
    assert viewer.put(f"{URL}/warehouses/{BBSR}/region", json={"regionId": WEST}, headers=STALE).status_code == 403
