from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from trishul_api.auth import CurrentUserDep, DbSession, ScopeDep, require_permission
from trishul_api.common.concurrency import if_match_row_version
from trishul_api.common.errors import CONCURRENCY_RESPONSES, NOT_FOUND_RESPONSE
from trishul_api.modules.service.sla_rules.schemas import (
    SlaRuleCreate,
    SlaRuleFormOptions,
    SlaRuleItem,
    SlaRulePreview,
    SlaRulePreviewQuery,
    SlaRuleQuery,
    SlaRuleUpdate,
)
from trishul_api.modules.service.sla_rules.service import SlaRuleService

router = APIRouter(prefix="/svc", tags=["sla-rules"])

# Same permission as the other service settings (Admin by default; grant it to a service head on Roles).
CAN_MANAGE = Depends(require_permission("svc.config.manage"))

RuleId = Annotated[int, Path(alias="ruleId", gt=0)]
RowVersionDep = Annotated[bytes, Depends(if_match_row_version)]


@router.get("/sla-rules", summary="SLA rules of the company of the selected branch", dependencies=[CAN_MANAGE])
def list_sla_rules(
    query: Annotated[SlaRuleQuery, Query()], actor: CurrentUserDep, scope: ScopeDep, db: DbSession
) -> list[SlaRuleItem]:
    return SlaRuleService(db, actor).list(scope, query)


@router.get("/sla-rules/form-options", summary="Brands and call types for the SLA rule form", dependencies=[CAN_MANAGE])
def get_sla_rule_form_options(actor: CurrentUserDep, db: DbSession) -> SlaRuleFormOptions:
    return SlaRuleService(db, actor).form_options()


@router.get(
    "/sla-rules/preview",
    summary="Which SLA rule a call with this brand, call type and priority would get",
    dependencies=[CAN_MANAGE],
)
def preview_sla_rule(
    query: Annotated[SlaRulePreviewQuery, Query()], actor: CurrentUserDep, scope: ScopeDep, db: DbSession
) -> SlaRulePreview:
    return SlaRuleService(db, actor).preview(scope, query)


@router.post("/sla-rules", summary="Add an SLA rule", status_code=201, dependencies=[CAN_MANAGE])
def create_sla_rule(data: SlaRuleCreate, actor: CurrentUserDep, scope: ScopeDep, db: DbSession) -> SlaRuleItem:
    return SlaRuleService(db, actor).create(scope, data)


@router.put(
    "/sla-rules/{ruleId}",
    summary="Change an SLA rule (calls already logged keep their due time)",
    dependencies=[CAN_MANAGE],
    responses={**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES},
)
def update_sla_rule(
    rule_id: RuleId, data: SlaRuleUpdate, actor: CurrentUserDep, db: DbSession, row_version: RowVersionDep
) -> SlaRuleItem:
    return SlaRuleService(db, actor).update(rule_id, row_version, data)


@router.post(
    "/sla-rules/{ruleId}/deactivate",
    summary="Stop using an SLA rule",
    dependencies=[CAN_MANAGE],
    responses=NOT_FOUND_RESPONSE,
)
def deactivate_sla_rule(rule_id: RuleId, actor: CurrentUserDep, db: DbSession) -> SlaRuleItem:
    return SlaRuleService(db, actor).set_active(rule_id, False)


@router.post(
    "/sla-rules/{ruleId}/activate",
    summary="Use an SLA rule again",
    dependencies=[CAN_MANAGE],
    responses=NOT_FOUND_RESPONSE,
)
def activate_sla_rule(rule_id: RuleId, actor: CurrentUserDep, db: DbSession) -> SlaRuleItem:
    return SlaRuleService(db, actor).set_active(rule_id, True)
