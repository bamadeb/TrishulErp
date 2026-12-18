import { ChangeDetectionStrategy, Component, inject, OnInit, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButtonModule } from '@angular/material/button';
import { MatIconModule } from '@angular/material/icon';
import { ActivatedRoute, Router } from '@angular/router';
import { AuthStore } from '@trishul/core-auth';
import { RecruitmentApi, RecruitmentFilters } from '@trishul/hr-data-access';

type JoinQueue = 'all' | 'Not Started' | 'In Progress' | 'Completed' | 'Overdue';

@Component({
  selector: 'trishul-prejoining-page',
  imports: [FormsModule, MatButtonModule, MatIconModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './prejoining.page.html',
  styleUrl: './prejoining.page.scss',
})
export class PrejoiningPage implements OnInit {
  private readonly api = inject(RecruitmentApi);
  private readonly auth = inject(AuthStore);
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);
  private focusCandidateId = 0;

  protected readonly rows = signal<Record<string, unknown>[]>([]);
  protected readonly counts = signal<Record<string, number>>({});
  protected readonly departments = signal<Record<string, unknown>[]>([]);
  protected readonly total = signal(0);
  protected readonly page = signal(1);
  protected readonly pageSize = signal(5);
  protected readonly queue = signal<JoinQueue>('all');
  protected readonly search = signal('');
  protected readonly departmentId = signal('');
  protected readonly joiningMonth = signal('');
  protected readonly loading = signal(false);
  protected readonly error = signal('');
  protected readonly detail = signal<Record<string, unknown> | null>(null);
  protected readonly tab = signal<'checklist' | 'documents' | 'activity'>('checklist');
  protected readonly saving = signal(false);
  protected readonly detailError = signal('');
  protected readonly statusForm = signal('');
  protected readonly statusRemarks = signal('');
  protected readonly statusDate = signal('');
  protected readonly starters = signal<Record<string, unknown>[]>([]);
  protected readonly startOpen = signal(false);
  protected readonly startError = signal('');

  ngOnInit(): void {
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
      joiningMonth: this.joiningMonth() || undefined,
      page: this.page(),
      pageSize: this.pageSize(),
      candidateId: this.focusCandidateId || undefined,
    };
    const focus = this.focusCandidateId;
    this.api.list('/prejoining', filters).subscribe({
      next: (data) => {
        this.rows.set(data.items || []);
        this.total.set(Number(data.total || 0));
        this.counts.set((data.counts || {}) as Record<string, number>);
        this.loading.set(false);
        if (!focus) return;
        this.focusCandidateId = 0;
        const match = (data.items || []).find((row) => Number(row['candidateId']) === focus);
        if (match) this.open(match);
        else this.error.set('No pre-joining record is stored for this candidate.');
        this.load();
      },
      error: () => {
        this.loading.set(false);
        this.error.set('Pre-joining records could not be loaded.');
      },
    });
  }

  protected setQueue(queue: JoinQueue): void {
    this.queue.set(queue);
    this.page.set(1);
    this.load();
  }

  protected clearFilters(): void {
    this.search.set('');
    this.departmentId.set('');
    this.joiningMonth.set('');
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

  protected openCandidate(row: Record<string, unknown>): void {
    const id = Number(row['candidateId'] || 0);
    if (!id) return;
    void this.router.navigate(['/hr/recruitment/candidates'], { queryParams: { candidateId: id, tab: 'prejoining' } });
  }

  protected open(row: Record<string, unknown>): void {
    this.detailError.set('');
    this.tab.set('checklist');
    this.statusForm.set('');
    this.api.get(`/prejoining/${row['id']}`).subscribe({
      next: (data) => this.detail.set(data),
      error: () => this.detailError.set('This pre-joining record could not be opened.'),
    });
  }

  protected close(): void {
    this.detail.set(null);
    this.statusForm.set('');
  }

  protected canManage(): boolean {
    return this.auth.hasPermission('hr.prejoining.manage') || this.auth.hasPermission('hr.background.manage');
  }

  protected start(): void {
    this.startError.set('');
    this.api.get('/prejoining/starters').subscribe({
      next: (data) => {
        const items = this.asRows(data['items']);
        this.starters.set(items);
        if (items.length === 1) {
          this.chooseStarter(items[0]);
          return;
        }
        this.detail.set(null);
        this.startOpen.set(true);
      },
      error: () => {
        this.detail.set(null);
        this.startOpen.set(true);
        this.startError.set('Accepted offers could not be loaded.');
      },
    });
  }

  protected closeStart(): void {
    this.startOpen.set(false);
  }

  protected chooseStarter(item: Record<string, unknown>): void {
    const existing = Number(item['prejoiningId'] || 0);
    if (existing) {
      this.startOpen.set(false);
      this.open({ id: existing });
      return;
    }
    if (!this.canManage() || this.saving()) return;
    this.saving.set(true);
    this.startError.set('');
    this.api.post('/prejoining/start', { offerId: item['offerId'] }, true).subscribe({
      next: (data) => {
        this.saving.set(false);
        this.startOpen.set(false);
        this.open({ id: data['id'] });
        this.load();
      },
      error: (err) => {
        this.saving.set(false);
        this.startError.set(typeof err?.error?.detail === 'string' ? err.error.detail : 'Pre-joining could not be started.');
      },
    });
  }

  protected caseRow(): Record<string, unknown> | null {
    const value = this.detail()?.['case'];
    return value && typeof value === 'object' ? value as Record<string, unknown> : null;
  }

  protected checklist(): Record<string, unknown>[] {
    return this.asRows(this.detail()?.['checklist']);
  }

  protected documents(): Record<string, unknown>[] {
    return this.asRows(this.detail()?.['documents']);
  }

  protected activity(): Record<string, unknown>[] {
    return this.asRows(this.detail()?.['activity']);
  }

  protected progress(row: Record<string, unknown>): number {
    const total = Number(row['stepsTotal'] || 0);
    if (!total) return 0;
    return Math.round((Number(row['stepsDone'] || 0) / total) * 100);
  }

  protected barClass(stage: unknown): string {
    const key = String(stage || '').toLowerCase().replace(/\s+/g, '-');
    return `progress progress-${key}`;
  }

  protected statusClass(status: unknown): string {
    const key = String(status || '').toLowerCase().replace(/\s+/g, '-');
    return `chip chip-${key}`;
  }

  protected stepIcon(status: unknown): string {
    if (status === 'Completed') return 'check_circle';
    if (status === 'In Progress') return 'schedule';
    if (status === 'Failed') return 'cancel';
    return 'radio_button_unchecked';
  }

  protected pendingDocuments(): boolean {
    return this.checklist().some((item) => item['mandatory'] !== false && !['Submitted', 'Verified', 'Completed'].includes(String(item['status'] || '')));
  }

  protected joiningOpen(): boolean {
    return this.caseRow()?.['stage'] !== 'Completed';
  }

  protected backgroundOpen(): boolean {
    const status = String(this.caseRow()?.['backgroundStatus'] || '');
    return status !== '' && status !== 'Verified';
  }

  protected confirmForm(): void {
    const joining = String(this.caseRow()?.['expectedJoining'] || '').slice(0, 10);
    this.statusForm.set('Completed');
    this.statusRemarks.set('');
    this.statusDate.set(joining || new Date().toISOString().slice(0, 10));
  }

  protected beginStatus(event: Event): void {
    const select = event.target as HTMLSelectElement;
    const status = select.value;
    select.value = '';
    if (!status) return;
    this.detailError.set('');
    this.statusForm.set(status);
    this.statusRemarks.set('');
    const joining = String(this.caseRow()?.['expectedJoining'] || '').slice(0, 10);
    this.statusDate.set(joining || new Date().toISOString().slice(0, 10));
  }

  protected cancelStatus(): void {
    this.statusForm.set('');
  }

  protected saveStatusForm(): void {
    const status = this.statusForm();
    if (!status || this.saving()) return;
    if (status === 'On Hold' && !this.statusRemarks().trim()) {
      this.detailError.set('Record why pre-joining is on hold.');
      return;
    }
    if (status === 'Completed' && !this.statusDate()) {
      this.detailError.set('Record the date the candidate confirmed joining.');
      return;
    }
    this.persist(status, this.statusRemarks().trim(), this.statusDate());
  }

  protected complete(): void {
    const row = this.caseRow();
    if (!row || !this.canManage() || row['stage'] === 'Completed' || this.saving()) return;
    this.detailError.set('');
    this.confirmForm();
  }

  protected upload(item: Record<string, unknown>, event: Event): void {
    const file = (event.target as HTMLInputElement).files?.[0];
    const candidateId = Number(this.caseRow()?.['candidateId']);
    if (!file || !candidateId || !this.canManage() || this.saving()) return;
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

  private persist(status: string, remarks: string, joiningDate: string): void {
    const row = this.caseRow();
    if (!row || this.saving()) return;
    const mapped = status === 'Not Started' ? 'Pending' : status === 'In Progress' ? 'Documents Pending' : status === 'On Hold' ? 'Postponed' : 'Confirmed';
    this.saving.set(true);
    this.detailError.set('');
    this.api.post(`/prejoining/${row['id']}`, {
      status: mapped,
      expectedJoining: joiningDate || row['expectedJoining'] || null,
      confirmedOn: mapped === 'Confirmed' ? joiningDate : null,
      remarks: remarks || null,
    }, true).subscribe({
      next: () => {
        this.saving.set(false);
        this.statusForm.set('');
        this.open(row);
        this.load();
      },
      error: (err) => {
        this.saving.set(false);
        this.detailError.set(typeof err?.error?.detail === 'string' ? err.error.detail : 'Pre-joining could not be updated.');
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
