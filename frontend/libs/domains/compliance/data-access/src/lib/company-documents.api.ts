import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import {
  ApiClient,
  CompanyDocumentDetail,
  CompanyDocumentFormOptions,
  CompanyDocumentIn,
  CompanyDocumentListItem,
  CompanyDocumentRemoved,
  CompanyDocumentRenewal,
  CompanyDocumentUpdate,
  DocumentTypeIn,
  DocumentTypeOut,
  PageCompanyDocumentListItem,
  createCompanyDocument,
  createDocumentType,
  getCompanyDocument,
  getCompanyDocumentFormOptions,
  listCompanyDocuments,
  listDocumentTypes,
  removeCompanyDocument,
  renewCompanyDocument,
  updateCompanyDocument,
  updateDocumentType,
  withRowVersion,
} from '@trishul/core-api';
import { CompanyDocumentQuery } from './company-documents.models';

/**
 * /core/company-documents and /core/document-types: the company document register (agreements, licences, policies,
 * sanction letters) with validity and renewals. Files go through the common document module
 * (entity core.company_document).
 */
@Injectable({ providedIn: 'root' })
export class CompanyDocumentApi {
  private readonly api = inject(ApiClient);

  list(query: CompanyDocumentQuery): Observable<PageCompanyDocumentListItem> {
    return this.api.call(listCompanyDocuments, query);
  }

  get(documentId: number): Observable<CompanyDocumentDetail> {
    return this.api.call(getCompanyDocument, { documentId });
  }

  options(): Observable<CompanyDocumentFormOptions> {
    return this.api.call(getCompanyDocumentFormOptions);
  }

  create(body: CompanyDocumentIn): Observable<CompanyDocumentDetail> {
    return this.api.call(createCompanyDocument, { body });
  }

  /** rowVersion comes with the document; a newer change by someone else gives 409. */
  update(
    document: CompanyDocumentDetail | CompanyDocumentListItem,
    body: CompanyDocumentUpdate,
  ): Observable<CompanyDocumentDetail> {
    return this.api.call(
      updateCompanyDocument,
      { documentId: document.id, body },
      withRowVersion(document.rowVersion),
    );
  }

  /** The new version of a document; the old one becomes Superseded. */
  renew(
    documentId: number,
    body: CompanyDocumentRenewal,
  ): Observable<CompanyDocumentDetail> {
    return this.api.call(renewCompanyDocument, { documentId, body });
  }

  /** A document entered by mistake; says which earlier version became current again, if any. */
  remove(documentId: number): Observable<CompanyDocumentRemoved> {
    return this.api.call(removeCompanyDocument, { documentId });
  }

  types(includeInactive = false): Observable<DocumentTypeOut[]> {
    return this.api.call(listDocumentTypes, { includeInactive });
  }

  createType(body: DocumentTypeIn): Observable<DocumentTypeOut> {
    return this.api.call(createDocumentType, { body });
  }

  updateType(
    type: DocumentTypeOut,
    body: DocumentTypeIn,
  ): Observable<DocumentTypeOut> {
    return this.api.call(
      updateDocumentType,
      { documentTypeId: type.id, body },
      withRowVersion(type.rowVersion),
    );
  }
}
