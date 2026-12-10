import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { AuthStore } from '@trishul/core-auth';
import { RECRUITMENT_CREATE, RECRUITMENT_EDIT, RECRUITMENT_SALARY, RecruitmentApi } from '@trishul/hr-data-access';

interface Option { id: number; name: string }
interface Row { [key: string]: unknown }

@Component({
  selector: 'trishul-onboarding-page',
  imports: [FormsModule, MatButton, MatFormField, MatIcon, MatIconButton, MatInput, MatLabel, MatOption, MatProgressBar, MatSelect],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './onboarding.page.html',
  styleUrl: './recruitment.scss',
  host: { class: 'plan-page', '[class.open]': 'drawer()' },
})
export class OnboardingPage {
  private readonly api = inject(RecruitmentApi);
  private readonly auth = inject(AuthStore);
  protected readonly canCreate = this.auth.hasPermission(RECRUITMENT_CREATE);
  protected readonly canEdit = this.auth.hasPermission(RECRUITMENT_EDIT);
  protected readonly canSalary = this.auth.hasPermission(RECRUITMENT_SALARY);
  protected readonly loading = signal(true);
  protected readonly saving = signal(false);
  protected readonly error = signal('');
  protected readonly tab = signal<'open' | 'done'>('open');
  protected readonly search = signal('');
  protected readonly departmentId = signal('');
  protected readonly branchId = signal('');
  protected readonly joiningMonth = signal('');
  protected readonly status = signal('');
  protected readonly page = signal(1);
  protected readonly pageSize = 6;
  protected readonly rows = signal<Row[]>([]);
  protected readonly total = signal(0);
  protected readonly summary = signal<Row>({});
  protected readonly ready = signal<Row[]>([]);
  protected readonly departments = signal<Option[]>([]);
  protected readonly branches = signal<Option[]>([]);
  protected readonly employees = signal<Option[]>([]);
  protected readonly teams = signal<Option[]>([]);
  protected readonly documentTypes = signal<Option[]>([]);
  protected readonly drawer = signal<'start' | 'detail' | ''>('');
  protected readonly detail = signal<Row>({});
  protected readonly pane = signal<'checklist' | 'details' | 'documents' | 'history'>('checklist');
  protected readonly offerId = signal<number | null>(null);
  protected person: Row = {};
  protected convertForm: Row = {};
  protected documentTypeId: number | null = null;
  protected rejectReason = '';

  constructor() {
    this.api.lookups().subscribe({
      next: (data) => {
        this.departments.set(this.options(data['departments']));
        this.branches.set(this.options(data['branches']));
        this.employees.set(this.options(data['employees']));
        this.teams.set(this.options(data['teams']));
        this.documentTypes.set(this.options(data['documentTypes']));
      },
    });
    this.reload();
  }

  protected cards(): { label: string; value: unknown; tone: string; icon: string; filter: string }[] {
    const summary = this.summary();
    const rows: [string, string, string, string, string][] = [
      ['Joining This Month', 'joiningThisMonth', 'kpi-blue', 'event', 'month'],
      ['In Onboarding', 'inOnboarding', 'kpi-amber', 'pending_actions', 'Open'],
      ['Completed', 'completed', 'kpi-green', 'task_alt', 'Done'],
      ['Converted to Employee', 'converted', 'kpi-rose', 'how_to_reg', 'Converted'],
      ['Pending Actions', 'pendingActions', 'kpi-lilac', 'error', 'Open'],
    ];
    return rows.map(([label, field, tone, icon, filter]) => ({
      label,
      value: summary[field] ?? 0,
      tone,
      icon,
      filter,
    }));
  }

  protected applyCard(filter: string): void {
    this.page.set(1);
    if (filter === 'month') {
      const now = new Date();
      this.joiningMonth.set(`${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`);
      this.status.set('');
      this.tab.set('open');
    } else if (filter === 'Done') {
      this.tab.set('done');
      this.status.set('');
      this.joiningMonth.set('');
    } else {
      this.tab.set('open');
      this.status.set(filter);
      this.joiningMonth.set('');
    }
    this.reload();
  }

  protected showTab(tab: 'open' | 'done'): void {
    this.tab.set(tab);
    this.status.set('');
    this.page.set(1);
    this.reload();
  }

  protected reload(): void {
    this.loading.set(true);
    this.error.set('');
    const status = this.status() || (this.tab() === 'done' ? 'Done' : 'Open');
    this.api.list('/onboarding', {
      search: this.search(),
      status,
      departmentId: this.departmentId() || undefined,
      branchId: this.branchId() || undefined,
      joiningMonth: this.joiningMonth() || undefined,
      page: this.page(),
      pageSize: this.pageSize,
    }).subscribe({
      next: (data) => {
        this.rows.set(data.items || []);
        this.total.set(Number(data.total || 0));
        this.summary.set(data.summary || {});
        this.ready.set(data.ready || []);
        this.loading.set(false);
      },
      error: () => {
        this.error.set('Onboarding records could not be loaded.');
        this.loading.set(false);
      },
    });
  }

  protected clear(): void {
    this.search.set('');
    this.departmentId.set('');
    this.branchId.set('');
    this.joiningMonth.set('');
    this.status.set('');
    this.page.set(1);
    this.reload();
  }

