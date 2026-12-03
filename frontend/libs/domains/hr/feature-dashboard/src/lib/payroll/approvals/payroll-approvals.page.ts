import { DatePipe, DecimalPipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, HostListener, inject, signal } from '@angular/core';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatDialog } from '@angular/material/dialog';
import { MatIcon } from '@angular/material/icon';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatSnackBar } from '@angular/material/snack-bar';
import { RouterLink } from '@angular/router';
import { AuthStore } from '@trishul/core-auth';
import {
  PayrollApprovalDecisionBody,
  PayrollApprovalDetail,
  PayrollApprovalPage,
  PayrollApprovalParams,
  PayrollApprovalRow,
  PayrollRunsApi,
  PayrollValidation,
} from '@trishul/hr-data-access';
import { PageHeader } from '@trishul/shared-ui';
import { forkJoin } from 'rxjs';
import { inr } from '../payroll.format';
import { PayrollApprovalConfirmDialog } from './payroll-approval-confirm.dialog';

type SortKey = PayrollApprovalParams['sort'];
type CardFilter = '' | 'Ready' | 'On Hold';

const STAGES = [
  { label: 'Attendance Processed', icon: 'fact_check' },
  { label: 'Attendance Finalized & Locked', icon: 'lock' },
  { label: 'Payroll Processing', icon: 'calculate' },
  { label: 'Payroll Approval', icon: 'verified_user' },
  { label: 'Bank Payment', icon: 'account_balance' },
  { label: 'Payslip Generation', icon: 'receipt_long' },
];

/** Payroll approval for the selected month. Counts and rows come from the payroll run. */
@Component({
  selector: 'trishul-payroll-approvals-page',
  imports: [DatePipe, DecimalPipe, MatButton, MatIconButton, MatIcon, MatProgressBar, PageHeader, RouterLink],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './payroll-approvals.page.html',
  styleUrl: './payroll-approvals.page.scss',
})
export class PayrollApprovalsPage {
  private readonly api = inject(PayrollRunsApi);
  private readonly dialog = inject(MatDialog);
  private readonly snackBar = inject(MatSnackBar);
  private readonly auth = inject(AuthStore);
  protected readonly inr = inr;
  protected readonly stages = STAGES;
  protected readonly canManage = this.auth.hasAnyPermission(['hr.salary_component.manage', 'core.employee.manage']);
  protected readonly page = signal<PayrollApprovalPage | null>(null);
  protected readonly checks = signal<PayrollValidation | null>(null);
  protected readonly detail = signal<PayrollApprovalDetail | null>(null);
  protected readonly loading = signal(false);
  protected readonly deciding = signal(false);
  protected readonly month = signal(this.currentMonth());
  protected readonly cycles = signal<string[]>([this.currentMonth()]);
  protected readonly tab = signal<'employees' | 'summary' | 'validation' | 'history'>('employees');
  protected readonly search = signal('');
  protected readonly department = signal('');
  protected readonly designation = signal('');
  protected readonly status = signal('');
  protected readonly card = signal<CardFilter>('');
  protected readonly sort = signal<SortKey>('employeeCode');
  protected readonly direction = signal<'asc' | 'desc'>('asc');
  protected readonly pageIndex = signal(1);
  protected readonly pageSize = signal(50);
  protected readonly selected = signal<Map<number, PayrollApprovalRow>>(new Map());
  protected readonly menu = signal<number | null>(null);
  private searchTimer = 0;

  constructor() {
    this.api.list().subscribe({
      next: (rows) => {
        const months = new Set([this.currentMonth(), this.previousMonth(), ...rows.map((row) => row.periodMonth.slice(0, 7))]);
        this.cycles.set([...months].sort());
      },
      error: () => this.snackBar.open('Payroll months could not be loaded.', 'OK', { duration: 4000 }),
    });
    this.reload();
  }

  protected monthText(month = this.month()): string {
    const [year, mon] = month.split('-').map(Number);
    return new Date(year, (mon || 1) - 1, 1).toLocaleString('en-IN', { month: 'long', year: 'numeric' });
  }

  protected periodText(value: string | undefined): string {
    if (!value) return '';
    const [year, mon, day] = value.slice(0, 10).split('-').map(Number);
    return new Date(year, (mon || 1) - 1, day || 1).toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' });
  }

  protected stageState(index: number): 'done' | 'current' | 'upcoming' | 'blocked' {
    const stage = this.page()?.workflowStage ?? 0;
    if (index < stage) return 'done';
    if (index === stage) return this.checks()?.canProceed === false && stage < 4 ? 'blocked' : 'current';
    return 'upcoming';
  }

