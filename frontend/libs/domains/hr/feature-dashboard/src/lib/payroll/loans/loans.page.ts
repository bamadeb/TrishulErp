import { DatePipe } from '@angular/common';
import { HttpErrorResponse } from '@angular/common/http';
import { ChangeDetectionStrategy, Component, HostListener, OnDestroy, OnInit, computed, inject, signal } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatCheckbox } from '@angular/material/checkbox';
import { MatIcon } from '@angular/material/icon';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatSnackBar } from '@angular/material/snack-bar';
import {
  LoanAudience,
  LoanDashboard,
  LoanDetail,
  LoanPolicy,
  LoanRow,
  LoansApi,
} from '@trishul/hr-data-access';
import { PageHeader, StatusBadge, StatusSeverity } from '@trishul/shared-ui';

type Tab = 'pending' | 'forwarded' | 'approved' | 'rejected' | 'all' | 'payable' | 'disbursed';

const LOAN_FLOW = [
  { icon: 'person', title: 'Employee', detail: 'Apply' },
  { icon: 'how_to_reg', title: 'Manager', detail: 'Recommend' },
  { icon: 'shield', title: 'Committee', detail: 'Approval' },
  { icon: 'account_balance_wallet', title: 'Finance', detail: 'Disbursement' },
];

const TEAM_LOAN_FLOW = [
  { icon: 'person', title: 'Employee', detail: 'Apply' },
  { icon: 'groups', title: 'Manager', detail: 'Recommend' },
  { icon: 'verified_user', title: 'HR', detail: 'Verify' },
  { icon: 'shield', title: 'Committee', detail: 'Approval' },
  { icon: 'credit_card', title: 'Finance', detail: 'Disbursement' },
];

@Component({
  selector: 'trishul-loans-page',
  imports: [DatePipe, MatButton, MatIconButton, MatCheckbox, MatIcon, MatProgressBar, PageHeader, StatusBadge],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './loans.page.html',
  styleUrl: './loans.page.scss',
})
export class LoansPage implements OnInit, OnDestroy {
  private readonly api = inject(LoansApi);
  private readonly route = inject(ActivatedRoute);
  private readonly snackBar = inject(MatSnackBar);
  protected readonly audience = signal<LoanAudience>('team');
  protected readonly tab = signal<Tab>('pending');
  protected readonly loading = signal(false);
  protected readonly error = signal('');
  protected readonly board = signal<LoanDashboard | null>(null);
  protected readonly rows = signal<LoanRow[]>([]);
  protected readonly total = signal(0);
  protected readonly page = signal(1);
  protected readonly pageSize = 10;
  protected readonly search = signal('');
  protected readonly requestType = signal('');
  protected readonly purpose = signal('');
  protected readonly dateFrom = signal('');
  protected readonly dateTo = signal('');
  protected readonly detail = signal<LoanDetail | null>(null);
  protected readonly applying = signal(false);
  protected readonly policyOpen = signal(false);
  protected readonly policyTab = signal<'loan' | 'advance'>('loan');
  protected readonly policy = signal<LoanPolicy | null>(null);
  protected readonly policyError = signal('');
  protected readonly loanFlow = LOAN_FLOW;
  protected readonly teamLoanFlow = TEAM_LOAN_FLOW;
  protected readonly selected = signal<number[]>([]);
  protected readonly comments = signal('');
  protected readonly recommendation = signal('Recommended');
  protected readonly reference = signal('');
  protected readonly paidOn = signal(new Date().toISOString().slice(0, 10));
  protected readonly form = signal(blankLoan());
  protected readonly severities: Record<string, StatusSeverity> = {
    'Pending with manager': 'warn',
    Clarification: 'warn',
    'Forwarded to committee': 'info',
    Approved: 'success',
    Rejected: 'danger',
    Disbursed: 'success',
  };
  protected readonly pageCount = computed(() => Math.max(1, Math.ceil(this.total() / this.pageSize)));
  protected readonly heading = computed(() => {
    const audience = this.audience();
    if (audience === 'mine') return 'Loan & Salary Advances';
    if (audience === 'committee') return 'Loan & Salary Advances – Committee';
    if (audience === 'finance') return 'Loan & Salary Advances – Disbursement';
    return 'Loan & Salary Advances – Team Requests';
  });
  protected readonly subheading = computed(() => {
    const audience = this.audience();
    if (audience === 'mine') return 'Apply for a loan or salary advance and track the decision.';
    if (audience === 'committee') return 'Final approval is with the management committee.';
    if (audience === 'finance') return 'Disburse only requests the committee has approved.';
    return 'Review, recommend and forward loan/advance requests of your team.';
  });
  protected readonly tabs = computed(() => {
    const board = this.board();
    const pending = board?.pending ?? 0;
    const forwarded = board?.forwarded ?? 0;
    const approved = board?.approved ?? 0;
    const rejected = board?.rejected ?? 0;
    const total = board?.total ?? 0;
    if (this.audience() === 'finance') {
      return [
        { id: 'payable' as Tab, label: 'Ready to disburse', count: approved },
        { id: 'disbursed' as Tab, label: 'Disbursed', count: approved },
      ];
    }
    if (this.audience() === 'committee') {
      return [
        { id: 'forwarded' as Tab, label: 'Waiting for decision', count: forwarded },
        { id: 'approved' as Tab, label: 'Approved', count: approved },
        { id: 'rejected' as Tab, label: 'Rejected', count: rejected },
      ];
    }
    if (this.audience() === 'mine') {
      return [
        { id: 'all' as Tab, label: 'My Applications', count: total },
        { id: 'pending' as Tab, label: 'Pending', count: pending },
        { id: 'approved' as Tab, label: 'Approved', count: approved },
        { id: 'rejected' as Tab, label: 'Rejected', count: rejected },
      ];
    }
    return [
      { id: 'pending' as Tab, label: 'Pending with Me', count: pending },
      { id: 'forwarded' as Tab, label: 'Forwarded to Committee', count: forwarded },
      { id: 'approved' as Tab, label: 'Approved', count: approved },
      { id: 'rejected' as Tab, label: 'Rejected', count: rejected },
      { id: 'all' as Tab, label: 'All Requests', count: total },
    ];
  });

