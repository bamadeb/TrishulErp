import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import {
  ApiClient,
  ComplianceSummary,
  DocumentRequirementIn,
  DocumentRequirementOut,
  ExemptionOut,
  ExemptionRequest,
  PageComplianceGap,
  PageExemptionOut,
  approveDocumentExemption,
  createDocumentExemption,
  createDocumentRequirement,
  getComplianceSummary,
  listComplianceGaps,
  listDocumentExemptions,
  listDocumentRequirements,
  rejectDocumentExemption,
  updateDocumentRequirement,
  withRowVersion,
  withdrawDocumentExemption,
} from '@trishul/core-api';
import { ComplianceGapQuery, ExemptionQuery } from './compliance.models';

/**
 * /core/document-requirements and /core/compliance: the rules that say which documents must exist, the missing
 * documents they reveal, the dashboard, and exemptions ("not applicable here").
 */
@Injectable({ providedIn: 'root' })
export class ComplianceApi {
  private readonly api = inject(ApiClient);

  summary(): Observable<ComplianceSummary> {
    return this.api.call(getComplianceSummary);
  }

  gaps(query: ComplianceGapQuery): Observable<PageComplianceGap> {
    return this.api.call(listComplianceGaps, query);
  }

  rules(): Observable<DocumentRequirementOut[]> {
    return this.api.call(listDocumentRequirements);
  }

  createRule(body: DocumentRequirementIn): Observable<DocumentRequirementOut> {
    return this.api.call(createDocumentRequirement, { body });
  }

  updateRule(
    rule: DocumentRequirementOut,
    body: DocumentRequirementIn,
  ): Observable<DocumentRequirementOut> {
    return this.api.call(
      updateDocumentRequirement,
      { documentRequirementId: rule.id, body },
      withRowVersion(rule.rowVersion),
    );
  }

  exemptions(query: ExemptionQuery): Observable<PageExemptionOut> {
    return this.api.call(listDocumentExemptions, query);
  }

  requestExemption(body: ExemptionRequest): Observable<ExemptionOut> {
    return this.api.call(createDocumentExemption, { body });
  }

  approve(exemptionId: number, note: string | null): Observable<ExemptionOut> {
    return this.api.call(approveDocumentExemption, { exemptionId, body: { note } });
  }

  reject(exemptionId: number, note: string): Observable<ExemptionOut> {
    return this.api.call(rejectDocumentExemption, { exemptionId, body: { note } });
  }

  withdraw(exemptionId: number): Observable<ExemptionOut> {
    return this.api.call(withdrawDocumentExemption, { exemptionId });
  }
}
