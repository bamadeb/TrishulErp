import { ChangeDetectionStrategy, Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButtonModule } from '@angular/material/button';
import { MatIconModule } from '@angular/material/icon';
import { MatProgressBar } from '@angular/material/progress-bar';
import { AuthStore } from '@trishul/core-auth';
import { RecruitmentApi } from '@trishul/hr-data-access';

type JoinTab = 'prejoining' | 'documents' | 'verification' | 'checklist' | 'communication' | 'activity';

@Component({
  selector: 'trishul-prejoining-panel',
  imports: [FormsModule, MatButtonModule, MatIconModule, MatProgressBar],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './prejoining-panel.component.html',
  styleUrl: './prejoining-panel.component.scss',
})
export class PrejoiningPanel {
  private readonly api = inject(RecruitmentApi);
  private readonly auth = inject(AuthStore);

  readonly candidateId = input<unknown>(null);
  readonly profile = input<Record<string, unknown> | null>(null);
  readonly refreshed = output<void>();
  readonly stageOpened = output<'profile' | 'screening' | 'interview' | 'selection' | 'offer' | 'onboarding'>();

  protected readonly track = ['Application', 'Screening', 'Interview', 'Selection', 'Offer', 'Pre-Joining', 'Onboarding'];
  protected readonly detail = signal<Record<string, unknown> | null>(null);
  protected readonly tab = signal<JoinTab>('prejoining');
  protected readonly focus = signal('');
  protected readonly loading = signal(false);
  readonly saving = signal(false);
  readonly error = signal('');
  readonly dateOpen = signal(false);
  readonly joiningDate = signal('');
  protected readonly rejectNote = signal('');
  protected readonly bgvStatus = signal('Pending');
  protected readonly bgvRemarks = signal('');
  constructor() {
    effect(() => {
      const id = Number(this.candidateId() || 0);
      if (!id) return;
      untracked(() => this.load(id));
    });
  }

  protected load(candidateId = Number(this.candidateId() || 0)): void {
    if (!candidateId) return;
    this.loading.set(true);
    this.error.set('');
    this.api.list('/prejoining', { candidateId, page: 1, pageSize: 5 }).subscribe({
      next: (data) => {
        const match = (data.items || []).find((row) => Number(row['candidateId']) === candidateId);
        if (!match) {
          this.loading.set(false);
          this.detail.set(null);
          this.error.set('No pre-joining record is stored for this candidate.');
          return;
        }
        this.api.get(`/prejoining/${match['id']}`).subscribe({
          next: (record) => {
            this.detail.set(record);
            this.bgvStatus.set(this.backgroundStatus());
            this.loading.set(false);
            const joining = String(this.caseRow()?.['expectedJoining'] || '').slice(0, 10);
            if (!this.dateOpen()) this.joiningDate.set(joining);
          },
          error: () => {
            this.loading.set(false);
            this.error.set('This pre-joining record could not be opened.');
          },
        });
      },
      error: () => {
        this.loading.set(false);
        this.error.set('Pre-joining records could not be loaded.');
      },
    });
  }

  protected caseRow(): Record<string, unknown> | null {
    const value = this.detail()?.['case'];
    return value && typeof value === 'object' ? value as Record<string, unknown> : null;
  }

  protected person(): Record<string, unknown> {
    const value = this.profile()?.['candidate'];
    return value && typeof value === 'object' ? value as Record<string, unknown> : {};
  }

  protected checklist(): Record<string, unknown>[] {
    const rows = this.detail()?.['checklist'];
    return Array.isArray(rows) ? rows as Record<string, unknown>[] : [];
  }

  protected documents(): Record<string, unknown>[] {
    const rows = this.detail()?.['documents'];
    return Array.isArray(rows) ? rows as Record<string, unknown>[] : [];
  }

  protected activity(): Record<string, unknown>[] {
    const rows = this.detail()?.['activity'];
    return Array.isArray(rows) ? rows as Record<string, unknown>[] : [];
  }

  protected offerStatus(): string {
    const offers = this.profile()?.['offers'];
    const offer = Array.isArray(offers) ? offers[0] as Record<string, unknown> : null;
    return String(offer?.['status'] || '—');
  }

  protected backgroundStatus(): string {
    return String(this.caseRow()?.['backgroundStatus'] || 'Pending');
  }

  protected verificationChecks(): Record<string, unknown>[] {
    const rows = this.detail()?.['checks'];
    return Array.isArray(rows) ? rows as Record<string, unknown>[] : [];
  }

  protected verificationProgress(): number {
    const total = Number(this.caseRow()?.['documentsTotal'] || 0);
    if (!total) return 0;
    return Math.round((Number(this.caseRow()?.['documentsVerified'] || 0) / total) * 100);
  }

  protected checkLabel(item: Record<string, unknown>): string {
    return item['verificationStatus'] === 'Rejected' ? 'Failed' : String(item['verificationStatus'] || 'Pending');
  }

