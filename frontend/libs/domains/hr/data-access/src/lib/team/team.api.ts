import { HttpClient, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import { ApiConfiguration } from '@trishul/core-api';
import { RehireRequestRow } from '../employees/former-employees.api';

export interface TeamOption {
  id: number;
  name: string;
}

export interface TeamKpis {
  totalEmployees: number;
  activeEmployees: number;
  departments: number;
  hods: number;
  managers: number;
  teams: number;
  withoutManager: number;
  withoutTeam: number;
  directReports: number;
  indirectReports: number;
  presentToday: number;
  absentToday: number;
  onLeave: number;
  missingPunches: number;
  pendingLeave: number;
  pendingRegularization: number;
}

export interface TeamOverview {
  scope: 'organization' | 'department' | 'reporting';
  roles: string[];
  kpis: TeamKpis;
  departments: { id: number; name: string; hod: string; total: number }[];
  managers: { id: number; name: string; department: string; direct: number; indirect: number; total: number }[];
  teams: { id: number; name: string; lead: string; department: string; total: number }[];
  unassigned: TeamOption[];
}

export interface TeamDirectoryItem {
  id: number;
  code: string;
  name: string;
  designation: string;
  department: string;
  departmentId: number | null;
  branch: string;
  branchId: number;
  manager: string;
  managerId: number | null;
  hod: string;
  teamLead: string;
  team: string;
  teamId: number | null;
  status: string;
  attendanceStatus: string;
}

export interface TeamDirectory {
  scope: string;
  roles: string[];
  total: number;
  page: number;
  pageSize: number;
  items: TeamDirectoryItem[];
  departments: TeamOption[];
  branches: TeamOption[];
  designations: TeamOption[];
  managers: TeamOption[];
  teams: TeamOption[];
}

export interface TeamEmployeeDetail {
  employee: TeamDirectoryItem;
  chain: { id: number; code: string; name: string; designation: string; department: string }[];
  directReports: { id: number; code: string; name: string; designation: string; department: string }[];
}

export interface TeamPendingItem {
  id: number;
  kind: string;
  employeeId: number;
  employeeCode: string;
  employeeName: string;
  department: string;
  designation: string;
  branch: string;
  subject: string;
  period: string;
  measure: string;
  reason: string | null;
  detail: string;
  status: string;
  submittedAt: string;
}

export interface RecruitmentApprovalRow {
  id: number;
  candidateNo: string;
  candidateName: string;
  jobTitle: string;
  requisitionNo: string;
  department: string;
  departmentId: number;
  branch: string;
  rating: string;
  recommendation: string;
  submittedAt: string;
  status: string;
  stage: string;
  canDecide: boolean;
}

export interface RecruitmentApprovalPage {
  total: number;
  pendingCount: number;
  page: number;
  pageSize: number;
  items: RecruitmentApprovalRow[];
  departments: TeamOption[];
}

export interface ReopeningApprovalRow {
  applicationId: number;
  candidateId: number;
  candidateNo: string;
  candidateName: string;
  jobTitle: string;
  department: string;
  branch: string;
  rejectedBy: string;
  rejectedAt: string | null;
  requestedBy: string;
  requestedAt: string;
  reason: string;
  status: string;
}

export interface ReopeningApprovalPage {
  total: number;
  items: ReopeningApprovalRow[];
}

export interface RecruitmentFeedbackItem {
  roundName: string;
  interviewerName: string;
  rating: string;
  recommendation: string;
  strengths: string | null;
  improvements: string | null;
}

export interface RecruitmentHistoryItem {
  action: string;
  actor: string;
  remarks: string | null;
  at: string;
}

export interface RecruitmentApprovalDetail {
  selectionId: number;
  canDecide: boolean;
  status: string;
  stage: string;
  hodName: string;
  hrOwner: string;
  recommendation: string;
  remarks: string | null;
  proposedSalary: string | null;
  proposedJoining: string | null;
  submittedBy: string;
  submittedAt: string;
  candidateNo: string;
  fullName: string;
  email: string | null;
  mobile: string | null;
  qualification: string | null;
  institution: string | null;
  totalExperience: string | null;
  noticePeriod: string | null;
  currentCtc: string | null;
  expectedCtc: string | null;
  availabilityDate: string | null;
  currentEmployer: string | null;
  currentDesignation: string | null;
  requisitionNo: string;
  jobTitle: string;
  department: string;
  branch: string;
  hiringManager: string;
  designation: string | null;
  feedback: RecruitmentFeedbackItem[];
  history: RecruitmentHistoryItem[];
}

export interface RehireTeamPage {
  total: number;
  items: RehireRequestRow[];
}

export interface TeamPending {
  leave: TeamPendingItem[];
  regularization: TeamPendingItem[];
  recruitment: RecruitmentApprovalPage;
  reopening: ReopeningApprovalPage;
  rehire: RehireTeamPage;
  asOf: string;
}

export interface RecruitmentQueueQuery {
  search?: string;
  departmentId?: number | null;
  status?: string;
  dateFrom?: string;
  dateTo?: string;
  page?: number;
  pageSize?: number;
}

export interface TeamDirectoryQuery {
  search?: string;
  departmentId?: number | null;
  branchId?: number | null;
  designationId?: number | null;
  managerId?: number | null;
  teamId?: number | null;
  status?: string;
  page?: number;
  pageSize?: number;
}

@Injectable({ providedIn: 'root' })
export class TeamApi {
  private readonly http = inject(HttpClient);
  private readonly config = inject(ApiConfiguration);

  overview(): Observable<TeamOverview> {
    return this.http.get<TeamOverview>(`${this.config.rootUrl}/hr/team/overview`);
  }

  directory(query: TeamDirectoryQuery): Observable<TeamDirectory> {
    let params = new HttpParams().set('page', String(query.page ?? 1)).set('pageSize', String(query.pageSize ?? 20));
    if (query.search?.trim()) params = params.set('search', query.search.trim());
    if (query.departmentId) params = params.set('departmentId', String(query.departmentId));
    if (query.branchId) params = params.set('branchId', String(query.branchId));
    if (query.designationId) params = params.set('designationId', String(query.designationId));
    if (query.managerId) params = params.set('managerId', String(query.managerId));
    if (query.teamId) params = params.set('teamId', String(query.teamId));
    if (query.status) params = params.set('status', query.status);
    return this.http.get<TeamDirectory>(`${this.config.rootUrl}/hr/team/directory`, { params });
  }

  employee(employeeId: number): Observable<TeamEmployeeDetail> {
    return this.http.get<TeamEmployeeDetail>(`${this.config.rootUrl}/hr/team/employees/${employeeId}`);
  }

  pending(query: RecruitmentQueueQuery = {}): Observable<TeamPending> {
    let params = new HttpParams().set('page', String(query.page ?? 1)).set('pageSize', String(query.pageSize ?? 10));
    if (query.search?.trim()) params = params.set('search', query.search.trim());
    if (query.departmentId) params = params.set('departmentId', String(query.departmentId));
    if (query.status) params = params.set('status', query.status);
    if (query.dateFrom) params = params.set('dateFrom', query.dateFrom);
    if (query.dateTo) params = params.set('dateTo', query.dateTo);
    return this.http.get<TeamPending>(`${this.config.rootUrl}/hr/team/pending`, { params });
  }

  recruitmentDetail(selectionId: number): Observable<RecruitmentApprovalDetail> {
    return this.http.get<RecruitmentApprovalDetail>(`${this.config.rootUrl}/hr/team/pending/recruitment/${selectionId}`);
  }

  decideRecruitment(selectionId: number, action: string, remarks: string): Observable<{ selectionId: number; status: string }> {
    return this.http.post<{ selectionId: number; status: string }>(`${this.config.rootUrl}/hr/team/pending/recruitment/${selectionId}/decision`, { action, remarks });
  }

  decideReopening(applicationId: number, action: 'Approved' | 'Rejected', remarks: string): Observable<{ applicationId: number; status: string; stage?: string | null }> {
    return this.http.post<{ applicationId: number; status: string; stage?: string | null }>(`${this.config.rootUrl}/hr/team/pending/reopening/${applicationId}/decision`, { action, remarks });
  }
}
