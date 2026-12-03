import { DatePipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatIconButton } from '@angular/material/button';
import { MatIcon } from '@angular/material/icon';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatSnackBar } from '@angular/material/snack-bar';
import { HasPermission } from '@trishul/core-auth';
import { BankDetailsApi, BankListItem, BankReview, BankStatus, BankSummary, SALARY_STRUCTURE_MANAGE } from '@trishul/hr-data-access';
import { PageHeader } from '@trishul/shared-ui';

const EMPTY: BankSummary = {
  employees: 0,
  pendingInitiation: 0,
  pendingEmployeeAction: 0,
  toBeReviewed: 0,
  approved: 0,
  rejected: 0,
};

@Component({
  selector: 'trishul-bank-details-page',
  imports: [DatePipe, FormsModule, HasPermission, MatIcon, MatIconButton, MatProgressBar, PageHeader],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './bank-details.page.html',
  styleUrl: './bank-details.page.scss',
})
export class BankDetailsPage {
  private readonly api = inject(BankDetailsApi);
  private readonly snackBar = inject(MatSnackBar);
  protected readonly manage = SALARY_STRUCTURE_MANAGE;
  protected readonly summary = signal<BankSummary>(EMPTY);
  protected readonly rows = signal<BankListItem[]>([]);
  protected readonly review = signal<BankReview | null>(null);
  protected readonly loading = signal(true);
  protected readonly saving = signal(false);
  protected readonly error = signal('');
  protected readonly search = signal('');
  protected readonly status = signal<BankStatus | ''>('');
  protected readonly department = signal('');
  protected readonly remarks = signal('');
  protected readonly proofUrl = signal('');

  protected readonly departments = computed(() =>
    [...new Set(this.rows().map((row) => row.department).filter((name): name is string => !!name))].sort(),
  );
  protected readonly visible = computed(() => {
    const term = this.search().trim().toLowerCase();
    const department = this.department();
    return this.rows().filter((row) => {
      const haystack = `${row.employeeCode} ${row.fullName} ${row.department ?? ''}`.toLowerCase();
      return (!term || haystack.includes(term)) && (!department || row.department === department);
    });
  });

  constructor() {
    this.reload();
  }

  protected reload(): void {
    this.loading.set(true);
    this.api.summary().subscribe({
      next: (summary) => this.summary.set(summary),
      error: () => undefined,
    });
    this.api.list(this.status()).subscribe({
      next: (page) => {
        this.rows.set(page.items);
        this.loading.set(false);
      },
      error: () => {
        this.error.set('Employee bank details could not be loaded.');
        this.loading.set(false);
      },
    });
  }

  protected filterStatus(status: BankStatus | ''): void {
    this.status.set(status);
    this.reload();
  }

  protected open(row: BankListItem): void {
    this.remarks.set('');
    this.proofUrl.set('');
    this.api.review(row.employeeId).subscribe({
      next: (review) => {
        this.review.set(review);
        if (review.proofFileName) {
          this.api.proof(row.employeeId).subscribe({
            next: (blob) => this.proofUrl.set(URL.createObjectURL(blob)),
            error: () => undefined,
          });
        }
      },
      error: () => this.snackBar.open('This bank record could not be opened.', 'OK', { duration: 3000 }),
    });
  }

  protected close(): void {
    const url = this.proofUrl();
    if (url) URL.revokeObjectURL(url);
    this.proofUrl.set('');
    this.review.set(null);
  }

  protected initiate(): void {
    this.saving.set(true);
    this.api.initiate().subscribe({
      next: (summary) => {
        this.summary.set(summary);
        this.saving.set(false);
        this.snackBar.open('Bank details data drive started.', 'OK', { duration: 3000 });
        this.reload();
      },
      error: (error: { error?: { detail?: string } }) => {
        this.saving.set(false);
        this.snackBar.open(this.detail(error, 'The data drive could not be started.'), 'OK', { duration: 4000 });
      },
    });
  }

  protected remind(): void {
    this.api.remind().subscribe({
      next: (result) => this.snackBar.open(`${result.queued} reminder${result.queued === 1 ? '' : 's'} queued.`, 'OK', { duration: 3000 }),
      error: () => this.snackBar.open('Reminders could not be queued.', 'OK', { duration: 3000 }),
    });
  }

  protected decide(action: 'approve' | 'reject' | 'return'): void {
    const review = this.review();
    if (!review || this.saving()) return;
    if (action !== 'approve' && !this.remarks().trim()) {
      this.error.set(action === 'reject' ? 'Rejection remarks are required.' : 'Correction remarks are required.');
      return;
    }
    this.saving.set(true);
    this.error.set('');
    this.api.decide(review.employeeId, action, this.remarks()).subscribe({
      next: () => {
        this.saving.set(false);
        this.snackBar.open(
          action === 'approve' ? 'Bank details approved.' : action === 'reject' ? 'Bank details rejected.' : 'Returned for correction.',
          'OK',
          { duration: 3000 },
        );
        this.close();
        this.reload();
      },
      error: (error: { error?: { detail?: string } }) => {
        this.saving.set(false);
        this.error.set(this.detail(error, 'The decision could not be saved.'));
      },
    });
  }

  protected tone(status: BankStatus): string {
    if (status === 'Approved') return 'ok';
    if (status === 'Rejected') return 'bad';
    if (status === 'To Be Reviewed') return 'info';
    if (status === 'Returned for Correction' || status === 'Pending Employee Action' || status === 'Draft') return 'warn';
    return 'muted';
  }

  private detail(error: { error?: { detail?: string } }, fallback: string): string {
    const detail = error.error?.detail;
    return typeof detail === 'string' && detail ? detail : fallback;
  }
}
