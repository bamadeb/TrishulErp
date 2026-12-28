"""The conditions behind the asset alerts (all on entity hr.asset, to the asset's responsible person).

ASSET_WARRANTY_EXPIRY   the warranty of an asset in use ends within the set days
ASSET_AMC_EXPIRY        the latest maintenance contract of an asset ends within the set days (renewing it, i.e. a
                        contract that ends later, resolves the alert)
ASSET_SERVICE_DUE       the next service set at an asset's latest service falls within the set days, or is past
                        (recording the service resolves it)
ASSET_REPLACEMENT_DUE   an asset reaches its replacement date (as entered, else purchase plus expected life)

Assets belong to no brand: a rule narrowed to a brand matches none. One alert per asset and date, so a new warranty,
contract, service date or replacement date raises a fresh one.
"""

import datetime as dt
from collections.abc import Iterable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from trishul_api.db.models import Asset, AssetAmc, AssetCategory, AssetMaintenance
from trishul_api.modules.alerts.conditions import Candidate, Scope
from trishul_api.modules.hr.assets.service import OUT_OF_USE, replacement_due


def _assets(db: Session, scope: Scope) -> list[tuple[Asset, int | None]]:
    """Assets in use of the rule's company (and branch), with their category's usual life."""
    if scope.principal_id is not None:
        return []
    statement = (
        select(Asset, AssetCategory.default_life_months)
        .outerjoin(AssetCategory, AssetCategory.id == Asset.asset_category_id)  # type: ignore[attr-defined]
        .where(
            Asset.is_active,
            Asset.status.not_in(OUT_OF_USE),
            Asset.company_id == scope.company_id,  # type: ignore[attr-defined]
        )
        .order_by(Asset.id)
    )
    if scope.branch_id is not None:
        statement = statement.where(Asset.branch_id == scope.branch_id)  # type: ignore[attr-defined]
    return [(asset, life) for asset, life in db.execute(statement).all()]


def _candidate(asset: Asset, kind: str, day: dt.date, title: str, message: str) -> Candidate:
    return Candidate(
        entity_type="hr.asset",
        entity_id=asset.id,
        dedupe_key=f"hr.asset:{asset.id}:{kind}:{day.isoformat()}",
        company_id=asset.company_id,  # type: ignore[attr-defined]
        principal_id=None,
        branch_id=asset.branch_id,  # type: ignore[attr-defined]
        title=title,
        message=message,
        responsible_employee_id=asset.responsible_employee_id,  # type: ignore[attr-defined]
    )


def _name(asset: Asset) -> str:
    return f"{asset.asset_tag} ({asset.description})" if asset.description else asset.asset_tag


def _when(day: dt.date, today: dt.date) -> str:
    days = (day - today).days
    if days < 0:
        return f"on {day:%d %b %Y} ({-days} days ago)"
    return f"on {day:%d %b %Y} (in {days} days)" if days else "today"


def warranty_expiry(db: Session, scope: Scope, params: dict[str, Any], now: dt.datetime) -> list[Candidate]:
    today = now.date()
    last = today + dt.timedelta(days=params["daysBefore"])
    out = []
    for asset, _life in _assets(db, scope):
        end: dt.date | None = asset.warranty_end_date  # type: ignore[attr-defined]
        if end is not None and today <= end <= last:
            out.append(
                _candidate(
                    asset,
                    "warranty",
                    end,
                    f"Warranty ending: {asset.asset_tag}",
                    f"The warranty of {_name(asset)} ends {_when(end, today)}.",
                )
            )
    return out


def amc_expiry(db: Session, scope: Scope, params: dict[str, Any], now: dt.datetime) -> list[Candidate]:
    today = now.date()
    last = today + dt.timedelta(days=params["daysBefore"])
    assets = {asset.id: asset for asset, _ in _assets(db, scope)}
    latest = _latest_contracts(db, assets.keys())
    out = []
    for asset_id, (contract_no, end) in latest.items():
        if today <= end <= last:
            asset = assets[asset_id]
            label = f" {contract_no}" if contract_no else ""
            out.append(
                _candidate(
                    asset,
                    "amc",
                    end,
                    f"AMC ending: {asset.asset_tag}",
                    f"The maintenance contract{label} of {_name(asset)} ends {_when(end, today)}. "
                    "Renew it or record that it is not renewed.",
                )
            )
    return out


def service_due(db: Session, scope: Scope, params: dict[str, Any], now: dt.datetime) -> list[Candidate]:
    today = now.date()
    last = today + dt.timedelta(days=params["daysBefore"])
    assets = {asset.id: asset for asset, _ in _assets(db, scope)}
    out = []
    for asset_id, due in _next_services(db, assets.keys()).items():
        if due <= last:
            asset = assets[asset_id]
            late = due < today
            out.append(
                _candidate(
                    asset,
                    "service",
                    due,
                    f"Service {'overdue' if late else 'due'}: {asset.asset_tag}",
                    f"{_name(asset)} is due for service {_when(due, today)}.",
                )
            )
    return out


def replacement(db: Session, scope: Scope, params: dict[str, Any], now: dt.datetime) -> list[Candidate]:
    today = now.date()
    last = today + dt.timedelta(days=params["daysBefore"])
    out = []
    for asset, category_life in _assets(db, scope):
        due = replacement_due(
            asset.replacement_due_date,  # type: ignore[attr-defined]
            asset.purchase_date,
            asset.expected_life_months,  # type: ignore[attr-defined]
            category_life,
        )
        if due is not None and due <= last:
            out.append(
                _candidate(
                    asset,
                    "replacement",
                    due,
                    f"Replace: {asset.asset_tag}",
                    f"{_name(asset)} reaches the end of its expected life {_when(due, today)}. Plan its replacement.",
                )
            )
    return out


def _latest_contracts(db: Session, asset_ids: Iterable[int]) -> dict[int, tuple[str | None, dt.date]]:
    ids = sorted(asset_ids) or [0]
    latest: dict[int, tuple[str | None, dt.date]] = {}
    for asset_id, contract_no, end in db.execute(
        select(AssetAmc.asset_id, AssetAmc.contract_no, AssetAmc.end_date)
        .where(AssetAmc.asset_id.in_(ids), AssetAmc.is_active)
        .order_by(AssetAmc.end_date)
    ).all():
        latest[asset_id] = (contract_no, end)
    return latest


def _next_services(db: Session, asset_ids: Iterable[int]) -> dict[int, dt.date]:
    ids = sorted(asset_ids) or [0]
    due: dict[int, dt.date] = {}
    for asset_id, next_due in db.execute(
        select(AssetMaintenance.asset_id, AssetMaintenance.next_due_date)
        .where(AssetMaintenance.asset_id.in_(ids), AssetMaintenance.is_active)
        .order_by(AssetMaintenance.maintenance_date, AssetMaintenance.id)
    ).all():
        if next_due is None:
            due.pop(asset_id, None)
        else:
            due[asset_id] = next_due
    return due
