import { AfterViewInit, ChangeDetectionStrategy, Component, OnDestroy, TemplateRef, inject, signal, viewChild } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButton } from '@angular/material/button';
import { MatDialog, MatDialogRef } from '@angular/material/dialog';
import { MatIcon } from '@angular/material/icon';
import { MatProgressBar } from '@angular/material/progress-bar';
import { ActivatedRoute } from '@angular/router';
import { AuthStore } from '@trishul/core-auth';
import { RECRUITMENT_EDIT, RecruitmentApi } from '@trishul/hr-data-access';

interface Option { id: number; name: string; employeeCode?: string; designationName?: string; departmentName?: string }
interface Row { [key: string]: unknown }

@Component({
  selector: 'trishul-induction-page',
  imports: [FormsModule, MatButton, MatIcon, MatProgressBar],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './induction.page.html',
  styleUrls: ['./onboarding.page.scss', './induction.page.scss'],
})
export class InductionPage implements AfterViewInit, OnDestroy {
  private readonly api = inject(RecruitmentApi);
  private readonly auth = inject(AuthStore);
  private readonly route = inject(ActivatedRoute);
  private readonly dialog = inject(MatDialog);
  private readonly drawerTemplate = viewChild<TemplateRef<unknown>>('inductionDrawer');
  private dialogRef: MatDialogRef<unknown> | null = null;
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
  protected readonly selected = signal<Row | null>(null);
  protected readonly detailLoading = signal(false);
  protected readonly detail = signal<Row>({});
  protected readonly pane = signal<'overview' | 'sessions' | 'documents' | 'attendance' | 'feedback' | 'history'>('overview');
  protected readonly expandedIds = signal<number[]>([]);
  protected readonly drafts: Record<number, Row> = {};

  constructor() {
    this.api.lookups().subscribe((data) => {
      this.departments.set((data['departments'] as Option[]) || []);
      this.employees.set((data['employees'] as Option[]) || []);
    });
    this.reload();
    this.route.queryParamMap.subscribe((params) => {
      const onboardingId = Number(params.get('onboardingId') || 0);
      if (onboardingId) this.open({ id: onboardingId });
    });
  }

  ngAfterViewInit(): void {
    if (this.openId()) this.attachDrawer();
  }

