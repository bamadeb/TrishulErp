import { HttpClient, HttpHeaders } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import {
  ApiClient,
  ApiConfiguration,
  PageSalaryStructureListItem,
  SalaryStructureDetail,
  SalaryStructureListItem,
  SalaryStructureSummary,
  SalaryStructureWrite,
  createSalaryStructure,
  getSalaryStructure,
  salaryStructureSummary,
  updateSalaryStructure,
  withRowVersion,
} from '@trishul/core-api';

export const SALARY_STRUCTURE_MANAGE = [
  'hr.salary_component.manage',
  'core.employee.manage',
] as const;

export type StructureAssignment = 'all' | 'assigned' | 'unassigned';

/** The generated write plus the optional template link. Existing saves omit both. */
export type SalaryStructureSave = SalaryStructureWrite & {
  salaryTemplateId?: number | null;
  applyTemplate?: boolean;
};

export interface SalaryStructureHistoryItem {
  structureId: number;
  effectiveFrom: string;
  effectiveTo: string | null;
  monthlyGross: string;
  annualCtc: string;
  approvalStatus: string;
  createdAt: string | null;
}

export interface SalaryStructureRow extends SalaryStructureListItem {
  grade?: string | null;
  approvalStatus?: string | null;
  salaryTemplateName?: string | null;
  displayStatus?: string;
}

export interface SalaryStructureView extends SalaryStructureDetail {
  salaryTemplateId?: number | null;
  salaryTemplateName?: string | null;
  designationId?: number | null;
  grade?: string | null;
  approvalStatus?: string | null;
  displayStatus?: string;
  workflowNote?: string | null;
  createdBy?: string | null;
  createdAt?: string | null;
  submittedBy?: string | null;
  submittedAt?: string | null;
  decidedBy?: string | null;
  decidedAt?: string | null;
  canDecide?: boolean;
  history?: SalaryStructureHistoryItem[];
}

export type SalaryWorkflowAction = 'submit' | 'approve' | 'reject' | 'return';

export interface SalaryStructureQuery {
  search: string;
  assignment: StructureAssignment;
  approval?: 'all' | 'pending';
  page: number;
  pageSize: number;
}

/** Employee salary structures. Lines use the salary components already saved. */
@Injectable({ providedIn: 'root' })
export class SalaryStructuresApi {
  private readonly api = inject(ApiClient);
  private readonly http = inject(HttpClient);
  private readonly config = inject(ApiConfiguration);

  summary(): Observable<SalaryStructureSummary> {
    return this.api.call(salaryStructureSummary);
  }

  list(query: SalaryStructureQuery): Observable<PageSalaryStructureListItem & { items: SalaryStructureRow[] }> {
    const search = query.search.trim();
    const params: Record<string, string | number> = {
      page: query.page,
      pageSize: query.pageSize,
      sort: 'employeeCode',
      assignment: query.assignment,
    };
    if (search) params['search'] = search;
    if (query.approval && query.approval !== 'all') params['approval'] = query.approval;
    return this.http.get<PageSalaryStructureListItem & { items: SalaryStructureRow[] }>(
      `${this.config.rootUrl}/hr/salary-structures`,
      { params },
    );
  }

  get(employeeId: number): Observable<SalaryStructureView> {
    return this.api.call(getSalaryStructure, { employeeId });
  }

  create(employeeId: number, body: SalaryStructureSave): Observable<SalaryStructureDetail> {
    return this.api.call(createSalaryStructure, { employeeId, body });
  }

  update(
    employeeId: number,
    rowVersion: string,
    body: SalaryStructureSave,
  ): Observable<SalaryStructureDetail> {
    return this.api.call(updateSalaryStructure, { employeeId, body }, withRowVersion(rowVersion));
  }

  workflow(
    employeeId: number,
    rowVersion: string,
    body: { action: SalaryWorkflowAction; note?: string | null },
  ): Observable<SalaryStructureView> {
    return this.http.post<SalaryStructureView>(
      `${this.config.rootUrl}/hr/salary-structures/${employeeId}/workflow`,
      body,
      { headers: new HttpHeaders({ 'If-Match': `"${rowVersion}"` }) },
    );
  }
}
