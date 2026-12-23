import { ChangeDetectionStrategy, Component, inject, OnInit, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButtonModule } from '@angular/material/button';
import { MatIconModule } from '@angular/material/icon';
import { MatProgressBar } from '@angular/material/progress-bar';
import { ActivatedRoute, Router } from '@angular/router';
import { AuthStore } from '@trishul/core-auth';
import { RecruitmentApi, RecruitmentFilters } from '@trishul/hr-data-access';

type OfferQueue = 'all' | 'approval' | 'approved' | 'sent' | 'accepted' | 'declined' | 'awaiting' | 'expired' | 'expiring';
type OfferPhase = 'approval' | 'approved' | 'sent' | 'final' | 'other';

@Component({
  selector: 'trishul-offer-management-page',
  imports: [FormsModule, MatButtonModule, MatIconModule, MatProgressBar],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './offer-management.page.html',
  styleUrl: './offer-management.page.scss',
})
export class OfferManagementPage implements OnInit {
  private readonly api = inject(RecruitmentApi);
  private readonly router = inject(Router);
  private readonly route = inject(ActivatedRoute);
  private readonly auth = inject(AuthStore);

  protected readonly rows = signal<Record<string, unknown>[]>([]);
  protected readonly counts = signal<Record<string, number>>({});
  protected readonly openings = signal<Record<string, unknown>[]>([]);
  protected readonly departments = signal<Record<string, unknown>[]>([]);
  protected readonly total = signal(0);
  protected readonly page = signal(1);
  protected readonly pageSize = signal(5);
  protected readonly queue = signal<OfferQueue>('all');
  protected readonly search = signal('');
  protected readonly departmentId = signal('');
  protected readonly requisitionId = signal('');
  protected readonly loading = signal(true);
  protected readonly error = signal('');
  protected readonly selected = signal<Record<string, unknown> | null>(null);
  protected readonly detail = signal<Record<string, unknown> | null>(null);
  protected readonly approvalRemarks = signal('');
  protected readonly response = signal<'Accepted' | 'Declined' | 'Awaiting'>('Accepted');
  protected readonly acceptanceDate = signal('');
  protected readonly method = signal('Email');
  protected readonly remarks = signal('');
  protected readonly fileName = signal('');
  protected readonly saving = signal(false);
  protected readonly detailError = signal('');
  private file: File | null = null;
  private focusCandidateId = 0;

  ngOnInit(): void {
    const status = this.route.snapshot.queryParamMap.get('status') || '';
    if (status === 'approval' || status === 'approved' || status === 'sent' || status === 'accepted' || status === 'declined' || status === 'awaiting' || status === 'expired' || status === 'expiring') {
      this.queue.set(status);
    }
    this.focusCandidateId = Number(this.route.snapshot.queryParamMap.get('candidateId') || 0);
    this.api.lookups().subscribe({
      next: (data) => this.departments.set(this.asRows(data['departments'])),
    });
    this.load();
  }

  protected load(): void {
    this.loading.set(true);
    this.error.set('');
    const filters: RecruitmentFilters = {
      status: this.queue() === 'all' ? undefined : this.queue(),
      search: this.search().trim(),
      departmentId: this.departmentId() || undefined,
      requisitionId: this.requisitionId() ? Number(this.requisitionId()) : '',
      page: this.page(),
      pageSize: this.pageSize(),
      candidateId: this.focusCandidateId || undefined,
    };
    const focus = this.focusCandidateId;
    this.api.list('/offers', filters).subscribe({
      next: (data) => {
        this.rows.set(data.items || []);
        this.total.set(Number(data.total || 0));
        this.counts.set((data.counts || {}) as Record<string, number>);
        this.openings.set(this.asRows(data['openings']));
        this.loading.set(false);
        if (!focus) return;
        this.focusCandidateId = 0;
        const match = (data.items || []).find((row) => Number(row['candidateId']) === focus);
        if (match) this.open(match);
        else this.error.set('No offer is stored for this candidate.');
        this.load();
      },
      error: () => {
        this.loading.set(false);
        this.error.set('Offers could not be loaded.');
      },
    });
  }

  protected setQueue(queue: OfferQueue): void {
    this.queue.set(queue);
    this.page.set(1);
    this.load();
  }

  protected applyFilters(): void {
    this.page.set(1);
    this.load();
  }

  protected clearFilters(): void {
    this.search.set('');
    this.departmentId.set('');
    this.requisitionId.set('');
    this.applyFilters();
  }

  protected showPage(page: number): void {
    if (page < 1 || page > this.pageCount()) return;
    this.page.set(page);
    this.load();
  }

  protected changePageSize(size: string): void {
    this.pageSize.set(Number(size) || 5);
    this.page.set(1);
    this.load();
  }

  protected pageCount(): number {
    return Math.max(1, Math.ceil(this.total() / this.pageSize()));
  }

