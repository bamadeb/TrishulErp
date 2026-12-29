import datetime as dt
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from trishul_api.auth import SIGNED_IN_USERS, CurrentUserDep, DbSession, ScopeDep, require_permission
from trishul_api.config import Settings, get_settings
from trishul_api.modules.rpt.dashboard import build_dashboard
from trishul_api.modules.rpt.freshness import build_freshness
from trishul_api.modules.rpt.freshness_schemas import DataFreshness
from trishul_api.modules.rpt.schemas import Dashboard
from trishul_api.modules.rpt.service_manager import build_service_manager
from trishul_api.modules.rpt.service_manager_schemas import ServiceManagerView
from trishul_api.modules.service.access import CAN_VIEW_ALL_CALLS, CAN_VIEW_TEAM_CALLS

router = APIRouter(prefix="/rpt", tags=["reports"])


def _utc_now() -> dt.datetime:
    return dt.datetime.now(dt.UTC).replace(tzinfo=None)


@router.get(
    "/dashboard",
    summary="Home dashboard: the sections the user's permissions allow, for the selected branch and brand",
    # Every signed-in user has a home page; what it contains is decided per section by permission.
    openapi_extra=SIGNED_IN_USERS,
)
def get_dashboard(actor: CurrentUserDep, scope: ScopeDep, db: DbSession) -> Dashboard:
    return build_dashboard(db, actor, scope, _utc_now())


@router.get(
    "/data-freshness",
    summary="Data not getting updated: stale service calls, leads, deals and follow-ups with who last updated them "
    "and who is responsible, plus data feeds that have gone quiet",
    # Like the dashboard, each section follows the user's own permissions (call, lead, deal, activity, biometric,
    # trip and alert-rule views); someone with none of them gets empty sections.
    openapi_extra=SIGNED_IN_USERS,
)
def get_data_freshness(
    actor: CurrentUserDep,
    scope: ScopeDep,
    db: DbSession,
    settings: Annotated[Settings, Depends(get_settings)],
) -> DataFreshness:
    return build_freshness(db, actor, scope, settings, _utc_now())


Month = Annotated[
    str | None,
    Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$", description="YYYY-MM for the finished-call figures; default this month."),
]


@router.get(
    "/service-manager",
    summary="Service manager view: open-call problems and the month's finished calls, by branch and by engineer, "
    "worst first, with the problem calls",
    # Managers and team leads: the calls follow the call register's rules (all, or the team's plus unassigned).
    dependencies=[Depends(require_permission(CAN_VIEW_ALL_CALLS, CAN_VIEW_TEAM_CALLS))],
)
def get_service_manager(
    actor: CurrentUserDep, scope: ScopeDep, db: DbSession, month: Month = None
) -> ServiceManagerView:
    return build_service_manager(db, actor, scope, _utc_now(), month)
