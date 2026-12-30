import { HttpClient, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import { ApiConfiguration } from '@trishul/core-api';

export const PERFORMANCE_ACCESS = [
  'hr.management.view',
  'hr.performance.view',
  'hr.performance.manage',
  'hr.performance.self',
  'hr.performance.review',
  'hr.performance.approve',
  'hr.performance.configure',
] as const;

@Injectable({ providedIn: 'root' })
export class PerformanceApi {
  private readonly http = inject(HttpClient);
  private readonly config = inject(ApiConfiguration);

  private url(path: string): string {
    return `${this.config.rootUrl}/hr/performance${path}`;
  }

  get(path: string, filters: Record<string, unknown> = {}): Observable<Record<string, unknown>> {
    let params = new HttpParams();
    for (const [key, value] of Object.entries(filters)) {
      if (value !== undefined && value !== null && value !== '') params = params.set(key, String(value));
    }
    return this.http.get<Record<string, unknown>>(this.url(path), { params });
  }

  post(path: string, body: Record<string, unknown> = {}): Observable<Record<string, unknown>> {
    return this.http.post<Record<string, unknown>>(this.url(path), body);
  }

  upload(path: string, file: File): Observable<Record<string, unknown>> {
    const body = new FormData();
    body.append('file', file, file.name);
    return this.http.post<Record<string, unknown>>(this.url(path), body);
  }

  file(path: string): Observable<Blob> {
    return this.http.get(this.url(path), { responseType: 'blob' });
  }

  pdf(memberId: number): Observable<Blob> {
    return this.http.get(this.url(`/employees/${memberId}/letter.pdf`), { responseType: 'blob' });
  }

  csv(filters: Record<string, unknown> = {}): Observable<Blob> {
    return this.export('csv', filters);
  }

  export(format: 'csv' | 'xlsx' | 'pdf', filters: Record<string, unknown> = {}): Observable<Blob> {
    let params = new HttpParams().set('format', format);
    for (const [key, value] of Object.entries(filters)) {
      if (value !== undefined && value !== null && value !== '') params = params.set(key, String(value));
    }
    return this.http.get(this.url('/reports/export'), { params, responseType: 'blob' });
  }
}
