import { ChangeDetectionStrategy, Component, inject, OnInit, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButtonModule } from '@angular/material/button';
import { MatIconModule } from '@angular/material/icon';
import { Router } from '@angular/router';
import { AuthStore } from '@trishul/core-auth';
import { RecruitmentApi, RecruitmentFilters } from '@trishul/hr-data-access';

type CaseQueue = 'all' | 'In Progress' | 'Verified' | 'Failed' | 'On Hold' | 'Pending';

@Component({
  selector: 'trishul-background-verification-page',
  imports: [FormsModule, MatButtonModule, MatIconModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './background-verification.page.html',
  styleUrl: './background-verification.page.scss',
})
export class BackgroundVerificationPage implements OnInit {
  private readonly api = inject(RecruitmentApi);
  private readonly router = inject(Router);
  private readonly auth = inject(AuthStore);

  protected readonly rows = signal<Record<string, unknown>[]>([]);
  protected readonly counts = signal<Record<string, number>>({});
  protected readonly departments = signal<Record<string, unknown>[]>([]);
  protected readonly verifiers = signal<Record<string, unknown>[]>([]);
  protected readonly total = signal(0);
  protected readonly page = signal(1);
  protected readonly pageSize = signal(5);
  protected readonly queue = signal<CaseQueue>('all');
  protected readonly search = signal('');
  protected readonly departmentId = signal('');
  protected readonly verifierId = signal('');
  protected readonly joiningMonth = signal('');
  protected readonly loading = signal(false);
  protected readonly error = signal('');
  protected readonly detail = signal<Record<string, unknown> | null>(null);
  protected readonly tab = signal<'checks' | 'candidate' | 'activity'>('checks');
  protected readonly saving = signal(false);
  protected readonly detailError = signal('');
  protected readonly statusForm = signal('');
  protected readonly statusRemarks = signal('');
  protected readonly statusDate = signal('');

  ngOnInit(): void {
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
      joiningMonth: this.joiningMonth() || undefined,
      recruiterId: this.verifierId() ? Number(this.verifierId()) : '',
      page: this.page(),
      pageSize: this.pageSize(),
    };
    this.api.list('/background', filters).subscribe({
      next: (data) => {
        this.rows.set(data.items || []);
        this.total.set(Number(data.total || 0));
        this.counts.set((data.counts || {}) as Record<string, number>);
        this.verifiers.set(data.verifiers || []);
        this.loading.set(false);
      },
      error: () => {
        this.loading.set(false);
        this.error.set('Background verification cases could not be loaded.');
      },
    });
  }

  protected setQueue(queue: CaseQueue): void {
    this.queue.set(queue);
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
    this.detailError.set('');
    this.tab.set('checks');
    this.api.get(`/background/${row['id']}`).subscribe({
      next: (data) => this.detail.set(data),
      error: () => this.detailError.set('This verification case could not be opened.'),
    });
  }

  protected close(): void {
    this.detail.set(null);
    this.statusForm.set('');
  }

  protected canManage(): boolean {
    return this.auth.hasPermission('hr.background.manage');
  }

  protected checkLabel(item: Record<string, unknown>): string {
    return item['verificationStatus'] === 'Rejected' ? 'Failed' : String(item['verificationStatus'] || 'Pending');
  }

  protected checkDate(item: Record<string, unknown>): string {
    if (item['draftDate'] !== undefined) return String(item['draftDate'] || '');
    return String(item['verifiedAt'] || '').slice(0, 10);
  }

  protected saveCheck(item: Record<string, unknown>): void {
    if (!this.canManage() || this.saving()) return;
    const status = String(item['draftStatus'] || this.checkLabel(item));
    const remarks = String(item['draftRemarks'] ?? item['remarks'] ?? '').trim();
    const verifiedOn = String(item['draftDate'] ?? String(item['verifiedAt'] || '').slice(0, 10));
    if (status === 'Failed' && !remarks) {
      this.detailError.set('Record why this check failed.');
      return;
    }
    this.saving.set(true);
    this.detailError.set('');
    this.api.post(`/documents/${item['id']}/verify`, {
      verificationStatus: status === 'Failed' ? 'Rejected' : status,
      remarks,
      verifiedOn: verifiedOn || null,
    }, true).subscribe({
      next: () => this.refreshCase(),
      error: (err) => {
        this.saving.set(false);
        this.detailError.set(typeof err?.error?.detail === 'string' ? err.error.detail : 'The check could not be updated.');
      },
    });
  }

  protected uploadCheck(item: Record<string, unknown>, event: Event): void {
    const file = (event.target as HTMLInputElement).files?.[0];
    if (!file || !this.canManage() || this.saving()) return;
    const candidateId = Number(this.caseRow()?.['candidateId']);
    this.saving.set(true);
    this.detailError.set('');
    this.api.uploadDocument(candidateId, file, Number(item['documentTypeId'])).subscribe({
      next: () => this.refreshCase(),
      error: (err) => {
        this.saving.set(false);
        this.detailError.set(typeof err?.error?.detail === 'string' ? err.error.detail : 'The document could not be uploaded.');
      },
    });
  }

  protected canMarkVerified(): boolean {
    const row = this.caseRow();
    if (!row || !this.canManage()) return false;
    const total = Number(row['documentsTotal'] || 0);
    const verified = Number(row['documentsVerified'] || 0);
    return total > 0 && verified === total && String(row['caseStatus']) !== 'Verified';
  }

  protected markVerified(): void {
    if (!this.canMarkVerified()) {
      this.detailError.set('Complete every verification check before marking the case verified.');
      return;
    }
    if (!window.confirm('Mark this background verification as verified?')) return;
    this.persistStatus('Verified', String(this.caseRow()?.['statusRemarks'] || ''), new Date().toISOString().slice(0, 10));
  }

  protected beginStatus(event: Event): void {
    const select = event.target as HTMLSelectElement;
    const status = select.value;
    select.value = '';
    if (!status) return;
    if (status === 'Verified' && !this.canMarkVerified()) {
      this.detailError.set('Complete every verification check before marking the case verified.');
      return;
    }
    this.detailError.set('');
    this.statusForm.set(status);
    this.statusRemarks.set('');
    this.statusDate.set(new Date().toISOString().slice(0, 10));
  }

  protected cancelStatus(): void {
    this.statusForm.set('');
  }

  protected saveStatusForm(): void {
    const status = this.statusForm();
    if (!status || this.saving()) return;
    if ((status === 'Failed' || status === 'On Hold') && !this.statusRemarks().trim()) {
      this.detailError.set('Remarks are required for Failed and On Hold.');
      return;
    }
    if (status === 'Verified' && !window.confirm('Mark this background verification as verified?')) return;
    this.persistStatus(status, this.statusRemarks().trim(), this.statusDate());
  }

  protected initialize(): void {
    const row = this.caseRow();
    if (!row || !this.canManage() || this.saving()) return;
    this.saving.set(true);
    this.detailError.set('');
    this.api.post(`/background/${row['id']}/checklist`, {}, true).subscribe({
      next: (data) => {
        this.saving.set(false);
        this.detail.set(data);
        this.load();
      },
      error: (err) => {
        this.saving.set(false);
        this.detailError.set(typeof err?.error?.detail === 'string' ? err.error.detail : 'The checklist could not be created.');
      },
    });
  }

  protected initiate(): void {
    void this.router.navigate(['/hr/recruitment/offers'], { queryParams: { status: 'accepted' } });
  }

  protected caseRow(): Record<string, unknown> | null {
    const value = this.detail()?.['case'];
    return value && typeof value === 'object' ? value as Record<string, unknown> : null;
  }

  protected documents(): Record<string, unknown>[] {
    return this.asRows(this.detail()?.['documents']);
  }

  protected activity(): Record<string, unknown>[] {
    return this.asRows(this.detail()?.['activity']);
  }

  protected statusClass(status: unknown): string {
    const key = String(status || '').toLowerCase().replace(/\s+/g, '-');
    return `chip chip-${key}`;
  }

  protected progress(row: Record<string, unknown>): number {
    const total = Number(row['documentsTotal'] || 0);
    if (!total) return 0;
    return Math.round((Number(row['documentsVerified'] || 0) / total) * 100);
  }

  protected readiness(row: Record<string, unknown>): string {
    const status = String(row['caseStatus'] || '');
    if (status === 'Failed' || status === 'On Hold') return 'At Risk';
    const joining = String(row['expectedJoining'] || '').slice(0, 10);
    if (joining && joining < new Date().toISOString().slice(0, 10) && status !== 'Verified') return 'Delayed';
    return 'On Track';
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

  protected fromInput(event: Event): string {
    return (event.target as HTMLInputElement).value;
  }

  protected fromSelect(event: Event): string {
    return (event.target as HTMLSelectElement).value;
  }

  private persistStatus(status: string, remarks: string, verifiedOn: string): void {
    const row = this.caseRow();
    if (!row || this.saving()) return;
    this.saving.set(true);
    this.detailError.set('');
    this.api.post(`/background/${row['id']}/status`, { status, remarks, verifiedOn: verifiedOn || null }, true).subscribe({
      next: () => {
        this.saving.set(false);
        this.statusForm.set('');
        this.open(row);
        this.load();
      },
      error: (err) => {
        this.saving.set(false);
        this.detailError.set(typeof err?.error?.detail === 'string' ? err.error.detail : 'The case status could not be updated.');
      },
    });
  }

  private refreshCase(): void {
    this.saving.set(false);
    const id = this.caseRow()?.['id'];
    if (id) this.open({ id });
    this.load();
  }

  private asRows(value: unknown): Record<string, unknown>[] {
    return Array.isArray(value) ? value as Record<string, unknown>[] : [];
  }
}
