import { DatePipe, DecimalPipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, computed, effect, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatIcon } from '@angular/material/icon';
import { MatSnackBar } from '@angular/material/snack-bar';
import { RouterLink } from '@angular/router';
import { AuthStore } from '@trishul/core-auth';
import { PayrollRegister, PayrollRunsApi, RegisterRow } from '@trishul/hr-data-access';
import { PageHeader } from '@trishul/shared-ui';
import { inr } from '../payroll.format';
import { PayrollMonthStore } from '../workflow/payroll-month.store';
import { PayrollWorkflowTracker } from '../workflow/payroll-workflow.tracker';

/** Register and reconciliation for a paid payroll month. Figures come from the payroll register. */
@Component({
  selector: 'trishul-payroll-register-page',
  imports: [DatePipe, DecimalPipe, FormsModule, MatButton, MatIconButton, MatIcon, PageHeader, PayrollWorkflowTracker, RouterLink],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './payroll-register.page.html',
  styleUrls: ['../payroll.shared.scss', './payroll-register.page.scss'],
})
export class PayrollRegisterPage {
  private readonly api = inject(PayrollRunsApi);
  private readonly snackBar = inject(MatSnackBar);
  private readonly auth = inject(AuthStore);
  protected readonly month = inject(PayrollMonthStore);
  protected readonly canManage = this.auth.hasAnyPermission(['hr.salary_component.manage', 'core.employee.manage']);
  protected readonly inr = inr;
  protected readonly book = signal<PayrollRegister | null>(null);
  protected readonly loaded = signal(false);
  protected readonly working = signal(false);
  protected readonly tab = signal<'register' | 'reconciliation'>('register');
  protected readonly query = signal('');
  protected readonly department = signal('all');
  protected readonly status = signal('all');
  protected readonly page = signal(0);
  protected readonly pageSize = signal(10);

  protected readonly rows = computed(() => this.book()?.rows ?? []);
  protected readonly filtered = computed(() => {
    const term = this.query().trim().toLowerCase();
    return this.rows().filter((row) => {
      const matchesTerm = !term || row.employeeName.toLowerCase().includes(term) || row.employeeCode.toLowerCase().includes(term);
      const matchesDepartment = this.department() === 'all' || row.department === this.department();
      return matchesTerm && matchesDepartment && matchesStatus(row, this.status());
    });
  });
  protected readonly pageRows = computed(() => {
    const start = this.page() * this.pageSize();
    return this.filtered().slice(start, start + this.pageSize());
  });
  protected readonly pageCount = computed(() => Math.max(1, Math.ceil(this.filtered().length / this.pageSize())));
  protected readonly pageStart = computed(() => (this.filtered().length ? this.page() * this.pageSize() + 1 : 0));
  protected readonly pageEnd = computed(() => this.page() * this.pageSize() + this.pageRows().length);

  constructor() {
    effect(() => {
      const month = this.month.month();
      this.month.revision();
      queueMicrotask(() => this.load(month));
    });
  }

  protected setSearch(value: string): void {
    this.query.set(value);
    this.page.set(0);
  }

  protected setDepartment(value: string): void {
    this.department.set(value);
    this.page.set(0);
  }

  protected setStatus(value: string): void {
    this.status.set(value);
    this.page.set(0);
  }

  protected exportRows(): void {
    const header = ['Employee ID', 'Employee Name', 'Designation', 'Paid Days', 'LOP Days', 'Gross', 'Deductions', 'TA/DA', 'Net', 'Approval', 'Payment', 'Payslip'];
    const lines = this.filtered().map((row) => [row.employeeCode, row.employeeName, row.designation ?? '', row.paidDays, row.lopDays, row.gross, row.deductions, row.tada, row.netPay, row.approvalStatus, row.paymentStatus, row.payslipStatus]);
    const csv = [header, ...lines].map((line) => line.map((value) => `"${String(value).replaceAll('"', '""')}"`).join(',')).join('\n');
    const blob = new Blob([csv], { type: 'text/csv' });
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = `payroll-register-${this.month.month()}.csv`;
    link.click();
    URL.revokeObjectURL(link.href);
  }

  protected download(row: RegisterRow): void {
    this.api.payslipPdf(`${this.month.month()}-01`, row.employeeId).subscribe({
      next: (blob) => {
        const link = document.createElement('a');
        link.href = URL.createObjectURL(blob);
        link.download = `payslip-${row.employeeCode}.pdf`;
        link.click();
        URL.revokeObjectURL(link.href);
      },
      error: () => this.snackBar.open('The payslip could not be downloaded.', 'OK', { duration: 4000 }),
    });
  }

  protected reconcile(): void {
    if (!this.canManage || this.working()) return;
    this.working.set(true);
    this.api.reconcileRegister(`${this.month.month()}-01`).subscribe({
      next: () => {
        this.working.set(false);
        this.month.touch();
        this.snackBar.open('Payroll register marked reconciled. Closure is now in progress.', 'OK', { duration: 4000 });
      },
      error: (error: { error?: { detail?: string } }) => {
        this.working.set(false);
        this.snackBar.open(error.error?.detail || 'The register could not be reconciled.', 'OK', { duration: 4000 });
      },
    });
  }

  private load(month: string): void {
    this.loaded.set(false);
    this.api.register(`${month}-01`).subscribe({
      next: (book) => {
        if (this.month.month() !== month) return;
        this.book.set(book);
        this.loaded.set(true);
      },
      error: () => this.loaded.set(true),
    });
  }
}

function matchesStatus(row: RegisterRow, status: string): boolean {
  if (status === 'approved') return row.approvalStatus === 'Approved';
  if (status === 'paid') return row.paymentStatus === 'Paid';
  if (status === 'generated') return row.payslipStatus === 'Generated';
  if (status === 'pending') return row.approvalStatus !== 'Approved' || row.paymentStatus !== 'Paid' || row.payslipStatus !== 'Generated';
  return true;
}