  protected pages(): number[] {
    return Array.from({ length: Math.max(1, Math.ceil(this.total() / this.pageSize)) }, (_, index) => index + 1);
  }

  protected progress(row: Row): number {
    const total = Number(row['taskTotal'] || 0);
    return total ? Math.round((Number(row['taskDone'] || 0) * 100) / total) : 0;
  }

  protected openStart(): void {
    this.error.set('');
    this.offerId.set(null);
    this.drawer.set('start');
  }

  protected start(): void {
    if (!this.offerId()) {
      this.error.set('Choose an accepted offer whose joining is confirmed.');
      return;
    }
    this.saving.set(true);
    this.api.post('/onboarding', { offerId: this.offerId() }).subscribe({
      next: () => {
        this.saving.set(false);
        this.drawer.set('');
        this.reload();
      },
      error: (err) => {
        this.saving.set(false);
        this.error.set(err?.error?.detail || 'Onboarding could not be started.');
      },
    });
  }

  protected open(row: Row): void {
    this.error.set('');
    this.pane.set('checklist');
    this.convertForm = { joiningDate: String(row['joiningDate'] || '').slice(0, 10), confirmHiringManager: false };
    this.api.get(`/onboarding/${row['id']}`).subscribe({
      next: (data) => {
        this.detail.set(data);
        const person = (data['onboarding'] as Row) || {};
        this.person = { ...person };
        this.drawer.set('detail');
      },
      error: () => this.error.set('The onboarding record could not be opened.'),
    });
  }

  protected close(): void {
    if (!this.saving()) this.drawer.set('');
  }

  protected tasks(): Row[] {
    return (this.detail()['tasks'] as Row[]) || [];
  }

  protected documents(): Row[] {
    return (this.detail()['documents'] as Row[]) || [];
  }

  protected history(): Row[] {
    return (this.detail()['history'] as Row[]) || [];
  }

  protected saveTask(task: Row, status: string): void {
    this.api.post(`/tasks/${task['id']}`, { status, remarks: task['remarks'] || '', dueOn: task['dueOn'] }).subscribe({
      next: () => this.open(this.person),
      error: (err) => this.error.set(err?.error?.detail || 'The checklist item could not be updated.'),
    });
  }

  protected savePerson(): void {
    this.saving.set(true);
    this.api.save(`/candidates/${this.person['candidateId']}`, {
      fullName: this.person['fullName'],
      email: this.person['email'],
      mobile: this.person['mobile'],
      dateOfBirth: this.person['dateOfBirth'],
      currentLocation: this.person['currentLocation'],
    }).subscribe({
      next: () => {
        this.saving.set(false);
        this.open(this.person);
      },
      error: (err) => {
        this.saving.set(false);
        this.error.set(err?.error?.detail || 'The candidate details could not be saved.');
      },
    });
  }

  protected upload(event: Event): void {
    const file = (event.target as HTMLInputElement).files?.[0];
    const candidateId = Number(this.person['candidateId']);
    if (!file || !candidateId) return;
    this.api.uploadDocument(candidateId, file, this.documentTypeId || undefined).subscribe({
      next: () => this.open(this.person),
      error: (err) => this.error.set(err?.error?.detail || 'The document could not be uploaded.'),
    });
  }

  protected download(row: Row): void {
    this.api.downloadDocument(Number(row['id'])).subscribe({
      next: (blob) => {
        const link = document.createElement('a');
        link.href = URL.createObjectURL(blob);
        link.download = String(row['fileName'] || 'document');
        link.click();
        URL.revokeObjectURL(link.href);
      },
    });
  }

  protected verify(row: Row, status: string): void {
    if (status === 'Rejected' && !this.rejectReason.trim()) {
      this.error.set('Record why the document was rejected.');
      return;
    }
    this.api.post(`/documents/${row['id']}/verify`, { verificationStatus: status, remarks: this.rejectReason }).subscribe({
      next: () => this.open(this.person),
      error: (err) => this.error.set(err?.error?.detail || 'The document could not be updated.'),
    });
  }

  protected complete(): void {
    const open = this.tasks().some((task) => task['status'] !== 'Completed' && task['status'] !== 'Cancelled');
    if (open) {
      this.error.set('Complete the checklist before creating the employee.');
      return;
    }
    this.saving.set(true);
    this.api.post('/convert', {
      onboardingId: this.person['id'],
      joiningDate: this.convertForm['joiningDate'],
      reportingManagerEmployeeId: this.convertForm['reportingManagerEmployeeId'] || null,
      teamId: this.convertForm['teamId'] || null,
      confirmHiringManager: this.convertForm['confirmHiringManager'] === true,
    }).subscribe({
      next: (data) => {
        this.saving.set(false);
        this.error.set('');
        this.drawer.set('');
        this.detail.set({ note: `Employee ${data['employeeCode']} was created. A sign-in account is still created in Administration.` });
        this.reload();
      },
      error: (err) => {
        this.saving.set(false);
        this.error.set(err?.error?.detail || 'The employee could not be created. The onboarding record is unchanged.');
      },
    });
  }

  private options(value: unknown): Option[] {
    return Array.isArray(value) ? value.filter((item) => item && typeof item.id === 'number') : [];
  }
}
