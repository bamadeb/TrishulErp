import { HttpClient, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import { ApiConfiguration } from '@trishul/core-api';

export type LoanAudience = 'mine' | 'team' | 'committee' | 'finance';

export interface LoanDashboard {
  total: number;
  pending: number;
  forwarded: number;
  approved: number;
  rejected: number;
  purposes: string[];
}

export interface LoanPolicy {
  eligible: boolean;
  summary: string;
  checks: LoanCheck[];
  purposes: string[];
  maximumAmount: string;
  maxInstallments: number;
  illustrativeEmi: string;
  noticeDays: number;
  salaryAdvanceSummary: string;
  effectiveOn: string | null;
  updatedOn: string | null;
}

export interface LoanRow {
  id: number;
  applicationNo: string;
  employeeId: number;
  employeeCode: string;
  employeeName: string;
  department: string;
  requestType: string;
  purpose: string;
  amount: string;
  installments: number | null;
  requestDate: string;
  servicePeriod: string;
  previousClearance: string;
  status: string;
  canReview: boolean;
  canRecommend: boolean;
  canDecide: boolean;
  canDisburse: boolean;
}

export interface LoanCheck {
  label: string;
  result: string;
  detail: string;
}

export interface LoanInstallment {
  month: string;
  amount: string;
}

export interface LoanHistoryItem {
  at: string;
  actor: string;
  toStatus: string;
  remarks: string;
}

export interface LoanDetail extends LoanRow {
  designation: string;
  dateOfJoining: string | null;
  employmentType: string;
  payrollStatus: string;
  manager: string;
  hierarchy: string;
  neededOn: string | null;
  remarks: string;
  recommendation: string | null;
  recommendationNote: string | null;
  committeeNote: string | null;
  disbursementReference: string | null;
  disbursedOn: string | null;
  documentName: string | null;
  checks: LoanCheck[];
  schedule: LoanInstallment[];
  history: LoanHistoryItem[];
  policyNote: string;
}

export interface LoanPage {
  items: LoanRow[];
  total: number;
  page: number;
  pageSize: number;
}

export interface LoanListParams {
  audience: LoanAudience;
  tab: string;
  page: number;
  pageSize: number;
  search?: string;
  requestType?: string;
  purpose?: string;
  dateFrom?: string;
  dateTo?: string;
}

@Injectable({ providedIn: 'root' })
export class LoansApi {
  private readonly http = inject(HttpClient);
  private readonly config = inject(ApiConfiguration);

  dashboard(audience: LoanAudience): Observable<LoanDashboard> {
    return this.http.get<LoanDashboard>(`${this.root}/dashboard`, { params: { audience } });
  }

  policy(): Observable<LoanPolicy> {
    return this.http.get<LoanPolicy>(`${this.root}/policy`);
  }

  list(query: LoanListParams): Observable<LoanPage> {
    let params = new HttpParams()
      .set('audience', query.audience)
      .set('tab', query.tab)
      .set('page', query.page)
      .set('pageSize', query.pageSize);
    if (query.search) params = params.set('search', query.search);
    if (query.requestType) params = params.set('requestType', query.requestType);
    if (query.purpose) params = params.set('purpose', query.purpose);
    if (query.dateFrom) params = params.set('dateFrom', query.dateFrom);
    if (query.dateTo) params = params.set('dateTo', query.dateTo);
    return this.http.get<LoanPage>(this.root, { params });
  }

  detail(id: number): Observable<LoanDetail> {
    return this.http.get<LoanDetail>(`${this.root}/${id}`);
  }

  submit(body: FormData): Observable<LoanDetail> {
    return this.http.post<LoanDetail>(this.root, body);
  }

  recommend(id: number, recommendation: string, comments: string): Observable<LoanDetail> {
    return this.http.post<LoanDetail>(`${this.root}/${id}/recommendation`, { recommendation, comments });
  }

  recommendMany(applicationIds: number[], comments: string): Observable<{ forwarded: number; applicationNos: string[] }> {
    return this.http.post<{ forwarded: number; applicationNos: string[] }>(`${this.root}/recommendations`, { applicationIds, comments });
  }

  committee(id: number, approved: boolean, remarks: string): Observable<LoanDetail> {
    return this.http.post<LoanDetail>(`${this.root}/${id}/committee`, { approved, remarks });
  }

  disburse(id: number, reference: string, paidOn: string): Observable<LoanDetail> {
    return this.http.post<LoanDetail>(`${this.root}/${id}/disburse`, { reference, paidOn });
  }

  document(id: number): Observable<Blob> {
    return this.http.get(`${this.root}/${id}/document`, { responseType: 'blob' });
  }

  private get root(): string {
    return `${this.config.rootUrl}/hr/loans`;
  }
}
