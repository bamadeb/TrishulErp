import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { MatIcon } from '@angular/material/icon';
import { EmployeeAssetsPanel } from '../employees/employee-assets.panel';
import { AuthStore } from '@trishul/core-auth';
import { SeparationApi, SeparationDetail, SeparationList, SeparationRow } from '@trishul/hr-data-access';

type Section = 'requests' | 'clearance' | 'settlement' | 'reports' | 'mine';
type DrawerTab = 'details' | 'workflow' | 'clearance' | 'settlement' | 'documents' | 'activity';

@Component({
  selector: 'trishul-separation-page',
  imports: [MatIcon, EmployeeAssetsPanel],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './separation.page.html',
  styleUrl: './separation.page.scss',
})
export class SeparationPage {
  private readonly api = inject(SeparationApi);
  private readonly route = inject(ActivatedRoute);
  private readonly auth = inject(AuthStore);
  protected readonly canHr = computed(() => this.auth.hasPermission('hr.management.view'));

  protected readonly section = signal<Section>('requests');
  protected readonly list = signal<SeparationList | null>(null);
  protected readonly loading = signal(false);
  protected readonly error = signal('');
  protected readonly search = signal('');
  protected readonly department = signal('All');
  protected readonly separationType = signal('All');
  protected readonly status = signal('All');
  protected readonly tab = signal('all');
  protected readonly detail = signal<SeparationDetail | null>(null);
  protected readonly drawerTab = signal<DrawerTab>('details');
  protected readonly saving = signal(false);
  protected readonly remarks = signal('');
  protected readonly approvedDay = signal('');
  protected readonly editing = signal(false);
  protected readonly formError = signal('');
  protected readonly form = signal({
    employeeCode: '',
    separationType: 'Resignation',
    reason: '',
    proposedLastWorking: '',
    noticeDays: 30,
    noticeWaiver: false,
    remarks: '',
  });

  protected readonly steps = [
    'Resignation Submitted',
    'Manager Approval',
    'HOD Approval',
    'HR Approval',
    'Notice Period',
    'Exit Clearance',
    'F&F Settlement',
    'Separation Completed',
  ];

  constructor() {
    this.route.data.subscribe((data) => {
      const section = (data['section'] as Section) || 'requests';
      this.section.set(section);
      this.tab.set(section === 'clearance' ? 'clearance' : section === 'settlement' ? 'settlement' : 'all');
      this.detail.set(null);
      this.load();
    });
  }

  protected load(): void {
    this.loading.set(true);
    this.error.set('');
    const section = this.section();
    this.api.list({
      mine: section === 'mine' ? 1 : 0,
      search: this.search(),
      department: this.department(),
      separationType: this.separationType(),
      status: this.status(),
      tab: section === 'mine' ? '' : this.tab(),
    }).subscribe({
      next: (data) => {
        this.list.set(data);
        this.loading.set(false);
        if (section === 'mine' && data.items[0] && !this.detail()) this.open(data.items[0]);
      },
      error: (err) => {
        this.loading.set(false);
        this.error.set(this.failure(err, 'Separation requests could not be loaded.'));
      },
    });
  }

  protected open(row: SeparationRow): void {
    this.formError.set('');
    this.editing.set(false);
    this.api.detail(row.id).subscribe({
      next: (data) => {
        this.detail.set(data);
        this.approvedDay.set(String(data.lastWorkingDay || '').slice(0, 10));
        this.drawerTab.set('details');
      },
      error: (err) => this.formError.set(this.failure(err, 'The request could not be opened.')),
    });
  }

  protected close(): void {
    this.detail.set(null);
  }

  protected setTab(tab: string): void {
    this.tab.set(tab);
    this.load();
  }

  protected submit(): void {
    const form = this.form();
    this.saving.set(true);
    this.formError.set('');
    const body = {
      employeeCode: this.section() === 'mine' ? undefined : form.employeeCode,
      separationType: form.separationType,
      reason: form.reason || form.remarks,
      proposedLastWorking: form.proposedLastWorking,
      noticeDays: Number(form.noticeDays),
      noticeWaiver: form.noticeWaiver,
    };
    this.api.submit(body).subscribe({
      next: (data) => {
        this.saving.set(false);
        this.detail.set(data);
        this.form.set({ employeeCode: '', separationType: 'Resignation', reason: '', proposedLastWorking: '', noticeDays: 30, noticeWaiver: false, remarks: '' });
        this.load();
      },
      error: (err) => {
        this.saving.set(false);
        this.formError.set(this.failure(err, 'The separation could not be submitted.'));
      },
    });
  }

  protected saveEdit(): void {
    const row = this.detail();
    const form = this.form();
    if (!row) return;
    this.saving.set(true);
    this.api.update(row.id, {
      reason: form.reason,
      proposedLastWorking: form.proposedLastWorking,
      noticeDays: Number(form.noticeDays),
      noticeWaiver: form.noticeWaiver,
    }).subscribe({
      next: (data) => {
        this.saving.set(false);
        this.editing.set(false);
        this.detail.set(data);
        this.load();
      },
      error: (err) => {
        this.saving.set(false);
        this.formError.set(this.failure(err, 'The request could not be updated.'));
      },
    });
  }