  protected progress(): number {
    const row = this.caseRow();
    const total = Number(row?.['stepsTotal'] || 0);
    if (!total) return 0;
    return Math.round((Number(row?.['stepsDone'] || 0) / total) * 100);
  }

  completed(): boolean {
    return this.caseRow()?.['stage'] === 'Completed' || this.caseRow()?.['prejoiningStatus'] === 'Confirmed';
  }

  canManage(): boolean {
    return this.auth.hasPermission('hr.prejoining.manage') || this.auth.hasPermission('hr.background.manage');
  }

  protected canVerify(): boolean {
    return this.auth.hasPermission('hr.background.manage');
  }

  protected mandatoryPending(): Record<string, unknown>[] {
    return this.checklist().filter((row) => row['mandatory'] !== false && !['Submitted', 'Verified', 'Completed'].includes(String(row['status'] || '')));
  }

  canConfirm(): boolean {
    const row = this.caseRow();
    const joining = String(row?.['expectedJoining'] || row?.['confirmedOn'] || '').slice(0, 10);
    return this.canManage() && !this.saving() && !!joining && this.mandatoryPending().length === 0 && !this.handedOff();
  }

  private handedOff(): boolean {
    const status = this.profileApplicationStatus().toLowerCase();
    return status === 'onboarding' || status === 'joined' || status === 'hired';
  }

  private joiningLocked(): boolean {
    return this.completed() && this.handedOff();
  }

  readonly canCompleteJoin = computed(() => this.canConfirm());
  readonly canEditJoining = computed(() => this.canManage() && !this.saving() && !this.joiningLocked());

  protected trackState(index: number): 'done' | 'current' | 'wait' {
    const status = String(this.profileApplicationStatus() || '').toLowerCase();
    const onboard = status === 'onboarding' || status === 'joined' || status === 'hired';
    if (onboard) return index < 6 ? 'done' : 'current';
    if (this.completed()) return index <= 5 ? 'done' : 'wait';
    if (index < 5) return 'done';
    if (index === 5) return 'current';
    return 'wait';
  }

  blockReason(): string {
    const row = this.caseRow();
    if (!row || this.saving()) return '';
    const waiting = this.mandatoryPending().map((item) => `${item['name']} is ${item['status'] || 'Pending'}`);
    if (!String(row['expectedJoining'] || '').slice(0, 10)) waiting.push('the joining date is not saved');
    if (!waiting.length) return '';
    return `Complete Pre-Joining stays closed until ${waiting.join(', ')}. Background verification can continue after the candidate joins.`;
  }

  chooseTrack(index: number): void {
    const target = (['profile', 'screening', 'interview', 'selection', 'offer'] as const)[index];
    if (!target) {
      this.tab.set('prejoining');
      this.focus.set('');
      return;
    }
    this.stageOpened.emit(target);
  }

  protected openDocument(item: Record<string, unknown>): void {
    this.tab.set('documents');
    this.focus.set(String(item['documentTypeId'] || ''));
    this.rejectNote.set('');
  }

  protected actionLabel(item: Record<string, unknown>): string {
    return item['hasFile'] ? 'View' : 'Collect';
  }

  complete(): void {
    if (!this.canConfirm()) return;
    const row = this.caseRow();
    const joining = String(row?.['expectedJoining'] || row?.['confirmedOn'] || '').slice(0, 10);
    if (!row || !joining) return;
    if (row['prejoiningStatus'] === 'Confirmed') {
      this.openOnboarding();
      return;
    }
    this.saving.set(true);
    this.error.set('');
    this.api.post(`/prejoining/${row['id']}`, {
      status: 'Confirmed',
      expectedJoining: joining,
      confirmedOn: joining,
      remarks: row['remarks'] || null,
    }, true).subscribe({
      next: () => this.openOnboarding(),
      error: (err) => {
        this.saving.set(false);
        this.error.set(this.message(err, 'Pre-joining could not be completed.'));
      },
    });
  }

  openDate(): void {
    if (!this.caseRow() || !this.canManage() || this.saving() || this.joiningLocked()) return;
    this.joiningDate.set(String(this.caseRow()?.['expectedJoining'] || '').slice(0, 10));
    this.dateOpen.set(true);
  }

  saveDate(): void {
    const row = this.caseRow();
    const joining = this.joiningDate();
    if (!row || !joining || this.saving() || this.joiningLocked()) return;
    const status = String(row['prejoiningStatus'] || 'Pending');
    this.persist(status, joining, status === 'Confirmed' ? String(row['confirmedOn'] || joining).slice(0, 10) : '');
  }

  protected visibleDocuments(): Record<string, unknown>[] {
    const rows = this.documents();
    const focus = this.focus();
    if (!focus) return rows;
    return rows.filter((row) => String(row['documentTypeId']) === focus);
  }

