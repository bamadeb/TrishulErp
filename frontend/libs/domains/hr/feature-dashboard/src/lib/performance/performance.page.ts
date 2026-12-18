import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatDialog } from '@angular/material/dialog';
import { provideNativeDateAdapter } from '@angular/material/core';
import { MatDatepicker, MatDatepickerInput, MatDatepickerToggle } from '@angular/material/datepicker';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatRadioButton, MatRadioGroup } from '@angular/material/radio';
import { MatOption, MatSelect, MatSelectTrigger } from '@angular/material/select';
import { MatSlideToggle } from '@angular/material/slide-toggle';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { AuthStore } from '@trishul/core-auth';
import { PerformanceApi } from '@trishul/hr-data-access';
import {
  PerformanceConfirmationDialog,
  PerformanceDataTable,
  PerformanceDetailDrawer,
  PerformanceFilterBar,
  PerformanceFormSection,
  PerformanceKpiCard,
  PerformancePageHeader,
  PerformanceStatusBadge,
} from './performance.ui';

interface Row { [key: string]: unknown }

const STAGES: Record<string, string> = {
  goals: 'GOAL',
  self: 'SELF',
  manager: 'MANAGER',
  hod: 'HOD',
  calibration: 'CALIBRATION',
  approval: 'APPROVAL',
  letters: 'LETTER',
  development: 'DEVELOPMENT',
};

@Component({
  selector: 'trishul-performance-page',
  imports: [
    FormsModule,
    MatButton,
    MatIconButton,
    MatFormField,
    MatLabel,
    MatIcon,
    MatInput,
    MatProgressBar,
    MatRadioButton,
    MatRadioGroup,
    MatOption,
    MatSelect,
    MatSlideToggle,
    RouterLink,
    PerformancePageHeader,
    PerformanceFilterBar,
    PerformanceKpiCard,
    PerformanceDataTable,
    PerformanceStatusBadge,
    PerformanceFormSection,
    PerformanceDetailDrawer,
    MatDatepicker,
    MatDatepickerInput,
    MatDatepickerToggle,
    MatSelectTrigger,
  ],
  providers: [provideNativeDateAdapter()],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './performance.page.html',
  styleUrl: './performance.page.scss',
})
/** Appraisal screens share one workflow page and load the section from the route. */
export class PerformancePage {
  private readonly api = inject(PerformanceApi);
  private readonly route = inject(ActivatedRoute);
  private readonly auth = inject(AuthStore);
  private readonly dialog = inject(MatDialog);
  protected readonly section = signal('dashboard');
  protected readonly loading = signal(true);
  protected readonly error = signal('');
  protected readonly message = signal('');
  protected readonly dashboard = signal<Row>({});
  protected readonly rows = signal<Row[]>([]);
  protected readonly detail = signal<Row | null>(null);
  protected readonly settings = signal<Row[]>([]);
  protected readonly report = signal<Row>({});
  protected readonly cycleId = signal<number | ''>('');
  protected readonly departmentId = signal<number | ''>('');
  protected readonly selected = signal<number[]>([]);
  protected readonly search = signal('');
  protected readonly settingsTab = signal('type');
  protected readonly settingsPage = signal(1);
  protected readonly settingsPageSize = signal(10);
  protected readonly editorOpen = signal(false);
  protected readonly settingsView = signal(false);
  protected draft: Row = {};
  protected readonly settingTabs = [
    { key: 'type', label: 'Appraisal Types', icon: 'calendar_today', singular: 'Appraisal Type', add: 'Add Appraisal Type', nameLabel: 'Type Name', blurb: 'Define the types of appraisal cycles (e.g., Annual, Half-Yearly, Quarterly) used in the organization.', showDescription: true, showFrequency: true, showRange: false, showWeight: false, showScore: false, showCategory: false, locked: false },
    { key: 'band', label: 'Rating Scale', icon: 'star', singular: 'Rating Band', add: '', nameLabel: 'Rating', blurb: 'The 1 to 5 scale used to name the appraisal result.', showDescription: false, showFrequency: false, showRange: true, showWeight: false, showScore: true, showCategory: false, locked: true },
    { key: 'category', label: 'Goal Categories', icon: 'track_changes', singular: 'Goal Category', add: 'Add Goal Category', nameLabel: 'Category', blurb: 'Categories used when goals and KPIs are assigned.', showDescription: true, showFrequency: false, showRange: false, showWeight: false, showScore: false, showCategory: false, locked: false },
    { key: 'kpi', label: 'KPI Library', icon: 'bar_chart', singular: 'KPI', add: 'Add KPI', nameLabel: 'KPI', blurb: 'Measurable KPIs linked to a goal category.', showDescription: true, showFrequency: false, showRange: false, showWeight: false, showScore: false, showCategory: true, locked: false },
    { key: 'competency', label: 'Competency Library', icon: 'groups', singular: 'Competency', add: 'Add Competency', nameLabel: 'Competency', blurb: 'Competencies reviewed during the appraisal.', showDescription: true, showFrequency: false, showRange: false, showWeight: false, showScore: false, showCategory: false, locked: false },
    { key: 'weight', label: 'Weightage', icon: 'scale', singular: 'Weight', add: '', nameLabel: 'Component', blurb: 'Weights used to calculate the appraisal score. They must total 100%.', showDescription: false, showFrequency: false, showRange: false, showWeight: true, showScore: false, showCategory: false, locked: true },
    { key: 'workflow', label: 'Workflow', icon: 'account_tree', singular: 'Workflow Stage', add: '', nameLabel: 'Stage', blurb: 'Suggested appraisal flow. HR can rename a stage before the first cycle is published.', showDescription: true, showFrequency: false, showRange: false, showWeight: false, showScore: false, showCategory: false, locked: true },
    { key: 'eligibility', label: 'Eligibility Rules', icon: 'verified_user', singular: 'Eligibility Rule', add: 'Add Eligibility Rule', nameLabel: 'Rule', blurb: 'Suggested rules for who is included in a cycle. HR can change them.', showDescription: true, showFrequency: false, showRange: false, showWeight: false, showScore: false, showCategory: false, locked: false },
    { key: 'notification', label: 'Notifications', icon: 'notifications', singular: 'Notification', add: 'Add Notification', nameLabel: 'Event', blurb: 'Notification events for the appraisal process. HR can turn each one on or off.', showDescription: true, showFrequency: false, showRange: false, showWeight: false, showScore: false, showCategory: false, locked: false },
  ];
  protected readonly page = signal(1);
  protected readonly pageSize = 10;
  protected readonly filteredRows = computed(() => {
    const term = this.search().trim().toLowerCase();
    return this.rows().filter((row) => !term || `${row['employeeName']} ${row['employeeCode']} ${row['departmentName']}`.toLowerCase().includes(term));
  });
  protected readonly pagedRows = computed(() => {
    const start = (this.page() - 1) * this.pageSize;
    return this.filteredRows().slice(start, start + this.pageSize);
  });
  protected review: Row = {};
  protected goalDraft: Row[] = [];
  protected cycleForm: Row = this.blankCycle();
  protected goalForm: Row = {};
  protected goalKpis: Row[] = [];
  protected periodStartDate: Date | null = null;
  protected periodEndDate: Date | null = null;
  protected deadlineDates: Record<string, Date | null> = {};
  protected goalStartDate: Date | null = null;
  protected goalDueDate: Date | null = null;
  protected readonly cycleOpen = signal(false);
  protected readonly cycleView = signal(false);
  protected readonly cycleStep = signal(1);
  protected readonly cycleYear = signal('');
  protected readonly cycleTypeFilter = signal('');
  protected readonly cycleDepartment = signal<number | ''>('');
  protected readonly cycleStatus = signal('');
  protected readonly cyclePage = signal(1);
  protected readonly departmentIds = signal<number[]>([0]);
  protected readonly designationIds = signal<number[]>([0]);
  protected readonly preview = signal<Row>({});
  protected readonly goalTab = signal<'employee' | 'mine'>('employee');
  protected readonly goalStatus = signal('');
  protected readonly goalSearch = signal('');
  protected readonly goalPage = signal(1);
  protected readonly goalTotal = signal(0);
  protected readonly goalSummary = signal<Row>({});
  protected readonly goalOpen = signal(false);
  protected readonly goalView = signal(false);
  protected readonly goalTried = signal(false);
  protected readonly cycleSteps = [
    { n: 1, label: 'Details' },
    { n: 2, label: 'Eligibility' },
    { n: 3, label: 'Deadlines' },
    { n: 4, label: 'Review' },
  ];
  protected readonly deadlineFields = [
    { code: 'GOAL', label: 'Goal Setting Deadline' },
    { code: 'CONFIRM', label: 'Goal Confirmation Deadline' },
    { code: 'SELF', label: 'Self Assessment Deadline' },
    { code: 'MANAGER', label: 'Manager Review Deadline' },
    { code: 'HOD', label: 'HOD Review Deadline' },
    { code: 'CALIBRATION', label: 'Calibration Deadline' },
    { code: 'APPROVAL', label: 'Final Approval Deadline' },
    { code: 'LETTER', label: 'Appraisal Publication Date' },
  ];
  protected readonly canManage = this.auth.hasPermission('hr.performance.manage');
  protected readonly canApprove = this.auth.hasPermission('hr.performance.approve');
  protected readonly canConfigure = this.auth.hasPermission('hr.performance.configure');

