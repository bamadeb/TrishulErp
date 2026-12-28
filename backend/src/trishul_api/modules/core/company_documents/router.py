"""Company documents and document types (Assets & Compliance > Company documents). Files go through /core/documents
with entityType core.company_document."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Response

from trishul_api.auth import CurrentUserDep, DbSession, require_permission
from trishul_api.common.concurrency import if_match_row_version
from trishul_api.common.errors import CONCURRENCY_RESPONSES, NOT_FOUND_RESPONSE
from trishul_api.common.schemas import Page
from trishul_api.modules.core.company_documents import documents  # noqa: F401  (registers the document target)
from trishul_api.modules.core.company_documents.schemas import (
    CompanyDocumentDetail,
    CompanyDocumentFormOptions,
    CompanyDocumentIn,
    CompanyDocumentListItem,
    CompanyDocumentQuery,
    CompanyDocumentRemoved,
    CompanyDocumentRenewal,
    CompanyDocumentUpdate,
    DocumentTypeIn,
    DocumentTypeOut,
)
from trishul_api.modules.core.company_documents.service import MANAGE, VIEW, CompanyDocumentService

router = APIRouter(prefix="/core", tags=["company documents"])

CAN_VIEW = Depends(require_permission(*VIEW))
CAN_MANAGE = Depends(require_permission(MANAGE))

DocumentId = Annotated[int, Path(alias="documentId", gt=0)]
TypeId = Annotated[int, Path(alias="documentTypeId", gt=0)]
Match = Annotated[bytes, Depends(if_match_row_version)]


def get_service(db: DbSession, user: CurrentUserDep) -> CompanyDocumentService:
    return CompanyDocumentService(db, user)


Service = Annotated[CompanyDocumentService, Depends(get_service)]


# ---------------------------------------------------------------- document types
@router.get("/document-types", summary="Kinds of company document", dependencies=[CAN_VIEW])
def list_document_types(
    service: Service,
    include_inactive: Annotated[bool, Query(alias="includeInactive")] = False,
) -> list[DocumentTypeOut]:
    return service.types(include_inactive)


@router.post("/document-types", summary="Add a kind of company document", status_code=201, dependencies=[CAN_MANAGE])
def create_document_type(data: DocumentTypeIn, service: Service, response: Response) -> DocumentTypeOut:
    created = service.create_type(data)
    response.headers["Location"] = f"document-types/{created.id}"
    return created


@router.put(
    "/document-types/{documentTypeId}",
    summary="Change a kind of company document, or stop using it",
    dependencies=[CAN_MANAGE],
    responses={**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES},
)
def update_document_type(
    type_id: TypeId, data: DocumentTypeIn, service: Service, row_version: Match
) -> DocumentTypeOut:
    return service.update_type(type_id, row_version, data)


# ---------------------------------------------------------------- documents
@router.get(
    "/company-documents",
    summary="The company document register: filtered, with each document's status from today's date",
    dependencies=[CAN_VIEW],
)
def list_company_documents(
    query: Annotated[CompanyDocumentQuery, Query()], service: Service
) -> Page[CompanyDocumentListItem]:
    return service.search(query)


# Declared before /company-documents/{documentId} so "form-options" is not parsed as an id.
@router.get(
    "/company-documents/form-options",
    summary="Dropdown values for the document register and form",
    dependencies=[CAN_VIEW],
)
def get_company_document_form_options(service: Service) -> CompanyDocumentFormOptions:
    return service.form_options()


@router.get(
    "/company-documents/{documentId}",
    summary="One company document with its renewal history",
    dependencies=[CAN_VIEW],
    responses=NOT_FOUND_RESPONSE,
)
def get_company_document(document_id: DocumentId, service: Service) -> CompanyDocumentDetail:
    return service.get(document_id)


@router.post("/company-documents", summary="Add a company document", status_code=201, dependencies=[CAN_MANAGE])
def create_company_document(data: CompanyDocumentIn, service: Service, response: Response) -> CompanyDocumentDetail:
    created = service.create(data)
    response.headers["Location"] = f"company-documents/{created.id}"
    return created


@router.put(
    "/company-documents/{documentId}",
    summary="Correct a company document",
    dependencies=[CAN_MANAGE],
    responses={**NOT_FOUND_RESPONSE, **CONCURRENCY_RESPONSES},
)
def update_company_document(
    document_id: DocumentId, data: CompanyDocumentUpdate, service: Service, row_version: Match
) -> CompanyDocumentDetail:
    return service.update(document_id, row_version, data)


@router.post(
    "/company-documents/{documentId}/renew",
    summary="Renew a document: add its new version; the old one becomes Superseded",
    dependencies=[CAN_MANAGE],
    responses=NOT_FOUND_RESPONSE,
)
def renew_company_document(
    document_id: DocumentId, data: CompanyDocumentRenewal, service: Service
) -> CompanyDocumentDetail:
    return service.renew(document_id, data)


@router.post(
    "/company-documents/{documentId}/remove",
    summary="Remove a document entered by mistake (a renewal removed brings back the version it replaced)",
    dependencies=[CAN_MANAGE],
    responses=NOT_FOUND_RESPONSE,
)
def remove_company_document(document_id: DocumentId, service: Service) -> CompanyDocumentRemoved:
    return service.remove(document_id)
