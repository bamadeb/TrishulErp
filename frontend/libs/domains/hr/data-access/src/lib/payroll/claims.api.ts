import { HttpClient, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import { ApiConfiguration } from '@trishul/core-api';

export interface ClaimSlice {
  label: string;
  count: number;
  amount: string;
}

export interface ClaimTrendPoint {
  month: string;
  label: string;
  count: number;
  amount: string;
}

export interface ClaimDepartment {
  id: number;
  name: string;
}

export interface ClaimCategory {
  id: number;
  code: string;
  label: string;
}

export interface ClaimStage {
  label: string;
  state: 'done' | 'current' | 'upcoming' | string;
  when: string | null;
}

export interface ClaimDashboard {
  periodFrom: string;
  periodTo: string;
  totalClaims: number;
  pendingApproval: number;
  approvedAmount: string;
  paymentPending: string;
  paidAmount: string;
  statusSlices: ClaimSlice[];
  trend: ClaimTrendPoint[];
  categories: ClaimSlice[];
  departments: ClaimDepartment[];
  canConfigure: boolean;
  canRaise: boolean;
  progressClaimNo: string | null;
  progressCategory: string | null;
  progress: ClaimStage[];
}

export interface ClaimPolicy {
  periodFrom: string;
  periodTo: string;
  perClaimLimit: string | null;
  claimedInPeriod: string;
  remaining: string | null;
  categories: ClaimCategory[];
  note: string;
}

export interface ClaimRow {
  id: number;
  claimNo: string;
  employeeId: number;
  employeeCode: string;
  employeeName: string;
  department: string;
  category: string;
  categoryId: number;
  claimDate: string;
  expenseDate: string;
  amount: string;
  approvedAmount: string | null;
  status: string;
  pendingWith: string | null;
  paidVia: string | null;
  canView: boolean;
  canEdit: boolean;
  canApprove: boolean;
  canReject: boolean;
  canPay: boolean;
  canWithdraw: boolean;
  canClarify: boolean;
}

export interface ClaimHistoryItem {
  at: string;
  actor: string;
  fromStatus: string | null;
  toStatus: string;
  remarks: string;
}

export interface ClaimDetail extends ClaimRow {
  description: string;
  eligibleAmount: string;
  periodFrom: string | null;
  periodTo: string | null;
  designation: string;
  manager: string;
  policyNote: string;
  receiptName: string | null;
  receiptId: number | null;
  paymentReference: string | null;
  paymentDate: string | null;
  bankName: string | null;
  bankAccount: string | null;
  history: ClaimHistoryItem[];
  currentStep: string | null;
}

export interface ClaimPage {
  items: ClaimRow[];
  total: number;
  page: number;
  pageSize: number;
}

export interface ClaimListParams {
  period: string;
  page: number;
  pageSize: number;
  search?: string;
  status?: string;
  departmentId?: number | null;
  categoryId?: number | null;
  dateFrom?: string;
  dateTo?: string;
  sort?: string;
  audience?: 'mine' | 'team' | 'organization';
}

@Injectable({ providedIn: 'root' })
export class ClaimsApi {
  private readonly http = inject(HttpClient);
  private readonly config = inject(ApiConfiguration);

  dashboard(period: string, audience: 'mine' | 'team' | 'organization' = 'mine'): Observable<ClaimDashboard> {
    return this.http.get<ClaimDashboard>(`${this.root}/dashboard`, { params: { period, audience } });
  }

  policy(period: string): Observable<ClaimPolicy> {
    return this.http.get<ClaimPolicy>(`${this.root}/policy`, { params: { period } });
  }

  list(query: ClaimListParams): Observable<ClaimPage> {
    let params = new HttpParams().set('period', query.period).set('page', query.page).set('pageSize', query.pageSize);
    if (query.search) params = params.set('search', query.search);
    if (query.status) params = params.set('status', query.status);
    if (query.departmentId) params = params.set('departmentId', query.departmentId);
    if (query.categoryId) params = params.set('categoryId', query.categoryId);
    if (query.dateFrom) params = params.set('dateFrom', query.dateFrom);
    if (query.dateTo) params = params.set('dateTo', query.dateTo);
    if (query.sort) params = params.set('sort', query.sort);
    params = params.set('audience', query.audience ?? 'mine');
    return this.http.get<ClaimPage>(this.root, { params });
  }

  detail(id: number): Observable<ClaimDetail> {
    return this.http.get<ClaimDetail>(`${this.root}/${id}`);
  }

  raise(body: FormData): Observable<ClaimDetail> {
    return this.http.post<ClaimDetail>(this.root, body);
  }

  update(id: number, body: Record<string, string | number>): Observable<ClaimDetail> {
    return this.http.put<ClaimDetail>(`${this.root}/${id}`, body);
  }

  decide(id: number, approved: boolean, remarks: string, clarification = false): Observable<ClaimDetail> {
    return this.http.post<ClaimDetail>(`${this.root}/${id}/decision`, { remarks }, { params: { approved, clarification } });
  }

  withdraw(id: number): Observable<ClaimDetail> {
    return this.http.post<ClaimDetail>(`${this.root}/${id}/withdraw`, {});
  }

  pay(id: number, method: string, reference: string, paidOn: string): Observable<ClaimDetail> {
    return this.http.post<ClaimDetail>(`${this.root}/${id}/pay`, { method, reference, paidOn });
  }

  payMany(claimIds: number[], method: string, reference: string, paidOn: string): Observable<{ paid: number; claimNos: string[] }> {
    return this.http.post<{ paid: number; claimNos: string[] }>(`${this.root}/payments`, { claimIds, method, reference, paidOn });
  }

  addCategory(code: string, label: string): Observable<ClaimCategory[]> {
    return this.http.post<ClaimCategory[]>(`${this.root}/categories`, { code, label });
  }

  receipt(id: number): Observable<Blob> {
    return this.http.get(`${this.root}/${id}/receipt`, { responseType: 'blob' });
  }

  private get root(): string {
    return `${this.config.rootUrl}/hr/expense-claims`;
  }
}
