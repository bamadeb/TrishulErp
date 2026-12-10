import { HttpClient, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import { ApiConfiguration } from '@trishul/core-api';

export type AwardAudience = 'hr' | 'team' | 'hod' | 'committee' | 'mine';

export interface AwardCategory {
  id: number;
  code: string;
  name: string;
  description: string;
  frequency: string;
  nominations: number;
  isActive: boolean;
}

export interface AwardPolicy {
  version: number;
  workflow: string;
  allowManager: boolean;
  allowHod: boolean;
  allowHr: boolean;
  allowEmployee: boolean;
  evidenceRequired: boolean;
  effectiveOn: string | null;
}

export interface AwardRow {
  id: number;
  nominationNo: string;
  employeeId: number;
  employeeCode: string;
  employeeName: string;
  department: string;
  designation: string;
  category: string;
  frequency: string;
  periodLabel: string;
  fiscalYear: string;
  achievementTitle: string;
  source: string;
  nominatedBy: string;
  nominatedOn: string;
  status: string;
  currentStep: string;
  canReview: boolean;
  pendingWith: string;
  dueOn: string | null;
}

export interface AwardVote {
  employeeName: string;
  role: string;
  decision: string;
  decidedOn: string | null;
  remarks: string;
}

export interface AwardDetail extends AwardRow {
  achievement: string;
  impact: string;
  evidenceNote: string;
  certificateNo: string | null;
  certificateIssuedOn: string | null;
  decisionNote: string | null;
  documentName: string | null;
  history: { at: string; actor: string; toStatus: string; remarks: string }[];
  policyNote: string;
  committeeName: string;
  decisionRule: string;
  votes: AwardVote[];
}

export interface AwardDashboard {
  fiscalYear: string;
  total: number;
  pending: number;
  approved: number;
  conferred: number;
  previousTotal: number;
  categories: AwardCategory[];
  recent: AwardRow[];
  winners: { id: number; employeeName: string; employeeCode: string; department: string; category: string; periodLabel: string; fiscalYear: string }[];
  policy: AwardPolicy;
}

export interface AwardPerson {
  id: number;
  employeeCode: string;
  employeeName: string;
  department: string;
  designation: string;
  roles: string;
}

export interface AwardNotice {
  id: number;
  nominationId: number;
  scope: string;
  title: string;
  body: string;
  employeeName: string;
  department: string;
  category: string;
  periodLabel: string;
  publishedOn: string;
  expiresOn: string | null;
}

export interface AwardNewsletter {
  id: number;
  title: string;
  body: string;
  employeeName: string;
  category: string;
  periodLabel: string;
  publishedOn: string;
}

export interface CommitteeMember {
  id: number;
  employeeId: number;
  employeeCode: string;
  employeeName: string;
  department: string;
  designation: string;
  email: string;
  role: string;
  canVote: boolean;
  startOn: string;
  endOn: string | null;
  status: string;
}

export interface Committee {
  id: number;
  code: string;
  name: string;
  description: string;
  purpose: string;
  effectiveFrom: string;
  effectiveTo: string | null;
  status: string;
  decisionRule: string;
  outcome: string;
  quorum: number | null;
  minApprovals: number | null;
  deadlineDays: number | null;
  allowAbstain: boolean;
  tieBreak: string;
  reminderDays: number | null;
  escalateDays: number | null;
  members: number;
  chairperson: string;
  categories: string[];
  memberRows: CommitteeMember[];
}

export interface CommitteeWrite {
  code: string;
  name: string;
  description: string;
  purpose: string;
  effectiveFrom: string;
  effectiveTo: string | null;
  decisionRule: string;
  outcome: string;
  quorum: number | null;
  minApprovals: number | null;
  deadlineDays: number | null;
  allowAbstain: boolean;
  tieBreak: string;
  reminderDays: number | null;
  escalateDays: number | null;
  categoryIds: number[];
  fiscalYear: string;
}

@Injectable({ providedIn: 'root' })
export class AwardsApi {
  private readonly http = inject(HttpClient);
  private readonly config = inject(ApiConfiguration);

  dashboard(audience: AwardAudience, fiscalYear: string): Observable<AwardDashboard> {
    return this.http.get<AwardDashboard>(`${this.root}/dashboard`, { params: { audience, fiscalYear } });
  }

  list(audience: AwardAudience, tab: string, fiscalYear: string, search: string, page: number): Observable<{ items: AwardRow[]; total: number }> {
    let params = new HttpParams().set('audience', audience).set('tab', tab).set('fiscalYear', fiscalYear).set('page', page).set('pageSize', 10);
    if (search) params = params.set('search', search);
    return this.http.get<{ items: AwardRow[]; total: number }>(this.root, { params });
  }

  people(audience: AwardAudience): Observable<AwardPerson[]> {
    return this.http.get<AwardPerson[]>(`${this.root}/people`, { params: { audience } });
  }

  detail(id: number): Observable<AwardDetail> {
    return this.http.get<AwardDetail>(`${this.root}/${id}`);
  }

  submit(body: FormData): Observable<AwardDetail> {
    return this.http.post<AwardDetail>(this.root, body);
  }

  review(id: number, action: string, remarks: string): Observable<AwardDetail> {
    return this.http.post<AwardDetail>(`${this.root}/${id}/review`, { action, remarks });
  }

  vote(id: number, decision: string, remarks: string): Observable<AwardDetail> {
    return this.http.post<AwardDetail>(`${this.root}/${id}/vote`, { decision, remarks });
  }

  committees(): Observable<Committee[]> {
    return this.http.get<Committee[]>(`${this.root}/committees`);
  }

  saveCommittee(body: CommitteeWrite, id?: number): Observable<Committee> {
    return id
      ? this.http.put<Committee>(`${this.root}/committees/${id}`, body)
      : this.http.post<Committee>(`${this.root}/committees`, body);
  }

  committeeStatus(id: number, active: boolean): Observable<Committee> {
    return this.http.post<Committee>(`${this.root}/committees/${id}/status`, null, { params: { active } });
  }

  addCommitteeMember(id: number, body: { employeeId: number; role: string; canVote: boolean; startOn: string }): Observable<Committee> {
    return this.http.post<Committee>(`${this.root}/committees/${id}/members`, body);
  }

  endCommitteeMember(id: number, memberId: number, reason: string, replacementId: number | null): Observable<Committee> {
    return this.http.post<Committee>(`${this.root}/committees/${id}/members/${memberId}/end`, { reason, replacementId });
  }

  notices(audience: AwardAudience): Observable<AwardNotice[]> {
    return this.http.get<AwardNotice[]>(`${this.root}/notices`, { params: { audience } });
  }

  publishNotice(id: number, body: { scope: string; title: string; body: string; publishedOn: string }): Observable<AwardNotice> {
    return this.http.post<AwardNotice>(`${this.root}/${id}/notices`, body);
  }

  newsletters(): Observable<AwardNewsletter[]> {
    return this.http.get<AwardNewsletter[]>(`${this.root}/newsletters`);
  }

  publishNewsletter(id: number, body: { title: string; body: string; publishedOn: string }): Observable<AwardNewsletter> {
    return this.http.post<AwardNewsletter>(`${this.root}/${id}/newsletters`, body);
  }

  report(kind: string, fiscalYear: string): Observable<{ title: string; rows: Record<string, string | number>[] }> {
    return this.http.get<{ title: string; rows: Record<string, string | number>[] }>(`${this.root}/reports`, { params: { kind, fiscalYear } });
  }

  savePolicy(body: AwardPolicy): Observable<AwardPolicy> {
    return this.http.put<AwardPolicy>(`${this.root}/policy`, body);
  }

  saveCategory(id: number, frequency: string, isActive: boolean): Observable<AwardCategory> {
    return this.http.put<AwardCategory>(`${this.root}/categories/${id}`, { frequency, isActive });
  }

  certificate(id: number): Observable<Blob> {
    return this.http.get(`${this.root}/${id}/certificate`, { responseType: 'blob' });
  }

  private get root(): string {
    return `${this.config.rootUrl}/hr/awards`;
  }
}
