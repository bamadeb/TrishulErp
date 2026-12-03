import { HttpClient, HttpHeaders } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import { ApiConfiguration } from '@trishul/core-api';

export type BankStatus =
  | 'Pending Initiation'
  | 'Pending Employee Action'
  | 'Draft'
  | 'To Be Reviewed'
  | 'Returned for Correction'
  | 'Approved'
  | 'Rejected';

export interface BankMine {
  employeeId: number;
  employeeCode: string;
  fullName: string;
  department: string | null;
  designation: string | null;
  status: BankStatus;
  accountHolderName: string | null;
  bankName: string | null;
  bankBranch: string | null;
  accountNumber: string | null;
  ifsc: string | null;
  accountType: string | null;
  remarks: string | null;
  proofFileName: string | null;
  payrollEligible: boolean;
  canEdit: boolean;
  testData: boolean;
  rowVersion: string | null;
}

export interface BankWrite {
  accountHolderName: string;
  bankName: string;
  bankBranch: string;
  accountNumber: string;
  confirmAccountNumber: string;
  ifsc: string;
  accountType: 'Savings' | 'Current' | 'Salary';
  confirmed: boolean;
}

export interface BankSummary {
  employees: number;
  pendingInitiation: number;
  pendingEmployeeAction: number;
  toBeReviewed: number;
  approved: number;
  rejected: number;
}

export interface BankListItem {
  employeeId: number;
  employeeCode: string;
  fullName: string;
  department: string | null;
  designation: string | null;
  bankName: string | null;
  accountNumberMasked: string | null;
  ifsc: string | null;
  accountType: string | null;
  submittedAt: string | null;
  status: BankStatus;
  testData: boolean;
}

export interface BankReview {
  employeeId: number;
  employeeCode: string;
  fullName: string;
  department: string | null;
  designation: string | null;
  status: BankStatus;
  accountHolderName: string | null;
  bankName: string | null;
  bankBranch: string | null;
  accountNumberMasked: string | null;
  ifsc: string | null;
  accountType: string | null;
  remarks: string | null;
  proofFileName: string | null;
  submittedAt: string | null;
  payrollEligible: boolean;
  canDecide: boolean;
  testData: boolean;
}

@Injectable({ providedIn: 'root' })
export class BankDetailsApi {
  private readonly http = inject(HttpClient);
  private readonly config = inject(ApiConfiguration);

  mine(): Observable<BankMine> {
    return this.http.get<BankMine>(`${this.config.rootUrl}/hr/bank-details/me`);
  }

  save(body: BankWrite, rowVersion: string | null): Observable<BankMine> {
    return this.http.put<BankMine>(`${this.config.rootUrl}/hr/bank-details/me`, body, {
      headers: this.match(rowVersion),
    });
  }

  submit(body: BankWrite, rowVersion: string): Observable<BankMine> {
    return this.http.post<BankMine>(`${this.config.rootUrl}/hr/bank-details/me/submit`, body, {
      headers: this.match(rowVersion),
    });
  }

  upload(file: File): Observable<BankMine> {
    const body = new FormData();
    body.append('file', file, file.name);
    return this.http.post<BankMine>(`${this.config.rootUrl}/hr/bank-details/me/proof`, body);
  }

  summary(): Observable<BankSummary> {
    return this.http.get<BankSummary>(`${this.config.rootUrl}/hr/bank-details/summary`);
  }

  list(status: BankStatus | ''): Observable<{ items: BankListItem[]; total: number }> {
    const params: Record<string, string | number> = { page: 1, pageSize: 200 };
    if (status) params['status'] = status;
    return this.http.get<{ items: BankListItem[]; total: number }>(`${this.config.rootUrl}/hr/bank-details`, { params });
  }

  review(employeeId: number): Observable<BankReview> {
    return this.http.get<BankReview>(`${this.config.rootUrl}/hr/bank-details/${employeeId}`);
  }

  decide(employeeId: number, action: 'approve' | 'reject' | 'return', remarks: string): Observable<BankReview> {
    return this.http.post<BankReview>(`${this.config.rootUrl}/hr/bank-details/${employeeId}/decide`, {
      action,
      remarks: remarks.trim() || null,
    });
  }

  initiate(): Observable<BankSummary> {
    return this.http.post<BankSummary>(`${this.config.rootUrl}/hr/bank-details/initiate`, {});
  }

  remind(): Observable<{ queued: number }> {
    return this.http.post<{ queued: number }>(`${this.config.rootUrl}/hr/bank-details/remind`, {});
  }

  proof(employeeId: number): Observable<Blob> {
    return this.http.get(`${this.config.rootUrl}/hr/bank-details/${employeeId}/proof`, { responseType: 'blob' });
  }

  private match(rowVersion: string | null): HttpHeaders {
    return rowVersion ? new HttpHeaders({ 'If-Match': `"${rowVersion}"` }) : new HttpHeaders();
  }
}
