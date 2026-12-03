import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import { ApiConfiguration, withoutErrorToast, withRowVersion } from '@trishul/core-api';

export interface ReportingPerson {
  id: number;
  code: string;
  name: string;
  designation: string;
  department: string;
  location: string;
  managerId: number | null;
  level: string;
  status: 'Active' | 'Inactive';
  /** Set when the live manager change starts after today. */
  managerEffectiveFrom?: string | null;
}

/** Team detail used when adding or removing members through the existing teams API. */
export interface ReportingTeamRecord {
  id: number;
  teamType: string;
  teamLeadEmployeeId: number;
  rowVersion: string;
  members: { employeeId: number }[];
}

/** A core.team row for the organization tree. memberIds are current members. */
export interface ReportingTeam {
  id: number;
  name: string;
  teamType: string;
  teamLeadEmployeeId: number;
  teamLeadName: string;
  leadManagerId: number | null;
  location: string;
  memberCount: number;
  memberIds: number[];
  status: 'Active' | 'Inactive';
}

export interface ReportingAssignmentWrite {
  employeeId: number;
  reportingManagerId: number;
  effectiveFrom: string;
  remarks: string | null;
  hrOverride?: boolean;
}

export interface ReportingAssignmentSaved {
  employeeId: number;
  previousManagerId: number | null;
  managerId: number | null;
  effectiveFrom: string;
  remarks: string | null;
  isHrOverride?: boolean;
}

export interface ReportingRemovalWrite {
  employeeId: number;
  effectiveFrom: string;
  remarks: string;
}

export interface ReportingHistoryItem {
  id: number;
  previousManagerId: number | null;
  previousManagerName: string | null;
  managerId: number | null;
  managerName: string | null;
  effectiveFrom: string;
  effectiveTo: string | null;
  remarks: string | null;
  isHrOverride?: boolean;
  changedBy: string | null;
  status: 'Active' | 'Closed';
  createdAt: string;
}

/** Live reporting employees and the save-assignment call. */
@Injectable({ providedIn: 'root' })
export class ReportingApi {
  private readonly http = inject(HttpClient);
  private readonly config = inject(ApiConfiguration);

  list(): Observable<ReportingPerson[]> {
    return this.http.get<ReportingPerson[]>(`${this.config.rootUrl}/hr/reporting/employees`);
  }

  teams(): Observable<ReportingTeam[]> {
    return this.http.get<ReportingTeam[]>(`${this.config.rootUrl}/hr/reporting/teams`);
  }

  history(employeeId: number): Observable<ReportingHistoryItem[]> {
    return this.http.get<ReportingHistoryItem[]>(`${this.config.rootUrl}/hr/reporting/employees/${employeeId}/history`);
  }

  /** Writes core.employee.reporting_manager_id and the assignment history. */
  assign(body: ReportingAssignmentWrite): Observable<ReportingAssignmentSaved> {
    return this.http.post<ReportingAssignmentSaved>(
      `${this.config.rootUrl}/hr/reporting/assignments`,
      body,
      { context: withoutErrorToast() },
    );
  }

  /** Existing team record, including the current member list and row version. */
  team(teamId: number): Observable<ReportingTeamRecord> {
    return this.http.get<ReportingTeamRecord>(`${this.config.rootUrl}/core/teams/${teamId}`);
  }

  /** Adds one membership. Other teams this employee belongs to stay. */
  addMember(teamId: number, employeeId: number): Observable<ReportingTeamRecord> {
    return this.http.post<ReportingTeamRecord>(
      `${this.config.rootUrl}/core/teams/${teamId}/members`,
      { employeeId },
      { context: withoutErrorToast() },
    );
  }

  /** Ends the source membership and starts the destination one in one transaction. */
  transferMember(sourceTeamId: number, employeeId: number, destinationTeamId: number): Observable<ReportingTeamRecord> {
    return this.http.post<ReportingTeamRecord>(
      `${this.config.rootUrl}/core/teams/${sourceTeamId}/members/${employeeId}/transfer`,
      { destinationTeamId },
      { context: withoutErrorToast() },
    );
  }

  membershipHistory(employeeId: number): Observable<{ teamName: string; role: string; fromDate: string; toDate: string | null; status: 'Active' | 'Closed' }[]> {
    return this.http.get<{ teamName: string; role: string; fromDate: string; toDate: string | null; status: 'Active' | 'Closed' }[]>(
      `${this.config.rootUrl}/core/teams/memberships`,
      { params: { employeeId: String(employeeId) }, context: withoutErrorToast() },
    );
  }

  /** Replaces the team's member list. The lead is not a member. */
  setTeamMembers(teamId: number, rowVersion: string, memberIds: number[]): Observable<ReportingTeamRecord> {
    return this.updateTeam(teamId, rowVersion, { memberEmployeeIds: memberIds });
  }

  /** Updates the lead and/or the full member list through the existing teams API. */
  updateTeam(
    teamId: number,
    rowVersion: string,
    body: { memberEmployeeIds?: number[]; teamLeadEmployeeId?: number },
  ): Observable<ReportingTeamRecord> {
    return this.http.patch<ReportingTeamRecord>(`${this.config.rootUrl}/core/teams/${teamId}`, body, {
      context: withoutErrorToast(withRowVersion(rowVersion)),
    });
  }

  /** Clears the live manager and keeps the closed assignment in history. */
  remove(body: ReportingRemovalWrite): Observable<ReportingAssignmentSaved> {
    return this.http.post<ReportingAssignmentSaved>(`${this.config.rootUrl}/hr/reporting/removals`, body, {
      context: withoutErrorToast(),
    });
  }
}