  protected pages(): number[] {
    return Array.from({ length: this.pageCount() }, (_, index) => index + 1);
  }

  protected count(key: string): number {
    return Number(this.counts()[key] || 0);
  }

  protected open(row: Record<string, unknown>): void {
    this.selected.set(row);
    this.detail.set(null);
    this.detailError.set('');
    this.file = null;
    this.fileName.set('');
    this.remarks.set('');
    this.approvalRemarks.set('');
    this.method.set('Email');
    this.acceptanceDate.set(new Date().toISOString().slice(0, 10));
    const status = String(row['status'] || '');
    this.response.set(status === 'Declined' ? 'Declined' : status === 'Accepted' ? 'Accepted' : 'Awaiting');
    this.api.get(`/offers/${row['id']}/approval`).subscribe({
      next: (data) => this.detail.set(data),
      error: () => this.detailError.set('This offer could not be opened.'),
    });
  }

  protected close(): void {
    this.selected.set(null);
    this.detail.set(null);
    this.detailError.set('');
  }

  protected offer(): Record<string, unknown> | null {
    const value = this.detail()?.['offer'];
    return value && typeof value === 'object' ? value as Record<string, unknown> : null;
  }

  protected phase(): OfferPhase {
    const status = String(this.offer()?.['status'] || this.selected()?.['status'] || '');
    const source = this.offer() || this.selected();
    if (status === 'Pending Approval' || status === 'On Hold') return 'approval';
    if (status === 'Approved') return 'approved';
    if ((status === 'Sent' || status === 'Released') && source && this.isExpired(source)) return 'final';
    if (status === 'Sent' || status === 'Released') return 'sent';
    if (status === 'Accepted' || status === 'Declined' || status === 'Expired' || status === 'Withdrawn') return 'final';
    return 'other';
  }

  protected canApprove(): boolean {
    return this.detail()?.['canApprove'] === true;
  }

  protected canReject(): boolean {
    return this.detail()?.['canReject'] === true;
  }

  protected canSend(): boolean {
    return this.phase() === 'approved' && this.detail()?.['canSend'] === true;
  }

  protected canUpdate(): boolean {
    return this.phase() === 'sent' && this.detail()?.['canRespond'] === true;
  }

  protected approvalHistory(): Record<string, unknown>[] {
    const value = this.detail()?.['history'];
    return Array.isArray(value) ? value as Record<string, unknown>[] : [];
  }

  protected responseHistory(): Record<string, unknown>[] {
    const value = this.detail()?.['responseHistory'];
    return Array.isArray(value) ? value as Record<string, unknown>[] : [];
  }

  protected approverLine(): string {
    const name = String(this.detail()?.['pendingApprover'] || '').trim();
    const role = String(this.detail()?.['pendingApproverRole'] || '').trim();
    if (name && role) return `${name} (${role})`;
    return name || 'the assigned approver';
  }

  protected levelText(): string {
    const level = Number(this.detail()?.['pendingLevel'] || this.offer()?.['approvalLevel'] || 0);
    const count = Number(this.offer()?.['levelCount'] || 0);
    if (!level) return '—';
    return count > 0 ? `Level ${level} of ${count}` : `Level ${level}`;
  }

  protected drawerTitle(): string {
    const phase = this.phase();
    if (phase === 'approval') return 'Offer Approval';
    if (phase === 'approved') return 'Approved Offer';
    if (phase === 'sent') return 'Update Offer Status';
    return 'Offer Status';
  }

  protected chooseFile(event: Event): void {
    const input = event.target as HTMLInputElement;
    this.file = input.files?.[0] || null;
    this.fileName.set(this.file?.name || '');
  }

  protected clearFile(): void {
    this.file = null;
    this.fileName.set('');
  }

  protected decide(action: 'Approved' | 'Rejected'): void {
    const row = this.selected();
    const remarks = this.approvalRemarks().trim();
    if (!row || this.saving()) return;
    if ((action === 'Approved' && !this.canApprove()) || (action === 'Rejected' && !this.canReject())) return;
    if (!remarks) {
      this.detailError.set('Enter the approval remarks.');
      return;
    }
    this.saving.set(true);
    this.detailError.set('');
    this.api.post(`/offers/${row['id']}/decide`, { action, comments: remarks }, true).subscribe({
      next: () => this.finishUpdate(),
      error: (err) => {
        this.saving.set(false);
        this.detailError.set(typeof err?.error?.detail === 'string' ? err.error.detail : 'The decision could not be saved.');
      },
    });
  }

  protected sendOffer(): void {
    const row = this.selected();
    if (!row || !this.canSend() || this.saving()) return;
    this.saving.set(true);
    this.detailError.set('');
    this.api.post(`/offers/${row['id']}/release`, {}, true).subscribe({
      next: () => this.finishUpdate(),
      error: (err) => {
        this.saving.set(false);
        this.detailError.set(typeof err?.error?.detail === 'string' ? err.error.detail : 'The offer could not be sent.');
      },
    });
  }

