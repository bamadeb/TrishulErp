import { ChangeDetectionStrategy, Component, Injectable, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatCheckbox } from '@angular/material/checkbox';
import { MatDialog } from '@angular/material/dialog';
import { DateAdapter, MAT_DATE_FORMATS, MAT_DATE_LOCALE, MAT_NATIVE_DATE_FORMATS, NativeDateAdapter, provideNativeDateAdapter } from '@angular/material/core';
import { MatDatepicker, MatDatepickerInput, MatDatepickerToggle } from '@angular/material/datepicker';
import { MatFormField, MatLabel, MatSuffix } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatRadioButton, MatRadioGroup } from '@angular/material/radio';
import { MatOption, MatSelect, MatSelectTrigger } from '@angular/material/select';
import { MatSlideToggle } from '@angular/material/slide-toggle';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { Observable } from 'rxjs';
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

const PERFORMANCE_DATE_FORMATS = {
  parse: { ...MAT_NATIVE_DATE_FORMATS.parse, dateInput: 'DD/MM/YYYY' },
  display: { ...MAT_NATIVE_DATE_FORMATS.display, dateInput: 'DD/MM/YYYY' },
};

@Injectable()
class PerformanceDateAdapter extends NativeDateAdapter {
  override format(date: Date, displayFormat: object): string {
    if (String(displayFormat) !== 'DD/MM/YYYY') return super.format(date, displayFormat);
    const day = String(date.getDate()).padStart(2, '0');
    const month = String(date.getMonth() + 1).padStart(2, '0');
    return `${day}/${month}/${date.getFullYear()}`;
  }

