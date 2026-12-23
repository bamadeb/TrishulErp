import { ChangeDetectionStrategy, Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButton } from '@angular/material/button';
import { MatFormField } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { ActivatedRoute, Router } from '@angular/router';
import { AuthStore } from '@trishul/core-auth';
import { RECRUITMENT_CREATE, RECRUITMENT_EDIT, RecruitmentApi } from '@trishul/hr-data-access';

interface Option { id: number; name: string; departmentId?: number }
interface Row { [key: string]: unknown }

@Component({
  selector: 'trishul-onboarding-page',
  imports: [FormsModule, MatButton, MatFormField, MatIcon, MatOption, MatProgressBar, MatSelect],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './onboarding.page.html',
  styleUrl: './onboarding.page.scss',
})
export class OnboardingPage {
  private readonly api = inject(RecruitmentApi);
  private readonly auth = inject(AuthStore);
  private readonly router = inject(Router);
  private readonly route = inject(ActivatedRoute);
  readonly embedCandidateId = input<unknown>(null);
  readonly stageChanged = output<void>();
  private focusCandidateId = 0;
  private hiring = false;
  protected readonly canCreate = this.auth.hasPermission(RECRUITMENT_CREATE);
  protected readonly canEdit = this.auth.hasPermission(RECRUITMENT_EDIT);
  protected readonly loading = signal(true);
  protected readonly saving = signal(false);
  protected readonly error = signal('');
  protected readonly queue = signal<'all' | 'Not Started' | 'In Progress' | 'Completed' | 'Overdue' | 'This Week'>('all');
  protected readonly counts = signal<Row>({});
  protected readonly search = signal('');
  protected readonly departmentId = signal('');
  protected readonly branchId = signal('');
  protected readonly joiningMonth = signal('');
  protected readonly page = signal(1);
  protected readonly pageSize = signal(5);
  protected readonly rows = signal<Row[]>([]);
  protected readonly total = signal(0);
  protected readonly summary = signal<Row>({});
  protected readonly ready = signal<Row[]>([]);
  protected readonly companies = signal<Option[]>([]);
  protected readonly companyId = signal<number | null>(null);
  protected readonly departments = signal<Option[]>([]);
  protected readonly designations = signal<Option[]>([]);
  protected readonly branches = signal<Option[]>([]);
  protected readonly employees = signal<Option[]>([]);
  protected readonly teams = signal<Option[]>([]);
  protected readonly documentTypes = signal<Option[]>([]);
  protected readonly drawer = signal<'start' | 'detail' | ''>('');
  protected readonly detail = signal<Row>({});
  protected readonly pane = signal<'checklist' | 'details' | 'documents' | 'history'>('checklist');
  protected readonly selectedTaskId = signal<number | null>(null);
  protected readonly offerId = signal<number | null>(null);
  protected person: Row = {};
  protected convertForm: Row = {};
  protected documentTypeId: number | null = null;
  protected draft: Row = {};
  protected inductionForm: Row = { startDate: '', endDate: '', template: 'STANDARD' };
  protected readonly ownerId = signal<number | null>(null);
  protected readonly trainerIds = signal<number[]>([]);
  protected rejectReason = '';

  constructor() {
    this.api.lookups().subscribe({
      next: (data) => {
        const companies = this.options(data['companies']);
        this.companies.set(companies);
        const trishul = companies.find((item) => item.name.trim().toLowerCase() === 'trishul') || companies[0];
        if (this.companyId() == null && trishul) this.companyId.set(trishul.id);
        this.departments.set(this.options(data['departments']));
        this.designations.set(this.options(data['designations']));
        this.branches.set(this.options(data['branches']));
        this.employees.set(this.options(data['employees']));
        this.teams.set(this.options(data['teams']));
        const documents = Array.isArray(data['documentTypes']) ? data['documentTypes'] as Record<string, unknown>[] : [];
        this.documentTypes.set(this.options(documents.filter((item) => item['isActive'] !== false)));
      },
    });
    effect(() => {
      const embedded = Number(this.embedCandidateId() || 0);
      const routeFocus = Number(this.route.snapshot.queryParamMap.get('candidateId') || 0);
      const focus = embedded || routeFocus;
      this.focusCandidateId = focus;
      untracked(() => this.reload(focus));
    });
  }