  constructor() {
    this.route.data.subscribe((data) => {
      this.section.set(String(data['section'] || 'dashboard'));
      this.detail.set(null);
      this.page.set(1);
      this.search.set('');
      this.reload();
    });
  }

  protected kpis(): { label: string; key: string; icon: string }[] {
    return [
      { label: 'Total Eligible Employees', key: 'totalEligible', icon: 'groups' },
      { label: 'Goal Setting Completed', key: 'goalSetting', icon: 'flag' },
      { label: 'Self Assessment Completed', key: 'selfDone', icon: 'fact_check' },
      { label: 'Manager Review Pending', key: 'managerPending', icon: 'rate_review' },
      { label: 'HOD Review Pending', key: 'hodPending', icon: 'apartment' },
      { label: 'Final Approved', key: 'finalApproved', icon: 'verified' },
    ];
  }

  protected kpi(key: string): number {
    const kpis = (this.dashboard()['kpis'] as Row) || {};
    return Number(kpis[key] || 0);
  }

  protected cycles(): Row[] {
    return (this.dashboard()['cycles'] as Row[]) || [];
  }

  protected departments(): Row[] {
    return (this.dashboard()['departments'] as Row[]) || [];
  }

  protected pending(): Row[] {
    return (this.dashboard()['pending'] as Row[]) || [];
  }

  protected reload(): void {
    this.loading.set(true);
    this.error.set('');
    const filters = { cycleId: this.cycleId(), departmentId: this.departmentId() };
    this.api.get('/dashboard', filters).subscribe({
      next: (data) => {
        this.dashboard.set(data);
        this.loading.set(false);
        this.loadSection();
      },
      error: () => {
        this.loading.set(false);
        this.error.set('Performance data could not be loaded. Apply the performance database script if this is the first run.');
      },
    });
  }

