import { HttpClient, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import { ApiConfiguration } from '@trishul/core-api';

export type ExitReasonCode = 'Resigned' | 'Terminated' | 'Retired';
export type RehireStatus = 'Pending' | 'Approved' | 'Rejected';
export type RehireStage = 'HodApproval' | 'HrApproval' | 'Completed';

export interface FormerEmployeeCounts {
  total: number;
  resigned: number;
  terminated: number;
  retired: number;
}

export interface FormerEmployeeRow {
  id: number;
  employeeCode: string;
  fullName: string;
  departmentId: number | null;
  department: string | null;
  designationId: number | null;
  designation: string | null;
  dateOfJoining: string | null;
  lastWorkingDate: string | null;
  exitReason: string | null;
  rehireEligible: boolean;
  rehireStatus: string;
  status: string;
  rehireRequestId: number | null;
  exitHistoryId: number | null;
}

export interface FormerEmployeePage {
  items: FormerEmployeeRow[];
  total: number;
  page: number;
  pageSize: number;
  counts: FormerEmployeeCounts;
  departments: { id: number; name: string }[];
  exitYears: number[];
}

export interface ExitHistoryItem {
  id: number;
  eventType: string;
  effectiveDate: string;
  remarks: string | null;
  rehireEligible: boolean | null;
}

export interface FormerEmployeeDetail extends FormerEmployeeRow {
  exitRecordedOn: string | null;
  remarks: string | null;
  reportingManagerName: string | null;
  history: ExitHistoryItem[];
  documents: { id: number; fileName: string }[];
}

export interface ManagerChoice {
  id: number;
  employeeCode: string;
  fullName: string;
}

export interface DepartmentHod {
  departmentId: number;
  department: string;
  hodEmployeeId: number | null;
  hodEmployeeCode: string | null;
  hodName: string | null;
}

export interface RehireInitiate {
  proposedJoiningDate: string;
  departmentId: number;
  designationId: number;
  reportingManagerId: number | null;
  annualCtc: number;
  monthlyGross: number;
}

export interface RehireRequestRow {
  id: number;
  employeeId: number;
  employeeCode: string;
  fullName: string;
  previousExitReason: string | null;
  requestDate: string;
  proposedJoiningDate: string;
  department: string | null;
  designation: string | null;
  initiatedBy: string | null;
  status: RehireStatus;
  stage: RehireStage;
  departmentId: number;
  hodEmployeeId: number | null;
  hodName: string | null;
  hrApproverEmployeeId: number | null;
  hrApproverUserId: number | null;
  hrApproverName: string | null;
  pendingWith: string;
  pendingWithEmployeeId: number | null;
  pendingWithRole: 'HOD' | 'HR' | null;
  previousDepartment: string | null;
  canDecide: boolean;
  activated: boolean;
  annualCtc: string;
  monthlyGross: string;
}

export interface RehireApprovalItem {
  stage: 'HodApproval' | 'HrApproval';
  approverEmployeeId: number | null;
  approverUserId: number | null;
  approverName: string | null;
  approverRole: 'HOD' | 'HR';
  status: 'Waiting' | 'Pending' | 'Approved' | 'Rejected' | 'Cancelled';
  decidedAt: string | null;
  remarks: string | null;
}

export interface RehireRequestDetail extends RehireRequestRow {
  reportingManagerName: string | null;
  documents: { id: number; fileName: string }[];
  previousDepartment: string | null;
  previousDesignation: string | null;
  lastWorkingDate: string | null;
  hodRemarks: string | null;
  decisionRemarks: string | null;
  approvalHistory: RehireApprovalItem[];
}

export interface RehireRequestPage {
  items: RehireRequestRow[];
  total: number;
  page: number;
  pageSize: number;
}

export interface FormerEmployeeQuery {
  page: number;
  pageSize: number;
  sort?: string;
  search?: string;
  exitReason?: ExitReasonCode | '';
  departmentId?: number | null;
  exitYear?: number | null;
}

/** Former employees, exit history, and rehire requests. */
@Injectable({ providedIn: 'root' })
export class FormerEmployeesApi {
  private readonly http = inject(HttpClient);
  private readonly config = inject(ApiConfiguration);

  list(query: FormerEmployeeQuery): Observable<FormerEmployeePage> {
    let params = new HttpParams()
      .set('page', query.page)
      .set('pageSize', query.pageSize);
    if (query.sort) params = params.set('sort', query.sort);
    if (query.search) params = params.set('search', query.search);
    if (query.exitReason) params = params.set('exitReason', query.exitReason);
    if (query.departmentId) params = params.set('departmentId', query.departmentId);
    if (query.exitYear) params = params.set('exitYear', query.exitYear);
    return this.http.get<FormerEmployeePage>(`${this.config.rootUrl}/hr/former-employees`, { params });
  }

  detail(employeeId: number): Observable<FormerEmployeeDetail> {
    return this.http.get<FormerEmployeeDetail>(`${this.config.rootUrl}/hr/former-employees/${employeeId}`);
  }

  history(employeeId: number): Observable<ExitHistoryItem[]> {
    return this.http.get<ExitHistoryItem[]>(`${this.config.rootUrl}/hr/former-employees/${employeeId}/exit-history`);
  }

  managers(): Observable<ManagerChoice[]> {
    return this.http.get<ManagerChoice[]>(`${this.config.rootUrl}/hr/former-employees/managers`);
  }

  departmentHod(departmentId: number): Observable<DepartmentHod> {
    return this.http.get<DepartmentHod>(`${this.config.rootUrl}/hr/former-employees/departments/${departmentId}/hod`);
  }

  download(employeeId: number): Observable<Blob> {
    return this.http.get(`${this.config.rootUrl}/hr/former-employees/${employeeId}/details.csv`, {
      responseType: 'blob',
    });
  }

  initiate(employeeId: number, body: RehireInitiate): Observable<RehireRequestRow> {
    return this.http.post<RehireRequestRow>(`${this.config.rootUrl}/hr/former-employees/${employeeId}/rehire`, body);
  }

  requests(page: number, pageSize: number, status?: RehireStatus | '', search?: string): Observable<RehireRequestPage> {
    let params = new HttpParams().set('page', page).set('pageSize', pageSize);
    if (status) params = params.set('status', status);
    if (search) params = params.set('search', search);
    return this.http.get<RehireRequestPage>(`${this.config.rootUrl}/hr/rehire-requests`, { params });
  }

  requestDetail(requestId: number): Observable<RehireRequestDetail> {
    return this.http.get<RehireRequestDetail>(`${this.config.rootUrl}/hr/rehire-requests/${requestId}`);
  }

  approve(requestId: number, remarks: string | null): Observable<RehireRequestRow> {
    return this.http.post<RehireRequestRow>(`${this.config.rootUrl}/hr/rehire-requests/${requestId}/approve`, { remarks });
  }

  reject(requestId: number, remarks: string | null): Observable<RehireRequestRow> {
    return this.http.post<RehireRequestRow>(`${this.config.rootUrl}/hr/rehire-requests/${requestId}/reject`, { remarks });
  }
}