  protected runLabel(): string {
    const current = this.page();
    if (!current) return '';
    if (current.runStatus === 'Processed' && current.summary.approved > 0 && current.summary.ready + current.summary.onHold + current.summary.returned > 0) {
      return 'Partially Approved';
    }
    if (current.runStatus === 'Processed') return 'Pending Approval';
    if (current.runStatus === 'Approved') return 'Approved';
    if (current.runStatus === 'Paid' || current.runStatus === 'Locked') return 'Paid';
    if (current.runStatus === 'Draft') return 'Draft';
    return 'Not submitted';
  }

  protected approveDisabledReason(): string {
    if (!this.canManage) return 'You do not have permission to approve payroll.';
    const current = this.page();
    if (!current) return '';
    if (current.runStatus === 'Draft' || current.runStatus === 'Not Processed') {
      return 'This payroll is still Draft. Submit it for approval after processing and validation pass.';
    }
    if (current.runStatus === 'Paid' || current.runStatus === 'Locked') return 'Paid payroll cannot be approved again.';
    if (current.runStatus === 'Approved') return 'This payroll is already approved. Bank payment is the next step.';
    if (!current.summary.ready) return 'No employees are Ready for Approval. On Hold employees are excluded.';
    return '';
  }

  protected returnDisabledReason(): string {
    if (!this.canManage) return 'You do not have permission to return payroll.';
    const current = this.page();
    if (!current?.canDecide) return 'Return for correction is available after the payroll is submitted for approval.';
    if (!this.selected().size) return 'Select the employees to return for correction.';
    return '';
  }

  protected onMonth(value: string): void {
    this.month.set(value);
    this.pageIndex.set(1);
    this.selected.set(new Map());
    this.detail.set(null);
    this.reload();
  }

  protected onSearch(value: string): void {
    this.search.set(value);
    window.clearTimeout(this.searchTimer);
    this.searchTimer = window.setTimeout(() => {
      this.pageIndex.set(1);
      this.reload();
    }, 300);
  }

  protected filterCard(card: CardFilter): void {
    this.card.set(card);
    this.status.set(card);
    this.pageIndex.set(1);
    this.tab.set('employees');
    this.reload();
  }

  protected applyFilter(): void {
    const status = this.status();
    this.card.set(status === 'Ready' || status === 'On Hold' ? status : '');
    this.pageIndex.set(1);
    this.reload();
  }

  protected sortBy(key: SortKey): void {
    if (this.sort() === key) this.direction.set(this.direction() === 'asc' ? 'desc' : 'asc');
    else {
      this.sort.set(key);
      this.direction.set('asc');
    }
    this.reload();
  }

  protected changePage(page: number): void {
    this.pageIndex.set(page);
    this.reload();
  }

  protected changeSize(value: string): void {
    this.pageSize.set(Number(value));
    this.pageIndex.set(1);
    this.reload();
  }

  protected toggle(row: PayrollApprovalRow, checked: boolean): void {
    const next = new Map(this.selected());
    if (checked) next.set(row.employeeId, row);
    else next.delete(row.employeeId);
    this.selected.set(next);
  }

  protected togglePage(checked: boolean): void {
    const next = new Map(this.selected());
    for (const row of this.page()?.items ?? []) {
      if (checked) next.set(row.employeeId, row);
      else next.delete(row.employeeId);
    }
    this.selected.set(next);
  }

  protected pageChecked(): boolean {
    const items = this.page()?.items ?? [];
    return items.length > 0 && items.every((row) => this.selected().has(row.employeeId));
  }

  protected open(row: PayrollApprovalRow): void {
    this.loadDetail(row.employeeId);
  }

  protected move(employeeId: number | null): void {
    if (employeeId) this.loadDetail(employeeId);
  }

  protected close(): void {
    this.detail.set(null);
  }

  @HostListener('document:keydown.escape')
  protected closeOnEscape(): void {
    this.close();
  }

  protected askApproveEligible(): void {
    const current = this.page();
    if (!current?.summary.ready || this.approveDisabledReason()) return;
    this.openDecision({ action: 'approve', employeeIds: [], reason: '', allReady: true });
  }

  protected askReturn(): void {
    if (!this.selected().size) {
      this.snackBar.open(this.returnDisabledReason(), 'OK', { duration: 3500 });
      return;
    }
    this.openDecision({ action: 'return', employeeIds: [...this.selected().keys()], reason: '', allReady: false });
  }

  protected askSelected(action: PayrollApprovalDecisionBody['action']): void {
    if (!this.selected().size) return;
    this.menu.set(null);
    this.openDecision({ action, employeeIds: [...this.selected().keys()], reason: '', allReady: false });
  }

