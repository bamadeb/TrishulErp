import { HttpClient, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import { ApiConfiguration } from '@trishul/core-api';

export const TRANSFER_ACCESS = [
  'hr.transfer.view',
  'hr.transfer.manage',
  'hr.transfer.approve',
  'core.employee.manage',
  'hr.attendance.view.team',
] as const;

export type TransferType = 'Inter-Department' | 'Inter-Location' | 'Inter-Plant' | 'Inter-Company';
export type TransferDisplayStatus =
  | 'Draft'
  | 'Pending HOD'
  | 'HR Verification'
  | 'Approved'
  | 'Scheduled'
  | 'Completed'
  | 'Rejected';

export interface TransferEmployee {
  id: number;
  employeeCode: string;
  fullName: string;
  companyId: number;
  company: string | null;
  branchId: number;
  branch: string | null;
  departmentId: number | null;
  department: string | null;
  designationId: number | null;
  designation: string | null;
  reportingManagerId: number | null;
  reportingManager: string | null;
  dateOfJoining: string | null;
  status: string;
}

export interface TransferChoice {
  id: number;
  name: string;
  departmentId: number | null;
}

export interface TransferRow {
  id: number;
  transferNo: string;
  employeeId: number;
  employeeCode: string;
  employeeName: string;
  transferType: TransferType;
  fromDepartment: string | null;
  toDepartment: string | null;
  fromBranch: string | null;
  toBranch: string | null;
  fromDesignation: string | null;
  toDesignation: string | null;
  effectiveDate: string;
  status: string;
  stage: string;
  displayStatus: TransferDisplayStatus;
  requestedAt: string;
  orderNo: string | null;
  canDecide: boolean;
}

export interface TransferApprovalItem {
  stage: 'HodApproval' | 'HrApproval';
  approverEmployeeId: number | null;
  approverName: string | null;
  approverRole: 'HOD' | 'HR';
  status: string;
  decidedAt: string | null;
  remarks: string | null;
}

export interface TransferDetail extends TransferRow {
  fromCompanyId: number | null;
  toCompanyId: number | null;
  fromCompany: string | null;
  toCompany: string | null;
  fromBranchId: number | null;
  toBranchId: number | null;
  fromDepartmentId: number | null;
  toDepartmentId: number | null;
  fromDesignationId: number | null;
  toDesignationId: number | null;
  fromManagerId: number | null;
  toManagerId: number | null;
  fromManager: string | null;
  toManager: string | null;
  reason: string | null;
  remarks: string | null;
  decisionRemarks: string | null;
  initiatedBy: string | null;
  hodName: string | null;
  completedAt: string | null;
  employee: TransferEmployee;
  approvalHistory: TransferApprovalItem[];
}

export interface TransferPage {
  items: TransferRow[];
  total: number;
  page: number;
  pageSize: number;
  counts: Record<string, number>;
}

export interface TransferDashboard {
  financialYear: string;
  financialYears: string[];
  total: number;
  pending: number;
  approved: number;
  rejected: number;
  scheduled: number;
  completedThisMonth: number;
  trend: { month: string; requests: number; approved: number }[];
  byType: { name: string; count: number }[];
}

export interface TransferLookups {
  employees: TransferEmployee[];
  companies: TransferChoice[];
  branches: TransferChoice[];
  departments: TransferChoice[];
  designations: TransferChoice[];
  managers: TransferChoice[];
}

export interface TransferReport {
  total: number;
  byStatus: { name: string; count: number }[];
  byType: { name: string; count: number }[];
  byDepartment: { name: string; count: number }[];
  items: TransferRow[];
}

export interface TransferWrite {
  employeeId: number;
  transferType: TransferType;
  toCompanyId: number | null;
  toBranchId: number | null;
  toDepartmentId: number | null;
  toDesignationId: number | null;
  toManagerId: number | null;
  effectiveDate: string;
  reason: string | null;
  remarks: string | null;
  submit: boolean;
}

export interface TransferQuery {
  page?: number;
  pageSize?: number;
  search?: string;
  status?: string;
  transferType?: string;
  departmentId?: number | null;
  branchId?: number | null;
  financialYear?: string;
  fromDate?: string;
  toDate?: string;
  pendingOnly?: boolean;
  historyOnly?: boolean;
}

@Injectable({ providedIn: 'root' })
export class TransferApi {
  private readonly http = inject(HttpClient);
  private readonly config = inject(ApiConfiguration);

  dashboard(financialYear?: string): Observable<TransferDashboard> {
    let params = new HttpParams();
    if (financialYear) params = params.set('financialYear', financialYear);
    return this.http.get<TransferDashboard>(`${this.config.rootUrl}/hr/employee-transfers/dashboard`, { params });
  }

  lookups(): Observable<TransferLookups> {
    return this.http.get<TransferLookups>(`${this.config.rootUrl}/hr/employee-transfers/lookups`);
  }

  list(query: TransferQuery): Observable<TransferPage> {
    let params = new HttpParams().set('page', query.page ?? 1).set('pageSize', query.pageSize ?? 20);
    if (query.search) params = params.set('search', query.search);
    if (query.status) params = params.set('status', query.status);
    if (query.transferType) params = params.set('transferType', query.transferType);
    if (query.departmentId) params = params.set('departmentId', query.departmentId);
    if (query.branchId) params = params.set('branchId', query.branchId);
    if (query.financialYear) params = params.set('financialYear', query.financialYear);
    if (query.fromDate) params = params.set('fromDate', query.fromDate);
    if (query.toDate) params = params.set('toDate', query.toDate);
    if (query.pendingOnly) params = params.set('pendingOnly', true);
    if (query.historyOnly) params = params.set('historyOnly', true);
    return this.http.get<TransferPage>(`${this.config.rootUrl}/hr/employee-transfers`, { params });
  }

  get(transferId: number): Observable<TransferDetail> {
    return this.http.get<TransferDetail>(`${this.config.rootUrl}/hr/employee-transfers/${transferId}`);
  }

  create(body: TransferWrite): Observable<TransferDetail> {
    return this.http.post<TransferDetail>(`${this.config.rootUrl}/hr/employee-transfers`, body);
  }

  save(transferId: number, body: TransferWrite): Observable<TransferDetail> {
    return this.http.post<TransferDetail>(`${this.config.rootUrl}/hr/employee-transfers/${transferId}/save`, body);
  }

  approve(transferId: number, remarks: string | null): Observable<TransferDetail> {
    return this.http.post<TransferDetail>(`${this.config.rootUrl}/hr/employee-transfers/${transferId}/approve`, { remarks });
  }

  reject(transferId: number, remarks: string | null): Observable<TransferDetail> {
    return this.http.post<TransferDetail>(`${this.config.rootUrl}/hr/employee-transfers/${transferId}/reject`, { remarks });
  }

  sendBack(transferId: number, remarks: string | null): Observable<TransferDetail> {
    return this.http.post<TransferDetail>(`${this.config.rootUrl}/hr/employee-transfers/${transferId}/send-back`, { remarks });
  }

  report(query: TransferQuery): Observable<TransferReport> {
    let params = new HttpParams().set('page', 1).set('pageSize', 50);
    if (query.search) params = params.set('search', query.search);
    if (query.status) params = params.set('status', query.status);
    if (query.transferType) params = params.set('transferType', query.transferType);
    if (query.departmentId) params = params.set('departmentId', query.departmentId);
    if (query.fromDate) params = params.set('fromDate', query.fromDate);
    if (query.toDate) params = params.set('toDate', query.toDate);
    return this.http.get<TransferReport>(`${this.config.rootUrl}/hr/employee-transfers/reports`, { params });
  }

  orderPdf(transferId: number): Observable<Blob> {
    return this.http.get(`${this.config.rootUrl}/hr/employee-transfers/${transferId}/order`, { responseType: 'blob' });
  }
}