  protected induction(): boolean {
    return this.router.url.includes('/induction');
  }

  protected heading(): string {
    return this.induction() ? 'Induction' : 'Onboarding';
  }

  protected count(key: string): number {
    return Number(this.counts()[key] || 0);
  }

  protected setQueue(queue: 'all' | 'Not Started' | 'In Progress' | 'Completed' | 'Overdue' | 'This Week'): void {
    this.queue.set(queue);
    this.page.set(1);
    this.reload();
  }

  protected reload(focus = this.focusCandidateId): void {
    this.loading.set(true);
    this.error.set('');
    this.api.list('/onboarding', {
      search: this.search(),
      status: this.queue() === 'all' ? undefined : this.queue(),
      departmentId: this.departmentId() || undefined,
      branchId: this.branchId() || undefined,
      joiningMonth: this.joiningMonth() || undefined,
      page: this.page(),
      pageSize: this.pageSize(),
      candidateId: focus || undefined,
    }).subscribe({
      next: (data) => {
        if (focus !== this.focusCandidateId) return;
        const items = data.items || [];
        this.rows.set(items);
        this.total.set(Number(data.total || 0));
        this.counts.set((data.counts || {}) as Row);
        this.summary.set(data.summary || {});
        this.ready.set(data.ready || []);
        this.loading.set(false);
        if (!focus) return;
        const match = items.find((row) => Number(row['candidateId']) === focus) || (items.length === 1 ? items[0] : undefined);
        if (match) this.open(match);
        else this.error.set(this.embedCandidateId() ? 'Onboarding opens after pre-joining is confirmed.' : 'No onboarding record is stored for this candidate.');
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
    this.queue.set('all');
    this.page.set(1);
    this.reload();
  }

  protected applyFilters(): void {
    this.page.set(1);
    this.reload();
  }

  protected changePageSize(size: string): void {
    this.pageSize.set(Number(size) || 5);
    this.page.set(1);
    this.reload();
  }

  protected showPage(page: number): void {
    if (page < 1 || page > this.pageCount()) return;
    this.page.set(page);
    this.reload();
  }

  protected pageCount(): number {
    return Math.max(1, Math.ceil(this.total() / this.pageSize()));
  }

  protected pages(): number[] {
    return Array.from({ length: Math.max(1, Math.ceil(this.total() / this.pageSize())) }, (_, index) => index + 1);
  }

  protected doneCount(): number {
    return this.tasks().filter((task) => task['status'] === 'Completed').length;
  }

  protected barClass(stage: unknown): string {
    return `progress progress-${String(stage || '').toLowerCase().replace(/\s+/g, '-')}`;
  }

  protected dateValue(value: unknown): string {
    return String(value || '').slice(0, 10);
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

  protected chooseReady(offer: Row): void {
    this.offerId.set(Number(offer['offerId']));
    this.start();
  }

  protected start(): void {
    if (!this.offerId()) {
      this.error.set('Choose an accepted offer whose joining is confirmed.');
      return;
    }
    this.saving.set(true);
    this.api.post('/onboarding', { offerId: this.offerId() }).subscribe({
      next: (data) => {
        this.saving.set(false);
        this.drawer.set('');
        this.reload();
        if (data['id']) this.open({ id: data['id'] });
      },
      error: (err) => {
        this.saving.set(false);
        this.error.set(err?.error?.detail || 'Onboarding could not be started.');
      },
    });
  }

  protected open(row: Row, keepTaskId?: number): void {
    this.error.set('');
    this.pane.set('checklist');
    this.convertForm = { joiningDate: String(row['joiningDate'] || this.person['joiningDate'] || '').slice(0, 10), confirmHiringManager: false };
    const scope = this.induction() ? '?scope=induction' : '';
    this.api.get(`/onboarding/${row['id']}${scope}`).subscribe({
      next: (data) => {
        this.detail.set(data);
        const person = (data['onboarding'] as Row) || {};
        this.person = { ...person };
        this.drawer.set('detail');
        const tasks = (this.induction() ? data['inductionTasks'] : data['tasks']) as Row[] || [];
        const keep = tasks.find((task) => Number(task['id']) === keepTaskId);
        const next = keep || tasks.find((task) => task['status'] !== 'Completed') || tasks[0];
        if (next) this.chooseTask(next);
        if (this.onboardingComplete()) this.stageChanged.emit();
        if (!this.induction() && this.onboardingDone() && !person['employeeId']) this.complete();
        const joining = String(person['joiningDate'] || '').slice(0, 10);
        this.inductionForm = { startDate: joining, endDate: joining, template: 'STANDARD' };
        this.ownerId.set(null);
        this.trainerIds.set([]);
      },
      error: () => this.error.set('The onboarding record could not be opened.'),
    });
  }

  protected close(): void {
    if (!this.saving()) this.drawer.set('');
  }

  protected tasks(): Row[] {
    const key = this.induction() ? 'inductionTasks' : 'tasks';
    return (this.detail()[key] as Row[]) || [];
  }

  protected documents(): Row[] {
    return (this.detail()['documents'] as Row[]) || [];
  }

  protected history(): Row[] {
    return (this.detail()['history'] as Row[]) || [];
  }

  protected canManage(): boolean {
    return this.auth.hasPermission('hr.onboarding.manage') || this.auth.hasPermission('hr.induction.manage') || this.canEdit;
  }

  protected progressOf(row: Row): number {
    const total = Number(row['taskTotal'] || row['stepsTotal'] || 0);
    if (!total) return 0;
    const done = Number(row['taskDone'] ?? row['stepsDone'] ?? 0);
    return Math.round((done * 100) / total);
  }

  protected detailProgress(): number {
    const tasks = this.tasks();
    if (!tasks.length) return 0;
    const done = tasks.filter((task) => task['status'] === 'Completed').length;
    return Math.round((done * 100) / tasks.length);
  }

  protected updateStatus(status: string): void {
    if (!status || !this.canManage()) return;
    const mapped = status === 'Not Started' ? 'Initiated' : status;
    this.saving.set(true);
    this.api.post(`/onboarding/${this.person['id']}/status`, { status: mapped }, true).subscribe({
      next: () => {
        this.saving.set(false);
        this.open(this.person);
        this.reload();
      },
      error: (err) => {
        this.saving.set(false);
        this.error.set(err?.error?.detail || 'The onboarding status could not be updated.');
      },
    });
  }

  protected actionDone(message: string): boolean {
    return this.history().some((item) => item['message'] === message);
  }

  protected recordAction(action: 'welcome' | 'assign'): void {
    if (!this.canManage()) return;
    this.saving.set(true);
    this.api.post(`/onboarding/${this.person['id']}/action`, { action }, true).subscribe({
      next: () => {
        this.saving.set(false);
        this.open(this.person);
      },
      error: (err) => {
        this.saving.set(false);
        this.error.set(err?.error?.detail || 'That action could not be saved.');
      },
    });
  }

  protected saveTask(task: Row, status: string): void {
    if (this.saving() || !this.canManage() || task['status'] === 'Completed') return;
    const taskId = Number(task['id']);
    this.saving.set(true);
    this.api.post(`/tasks/${taskId}`, { status, remarks: task['remarks'] || '', dueOn: task['dueOn'] }).subscribe({
      next: (saved) => this.finishSavedTask(taskId, saved),
      error: (err) => {
        this.saving.set(false);
        this.error.set(err?.error?.detail || 'The checklist item could not be updated.');
      },
    });
  }

  protected chooseCompany(value: number | null): void {
    this.companyId.set(value);
    this.hiring = false;
    if (this.onboardingDone() && !this.person['employeeId']) this.complete();
  }

  protected savePerson(): void {
    this.saving.set(true);
    this.api.save('/candidates', {
      fullName: this.person['fullName'],
      email: this.person['email'],
      mobile: this.person['mobile'],
      dateOfBirth: this.person['dateOfBirth'],
      currentLocation: this.person['currentLocation'],
    }, Number(this.person['candidateId'])).subscribe({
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
    if (this.hiring || this.person['employeeId']) return;
    const open = this.tasks().some((task) => task['status'] !== 'Completed' && task['status'] !== 'Cancelled');
    if (open) return;
    this.hiring = true;
    this.saving.set(true);
    const setup = this.readDraft(this.tasks().find((task) => this.stepKind(task) === 'department')?.['remarks']);
    const managerId = setup['reportingManagerEmployeeId'] || null;
    this.api.post('/convert', {
      onboardingId: this.person['id'],
      companyId: this.companyId(),
      joiningDate: this.convertForm['joiningDate'],
      reportingManagerEmployeeId: managerId,
      teamId: setup['teamId'] || null,
      confirmHiringManager: managerId != null && Number(managerId) === Number(this.person['hiringManagerEmployeeId']),
    }).subscribe({
      next: () => {
        this.hiring = false;
        this.saving.set(false);
        this.error.set('');
        this.stageChanged.emit();
        this.open(this.person);
        this.reload();
      },
      error: (err) => {
        this.hiring = false;
        this.saving.set(false);
        this.error.set(err?.error?.detail || 'The employee could not be created. The candidate was not marked Hired.');
      },
    });
  }

  protected openTasks(): Row[] {
    return this.tasks().filter((task) => task['status'] !== 'Completed' && task['status'] !== 'Cancelled');
  }

  protected taskLabel(status: unknown): string {
    if (status === 'Open' || !status) return 'Not Started';
    return String(status);
  }

  protected selectedTask(): Row | null {
    const id = this.selectedTaskId();
    return this.tasks().find((task) => Number(task['id']) === id) || this.tasks()[0] || null;
  }

  protected chooseTask(task: Row): void {
    this.selectedTaskId.set(Number(task['id']));
    const saved = this.readDraft(task['remarks']);
    const plain = String(task['remarks'] || '');
    this.draft = {
      departmentId: saved['departmentId'] ?? this.person['departmentId'] ?? null,
      designationId: saved['designationId'] ?? this.person['designationId'] ?? null,
      reportingManagerEmployeeId: saved['reportingManagerEmployeeId'] ?? this.person['reportingManagerEmployeeId'] ?? this.person['hiringManagerEmployeeId'] ?? null,
      teamId: saved['teamId'] ?? null,
      note: saved['note'] || (plain.startsWith('{') ? '' : plain),
    };
  }

  protected stepKind(task: Row | null): string {
    const code = String(task?.['templateCode'] || '');
    if (code === 'PERSONAL') return 'profile';
    if (code === 'DEPTSET') return 'department';
    const name = String(task?.['name'] || '').trim().toLowerCase();
    if (name === 'employee id creation' || name === 'employee profile creation' || name === 'employee id generation' || name === 'personal information verification') return 'profile';
    if (name === 'department & reporting setup') return 'department';
    return 'note';
  }

  protected stepIndex(): number {
    const id = this.selectedTaskId();
    const index = this.tasks().findIndex((task) => Number(task['id']) === id);
    return index < 0 ? 0 : index;
  }

  protected showStep(offset: number): void {
    const task = this.tasks()[this.stepIndex() + offset];
    if (task) this.chooseTask(task);
  }

  protected nextStepName(): string {
    return String(this.tasks()[this.stepIndex() + 1]?.['name'] || '');
  }

  protected designationChoices(): Option[] {
    const departmentId = Number(this.draft['departmentId'] || 0);
    const matched = this.designations().filter((item) => Number(item.departmentId) === departmentId);
    return departmentId && matched.length ? matched : this.designations();
  }

  protected teamChoices(): Option[] {
    const departmentId = Number(this.draft['departmentId'] || 0);
    const matched = this.teams().filter((item) => Number(item.departmentId) === departmentId);
    return departmentId && matched.length ? matched : this.teams();
  }

  protected prejoiningDone(): boolean {
    return this.person['prejoiningStatus'] === 'Confirmed';
  }

  protected onboardingDone(): boolean {
    return this.tasks().length > 0 && this.openTasks().length === 0;
  }

  protected onboardingComplete(): boolean {
    return this.onboardingDone() && !!this.person['employeeId'];
  }

  protected employeeActive(): boolean {
    return !!this.person['employeeId'];
  }

  protected inductionDone(): boolean {
    return this.inductionState()?.['status'] === 'Completed';
  }

  protected inductionLabel(): string {
    const status = String(this.inductionState()?.['status'] || '');
    if (status === 'Scheduled' || status === 'In Progress' || status === 'Completed') return status;
    return status || 'Not scheduled';
  }

  protected inductionState(): Row | null {
    const value = this.detail()['induction'];
    return value && typeof value === 'object' ? value as Row : null;
  }

  protected readyForInduction(): boolean {
    return this.onboardingDone() && !this.inductionState();
  }

  protected templates(): Row[] {
    return (this.detail()['inductionTemplates'] as Row[]) || [];
  }

  protected templateSessions(): Row[] {
    const template = this.templates().find((item) => item['code'] === this.inductionForm['template']);
    return (template?.['sessions'] as Row[]) || [];
  }

  protected cancelInduction(): void {
    const joining = String(this.person['joiningDate'] || '').slice(0, 10);
    this.inductionForm = { startDate: joining, endDate: joining, template: 'STANDARD' };
    this.ownerId.set(null);
    this.trainerIds.set([]);
    this.error.set('');
  }

  protected startInduction(): void {
    if (!this.canManage()) return;
    if (!this.ownerId()) {
      this.error.set('Choose the induction owner.');
      return;
    }
    if (!this.trainerIds().length) {
      this.error.set('Choose at least one trainer.');
      return;
    }
    this.saving.set(true);
    this.error.set('');
    this.api.post(`/onboarding/${this.person['id']}/induction`, {
      startDate: this.inductionForm['startDate'],
      endDate: this.inductionForm['endDate'],
      ownerEmployeeId: this.ownerId(),
      template: this.inductionForm['template'],
      trainerIds: this.trainerIds(),
    }, true).subscribe({
      next: () => {
        this.saving.set(false);
        void this.router.navigate(['/hr/recruitment/induction'], {
          queryParams: { onboardingId: this.person['id'], employeeId: this.person['employeeId'] },
        });
      },
      error: (err) => {
        this.saving.set(false);
        const body = err?.error;
        this.error.set((typeof body === 'string' ? body : body?.detail) || 'Induction could not be started.');
      },
    });
  }

  protected openInduction(): void {
    const onboardingId = Number(this.person['id'] || 0);
    const employeeId = Number(this.person['employeeId'] || 0);
    if (!onboardingId || !this.inductionState()) return;
    void this.router.navigate(['/hr/recruitment/induction'], { queryParams: { onboardingId, employeeId } });
  }

  protected viewOffer(): void {
    void this.router.navigate(['/hr/recruitment/offers']);
  }

  protected saveStep(complete: boolean): void {
    const task = this.selectedTask();
    if (!task || this.saving() || !this.canManage() || task['status'] === 'Completed') return;
    const taskId = Number(task['id']);
    const status = complete ? 'Completed' : 'In Progress';
    this.saving.set(true);
    const finish = () => {
      this.api.post(`/tasks/${taskId}`, { status, remarks: this.draftRemarks(task), dueOn: task['dueOn'] }, true).subscribe({
        next: (saved) => this.finishSavedTask(taskId, saved),
        error: (err) => {
          this.saving.set(false);
          this.error.set(err?.error?.detail || 'The checklist step could not be saved.');
        },
      });
    };
    if (this.stepKind(task) === 'profile') {
      this.api.save('/candidates', {
        fullName: this.person['fullName'],
        email: this.person['email'],
        mobile: this.person['mobile'],
        dateOfBirth: this.person['dateOfBirth'],
        currentLocation: this.person['currentLocation'],
      }, Number(this.person['candidateId'])).subscribe({
        next: finish,
        error: (err) => {
          this.saving.set(false);
          this.error.set(err?.error?.detail || 'The candidate details could not be saved.');
        },
      });
      return;
    }
    if (this.stepKind(task) === 'department') {
      this.api.post(`/onboarding/${this.person['id']}/setup`, {
        departmentId: this.draft['departmentId'] || null,
        designationId: this.draft['designationId'] || null,
        reportingManagerEmployeeId: this.draft['reportingManagerEmployeeId'] || null,
        teamId: this.draft['teamId'] || null,
      }, true).subscribe({
        next: finish,
        error: (err) => {
          this.saving.set(false);
          this.error.set(err?.error?.detail || 'The department setup could not be saved.');
        },
      });
      return;
    }
    finish();
  }

  private finishSavedTask(taskId: number, saved: Record<string, unknown>): void {
    const status = String(saved['status'] || '');
    if (status !== 'Completed' && status !== 'In Progress' && status !== 'Open' && status !== 'Cancelled') {
      this.saving.set(false);
      this.error.set('The checklist step could not be saved.');
      return;
    }
    const key = this.induction() ? 'inductionTasks' : 'tasks';
    const current = this.detail();
    const rows = Array.isArray(current[key]) ? current[key] as Row[] : [];
    this.detail.set({
      ...current,
      [key]: rows.map((item) => Number(item['id']) === taskId ? { ...item, status } : item),
    });
    this.saving.set(false);
    this.open(this.person, taskId);
  }

  private draftRemarks(task: Row): string {
    if (this.stepKind(task) === 'department') {
      return JSON.stringify({
        departmentId: this.draft['departmentId'] || null,
        designationId: this.draft['designationId'] || null,
        reportingManagerEmployeeId: this.draft['reportingManagerEmployeeId'] || null,
        teamId: this.draft['teamId'] || null,
        note: this.draft['note'] || '',
      });
    }
    return String(this.draft['note'] || '');
  }

  private readDraft(value: unknown): Row {
    const text = String(value || '');
    if (!text.startsWith('{')) return {};
    try {
      const parsed = JSON.parse(text) as Row;
      return parsed && typeof parsed === 'object' ? parsed : {};
    } catch {
      return {};
    }
  }

  protected caseLabel(): string {
    const status = String(this.person['status'] || '');
    if (this.onboardingDone()) return 'Onboarding Completed';
    if (status === 'Completed' || status === 'Joined' || this.person['employeeId']) return 'Onboarding Completed';
    return 'Onboarding In Progress';
  }

  protected taskAction(task: Row): string {
    return task['status'] === 'In Progress' ? 'Complete' : 'Start';
  }

  protected finishTask(task: Row): void {
    if (!this.canManage() || task['status'] === 'Completed') return;
    this.saveTask(task, 'Completed');
  }

  protected advanceTask(task: Row): void {
    this.saveTask(task, task['status'] === 'In Progress' ? 'Completed' : 'In Progress');
  }

  protected statusClass(status: unknown): string {
    return `chip chip-${String(status || '').toLowerCase().replace(/\s+/g, '-')}`;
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

  private options(value: unknown): Option[] {
    return Array.isArray(value) ? value.filter((item) => item && typeof item.id === 'number') : [];
  }
}
