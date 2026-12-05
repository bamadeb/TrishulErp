import { DatePipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, HostListener, inject, signal } from '@angular/core';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatDialog } from '@angular/material/dialog';
import { MatIcon } from '@angular/material/icon';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatSnackBar } from '@angular/material/snack-bar';
import { RouterLink } from '@angular/router';
import { AuthStore } from '@trishul/core-auth';
import {
  PayrollPaymentBatch,
  PayrollPaymentDetail,
  PayrollPaymentPage,
  PayrollPaymentParams,
  PayrollPaymentPrepare,
  PayrollPaymentRow,
  PayrollRunsApi,
} from '@trishul/hr-data-access';
import { PageHeader } from '@trishul/shared-ui';
import { inr } from '../payroll.format';
import { PayrollMonthStore } from '../workflow/payroll-month.store';
import { PayrollWorkflowTracker } from '../workflow/payroll-workflow.tracker';
import { PayrollPaymentReasonDialog, PayrollPaymentReleaseDialog } from './payroll-payment-release.dialog';

/** Bank payment for one payroll month. Counts and amounts come from the selected run. */
@Component({
  selector: 'trishul-payroll-payments-page',
  imports: [DatePipe, MatButton, MatIconButton, MatIcon, MatProgressBar, PageHeader, PayrollWorkflowTracker, RouterLink],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './payroll-payments.page.html',
  styleUrl: './payroll-payments.page.scss',
})
export class PayrollPaymentsPage {
  private readonly api = inject(PayrollRunsApi);
  private readonly dialog = inject(MatDialog);
  private readonly snackBar = inject(MatSnackBar);
  private readonly auth = inject(AuthStore);
  private readonly months = inject(PayrollMonthStore);
  protected readonly inr = inr;
  protected readonly canManage = this.auth.hasAnyPermission(['hr.salary_component.manage', 'core.employee.manage']);
  protected readonly page = signal<PayrollPaymentPage | null>(null);
  protected readonly detail = signal<PayrollPaymentDetail | null>(null);
  protected readonly loading = signal(false);
  protected readonly working = signal(false);
  protected readonly month = signal(this.months.month());
  protected readonly batchKey = signal('');
  protected readonly cycles = signal<string[]>([this.currentMonth()]);
  protected readonly tab = signal<'processing' | 'history' | 'failed' | 'reconciliation'>('processing');
  protected readonly method = signal<'Bank File' | 'Manual'>('Bank File');
  protected readonly search = signal('');
  protected readonly department = signal('');
  protected readonly status = signal('');
  protected readonly pageIndex = signal(1);
  protected readonly pageSize = signal(50);
  protected readonly selected = signal<Set<number>>(new Set());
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

  protected batch(): PayrollPaymentBatch | null {
    const batches = this.page()?.batches ?? [];
    return batches.find((item) => item.batchKey === this.batchKey()) ?? batches[0] ?? null;
  }

