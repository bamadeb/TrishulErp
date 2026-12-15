import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButton } from '@angular/material/button';
import { MatIcon } from '@angular/material/icon';
import { AuthStore } from '@trishul/core-auth';
import { RECRUITMENT_EDIT, RecruitmentApi } from '@trishul/hr-data-access';

interface Option { id: number; name: string }
interface Row { [key: string]: unknown }

@Component({
  selector: 'trishul-induction-page',
  imports: [FormsModule, MatButton, MatIcon],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './induction.page.html',
  styleUrls: ['./onboarding.page.scss', './induction.page.scss'],
})
export class InductionPage {
  private readonly api = inject(RecruitmentApi);
  private readonly auth = inject(AuthStore);
  protected readonly canManage = this.auth.hasPermission('hr.induction.manage') || this.auth.hasPermission('hr.onboarding.manage') || this.auth.hasPermission(RECRUITMENT_EDIT);
  protected readonly loading = signal(true);
  protected readonly saving = signal(false);
  protected readonly error = signal('');
  protected readonly queue = signal<'all' | 'Scheduled' | 'In Progress' | 'Completed' | 'Overdue'>('all');
  protected readonly counts = signal<Row>({});
  protected readonly search = signal('');
  protected readonly departmentId = signal('');
  protected readonly page = signal(1);
  protected readonly pageSize = signal(5);
  protected readonly rows = signal<Row[]>([]);
  protected readonly total = signal(0);
  protected readonly departments = signal<Option[]>([]);
  protected readonly employees = signal<Option[]>([]);
  protected readonly openId = signal<number | null>(null);
  protected readonly detail = signal<Row>({});
  protected readonly pane = signal<'overview' | 'sessions' | 'documents' | 'attendance' | 'feedback' | 'history'>('overview');
  protected sessionDraft: Row = {};

  constructor() {
    this.api.lookups().subscribe((data) => {
      this.departments.set((data['departments'] as Option[]) || []);
      this.employees.set((data['employees'] as Option[]) || []);
    });
    this.reload();
  }

  protected count(key: string): number {
    return Number(this.counts()[key] || 0);
  }

  protected setQueue(queue: 'all' | 'Scheduled' | 'In Progress' | 'Completed' | 'Overdue'): void {
    this.queue.set(queue);
    this.page.set(1);
    this.reload();
  }

  protected applyFilters(): void {
    this.page.set(1);
    this.reload();
  }

  protected move(step: number): void {
    this.page.update((value) => Math.max(1, value + step));
    this.reload();
  }

  protected reload(): void {
    this.loading.set(true);
    this.api.list('/induction', {
      search: this.search(),
      departmentId: this.departmentId(),
      status: this.queue() === 'all' ? '' : this.queue(),
      page: this.page(),
      pageSize: this.pageSize(),
    }).subscribe({
      next: (data) => {
        this.rows.set(data.items as Row[]);
        this.total.set(data.total ?? 0);
        this.counts.set((data as { counts?: Row }).counts || {});
        this.loading.set(false);
      },
      error: () => this.loading.set(false),
    });
  }

  protected open(row: Row): void {
    this.openId.set(Number(row['id']));
    this.pane.set('overview');
    this.api.get(`/onboarding/${row['id']}`).subscribe((data) => this.detail.set(data));
  }

  protected close(): void {
    this.openId.set(null);
    this.detail.set({});
  }

  protected person(): Row {
    return (this.detail()['onboarding'] as Row) || {};
  }

  protected induction(): Row {
    return (this.detail()['induction'] as Row) || {};
  }

  protected sessions(): Row[] {
    return (this.induction()['sessions'] as Row[]) || [];
  }

  protected documents(): Row[] {
    return (this.detail()['documents'] as Row[]) || [];
  }

  protected history(): Row[] {
    return (this.detail()['history'] as Row[]) || [];
  }

  protected startDate(row: Row): string {
    try {
      const value = JSON.parse(String(row['remarks'] || '{}')) as Row;
      return String(value['startDate'] || row['createdAt'] || '');
    } catch {
      return String(row['createdAt'] || '');
    }
  }

  protected progress(row: Row): number {
    const total = Number(row['sessionTotal'] || 0);
    return total ? Math.round(Number(row['sessionDone'] || 0) * 100 / total) : 0;
  }

  protected chooseSession(session: Row): void {
    this.sessionDraft = {
      id: session['id'],
      status: session['sessionStatus'],
      sessionDate: String(session['dueOn'] || '').slice(0, 10),
      startsAt: session['startsAt'] || '09:00',
      duration: session['duration'] || 60,
      trainerId: session['assignedEmployeeId'],
      attendance: session['attendance'] || '',
      feedback: session['feedback'] || '',
    };
  }

  protected saveSession(): void {
    const id = Number(this.sessionDraft['id']);
    if (!id) return;
    this.saving.set(true);
    this.api.post(`/induction/sessions/${id}`, { ...this.sessionDraft }, true).subscribe({
      next: () => {
        this.saving.set(false);
        this.refreshOpen();
      },
      error: (err) => {
        this.saving.set(false);
        this.error.set(err?.error?.detail || 'The session was not saved.');
      },
    });
  }

  protected complete(): void {
    const id = this.openId();
    if (!id || !this.canManage) return;
    this.saving.set(true);
    this.api.post(`/induction/${id}/complete`, {}, true).subscribe({
      next: () => {
        this.saving.set(false);
        this.refreshOpen();
        this.reload();
      },
      error: (err) => {
        this.saving.set(false);
        this.error.set(err?.error?.detail || 'Induction is not ready to complete.');
      },
    });
  }

  protected activate(): void {
    const id = this.openId();
    if (!id || !this.canManage) return;
    this.saving.set(true);
    this.api.post(`/induction/${id}/activate`, {}, true).subscribe({
      next: () => {
        this.saving.set(false);
        this.refreshOpen();
        this.reload();
      },
      error: (err) => {
        this.saving.set(false);
        this.error.set(err?.error?.detail || 'The employee was not activated.');
      },
    });
  }

  protected day(value: unknown): string {
    const text = String(value || '');
    if (text.length < 10) return '—';
    const date = new Date(`${text.slice(0, 10)}T00:00:00`);
    return Number.isNaN(date.getTime()) ? text : date.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' });
  }

  protected statusClass(status: unknown): string {
    const value = String(status || '');
    if (value === 'Completed') return 'chip chip-ok';
    if (value === 'Overdue') return 'chip chip-bad';
    if (value === 'In Progress') return 'chip chip-go';
    return 'chip chip-pending';
  }

  protected fromInput(event: Event): string {
    return (event.target as HTMLInputElement).value;
  }

  protected fromSelect(event: Event): string {
    return (event.target as HTMLSelectElement).value;
  }

  private refreshOpen(): void {
    const id = this.openId();
    if (id) this.api.get(`/onboarding/${id}`).subscribe((data) => this.detail.set(data));
  }
}
