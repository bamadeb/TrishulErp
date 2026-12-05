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

  workflow(month: string): Observable<PayrollWorkflow> {
    return this.http.get<PayrollWorkflow>(`${this.config.rootUrl}/hr/payroll-runs/workflow`, { params: { month } });
  }

  generatePayslips(month: string, employeeIds: number[]): Observable<PayrollWorkflow> {
    return this.http.post<PayrollWorkflow>(`${this.config.rootUrl}/hr/payroll-runs/payslips/generate`, { employeeIds }, { params: { month } });
  }

  payslips(month: string): Observable<PayslipListItem[]> {
    return this.http.get<PayslipListItem[]>(`${this.config.rootUrl}/hr/payroll-runs/payslips`, { params: { month } });
  }

  register(month: string): Observable<PayrollRegister> {
    return this.http.get<PayrollRegister>(`${this.config.rootUrl}/hr/payroll-runs/register`, { params: { month } });
  }

  reconcileRegister(month: string): Observable<PayrollWorkflow> {
    return this.http.post<PayrollWorkflow>(`${this.config.rootUrl}/hr/payroll-runs/register/reconcile`, {}, { params: { month } });
  }

  lockPayroll(month: string): Observable<PayrollWorkflow> {
    return this.http.post<PayrollWorkflow>(`${this.config.rootUrl}/hr/payroll-runs/lock`, {}, { params: { month } });
  }

  payslipDocument(month: string, employeeId: number): Observable<PayslipDocument> {
    return this.http.get<PayslipDocument>(`${this.config.rootUrl}/hr/payroll-runs/payslips/${employeeId}`, { params: { month } });
  }

  payslipPdf(month: string, employeeId: number): Observable<Blob> {
    return this.http.get(`${this.config.rootUrl}/hr/payroll-runs/payslips/${employeeId}/pdf`, {
      params: { month },
      responseType: 'blob',
    });
  }

  payments(month: string, query: PayrollPaymentParams): Observable<PayrollPaymentPage> {
    return this.http.get<PayrollPaymentPage>(`${this.config.rootUrl}/hr/payroll-runs/payments`, { params: { month, ...query } });
  }

  paymentDetail(month: string, employeeId: number): Observable<PayrollPaymentDetail> {
    return this.http.get<PayrollPaymentDetail>(`${this.config.rootUrl}/hr/payroll-runs/payments/${employeeId}`, { params: { month } });
  }

  savePaymentDraft(month: string, body: PayrollPaymentPrepare): Observable<PayrollPaymentAction> {
    return this.http.post<PayrollPaymentAction>(`${this.config.rootUrl}/hr/payroll-runs/payments/draft`, body, { params: { month } });
  }

  generatePaymentFile(month: string, body: PayrollPaymentPrepare): Observable<PayrollPaymentAction> {
    return this.http.post<PayrollPaymentAction>(`${this.config.rootUrl}/hr/payroll-runs/payments/file`, body, { params: { month } });
  }

  downloadPaymentFile(month: string, batchKey: string): Observable<Blob> {
    return this.http.get(`${this.config.rootUrl}/hr/payroll-runs/payments/file`, {
      params: { month, batchKey },
      responseType: 'blob',
    });
  }

  reconcilePayment(month: string): Observable<PayrollPaymentAction> {
    return this.http.post<PayrollPaymentAction>(`${this.config.rootUrl}/hr/payroll-runs/payments/reconcile`, {}, { params: { month } });
  }

  uploadPaymentConfirmation(month: string, file: File): Observable<PayrollPaymentConfirm> {
    const body = new FormData();
    body.append('file', file);
    return this.http.post<PayrollPaymentConfirm>(`${this.config.rootUrl}/hr/payroll-runs/payments/confirmation`, body, { params: { month } });
  }

  releasePayment(month: string, body: PayrollPaymentPrepare): Observable<PayrollPaymentAction> {
    return this.http.post<PayrollPaymentAction>(`${this.config.rootUrl}/hr/payroll-runs/payments/release`, body, { params: { month } });
  }

  retryPayment(month: string, employeeId: number): Observable<PayrollPaymentAction> {
    return this.http.post<PayrollPaymentAction>(`${this.config.rootUrl}/hr/payroll-runs/payments/${employeeId}/retry`, {}, { params: { month } });
  }
}

export interface PayrollPaymentParams {
  page: number;
  pageSize: number;
  search: string;
  department: string;
  status: string;
  tab: 'processing' | 'history' | 'failed' | 'reconciliation';
  sort: string;
  direction: 'asc' | 'desc';
}

export interface PayrollPaymentSummary {
  totalEmployees: number;
  eligible: number;
  excluded: number;
  totalPayable: string;
  paidAmount: string;
  processingAmount: string;
  failedAmount: string;
}

export interface PayrollPaymentMilestone {
  label: string;
  state: 'done' | 'current' | 'pending';
  at: string | null;
}

export interface PayrollPaymentBatch {
  batchKey: string;
  displayId: string;
  fileName: string | null;
  method: string;
  fileType: string;
  status: string;
  statusLabel: string;
  employeeCount: number;
  totalAmount: string;
  createdAt: string;
  releasedAt: string | null;
  substage: number;
  milestones: PayrollPaymentMilestone[];
}

