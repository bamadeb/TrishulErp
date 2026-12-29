"""Document compliance (Assets & Compliance > Dashboard, Missing documents, Document rules)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Response

from trishul_api.auth import CurrentUserDep, DbSession, require_permission
from trishul_api.common.concurrency import if_match_row_version
from trishul_api.common.errors import CONCURRENCY_RESPONSES, NOT_FOUND_RESPONSE
from trishul_api.common.schemas import Page
from trishul_api.modules.core.company_documents.service import MANAGE as DOCUMENT_MANAGE
from trishul_api.modules.core.compliance.schemas import (
    ComplianceGap,
    ComplianceGapQuery,
    ComplianceSummary,
    DocumentRequirementIn,
    DocumentRequirementOut,
    ExemptionDecision,
    ExemptionOut,
    ExemptionQuery,
    ExemptionRequest,
)
from trishul_api.modules.core.compliance.service import CONFIGURE, VIEW, ComplianceService

router = APIRouter(prefix="/core", tags=["compliance"])

CAN_VIEW = Depends(require_permission(*VIEW))
CAN_CONFIGURE = Depends(require_permission(CONFIGURE))
CAN_REQUEST = Depends(require_permission(DOCUMENT_MANAGE))
CAN_WITHDRAW = Depends(require_permission(DOCUMENT_MANAGE, CONFIGURE))

RuleId = Annotated[int, Path(alias="documentRequirementId", gt=0)]
ExemptionId = Annotated[int, Path(alias="exemptionId", gt=0)]
Match = Annotated[bytes, Depends(if_match_row_version)]


def get_service(db: DbSession, user: CurrentUserDep) -> ComplianceService:
    return ComplianceService(db, user)


Service = Annotated[ComplianceService, Depends(get_service)]


# ---------------------------------------------------------------- rules
@router.get(
    "/document-requirements",
    summary="Document rules: which documents must exist where, with how many targets each covers today",
    dependencies=[CAN_VIEW],
)
def list_document_requirements(service: Service) -> list[DocumentRequirementOut]:
    return service.rules()


@router.post("/document-requirements", summary="Add a document rule", status_code=201, dependencies=[CAN_CONFIGURE])
def create_document_requirement(
    data: DocumentRequirementIn, service: Service, response: Response
) -> DocumentRequirementOut:
    created = service.create_rule(data)
    response.headers["Location"] = f"document-requirements/{created.id}"
    return created


@router.put(
    "/document-requirements/{documentRequirementId}",
    summary="Change a document rule, or stop using it",
    dependencies=[CAN_CONFIGURE],
    responses={**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES},
)
def update_document_requirement(
    rule_id: RuleId, data: DocumentRequirementIn, service: Service, row_version: Match
) -> DocumentRequirementOut:
    return service.update_rule(rule_id, row_version, data)


# ---------------------------------------------------------------- dashboard and gaps
@router.get(
    "/compliance/summary",
    summary="Compliance dashboard: documents available, due, expired and missing, by branch and group",
    dependencies=[CAN_VIEW],
)
def get_compliance_summary(service: Service) -> ComplianceSummary:
    return service.summary()


@router.get(
    "/compliance/gaps",
    summary="Missing documents: required documents not held, held only expired, or not yet valid",
    dependencies=[CAN_VIEW],
)
def list_compliance_gaps(query: Annotated[ComplianceGapQuery, Query()], service: Service) -> Page[ComplianceGap]:
    return service.gaps(query)


# ---------------------------------------------------------------- exemptions
@router.get(
    "/compliance/exemptions",
    summary="Exemptions: required documents marked not applicable, and requests waiting for a decision",
    dependencies=[CAN_VIEW],
)
def list_document_exemptions(query: Annotated[ExemptionQuery, Query()], service: Service) -> Page[ExemptionOut]:
    return service.exemptions(query)


@router.post(
    "/compliance/exemptions",
    summary="Ask for an exemption: a required document does not apply to one target",
    status_code=201,
    dependencies=[CAN_REQUEST],
)
def create_document_exemption(data: ExemptionRequest, service: Service, response: Response) -> ExemptionOut:
    created = service.request_exemption(data)
    response.headers["Location"] = f"compliance/exemptions/{created.id}"
    return created


@router.post(
    "/compliance/exemptions/{exemptionId}/approve",
    summary="Approve an exemption request",
    dependencies=[CAN_CONFIGURE],
    responses=NOT_FOUND_RESPONSE,
)
def approve_document_exemption(exemption_id: ExemptionId, data: ExemptionDecision, service: Service) -> ExemptionOut:
    return service.decide(exemption_id, True, data)


@router.post(
    "/compliance/exemptions/{exemptionId}/reject",
    summary="Reject an exemption request (say why)",
    dependencies=[CAN_CONFIGURE],
    responses=NOT_FOUND_RESPONSE,
)
def reject_document_exemption(exemption_id: ExemptionId, data: ExemptionDecision, service: Service) -> ExemptionOut:
    return service.decide(exemption_id, False, data)


@router.post(
    "/compliance/exemptions/{exemptionId}/withdraw",
    summary="Withdraw a pending request, or end an approved exemption",
    dependencies=[CAN_WITHDRAW],
    responses=NOT_FOUND_RESPONSE,
)
def withdraw_document_exemption(exemption_id: ExemptionId, service: Service) -> ExemptionOut:
    return service.withdraw(exemption_id)
