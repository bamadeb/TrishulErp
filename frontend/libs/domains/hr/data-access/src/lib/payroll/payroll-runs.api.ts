import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import { ApiConfiguration } from '@trishul/core-api';

export interface PayrollExceptionItem {
  employeeId: number;
  employeeCode: string;
  fullName: string;
  issue: string;
  details: string;
  action: 'salary' | 'bank' | 'attendance' | 'none';
}

export interface PayrollValidation {
  periodMonth: string;
  checkedAt: string;
  processed: boolean;
  totalActiveEmployees: number;
  eligibleForPayroll: number;
  payrollTada: string;
  amountForPayroll: string;
  outsidePayroll: string;
  missingSalaryStructure: number;
  unverifiedBankDetails: number;
  attendanceNotFinalized: number;
  otherExceptions: number;
  attendanceFinalized: boolean;
  attendanceProcessed: boolean;
  attendancePeriodStart: string;
  attendancePeriodEnd: string;
  attendanceFinalizedAt: string | null;
  attendanceFinalizedBy: string;
  runId: number | null;
  runStatus: string;
  workflowStage: number;
  canProceed: boolean;
  blockedReasons: string[];
  exceptions: PayrollExceptionItem[];
}

export interface PayrollRunItem {
  id: number;
  periodMonth: string;
  runDate: string;
  status: 'Draft' | 'Processed' | 'Approved' | 'Paid' | 'Locked';
  employees: number;
  gross: string;
  deductions: string;
  netPay: string;
}

export interface PayrollLine {
  code: string;
  name: string;
  amount: string;
  source: string;
}

export interface PayrollEmployeeDetail {
  employeeId: number;
  employeeCode: string;
  fullName: string;
  department: string | null;
  designation: string | null;
  paidDays: string;
  lopDays: string;
  gross: string;
  deductions: string;
  netPay: string;
  lines: PayrollLine[];
}

export interface PayrollDifference {
  employeeCode: string;
  fullName: string;
  previousNet: string | null;
  nextNet: string | null;
  change: string;
}

export interface PayrollPreview {
  runId: number;
  status: PayrollRunItem['status'];
  previousEmployees: number;
  nextEmployees: number;
  previousGross: string;
  nextGross: string;
  previousDeductions: string;
  nextDeductions: string;
  previousNet: string;
  nextNet: string;
  differences: PayrollDifference[];
}

/** Payroll months calculated from saved salary structures. */
@Injectable({ providedIn: 'root' })
export class PayrollRunsApi {
  private readonly http = inject(HttpClient);
  private readonly config = inject(ApiConfiguration);

  list(): Observable<PayrollRunItem[]> {
    return this.http.get<PayrollRunItem[]>(`${this.config.rootUrl}/hr/payroll-runs`);
  }

  validation(month: string): Observable<PayrollValidation> {
    return this.http.get<PayrollValidation>(`${this.config.rootUrl}/hr/payroll-runs/validation`, { params: { month } });
  }

  revalidate(month: string): Observable<PayrollValidation> {
    return this.http.post<PayrollValidation>(`${this.config.rootUrl}/hr/payroll-runs/validation`, { month });
  }

  openCalculation(month: string): Observable<PayrollValidation> {
    return this.http.post<PayrollValidation>(`${this.config.rootUrl}/hr/payroll-runs/validation/proceed`, { month });
  }

  process(month: string): Observable<PayrollRunItem[]> {
    return this.http.post<PayrollRunItem[]>(`${this.config.rootUrl}/hr/payroll-runs`, { month });
  }

  details(runId: number): Observable<PayrollEmployeeDetail[]> {
    return this.http.get<PayrollEmployeeDetail[]>(`${this.config.rootUrl}/hr/payroll-runs/${runId}`);
  }

  preview(runId: number): Observable<PayrollPreview> {
    return this.http.get<PayrollPreview>(`${this.config.rootUrl}/hr/payroll-runs/${runId}/preview`);
  }

  recalculate(runId: number): Observable<PayrollRunItem> {
    return this.http.post<PayrollRunItem>(`${this.config.rootUrl}/hr/payroll-runs/${runId}/recalculate`, {});
  }

  approval(month: string, query: PayrollApprovalParams): Observable<PayrollApprovalPage> {
    return this.http.get<PayrollApprovalPage>(`${this.config.rootUrl}/hr/payroll-runs/approval`, {
      params: { month, ...query },
    });
  }

  approvalDetail(month: string, employeeId: number, query: PayrollApprovalParams): Observable<PayrollApprovalDetail> {
    return this.http.get<PayrollApprovalDetail>(`${this.config.rootUrl}/hr/payroll-runs/approval/${employeeId}`, {
      params: { month, ...query },
    });
  }

  decideApproval(month: string, body: PayrollApprovalDecisionBody): Observable<PayrollApprovalDecision> {
    return this.http.post<PayrollApprovalDecision>(`${this.config.rootUrl}/hr/payroll-runs/approval/decide`, body, {
      params: { month },
    });
  }
}

export interface PayrollApprovalParams {
  page: number;
  pageSize: number;
  search: string;
  department: string;
  designation: string;
  status: string;
  sort: string;
  direction: 'asc' | 'desc';
}

export interface PayrollApprovalSummary {
  totalEmployees: number;
  ready: number;
  onHold: number;
  approved: number;
  rejected: number;
  returned: number;
  netPayable: string;
  readyNet: string;
}

export interface PayrollApprovalRow {
  payslipId: number;
  employeeId: number;
  employeeCode: string;
  fullName: string;
  department: string | null;
  designation: string | null;
  paidDays: string;
  lopDays: string;
  gross: string;
  deductions: string;
  tada: string;
  netPay: string;
  status: string;
  statusLabel: string;
}

export interface PayrollApprovalPage {
  runId: number | null;
  periodMonth: string;
  periodStart: string;
  periodEnd: string;
  runStatus: string;
  workflowStage: number;
  canDecide: boolean;
  summary: PayrollApprovalSummary;
  departments: string[];
  designations: string[];
  total: number;
  page: number;
  pageSize: number;
  items: PayrollApprovalRow[];
}

export interface PayrollApprovalDetail {
  row: PayrollApprovalRow;
  periodStart: string;
  periodEnd: string;
  present: number;
  absent: number;
  halfDay: number;
  leave: number;
  lines: { code: string; name: string; amount: string; componentType: string }[];
  priorPayroll: { periodMonth: string; runStatus: string; netPay: string; approvalStatus: string }[];
  structures: { effectiveFrom: string; effectiveTo: string | null; approvalStatus: string; monthlyGross: string }[];
  decisions: { changedAt: string; fromStatus: string | null; toStatus: string; remarks: string | null; changedBy: string }[];
  previousEmployeeId: number | null;
  nextEmployeeId: number | null;
}

export interface PayrollApprovalDecisionBody {
  action: 'approve' | 'hold' | 'release' | 'return' | 'reject';
  employeeIds: number[];
  reason: string;
  allReady: boolean;
}

export interface PayrollApprovalDecision {
  runId: number;
  runStatus: string;
  changed: number;
  skipped: number;
  message: string;
}