export interface PayrollPaymentRow {
  payslipId: number;
  employeeId: number;
  employeeCode: string;
  fullName: string;
  department: string | null;
  accountMasked: string | null;
  ifsc: string | null;
  netPay: string;
  status: string;
  statusLabel: string;
  eligible: boolean;
  exclusion: string | null;
  reference: string | null;
  paymentId: number | null;
}

export interface PayrollPaymentPage {
  runId: number | null;
  periodMonth: string;
  periodStart: string;
  periodEnd: string;
  runStatus: string;
  workflowStage: number;
  canPay: boolean;
  simulation: boolean;
  latestBatchKey: string | null;
  latestFileName: string | null;
  preparedBatchKey: string | null;
  preparedCount: number;
  batches: PayrollPaymentBatch[];
  summary: PayrollPaymentSummary;
  departments: string[];
  total: number;
  page: number;
  pageSize: number;
  items: PayrollPaymentRow[];
}

export interface PayrollPaymentDetail {
  row: PayrollPaymentRow;
  accountHolder: string | null;
  bankName: string | null;
  bankStatus: string | null;
  gross: string;
  deductions: string;
  lines: { code: string; name: string; amount: string }[];
  history: { changedAt: string; status: string; method: string; reference: string | null; amount: string; reason: string | null }[];
}

export interface PayrollPaymentPrepare {
  employeeIds: number[];
  method: 'Bank File' | 'Manual';
  fileType: 'NPCI / NEFT';
  allEligible: boolean;
  batchKey?: string | null;
}

export interface PayrollPaymentAction {
  runId: number;
  runStatus: string;
  batchKey: string | null;
  fileName: string | null;
  changed: number;
  skipped: number;
  totalAmount: string;
  workflowStage: number;
  message: string;
}

export interface PayrollCycleStep {
  number: number;
  label: string;
  icon: string;
  route: string;
  state: 'done' | 'current' | 'pending';
  statusLabel: string;
  detail: string | null;
}

export interface PayslipListItem {
  employeeId: number;
  employeeCode: string;
  employeeName: string;
  companyId: number;
  companyName: string;
  department: string | null;
  designation: string | null;
  paidDays: string;
  lopDays: string;
  gross: string;
  deductions: string;
  netPay: string;
  generated: boolean;
  generatedAt: string | null;
  eligible: boolean;
}

export interface PayslipAmountLine {
  code: string;
  name: string;
  master: string;
  amount: string;
}

export interface PayslipCompany {
  companyId: number;
  name: string;
  address: string | null;
  city: string | null;
  state: string | null;
  pinCode: string | null;
  country: string | null;
  gstin: string | null;
  pan: string | null;
  logoUrl: string | null;
}

export interface PayslipDocument {
  employeeId: number;
  employeeCode: string;
  employeeName: string;
  joiningDate: string | null;
  designation: string | null;
  department: string | null;
  location: string | null;
  bankName: string | null;
  accountMasked: string | null;
  pan: string | null;
  pfNumber: string | null;
  pfUan: string | null;
  paidDays: string;
  lopDays: string;
  periodMonth: string;
  periodStart: string;
  periodEnd: string;
  earnings: PayslipAmountLine[];
  deductions: PayslipAmountLine[];
  totalEarnings: string;
  totalDeductions: string;
  netPay: string;
  netPayWords: string;
  company: PayslipCompany;
  generated: boolean;
  generatedAt: string | null;
}

export interface RegisterRow {
  employeeId: number;
  employeeCode: string;
  employeeName: string;
  department: string | null;
  designation: string | null;
  paidDays: string;
  lopDays: string;
  gross: string;
  deductions: string;
  tada: string;
  netPay: string;
  approvalStatus: string;
  paymentStatus: string;
  payslipStatus: string;
}

export interface RegisterSummary {
  employees: number;
  netPayable: string;
  bankPaid: string;
  approvedNet: string;
  difference: string;
  payslipsGenerated: number;
  payslipsPending: number;
  paidDays: string;
  lopDays: string;
  gross: string;
  deductions: string;
  tada: string;
  exceptions: number;
  marked: boolean;
  locked: boolean;
  bankComplete: boolean;
}

export interface ClosureRecord {
  periodMonth: string;
  periodStart: string;
  periodEnd: string;
  lockedAt: string | null;
  lockedBy: string | null;
}

export interface PayrollRegister {
  periodMonth: string;
  periodStart: string;
  periodEnd: string;
  runStatus: string;
  summary: RegisterSummary;
  departments: string[];
  rows: RegisterRow[];
  previous: ClosureRecord | null;
  history: ClosureRecord[];
}

export interface PayrollWorkflow {
  periodMonth: string;
  periodStart: string;
  periodEnd: string;
  runStatus: string;
  currentStep: number;
  payslipRequired: number;
  payslipGenerated: number;
  generatedEmployeeIds: number[];
  steps: PayrollCycleStep[];
}

export interface PayrollPaymentConfirm {
  runId: number;
  runStatus: string;
  workflowStage: number;
  success: number;
  failed: number;
  returned: number;
  skipped: number;
  message: string;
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