  ngOnInit(): void {
    const audience = this.route.snapshot.data['audience'];
    if (audience === 'mine' || audience === 'team' || audience === 'committee' || audience === 'finance') {
      this.audience.set(audience);
    }
    if (this.audience() === 'mine') this.tab.set('all');
    if (this.audience() === 'committee') this.tab.set('forwarded');
    if (this.audience() === 'finance') this.tab.set('payable');
    this.reload();
  }

  ngOnDestroy(): void {
    document.body.style.overflow = '';
  }

  @HostListener('document:keydown.escape')
  protected onEscape(): void {
    if (this.policyOpen()) this.closePolicy();
  }

  protected money(value: string | number | null | undefined): string {
    return new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 }).format(Number(value ?? 0));
  }

  protected initials(name: string): string {
    return name.split(' ').filter(Boolean).slice(0, 2).map((part) => part[0]).join('').toUpperCase();
  }

  protected openTab(tab: Tab): void {
    this.tab.set(tab);
    this.page.set(1);
    this.selected.set([]);
    this.reload();
  }

  protected clearFilters(): void {
    this.search.set('');
    this.requestType.set('');
    this.purpose.set('');
    this.dateFrom.set('');
    this.dateTo.set('');
    this.page.set(1);
    this.reload();
  }

  protected reload(): void {
    this.loading.set(true);
    this.error.set('');
    const audience = this.audience();
    this.api.dashboard(audience).subscribe({
      next: (board) => this.board.set(board),
      error: (error: HttpErrorResponse) => this.fail(error),
    });
    this.api.list({
      audience,
      tab: this.tab(),
      page: this.page(),
      pageSize: this.pageSize,
      search: this.search().trim() || undefined,
      requestType: this.requestType() || undefined,
      purpose: this.purpose() || undefined,
      dateFrom: this.dateFrom() || undefined,
      dateTo: this.dateTo() || undefined,
    }).subscribe({
      next: (page) => {
        this.rows.set(page.items);
        this.total.set(page.total);
        this.loading.set(false);
      },
      error: (error: HttpErrorResponse) => this.fail(error),
    });
  }

  protected go(page: number): void {
    this.page.set(page);
    this.reload();
  }

  protected openPolicy(): void {
    this.policyOpen.set(true);
    this.policyTab.set('loan');
    this.policyError.set('');
    document.body.style.overflow = 'hidden';
    this.api.policy().subscribe({
      next: (policy) => this.policy.set(policy),
      error: (error: HttpErrorResponse) => {
        const detail = (error.error as { detail?: string } | null)?.detail;
        this.policyError.set(detail || 'The loan policy could not be loaded.');
      },
    });
  }

  protected closePolicy(): void {
    this.policyOpen.set(false);
    document.body.style.overflow = '';
  }

  protected applyFromPolicy(): void {
    if (!this.policy()?.eligible) return;
    this.closePolicy();
    this.form.set({ ...blankLoan(), requestType: 'Loan' });
    this.applying.set(true);
  }

  protected purposeLabel(value: string): string {
    return value === 'Own marriage' ? "Employee's own marriage" : value;
  }

  protected purposeList(values: string[]): string {
    return values.map((value) => this.purposeLabel(value)).join(', ');
  }

  protected checkDetail(label: string): string {
    return this.policy()?.checks.find((item) => item.label === label)?.detail ?? '';
  }

  protected open(row: LoanRow): void {
    this.api.detail(row.id).subscribe({
      next: (detail) => {
        this.detail.set(detail);
        this.comments.set('');
        this.recommendation.set('Recommended');
      },
      error: (error: HttpErrorResponse) => this.fail(error),
    });
  }

  protected toggle(id: number, checked: boolean): void {
    this.selected.update((ids) => checked ? [...ids, id] : ids.filter((item) => item !== id));
  }

  protected submit(): void {
    const form = this.form();
    if (form.requestType === 'Loan' && form.purpose === 'Medical emergency' && !form.file) {
      this.error.set('A medical emergency needs a supporting document.');
      return;
    }
    const body = new FormData();
    body.set('requestType', form.requestType);
    body.set('purpose', form.purpose);
    body.set('amount', form.amount);
    body.set('requestDate', form.requestDate);
    if (form.neededOn) body.set('neededOn', form.neededOn);
    if (form.installments) body.set('installments', form.installments);
    body.set('remarks', form.remarks);
    if (form.file) body.set('file', form.file);
    this.api.submit(body).subscribe({
      next: () => {
        this.applying.set(false);
        this.form.set(blankLoan());
        this.snackBar.open('Request submitted', 'OK', { duration: 3000 });
        this.reload();
      },
      error: (error: HttpErrorResponse) => this.fail(error),
    });
  }

  protected sendRecommendation(): void {
    const detail = this.detail();
    if (!detail) return;
    this.api.recommend(detail.id, this.recommendation(), this.comments()).subscribe({
      next: (saved) => {
        this.detail.set(saved);
        this.snackBar.open(saved.status, 'OK', { duration: 3000 });
        this.reload();
      },
      error: (error: HttpErrorResponse) => this.fail(error),
    });
  }

  protected forwardSelected(): void {
    const ids = this.selected();
    if (!ids.length) return;
    if (!window.confirm(`Forward ${ids.length} eligible request(s) to the management committee?`)) return;
    this.api.recommendMany(ids, this.comments()).subscribe({
      next: (result) => {
        this.selected.set([]);
        this.snackBar.open(`${result.forwarded} forwarded to the committee`, 'OK', { duration: 3000 });
        this.reload();
      },
      error: (error: HttpErrorResponse) => this.fail(error),
    });
  }

  protected decide(approved: boolean): void {
    const detail = this.detail();
    if (!detail) return;
    if (!this.comments().trim()) {
      this.error.set('The committee decision needs remarks.');
      return;
    }
    this.api.committee(detail.id, approved, this.comments()).subscribe({
      next: (saved) => {
        this.detail.set(saved);
        this.snackBar.open(saved.status, 'OK', { duration: 3000 });
        this.reload();
      },
      error: (error: HttpErrorResponse) => this.fail(error),
    });
  }

  protected pay(): void {
    const detail = this.detail();
    if (!detail) return;
    this.api.disburse(detail.id, this.reference(), this.paidOn()).subscribe({
      next: (saved) => {
        this.detail.set(saved);
        this.snackBar.open(`${saved.applicationNo} disbursed`, 'OK', { duration: 3000 });
        this.reload();
      },
      error: (error: HttpErrorResponse) => this.fail(error),
    });
  }

  protected download(detail: LoanDetail): void {
    this.api.document(detail.id).subscribe({
      next: (blob) => {
        const url = URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = detail.documentName || 'document';
        link.click();
        URL.revokeObjectURL(url);
      },
      error: () => this.snackBar.open('The document could not be downloaded.', 'Dismiss', { duration: 4000 }),
    });
  }

  private fail(error: HttpErrorResponse): void {
    this.loading.set(false);
    const detail = (error.error as { detail?: string } | null)?.detail;
    this.error.set(detail || 'The loan request could not be completed.');
  }
}

function blankLoan() {
  return {
    requestType: 'Loan',
    purpose: 'Child education',
    amount: '',
    requestDate: new Date().toISOString().slice(0, 10),
    neededOn: '',
    installments: '6',
    remarks: '',
    file: null as File | null,
  };
}