  protected updateStatus(): void {
    const row = this.selected();
    if (!row || !this.canUpdate() || this.saving()) return;
    if (this.response() === 'Awaiting') {
      this.detailError.set('This offer is already awaiting the candidate’s response.');
      return;
    }
    const remarks = this.remarks().trim();
    if (this.response() === 'Declined' && !remarks) {
      this.detailError.set('Enter the reason the candidate declined.');
      return;
    }
    if (this.response() === 'Accepted' && !this.acceptanceDate()) {
      this.detailError.set('Enter the acceptance date.');
      return;
    }
    const note = [
      this.response() === 'Accepted' ? `Acceptance date: ${this.acceptanceDate()}` : '',
      this.method() ? `Method: ${this.method()}` : '',
      remarks,
    ].filter(Boolean).join('. ');
    this.saving.set(true);
    this.detailError.set('');
    this.api.post(`/offers/${row['id']}/response`, { status: this.response(), comments: note }, true).subscribe({
      next: () => {
        const candidateId = Number(row['candidateId'] || 0);
        if (this.file && candidateId) {
          this.api.uploadDocument(candidateId, this.file).subscribe({
            next: () => this.finishUpdate(),
            error: () => this.finishUpdate(),
          });
          return;
        }
        this.finishUpdate();
      },
      error: (err) => {
        this.saving.set(false);
        this.detailError.set(typeof err?.error?.detail === 'string' ? err.error.detail : 'The offer status could not be updated.');
      },
    });
  }

  protected createOffer(): void {
    void this.router.navigate(['/hr/recruitment/candidates'], { queryParams: { status: 'selected' } });
  }

  protected viewProfile(row: Record<string, unknown>): void {
    void this.router.navigate(['/hr/recruitment/candidates'], {
      queryParams: { candidateId: row['candidateId'], status: 'offer', tab: 'offer' },
    });
  }

  protected preview(row: Record<string, unknown>): void {
    this.api.offerLetter(Number(row['id'])).subscribe({
      next: (blob) => {
        const url = URL.createObjectURL(blob);
        window.open(url, '_blank', 'noopener');
        setTimeout(() => URL.revokeObjectURL(url), 60_000);
      },
      error: () => {
        const message = 'The offer letter could not be opened.';
        if (this.selected()) this.detailError.set(message);
        else this.error.set(message);
      },
    });
  }

  protected initials(name: unknown): string {
    const parts = String(name || '').trim().split(/\s+/).filter(Boolean).slice(0, 2);
    return parts.map((part) => part[0]?.toUpperCase() || '').join('') || '?';
  }

  protected day(value: unknown): string {
    const text = String(value || '').slice(0, 10);
    if (!text) return '—';
    const date = new Date(`${text}T00:00:00`);
    if (Number.isNaN(date.getTime())) return text;
    return date.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
  }

  protected statusLabel(row: Record<string, unknown>): string {
    const status = String(row['status'] || '');
    if (this.isExpired(row)) return 'Expired';
    if (status === 'Released') return 'Sent';
    if (status === 'Pending Approval') return 'Awaiting Approval';
    return status || '—';
  }

  protected statusClass(row: Record<string, unknown>): string {
    const label = this.statusLabel(row);
    if (label === 'Accepted' || label === 'Approved') return 'chip chip-accepted';
    if (label === 'Declined' || label === 'Expired' || label === 'Rejected') return 'chip chip-declined';
    if (label === 'Awaiting Approval') return 'chip chip-approval';
    if (label === 'Sent') return 'chip chip-sent';
    if (label === 'Awaiting') return 'chip chip-awaiting';
    return 'chip';
  }

  protected money(value: unknown): string {
    const amount = Number(value);
    if (!Number.isFinite(amount) || amount <= 0) return '—';
    return `₹ ${amount.toLocaleString('en-IN')}`;
  }

  private isExpired(row: Record<string, unknown>): boolean {
    const status = String(row['status'] || '');
    const until = String(row['validUntil'] || '').slice(0, 10);
    return status === 'Expired' || ((status === 'Sent' || status === 'Released') && !!until && until < new Date().toISOString().slice(0, 10));
  }

  protected fromInput(event: Event): string {
    return (event.target as HTMLInputElement).value;
  }

  protected fromSelect(event: Event): string {
    return (event.target as HTMLSelectElement).value;
  }

  private finishUpdate(): void {
    this.saving.set(false);
    this.close();
    this.load();
  }

  private asRows(value: unknown): Record<string, unknown>[] {
    return Array.isArray(value) ? value as Record<string, unknown>[] : [];
  }
}