  protected loadSection(): void {
    const section = this.section();
    const filters = { cycleId: this.cycleId(), departmentId: this.departmentId(), stage: STAGES[section] || '', pageSize: 50 };
    if (['goals', 'employees', 'self', 'manager', 'hod', 'calibration', 'approval', 'letters', 'development'].includes(section)) {
      this.api.get('/employees', filters).subscribe((data) => this.rows.set((data['items'] as Row[]) || []));
    }
    if (section === 'reports') this.api.get('/reports', filters).subscribe((data) => this.report.set(data));
    if (section === 'goals') this.loadGoalBoard();
    if (section === 'settings' || section === 'cycles' || section === 'goals') this.api.get('/settings').subscribe((data) => this.settings.set((data['items'] as Row[]) || []));
  }

  protected open(row: Row): void {
    this.api.get(`/employees/${row['id']}`).subscribe((data) => {
      this.detail.set(data);
      const selfReview = (data['selfReview'] as Row) || {};
      const manager = (data['managerReview'] as Row) || {};
      const hod = (data['hodReview'] as Row) || {};
      this.review = { ...selfReview, ...manager, ...hod, rating: manager['rating'] || hod['rating'] || '' };
      this.goalDraft = ((data['goals'] as Row[]) || []).map((goal) => ({ ...goal }));
      if (!this.goalDraft.length) this.goalDraft = [{ name: '', weightage: 100, targetValue: 100 }];
    });
  }

  protected close(): void {
    this.detail.set(null);
  }

  protected publish(id: number): void {
    const publishSaved = (cycleId: number) => {
      PerformanceConfirmationDialog.open(this.dialog, {
        title: 'Publish appraisal cycle',
        message: 'Eligible employees will be enrolled in this cycle. Continue?',
        confirmText: 'Publish',
      }).subscribe((confirmed) => {
        if (!confirmed) return;
        this.publishNow(cycleId);
      });
    };
    if (id) {
      publishSaved(id);
      return;
    }
    this.api.post('/cycles', this.cyclePayload()).subscribe({
      next: (data) => {
        this.cycleForm['id'] = data['id'];
        publishSaved(Number(data['id']));
      },
      error: (err) => this.error.set(err?.error?.detail || 'The cycle was not saved.'),
    });
  }

  private publishNow(id: number): void {
    this.api.post(`/cycles/${id}/publish`).subscribe({
      next: (data) => { this.message.set(`Cycle published. ${data['enrolled'] || 0} employees enrolled.`); this.reload(); },
      error: (err) => this.error.set(err?.error?.detail || 'The cycle was not published.'),
    });
  }

  protected saveGoals(submit: boolean): void {
    const id = this.memberId();
    if (!id) return;
    this.api.post(`/employees/${id}/goals`, { goals: this.goalDraft, submit }).subscribe({
      next: () => { this.message.set(submit ? 'Goals assigned.' : 'Goals saved.'); this.reload(); },
      error: (err) => this.error.set(err?.error?.detail || 'Goals were not saved.'),
    });
  }

  protected confirm(accept: boolean): void {
    const id = this.memberId();
    if (!id) return;
    this.api.post(`/employees/${id}/confirm`, { accept, comments: this.review['comments'] || '' }).subscribe({
      next: () => { this.message.set(accept ? 'Goals confirmed.' : 'Change requested.'); this.reload(); },
      error: (err) => this.error.set(err?.error?.detail || 'Goals were not confirmed.'),
    });
  }

  protected saveSelf(submit: boolean): void {
    const id = this.memberId();
    if (!id) return;
    this.api.post(`/employees/${id}/self`, { ...this.review, goals: this.goalDraft, submit }).subscribe({
      next: () => { this.message.set(submit ? 'Self assessment submitted.' : 'Draft saved.'); this.reload(); },
      error: (err) => this.error.set(err?.error?.detail || 'The self assessment was not saved.'),
    });
  }

  protected saveReview(kind: 'manager' | 'hod', submit: boolean): void {
    const id = this.memberId();
    if (!id) return;
    this.api.post(`/employees/${id}/${kind}`, { ...this.review, goals: this.goalDraft, submit }).subscribe({
      next: () => { this.message.set(submit ? 'Review submitted.' : 'Draft saved.'); this.reload(); },
      error: (err) => this.error.set(err?.error?.detail || 'The review was not saved.'),
    });
  }

  protected calibrate(): void {
    const id = this.memberId();
    const score = (this.detail()?.['score'] as Row) || {};
    if (!id) return;
    this.api.post(`/employees/${id}/calibrate`, {
      originalRating: score['score'],
      adjustedRating: this.review['adjustedRating'] || score['score'],
      reason: this.review['reason'] || '',
      potential: this.review['potential'] || 'Medium',
      submit: true,
    }).subscribe({
      next: () => { this.message.set('Calibration saved.'); this.reload(); },
      error: (err) => this.error.set(err?.error?.detail || 'Calibration was not saved.'),
    });
  }

  protected decide(decision: string): void {
    const id = this.memberId();
    if (!id) return;
    PerformanceConfirmationDialog.open(this.dialog, {
      title: `${decision} appraisal`,
      message: `Save this appraisal as ${decision}?`,
      confirmText: decision,
      destructive: decision === 'Rejected',
    }).subscribe((confirmed) => {
      if (confirmed) this.decideNow(id, decision);
    });
  }

  private decideNow(id: number, decision: string): void {
    this.api.post(`/employees/${id}/approve`, { decision, comments: this.review['comments'] || '', incrementPercent: this.review['incrementPercent'] || null }).subscribe({
      next: () => { this.message.set(decision); this.reload(); },
      error: (err) => this.error.set(err?.error?.detail || 'The decision was not saved.'),
    });
  }

  protected bulkApprove(): void {
    PerformanceConfirmationDialog.open(this.dialog, {
      title: 'Approve selected appraisals',
      message: `Approve ${this.selected().length} selected appraisals?`,
      confirmText: 'Approve',
    }).subscribe((confirmed) => {
      if (confirmed) this.bulkApproveNow();
    });
  }