  protected startEdit(): void {
    const row = this.detail();
    if (!row) return;
    this.form.set({
      employeeCode: row.employeeCode,
      separationType: row.separationType,
      reason: row.reason,
      proposedLastWorking: String(row.lastWorkingDay).slice(0, 10),
      noticeDays: row.noticeDays,
      noticeWaiver: row.noticeWaiver,
      remarks: '',
    });
    this.editing.set(true);
  }

  protected decide(action: 'Approved' | 'Rejected' | 'Sent Back'): void {
    const row = this.detail();
    if (!row || !this.remarks().trim()) {
      this.formError.set('Enter the remarks.');
      return;
    }
    this.saving.set(true);
    this.api.decide(row.id, { action, remarks: this.remarks(), approvedLastWorking: this.approvedDay() }).subscribe({
      next: (data) => {
        this.saving.set(false);
        this.remarks.set('');
        this.detail.set(data);
        this.load();
      },
      error: (err) => {
        this.saving.set(false);
        this.formError.set(this.failure(err, 'The decision could not be saved.'));
      },
    });
  }

  protected withdraw(): void {
    const row = this.detail();
    if (!row) return;
    this.saving.set(true);
    this.api.withdraw(row.id, this.remarks() || 'Withdrawn.').subscribe({
      next: (data) => {
        this.saving.set(false);
        this.detail.set(data);
        this.load();
      },
      error: (err) => {
        this.saving.set(false);
        this.formError.set(this.failure(err, 'The request could not be withdrawn.'));
      },
    });
  }

  protected remind(): void {
    const row = this.detail();
    if (!row) return;
    this.api.remind(row.id).subscribe({
      next: () => this.open(row),
      error: (err) => this.formError.set(this.failure(err, 'The reminder could not be sent.')),
    });
  }

  protected settle(action: string): void {
    const row = this.detail();
    if (!row) return;
    this.saving.set(true);
    this.api.settle(row.id, action).subscribe({
      next: (data) => {
        this.saving.set(false);
        this.detail.set(data);
        this.load();
      },
      error: (err) => {
        this.saving.set(false);
        this.formError.set(this.failure(err, 'The settlement could not be updated.'));
      },
    });
  }

  protected complete(): void {
    const row = this.detail();
    if (!row) return;
    this.saving.set(true);
    this.api.complete(row.id).subscribe({
      next: (data) => {
        this.saving.set(false);
        this.detail.set(data);
        this.load();
      },
      error: (err) => {
        this.saving.set(false);
        this.formError.set(this.failure(err, 'The separation could not be completed.'));
      },
    });
  }

  protected setClearance(taskId: number, status: string): void {
    const row = this.detail();
    if (!row) return;
    this.api.clearance(taskId, status).subscribe({
      next: () => this.open(row),
      error: (err) => this.formError.set(this.failure(err, 'The clearance could not be updated.')),
    });
  }

  protected patchForm(key: string, value: string | boolean): void {
    this.form.update((form) => ({ ...form, [key]: key === 'noticeDays' ? Number(value) : value }));
  }

  protected stepIndex(status: string | undefined): number {
    const map: Record<string, number> = {
      Submitted: 0,
      'Sent Back': 0,
      'Manager Approval': 1,
      'HOD Approval': 2,
      'HR Approval': 3,
      'Notice Period': 4,
      'Exit Clearance': 5,
      'F&F Settlement': 6,
      Completed: 7,
    };
    return map[status || ''] ?? -1;
  }

  protected reportRows(): { label: string; count: number }[] {
    const counts = new Map<string, number>();
    for (const row of this.list()?.items || []) counts.set(row.status, (counts.get(row.status) || 0) + 1);
    return [...counts.entries()].map(([label, count]) => ({ label, count }));
  }

  protected documentUrl(attachmentId: number): string {
    return this.api.documentUrl(attachmentId);
  }

  protected money(value: number | null | undefined): string {
    return new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 2 }).format(value || 0);
  }

  protected when(value: string | null | undefined): string {
    if (!value) return '—';
    const date = new Date(String(value).replace(' ', 'T'));
    if (Number.isNaN(date.getTime())) return String(value).slice(0, 10);
    return date.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
  }

  private failure(err: unknown, fallback: string): string {
    const detail = (err as { error?: { detail?: unknown } })?.error?.detail;
    if (typeof detail === 'string' && detail.trim()) return detail;
    if (Array.isArray(detail)) {
      const message = detail.map((item) => (item && typeof item === 'object' && 'msg' in item ? String(item.msg) : '')).filter(Boolean).join(' ');
      if (message) return message;
    }
    return fallback;
  }
}
