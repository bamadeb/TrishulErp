import { HttpClient, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import { ApiConfiguration } from '@trishul/core-api';

export interface SeparationRow {
  id: number;
  employeeId: number;
  employeeCode: string;
  fullName: string;
  departmentName: string | null;
  designationName: string | null;
  separationType: string;
  resignationDate: string;
  lastWorkingDay: string;
  noticeDays: number;
  noticeWaiver: boolean;
  status: string;
  reason: string;
  managerName: string | null;
  employeeStatus: string;
  canDecide: boolean;
  dateOfJoining?: string | null;
}

export interface SeparationClearance {
  id: number;
  department: string;
  description: string;
  ownerName: string | null;
  dueDate: string | null;
  label: string;
  status: string;
  completedAt: string | null;
}

export interface SeparationSettlement {
  status: string;
  lastWorkingDay: string | null;
  salaryPayable: number;
  leaveEncashment: number;
  noticeRecovery: number;
  loanRecovery: number;
  assetRecovery: number;
  grossSettlement: number;
  totalDeductions: number;
  netPayable: number;
  paidOn: string | null;
}

export interface SeparationDetail extends SeparationRow {
  clearance: SeparationClearance[];
  settlement: SeparationSettlement | null;
  activity: { fromStatus: string | null; toStatus: string; remarks: string | null; changedAt: string; actorName: string | null }[];
  approvals: { approvalLevel: number; status: string; remarks: string | null; actedAt: string | null; approverName: string | null }[];
  documents: { id: number; fileName: string; attachmentId: number }[];
  accessNote?: string | null;
}

export interface SeparationList {
  items: SeparationRow[];
  departments: string[];
  openCount: number;
  processCount: number;
  approvalCount: number;
  completedCount: number;
}

@Injectable({ providedIn: 'root' })
export class SeparationApi {
  private readonly http = inject(HttpClient);
  private readonly config = inject(ApiConfiguration);

  private url(path = ''): string {
    return `${this.config.rootUrl}/hr/separation${path}`;
  }

  list(query: Record<string, string | number>): Observable<SeparationList> {
    let params = new HttpParams();
    Object.entries(query).forEach(([key, value]) => {
      if (value !== '' && value !== undefined && value !== null) params = params.set(key, String(value));
    });
    return this.http.get<SeparationList>(this.url(), { params });
  }

  detail(id: number): Observable<SeparationDetail> {
    return this.http.get<SeparationDetail>(this.url(`/${id}`));
  }

  submit(body: Record<string, unknown>): Observable<SeparationDetail> {
    return this.http.post<SeparationDetail>(this.url(), body);
  }

  update(id: number, body: Record<string, unknown>): Observable<SeparationDetail> {
    return this.http.put<SeparationDetail>(this.url(`/${id}`), body);
  }

  decide(id: number, body: Record<string, unknown>): Observable<SeparationDetail> {
    return this.http.post<SeparationDetail>(this.url(`/${id}/decision`), body);
  }

  withdraw(id: number, remarks: string): Observable<SeparationDetail> {
    return this.http.post<SeparationDetail>(this.url(`/${id}/withdraw`), { remarks });
  }

  remind(id: number): Observable<Record<string, unknown>> {
    return this.http.post<Record<string, unknown>>(this.url(`/${id}/remind`), {});
  }

  settle(id: number, action: string): Observable<SeparationDetail> {
    return this.http.post<SeparationDetail>(this.url(`/${id}/settlement`), { action });
  }

  complete(id: number): Observable<SeparationDetail> {
    return this.http.post<SeparationDetail>(this.url(`/${id}/complete`), {});
  }

  documentUrl(attachmentId: number): string {
    return `${this.config.rootUrl}/core/documents/${attachmentId}/content`;
  }

  clearance(taskId: number, status: string): Observable<Record<string, unknown>> {
    return this.http.post<Record<string, unknown>>(this.url(`/clearance/${taskId}`), { status });
  }
}