  private bulkApproveNow(): void {
    this.api.post('/approve-bulk', { ids: this.selected(), decision: 'Approved', incrementPercent: this.review['incrementPercent'] || null }).subscribe({
      next: () => { this.message.set('Selected appraisals approved.'); this.selected.set([]); this.reload(); },
      error: (err) => this.error.set(err?.error?.detail || 'Bulk approval was not saved.'),
    });
  }

  protected publishLetter(): void {
    const id = this.memberId();
    if (!id) return;
    this.api.post(`/employees/${id}/letter`).subscribe({
      next: () => { this.message.set('Appraisal letter published.'); this.reload(); },
      error: (err) => this.error.set(err?.error?.detail || 'The letter was not published.'),
    });
  }

  protected downloadLetter(): void {
    const id = this.memberId();
    if (!id) return;
    this.api.pdf(id).subscribe((blob) => {
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `appraisal-${id}.pdf`;
      link.click();
      URL.revokeObjectURL(url);
    });
  }

  protected saveDevelopment(completeCycle: boolean): void {
    const id = this.memberId();
    if (!id) return;
    if (!completeCycle) {
      this.saveDevelopmentNow(id, false);
      return;
    }
    PerformanceConfirmationDialog.open(this.dialog, {
      title: 'Close appraisal',
      message: 'Close this employee appraisal? The cycle stays open until every employee is closed.',
      confirmText: 'Close appraisal',
    }).subscribe((confirmed) => {
      if (confirmed) this.saveDevelopmentNow(id, true);
    });
  }

  private saveDevelopmentNow(id: number, completeCycle: boolean): void {
    this.api.post(`/employees/${id}/development`, { ...this.review, completeCycle }).subscribe({
      next: () => { this.message.set(completeCycle ? 'Appraisal cycle closed for this employee.' : 'Development plan saved.'); this.reload(); },
      error: (err) => this.error.set(err?.error?.detail || 'The development plan was not saved.'),
    });
  }

  protected sendBack(): void {
    const id = this.memberId();
    if (!id) return;
    this.api.post(`/employees/${id}/send-back`, { comments: this.review['comments'] || '' }).subscribe({
      next: () => { this.message.set('Sent back to the previous stage.'); this.reload(); },
      error: (err) => this.error.set(err?.error?.detail || 'The appraisal was not sent back.'),
    });
  }

  protected activeSetting(): (typeof this.settingTabs)[number] {
    return this.settingTabs.find((tab) => tab.key === this.settingsTab()) || this.settingTabs[0];
  }

  protected chooseSetting(key: string): void {
    this.settingsTab.set(key);
    this.settingsPage.set(1);
    this.closeSetting();
  }

  protected settingRows(): Row[] {
    return this.settings().filter((item) => item['kind'] === this.settingsTab());
  }

  protected pagedSettings(): Row[] {
    const start = (this.settingsPage() - 1) * this.settingsPageSize();
    return this.settingRows().slice(start, start + this.settingsPageSize());
  }

  protected settingsPageCount(): number {
    return Math.max(1, Math.ceil(this.settingRows().length / this.settingsPageSize()));
  }

  protected settingsFrom(): number {
    return this.settingRows().length ? (this.settingsPage() - 1) * this.settingsPageSize() + 1 : 0;
  }

  protected settingsTo(): number {
    return Math.min(this.settingsPage() * this.settingsPageSize(), this.settingRows().length);
  }

  protected appraisalTypes(): string[] {
    const names = this.settings()
      .filter((item) => item['kind'] === 'type' && item['isActive'] !== false)
      .map((item) => String(item['name']));
    return names;
  }

  protected goalCategories(): Row[] {
    return this.settings().filter((item) => item['kind'] === 'category' && item['isActive'] !== false);
  }

  protected frequencyClass(value: unknown): string {
    const tone = String(value || '').toLowerCase();
    if (tone.includes('semi')) return 'freq semi';
    if (tone.includes('quarter')) return 'freq quarter';
    if (tone.includes('month')) return 'freq month';
    if (tone.includes('probation')) return 'freq semi';
    if (tone.includes('project')) return 'freq quarter';
    return value ? 'freq year' : '';
  }

  protected openSetting(row?: Row, view = false): void {
    this.settingsView.set(view);
    this.draft = row
      ? { ...row }
      : { kind: this.settingsTab(), isActive: true, frequency: this.settingsTab() === 'type' ? 'Yearly' : '' };
    this.editorOpen.set(true);
  }

  protected closeSetting(): void {
    this.editorOpen.set(false);
    this.settingsView.set(false);
    this.draft = {};
  }

  protected toggleSetting(row: Row): void {
    this.api.post('/settings', { items: [{ ...row, kind: row['kind'], isActive: row['isActive'] === false }] }).subscribe({
      next: (data) => {
        this.settings.set((data['items'] as Row[]) || []);
        this.message.set(row['isActive'] === false ? 'Setting activated.' : 'Setting deactivated.');
        this.error.set('');
      },
      error: (err) => this.error.set(err?.error?.detail || 'The status was not changed.'),
    });
  }

  protected saveMaster(): void {
    const item = { ...this.draft, kind: this.settingsTab(), isActive: this.draft['isActive'] !== false };
    this.api.post('/settings', { items: [item] }).subscribe({
      next: (data) => {
        this.settings.set((data['items'] as Row[]) || []);
        this.message.set('Settings saved.');
        this.error.set('');
        this.closeSetting();
      },
      error: (err) => this.error.set(err?.error?.detail || 'Settings were not saved.'),
    });
  }

