import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import { ApiConfiguration } from '@trishul/core-api';

export type PayrollWorkflowState = 'completed' | 'pending' | 'blocked';
export type PayrollTaskKind = 'salary-approval' | 'payroll-approval' | 'bank-verification' | 'payroll-processing';

export interface PayrollWorkflowStep {
  key: string;
  label: string;
  state: PayrollWorkflowState;
  route: string;
}

export interface PayrollQueueTask {
  kind: PayrollTaskKind;
  title: string;
  employeeId: number | null;
  employeeCode: string | null;
  employeeName: string | null;
  designation: string | null;
  details: string;
  submittedAt: string | null;
  status: string;
  monthlyGross: string | null;
  annualCtc: string | null;
  rowVersion: string | null;
  runId: number | null;
  periodMonth: string | null;
  canDecide: boolean;
}

export interface PayrollMonthSummary {
  employees: number;
  includedInGross: number;
  monthlyGross: string;
  employeeDeductions: string;
  employerContributions: string;
  estimatedNetPay: string;
  annualCtc: string;
  payrollStatus: string;
  figuresFrom: 'payroll-run' | 'approved-structures';
}

export interface PayrollDashboard {
  period: string;
  employees: number;
  pendingSalaryApprovals: number;
  approvedStructures: number;
  payrollsInProgress: number;
  pendingPayments: number;
  attendanceLocked: boolean;
  fullAccess: boolean;
  accessLabel: string;
  summary: PayrollMonthSummary;
  workflow: PayrollWorkflowStep[];
  tasks: PayrollQueueTask[];
}

/** Live payroll dashboard. Counts are read from the API for the current month. */
@Injectable({ providedIn: 'root' })
export class PayrollDashboardApi {
  private readonly http = inject(HttpClient);
  private readonly config = inject(ApiConfiguration);

  load(): Observable<PayrollDashboard> {
    return this.http.get<PayrollDashboard>(`${this.config.rootUrl}/hr/payroll-dashboard`);
  }
}
