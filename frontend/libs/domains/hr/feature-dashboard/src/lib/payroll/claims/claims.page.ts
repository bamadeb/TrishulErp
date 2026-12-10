import { DatePipe } from '@angular/common';
import { HttpErrorResponse } from '@angular/common/http';
import { ChangeDetectionStrategy, Component, OnInit, computed, inject, signal } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { FormsModule } from '@angular/forms';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatCheckbox } from '@angular/material/checkbox';
import { MatIcon } from '@angular/material/icon';
import { MatMenu, MatMenuItem, MatMenuTrigger } from '@angular/material/menu';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatSnackBar } from '@angular/material/snack-bar';
import {
  ClaimDashboard,
  ClaimDetail,
  ClaimPolicy,
  ClaimRow,
  ClaimsApi,
} from '@trishul/hr-data-access';
import { PageHeader, StatusBadge, StatusSeverity } from '@trishul/shared-ui';
import { PayrollMonthStore } from '../workflow/payroll-month.store';

type Tab = 'dashboard' | 'claims' | 'pending' | 'approved' | 'rejected' | 'payments' | 'reports';
type Audience = 'mine' | 'team' | 'hr' | 'finance';

const HR_TABS: { id: Tab; label: string }[] = [
  { id: 'dashboard', label: 'Dashboard' },
  { id: 'claims', label: 'All Claims' },
  { id: 'pending', label: 'Pending Approvals' },
  { id: 'approved', label: 'Approved' },
  { id: 'rejected', label: 'Rejected' },
  { id: 'payments', label: 'Payments' },
  { id: 'reports', label: 'Reports' },
];

const MINE_TABS: { id: Tab; label: string }[] = [
  { id: 'claims', label: 'My Claims' },
  { id: 'pending', label: 'Pending Claims' },
  { id: 'approved', label: 'Approved Claims' },
  { id: 'rejected', label: 'Rejected Claims' },
  { id: 'payments', label: 'My Payment History' },
];

const TEAM_TABS: { id: Tab; label: string }[] = [
  { id: 'dashboard', label: 'Team Dashboard' },
  { id: 'pending', label: 'My Pending Approvals' },
  { id: 'claims', label: 'Team Claims' },
  { id: 'approved', label: 'Approved Claims' },
  { id: 'rejected', label: 'Rejected Claims' },
  { id: 'reports', label: 'Team Expense Summary' },
];

const FINANCE_TABS: { id: Tab; label: string }[] = [
  { id: 'payments', label: 'Payment Pending' },
  { id: 'approved', label: 'Paid Claims' },
  { id: 'reports', label: 'Payment Reports' },
];

