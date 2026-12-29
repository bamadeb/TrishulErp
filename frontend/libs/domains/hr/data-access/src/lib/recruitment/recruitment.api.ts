import { HttpClient, HttpEvent, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import { ApiConfiguration, withoutErrorToast } from '@trishul/core-api';

export const RECRUITMENT_ACCESS = [
  'hr.recruitment.dashboard.view',
  'hr.manpower.view',
  'hr.manpower.manage',
  'hr.manpower.request.view',
  'hr.manpower.request.manage',
  'hr.job_requisition.view',
  'hr.job_requisition.manage',
  'hr.job_posting.view',
  'hr.job_posting.manage',
  'hr.candidate.view',
  'hr.candidate.manage',
  'hr.candidate.screen.view',
  'hr.candidate.screen.manage',
  'hr.interview.view',
  'hr.interview.manage',
  'hr.interview.feedback',
  'hr.selection.view',
  'hr.selection.manage',
  'hr.offer.view',
  'hr.offer.manage',
  'hr.background.view',
  'hr.background.manage',
  'hr.prejoining.view',
  'hr.prejoining.manage',
  'hr.onboarding.view',
  'hr.onboarding.manage',
  'hr.induction.view',
  'hr.induction.manage',
  'hr.recruitment.view',
  'hr.recruitment.create',
  'hr.recruitment.edit',
  'hr.recruitment.cancel',
  'hr.recruitment.submit',
  'hr.recruitment.approve',
  'hr.recruitment.reject',
  'hr.recruitment.assign',
  'hr.recruitment.export',
  'hr.recruitment.configure',
  'hr.recruitment.salary',
  'hr.recruitment.report.view',
  'hr.team.recruitment.view',
] as const;

export const RECRUITMENT_VIEW = 'hr.recruitment.view';
export const RECRUITMENT_CREATE = 'hr.recruitment.create';
export const RECRUITMENT_EDIT = 'hr.recruitment.edit';
export const RECRUITMENT_CONFIGURE = 'hr.recruitment.configure';
export const RECRUITMENT_SALARY = 'hr.recruitment.salary';

export interface RecruitmentList {
  items: Record<string, unknown>[];
  total?: number;
  counts?: Record<string, unknown>;
  openings?: Record<string, unknown>[];
  verifiers?: Record<string, unknown>[];
  summary?: Record<string, unknown>;
  ready?: Record<string, unknown>[];
  history?: Record<string, unknown>[];
  financialYears?: string[];
}

export interface RecruitmentFilters {
  search?: string;
  status?: string;
  departmentId?: string;
  branchId?: string;
  financialYear?: string;
  joiningMonth?: string;
  recruiterId?: number | '';
  period?: string;
  mine?: number;
  designationId?: number | '';
  requisitionId?: number | '';
  candidateId?: number | '';
  page?: number;
  pageSize?: number;
  dateFrom?: string;
  dateTo?: string;
  jobStatus?: string;
  jobSearch?: string;
  jobDepartment?: number | '';
  jobPage?: number;
}

@Injectable({ providedIn: 'root' })
export class RecruitmentApi {
  private readonly http = inject(HttpClient);
  private readonly config = inject(ApiConfiguration);

  private url(path: string): string {
    return `${this.config.rootUrl}/hr/recruitment${path}`;
  }

  lookups(): Observable<Record<string, unknown>> {
    return this.http.get<Record<string, unknown>>(this.url('/lookups'));
  }

  dashboard(filters: RecruitmentFilters = {}): Observable<Record<string, unknown>> {
    return this.http.get<Record<string, unknown>>(this.url('/dashboard'), { params: this.params(filters) });
  }

  list(path: string, filters: RecruitmentFilters = {}): Observable<RecruitmentList> {
    return this.http.get<RecruitmentList>(this.url(path), { params: this.params(filters) });
  }

  get(path: string): Observable<Record<string, unknown>> {
    return this.http.get<Record<string, unknown>>(this.url(path));
  }

  save(path: string, body: Record<string, unknown>, id?: number, quiet = false): Observable<Record<string, unknown>> {
    const options = quiet ? { context: withoutErrorToast() } : undefined;
    return id
      ? this.http.put<Record<string, unknown>>(this.url(`${path}/${id}`), body, options)
      : this.http.post<Record<string, unknown>>(this.url(path), body, options);
  }

  offerLetter(offerId: number): Observable<Blob> {
    return this.http.get(this.url(`/offers/${offerId}/letter`), { responseType: 'blob', context: withoutErrorToast() });
  }

  post(path: string, body: Record<string, unknown> = {}, quiet = false): Observable<Record<string, unknown>> {
    return this.http.post<Record<string, unknown>>(this.url(path), body, quiet ? { context: withoutErrorToast() } : undefined);
  }

  parseResume(file: File): Observable<HttpEvent<Record<string, unknown>>> {
    const body = new FormData();
    body.append('file', file);
    return this.http.post<Record<string, unknown>>(this.url('/parse-resume'), body, {
      reportProgress: true,
      observe: 'events',
      context: withoutErrorToast(),
    });
  }

  uploadDocument(candidateId: number, file: File, documentTypeId?: number): Observable<Record<string, unknown>> {
    const body = new FormData();
    body.append('file', file);
    if (documentTypeId) body.append('documentTypeId', String(documentTypeId));
    return this.http.post<Record<string, unknown>>(this.url(`/candidates/${candidateId}/documents`), body);
  }

  downloadDocument(documentId: number): Observable<Blob> {
    return this.http.get(this.url(`/documents/${documentId}`), { responseType: 'blob' });
  }

  export(code: string): Observable<Blob> {
    return this.http.get(this.url(`/reports/${code}/export`), { responseType: 'blob' });
  }

  private params(filters: RecruitmentFilters): HttpParams {
    let params = new HttpParams();
    for (const [key, value] of Object.entries(filters)) {
      if (value !== undefined && value !== '') params = params.set(key, String(value));
    }
    return params;
  }
}
