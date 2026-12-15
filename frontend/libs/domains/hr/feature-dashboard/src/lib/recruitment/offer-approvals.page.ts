import { ChangeDetectionStrategy, Component, inject, OnInit, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButtonModule } from '@angular/material/button';
import { MatIconModule } from '@angular/material/icon';
import { RecruitmentApi, RecruitmentFilters } from '@trishul/hr-data-access';

type Queue = 'pending' | 'approved' | 'rejected' | 'all';

@Component({
  selector: 'trishul-offer-approvals-page',
  imports: [FormsModule, MatButtonModule, MatIconModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './offer-approvals.page.html',
  styleUrl: './offer-approvals.scss',
})
export class OfferApprovalsPage implements OnInit {
  private readonly api = inject(RecruitmentApi);
  protected readonly rows = signal<Record<string, unknown>[]>([]);
  protected readonly counts = signal<Record<string, number>>({});
  protected readonly total = signal(0);
  protected readonly page = signal(1);
  protected readonly pageSize = 10;
  protected readonly queue = signal<Queue>('pending');
  protected readonly mine = signal(false);
  protected readonly search = signal('');
  protected readonly departmentId = signal('');
  protected readonly branchId = signal('');
  protected readonly designationId = signal('');
  protected readonly departments = signal<Record<string, unknown>[]>([]);
  protected readonly branches = signal<Record<string, unknown>[]>([]);
  protected readonly designations = signal<Record<string, unknown>[]>([]);
  protected readonly error = signal('');
  protected readonly loading = signal(false);
  protected readonly detail = signal<Record<string, unknown> | null>(null);
  protected readonly detailTab = signal<'details' | 'history'>('details');
  protected readonly comments = signal('');
  protected readonly detailError = signal('');
  protected readonly saving = signal(false);

  ngOnInit(): void {
    this.api.lookups().subscribe({
      next: (data) => {
        this.departments.set(this.asRows(data['departments']));
        this.branches.set(this.asRows(data['branches']));
        this.designations.set(this.asRows(data['designations']));
      },
    });
    this.load();
  }

  protected load(): void {
    this.loading.set(true);
    this.error.set('');
    const filters: RecruitmentFilters = {
      status: this.queue(),
      search: this.search().trim(),
      departmentId: this.departmentId() || undefined,
      branchId: this.branchId() || undefined,
      designationId: this.designationId() ? Number(this.designationId()) : '',
      mine: this.mine() ? 1 : 0,
      page: this.page(),
      pageSize: this.pageSize,
    };
    this.api.list('/offers/approvals', filters).subscribe({
      next: (data) => {
        this.rows.set(data.items || []);
        this.total.set(Number(data.total || 0));
        const counts = (data.counts || {}) as Record<string, number>;
        this.counts.set(counts);
        this.loading.set(false);
      },
      error: () => {
        this.loading.set(false);
        this.error.set('Offer approvals could not be loaded.');
      },
    });
  }

  protected setQueue(queue: Queue): void {
    this.queue.set(queue);
    this.mine.set(false);
    this.page.set(1);
    this.load();
  }

  protected showMine(): void {
    this.queue.set('pending');
    this.mine.set(true);
    this.page.set(1);
    this.load();
  }

  protected applyFilters(): void {
    this.page.set(1);
    this.load();
  }

  protected showPage(page: number): void {
    if (page < 1 || page > this.pageCount()) return;
    this.page.set(page);
    this.load();
  }

  protected pageCount(): number {
    return Math.max(1, Math.ceil(this.total() / this.pageSize));
  }

  protected open(row: Record<string, unknown>): void {
    this.detailError.set('');
    this.comments.set('');
    this.detailTab.set('details');
    this.saving.set(false);
    this.api.get(`/offers/${row['id']}/approval`).subscribe({
      next: (data) => this.detail.set(data),
      error: () => this.detailError.set('This offer could not be opened.'),
    });
  }

  protected close(): void {
    this.detail.set(null);
    this.comments.set('');
    this.detailError.set('');
  }

  protected decide(action: 'Approved' | 'Rejected'): void {
    const offer = this.offer();
    const comments = this.comments().trim();
    if (!offer || !comments || this.saving()) {
      this.detailError.set('Enter a comment before you approve or reject.');
      return;
    }
    this.saving.set(true);
    this.detailError.set('');
    this.api.post(`/offers/${offer['id']}/decide`, { action, comments }, true).subscribe({
      next: () => {
        this.saving.set(false);
        this.close();
        this.load();
      },
      error: (err) => {
        this.saving.set(false);
        this.detailError.set(err?.error?.detail || 'The decision could not be saved.');
      },
    });
  }

  protected offer(): Record<string, unknown> | null {
    const value = this.detail()?.['offer'];
    return value && typeof value === 'object' ? value as Record<string, unknown> : null;
  }

  protected history(): Record<string, unknown>[] {
    const value = this.detail()?.['history'];
    return Array.isArray(value) ? value as Record<string, unknown>[] : [];
  }

  protected canApprove(): boolean {
    return this.detail()?.['canApprove'] === true;
  }

  protected canReject(): boolean {
    return this.detail()?.['canReject'] === true;
  }

  protected levelText(row: Record<string, unknown>): string {
    const level = Number(row['approvalLevel'] || 0);
    const count = Number(row['levelCount'] || 0);
    if (!level) return '—';
    return count > 0 ? `Level ${level} of ${count}` : `Level ${level}`;
  }

  protected money(value: unknown): string {
    const amount = Number(value);
    if (!Number.isFinite(amount) || amount <= 0) return '—';
    return `₹ ${amount.toLocaleString('en-IN')}`;
  }

  protected when(value: unknown): string {
    const date = new Date(String(value || '').replace(' ', 'T'));
    if (Number.isNaN(date.getTime())) return '—';
    return date.toLocaleString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', hour: 'numeric', minute: '2-digit' });
  }

  protected day(value: unknown): string {
    const text = String(value || '').slice(0, 10);
    if (!text) return '—';
    const date = new Date(`${text}T00:00:00`);
    if (Number.isNaN(date.getTime())) return text;
    return date.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
  }

  protected initials(name: unknown): string {
    const parts = String(name || '').trim().split(/\s+/).filter(Boolean).slice(0, 2);
    return parts.map((part) => part[0]?.toUpperCase() || '').join('') || '?';
  }

  protected statusClass(status: unknown): string {
    const key = String(status || '').toLowerCase();
    if (key.includes('reject') || key.includes('sent back')) return 'chip chip-rejected';
    if (key === 'pending approval' || key === 'pending') return 'chip chip-pending';
    if (key.includes('approv') || key === 'sent' || key === 'accepted' || key === 'released') return 'chip chip-approved';
    return 'chip chip-draft';
  }

  protected fromInput(event: Event): string {
    return (event.target as HTMLInputElement).value;
  }

  protected fromSelect(event: Event): string {
    return (event.target as HTMLSelectElement).value;
  }

  private asRows(value: unknown): Record<string, unknown>[] {
    return Array.isArray(value) ? value as Record<string, unknown>[] : [];
  }
}