@Component({
  selector: 'trishul-claims-page',
  imports: [
    DatePipe,
    FormsModule,
    MatButton,
    MatIconButton,
    MatCheckbox,
    MatIcon,
    MatMenu,
    MatMenuItem,
    MatMenuTrigger,
    MatProgressBar,
    PageHeader,
    StatusBadge,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './claims.page.html',
  styleUrl: './claims.page.scss',
})
export class ClaimsPage implements OnInit {
  private readonly api = inject(ClaimsApi);
  private readonly route = inject(ActivatedRoute);
  private readonly snackBar = inject(MatSnackBar);
  protected readonly months = inject(PayrollMonthStore);
  protected readonly audience = signal<Audience>('hr');
  protected readonly tabs = computed(() => {
    const audience = this.audience();
    if (audience === 'mine') return MINE_TABS;
    if (audience === 'team') return TEAM_TABS;
    if (audience === 'finance') return FINANCE_TABS;
    return HR_TABS;
  });
  protected readonly tableTitle = computed(() => {
    const tab = this.tab();
    if (this.audience() === 'mine') {
      if (tab === 'claims') return 'My Recent Claims';
      return this.tabs().find((item) => item.id === tab)?.label ?? 'My Claims';
    }
    return tab === 'dashboard' ? 'Recent Claims' : 'Claims';
  });
  protected readonly heading = computed(() => {
    const audience = this.audience();
    if (audience === 'mine') return 'My Reimbursements';
    if (audience === 'team') return 'Team Reimbursements';
    if (audience === 'finance') return 'Reimbursement Payments';
    return 'Reimbursements';
  });
  protected readonly subheading = computed(() => {
    const audience = this.audience();
    if (audience === 'mine') return '';
    if (audience === 'team') return 'Claims in your reporting line. You can approve only the claims waiting on you.';
    if (audience === 'finance') return 'Pay claims that HR has approved.';
    return 'Manage and track employee expense claims.';
  });
  protected readonly tab = signal<Tab>('dashboard');
  protected readonly loading = signal(false);
  protected readonly error = signal('');
  protected readonly board = signal<ClaimDashboard | null>(null);
  protected readonly rows = signal<ClaimRow[]>([]);
  protected readonly total = signal(0);
  protected readonly page = signal(1);
  protected readonly pageSize = signal(10);
  protected readonly search = signal('');
  protected readonly departmentId = signal<number | null>(null);
  protected readonly categoryId = signal<number | null>(null);
  protected readonly dateFrom = signal('');
  protected readonly dateTo = signal('');
  protected readonly sort = signal('-claimDate');
  protected readonly detail = signal<ClaimDetail | null>(null);
  protected readonly policy = signal<ClaimPolicy | null>(null);
  protected readonly raising = signal(false);
  protected readonly editing = signal(false);
  protected readonly selected = signal<number[]>([]);
  protected readonly form = signal(blankForm());
  protected readonly payForm = signal({ method: 'Direct', reference: '', paidOn: today() });
  protected readonly categoryForm = signal({ code: '', label: '' });
  protected readonly remarks = signal('');
  protected readonly severities: Record<string, StatusSeverity> = {
    Pending: 'warn',
    Processing: 'info',
    Clarification: 'warn',
    Cancelled: 'neutral',
    Approved: 'success',
    Rejected: 'danger',
    Paid: 'success',
    Draft: 'neutral',
  };
  protected readonly pageCount = computed(() => Math.max(1, Math.ceil(this.total() / this.pageSize())));
  protected readonly sliceStyle = computed(() => donut(this.board()?.statusSlices ?? []));

  ngOnInit(): void {
    const audience = this.route.snapshot.data['audience'];
    if (audience === 'mine' || audience === 'team' || audience === 'hr' || audience === 'finance') {
      this.audience.set(audience);
    }
    if (this.audience() === 'mine') this.tab.set('claims');
    if (this.audience() === 'finance') this.tab.set('payments');
    this.reload();
  }

  protected showRaise(): boolean {
    const audience = this.audience();
    return audience === 'mine' || (audience === 'hr' && !!this.board()?.canRaise);
  }

  private scope(): 'mine' | 'team' | 'organization' {
    return this.audience() === 'team' ? 'team' : this.audience() === 'mine' ? 'mine' : 'organization';
  }

  protected periodLabel(): string {
    const board = this.board();
    if (!board) return '';
    return `${formatDay(board.periodFrom)} – ${formatDay(board.periodTo)}`;
  }

  protected money(value: string | number | null | undefined): string {
    return new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 }).format(Number(value ?? 0));
  }

  protected selectMonth(value: string): void {
    this.months.select(value);
    this.page.set(1);
    this.reload();
  }

  protected openKpi(tab: Tab): void {
    const known = this.tabs().some((item) => item.id === tab);
    this.openTab(known ? tab : 'claims');
  }

  protected openTab(tab: Tab, status?: string): void {
    this.tab.set(tab);
    this.page.set(1);
    this.selected.set([]);
    if (status) this.reload(status);
    else this.reload();
  }

  protected reload(forcedStatus?: string): void {
    const period = `${this.months.month()}-01`;
    this.loading.set(true);
    this.error.set('');
    this.api.dashboard(period, this.scope()).subscribe({
      next: (board) => this.board.set(board),
      error: (error: HttpErrorResponse) => this.fail(error),
    });
    this.api.list({
      period,
      page: this.page(),
      pageSize: this.pageSize(),
      search: this.search().trim(),
      status: forcedStatus ?? this.statusForTab(),
      departmentId: this.departmentId(),
      categoryId: this.categoryId(),
      dateFrom: this.dateFrom() || undefined,
      dateTo: this.dateTo() || undefined,
      sort: this.sort(),
      audience: this.scope(),
    }).subscribe({
      next: (page) => {
        this.rows.set(page.items);
        this.total.set(page.total);
        this.loading.set(false);
      },
      error: (error: HttpErrorResponse) => this.fail(error),
    });
  }

  protected toggleSort(field: string): void {
    this.sort.set(this.sort() === field ? `-${field}` : field);
    this.reload();
  }

  protected go(page: number): void {
    this.page.set(page);
    this.reload();
  }

  protected open(row: ClaimRow): void {
    this.api.detail(row.id).subscribe({
      next: (detail) => {
        this.detail.set(detail);
        this.remarks.set('');
      },
      error: (error: HttpErrorResponse) => this.fail(error),
    });
  }

  protected closeDetail(): void {
    this.detail.set(null);
  }

  protected startRaise(): void {
    this.editing.set(false);
    this.form.set(blankForm());
    this.raising.set(true);
    this.api.policy(`${this.months.month()}-01`).subscribe({
      next: (policy) => this.policy.set(policy),
      error: (error: HttpErrorResponse) => this.fail(error),
    });
  }

  protected startEdit(row: ClaimDetail): void {
    this.editing.set(true);
    this.raising.set(true);
    this.form.set({
      expenseTypeId: row.categoryId,
      expenseDate: row.expenseDate,
      amount: row.amount,
      description: row.description,
      paidVia: row.paidVia || 'Direct',
      file: null,
    });
    this.api.policy(`${this.months.month()}-01`).subscribe({
      next: (policy) => this.policy.set(policy),
      error: (error: HttpErrorResponse) => this.fail(error),
    });
  }

  protected submitClaim(): void {
    const form = this.form();
    const detail = this.detail();
    if (this.editing() && detail) {
      this.api.update(detail.id, {
        expenseTypeId: form.expenseTypeId,
        expenseDate: form.expenseDate,
        amount: form.amount,
        description: form.description,
        paidVia: form.paidVia,
        period: `${this.months.month()}-01`,
      }).subscribe({
        next: (saved) => {
          this.raising.set(false);
          this.detail.set(saved);
          this.snackBar.open('Claim updated', 'OK', { duration: 3000 });
          this.reload();
        },
        error: (error: HttpErrorResponse) => this.fail(error),
      });
      return;
    }
    if (!form.file) {
      this.error.set('Attach a bill or receipt.');
      return;
    }
    const body = new FormData();
    body.set('expense_type_id', String(form.expenseTypeId));
    body.set('expense_date', form.expenseDate);
    body.set('amount', form.amount);
    body.set('description', form.description);
    body.set('paid_via', form.paidVia);
    body.set('period', `${this.months.month()}-01`);
    body.set('file', form.file);
    this.api.raise(body).subscribe({
      next: () => {
        this.raising.set(false);
        this.snackBar.open('Claim submitted', 'OK', { duration: 3000 });
        this.reload();
      },
      error: (error: HttpErrorResponse) => this.fail(error),
    });
  }

  protected downloadReceipt(claim: ClaimDetail): void {
    const name = claim.receiptName || 'receipt';
    this.api.receipt(claim.id).subscribe({
      next: (blob) => {
        const url = URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = name;
        link.click();
        URL.revokeObjectURL(url);
      },
      error: () => this.snackBar.open('The receipt could not be downloaded.', 'Dismiss', { duration: 4000 }),
    });
  }

  protected withdraw(row: ClaimDetail): void {
    this.api.withdraw(row.id).subscribe({
      next: (saved) => {
        this.detail.set(saved);
        this.snackBar.open('Claim withdrawn', 'OK', { duration: 3000 });
        this.reload();
      },
      error: (error: HttpErrorResponse) => this.fail(error),
    });
  }

  protected clarify(): void {
    const detail = this.detail();
    if (!detail) return;
    if (!this.remarks().trim()) {
      this.error.set('A clarification request needs remarks.');
      return;
    }
    this.api.decide(detail.id, false, this.remarks(), true).subscribe({
      next: (saved) => {
        this.detail.set(saved);
        this.snackBar.open('Clarification requested', 'OK', { duration: 3000 });
        this.reload();
      },
      error: (error: HttpErrorResponse) => this.fail(error),
    });
  }

  protected decide(approved: boolean): void {
    const detail = this.detail();
    if (!detail) return;
    this.api.decide(detail.id, approved, this.remarks()).subscribe({
      next: (saved) => {
        this.detail.set(saved);
        this.snackBar.open(approved ? 'Approval recorded' : 'Claim rejected', 'OK', { duration: 3000 });
        this.reload();
      },
      error: (error: HttpErrorResponse) => this.fail(error),
    });
  }

  protected payOne(row: ClaimRow | ClaimDetail): void {
    const pay = this.payForm();
    this.api.pay(row.id, pay.method, pay.reference, pay.paidOn).subscribe({
      next: (saved) => {
        if (this.detail()?.id === row.id) this.detail.set(saved);
        this.snackBar.open(`${saved.claimNo} marked paid`, 'OK', { duration: 3000 });
        this.reload();
      },
      error: (error: HttpErrorResponse) => this.fail(error),
    });
  }

  protected paySelected(): void {
    const pay = this.payForm();
    this.api.payMany(this.selected(), pay.method, pay.reference, pay.paidOn).subscribe({
      next: (result) => {
        this.selected.set([]);
        this.snackBar.open(`${result.paid} claim(s) marked paid`, 'OK', { duration: 3000 });
        this.reload();
      },
      error: (error: HttpErrorResponse) => this.fail(error),
    });
  }

  protected toggle(id: number, checked: boolean): void {
    this.selected.update((ids) => checked ? [...ids, id] : ids.filter((item) => item !== id));
  }

  protected addCategory(): void {
    const form = this.categoryForm();
    this.api.addCategory(form.code, form.label).subscribe({
      next: () => {
        this.categoryForm.set({ code: '', label: '' });
        this.snackBar.open('Category added', 'OK', { duration: 3000 });
        this.reload();
      },
      error: (error: HttpErrorResponse) => this.fail(error),
    });
  }

  protected slicePercent(count: number): string {
    const total = this.board()?.totalClaims ?? 0;
    if (!total) return '0%';
    return `${Math.round((count / total) * 100)}%`;
  }

  protected share(amount: string): string {
    const total = Number(this.board()?.categories.reduce((sum, item) => sum + Number(item.amount), 0) || 0);
    if (!total) return '0%';
    return `${Math.round((Number(amount) / total) * 100)}%`;
  }

  protected barWidth(amount: string): string {
    const max = Math.max(...(this.board()?.categories.map((item) => Number(item.amount)) ?? [1]));
    return `${max ? (Number(amount) / max) * 100 : 0}%`;
  }

  protected trendPoints(): string {
    const trend = this.board()?.trend ?? [];
    const max = Math.max(...trend.map((item) => Number(item.amount)), 1);
    return trend.map((item, index) => {
      const x = trend.length === 1 ? 0 : (index / (trend.length - 1)) * 100;
      const y = 100 - (Number(item.amount) / max) * 100;
      return `${x},${y}`;
    }).join(' ');
  }

  protected stageLabel(row: ClaimRow): string {
    if (row.status === 'Paid') return 'Paid';
    if (row.status === 'Rejected') return 'Rejected';
    if (row.status === 'Cancelled') return 'Withdrawn';
    if (row.status === 'Clarification') return 'Clarification requested';
    if (row.pendingWith) return `Waiting for ${row.pendingWith}`;
    if (row.status === 'Approved') return 'Waiting for Finance';
    return row.status;
  }

  private statusForTab(): string | undefined {
    const tab = this.tab();
    if (tab === 'pending') return 'Open';
    if (tab === 'approved') return this.audience() === 'finance' ? 'Paid' : 'Approved';
    if (tab === 'rejected') return 'Rejected';
    if (tab === 'payments') return this.audience() === 'mine' ? 'Paid' : 'Payable';
    return undefined;
  }

  private fail(error: HttpErrorResponse): void {
    this.loading.set(false);
    const detail = (error.error as { detail?: string } | null)?.detail;
    this.error.set(detail || 'The reimbursement request could not be completed.');
  }
}

function blankForm() {
  return { expenseTypeId: 0, expenseDate: today(), amount: '', description: '', paidVia: 'Direct', file: null as File | null };
}

function today(): string {
  return new Date().toISOString().slice(0, 10);
}

function formatDay(value: string): string {
  const [year, month, day] = value.slice(0, 10).split('-');
  const names = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  return `${Number(day)} ${names[Number(month) - 1]} ${year}`;
}

function donut(slices: { count: number }[]): string {
  const colors = ['#15803d', '#d97706', '#0754b8', '#b91c1c'];
  const total = slices.reduce((sum, item) => sum + item.count, 0);
  if (!total) return 'conic-gradient(#e2e8f0 0 100%)';
  let cursor = 0;
  const parts = slices.map((item, index) => {
    const start = cursor;
    cursor += (item.count / total) * 100;
    return `${colors[index % colors.length]} ${start}% ${cursor}%`;
  });
  return `conic-gradient(${parts.join(', ')})`;
}
