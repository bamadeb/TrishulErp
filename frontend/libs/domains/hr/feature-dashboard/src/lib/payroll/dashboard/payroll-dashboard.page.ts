import { DatePipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatIcon } from '@angular/material/icon';
import { MatFormField } from '@angular/material/form-field';
import { MatInput } from '@angular/material/input';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatSnackBar } from '@angular/material/snack-bar';
import { MatTooltip } from '@angular/material/tooltip';
import { Router, RouterLink } from '@angular/router';
import {
  PayrollDashboard,
  PayrollDashboardApi,
  PayrollQueueTask,
  SalaryStructuresApi,
  SalaryWorkflowAction,
} from '@trishul/hr-data-access';
import { PageHeader } from '@trishul/shared-ui';
import { PayrollMonthStore } from '../workflow/payroll-month.store';
import { PayrollWorkflowTracker } from '../workflow/payroll-workflow.tracker';

interface ModuleCard {
  name: string;
  description: string;
  route: string;
  icon: string;
}

const MODULES: ModuleCard[] = [
  { name: 'Employee Salary Structure', description: 'Create, edit and approve employee salaries', route: '/hr/payroll/salary-structure', icon: 'account_balance' },
  { name: 'Salary Components', description: 'Configure earning and deduction heads', route: '/hr/payroll/components', icon: 'category' },
  { name: 'Salary Templates', description: 'Create and manage salary templates', route: '/hr/payroll/templates', icon: 'layers' },
  { name: 'Salary Structure Approvals', description: 'Approve or reject salary structures', route: '/hr/payroll/salary-approvals', icon: 'rule' },
  { name: 'Payroll Processing', description: 'Calculate monthly payroll', route: '/hr/payroll/processing', icon: 'play_circle' },
  { name: 'Payroll Approvals', description: 'Approve monthly payroll', route: '/hr/payroll/approvals', icon: 'verified_user' },
  { name: 'Employee Bank Details', description: 'Manage employee bank accounts', route: '/hr/payroll/bank-details', icon: 'account_balance_wallet' },
  { name: 'Payslips', description: 'Generate and download payslips', route: '/hr/payroll/payslips', icon: 'receipt_long' },
  { name: 'Reimbursements & Claims', description: 'Manage expense claims', route: '/hr/payroll/claims', icon: 'request_quote' },
  { name: 'TA/DA Management', description: 'Configure and process TA/DA', route: '/hr/payroll/tada', icon: 'two_wheeler' },
  { name: 'TA/DA Import', description: 'Import trip and TA/DA data', route: '/hr/payroll/tada-import', icon: 'upload_file' },
  { name: 'Statutory Compliance', description: 'PF, ESI, PT, TDS and other statutory', route: '/hr/payroll/compliance', icon: 'gavel' },
  { name: 'Payroll Register', description: 'Reconcile payroll, bank payment and payslips', route: '/hr/payroll/register', icon: 'menu_book' },
  { name: 'Payroll Closure', description: 'Close and lock a reconciled month', route: '/hr/payroll/closure', icon: 'lock_clock' },
  { name: 'Payroll Reports', description: 'Payroll registers and statutory reports', route: '/hr/payroll/reports', icon: 'assessment' },
  { name: 'Payroll Settings', description: 'Payroll configuration', route: '/hr/payroll/settings', icon: 'settings' },
];

/** Live payroll overview for the current month. */
@Component({
  selector: 'trishul-payroll-dashboard-page',
  imports: [DatePipe, MatButton, MatFormField, MatIcon, MatIconButton, MatInput, MatProgressBar, MatTooltip, PageHeader, PayrollWorkflowTracker, RouterLink],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './payroll-dashboard.page.html',
  styleUrl: './payroll-dashboard.page.scss',
})
export class PayrollDashboardPage {
  protected readonly payrollMonth = inject(PayrollMonthStore);
  private readonly api = inject(PayrollDashboardApi);
  private readonly structures = inject(SalaryStructuresApi);
  private readonly router = inject(Router);
  private readonly snackBar = inject(MatSnackBar);

  protected readonly modules = MODULES;
  protected readonly board = signal<PayrollDashboard | null>(null);
  protected readonly loading = signal(true);
  protected readonly busy = signal(false);
  protected readonly error = signal('');
  protected readonly notes = signal<Record<string, string>>({});

  constructor() {
    this.refresh();
  }

  protected refresh(): void {
    this.loading.set(true);
    this.error.set('');
    this.api.load().subscribe({
      next: (board) => {
        this.board.set(board);
        this.loading.set(false);
      },
      error: () => {
        this.error.set('The payroll dashboard could not be loaded.');
        this.loading.set(false);
      },
    });
  }

  protected money(value: string | number | null | undefined): string {
    if (value == null || value === '') return '—';
    const amount = Number(value);
    if (!Number.isFinite(amount)) return String(value);
    return amount.toLocaleString('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 2 });
  }

  protected periodLabel(value: string | null | undefined): string {
    if (!value) return '';
    return new Date(`${value.slice(0, 10)}T00:00:00Z`).toLocaleDateString('en-IN', {
      month: 'long',
      year: 'numeric',
      timeZone: 'UTC',
    });
  }

  protected openTask(task: PayrollQueueTask): void {
    const route = {
      'salary-approval': '/hr/payroll/salary-approvals',
      'payroll-approval': '/hr/payroll/approvals',
      'bank-verification': '/hr/payroll/bank-details',
      'payroll-processing': '/hr/payroll/processing',
    }[task.kind];
    void this.router.navigateByUrl(route);
  }

  protected note(task: PayrollQueueTask): string {
    return this.notes()[this.key(task)] ?? '';
  }

  protected setNote(task: PayrollQueueTask, value: string): void {
    const key = this.key(task);
    this.notes.update((current) => ({ ...current, [key]: value }));
  }

  protected decide(task: PayrollQueueTask, action: SalaryWorkflowAction): void {
    if (!task.employeeId || !task.rowVersion || this.busy()) return;
    const note = this.note(task).trim();
    if ((action === 'reject' || action === 'return') && !note) {
      this.snackBar.open('Add a reason before rejecting or returning this salary.', 'OK', { duration: 4000 });
      return;
    }
    this.busy.set(true);
    this.structures.workflow(task.employeeId, task.rowVersion, { action, note: note || null }).subscribe({
      next: () => {
        this.busy.set(false);
        this.snackBar.open(action === 'approve' ? 'Salary approved.' : 'Salary decision saved.', 'OK', { duration: 3000 });
        this.refresh();
      },
      error: (error: { error?: { detail?: unknown } }) => {
        this.busy.set(false);
        const detail = error?.error?.detail;
        this.snackBar.open(typeof detail === 'string' ? detail : 'The salary decision could not be saved.', 'OK', { duration: 5000 });
      },
    });
  }

  protected key(task: PayrollQueueTask): string {
    return `${task.kind}-${task.employeeId ?? task.runId ?? task.periodMonth}`;
  }
}