  protected onMonth(value: string): void {
    this.months.select(value);
    this.month.set(value);
    this.pageIndex.set(1);
    this.selected.set(new Set());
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

  protected applyFilter(): void {
    this.pageIndex.set(1);
    this.reload();
  }

  protected showTab(tab: 'processing' | 'history' | 'failed' | 'reconciliation'): void {
    this.tab.set(tab);
    this.pageIndex.set(1);
    this.selected.set(new Set());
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

  protected toggle(row: PayrollPaymentRow, checked: boolean): void {
    if (!row.eligible) return;
    const next = new Set(this.selected());
    if (checked) next.add(row.employeeId);
    else next.delete(row.employeeId);
    this.selected.set(next);
  }

  protected togglePage(checked: boolean): void {
    const next = new Set(this.selected());
    for (const row of this.page()?.items ?? []) {
      if (!row.eligible) continue;
      if (checked) next.add(row.employeeId);
      else next.delete(row.employeeId);
    }
    this.selected.set(next);
  }

  protected pageChecked(): boolean {
    const items = (this.page()?.items ?? []).filter((row) => row.eligible);
    return items.length > 0 && items.every((row) => this.selected().has(row.employeeId));
  }

  protected open(row: PayrollPaymentRow): void {
    this.api.paymentDetail(`${this.month()}-01`, row.employeeId).subscribe({
      next: (detail) => this.detail.set(detail),
      error: (error: { error?: { detail?: string } }) => this.snackBar.open(error.error?.detail || 'Employee payment could not be loaded.', 'OK', { duration: 4000 }),
    });
  }

  protected close(): void {
    this.detail.set(null);
  }

  @HostListener('document:keydown.escape')
  protected closeOnEscape(): void {
    this.close();
  }

  protected saveDraft(): void {
    this.act('draft');
  }

  protected generate(): void {
    this.act('file');
  }

  protected download(): void {
    const batch = this.page()?.latestBatchKey;
    if (!batch || !this.canManage) return;
    this.api.downloadPaymentFile(`${this.month()}-01`, batch).subscribe({
      next: (blob) => {
        const url = URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = this.page()?.latestFileName || 'bank-payment.csv';
        link.click();
        URL.revokeObjectURL(url);
      },
      error: () => this.snackBar.open('The bank file could not be downloaded.', 'OK', { duration: 4000 }),
    });
  }

  protected upload(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    input.value = '';
    if (!file || !this.canManage) return;
    this.working.set(true);
    this.api.uploadPaymentConfirmation(`${this.month()}-01`, file).subscribe({
      next: (result) => {
        this.working.set(false);
        this.applyWorkflow(result.runStatus, result.workflowStage);
        this.months.touch();
        this.snackBar.open(result.message, 'OK', { duration: 5000 });
        this.reload();
      },
      error: (error: { error?: { detail?: string } }) => {
        this.working.set(false);
        this.snackBar.open(error.error?.detail || 'The confirmation could not be applied.', 'OK', { duration: 5000 });
      },
    });
  }

  protected releaseDisabled(current: PayrollPaymentPage): boolean {
    return !this.canManage || !current.canPay || !current.preparedBatchKey || current.preparedCount < 1 || this.working();
  }

  protected releaseHint(current: PayrollPaymentPage): string {
    if (!current.canPay) return 'Bank payment is available after payroll approval.';
    if (!current.preparedBatchKey || current.preparedCount < 1) return 'Generate the bank file before releasing payment.';
    return 'Release the prepared bank file. This does not send a bank transfer.';
  }

  protected release(): void {
    const current = this.page();
    const batchKey = current?.preparedBatchKey;
    if (!current || !batchKey || this.releaseDisabled(current)) return;
    this.dialog
      .open(PayrollPaymentReleaseDialog, {
        data: {
          employees: this.selected().size || current.summary.eligible,
          amount: inr(+current.summary.totalPayable, 2),
          excluded: current.summary.excluded,
          method: this.method(),
          month: this.monthText(),
          period: `${this.periodText(current.periodStart)} – ${this.periodText(current.periodEnd)}`,
        },
        width: '32rem',
        maxWidth: 'calc(100vw - 1.5rem)',
      })
      .afterClosed()
      .subscribe((confirmed) => {
        if (confirmed) this.act('release', batchKey);
      });
  }

  protected showReason(row: PayrollPaymentRow): void {
    this.menu.set(null);
    this.dialog.open(PayrollPaymentReasonDialog, {
      data: { employee: `${row.employeeCode} ${row.fullName}`, reason: row.exclusion || 'This employee meets the payment conditions.' },
      width: '28rem',
    });
  }

  protected retry(row: PayrollPaymentRow): void {
    this.menu.set(null);
    this.working.set(true);
    this.api.retryPayment(`${this.month()}-01`, row.employeeId).subscribe({
      next: (result) => {
        this.working.set(false);
        this.snackBar.open(result.message, 'OK', { duration: 4000 });
        this.reload();
      },
      error: (error: { error?: { detail?: string } }) => {
        this.working.set(false);
        this.snackBar.open(error.error?.detail || 'The payment could not be retried.', 'OK', { duration: 4000 });
      },
    });
  }

  protected rangeLabel(): string {
    const current = this.page();
    if (!current?.total) return '0 of 0';
    const start = (current.page - 1) * current.pageSize + 1;
    return `${start}–${start + current.items.length - 1} of ${current.total}`;
  }

  protected pageCount(): number {
    const current = this.page();
    if (!current?.total) return 1;
    return Math.ceil(current.total / current.pageSize);
  }

  private act(kind: 'draft' | 'file' | 'release', batchKey?: string): void {
    if (!this.canManage || this.working()) return;
    const body = this.prepareBody(batchKey);
    const call = kind === 'draft' ? this.api.savePaymentDraft(`${this.month()}-01`, body) : kind === 'file' ? this.api.generatePaymentFile(`${this.month()}-01`, body) : this.api.releasePayment(`${this.month()}-01`, body);
    this.working.set(true);
    call.subscribe({
      next: (result) => {
        this.working.set(false);
        this.selected.set(new Set());
        this.months.touch();
        this.snackBar.open(result.message, 'OK', { duration: 5000 });
        this.reload();
      },
      error: (error: { error?: { detail?: string } }) => {
        this.working.set(false);
        this.snackBar.open(error.error?.detail || 'The payment action could not be saved.', 'OK', { duration: 5000 });
      },
    });
  }

  protected reconcile(): void {
    const batch = this.batch();
    if (!this.canManage || !batch || batch.status !== 'Confirming' || this.working()) return;
    this.working.set(true);
    this.api.reconcilePayment(`${this.month()}-01`).subscribe({
      next: (result) => {
        this.working.set(false);
        this.applyWorkflow(result.runStatus, result.workflowStage);
        this.months.touch();
        this.snackBar.open(result.message, 'OK', { duration: 5000 });
        this.reload();
      },
      error: (error: { error?: { detail?: string } }) => {
        this.working.set(false);
        this.snackBar.open(error.error?.detail || 'The payments could not be reconciled.', 'OK', { duration: 5000 });
      },
    });
  }

  private prepareBody(batchKey?: string): PayrollPaymentPrepare {
    const ids = [...this.selected()];
    return { employeeIds: ids, method: this.method(), fileType: 'NPCI / NEFT', allEligible: ids.length === 0, batchKey: batchKey ?? null };
  }

  private applyWorkflow(runStatus: string, workflowStage: number): void {
    const current = this.page();
    if (!current) return;
    this.page.set({ ...current, runStatus, workflowStage });
  }

  private reload(): void {
    const month = this.month();
    this.loading.set(true);
    const query: PayrollPaymentParams = {
      page: this.pageIndex(),
      pageSize: this.pageSize(),
      search: this.search(),
      department: this.department(),
      status: this.status(),
      tab: this.tab(),
      sort: 'employeeCode',
      direction: 'asc',
    };
    this.api.payments(`${month}-01`, query).subscribe({
      next: (page) => {
        if (this.month() !== month) return;
        this.page.set(page);
        this.loading.set(false);
      },
      error: () => {
        this.loading.set(false);
        this.snackBar.open('Bank payment could not be loaded.', 'OK', { duration: 4000 });
      },
    });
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