  protected upload(item: Record<string, unknown>, event: Event): void {
    const file = (event.target as HTMLInputElement).files?.[0];
    const candidateId = Number(this.caseRow()?.['candidateId'] || this.candidateId() || 0);
    if (!file || !candidateId || !this.canManage() || this.saving()) return;
    this.saving.set(true);
    this.error.set('');
    this.api.uploadDocument(candidateId, file, Number(item['documentTypeId'])).subscribe({
      next: () => {
        this.saving.set(false);
        this.load();
        this.refreshed.emit();
      },
      error: (err) => {
        this.saving.set(false);
        this.error.set(this.message(err, 'The document could not be uploaded.'));
      },
    });
  }

  protected documentLabel(item: Record<string, unknown>): string {
    return String(item['status'] || 'Pending');
  }

  protected verifyDocument(item: Record<string, unknown>, status: 'Verified' | 'Rejected'): void {
    const id = Number(item['id'] || 0);
    if (status === 'Rejected' && this.focus() !== String(item['documentTypeId'] || '')) {
      this.focus.set(String(item['documentTypeId'] || ''));
      this.rejectNote.set('');
      this.error.set('Record why the document was rejected.');
      return;
    }
    const remarks = this.rejectNote().trim();
    if (!id || !this.canVerify() || this.saving()) return;
    if (status === 'Rejected' && !remarks) {
      this.error.set('Record why the document was rejected.');
      return;
    }
    this.saving.set(true);
    this.error.set('');
    this.api.post(`/documents/${id}/verify`, { verificationStatus: status, remarks: remarks || null }, true).subscribe({
      next: () => {
        this.saving.set(false);
        this.rejectNote.set('');
        this.load();
        this.refreshed.emit();
      },
      error: (err) => {
        this.saving.set(false);
        this.error.set(this.message(err, 'The document could not be updated.'));
      },
    });
  }

  protected download(item: Record<string, unknown>): void {
    const id = Number(item['id'] || 0);
    if (!id || !item['hasFile']) return;
    this.api.downloadDocument(id).subscribe({
      next: (blob) => {
        const url = URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = String(item['fileName'] || 'document');
        link.click();
        URL.revokeObjectURL(url);
      },
      error: () => this.error.set('The document could not be downloaded.'),
    });
  }

  protected saveVerification(): void {
    const id = Number(this.caseRow()?.['id'] || 0);
    if (!id || !this.canVerify() || this.saving()) return;
    this.saving.set(true);
    this.error.set('');
    this.api.post(`/background/${id}/status`, { status: this.bgvStatus(), remarks: this.bgvRemarks().trim() }, true).subscribe({
      next: () => {
        this.saving.set(false);
        this.bgvRemarks.set('');
        this.load();
        this.refreshed.emit();
      },
      error: (err) => {
        this.saving.set(false);
        this.error.set(this.message(err, 'Background verification could not be updated.'));
      },
    });
  }

  protected day(value: unknown): string {
    const text = String(value || '').slice(0, 10);
    if (!text) return '—';
    const date = new Date(`${text}T00:00:00`);
    if (Number.isNaN(date.getTime())) return text;
    return date.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
  }

  protected statusClass(status: unknown): string {
    const key = String(status || '').toLowerCase().replace(/\s+/g, '-');
    return `pj-chip pj-${key}`;
  }

  fromInput(event: Event): string {
    return (event.target as HTMLInputElement).value;
  }

  private profileApplicationStatus(): string {
    const applications = this.profile()?.['applications'];
    const application = Array.isArray(applications) ? applications[0] as Record<string, unknown> : null;
    return String(application?.['status'] || '');
  }

  private openOnboarding(): void {
    const offerId = Number(this.caseRow()?.['offerId'] || 0);
    if (!offerId) {
      this.saving.set(false);
      this.error.set('This pre-joining record has no accepted offer.');
      return;
    }
    this.saving.set(true);
    this.api.post('/onboarding', { offerId }, true).subscribe({
      next: () => {
        this.saving.set(false);
        this.stageOpened.emit('onboarding');
        this.refreshed.emit();
      },
      error: (err) => {
        this.saving.set(false);
        const detail = this.message(err, 'Onboarding could not be started.');
        if (detail.toLowerCase().includes('already exists')) {
          this.stageOpened.emit('onboarding');
          this.refreshed.emit();
          return;
        }
        this.error.set(detail);
      },
    });
  }

  private persist(status: string, joining: string, confirmedOn: string): void {
    const row = this.caseRow();
    if (!row || this.saving()) return;
    this.saving.set(true);
    this.error.set('');
    this.api.post(`/prejoining/${row['id']}`, {
      status,
      expectedJoining: joining,
      confirmedOn: confirmedOn || null,
      remarks: row['remarks'] || null,
    }, true).subscribe({
      next: () => {
        this.saving.set(false);
        this.dateOpen.set(false);
        this.load();
        this.refreshed.emit();
      },
      error: (err) => {
        this.saving.set(false);
        this.error.set(this.message(err, 'Pre-joining could not be updated.'));
      },
    });
  }

  private message(err: { error?: { detail?: unknown } }, fallback: string): string {
    return typeof err?.error?.detail === 'string' ? err.error.detail : fallback;
  }
}