  protected removeSetting(row: Row): void {
    PerformanceConfirmationDialog.open(this.dialog, {
      title: `Delete ${row['name']}`,
      message: 'Remove this settings record?',
      confirmText: 'Delete',
      destructive: true,
    }).subscribe((confirmed) => {
      if (!confirmed) return;
      this.api.post('/settings', { items: [{ id: row['id'], kind: row['kind'], remove: true }] }).subscribe({
        next: (data) => {
          this.settings.set((data['items'] as Row[]) || []);
          this.message.set('Settings record removed.');
        },
        error: (err) => this.error.set(err?.error?.detail || 'The record was not removed.'),
      });
    });
  }

  protected exportReport(): void {
    this.api.csv({ cycleId: this.cycleId(), departmentId: this.departmentId() }).subscribe((blob) => {
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = 'performance-report.csv';
      link.click();
      URL.revokeObjectURL(url);
    });
  }

  protected toggle(id: number): void {
    const current = this.selected();
    this.selected.set(current.includes(id) ? current.filter((item) => item !== id) : [...current, id]);
  }

  protected addGoal(): void {
    this.goalDraft = [...this.goalDraft, { name: '', weightage: 0, targetValue: 100 }];
  }

  protected member(): Row {
    return (this.detail()?.['employee'] as Row) || {};
  }

  protected goals(): Row[] {
    return (this.detail()?.['goals'] as Row[]) || [];
  }

  protected history(): Row[] {
    return (this.detail()?.['history'] as Row[]) || [];
  }

  protected score(): Row {
    return (this.detail()?.['score'] as Row) || {};
  }

  protected reportRows(key: string): Row[] {
    return (this.report()[key] as Row[]) || [];
  }

  protected text(value: unknown): string {
    return value == null || value === '' ? '—' : String(value);
  }

  protected title(): string {
    const titles: Record<string, string> = {
      dashboard: 'Performance Dashboard',
      cycles: 'Appraisal Cycles',
      goals: 'Goals & KPIs',
      employees: 'Employee Performance',
      self: 'My Self Assessment',
      manager: 'Manager Reviews',
      hod: 'HOD Reviews',
      calibration: 'Rating Calibration',
      approval: 'Final Approval',
      letters: 'Appraisal Letters',
      development: 'Training & Development',
      reports: 'Performance Reports',
      settings: 'Performance Settings',
    };
    return titles[this.section()] || 'Performance Management';
  }

  protected subtitle(): string {
    const notes: Record<string, string> = {
      dashboard: 'Appraisal progress for the selected cycle and department.',
      cycles: 'Create, manage and track performance appraisal cycles.',
      goals: 'Assign goals and KPIs for employees in a published appraisal cycle.',
      employees: 'Appraisal records for employees enrolled in a published cycle.',
      self: 'Review your goals and submit the self assessment.',
      manager: 'Review the employees who report to you.',
      hod: 'Review the employees in the department you head.',
      calibration: 'Adjust a rating only with a reason. The original rating is kept.',
      approval: 'Approve, hold or reject. Increment is a recommendation and does not change payroll.',
      letters: 'Publish the appraisal letter after final approval.',
      development: 'Record the development plan, then close the employee appraisal.',
      reports: 'Department, rating and stage figures from stored appraisals.',
      settings: 'Configure and manage master data for the performance appraisal process.',
    };
    return notes[this.section()] || '';
  }

  protected pageCount(): number {
    return Math.max(1, Math.ceil(this.filteredRows().length / this.pageSize));
  }

  protected pageFrom(): number {
    return this.filteredRows().length ? (this.page() - 1) * this.pageSize + 1 : 0;
  }

  protected pageTo(): number {
    return Math.min(this.page() * this.pageSize, this.filteredRows().length);
  }

  protected show(action: string): boolean {
    const stage = String(this.member()['stage'] || '');
    const allowed: Record<string, string[]> = {
      GOAL: ['goals-save', 'goals-assign', 'confirm-yes', 'confirm-no'],
      CONFIRM: ['confirm-yes', 'confirm-no', 'send-back'],
      SELF: ['self-draft', 'self-submit', 'send-back'],
      MANAGER: ['manager', 'send-back'],
      HOD: ['hod', 'send-back'],
      CALIBRATION: ['calibrate', 'send-back'],
      APPROVAL: ['approve', 'hold', 'reject', 'send-back'],
      LETTER: ['letter', 'pdf', 'send-back'],
      DEVELOPMENT: ['development', 'close', 'send-back'],
    };
    return (allowed[stage] || []).includes(action);
  }

  private memberId(): number | null {
    const id = this.member()['id'];
    return id ? Number(id) : null;
  }

  protected financialYears(): string[] {
    const stored = (this.dashboard()['financialYears'] as string[]) || [];
    const current = this.yearLabel(new Date());
    return stored.length ? stored : [current];
  }

  protected designations(): Row[] {
    return (this.dashboard()['designations'] as Row[]) || [];
  }

  protected publishedCycles(): Row[] {
    return this.cycles().filter((cycle) => cycle['status'] === 'Published' || cycle['displayStatus'] === 'Published' || cycle['displayStatus'] === 'In Progress');
  }

  protected filteredCycles(): Row[] {
    return this.cycles().filter((cycle) => {
      const year = !this.cycleYear() || cycle['financialYear'] === this.cycleYear();
      const type = !this.cycleTypeFilter() || cycle['cycleType'] === this.cycleTypeFilter();
      const status = !this.cycleStatus() || cycle['displayStatus'] === this.cycleStatus();
      const department = this.cycleDepartment();
      const ids = (cycle['departmentIds'] as number[]) || [];
      const departmentMatch = !department || !ids.length || ids.includes(Number(department));
      return year && type && status && departmentMatch;
    });
  }

  protected pagedCycles(): Row[] {
    const start = (this.cyclePage() - 1) * 10;
    return this.filteredCycles().slice(start, start + 10);
  }

  protected cyclePageCount(): number {
    return Math.max(1, Math.ceil(this.filteredCycles().length / 10));
  }

