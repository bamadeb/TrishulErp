import { HttpClient, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import { ApiConfiguration } from '@trishul/core-api';

export const RECRUITMENT_ACCESS = [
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
] as const;

export const RECRUITMENT_VIEW = 'hr.recruitment.view';
export const RECRUITMENT_CREATE = 'hr.recruitment.create';
export const RECRUITMENT_EDIT = 'hr.recruitment.edit';
export const RECRUITMENT_CONFIGURE = 'hr.recruitment.configure';
export const RECRUITMENT_SALARY = 'hr.recruitment.salary';

export interface RecruitmentList {
  items: Record<string, unknown>[];
  total?: number;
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
  page?: number;
  pageSize?: number;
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

  save(path: string, body: Record<string, unknown>, id?: number): Observable<Record<string, unknown>> {
    return id
      ? this.http.put<Record<string, unknown>>(this.url(`${path}/${id}`), body)
      : this.http.post<Record<string, unknown>>(this.url(path), body);
  }

  post(path: string, body: Record<string, unknown> = {}): Observable<Record<string, unknown>> {
    return this.http.post<Record<string, unknown>>(this.url(path), body);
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