  ngOnDestroy(): void {
    this.dialogRef?.close();
    this.dialogRef = null;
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
        const items = (data.items || []) as Row[];
        this.rows.set(items);
        this.total.set(data.total ?? items.length);
        this.counts.set((data.counts as Row) || {});
        this.error.set('');
        this.loading.set(false);
      },
      error: () => {
        this.loading.set(false);
        this.error.set('Induction records could not be loaded.');
      },
    });
  }

  protected open(row: Row): void {
    const id = Number(row['id']);
    if (!id) return;
    this.selected.set(row);
    this.openId.set(id);
    this.pane.set('overview');
    this.expandedIds.set([]);
    this.clearDrafts();
    this.detailLoading.set(true);
    this.error.set('');
    this.attachDrawer();
    this.api.get(`/onboarding/${id}`).subscribe({
      next: (data) => {
        if (this.openId() !== id) return;
        this.detail.set(data);
        this.detailLoading.set(false);
        this.error.set(data['induction'] ? '' : 'No induction record exists for this employee. Start induction from the completed onboarding screen.');
      },
      error: () => {
        if (this.openId() !== id) return;
        this.detailLoading.set(false);
        this.error.set('This induction record could not be opened.');
      },
    });
  }

  protected close(): void {
    const ref = this.dialogRef;
    this.dialogRef = null;
    this.openId.set(null);
    this.selected.set(null);
    this.detail.set({});
    this.detailLoading.set(false);
    this.expandedIds.set([]);
    this.clearDrafts();
    this.error.set('');
    ref?.close();
  }

  private attachDrawer(): void {
    const template = this.drawerTemplate();
    if (!template || this.dialogRef) return;
    const ref = this.dialog.open(template, {
      position: { right: '0', top: '0' },
      width: 'min(42rem, 100vw)',
      maxWidth: '100vw',
      height: '100vh',
      autoFocus: false,
      panelClass: 'induction-side-panel',
      backdropClass: 'cdk-overlay-dark-backdrop',
    });
    this.dialogRef = ref;
    ref.afterClosed().subscribe(() => {
      if (this.dialogRef === ref) this.close();
    });
  }

  protected person(): Row {
    const nested = this.detail()['onboarding'];
    const saved = nested && typeof nested === 'object' ? nested as Row : null;
    const picked = this.selected();
    if (saved?.['fullName']) return { ...(picked || {}), ...saved };
    return saved?.['id'] ? { ...(picked || {}), ...saved } : (picked || saved || {});
  }

  protected induction(): Row {
    return (this.detail()['induction'] as Row) || {};
  }

  protected sessions(): Row[] {
    const rows = (this.induction()['sessions'] as Row[]) || [];
    if (this.canManage) return rows;
    const mine = Number(this.auth.user()?.employeeId || 0);
    return rows.filter((row) => Number(row['assignedEmployeeId']) === mine);
  }

  protected trainerLabel(item: Option): string {
    return [item.name, item.employeeCode, item.designationName, item.departmentName].filter(Boolean).join(' · ');
  }

  protected sessionProgress(session: Row): number {
    const value = Number(session['progress'] || 0);
    return Math.max(0, Math.min(100, Number.isFinite(value) ? value : 0));
  }

  protected sessionTrainer(session: Row): string {
    const label = [session['trainerName'], session['trainerCode'], session['trainerDesignationName'], session['trainerDepartmentName']].filter(Boolean).join(' · ');
    return label || 'Unassigned';
  }

  protected previousTrainers(session: Row): string {
    const history = (session['trainerHistory'] as Row[]) || [];
    return history.map((item) => {
      const person = this.employees().find((employee) => employee.id === Number(item['trainerId']));
      return person ? this.trainerLabel(person) : `Employee ${item['trainerId']}`;
    }).join(', ');
  }

  protected documents(): Row[] {
    return (this.detail()['documents'] as Row[]) || [];
  }

  protected history(): Row[] {
    return (this.detail()['history'] as Row[]) || [];
  }

  protected startDate(row: Row): string {
    if (row['startDate']) return String(row['startDate']);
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

  protected expanded(id: unknown): boolean {
    return this.expandedIds().includes(Number(id));
  }

  protected draft(session: Row): Row | null {
    return this.drafts[Number(session['id'])] || null;
  }

  protected toggleSession(session: Row, event?: Event): void {
    const id = Number(session['id']);
    if (!id) return;
    if (!this.drafts[id]) this.drafts[id] = this.sessionForm(session);
    const open = this.expanded(id);
    this.expandedIds.set(open ? this.expandedIds().filter((item) => item !== id) : [...this.expandedIds(), id]);
    if (open) return;
    const clicked = event?.currentTarget instanceof HTMLElement ? event.currentTarget.closest('.session-item') : null;
    setTimeout(() => clicked?.scrollIntoView({ block: 'nearest', inline: 'nearest' }));
  }

  protected showSession(session: Row): void {
    this.pane.set('sessions');
    if (!this.expanded(session['id'])) this.toggleSession(session);
  }

  private sessionForm(session: Row): Row {
    return {
      id: session['id'],
      name: session['name'],
      description: session['description'] || session['name'],
      status: session['sessionStatus'],
      scheduledDate: String(session['scheduledDate'] || session['dueOn'] || '').slice(0, 10),
      sessionDate: String(session['dueDate'] || session['dueOn'] || '').slice(0, 10),
      startsAt: session['startsAt'] || '09:00',
      duration: session['duration'] || 60,
      trainerId: session['assignedEmployeeId'] ?? null,
      trainerName: session['trainerName'],
      trainerCode: session['trainerCode'],
      trainerDesignationName: session['trainerDesignationName'],
      trainerDepartmentName: session['trainerDepartmentName'],
      progress: session['progress'] ?? 0,
      remarks: session['note'] || '',
      attendance: session['attendance'] || '',
      feedback: session['feedback'] || '',
      trainerHistory: session['trainerHistory'] || [],
    };
  }

  private clearDrafts(): void {
    for (const key of Object.keys(this.drafts)) delete this.drafts[Number(key)];
  }

  protected saveSession(draft: Row): void {
    const id = Number(draft['id']);
    if (!id) return;
    this.saving.set(true);
    this.api.post(`/induction/sessions/${id}`, { ...draft }, true).subscribe({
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