  protected submitForApproval(): void {
    const checks = this.checks();
    if (!this.canManage || !checks?.canProceed || this.deciding()) return;
    this.deciding.set(true);
    this.api.process(`${this.month()}-01`).subscribe({
      next: () => {
        this.deciding.set(false);
        this.snackBar.open(`${this.monthText()} payroll is submitted for approval. No payment was sent.`, 'OK', { duration: 4500 });
        this.reload();
      },
      error: (error: { error?: { detail?: string } }) => {
        this.deciding.set(false);
        this.snackBar.open(error.error?.detail || 'Payroll could not be submitted.', 'OK', { duration: 5000 });
      },
    });
  }

  protected employeeIssues(employeeId: number): string[] {
    return (this.checks()?.exceptions ?? []).filter((item) => item.employeeId === employeeId).map((item) => item.details || item.issue);
  }

  protected ask(row: PayrollApprovalRow, action: PayrollApprovalDecisionBody['action']): void {
    this.openDecision({ action, employeeIds: [row.employeeId], reason: '', allReady: false }, [row]);
  }

  private openDecision(body: PayrollApprovalDecisionBody, knownRows?: PayrollApprovalRow[]): void {
    const current = this.page();
    if (!current?.canDecide || !this.canManage) return;
    const rows = body.allReady
      ? []
      : (knownRows ?? body.employeeIds.map((id) => this.selected().get(id)).filter((row): row is PayrollApprovalRow => !!row));
    const eligibleRows = body.action === 'approve' ? rows.filter((row) => row.status === 'Ready') : rows;
    const net = body.allReady
      ? Number(current.summary.readyNet)
      : eligibleRows.reduce((sum, row) => sum + Number(row.netPay), 0);
    this.dialog
      .open(PayrollApprovalConfirmDialog, {
        data: {
          action: body.action,
          month: this.month(),
          monthLabel: this.monthText(),
          periodLabel: `${this.periodText(current.periodStart)} – ${this.periodText(current.periodEnd)}`,
          eligible: body.allReady ? current.summary.ready : body.action === 'approve' ? eligibleRows.length : body.employeeIds.length,
          netPayable: inr(net, 2),
          onHold: current.summary.onHold,
          employeeIds: body.employeeIds,
          allReady: body.allReady,
        },
        width: '34rem',
        maxWidth: 'calc(100vw - 1.5rem)',
        autoFocus: body.action === 'approve' || body.action === 'release' ? 'dialog' : 'textarea',
        panelClass: 'payroll-approval-confirm-panel',
      })
      .afterClosed()
      .subscribe((result) => {
        if (!result) return;
        this.selected.set(new Map());
        this.snackBar.open(result.message, 'OK', { duration: 4500 });
        this.reload();
        const open = this.detail();
        if (open) this.loadDetail(open.row.employeeId);
      });
  }

  protected rangeLabel(): string {
    const current = this.page();
    if (!current?.total) return '0 of 0';
    const start = (current.page - 1) * current.pageSize + 1;
    const end = start + current.items.length - 1;
    return `${start}–${end} of ${current.total}`;
  }

  protected pageCount(): number {
    const current = this.page();
    if (!current?.total) return 1;
    return Math.ceil(current.total / current.pageSize);
  }

  private reload(): void {
    const month = this.month();
    this.loading.set(true);
    forkJoin({
      page: this.api.approval(`${month}-01`, this.params()),
      checks: this.api.validation(`${month}-01`),
    }).subscribe({
      next: ({ page, checks }) => {
        if (this.month() !== month) return;
        this.page.set(page);
        this.checks.set(checks);
        this.loading.set(false);
      },
      error: () => {
        this.loading.set(false);
        this.snackBar.open('Payroll approval could not be loaded.', 'OK', { duration: 4000 });
      },
    });
  }

  private loadDetail(employeeId: number): void {
    this.api.approvalDetail(`${this.month()}-01`, employeeId, this.params()).subscribe({
      next: (detail) => this.detail.set(detail),
      error: (error: { error?: { detail?: string } }) => {
        this.snackBar.open(error.error?.detail || 'Employee payroll could not be loaded.', 'OK', { duration: 4000 });
      },
    });
  }

  private params(): PayrollApprovalParams {
    return {
      page: this.pageIndex(),
      pageSize: this.pageSize(),
      search: this.search(),
      department: this.department(),
      designation: this.designation(),
      status: this.status(),
      sort: this.sort(),
      direction: this.direction(),
    };
  }

  private currentMonth(): string {
    const now = new Date();
    return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`;
  }

  private previousMonth(): string {
    const now = new Date();
    const previous = new Date(now.getFullYear(), now.getMonth() - 1, 1);
    return `${previous.getFullYear()}-${String(previous.getMonth() + 1).padStart(2, '0')}`;
  }
}