  override parse(value: unknown): Date | null {
    if (value instanceof Date) return Number.isNaN(value.getTime()) ? null : value;
    if (typeof value !== 'string') return super.parse(value);
    const text = value.trim();
    if (!text) return null;
    const match = /^(\d{1,2})[/-](\d{1,2})[/-](\d{4})$/.exec(text);
    if (!match) return super.parse(value);
    const day = Number(match[1]);
    const month = Number(match[2]);
    const year = Number(match[3]);
    const date = new Date(year, month - 1, day);
    if (date.getFullYear() !== year || date.getMonth() !== month - 1 || date.getDate() !== day) return null;
    return date;
  }
}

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
    MatCheckbox,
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
    MatSuffix,
  ],
  providers: [
    provideNativeDateAdapter(),
    { provide: MAT_DATE_LOCALE, useValue: 'en-IN' },
    { provide: DateAdapter, useClass: PerformanceDateAdapter },
    { provide: MAT_DATE_FORMATS, useValue: PERFORMANCE_DATE_FORMATS },
  ],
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
  protected readonly designationId = signal<number | ''>('');
  protected readonly loading = signal(true);
  protected readonly drawerBusy = signal(false);
  protected readonly error = signal('');
  protected readonly message = signal('');
  protected readonly dashboard = signal<Row>({});
  protected readonly rows = signal<Row[]>([]);
  protected readonly detail = signal<Row | null>(null);
  protected readonly settings = signal<Row[]>([]);
  protected readonly weightProfiles = signal<Row[]>([]);
  protected readonly departmentApprovers = signal<Row[]>([]);
  protected readonly settingEmployees = signal<Row[]>([]);
  protected readonly goalMasters = signal<Row>({ categories: [], kpis: [], competencies: [] });
  protected weightProfileForm: Row = { appraisalType: '', departmentId: '', designationId: '', items: [] };
  protected approverForm: Row = { departmentId: '', stageCode: 'HOD', employeeId: '' };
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
    { key: 'band', label: 'Rating Scale', icon: 'star', singular: 'Rating', add: 'Add Rating', nameLabel: 'Rating', blurb: 'The scale used to name the appraisal result. Add a rating, edit its range, or mark it inactive.', showDescription: false, showFrequency: false, showRange: true, showWeight: false, showScore: true, showCategory: false, locked: false },
    { key: 'category', label: 'Goal Categories', icon: 'track_changes', singular: 'Goal Category', add: 'Add Goal Category', nameLabel: 'Category', blurb: 'Department-wise categories used when goals and KPIs are assigned.', showDescription: true, showFrequency: false, showRange: false, showWeight: false, showScore: false, showCategory: false, locked: false },
    { key: 'kpi', label: 'KPI Library', icon: 'bar_chart', singular: 'KPI', add: 'Add KPI', nameLabel: 'KPI', blurb: 'Reusable KPIs mapped to a KRA, KPA, department, designation and goal category.', showDescription: true, showFrequency: true, showRange: false, showWeight: true, showScore: false, showCategory: true, locked: false },
    { key: 'competency', label: 'Competency Library', icon: 'groups', singular: 'Competency', add: 'Add Competency', nameLabel: 'Competency', blurb: 'Technical, Behavioural and Leadership competencies mapped to department and designation.', showDescription: true, showFrequency: false, showRange: false, showWeight: false, showScore: false, showCategory: false, locked: false },
    { key: 'weight', label: 'Weightage', icon: 'scale', singular: 'Weight', add: '', nameLabel: 'Component', blurb: 'Weights used to calculate the appraisal score. They must total 100%.', showDescription: false, showFrequency: false, showRange: false, showWeight: true, showScore: false, showCategory: false, locked: true },
    { key: 'perspective', label: 'Scorecard Perspectives', icon: 'dashboard', singular: 'Perspective', add: '', nameLabel: 'Perspective', blurb: 'Balanced scorecard perspectives. Weights must total 100%.', showDescription: true, showFrequency: false, showRange: false, showWeight: true, showScore: false, showCategory: false, locked: true },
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
  protected selfDraft: Row = {};
  protected managerDraft: Row = {};
  protected hodDraft: Row = {};
  protected readonly recommendationOptions = ['Recommend', 'Recommend with Improvement', 'Not Recommend'];
  protected readonly managerInvalid = signal<Record<string, boolean>>({});
  protected readonly hodInvalid = signal<Record<string, boolean>>({});
  protected goalDraft: Row[] = [];
  protected cycleForm: Row = this.blankCycle();
  protected goalForm: Row = {};
  protected goalKpis: Row[] = [];
  protected kpiSearch = '';
  protected periodStartDate: Date | null = null;
  protected periodEndDate: Date | null = null;
  protected deadlineDates: Record<string, Date | null> = {};
  protected goalStartDate: Date | null = null;
  protected goalDueDate: Date | null = null;
  protected readonly cycleOpen = signal(false);
  protected readonly cycleView = signal(false);
  protected readonly cycleStep = signal(1);
  protected readonly cycleYear = signal(this.yearLabel(new Date()));
  protected readonly cycleTypeFilter = signal('');
  protected readonly cycleDepartment = signal<number | ''>('');
  protected readonly cycleStatus = signal('');
  protected readonly cycleSearch = signal('');
  protected readonly cyclePage = signal(1);
  protected readonly departmentIds = signal<number[]>([0]);
  protected readonly designationIds = signal<number[]>([0]);
  protected readonly preview = signal<Row>({});
  protected readonly goalTab = signal<'employee' | 'mine' | 'tracker'>('employee');
  protected readonly goalStatus = signal('');
  protected readonly goalSearch = signal('');
  protected readonly goalPage = signal(1);
  protected readonly goalTotal = signal(0);
  protected readonly goalSummary = signal<Row>({});
  protected readonly trackerStage = signal('');
  protected readonly trackerPendingWith = signal('');
  protected readonly trackerStatus = signal('');
  protected readonly trackerApprovers = signal<string[]>([]);
  protected readonly kpiRows = signal<Row[]>([]);
  protected readonly kraRows = signal<Row[]>([]);
  protected readonly kpaRows = signal<Row[]>([]);
  protected readonly kpiHierarchy = signal<Row[]>([]);
  protected readonly scorecards = signal<Row[]>([]);
  protected readonly scorecardTab = signal('master');
  protected readonly perspectiveOpen = signal(false);
  protected readonly perspectiveView = signal(false);
  protected readonly perspectiveError = signal('');
  protected perspectiveForm: Row = this.blankPerspective();
  protected readonly employeeTab = signal<'appraisal' | 'scorecard'>('appraisal');
  protected readonly scorecardDraft = signal<Row>({});
  protected readonly goalOpen = signal(false);
  protected readonly goalView = signal(false);
  protected readonly goalTried = signal(false);
  protected readonly goalBusy = signal(false);
  protected readonly goalTemplate = signal<Row | null>(null);
  protected readonly goalTemplateReady = signal(false);
  protected templateTargets: Record<number, string> = {};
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
  protected readonly canSeeApprovalTracker = this.auth.hasAnyPermission([
    'hr.performance.manage',
    'hr.performance.configure',
    'hr.performance.approve',
    'hr.performance.view',
  ]);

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
    const cycle = this.cycles().find((item) => item['id'] === this.cycleId());
    const completed = cycle?.['displayStatus'] === 'Completed' || cycle?.['financialYear'] === '2025-26';
    if (completed) {
      return [
        { label: 'Total Eligible Employees', key: 'totalEligible', icon: 'groups' },
        { label: 'Completed Appraisals', key: 'completedAppraisals', icon: 'task_alt' },
        { label: 'Pending Appraisals', key: 'pendingAppraisals', icon: 'pending_actions' },
        { label: 'Approved Appraisals', key: 'approvedAppraisals', icon: 'verified' },
        { label: 'Average Performance Score', key: 'averageScore', icon: 'star' },
      ];
    }
    return [
      { label: 'Total Eligible Employees', key: 'totalEligible', icon: 'groups' },
      { label: 'Completed Appraisals', key: 'completedAppraisals', icon: 'task_alt' },
      { label: 'Pending Appraisals', key: 'pendingAppraisals', icon: 'pending_actions' },
      { label: 'Employees Yet to Start', key: 'yetToStart', icon: 'hourglass_empty' },
      { label: 'Self-Assessment Pending', key: 'selfPending', icon: 'edit_note' },
      { label: 'Manager Review Pending', key: 'managerPending', icon: 'rate_review' },
      { label: 'HOD Review Pending', key: 'hodPending', icon: 'apartment' },
      { label: 'Final Approval Pending', key: 'approvalPending', icon: 'verified' },
    ];
  }

  protected kpi(key: string): number {
    const kpis = (this.dashboard()['kpis'] as Row) || {};
    return Number(kpis[key] || 0);
  }

  protected chartRows(key: string): Row[] {
    const kpis = (this.dashboard()['kpis'] as Row) || {};
    return (kpis[key] as Row[]) || [];
  }

  protected barWidth(value: unknown, max: number): number {
    const number = Number(value || 0);
    return max ? Math.max(4, Math.min(100, (number / max) * 100)) : 0;
  }

  protected percent(value: unknown): string {
    return `${Math.round(Number(value) || 0)}%`;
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
    const filters = { cycleId: this.cycleId(), departmentId: this.departmentId(), designationId: this.designationId() };
    this.api.get('/dashboard', filters).subscribe({
      next: (data) => {
        this.dashboard.set(data);
        this.loadSection();
        if (this.section() !== 'goals') this.loading.set(false);
      },
      error: () => {
        this.loading.set(false);
        this.error.set('Performance data could not be loaded. Apply the performance database script if this is the first run.');
      },
    });
  }

  protected loadSection(): void {
    const section = this.section();
    const filters = {
      cycleId: this.cycleId(),
      departmentId: this.departmentId(),
      designationId: this.designationId(),
      stage: STAGES[section] || '',
      search: this.search(),
      page: 1,
      pageSize: 100,
    };
    if (['employees', 'self', 'manager', 'hod', 'calibration', 'approval', 'letters', 'development'].includes(section)) {
      this.api.get('/employees', filters).subscribe((data) => this.rows.set((data['items'] as Row[]) || []));
    }
    if (section === 'reports') this.api.get('/reports', filters).subscribe((data) => this.report.set(data));
    if (section === 'goals') {
      if (this.goalTab() === 'tracker' && this.canSeeApprovalTracker) this.loadApprovalTracker();
      else this.loadGoalBoard();
    }
    if (section === 'kpis') {
      this.api.get('/kpis', filters).subscribe((data) => this.kpiRows.set((data['items'] as Row[]) || []));
      this.api.get('/kpis/hierarchy').subscribe({ next: (data) => this.kpiHierarchy.set((data['items'] as Row[]) || []), error: () => this.kpiHierarchy.set([]) });
    }
    if (section === 'scorecard' || section === 'goals') {
      this.loadScorecards();
      if (section === 'scorecard') this.api.get('/kpis', filters).subscribe((data) => this.kpiRows.set((data['items'] as Row[]) || []));
    }
    if (section === 'settings' || section === 'cycles' || section === 'goals' || section === 'scorecard' || section === 'manager') this.api.get('/settings').subscribe((data) => this.applySettings(data));
    if (section === 'settings' || section === 'goals') {
      this.api.get('/kras', { status: 'active' }).subscribe({ next: (data) => this.kraRows.set((data['items'] as Row[]) || []), error: () => this.kraRows.set([]) });
      this.api.get('/kpas', { status: 'active' }).subscribe({ next: (data) => this.kpaRows.set((data['items'] as Row[]) || []), error: () => this.kpaRows.set([]) });
    }
  }

  protected open(row: Row): void {
    this.api.get(`/employees/${row['id']}`).subscribe((data) => {
      this.detail.set(data);
      const selfReview = (data['selfReview'] as Row) || {};
      const manager = (data['managerReview'] as Row) || {};
      const hod = (data['hodReview'] as Row) || {};
      const calibration = this.latestRow(data['calibration']);
      const devList = (data['development'] as Row[]) || [];
      const dev = devList[0] || {};
      this.review = {
        ...dev,
        incrementPercent: ((data['employee'] as Row) || {})['incrementPercent'] || '',
        comments: '',
        adjustedRating: calibration['adjustedRating'] ?? '',
        reason: calibration['reason'] || '',
        potential: calibration['potential'] || 'Medium',
        originalRating: calibration['originalRating'] ?? '',
        skillGap: dev['skillGap'] || '',
        training: dev['training'] || '',
        category: dev['category'] || 'Technical',
        startOn: dev['startOn'] || '',
        dueOn: dev['dueOn'] || dev['endOn'] || '',
        hours: dev['hours'] ?? '',
        progress: dev['progress'] ?? 0,
        trainingStatus: dev['status'] || 'Open',
        feedbackScore: dev['feedbackScore'] ?? '',
      };
      this.selfDraft = {
        ...selfReview,
        overallComments: selfReview['overallComments'] || selfReview['goalsComment'] || '',
      };
      this.managerDraft = {
        ...manager,
        qualityScore: this.ratingValue(manager['qualityScore']),
        productivityScore: this.ratingValue(manager['productivityScore']),
        behaviourScore: this.ratingValue(manager['behaviourScore']),
        attendanceScore: this.ratingValue(manager['attendanceScore']),
        recommendation: manager['recommendation'] || '',
      };
      this.hodDraft = { ...hod, recommendedRating: this.ratingValue(hod['rating']) ?? '' };
      this.goalDraft = ((data['goals'] as Row[]) || []).map((goal) => ({
        ...goal,
        managerRating: this.ratingValue(goal['managerRating']),
        kpis: ((goal['kpis'] as Row[]) || []).map((kpi) => ({
          ...kpi,
          managerRating: this.ratingValue(kpi['managerRating']),
        })),
      }));
      if (!this.goalDraft.length) this.goalDraft = [{ name: '', weightage: 100, targetValue: 100 }];
      this.managerInvalid.set({});
      this.hodInvalid.set({});
      this.error.set('');
      this.employeeTab.set(this.section() === 'employees' ? 'scorecard' : 'appraisal');
      this.goalMasters.set((data['applicableMasters'] as Row) || { categories: [], kpis: [], competencies: [] });
    });
  }

  protected close(): void {
    if (this.drawerBusy()) return;
    this.detail.set(null);
    this.managerInvalid.set({});
    this.hodInvalid.set({});
    this.error.set('');
  }

  private runDrawerSave<T>(request: Observable<T>, done: (value: T) => void, failed: string): void {
    if (this.drawerBusy()) return;
    this.drawerBusy.set(true);
    this.message.set('');
    request.subscribe({
      next: (value) => {
        done(value);
        this.drawerBusy.set(false);
      },
      error: (err) => {
        this.error.set(err?.error?.detail || failed);
        this.drawerBusy.set(false);
      },
    });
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
    this.runDrawerSave(this.api.post(`/employees/${id}/goals`, { goals: this.goalDraft, submit: false }), () => {
      this.message.set(submit ? 'Goals saved as draft.' : 'Goals saved.');
      this.reload();
    }, 'Goals were not saved.');
  }

  protected publishMemberGoals(): void {
    const id = this.memberId();
    if (!id) return;
    this.publishGoals([id]);
  }

  protected confirm(accept: boolean): void {
    const id = this.memberId();
    if (!id) return;
    if (!accept && !String(this.review['comments'] || '').trim()) {
      this.error.set('Enter comments before requesting a revision.');
      return;
    }
    this.runDrawerSave(this.api.post(`/employees/${id}/confirm`, { accept, comments: this.review['comments'] || '' }), () => {
      this.message.set(accept ? 'Goals confirmed.' : 'Revision requested.');
      this.reload();
    }, 'Goals were not confirmed.');
  }

  protected saveSelf(submit: boolean): void {
    const id = this.memberId();
    if (!id) return;
    this.runDrawerSave(this.api.post(`/employees/${id}/self`, { ...this.selfDraft, goals: this.goalDraft, submit }), () => {
      this.message.set(submit ? 'Self assessment submitted.' : 'Draft saved.');
      this.reload();
    }, 'The self assessment was not saved.');
  }

  protected saveReview(kind: 'manager' | 'hod', submit: boolean): void {
    const id = this.memberId();
    if (!id) return;
    if (kind === 'manager') {
      const invalid = this.managerInvalidFields(submit);
      this.managerInvalid.set(invalid);
      const problem = this.managerValidation(submit);
      if (problem) {
        this.error.set(problem);
        this.message.set('');
        return;
      }
    }
    if (kind === 'hod') {
      const invalid = this.hodInvalidFields(submit);
      this.hodInvalid.set(invalid);
      if (Object.keys(invalid).length) {
        this.error.set('');
        this.message.set('');
        return;
      }
    }
    const body = kind === 'manager'
      ? { ...this.managerDraft, rating: this.managerScore(), goals: this.goalDraft, submit }
      : { ...this.hodDraft, rating: this.hodDraft['recommendedRating'] || this.hodDraft['rating'], submit };
    this.runDrawerSave(this.api.post(`/employees/${id}/${kind}`, body), () => {
      this.message.set(submit ? 'Review submitted.' : 'Draft saved.');
      this.error.set('');
      this.reload();
      this.open({ id });
    }, 'The review was not saved.');
  }

  protected calibrate(): void {
    const id = this.memberId();
    const score = (this.detail()?.['score'] as Row) || {};
    if (!id) return;
    this.runDrawerSave(this.api.post(`/employees/${id}/calibrate`, {
      originalRating: score['score'],
      adjustedRating: this.review['adjustedRating'] || score['score'],
      reason: this.review['reason'] || '',
      potential: this.review['potential'] || 'Medium',
      submit: true,
    }), () => {
      this.message.set('Calibration saved.');
      this.reload();
      this.open({ id });
    }, 'Calibration was not saved.');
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
    this.runDrawerSave(this.api.post(`/employees/${id}/approve`, { decision, comments: this.review['comments'] || '', incrementPercent: this.review['incrementPercent'] || null }), () => {
      this.message.set(`Appraisal ${decision.toLowerCase()}.`);
      this.reload();
      this.open({ id });
    }, 'The decision was not saved.');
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
    this.runDrawerSave(this.api.post(`/employees/${id}/letter`), () => {
      this.message.set('Appraisal letter published.');
      this.reload();
      this.open({ id });
    }, 'The letter was not published.');
  }

  protected downloadLetter(): void {
    const id = this.memberId();
    if (!id) return;
    this.runDrawerSave(this.api.pdf(id), (blob) => {
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `appraisal-${id}.pdf`;
      link.click();
      URL.revokeObjectURL(url);
    }, 'The letter was not downloaded.');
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
    this.runDrawerSave(this.api.post(`/employees/${id}/development`, { ...this.review, completeCycle }), () => {
      this.message.set(completeCycle ? 'Appraisal cycle closed for this employee.' : 'Development plan saved.');
      this.reload();
      this.open({ id });
    }, 'The development plan was not saved.');
  }

  protected sendBack(): void {
    const id = this.memberId();
    if (!id) return;
    this.runDrawerSave(this.api.post(`/employees/${id}/send-back`, { comments: this.review['comments'] || '' }), () => {
      this.message.set('Sent back to the previous stage.');
      this.reload();
      this.open({ id });
    }, 'The appraisal was not sent back.');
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
    return this.settings().filter((item) => {
      if (item['kind'] !== this.settingsTab()) return false;
      if (this.settingsTab() !== 'kpi') return true;
      if (!item['kpaId'] && !item['kraId']) return true;
      return item['kraIsActive'] !== false && (!item['kpaId'] || item['kpaIsActive'] !== false);
    });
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
    return names.length ? names : ['Annual', 'Half-Yearly', 'Quarterly'];
  }

  protected perspectives(): Row[] {
    const configured = this.scorecardPerspectives().filter((item) => String(item['status'] || 'Active') === 'Active');
    if (configured.length) return configured;
    return this.settings().filter((item) => item['kind'] === 'perspective' && item['isActive'] !== false);
  }

  protected goalCategories(): Row[] {
    return this.settings().filter((item) => item['kind'] === 'category' && item['isActive'] !== false);
  }

  protected applicableGoalCategories(): Row[] {
    const loaded = (this.goalMasters()['categories'] as Row[]) || [];
    if (loaded.length || this.goalForm['memberId']) return loaded;
    const departmentId = Number(this.goalForm['departmentId'] || 0);
    return this.goalCategories().filter((item) => Number(item['departmentId'] || 0) === departmentId);
  }

  protected applicableKras(): Row[] {
    const loaded = (this.goalMasters()['kras'] as Row[]) || [];
    const departmentId = Number(this.goalForm['departmentId'] || 0);
    const designationId = Number(this.goalForm['designationId'] || 0);
    const source = loaded.length ? loaded : this.kraRows();
    return source.filter((item) => {
      if (item['isActive'] === false) return false;
      if (departmentId && item['departmentId'] && Number(item['departmentId']) !== departmentId) return false;
      const mapped = (item['designationIds'] as number[]) || [];
      return !designationId || !mapped.length || mapped.includes(designationId);
    });
  }

  protected applicableKpis(): Row[] {
    const kpaId = Number(this.goalForm['kpaId'] || 0);
    const rows = (this.goalMasters()['kpis'] as Row[]) || [];
    if (!kpaId) return [];
    const kpa = this.applicableGoalKpas().find((item) => Number(item['id']) === kpaId);
    if (!kpa) return [];
    return rows.filter((item) => Number(item['kpaId'] || 0) === kpaId && item['isActive'] !== false && item['kpaIsActive'] !== false && item['kraIsActive'] !== false);
  }

  protected applicableGoalKpas(): Row[] {
    const kraName = String(this.goalForm['category'] || '');
    const kra = this.applicableKras().find((item) => String(item['name']) === kraName);
    const kraId = Number(kra?.['id'] || 0);
    const loaded = (this.goalMasters()['kpas'] as Row[]) || [];
    const source = loaded.length ? loaded : this.kpaRows();
    const departmentId = Number(this.goalForm['departmentId'] || 0);
    const designationId = Number(this.goalForm['designationId'] || 0);
    return source.filter((item) => {
      if (item['isActive'] === false || item['kraIsActive'] === false) return false;
      if (kraId && Number(item['kraId'] || 0) !== kraId) return false;
      if (!kraId && kraName && String(item['kraName'] || '') !== kraName) return false;
      if (departmentId && item['departmentId'] && Number(item['departmentId']) !== departmentId) return false;
      const mapped = (item['designationIds'] as number[]) || [];
      return !designationId || !mapped.length || mapped.includes(designationId);
    });
  }

  protected selectedKpaName(): string {
    const kpaId = Number(this.goalForm['kpaId'] || 0);
    return String(this.applicableGoalKpas().find((item) => Number(item['id']) === kpaId)?.['name'] || this.goalForm['kpaName'] || '');
  }

  protected selectedKraWeight(): number {
    const kraName = String(this.goalForm['category'] || '');
    const kra = this.applicableKras().find((item) => String(item['name']) === kraName);
    return Number(kra?.['weight'] || this.goalForm['kraWeight'] || 0);
  }

  protected onGoalKra(name: unknown): void {
    this.goalForm['category'] = name;
    const current = Number(this.goalForm['kpaId'] || 0);
    if (current && !this.applicableGoalKpas().some((item) => Number(item['id']) === current)) {
      this.goalForm['kpaId'] = '';
      this.goalForm['kpaName'] = '';
      this.goalForm['perspective'] = '';
      this.goalKpis = [this.blankKpi()];
      this.syncGoalWeightage();
    }
  }

  protected onGoalKpa(kpaId: unknown): void {
    this.goalForm['kpaId'] = kpaId;
    const kpa = this.applicableGoalKpas().find((item) => Number(item['id']) === Number(kpaId));
    this.goalForm['kpaName'] = kpa?.['name'] || '';
    this.applyMappedPerspective();
    this.applyKpaTemplate();
  }

  protected applyMappedPerspective(): void {
    if (this.goalView()) return;
    const kpaId = Number(this.goalForm['kpaId'] || 0);
    if (!kpaId) return;
    const kpa = this.applicableGoalKpas().find((item) => Number(item['id']) === kpaId);
    const kra = this.applicableKras().find((item) => Number(item['id']) === Number(kpa?.['kraId'] || 0));
    this.goalForm['perspective'] = String(kpa?.['perspectiveName'] || kra?.['perspectiveName'] || '');
  }

  protected applyKpaTemplate(): void {
    const mappedIds = new Set(this.applicableKpis().map((item) => Number(item['id'])));
    const kept = this.goalKpis
      .filter((item) => mappedIds.has(Number(item['libraryKpiId'] || this.libraryMatch(item)?.['id'] || 0)))
      .map((item) => this.hydrateGoalKpi(item));
    this.goalKpis = kept.length ? kept : [this.blankKpi()];
    this.syncGoalWeightage();
  }

  protected syncGoalWeightage(): void {
    const total = this.kpiTotal();
    this.goalForm['weightage'] = total ? total : '';
  }

  protected applicableCompetencies(): Row[] {
    return (this.goalMasters()['competencies'] as Row[]) || ((this.detail()?.['applicableMasters'] as Row)?.['competencies'] as Row[]) || [];
  }

  protected applySettings(data: Record<string, unknown>): void {
    this.settings.set((data['items'] as Row[]) || []);
    this.weightProfiles.set((data['weightProfiles'] as Row[]) || []);
    this.departmentApprovers.set((data['departmentApprovers'] as Row[]) || []);
    this.settingEmployees.set((data['employees'] as Row[]) || []);
  }

  protected kpiCategories(): Row[] {
    const departmentId = Number(this.draft['departmentId'] || 0);
    return this.goalCategories().filter((item) => !departmentId || Number(item['departmentId'] || 0) === departmentId);
  }

  protected kpiKras(): Row[] {
    const departmentId = Number(this.draft['departmentId'] || 0);
    return this.kraRows().filter((item) => item['isActive'] !== false && (!departmentId || !item['departmentId'] || Number(item['departmentId']) === departmentId));
  }

  protected onKpiKpa(kpaId: unknown): void {
    this.draft['kpaId'] = kpaId;
    const kpa = this.kpaRows().find((item) => Number(item['id']) === Number(kpaId));
    if (kpa?.['kraId']) this.draft['kraId'] = kpa['kraId'];
  }

  protected kpiKpas(): Row[] {
    const kraId = Number(this.draft['kraId'] || 0);
    const departmentId = Number(this.draft['departmentId'] || 0);
    return this.kpaRows().filter((item) => item['isActive'] !== false
      && item['kraIsActive'] !== false
      && (!kraId || Number(item['kraId'] || 0) === kraId)
      && (!departmentId || !item['departmentId'] || Number(item['departmentId']) === departmentId));
  }

  protected departmentDesignations(): Row[] {
    const departmentId = Number(this.draft['departmentId'] || this.weightProfileForm['departmentId'] || 0);
    return this.designations().filter((item) => {
      const mapped = Number(item['departmentId'] || 0);
      return !mapped || !departmentId || mapped === departmentId;
    });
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
      ? { ...row, departmentId: row['departmentId'] || '', designationIds: (row['designationIds'] as number[]) || [] }
      : { kind: this.settingsTab(), isActive: true, frequency: this.settingsTab() === 'type' ? 'Yearly' : this.settingsTab() === 'kpi' ? 'Monthly' : '', departmentId: '', designationIds: [], competencyType: '', defaultTarget: '', measureType: 'Percentage', measureUnit: '', direction: 'Higher is Better', dataSource: 'Manual', formula: '', kraId: '', kpaId: '', trackingMechanism: '', weight: '' };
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
        this.applySettings(data);
        this.message.set(row['isActive'] === false ? 'Setting activated.' : 'Setting deactivated.');
        this.error.set('');
      },
      error: (err) => this.error.set(err?.error?.detail || 'The status was not changed.'),
    });
  }

  protected saveMaster(): void {
    const tab = this.settingsTab();
    if (['category', 'kpi', 'competency'].includes(tab) && !this.draft['departmentId']) {
      this.error.set('Choose a department from Department Master.');
      return;
    }
    if (tab === 'competency' && !this.draft['competencyType']) {
      this.error.set('Choose Technical, Behavioural or Leadership.');
      return;
    }
    if (tab === 'kpi' && this.kraRows().length && !this.draft['kraId'] && !this.draft['id']) {
      this.error.set('Choose a KRA for this KPI.');
      return;
    }
    if (tab === 'kpi' && this.kpaRows().length && !this.draft['kpaId'] && !this.draft['id']) {
      this.error.set('Choose a KPA for this KPI.');
      return;
    }
    if (tab === 'kpi' && this.draft['kraId'] && !this.draft['weight']) {
      this.error.set('KPI weightage is required.');
      return;
    }
    if (tab === 'band') {
      const name = String(this.draft['name'] || '').trim();
      const score = Number(this.draft['sortOrder']);
      const low = Number(this.draft['minScore']);
      const high = Number(this.draft['maxScore']);
      if (!name || !Number.isFinite(score) || !Number.isFinite(low) || !Number.isFinite(high)) {
        this.error.set('Enter the rating name, score, and from/to range.');
        return;
      }
      if (low > high) {
        this.error.set('The From value cannot be higher than the To value.');
        return;
      }
    }
    const item = {
      ...this.draft,
      kind: tab,
      isActive: this.draft['isActive'] !== false,
      departmentId: ['category', 'kpi', 'competency', 'eligibility'].includes(tab) ? this.draft['departmentId'] || null : null,
      designationIds: ['kpi', 'competency'].includes(tab) ? this.draft['designationIds'] || [] : [],
      kraId: tab === 'kpi' ? this.draft['kraId'] || null : null,
      kpaId: tab === 'kpi' ? this.draft['kpaId'] || null : null,
    };
    this.api.post('/settings', { items: [item] }).subscribe({
      next: (data) => {
        this.applySettings(data);
        this.message.set(String(data['warning'] || 'Settings saved.'));
        this.error.set('');
        this.closeSetting();
        if (tab === 'kpi') this.api.get('/kras', { status: 'active' }).subscribe({ next: (rows) => this.kraRows.set((rows['items'] as Row[]) || []) });
      },
      error: (err) => this.error.set(err?.error?.detail || 'Settings were not saved.'),
    });
  }

  protected saveWeightProfile(): void {
    const items = ((this.weightProfileForm['items'] as Row[]) || this.settingRows()).map((row) => ({
      code: row['code'],
      name: row['name'],
      weight: Number(row['weight'] || 0),
      sortOrder: row['sortOrder'],
    }));
    const total = items.reduce((sum, row) => sum + Number(row.weight || 0), 0);
    if (Math.abs(total - 100) > 0.01) {
      this.error.set('Weightage must total 100%.');
      return;
    }
    if (!this.weightProfileForm['departmentId']) {
      this.api.post('/settings', { items: this.settingRows().map((row) => ({ ...row, kind: 'weight' })) }).subscribe({
        next: (data) => { this.applySettings(data); this.message.set('Organisation weightage saved.'); this.error.set(''); },
        error: (err) => this.error.set(err?.error?.detail || 'Weightage was not saved.'),
      });
      return;
    }
    this.api.post('/settings', { weightProfile: { ...this.weightProfileForm, items } }).subscribe({
      next: (data) => { this.applySettings(data); this.message.set('Department weightage saved.'); this.error.set(''); },
      error: (err) => this.error.set(err?.error?.detail || 'Weightage was not saved.'),
    });
  }

  protected saveDepartmentApprover(): void {
    this.api.post('/settings', { departmentApprover: this.approverForm }).subscribe({
      next: (data) => { this.applySettings(data); this.message.set('Department approver saved.'); this.error.set(''); },
      error: (err) => this.error.set(err?.error?.detail || 'The department approver was not saved.'),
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
          this.applySettings(data);
          this.message.set('Settings record removed.');
        },
        error: (err) => this.error.set(err?.error?.detail || 'The record was not removed.'),
      });
    });
  }

  protected exportReport(format: 'csv' | 'xlsx' | 'pdf' = 'csv'): void {
    this.api.export(format, {
      cycleId: this.cycleId(),
      departmentId: this.departmentId(),
      designationId: this.designationId(),
      search: this.search(),
    }).subscribe((blob) => {
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `performance-report.${format === 'xlsx' ? 'xlsx' : format}`;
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

  protected workflow(): Row {
    return (this.detail()?.['workflow'] as Row) || {};
  }

  protected managerRated(): boolean {
    return this.workflow()['managerRatingStatus'] === 'Submitted' && this.workflow()['managerScore'] != null && this.workflow()['managerScore'] !== '';
  }

  protected access(): Row {
    return (this.detail()?.['access'] as Row) || {};
  }

  protected selfReview(): Row {
    return (this.detail()?.['selfReview'] as Row) || {};
  }

  protected managerReview(): Row {
    return (this.detail()?.['managerReview'] as Row) || {};
  }

  protected ratingChoices(): Row[] {
    const fromDetail = (this.detail()?.['ratingChoices'] as Row[]) || [];
    if (fromDetail.length) return fromDetail;
    return this.settings()
      .filter((row) => String(row['kind'] || '') === 'band' && row['isActive'] !== false)
      .flatMap((band) => {
        const low = Math.ceil(Number(band['minScore']));
        const high = Math.floor(Number(band['maxScore']));
        const choices: Row[] = [];
        for (let value = low; value <= high; value += 1) {
          choices.push({ value, name: band['name'], label: `${value} · ${band['name']}` });
        }
        return choices;
      })
      .sort((left, right) => Number(right['value']) - Number(left['value']));
  }

  protected ratingValue(value: unknown): number | null {
    if (value == null || value === '') return null;
    const number = Number(value);
    return Number.isFinite(number) ? number : null;
  }

  private latestRow(value: unknown): Row {
    if (Array.isArray(value)) {
      return (value[0] as Row) || {};
    }
    return (value as Row) || {};
  }

  protected managerScore(): number | null {
    if (!this.goalDraft.length) return null;
    let weighted = 0;
    let weightTotal = 0;
    for (const goal of this.goalDraft) {
      const goalWeight = Number(goal['weightage'] || 0);
      if (goalWeight <= 0) return null;
      const kpis = this.goalKpisOf(goal);
      let goalScore = 0;
      if (kpis.length) {
        let kpiTotal = 0;
        let kpiWeight = 0;
        for (const kpi of kpis) {
          const rating = this.ratingValue(kpi['managerRating']);
          const weight = Number(kpi['weightage'] || 0);
          if (rating == null || weight <= 0) return null;
          kpiTotal += rating * weight;
          kpiWeight += weight;
        }
        if (kpiWeight <= 0) return null;
        goalScore = kpiTotal / kpiWeight;
      } else {
        const rating = this.ratingValue(goal['managerRating']);
        if (rating == null) return null;
        goalScore = rating;
      }
      weighted += goalScore * goalWeight;
      weightTotal += goalWeight;
    }
    return weightTotal > 0 ? Math.round((weighted / weightTotal) * 100) / 100 : null;
  }

  protected managerScoreText(): string {
    const score = this.managerScore();
    return score == null ? 'Unrated' : String(score);
  }

  protected managerRatingText(): string {
    const score = this.managerScore();
    if (score == null) return 'Unrated';
    const band = ((this.detail()?.['ratingScale'] as Row[]) || this.settings().filter((row) => String(row['kind'] || '') === 'band'))
      .filter((row) => row['isActive'] !== false)
      .find((row) => Number(row['minScore']) <= score && score <= Number(row['maxScore']));
    return band ? `${score} · ${band['name']}` : String(score);
  }

  protected managerFieldInvalid(key: string): boolean {
    return !!this.managerInvalid()[key];
  }

  protected clearManagerInvalid(key: string): void {
    if (!this.managerInvalid()[key]) return;
    const next = { ...this.managerInvalid() };
    delete next[key];
    this.managerInvalid.set(next);
    if (!Object.keys(next).length) this.error.set('');
  }

  protected hodFieldInvalid(key: string): boolean {
    return !!this.hodInvalid()[key];
  }

  protected clearHodInvalid(key: string): void {
    if (!this.hodInvalid()[key]) return;
    const next = { ...this.hodInvalid() };
    delete next[key];
    this.hodInvalid.set(next);
  }

  private hodInvalidFields(submit: boolean): Record<string, boolean> {
    const invalid: Record<string, boolean> = {};
    if (!submit) return invalid;
    const rating = this.ratingValue(this.hodDraft['recommendedRating'] || this.hodDraft['rating']);
    const choices = new Set(this.ratingChoices().map((row) => Number(row['value'])));
    if (rating == null || (choices.size > 0 && !choices.has(rating))) invalid['recommendedRating'] = true;
    return invalid;
  }

  private managerInvalidFields(submit: boolean): Record<string, boolean> {
    const invalid: Record<string, boolean> = {};
    if (!submit) return invalid;
    for (const goal of this.goalDraft) {
      const kpis = this.goalKpisOf(goal);
      if (kpis.length) {
        for (const kpi of kpis) {
          if (this.ratingValue(kpi['managerRating']) == null) invalid['kpiRating' + kpi['id']] = true;
        }
      } else if (this.ratingValue(goal['managerRating']) == null) {
        invalid['goalRating' + goal['id']] = true;
      }
    }
    if (!String(this.managerDraft['achievements'] || '').trim()) invalid['achievements'] = true;
    if (!String(this.managerDraft['competencies'] || '').trim()) invalid['competencies'] = true;
    if (!String(this.managerDraft['strengths'] || '').trim()) invalid['strengths'] = true;
    if (!String(this.managerDraft['improvements'] || '').trim()) invalid['improvements'] = true;
    if (!String(this.managerDraft['comments'] || '').trim()) invalid['comments'] = true;
    if (!this.recommendationOptions.includes(String(this.managerDraft['recommendation'] || '').trim())) invalid['recommendation'] = true;
    if (this.managerScore() == null) invalid['rating'] = true;
    return invalid;
  }

  private managerValidation(submit: boolean): string {
    const choices = new Set(this.ratingChoices().map((row) => Number(row['value'])));
    if (!choices.size) return 'Configure the rating scale in Performance Settings before saving a manager review.';
    for (const goal of this.goalDraft) {
      const kpis = this.goalKpisOf(goal);
      if (kpis.length) {
        for (const kpi of kpis) {
          const rating = this.ratingValue(kpi['managerRating']);
          if (rating != null && !choices.has(rating)) return `Manager KPI rating for ${kpi['name'] || 'KPI'} must use the configured rating scale.`;
          if (submit && rating == null) return `Enter the manager KPI rating for ${kpi['name'] || 'each KPI'}.`;
        }
      } else {
        const rating = this.ratingValue(goal['managerRating']);
        if (rating != null && !choices.has(rating)) return `Manager rating for ${goal['name'] || 'goal'} must use the configured rating scale.`;
        if (submit && rating == null) return `Enter the manager rating for ${goal['name'] || 'each goal'}.`;
      }
    }
    for (const [key, label] of [['qualityScore', 'Quality rating'], ['productivityScore', 'Productivity rating'], ['behaviourScore', 'Behaviour rating'], ['attendanceScore', 'Attendance and discipline rating']] as const) {
      const rating = this.ratingValue(this.managerDraft[key]);
      if (rating != null && !choices.has(rating)) return `${label} must use the configured rating scale.`;
    }
    const recommendation = String(this.managerDraft['recommendation'] || '').trim();
    if (recommendation && !this.recommendationOptions.includes(recommendation)) {
      return 'Choose Recommend, Recommend with Improvement, or Not Recommend.';
    }
    if (!submit) return '';
    if (!String(this.managerDraft['achievements'] || '').trim()) return 'Enter achievements before submitting.';
    if (!String(this.managerDraft['competencies'] || '').trim()) return 'Enter competencies before submitting.';
    if (!String(this.managerDraft['strengths'] || '').trim()) return 'Enter strengths before submitting.';
    if (!String(this.managerDraft['improvements'] || '').trim()) return 'Enter improvements before submitting.';
    if (!String(this.managerDraft['comments'] || '').trim()) return 'Enter manager comments before submitting.';
    if (!this.recommendationOptions.includes(recommendation)) return 'Choose a manager recommendation before submitting.';
    if (this.managerScore() == null) return 'Rate every KPI so the overall manager score can be calculated from the configured weightages.';
    return '';
  }

  protected hodReview(): Row {
    return (this.detail()?.['hodReview'] as Row) || {};
  }

  protected stage(): string {
    return String(this.member()['stage'] || '');
  }

  protected evidenceName(kpi: Row): string {
    const value = String(kpi['evidence'] || '');
    if (value.startsWith('file:') && value.includes('|')) return value.split('|').slice(1).join('|');
    return value;
  }

  protected downloadEvidence(kpi: Row): void {
    const id = this.memberId();
    if (!id || !kpi['id']) return;
    this.api.file(`/employees/${id}/kpis/${kpi['id']}/evidence`).subscribe({
      next: (blob) => {
        const url = URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = this.evidenceName(kpi) || 'evidence';
        link.click();
        URL.revokeObjectURL(url);
      },
      error: (err) => this.error.set(err?.error?.detail || 'The evidence file could not be downloaded.'),
    });
  }

  protected reportRows(key: string): Row[] {
    return (this.report()[key] as Row[]) || [];
  }

  protected text(value: unknown): string {
    return value == null || value === '' ? '—' : String(value);
  }

  protected num(value: unknown): string {
    if (value == null || value === '') return '—';
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed.toFixed(2) : String(value);
  }

  protected title(): string {
    const titles: Record<string, string> = {
      dashboard: 'Performance Dashboard',
      cycles: 'Appraisal Cycles',
      goals: 'Goals Management',
      kpis: 'KPI Management',
      scorecard: 'Balanced Scorecard',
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
      dashboard: 'Dashboard figures are calculated from stored appraisal records.',
      cycles: '',
      goals: 'Assign goals and map each goal to a scorecard perspective.',
      kpis: 'Existing KPIs stay on their goals. Targets and actuals feed the scorecard.',
      scorecard: 'Configure perspective weights, objectives and KPIs for the selected cycle.',
      employees: 'Appraisal records and balanced scorecard results for enrolled employees.',
      self: 'Review your goals and submit the self assessment.',
      manager: 'Review the employees who report to you.',
      hod: 'Review the employees in the department you head.',
      calibration: 'Adjust a rating only with a reason. The original rating is kept.',
      approval: 'Approve, hold or reject. Increment is a recommendation and does not change payroll.',
      letters: 'Publish the appraisal letter after final approval.',
      development: 'Record the development plan, then close the employee appraisal.',
      reports: 'Reports are calculated from stored appraisals. Filter by cycle, department, designation or employee.',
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
      GOAL: ['goals-save', 'goals-publish'],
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

  protected selectedFinancialYear(): string {
    return this.cycleYear() || this.yearLabel(new Date());
  }

  protected setCycleYear(year: string): void {
    this.cycleYear.set(year || this.yearLabel(new Date()));
    this.cyclePage.set(1);
    this.reload();
  }

  protected yearLabelDisplay(year: unknown): string {
    const text = String(year || this.selectedFinancialYear());
    const match = /^(\d{4})-(\d{2})$/.exec(text);
    return match ? `${match[1]} – ${match[2]}` : text;
  }

  protected quarters(): Row[] {
    return this.quartersForYear(this.selectedFinancialYear()).map((quarter) => ({
      ...quarter,
      status: this.quarterStatus(quarter),
    }));
  }

  protected quartersForYear(year: unknown): Row[] {
    const label = String(year || this.yearLabel(new Date()));
    const rows = ((this.dashboard()['quarters'] as Row[]) || []).filter((item) => String(item['financialYear'] || '') === label);
    return rows.length ? rows : this.defaultQuarters(label);
  }

  protected annualCycle(): Row | null {
    const year = this.selectedFinancialYear();
    const rows = this.cycles().filter((cycle) => String(cycle['financialYear'] || '') === year);
    return rows.find((cycle) => String(cycle['cycleType'] || '').toLowerCase().includes('annual') && (cycle['displayStatus'] === 'In Progress' || cycle['status'] === 'Published'))
      || rows.find((cycle) => String(cycle['cycleType'] || '').toLowerCase().includes('annual'))
      || null;
  }

  protected annualPeriodLabel(): string {
    const cycle = this.annualCycle();
    const period = this.periodForYear(this.selectedFinancialYear());
    const start = String(cycle?.['periodStart'] || period.start);
    const end = String(cycle?.['periodEnd'] || period.end);
    return `${this.mediumDate(start)} – ${this.mediumDate(end)}`;
  }

  protected annualCycleStatus(): string {
    const cycle = this.annualCycle();
    if (cycle) {
      const status = String(cycle['displayStatus'] || cycle['status'] || '');
      if (status === 'Completed' || status === 'Closed') return 'Completed';
      if (status === 'In Progress' || status === 'Published') return 'Active';
      if (status === 'Draft') return this.periodStatus(this.periodForYear(this.selectedFinancialYear()).start, this.periodForYear(this.selectedFinancialYear()).end);
    }
    const period = this.periodForYear(this.selectedFinancialYear());
    return this.periodStatus(period.start, period.end);
  }

  protected quarterStatus(quarter: Row): string {
    return this.periodStatus(quarter['periodStart'], quarter['periodEnd']);
  }

  protected cycleQuarters(): Row[] {
    return this.quartersForYear(this.cycleForm['financialYear']);
  }

  protected designations(): Row[] {
    return (this.dashboard()['designations'] as Row[]) || [];
  }

  protected publishedCycles(): Row[] {
    return this.cycles().filter((cycle) => cycle['status'] === 'Published' || cycle['displayStatus'] === 'Published' || cycle['displayStatus'] === 'In Progress');
  }

  protected loadScorecards(): void {
    this.api.get('/scorecards', { cycleId: this.cycleId() }).subscribe({
      next: (data) => {
        const items = (data['items'] as Row[]) || [];
        this.scorecards.set(items);
        const cycleId = Number(this.cycleId() || 0);
        const current = items.find((item) => Number(item['cycleId']) === cycleId) || items[0] || {};
        this.scorecardDraft.set({
          ...current,
          perspectives: ((current['perspectives'] as Row[]) || []).map((item) => ({ ...item })),
        });
      },
      error: (err) => this.error.set(err?.error?.detail || 'Scorecards could not be loaded.'),
    });
  }

  protected saveScorecard(): void {
    const draft = this.scorecardDraft();
    const cycleId = Number(draft['cycleId'] || this.cycleId() || 0);
    if (!cycleId) {
      this.error.set('Choose an appraisal cycle.');
      return;
    }
    this.api.post('/scorecards', {
      cycleId,
      name: draft['name'],
      status: draft['status'] || 'Active',
      perspectives: draft['perspectives'] || [],
    }).subscribe({
      next: () => { this.message.set('Scorecard saved.'); this.loadScorecards(); },
      error: (err) => this.error.set(err?.error?.detail || 'The scorecard was not saved.'),
    });
  }

  protected scorecard(): Row {
    return (this.detail()?.['scorecard'] as Row) || {};
  }

  protected scorecardPerspectives(): Row[] {
    return (this.scorecardDraft()['perspectives'] as Row[]) || [];
  }

  protected perspectiveWeightTotal(): number {
    return this.scorecardPerspectives()
      .filter((item) => String(item['status'] || 'Active') === 'Active')
      .reduce((sum, item) => sum + Number(item['weight'] || 0), 0);
  }

  protected scorecardTabs(): Row[] {
    return this.scorecardPerspectives().filter((item) => String(item['status'] || 'Active') === 'Active');
  }

  protected tabPerspectives(): Row[] {
    const tab = this.scorecardTab();
    if (tab === 'master') return this.scorecardPerspectives();
    return this.scorecardPerspectives().filter((item) => String(item['perspectiveCode'] || item['code'] || item['id']) === tab);
  }

  protected tabKpis(): Row[] {
    const current = this.tabPerspectives()[0];
    const name = current ? String(current['name'] || '') : '';
    return this.kpiRows().filter((item) => !name || item['perspective'] === name);
  }

  protected openPerspective(row?: Row, view = false): void {
    this.perspectiveView.set(view);
    this.perspectiveError.set('');
    this.perspectiveForm = row ? { ...row, departmentId: row['departmentId'] || '' } : this.blankPerspective();
    this.perspectiveOpen.set(true);
  }

  protected projectedActiveWeight(status: string, weight: number, current?: Row): number {
    const others = this.scorecardPerspectives()
      .filter((item) => String(item['status'] || 'Active') === 'Active' && Number(item['id'] || 0) !== Number(current?.['id'] || 0))
      .reduce((sum, item) => sum + Number(item['weight'] || 0), 0);
    return status === 'Active' ? others + weight : others;
  }

  protected savePerspective(): void {
    const cycleId = Number(this.scorecardDraft()['cycleId'] || this.cycleId() || 0);
    if (!cycleId) {
      this.perspectiveError.set('Choose an appraisal cycle.');
      return;
    }
    const id = Number(this.perspectiveForm['id'] || 0);
    const status = String(this.perspectiveForm['status'] || 'Draft');
    const weight = Number(this.perspectiveForm['weight'] || 0);
    const projected = this.projectedActiveWeight(status, weight, id ? this.perspectiveForm : undefined);
    let saveStatus = status;
    if (status === 'Active' && Math.abs(projected - 100) > 0.01) {
      if (!id) {
        saveStatus = 'Draft';
      } else {
        this.perspectiveError.set(
          `Active perspective weights must total 100%. Current active total would be ${projected}%. Save this perspective as Draft, adjust the active weights on Scorecard Master, then activate it.`,
        );
        return;
      }
    }
    const body = {
      cycleId,
      name: this.perspectiveForm['name'],
      description: this.perspectiveForm['description'],
      weight,
      departmentId: this.perspectiveForm['departmentId'] || null,
      status: saveStatus,
    };
    const request = id ? this.api.post(`/scorecards/perspectives/${id}`, body) : this.api.post('/scorecards/perspectives', body);
    request.subscribe({
      next: () => {
        this.perspectiveOpen.set(false);
        this.perspectiveError.set('');
        this.message.set(
          !id && saveStatus === 'Draft' && status === 'Active'
            ? 'Perspective saved as Draft. Active weights must total 100%. Adjust the weights on Scorecard Master, then activate it.'
            : id ? 'Perspective saved.' : 'Perspective added.',
        );
        this.loadScorecards();
      },
      error: (err) => this.perspectiveError.set(err?.error?.detail || 'The perspective was not saved.'),
    });
  }

  protected movePerspective(row: Row, direction: number): void {
    const rows = [...this.scorecardPerspectives()];
    const index = rows.findIndex((item) => item['id'] === row['id']);
    const next = index + direction;
    if (index < 0 || next < 0 || next >= rows.length) return;
    [rows[index], rows[next]] = [rows[next], rows[index]];
    this.api.post('/scorecards/perspectives/reorder', { ids: rows.map((item) => item['id']) }).subscribe({
      next: () => this.loadScorecards(),
      error: (err) => this.error.set(err?.error?.detail || 'The perspective order was not saved.'),
    });
  }

  protected setPerspectiveStatus(row: Row, action: 'activate' | 'deactivate'): void {
    if (action === 'activate') {
      const projected = this.projectedActiveWeight('Active', Number(row['weight'] || 0), row);
      if (Math.abs(projected - 100) > 0.01) {
        this.error.set(
          `Active perspective weights must total 100%. Current active total would be ${projected}%. Adjust the weights on Scorecard Master, then activate this perspective.`,
        );
        return;
      }
    }
    this.api.post(`/scorecards/perspectives/${row['id']}/${action}`, {}).subscribe({
      next: () => {
        this.message.set(action === 'activate' ? 'Perspective activated.' : 'Perspective deactivated.');
        this.loadScorecards();
      },
      error: (err) => this.error.set(err?.error?.detail || 'The perspective status was not changed.'),
    });
  }

  protected deletePerspective(row: Row): void {
    PerformanceConfirmationDialog.open(this.dialog, {
      title: 'Delete perspective',
      message: 'Delete this draft perspective? This is allowed only when no objectives or KPIs are mapped.',
      confirmText: 'Delete',
    }).subscribe((confirmed) => {
      if (!confirmed) return;
      this.api.post(`/scorecards/perspectives/${row['id']}/delete`, {}).subscribe({
        next: () => {
          this.message.set('Draft perspective deleted.');
          this.loadScorecards();
        },
        error: (err) => this.error.set(err?.error?.detail || 'The perspective was not deleted.'),
      });
    });
  }

  protected canDeletePerspective(row: Row): boolean {
    const code = String(row['perspectiveCode'] || row['code'] || '');
    return String(row['status'] || '') === 'Draft' && !['FINANCIAL', 'CUSTOMER', 'INTERNAL', 'LEARNING'].includes(code);
  }

  private blankPerspective(): Row {
    return { name: '', description: '', weight: 0, departmentId: '', status: 'Draft' };
  }

  protected goalKpisOf(goal: Row): Row[] {
    return (goal['kpis'] as Row[]) || [];
  }

  protected filteredCycles(): Row[] {
    const term = this.cycleSearch().trim().toLowerCase();
    return this.cycles().filter((cycle) => {
      const year = !this.cycleYear() || cycle['financialYear'] === this.cycleYear();
      const type = !this.cycleTypeFilter() || cycle['cycleType'] === this.cycleTypeFilter();
      const status = !this.cycleStatus() || cycle['displayStatus'] === this.cycleStatus();
      const department = this.cycleDepartment();
      const ids = (cycle['departmentIds'] as number[]) || [];
      const departmentMatch = !department || !ids.length || ids.includes(Number(department));
      const nameMatch = !term || String(cycle['name'] || '').toLowerCase().includes(term);
      return year && type && status && departmentMatch && nameMatch;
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
    const year = this.selectedFinancialYear();
    const rows = this.cycles().filter((cycle) => String(cycle['financialYear'] || '') === year);
    if (status === 'total') return rows.length;
    return rows.filter((cycle) => String(cycle['displayStatus'] || cycle['status'] || '') === status).length;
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

  protected mediumDate(value: unknown): string {
    const text = String(value || '').slice(0, 10);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(text)) return text ? String(value) : '—';
    const date = this.parseDate(text);
    if (!date) return this.shortDate(text);
    return date.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' });
  }

  private periodStatus(startValue: unknown, endValue: unknown): string {
    const start = String(startValue || '').slice(0, 10);
    const end = String(endValue || '').slice(0, 10);
    const today = this.isoDate(new Date());
    if (today < start) return 'Upcoming';
    if (today > end) return 'Completed';
    return startValue && endValue && String(startValue).slice(0, 10) === this.periodForYear(this.selectedFinancialYear()).start && String(endValue).slice(0, 10) === this.periodForYear(this.selectedFinancialYear()).end
      ? 'Active'
      : 'In Progress';
  }

  protected openCycle(cycle?: Row, view = false, step = 1): void {
    this.cycleForm = cycle ? { ...cycle, employeeIds: [...((cycle['employeeIds'] as number[]) || [])], excludedEmployeeIds: [...((cycle['excludedEmployeeIds'] as number[]) || [])] } : this.blankCycle();
    const matched = this.defaultQuarters(String(this.cycleForm['financialYear'] || '')).find((item) => item['periodStart'] === String(this.cycleForm['periodStart'] || '').slice(0, 10) && item['periodEnd'] === String(this.cycleForm['periodEnd'] || '').slice(0, 10));
    this.cycleForm['quarter'] = matched?.['code'] || this.cycleForm['quarter'] || '';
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
    if (this.cycleForm['quarter']) {
      this.setQuarter(String(this.cycleForm['quarter']));
      return;
    }
    const period = this.periodForYear(year);
    this.cycleForm['periodStart'] = period.start;
    this.cycleForm['periodEnd'] = period.end;
    this.periodStartDate = this.parseDate(period.start);
    this.periodEndDate = this.parseDate(period.end);
  }

  protected setCycleType(type: string): void {
    this.cycleForm['cycleType'] = type;
    if (String(type).toLowerCase().includes('quarter')) {
      this.setQuarter(String(this.cycleForm['quarter'] || this.currentQuarterCode()));
      return;
    }
    this.cycleForm['quarter'] = '';
    this.setFinancialYear(String(this.cycleForm['financialYear'] || this.yearLabel(new Date())));
  }

  protected setQuarter(code: string): void {
    const quarter = this.cycleQuarters().find((item) => String(item['code']) === code);
    this.cycleForm['quarter'] = quarter ? quarter['code'] : '';
    if (!quarter) return;
    this.cycleForm['periodStart'] = quarter['periodStart'];
    this.cycleForm['periodEnd'] = quarter['periodEnd'];
    this.periodStartDate = this.parseDate(quarter['periodStart']);
    this.periodEndDate = this.parseDate(quarter['periodEnd']);
    if (!this.cycleForm['name'] || String(this.cycleForm['name']).includes('Quarter')) {
      this.cycleForm['name'] = `${quarter['code']} ${quarter['period']} ${this.cycleForm['financialYear']}`;
    }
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

  protected isExcluded(id: unknown): boolean {
    return ((this.cycleForm['excludedEmployeeIds'] as number[]) || []).map(Number).includes(Number(id));
  }

  protected toggleExcluded(id: unknown): void {
    const current = ((this.cycleForm['excludedEmployeeIds'] as number[]) || []).map(Number);
    const value = Number(id);
    this.cycleForm['excludedEmployeeIds'] = current.includes(value) ? current.filter((item) => item !== value) : [...current, value];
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
    this.loading.set(true);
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
        this.loading.set(false);
      },
      error: (err) => {
        this.loading.set(false);
        this.error.set(err?.error?.detail || 'Goals could not be loaded.');
      },
    });
  }

  protected openGoalTab(tab: 'employee' | 'mine' | 'tracker'): void {
    if (tab === 'tracker' && !this.canSeeApprovalTracker) return;
    this.goalTab.set(tab);
    this.goalPage.set(1);
    if (tab === 'tracker') this.loadApprovalTracker();
    else this.loadGoalBoard();
  }

  protected loadApprovalTracker(): void {
    if (!this.canSeeApprovalTracker) {
      this.goalTab.set('employee');
      this.loadGoalBoard();
      return;
    }
    this.loading.set(true);
    this.api.get('/approval-tracker', {
      cycleId: this.cycleId(),
      departmentId: this.departmentId(),
      stage: this.trackerStage(),
      pendingWith: this.trackerPendingWith(),
      status: this.trackerStatus(),
      search: this.goalSearch(),
      page: this.goalPage(),
      pageSize: 10,
    }).subscribe({
      next: (data) => {
        this.rows.set((data['items'] as Row[]) || []);
        this.goalTotal.set(Number(data['total'] || 0));
        this.trackerApprovers.set(((data['approvers'] as string[]) || []).filter(Boolean));
        this.loading.set(false);
      },
      error: (err) => {
        this.loading.set(false);
        this.error.set(err?.error?.detail || 'The approval tracker could not be loaded.');
      },
    });
  }

  protected trackerStatusClass(status: unknown): string {
    const value = String(status || '');
    if (value === 'Completed' || value === 'Published') return 'state on';
    if (value === 'Pending') return 'state draft';
    return 'state info';
  }

  protected trackerPendingLabel(row: Row): string {
    const names = ((row['pendingApprovers'] as string[]) || []).filter(Boolean);
    if (!names.length) return this.text(row['pendingWith']);
    if (names.length === 1) return names[0];
    const stage = String(row['stage'] || '');
    if (['GOAL', 'CALIBRATION', 'LETTER', 'DEVELOPMENT'].includes(stage)) return 'HR';
    if (stage === 'APPROVAL') return 'HR Approvers';
    return `${names[0]} +${names.length - 1}`;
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
      departmentId: row?.['departmentId'] || '',
      designationName: row?.['designationName'] || '',
      cycleName: row?.['cycleName'] || '',
      goalStatus: row?.['goalStatus'] || '',
      category: '',
      kpaId: '',
      kpaName: '',
      perspective: '',
      name: '',
      description: '',
      periodStart: '',
      dueOn: '',
      weightage: '',
    };
    this.goalStartDate = null;
    this.goalDueDate = null;
    this.goalKpis = [this.blankKpi()];
    this.goalTried.set(false);
    this.goalView.set(view);
    this.goalBusy.set(false);
    this.goalOpen.set(true);
    this.goalMasters.set({ categories: [], kras: [], kpas: [], kpis: [], competencies: [] });
    this.goalTemplate.set(null);
    this.goalTemplateReady.set(false);
    this.templateTargets = {};
    if (!memberId) return;
    this.loadGoalTemplate(Number(memberId));
    this.goalBusy.set(true);
    this.api.get(`/employees/${memberId}/masters`).subscribe({
      next: (masters) => {
        this.goalMasters.set(masters);
        this.applyMappedPerspective();
        this.refreshKpiMasters();
      },
      error: () => this.goalMasters.set({ categories: [], kras: [], kpas: [], kpis: [], competencies: [] }),
    });
    this.api.get(`/employees/${memberId}`).subscribe({
      next: (data) => {
        const employee = (data['employee'] as Row) || {};
        const goals = (data['goals'] as Row[]) || [];
        this.goalForm['employeeName'] = employee['employeeName'];
        this.goalForm['employeeCode'] = employee['employeeCode'];
        this.goalForm['departmentName'] = employee['departmentName'];
        this.goalForm['departmentId'] = employee['departmentId'] || '';
        this.goalForm['designationName'] = employee['designationName'];
        this.goalForm['designationId'] = employee['designationId'] || '';
        this.goalForm['cycleName'] = employee['cycleName'];
        this.goalForm['goalStatus'] = employee['goalStatus'] || data['goalStatus'] || this.goalForm['goalStatus'];
        this.goalForm['existing'] = goals;
        const first = goals[0];
        if ((view || editExisting) && first) this.editGoal(first);
        this.goalBusy.set(false);
      },
      error: () => this.goalBusy.set(false),
    });
  }

  protected templateRows(): Row[] {
    const template = this.goalTemplate();
    const rows: Row[] = [];
    for (const kra of ((template?.['kras'] as Row[]) || [])) {
      for (const kpa of ((kra['kpas'] as Row[]) || [])) {
        for (const kpi of ((kpa['kpis'] as Row[]) || [])) {
          rows.push({
            kraName: kra['kraName'],
            kpaName: kpa['kpaName'],
            perspectiveName: kra['perspectiveName'],
            kpiCode: kpi['kpiCode'],
            kpiName: kpi['kpiName'] || kpi['description'],
            weight: kpi['weight'],
            measureType: kpi['measureType'],
            direction: kpi['direction'],
            trackingMechanism: kpi['trackingMechanism'],
            libraryKpiId: kpi['libraryKpiId'],
            targetDefinition: kpi['targetDefinition'],
          });
        }
      }
    }
    return rows;
  }

  protected templateTarget(kpiId: unknown, fallback: unknown): string {
    const id = Number(kpiId || 0);
    return this.templateTargets[id] ?? String(fallback || '');
  }

  protected setTemplateTarget(kpiId: unknown, value: string): void {
    this.templateTargets[Number(kpiId || 0)] = value;
  }

  protected applyGoalTemplate(): void {
    const memberId = Number(this.goalForm['memberId'] || 0);
    if (!memberId || this.goalBusy()) return;
    this.goalBusy.set(true);
    const kpis = this.templateRows().map((row) => ({
      libraryKpiId: row['libraryKpiId'],
      targetText: this.templateTarget(row['libraryKpiId'], row['targetDefinition']),
    }));
    this.api.post(`/employees/${memberId}/goal-template`, { kpis }).subscribe({
      next: () => {
        this.message.set('Template goals loaded for review. Existing goals were kept.');
        this.openGoal(this.rows().find((item) => Number(item['id']) === memberId) || { id: memberId });
      },
      error: (err) => {
        this.goalBusy.set(false);
        this.error.set(err?.error?.detail || 'The designation template could not be applied.');
      },
    });
  }

  private loadGoalTemplate(memberId: number): void {
    this.api.get(`/employees/${memberId}/goal-template`).subscribe({
      next: (data) => {
        this.goalTemplateReady.set(data['schemaReady'] !== false);
        const template = (data['template'] as Row) || null;
        this.goalTemplate.set(template);
        this.templateTargets = {};
        for (const row of this.templateRows()) {
          this.templateTargets[Number(row['libraryKpiId'] || 0)] = String(row['targetDefinition'] || '');
        }
      },
      error: () => {
        this.goalTemplate.set(null);
        this.goalTemplateReady.set(false);
      },
    });
  }

  protected newGoal(): void {
    this.goalForm = {
      memberId: this.goalForm['memberId'],
      cycleId: this.goalForm['cycleId'],
      employeeName: this.goalForm['employeeName'],
      employeeCode: this.goalForm['employeeCode'],
      departmentName: this.goalForm['departmentName'],
      departmentId: this.goalForm['departmentId'],
      designationName: this.goalForm['designationName'],
      cycleName: this.goalForm['cycleName'],
      existing: this.goalForm['existing'],
      category: '',
      kpaId: '',
      kpaName: '',
      perspective: '',
      name: '',
      description: '',
      periodStart: '',
      dueOn: '',
      weightage: '',
    };
    this.goalStartDate = null;
    this.goalDueDate = null;
    this.goalKpis = [this.blankKpi()];
    this.goalTried.set(false);
    this.goalView.set(false);
  }

  protected editGoal(goal: Row): void {
    this.goalForm = {
      ...this.goalForm,
      id: goal['id'],
      category: goal['categoryName'] || '',
      kpaId: goal['kpaId'] || this.inferredKpaId(goal) || '',
      kpaName: goal['kpaName'] || '',
      kraWeight: goal['kraWeight'] || '',
      perspective: goal['perspective'] || '',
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
      ? kpis.map((item) => this.hydrateGoalKpi(item))
      : [this.blankKpi()];
    if (this.goalForm['kpaId'] && !kpis.length) this.applyKpaTemplate();
    else this.syncGoalWeightage();
    if (!this.goalView()) this.applyMappedPerspective();
  }

  protected inferredKpaId(goal: Row): number | '' {
    const ids = [...new Set(((goal['kpis'] as Row[]) || []).map((item) => Number(item['kpaId'] || this.libraryMatch(item)?.['kpaId'] || 0)).filter(Boolean))];
    return ids.length === 1 ? ids[0] : '';
  }

  protected libraryMatch(kpi: Row): Row | undefined {
    const libraryId = Number(kpi['libraryKpiId'] || 0);
    const name = String(kpi['name'] || '').trim().toLowerCase();
    return ((this.goalMasters()['kpis'] as Row[]) || []).find((item) =>
      (libraryId && Number(item['id']) === libraryId)
      || (!!name && String(item['name'] || '').trim().toLowerCase() === name)
      || (!!name && String(item['description'] || '').trim().toLowerCase() === name),
    );
  }

  protected kpiUsesLibrary(kpi: Row): boolean {
    if (!this.applicableKpis().length) return false;
    if (!String(kpi['name'] || '').trim()) return true;
    const match = this.libraryMatch(kpi);
    return !!match && this.applicableKpis().some((item) => Number(item['id']) === Number(match['id']));
  }

  protected kpiLibraryValue(kpi: Row): string | number {
    const match = this.libraryMatch(kpi);
    return match ? (match['id'] as number) : (kpi['libraryKpiId'] as number) || '';
  }

  protected kpiDisplayName(kpi: Row): string {
    return String(kpi['name'] || 'Select KPI');
  }

  protected kpiChoices(index: number): Row[] {
    const term = this.kpiSearch.trim().toLowerCase();
    const taken = new Set(
      this.goalKpis
        .map((item, itemIndex) => (itemIndex === index ? 0 : Number(item['libraryKpiId'] || 0)))
        .filter(Boolean),
    );
    return this.applicableKpis().filter((item) => {
      if (taken.has(Number(item['id']))) return false;
      const haystack = `${item['code'] || ''} ${item['name'] || ''} ${item['description'] || ''}`.toLowerCase();
      return !term || haystack.includes(term);
    });
  }

  protected canAddKpi(): boolean {
    const selected = this.goalKpis.filter((item) => Number(item['libraryKpiId'] || 0)).length;
    return !!this.goalForm['kpaId'] && selected < this.applicableKpis().length && this.goalKpis.every((item) => Number(item['libraryKpiId'] || 0));
  }

  protected hydrateGoalKpi(item: Row): Row {
    const match = this.libraryMatch(item);
    return {
      ...item,
      libraryKpiId: item['libraryKpiId'] || match?.['id'] || '',
      name: item['name'] || match?.['description'] || match?.['name'] || '',
      measureType: match?.['measureType'] || 'Percentage',
      direction: match?.['direction'] || 'Higher is Better',
      weightage: match?.['weight'] ?? item['weightage'] ?? '',
      trackingMechanism: match?.['trackingMechanism'] || item['trackingMechanism'] || '',
    };
  }

  protected refreshKpiMasters(): void {
    if (this.goalView() || !this.goalKpis.length) return;
    this.goalKpis = this.goalKpis.map((item) => (item['libraryKpiId'] || this.libraryMatch(item) ? this.hydrateGoalKpi(item) : item));
    this.syncGoalWeightage();
  }

  protected targetPlaceholder(kpi: Row): string {
    const measure = String(kpi['measureType'] || 'Percentage');
    if (measure === 'Yes/No') return 'Yes or No';
    if (measure === 'Percentage') return 'Target %';
    return 'Employee target';
  }

  protected targetError(kpi: Row): string {
    const target = String(kpi['targetText'] || '').trim();
    const measure = String(kpi['measureType'] || 'Percentage');
    if (!kpi['libraryKpiId']) return 'Choose a KPI from KPI Master.';
    if (!target) return 'Enter the employee target.';
    if (measure === 'Yes/No') return /^(yes|no)$/i.test(target) ? '' : 'Enter Yes or No for this KPI target.';
    const numeric = Number(target.replace(/%/g, '').replace(/,/g, '').trim());
    if (!Number.isFinite(numeric)) return `Enter a numeric target for ${measure}.`;
    if (measure === 'Percentage' && (numeric < 0 || numeric > 100)) return 'Percentage target must be between 0 and 100.';
    if (numeric < 0) return 'Enter a target of zero or greater for this KPI.';
    return '';
  }

  protected addKpi(): void {
    if (!this.canAddKpi()) return;
    this.goalKpis = [...this.goalKpis, this.blankKpi()];
  }

  private blankKpi(): Row {
    return { name: '', targetText: '', measureType: 'Percentage', direction: 'Higher is Better', weightage: '', libraryKpiId: '', trackingMechanism: '' };
  }

  protected applyLibraryKpi(index: number, libraryId: unknown): void {
    if (this.goalKpis.some((item, itemIndex) => itemIndex !== index && Number(item['libraryKpiId'] || 0) === Number(libraryId))) {
      this.error.set('This KPI is already assigned on this goal.');
      return;
    }
    const kpi = this.applicableKpis().find((item) => Number(item['id']) === Number(libraryId));
    if (!kpi) return;
    this.goalKpis[index] = {
      ...this.goalKpis[index],
      libraryKpiId: kpi['id'],
      name: kpi['description'] || kpi['name'],
      targetText: this.goalKpis[index]['targetText'] || '',
      measureType: kpi['measureType'] || 'Percentage',
      direction: kpi['direction'] || 'Higher is Better',
      weightage: kpi['weight'] || '',
      trackingMechanism: kpi['trackingMechanism'] || '',
    };
    this.kpiSearch = '';
    this.syncGoalWeightage();
  }

  protected removeKpi(index: number): void {
    if (this.goalKpis.length < 2) return;
    this.goalKpis = this.goalKpis.filter((_, item) => item !== index);
    this.syncGoalWeightage();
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
    document.getElementById(`kpi-target-${index}`)?.focus();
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
    if (this.goalBusy()) return;
    this.goalTried.set(true);
    const memberId = Number(this.goalForm['memberId'] || 0);
    if (!memberId || !this.goalForm['category'] || !this.goalForm['kpaId'] || !this.goalForm['name'] || !this.goalForm['periodStart'] || !this.goalForm['dueOn'] || !this.goalForm['weightage']) {
      this.error.set('Complete the required goal fields.');
      return;
    }
    if (!this.kpiTotal()) {
      this.error.set('Choose a KPA with mapped KPI weightages.');
      return;
    }
    if (!this.goalForm['perspective']) {
      this.error.set('This KPA has no Balanced Scorecard Perspective mapping.');
      return;
    }
    const targetIssue = this.goalKpis.map((item) => this.targetError(item)).find(Boolean);
    if (targetIssue) {
      this.error.set(targetIssue);
      return;
    }
    this.goalBusy.set(true);
    this.api.post(`/employees/${memberId}/goal`, {
      id: this.goalForm['id'],
      category: this.goalForm['category'],
      kpaId: this.goalForm['kpaId'],
      perspective: this.goalForm['perspective'],
      name: this.goalForm['name'],
      description: this.goalForm['description'],
      periodStart: this.goalForm['periodStart'],
      dueOn: this.goalForm['dueOn'],
      weightage: Number(this.goalForm['weightage'] || 0),
      submit,
      kpis: this.goalKpis.map((item) => ({
        ...item,
        direction: item['direction'] || 'Higher is Better',
        unit: item['measureType'] === 'Hours' ? 'Hours' : item['unit'] || '',
      })),
    }).subscribe({
      next: () => {
        this.goalBusy.set(false);
        this.message.set(submit ? 'Goals sent for confirmation.' : 'Goal saved.');
        this.goalOpen.set(false);
        this.loadGoalBoard();
      },
      error: (err) => {
        this.goalBusy.set(false);
        this.error.set(err?.error?.detail || 'The goal was not saved.');
      },
    });
  }

  protected confirmMine(accept: boolean): void {
    const memberId = Number(this.goalForm['memberId'] || 0);
    if (!memberId) return;
    if (String(this.goalForm['goalStatus'] || '') !== 'Pending Confirmation') {
      this.error.set('Goals can be confirmed only after HR publishes them.');
      return;
    }
    if (!accept && !String(this.goalForm['revisionComments'] || '').trim()) {
      this.error.set('Enter comments before requesting a revision.');
      return;
    }
    this.api.post(`/employees/${memberId}/confirm`, { accept, comments: this.goalForm['revisionComments'] || '' }).subscribe({
      next: () => {
        this.message.set(accept ? 'Goals confirmed.' : 'Revision requested.');
        this.goalOpen.set(false);
        this.loadGoalBoard();
      },
      error: (err) => this.error.set(err?.error?.detail || 'The goals were not confirmed.'),
    });
  }

  protected canEditGoal(row: Row): boolean {
    const status = String(row['goalStatus'] || 'Draft');
    return status === 'Draft' || status === 'Revision Requested';
  }

  protected goalStatusClass(status: unknown): string {
    const value = String(status || '');
    if (value === 'Confirmed') return 'state on';
    if (value === 'Pending Confirmation' || value === 'Pending') return 'state draft';
    if (value === 'Revision Requested') return 'state revise';
    return 'state info';
  }

  protected publishGoals(ids?: number[]): void {
    const memberIds = (ids && ids.length ? ids : this.selected()).filter((id) => id > 0);
    if (!memberIds.length) {
      this.error.set('Select at least one employee to publish.');
      return;
    }
    PerformanceConfirmationDialog.open(this.dialog, {
      title: 'Publish goals',
      message: memberIds.length === 1
        ? 'Publish this employee’s goals for confirmation? Goal and KPI weightage must total 100%.'
        : `Publish goals for ${memberIds.length} selected employees? Incomplete assignments will be rejected.`,
      confirmText: 'Publish',
    }).subscribe((confirmed) => {
      if (!confirmed) return;
      const request = memberIds.length === 1
        ? this.api.post(`/employees/${memberIds[0]}/goals/publish`, {})
        : this.api.post('/goals/publish', { ids: memberIds });
      const done = () => {
        this.selected.set([]);
        this.message.set(memberIds.length === 1 ? 'Goals published for confirmation.' : 'Selected goals published for confirmation.');
        this.loadGoalBoard();
      };
      if (this.detail()) {
        this.runDrawerSave(request, done, 'Goals were not published.');
        return;
      }
      this.loading.set(true);
      request.subscribe({
        next: () => {
          this.loading.set(false);
          done();
        },
        error: (err) => {
          this.loading.set(false);
          this.error.set(err?.error?.detail || 'Goals were not published.');
        },
      });
    });
  }

  private blankCycle(): Row {
    const period = this.periodForYear('');
    return {
      name: '',
      cycleType: '',
      financialYear: this.yearLabel(this.parseDate(period.start) || new Date()),
      quarter: '',
      periodStart: period.start,
      periodEnd: period.end,
      description: '',
      selectionMode: 'All',
      departmentIds: [],
      designationIds: [],
      employeeIds: [],
      excludedEmployeeIds: [],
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

  private defaultQuarters(label: string): Row[] {
    const match = /^(\d{4})/.exec(label);
    const startYear = match ? Number(match[1]) : this.financialStartYear(new Date());
    const year = `${startYear}-${String(startYear + 1).slice(2)}`;
    return [
      { code: 'Q1', name: 'Q1', period: 'April – June', financialYear: year, periodStart: `${startYear}-04-01`, periodEnd: `${startYear}-06-30`, availability: 'Always available' },
      { code: 'Q2', name: 'Q2', period: 'July – September', financialYear: year, periodStart: `${startYear}-07-01`, periodEnd: `${startYear}-09-30`, availability: 'Always available' },
      { code: 'Q3', name: 'Q3', period: 'October – December', financialYear: year, periodStart: `${startYear}-10-01`, periodEnd: `${startYear}-12-31`, availability: 'Always available' },
      { code: 'Q4', name: 'Q4', period: 'January – March', financialYear: year, periodStart: `${startYear + 1}-01-01`, periodEnd: `${startYear + 1}-03-31`, availability: 'Always available' },
    ];
  }

  private currentQuarterCode(): string {
    const month = new Date().getMonth() + 1;
    if (month >= 4 && month <= 6) return 'Q1';
    if (month >= 7 && month <= 9) return 'Q2';
    if (month >= 10) return 'Q3';
    return 'Q4';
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
