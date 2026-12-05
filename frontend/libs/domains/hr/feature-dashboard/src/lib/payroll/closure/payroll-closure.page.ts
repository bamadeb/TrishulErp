import { DatePipe, DecimalPipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, computed, effect, inject, signal } from '@angular/core';
import { MatButton } from '@angular/material/button';
import { MatIcon } from '@angular/material/icon';
import { MatSnackBar } from '@angular/material/snack-bar';
import { RouterLink } from '@angular/router';
import { AuthStore } from '@trishul/core-auth';
import { PayrollRegister, PayrollRunsApi, PayrollWorkflow } from '@trishul/hr-data-access';
import { PageHeader } from '@trishul/shared-ui';
import { forkJoin } from 'rxjs';
import { inr } from '../payroll.format';
import { PayrollMonthStore } from '../workflow/payroll-month.store';
import { PayrollWorkflowTracker } from '../workflow/payroll-workflow.tracker';

/** Close and lock a reconciled payroll month. The checklist is read from the shared workflow and register. */
@Component({
  selector: 'trishul-payroll-closure-page',
  imports: [DatePipe, DecimalPipe, MatButton, MatIcon, PageHeader, PayrollWorkflowTracker, RouterLink],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './payroll-closure.page.html',
  styleUrls: ['../payroll.shared.scss', '../register/payroll-register.page.scss', './payroll-closure.page.scss'],
})
export class PayrollClosurePage {
  private readonly api = inject(PayrollRunsApi);
  private readonly snackBar = inject(MatSnackBar);
  private readonly auth = inject(AuthStore);
  protected readonly month = inject(PayrollMonthStore);
  protected readonly canManage = this.auth.hasAnyPermission(['hr.salary_component.manage', 'core.employee.manage']);
  protected readonly inr = inr;
  protected readonly book = signal<PayrollRegister | null>(null);
  protected readonly flow = signal<PayrollWorkflow | null>(null);
  protected readonly loaded = signal(false);
  protected readonly working = signal(false);
  protected readonly tab = signal<'checks' | 'summary' | 'history'>('checks');

  protected readonly ready = computed(() => {
    const book = this.book();
    return !!book && book.summary.marked && book.summary.exceptions === 0 && book.runStatus === 'Paid';
  });

  constructor() {
    effect(() => {
      const month = this.month.month();
      this.month.revision();
      queueMicrotask(() => this.load(month));
    });
  }

  protected stepDone(number: number): boolean {
    return this.flow()?.steps.find((step) => step.number === number)?.state === 'done';
  }

  protected exportRows(): void {
    const book = this.book();
    if (!book) return;
    const header = ['Employee ID', 'Employee Name', 'Net', 'Approval', 'Payment', 'Payslip'];
    const lines = book.rows.map((row) => [row.employeeCode, row.employeeName, row.netPay, row.approvalStatus, row.paymentStatus, row.payslipStatus]);
    const csv = [header, ...lines].map((line) => line.map((value) => `"${String(value).replaceAll('"', '""')}"`).join(',')).join('\n');
    const blob = new Blob([csv], { type: 'text/csv' });
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = `payroll-closure-${this.month.month()}.csv`;
    link.click();
    URL.revokeObjectURL(link.href);
  }

  protected lock(): void {
    if (!this.canManage || !this.ready() || this.working()) return;
    this.working.set(true);
    this.api.lockPayroll(`${this.month.month()}-01`).subscribe({
      next: () => {
        this.working.set(false);
        this.month.touch();
        this.snackBar.open('Payroll closed and locked.', 'OK', { duration: 4000 });
      },
      error: (error: { error?: { detail?: string } }) => {
        this.working.set(false);
        this.snackBar.open(error.error?.detail || 'The payroll could not be locked.', 'OK', { duration: 4000 });
      },
    });
  }

  private load(month: string): void {
    this.loaded.set(false);
    const period = `${month}-01`;
    forkJoin({ book: this.api.register(period), flow: this.api.workflow(period) }).subscribe({
      next: ({ book, flow }) => {
        if (this.month.month() !== month) return;
        this.book.set(book);
        this.flow.set(flow);
        this.loaded.set(true);
      },
      error: () => this.loaded.set(true),
    });
  }
}