  protected cycleFrom(): number {
    return this.filteredCycles().length ? (this.cyclePage() - 1) * 10 + 1 : 0;
  }

  protected cycleTo(): number {
    return Math.min(this.cyclePage() * 10, this.filteredCycles().length);
  }

  protected cycleCount(status: string): number {
    if (status === 'total') return this.cycles().length;
    return this.cycles().filter((cycle) => cycle['displayStatus'] === status).length;
  }

  protected cycleChip(status: unknown): string {
    const value = String(status || '');
    if (value === 'Completed') return 'state on';
    if (value === 'In Progress') return 'state draft';
    if (value === 'Published') return 'state info';
    return 'state';
  }

  protected shortDate(value: unknown): string {
    const text = String(value || '').slice(0, 10);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(text)) return text ? String(value) : '—';
    const [year, month, day] = text.split('-');
    return `${day}-${month}-${year}`;
  }

  protected openCycle(cycle?: Row, view = false, step = 1): void {
    this.cycleForm = cycle ? { ...cycle, employeeIds: [...((cycle['employeeIds'] as number[]) || [])] } : this.blankCycle();
    const departments = (cycle?.['departmentIds'] as number[]) || [];
    const designations = (cycle?.['designationIds'] as number[]) || [];
    this.departmentIds.set(departments.length ? departments.map(Number) : [0]);
    this.designationIds.set(designations.length ? designations.map(Number) : [0]);
    this.syncPickerDates();
    this.cycleView.set(view);
    this.cycleStep.set(step);
    this.preview.set({});
    this.cycleOpen.set(true);
    if (step >= 2) this.loadPreview();
  }

  protected closeCycle(): void {
    this.cycleOpen.set(false);
    this.cycleView.set(false);
  }

  protected nextCycle(): void {
    if (!this.validStep(this.cycleStep())) return;
    const step = Math.min(4, this.cycleStep() + 1);
    this.cycleStep.set(step);
    if (step === 2 || step === 4) this.loadPreview();
  }

  protected previousCycle(): void {
    this.cycleStep.set(Math.max(1, this.cycleStep() - 1));
  }

  protected goToStep(step: number): void {
    if (step <= this.cycleStep()) this.cycleStep.set(step);
    else this.nextCycle();
  }

  protected setFinancialYear(year: string): void {
    this.cycleForm['financialYear'] = year;
    const period = this.periodForYear(year);
    this.cycleForm['periodStart'] = period.start;
    this.cycleForm['periodEnd'] = period.end;
    this.periodStartDate = this.parseDate(period.start);
    this.periodEndDate = this.parseDate(period.end);
  }

  protected onPeriodStart(value: Date | null): void {
    this.periodStartDate = value;
    this.cycleForm['periodStart'] = this.isoDate(value);
  }

  protected onPeriodEnd(value: Date | null): void {
    this.periodEndDate = value;
    this.cycleForm['periodEnd'] = this.isoDate(value);
  }

  protected onDeadline(code: string, value: Date | null): void {
    this.deadlineDates = { ...this.deadlineDates, [code]: value };
    const deadlines = { ...((this.cycleForm['deadlines'] as Row) || {}) };
    deadlines[code] = this.isoDate(value);
    this.cycleForm['deadlines'] = deadlines;
  }

  protected deadline(code: string): string {
    return String(((this.cycleForm['deadlines'] as Row) || {})[code] || '');
  }

  protected setDepartments(values: number[]): void {
    const ids = (values || []).map(Number);
    const next = !ids.length || (ids.includes(0) && !this.departmentIds().includes(0)) ? [0] : ids.filter((id) => id !== 0);
    this.departmentIds.set(next.length ? next : [0]);
    this.cycleForm['departmentIds'] = this.departmentIds().filter((id) => id !== 0);
  }

  protected setDesignations(values: number[]): void {
    const ids = (values || []).map(Number);
    const next = !ids.length || (ids.includes(0) && !this.designationIds().includes(0)) ? [0] : ids.filter((id) => id !== 0);
    this.designationIds.set(next.length ? next : [0]);
    this.cycleForm['designationIds'] = this.designationIds().filter((id) => id !== 0);
  }

  protected sameId(left: number, right: number): boolean {
    return Number(left) === Number(right);
  }

  protected departmentName(id: number): string {
    return String(this.departments().find((item) => Number(item['id']) === Number(id))?.['name'] || id);
  }

  protected designationName(id: number): string {
    return String(this.designations().find((item) => Number(item['id']) === Number(id))?.['name'] || id);
  }

  protected scopeLabel(kind: 'department' | 'designation'): string {
    const ids = kind === 'department' ? this.departmentIds() : this.designationIds();
    if (ids.includes(0)) return kind === 'department' ? 'All Departments' : 'All Designations';
    const names = ids.map((id) => kind === 'department' ? this.departmentName(id) : this.designationName(id));
    return names.join(', ') || '—';
  }

  protected loadPreview(): void {
    this.api.post('/cycles/eligibility', this.cyclePayload()).subscribe({
      next: (data) => this.preview.set(data),
      error: (err) => this.error.set(err?.error?.detail || 'Eligibility could not be loaded.'),
    });
  }

  protected previewCount(key: string): number {
    return Number(this.preview()[key] || 0);
  }

  protected previewRows(): Row[] {
    return [...((this.preview()['eligible'] as Row[]) || []), ...((this.preview()['excluded'] as Row[]) || [])];
  }

  protected isChosen(id: unknown): boolean {
    return ((this.cycleForm['employeeIds'] as number[]) || []).map(Number).includes(Number(id));
  }

  protected toggleEmployee(id: unknown): void {
    const current = ((this.cycleForm['employeeIds'] as number[]) || []).map(Number);
    const value = Number(id);
    this.cycleForm['employeeIds'] = current.includes(value) ? current.filter((item) => item !== value) : [...current, value];
  }

  protected masterNames(kind: string): string[] {
    return this.settings()
      .filter((item) => item['kind'] === kind && item['isActive'] !== false)
      .map((item) => String(item['name']));
  }

  protected saveCycle(): void {
    this.api.post('/cycles', this.cyclePayload()).subscribe({
      next: (data) => {
        this.cycleForm['id'] = data['id'];
        this.message.set('Cycle saved as draft.');
        this.reload();
      },
      error: (err) => this.error.set(err?.error?.detail || 'The cycle was not saved.'),
    });
  }

  protected closeCycleRecord(id: number): void {
    PerformanceConfirmationDialog.open(this.dialog, {
      title: 'Close appraisal cycle',
      message: 'Close this cycle? Open employee appraisals must be finished first.',
      confirmText: 'Close',
    }).subscribe((confirmed) => {
      if (!confirmed) return;
      this.api.post(`/cycles/${id}/close`, {}).subscribe({
        next: () => { this.message.set('Cycle closed.'); this.reload(); },
        error: (err) => this.error.set(err?.error?.detail || 'The cycle was not closed.'),
      });
    });
  }

  protected loadGoalBoard(): void {
    this.api.get('/goals/board', {
      cycleId: this.cycleId(),
      departmentId: this.departmentId(),
      goalStatus: this.goalStatus(),
      search: this.goalSearch(),
      mine: this.goalTab() === 'mine',
      page: this.goalPage(),
      pageSize: 10,
    }).subscribe({
      next: (data) => {
        this.rows.set((data['items'] as Row[]) || []);
        this.goalTotal.set(Number(data['total'] || 0));
        this.goalSummary.set((data['summary'] as Row) || {});
      },
      error: (err) => this.error.set(err?.error?.detail || 'Goals could not be loaded.'),
    });
  }

  protected goalPages(): number {
    return Math.max(1, Math.ceil(this.goalTotal() / 10));
  }

  protected openGoal(row?: Row, view = false, editExisting = false): void {
    const memberId = row?.['id'];
    this.goalForm = {
      memberId: memberId || '',
      cycleId: row?.['cycleId'] || this.cycleId(),
      employeeName: row?.['employeeName'] || '',
      employeeCode: row?.['employeeCode'] || '',
      departmentName: row?.['departmentName'] || '',
      designationName: row?.['designationName'] || '',
      cycleName: row?.['cycleName'] || '',
      category: '',
      name: '',
      description: '',
      periodStart: '',
      dueOn: '',
      weightage: '',
    };
    this.goalStartDate = null;
    this.goalDueDate = null;
    this.goalKpis = [{ name: '', targetText: '', measureType: 'Percentage', weightage: '' }];
    this.goalTried.set(false);
    this.goalView.set(view);
    this.goalOpen.set(true);
    if (!memberId) return;
    this.api.get(`/employees/${memberId}`).subscribe((data) => {
      const employee = (data['employee'] as Row) || {};
      const goals = (data['goals'] as Row[]) || [];
      this.goalForm['employeeName'] = employee['employeeName'];
      this.goalForm['employeeCode'] = employee['employeeCode'];
      this.goalForm['departmentName'] = employee['departmentName'];
      this.goalForm['designationName'] = employee['designationName'];
      this.goalForm['cycleName'] = employee['cycleName'];
      this.goalForm['existing'] = goals;
      const first = goals[0];
      if ((view || editExisting) && first) this.editGoal(first);
    });
  }

  protected newGoal(): void {
    this.goalForm = {
      memberId: this.goalForm['memberId'],
      cycleId: this.goalForm['cycleId'],
      employeeName: this.goalForm['employeeName'],
      employeeCode: this.goalForm['employeeCode'],
      departmentName: this.goalForm['departmentName'],
      designationName: this.goalForm['designationName'],
      cycleName: this.goalForm['cycleName'],
      existing: this.goalForm['existing'],
      category: '',
      name: '',
      description: '',
      periodStart: '',
      dueOn: '',
      weightage: '',
    };
    this.goalStartDate = null;
    this.goalDueDate = null;
    this.goalKpis = [{ name: '', targetText: '', measureType: 'Percentage', weightage: '' }];
    this.goalTried.set(false);
    this.goalView.set(false);
  }

  protected editGoal(goal: Row): void {
    this.goalForm = {
      ...this.goalForm,
      id: goal['id'],
      category: goal['categoryName'] || '',
      name: goal['name'] || '',
      description: goal['description'] || '',
      periodStart: String(goal['periodStart'] || '').slice(0, 10),
      dueOn: String(goal['dueOn'] || '').slice(0, 10),
      weightage: goal['weightage'] || '',
    };
    this.goalStartDate = this.parseDate(goal['periodStart']);
    this.goalDueDate = this.parseDate(goal['dueOn']);
    const kpis = (goal['kpis'] as Row[]) || [];
    this.goalKpis = kpis.length
      ? kpis.map((item) => ({ ...item, measureType: item['measureType'] || 'Percentage' }))
      : [{ name: '', targetText: '', measureType: 'Percentage', weightage: '' }];
  }

  protected addKpi(): void {
    this.goalKpis = [...this.goalKpis, { name: '', targetText: '', measureType: 'Percentage', weightage: '' }];
  }

  protected removeKpi(index: number): void {
    this.goalKpis = this.goalKpis.filter((_, item) => item !== index);
    if (!this.goalKpis.length) this.addKpi();
  }

  protected kpiTotal(): number {
    return this.goalKpis.reduce((sum, item) => sum + Number(item['weightage'] || 0), 0);
  }

  protected weightTone(value: number, exact = false): string {
    if (!value) return 'wait';
    if (exact) return value === 100 ? 'ok' : 'bad';
    return value > 0 && value <= 100 ? 'ok' : 'bad';
  }

  protected focusKpi(index: number): void {
    document.getElementById(`kpi-name-${index}`)?.focus();
  }

  protected initials(name: unknown): string {
    const parts = String(name || '').trim().split(/\s+/).filter(Boolean);
    return ((parts[0]?.[0] || '') + (parts[1]?.[0] || '')).toUpperCase() || '—';
  }

  protected onGoalStart(value: Date | null): void {
    this.goalStartDate = value;
    this.goalForm['periodStart'] = this.isoDate(value);
  }

  protected onGoalDue(value: Date | null): void {
    this.goalDueDate = value;
    this.goalForm['dueOn'] = this.isoDate(value);
  }

  protected saveGoal(submit: boolean): void {
    this.goalTried.set(true);
    const memberId = Number(this.goalForm['memberId'] || 0);
    if (!memberId || !this.goalForm['category'] || !this.goalForm['name'] || !this.goalForm['periodStart'] || !this.goalForm['dueOn'] || !this.goalForm['weightage']) {
      this.error.set('Complete the required goal fields.');
      return;
    }
    if (this.kpiTotal() !== 100) {
      this.error.set('KPI weightage must total 100%.');
      return;
    }
    this.api.post(`/employees/${memberId}/goal`, {
      id: this.goalForm['id'],
      category: this.goalForm['category'],
      name: this.goalForm['name'],
      description: this.goalForm['description'],
      periodStart: this.goalForm['periodStart'],
      dueOn: this.goalForm['dueOn'],
      weightage: Number(this.goalForm['weightage'] || 0),
      submit,
      kpis: this.goalKpis,
    }).subscribe({
      next: () => {
        this.message.set(submit ? 'Goals sent for confirmation.' : 'Goal saved.');
        this.goalOpen.set(false);
        this.loadGoalBoard();
      },
      error: (err) => this.error.set(err?.error?.detail || 'The goal was not saved.'),
    });
  }

  protected confirmMine(accept: boolean): void {
    const memberId = Number(this.goalForm['memberId'] || 0);
    if (!memberId) return;
    this.api.post(`/employees/${memberId}/confirm`, { accept }).subscribe({
      next: () => {
        this.message.set(accept ? 'Goals confirmed.' : 'Changes requested.');
        this.goalOpen.set(false);
        this.loadGoalBoard();
      },
      error: (err) => this.error.set(err?.error?.detail || 'The goals were not confirmed.'),
    });
  }

  private blankCycle(): Row {
    const period = this.periodForYear('');
    return {
      name: '',
      cycleType: '',
      financialYear: this.yearLabel(this.parseDate(period.start) || new Date()),
      periodStart: period.start,
      periodEnd: period.end,
      description: '',
      selectionMode: 'All',
      departmentIds: [],
      designationIds: [],
      employeeIds: [],
      deadlines: {},
    };
  }

  private cyclePayload(): Row {
    return {
      ...this.cycleForm,
      departmentIds: this.departmentIds().filter((id) => id !== 0),
      designationIds: this.designationIds().filter((id) => id !== 0),
    };
  }

  private validStep(step: number): boolean {
    if (this.cycleView()) return true;
    if (step === 1) {
      const end = String(this.cycleForm['periodEnd'] || '');
      const start = String(this.cycleForm['periodStart'] || '');
      if (!this.cycleForm['name'] || !this.cycleForm['cycleType'] || !this.cycleForm['financialYear'] || !start || !end || end < start) {
        this.error.set('Enter the cycle name, type, financial year and a valid period.');
        return false;
      }
    }
    if (step === 2 && this.cycleForm['selectionMode'] === 'Selected' && !((this.cycleForm['employeeIds'] as number[]) || []).length) {
      this.error.set('Choose the employees for this cycle.');
      return false;
    }
    if (step === 3) {
      const start = String(this.cycleForm['periodStart'] || '');
      const end = String(this.cycleForm['periodEnd'] || '');
      const missing = this.deadlineFields.some((item) => {
        const due = this.deadline(item.code);
        return !due || due < start || due > end;
      });
      if (missing) {
        this.error.set('Enter every deadline inside the appraisal period.');
        return false;
      }
    }
    this.error.set('');
    return true;
  }

  private syncPickerDates(): void {
    this.periodStartDate = this.parseDate(this.cycleForm['periodStart']);
    this.periodEndDate = this.parseDate(this.cycleForm['periodEnd']);
    const deadlines = (this.cycleForm['deadlines'] as Row) || {};
    this.deadlineDates = {};
    for (const item of this.deadlineFields) this.deadlineDates[item.code] = this.parseDate(deadlines[item.code]);
  }

  private periodForYear(label: string): { start: string; end: string } {
    const match = /^(\d{4})/.exec(label);
    const startYear = match ? Number(match[1]) : this.financialStartYear(new Date());
    return { start: `${startYear}-04-01`, end: `${startYear + 1}-03-31` };
  }

  private yearLabel(value: Date): string {
    const start = this.financialStartYear(value);
    return `${start}-${String(start + 1).slice(2)}`;
  }

  private financialStartYear(value: Date): number {
    return value.getMonth() >= 3 ? value.getFullYear() : value.getFullYear() - 1;
  }

  private isoDate(value: Date | null): string {
    if (!value) return '';
    const month = String(value.getMonth() + 1).padStart(2, '0');
    const day = String(value.getDate()).padStart(2, '0');
    return `${value.getFullYear()}-${month}-${day}`;
  }

  private parseDate(value: unknown): Date | null {
    const text = String(value || '').slice(0, 10);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(text)) return null;
    const [year, month, day] = text.split('-').map(Number);
    return new Date(year, month - 1, day);
  }
}
