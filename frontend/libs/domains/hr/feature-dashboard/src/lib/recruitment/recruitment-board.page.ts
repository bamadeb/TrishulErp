import { NgTemplateOutlet } from '@angular/common';
import { ChangeDetectionStrategy, Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButtonModule } from '@angular/material/button';
import { provideNativeDateAdapter } from '@angular/material/core';
import { MatDatepickerModule } from '@angular/material/datepicker';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatIconModule } from '@angular/material/icon';
import { MatInputModule } from '@angular/material/input';
import { MatMenuModule } from '@angular/material/menu';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatSelectModule } from '@angular/material/select';
import { ActivatedRoute, Router } from '@angular/router';
import { AuthStore } from '@trishul/core-auth';
import { NavPipelineState } from '@trishul/core-layout';
import { EMPLOYEE_TYPES, RecruitmentApi } from '@trishul/hr-data-access';

interface Field {
  key: string;
  label: string;
  type?: 'text' | 'number' | 'date' | 'textarea' | 'select';
  source?: string;
  choices?: readonly string[];
}

interface BoardAction {
  label: string;
  kind: 'profile' | 'tasks' | 'feedback' | 'submit' | 'decide';
}

interface BoardSection {
  title: string;
  note: string;
  path: string;
  fields: Field[];
  actions: BoardAction[];
}

const REPORTS = [
  'requisitions', 'vacancies', 'applications', 'sources', 'screening',
  'interviews', 'feedback', 'selection', 'offers', 'offer-acceptance', 'prejoining',
  'onboarding', 'joiners', 'recruiters', 'time-to-hire', 'cost', 'department', 'monthly', 'funnel',
];

function sectionFor(key: string): BoardSection {
  const people = { type: 'select' as const, source: 'employees' };
  const dept = { type: 'select' as const, source: 'departments' };
  const branch = { type: 'select' as const, source: 'branches' };
  const desig = { type: 'select' as const, source: 'designations' };
  const employment = { type: 'select' as const, choices: EMPLOYEE_TYPES };
  const requestType = { type: 'select' as const, choices: ['New Position', 'Replacement', 'Additional Manpower', 'Temporary Manpower', 'Seasonal Hiring'] };
  const priority = { type: 'select' as const, choices: ['High', 'Medium', 'Low'] };
  const decision = { type: 'select' as const, choices: ['Approved', 'Rejected', 'Sent Back', 'On Hold'] };
  const common: Record<string, BoardSection> = {
    plans: {
      title: 'Manpower Planning',
      note: 'Annual hiring plan by department, designation and branch.',
      path: '/plans',
      actions: [],
      fields: [
        { key: 'financialYear', label: 'Financial year' },
        { key: 'departmentId', label: 'Department', ...dept },
        { key: 'designationId', label: 'Designation', ...desig },
        { key: 'branchId', label: 'Branch', ...branch },
        { key: 'plannedHeadcount', label: 'Planned headcount', type: 'number' },
        { key: 'existingHeadcount', label: 'Existing headcount', type: 'number' },
        { key: 'requiredHeadcount', label: 'Required headcount', type: 'number' },
        { key: 'salaryBudget', label: 'Salary budget', type: 'number' },
        { key: 'priority', label: 'Priority' },
        { key: 'hiringTimeline', label: 'Hiring timeline' },
        { key: 'justification', label: 'Justification', type: 'textarea' },
        { key: 'status', label: 'Status' },
      ],
    },
    requests: {
      title: 'Manpower Requests',
      note: 'Only an approved request can become a requisition, unless an authorized exception is recorded.',
      path: '/requests',
      actions: [{ label: 'Submit', kind: 'submit' }],
      fields: [
        { key: 'departmentId', label: 'Department', type: 'select', source: 'requestDepartments' },
        { key: 'requestingManagerId', label: 'Requesting manager', ...people },
        { key: 'branchId', label: 'Branch', ...branch },
        { key: 'designationId', label: 'Designation', ...desig },
        { key: 'positions', label: 'Positions', type: 'number' },
        { key: 'employmentType', label: 'Employment type', ...employment },
        { key: 'requestType', label: 'Request type', ...requestType },
        { key: 'priority', label: 'Priority', ...priority },
        { key: 'replacementEmployeeId', label: 'Employee being replaced', ...people },
        { key: 'requiredJoining', label: 'Required joining', type: 'date' },
        { key: 'justification', label: 'Justification', type: 'textarea' },
        { key: 'action', label: 'Decision', ...decision },
        { key: 'comments', label: 'Comments', type: 'textarea' },
      ],
    },
    requisitions: {
      title: 'Job Requisitions',
      note: 'Create a requisition from an approved manpower request.',
      path: '/requisitions',
      actions: [],
      fields: [
        { key: 'requestId', label: 'Manpower request', type: 'select', source: 'approvedRequests' },
        { key: 'jobTitle', label: 'Job title' },
        { key: 'departmentId', label: 'Department', ...dept },
        { key: 'designationId', label: 'Designation', ...desig },
        { key: 'branchId', label: 'Branch', ...branch },
        { key: 'hiringManagerEmployeeId', label: 'Hiring manager', ...people },
        { key: 'recruiterEmployeeId', label: 'Recruiter', ...people },
        { key: 'vacancies', label: 'Vacancies', type: 'number' },
        { key: 'employmentType', label: 'Employment type', ...employment },
        { key: 'status', label: 'Status', type: 'select', choices: ['Open', 'On Hold', 'Closed', 'Cancelled'] },
        { key: 'reason', label: 'Reason for hold, close or cancel', type: 'textarea' },
      ],
    },
    postings: {
      title: 'Job Postings',
      note: 'External portals are not connected. A posting is stored in Trishul only.',
      path: '/postings',
      actions: [],
      fields: [
        { key: 'requisitionId', label: 'Requisition', type: 'select', source: 'openRequisitions' },
        { key: 'title', label: 'Title' },
        { key: 'openDate', label: 'Application start', type: 'date' },
        { key: 'closeDate', label: 'Application close', type: 'date' },
        { key: 'audience', label: 'Audience', type: 'select', choices: ['Internal', 'External'] },
        { key: 'description', label: 'Description', type: 'textarea' },
      ],
    },
    candidates: {
      title: 'Candidates',
      note: 'Resume parsing is not configured. Duplicate email or mobile is blocked unless you confirm it.',
      path: '/candidates',
      actions: [{ label: 'Open profile', kind: 'profile' }],
      fields: [
        { key: 'name', label: 'Name' },
        { key: 'email', label: 'Email' },
        { key: 'mobile', label: 'Mobile' },
        { key: 'sourceId', label: 'Source', type: 'select', source: 'sources' },
        { key: 'requisitionId', label: 'Requisition id', type: 'number' },
        { key: 'totalExperience', label: 'Total experience' },
        { key: 'currentEmployer', label: 'Current employer' },
        { key: 'expectedCtc', label: 'Expected CTC', type: 'number' },
        { key: 'noticePeriod', label: 'Notice period' },
        { key: 'confirmDuplicate', label: 'Confirm duplicate (yes)' },
      ],
    },
    screening: {
      title: 'Screening & Shortlisting',
      note: 'A rejection needs a reason.',
      path: '/screening',
      actions: [],
      fields: [
        { key: 'applicationId', label: 'Application id', type: 'number' },
        { key: 'decision', label: 'Decision (Shortlisted, Rejected, On Hold, Moved to Interview)' },
        { key: 'reason', label: 'Reason', type: 'textarea' },
        { key: 'notes', label: 'Notes', type: 'textarea' },
      ],
    },
    interviews: {
      title: 'Interview Management',
      note: 'Feedback can be submitted only by an assigned interviewer, and a submitted form cannot be edited.',
      path: '/interviews',
      actions: [{ label: 'Feedback', kind: 'feedback' }],
      fields: [
        { key: 'applicationId', label: 'Application id', type: 'number' },
        { key: 'roundId', label: 'Round', type: 'select', source: 'rounds' },
        { key: 'interviewDate', label: 'Date', type: 'date' },
        { key: 'startTime', label: 'Start time' },
        { key: 'endTime', label: 'End time' },
        { key: 'mode', label: 'Mode' },
        { key: 'location', label: 'Location or link' },
        { key: 'interviewerIds', label: 'Interviewer employee ids' },
        { key: 'interviewId', label: 'Interview id for feedback', type: 'number' },
        { key: 'recommendation', label: 'Recommendation (Selected, Rejected, Hold, Next Round)' },
        { key: 'comments', label: 'Comments', type: 'textarea' },
      ],
    },
    offers: {
      title: 'Offer Management',
      note: 'Salary fields need the salary permission. Offer open-tracking is not available.',
      path: '/offers',
      actions: [],
      fields: [
        { key: 'applicationId', label: 'Application id', type: 'number' },
        { key: 'candidateId', label: 'Candidate id', type: 'number' },
        { key: 'requisitionId', label: 'Requisition id', type: 'number' },
        { key: 'selectionId', label: 'Selection id', type: 'number' },
        { key: 'decision', label: 'Selection (Selected, Rejected, Hold)' },
        { key: 'designationId', label: 'Final designation', ...desig },
        { key: 'proposedSalary', label: 'Proposed salary', type: 'number' },
        { key: 'proposedJoining', label: 'Proposed joining', type: 'date' },
        { key: 'annualCtc', label: 'Annual CTC', type: 'number' },
        { key: 'joiningDate', label: 'Joining date', type: 'date' },
        { key: 'offerValidUntil', label: 'Valid until', type: 'date' },
        { key: 'action', label: 'Approval action' },
        { key: 'response', label: 'Candidate response (Accepted, Declined, Negotiation)' },
        { key: 'comments', label: 'Comments', type: 'textarea' },
      ],
    },
    prejoining: {
      title: 'Pre-Joining',
      note: 'Uploading a document does not mark it verified.',
      path: '/prejoining',
      actions: [],
      fields: [
        { key: 'status', label: 'Status' },
        { key: 'expectedJoining', label: 'Expected joining', type: 'date' },
        { key: 'confirmedOn', label: 'Confirmed on', type: 'date' },
        { key: 'remarks', label: 'Remarks', type: 'textarea' },
      ],
    },
    onboarding: {
      title: 'Onboarding',
      note: 'Employee creation uses the existing employee master. The hiring manager is not copied as reporting manager unless you confirm it.',
      path: '/onboarding',
      actions: [{ label: 'Load tasks', kind: 'tasks' }],
      fields: [
        { key: 'applicationId', label: 'Application id', type: 'number' },
        { key: 'onboardingId', label: 'Onboarding id to convert', type: 'number' },
        { key: 'reportingManagerEmployeeId', label: 'Reporting manager', ...people },
        { key: 'teamId', label: 'Team', type: 'select', source: 'teams' },
        { key: 'hrEmployeeId', label: 'Assigned HR', ...people },
        { key: 'joiningDate', label: 'Joining date', type: 'date' },
        { key: 'confirmHiringManager', label: 'Confirm hiring manager is reporting manager (yes)' },
      ],
    },
    reports: {
      title: 'Recruitment Reports',
      note: 'Figures come from stored records. Export uses Excel.',
      path: '/reports',
      actions: [],
      fields: [],
    },
    configuration: {
      title: 'Recruitment Configuration',
      note: 'Add an approver before a request or offer can be submitted. No approver is assumed.',
      path: '/configuration',
      actions: [],
      fields: [
        { key: 'kind', label: 'Rule kind (manpower or offer)' },
        { key: 'levelNo', label: 'Level', type: 'number' },
        { key: 'departmentId', label: 'Department', ...dept },
        { key: 'approverEmployeeId', label: 'Approver', ...people },
        { key: 'salaryMin', label: 'Salary from', type: 'number' },
        { key: 'salaryMax', label: 'Salary to', type: 'number' },
        { key: 'code', label: 'New source code' },
        { key: 'name', label: 'New source name' },
      ],
    },
  };
  return common[key] ?? common['plans'];
}

@Component({
  selector: 'trishul-recruitment-board-page',
  imports: [FormsModule, NgTemplateOutlet, MatButtonModule, MatDatepickerModule, MatFormFieldModule, MatIconModule, MatInputModule, MatMenuModule, MatProgressBar, MatSelectModule],
  providers: [provideNativeDateAdapter()],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './recruitment-board.page.html',
  styleUrl: './recruitment.scss',
})
export class RecruitmentBoardPage {
  private readonly api = inject(RecruitmentApi);
  private readonly auth = inject(AuthStore);
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);
  private readonly pipelineState = inject(NavPipelineState);

  protected readonly reports = REPORTS;
  protected readonly key = signal(this.route.snapshot.data['section'] as string || 'plans');
  protected readonly section = signal(sectionFor(this.key()));
  protected readonly loading = signal(false);
  protected readonly error = signal('');
  protected readonly search = signal('');
  protected readonly status = signal(this.key() === 'reports' ? REPORTS[0] : '');
  protected readonly rows = signal<Record<string, unknown>[]>([]);
  protected readonly detail = signal('');
  protected readonly form = signal<Record<string, unknown>>({});
  protected readonly formOpen = signal(false);
  protected readonly deciding = signal(false);
  protected readonly viewing = signal(false);
  protected readonly viewed = signal<Record<string, unknown> | null>(null);
  protected readonly requestTab = signal<'all' | 'mine'>('all');
  protected readonly candidateTab = signal('all');
  protected readonly candidateDepartment = signal<number | ''>('');
  protected readonly candidateRequisition = signal<number | ''>('');
  protected readonly candidateCounts = signal<Record<string, unknown>>({});
  protected readonly viewedCandidate = signal<Record<string, unknown> | null>(null);
  protected readonly candidateProfile = signal<Record<string, unknown> | null>(null);
  protected readonly candidateDrawerTab = signal<'profile' | 'screening' | 'interview' | 'selection' | 'offer' | 'notes'>('screening');
  protected readonly employeeTypes = EMPLOYEE_TYPES;
  protected readonly noticeChoices = [15, 30, 45, 60, 90];
  protected readonly offerForm = signal<Record<string, unknown>>({ ctcType: 'Annual' });
  protected readonly offerNote = signal('');
  protected readonly screenDecision = signal('Shortlisted');
  protected readonly screenNotes = signal('');
  protected readonly screenChecks = signal<Record<string, string>>({
    experience: 'review', skills: 'review', education: 'review', location: 'review', notice: 'review',
  });
  protected readonly scheduleOpen = signal(false);
  protected readonly cancelOpen = signal(false);
  protected readonly cancelReason = signal('');
  protected readonly selectedInterviewId = signal<number | null>(null);
  protected readonly interviewForm = signal<Record<string, unknown>>({});
  protected readonly feedbackForm = signal<Record<string, unknown>>({ recommendation: 'Next Round' });
  protected readonly formNote = signal('');
  protected readonly selectionNote = signal('');
  protected readonly selectionDecision = signal('Selected');
  protected readonly selectionRemarks = signal('');
  protected readonly selectionManagerNote = signal('');
  protected readonly scoreKeys = [
    ['technical', 'Technical knowledge'],
    ['communication', 'Communication skills'],
    ['problemSolving', 'Problem solving'],
    ['experience', 'Relevant experience'],
    ['confidence', 'Confidence'],
  ] as const;
  protected readonly pipeline = ['Shortlisted', 'Interview', 'Selection', 'Offer', 'Onboarding'];
  protected readonly screenCriteria = [
    ['experience', 'Minimum experience', 'totalExperience'],
    ['skills', 'Required skills', 'skills'],
    ['education', 'Education', 'qualification'],
    ['location', 'Location / mobility', 'currentLocation'],
    ['notice', 'Notice period', 'noticePeriod'],
  ] as const;
  protected readonly candidateStep = signal(0);
  protected candidateFile: File | null = null;
  protected candidatePhoto: File | null = null;
  protected readonly candidateSteps = ['Personal Details', 'Education', 'Experience', 'Additional Info', 'Documents', 'Review & Save'];
  protected readonly requestPage = signal(1);
  protected readonly requestPageSize = 5;
  protected readonly period = signal('');
  protected readonly total = signal(0);
  protected readonly requestStatuses = ['Draft', 'Pending Approval', 'Approved', 'Rejected', 'Sent Back', 'On Hold'];
  protected joiningDate: Date | null = null;
  protected readonly counts = signal<Record<string, unknown>>({});
  protected readonly lookups = signal<Record<string, { id: number; name: string }[]>>({});
  protected readonly requestAccess = signal<{ managerLocked: boolean }>({ managerLocked: false });

  constructor() {
    this.route.data.subscribe((data) => {
      const key = (data['section'] as string) || 'plans';
      this.key.set(key);
      this.section.set(sectionFor(key));
      this.status.set(key === 'reports' ? REPORTS[0] : '');
      this.requestPage.set(1);
      this.candidateTab.set(key === 'candidates' ? this.candidateStatusFromRoute(data['pipelineStage']) : this.candidateTab());
      this.form.set({});
      this.detail.set('');
      this.reload();
      if (key === 'offers') this.openOfferFromRoute();
      this.openCandidateFromRoute();
    });
    this.route.queryParamMap.subscribe((params) => {
      this.openCandidateFromRoute();
      this.applyCandidateStatus(params.get('status') || this.pipelineState.listStatus() || 'all');
    });
    effect(() => {
      const status = this.pipelineState.listStatus();
      if (!status || this.key() !== 'candidates') return;
      untracked(() => this.applyCandidateStatus(status));
    });
    this.api.get('/summaries').subscribe({
      next: (data) => this.counts.set(data),
      error: () => this.counts.set({}),
    });
    this.api.lookups().subscribe({
      next: (data) => {
        const mapped: Record<string, { id: number; name: string }[]> = {};
        for (const [name, value] of Object.entries(data)) {
          if (Array.isArray(value)) mapped[name] = value as { id: number; name: string }[];
        }
        const access = data['requestAccess'];
        this.requestAccess.set(
          access && typeof access === 'object' && !Array.isArray(access)
            ? { managerLocked: Boolean((access as { managerLocked?: boolean }).managerLocked) }
            : { managerLocked: false },
        );
        this.lookups.set(mapped);
        if (this.key() === 'configuration') this.rows.set(mapped['approvalRules'] || []);
      },
      error: () => this.error.set('Recruitment lookups could not be loaded.'),
    });
  }

  protected kpis(): { label: string; value: unknown; tone: string; icon: string }[] {
    const counts = this.counts();
    const cards: Record<string, [string, string, string, string][]> = {
      requests: [
        ['Total Requests', 'requestsTotal', 'kpi-blue', 'groups'],
        ['Pending Approval', 'requestsPending', 'kpi-amber', 'hourglass_top'],
        ['Approved', 'requestsApproved', 'kpi-green', 'task_alt'],
        ['Rejected', 'requestsRejected', 'kpi-rose', 'cancel'],
      ],
      requisitions: [
        ['Total requisitions', 'requisitionsTotal', 'kpi-blue', 'work'],
        ['Open', 'requisitionsOpen', 'kpi-green', 'lock_open'],
        ['On hold', 'requisitionsHold', 'kpi-amber', 'pause'],
        ['Closed', 'requisitionsClosed', 'kpi-lilac', 'inventory'],
      ],
      postings: [
        ['Total postings', 'postingsTotal', 'kpi-blue', 'campaign'],
        ['Published', 'postingsPublished', 'kpi-green', 'public'],
        ['Drafts', 'postingsDraft', 'kpi-amber', 'edit_note'],
        ['Closed', 'postingsClosed', 'kpi-rose', 'block'],
      ],
      candidates: [
        ['Total candidates', 'candidatesTotal', 'kpi-blue', 'groups'],
        ['Under screening', 'screening', 'kpi-amber', 'filter_alt'],
        ['Shortlisted', 'shortlisted', 'kpi-green', 'playlist_add_check'],
        ['Rejected', 'rejected', 'kpi-rose', 'person_off'],
      ],
      screening: [
        ['To be screened', 'screening', 'kpi-amber', 'filter_alt'],
        ['Shortlisted', 'shortlisted', 'kpi-green', 'playlist_add_check'],
        ['Rejected', 'rejected', 'kpi-rose', 'cancel'],
        ['On hold', 'onHold', 'kpi-lilac', 'pause'],
      ],
      interviews: [
        ['Scheduled', 'interviewsScheduled', 'kpi-blue', 'event'],
        ['Completed', 'interviewsCompleted', 'kpi-green', 'task_alt'],
        ['Cancelled', 'interviewsCancelled', 'kpi-rose', 'event_busy'],
      ],
      offers: [
        ['Pending approval', 'offersPending', 'kpi-amber', 'hourglass_top'],
        ['Released', 'offersReleased', 'kpi-blue', 'mail'],
        ['Accepted', 'offersAccepted', 'kpi-green', 'task_alt'],
        ['Declined', 'offersDeclined', 'kpi-rose', 'cancel'],
      ],
      prejoining: [
        ['Pending', 'prejoiningPending', 'kpi-amber', 'hourglass_top'],
        ['Documents pending', 'prejoiningDocuments', 'kpi-rose', 'description'],
        ['Confirmed', 'prejoiningConfirmed', 'kpi-green', 'how_to_reg'],
      ],
      onboarding: [
        ['In onboarding', 'onboardingOpen', 'kpi-blue', 'pending_actions'],
        ['Joined', 'onboardingJoined', 'kpi-green', 'how_to_reg'],
        ['Completed', 'onboardingCompleted', 'kpi-lilac', 'task_alt'],
      ],
    };
    return (cards[this.key()] || []).map(([label, key, tone, icon]) => ({
      label,
      value: counts[key] ?? 0,
      tone,
      icon,
    }));
  }

  protected columnLabel(column: string): string {
    return column.replace(/([A-Z])/g, ' $1').replace(/^./, (letter) => letter.toUpperCase());
  }

  protected openForm(): void {
    const preset: Record<string, unknown> = {};
    for (const field of this.section().fields) {
      if (field.choices?.length && field.key !== 'action') {
        preset[field.key] = field.key === 'priority' ? 'Medium' : field.choices[0];
      }
    }
    if (this.key() === 'candidates') {
      this.candidateStep.set(0);
      this.candidateFile = null;
      this.candidatePhoto = null;
    }
    if (this.key() === 'postings') {
      preset['status'] = 'Draft';
      const openings = this.lookupRows('openRequisitions');
      if (openings.length === 1) {
        preset['requisitionId'] = openings[0]['id'];
        preset['title'] = openings[0]['jobTitle'];
        preset['description'] = openings[0]['jobDescription'] || '';
        preset['recruiterEmployeeId'] = openings[0]['recruiterEmployeeId'];
      }
    }
    if (this.key() === 'requests') {
      preset['positions'] = 1;
      const departments = this.lookupRows('requestDepartments');
      if (departments.length === 1) preset['departmentId'] = departments[0]['id'];
      const managers = this.lookupRows('requestManagers');
      if (this.requestAccess().managerLocked && managers.length === 1) {
        preset['requestingManagerId'] = managers[0]['id'];
      }
    }
    this.joiningDate = null;
    this.deciding.set(false);
    this.form.set(preset);
    this.formOpen.set(true);
  }

  protected openDecision(row: Record<string, unknown>): void {
    this.viewing.set(false);
    this.viewed.set(row);
    this.deciding.set(true);
    this.form.set({ id: row['id'], action: null, comments: '' });
    this.error.set('');
    this.formOpen.set(true);
  }

  protected canDecide(row: Record<string, unknown>): boolean {
    const user = this.auth.user();
    return this.key() === 'requests'
      && row['status'] === 'Pending Approval'
      && user?.employeeId != null
      && Number(row['pendingApproverId']) === user.employeeId
      && this.auth.hasAnyPermission(['hr.recruitment.approve', 'hr.recruitment.reject']);
  }

  protected closeForm(): void {
    this.formOpen.set(false);
    this.deciding.set(false);
    if (!this.viewing()) this.viewed.set(null);
  }

  protected openView(row: Record<string, unknown>): void {
    this.viewed.set(row);
    this.viewing.set(true);
  }

  protected closeView(): void {
    this.viewing.set(false);
    this.viewed.set(null);
  }

  protected reload(): void {
    if (this.key() === 'configuration') {
      this.rows.set(this.lookups()['approvalRules'] || []);
      return;
    }
    this.loading.set(true);
    this.error.set('');
    const path = this.key() === 'reports' ? `/reports/${this.status() || REPORTS[0]}` : this.section().path;
    const filters = {
      search: this.search().trim(),
      status: this.key() === 'reports' ? undefined : this.key() === 'candidates' ? (this.candidateTab() === 'all' ? undefined : this.candidateTab()) : this.status(),
      departmentId: this.key() === 'candidates' && this.candidateDepartment() !== '' ? String(this.candidateDepartment()) : undefined,
      requisitionId: this.key() === 'candidates' && this.candidateRequisition() !== '' ? this.candidateRequisition() : undefined,
      page: this.key() === 'requests' || this.key() === 'candidates' ? this.requestPage() : undefined,
      pageSize: this.key() === 'requests' || this.key() === 'candidates' ? (this.key() === 'candidates' ? this.candidatePageSize : this.requestPageSize) : undefined,
      period: this.key() === 'requests' ? this.period() || undefined : undefined,
      mine: this.key() === 'requests' && this.requestTab() === 'mine' ? 1 : undefined,
    };
    if (this.key() === 'requests') {
      this.api.get('/summaries').subscribe({ next: (data) => this.counts.set(data) });
    }
    this.api.list(path, filters).subscribe({
      next: (data) => {
        const items = (data['items'] as Record<string, unknown>[]) || data.items || [];
        this.rows.set(items);
        this.total.set(data.total ?? items.length);
        if (data.counts) {
          this.candidateCounts.set(data.counts);
          if (this.key() === 'candidates') this.pipelineState.setCounts(data.counts);
        }
        this.loading.set(false);
      },
      error: () => {
        this.error.set('The recruitment records could not be loaded.');
        this.loading.set(false);
      },
    });
  }

  protected columns(): string[] {
    const row = this.rows()[0];
    if (!row) return [];
    return Object.keys(row).slice(0, 8);
  }

  protected cell(row: Record<string, unknown>, column: string): string {
    const value = row[column];
    return value == null ? '' : String(value);
  }

  protected options(field: Field): { id: number; name: string }[] {
    return field.source ? this.lookups()[field.source] || [] : [];
  }

  protected lookupRows(source: string): Record<string, unknown>[] {
    return (this.lookups()[source] || []) as unknown as Record<string, unknown>[];
  }

  protected requestDesignations(): Record<string, unknown>[] {
    const departmentId = Number(this.form()['departmentId'] || 0);
    const rows = this.lookupRows('designations');
    if (!departmentId) return rows;
    const matched = rows.filter((row) => row['departmentId'] == null || Number(row['departmentId']) === departmentId);
    return matched.length ? matched : rows;
  }

  protected requestPages(): number[] {
    const count = Math.max(1, Math.ceil(this.total() / this.requestPageSize));
    return Array.from({ length: count }, (_, index) => index + 1);
  }

  protected readonly candidatePageSize = 10;
  protected readonly candidateTabs = [
    ['all', 'All Candidates', 'allCount'],
    ['new', 'New', 'newCount'],
    ['screening', 'Screening', 'screeningCount'],
    ['shortlisted', 'Shortlisted', 'shortlistedCount'],
    ['interview', 'Interview', 'interviewCount'],
    ['selected', 'Selected', 'selectedCount'],
    ['offer', 'Offer', 'offerCount'],
    ['hired', 'Hired', 'hiredCount'],
    ['rejected', 'Rejected', 'rejectedCount'],
  ] as const;

  protected candidateCount(key: string): number {
    return Number(this.candidateCounts()[key] || 0);
  }

  protected setCandidateTab(tab: string): void {
    this.pipelineState.listStatus.set(tab);
    this.applyCandidateStatus(tab);
    const current = this.route.snapshot.queryParamMap.get('status') || 'all';
    if (current === tab) return;
    void this.router.navigate([], {
      relativeTo: this.route,
      queryParams: { status: tab === 'all' ? null : tab },
      queryParamsHandling: 'merge',
    });
  }

  private candidateStatusFromRoute(pipelineStage?: unknown): string {
    const fromMenu = this.pipelineState.listStatus();
    const fromUrl = this.route.snapshot.queryParamMap.get('status') || '';
    const raw = pipelineStage === 'selection' ? 'selected' : (fromUrl || fromMenu || 'all');
    return this.knownCandidateStatus(raw);
  }

  private knownCandidateStatus(raw: string): string {
    const known = ['all', 'new', 'screening', 'shortlisted', 'interview', 'selected', 'offer', 'hired', 'rejected'];
    return known.includes(raw) ? raw : 'all';
  }

  private applyCandidateStatus(raw: string): void {
    if (this.route.snapshot.data['section'] !== 'candidates' && this.key() !== 'candidates') return;
    const tab = this.knownCandidateStatus(raw);
    const drawer = tab === 'screening' ? 'screening' : tab === 'interview' ? 'interview' : tab === 'selected' ? 'selection' : tab === 'offer' ? 'offer' : null;
    if (drawer && this.viewedCandidate()) this.candidateDrawerTab.set(drawer);
    if (tab === this.candidateTab()) {
      this.revealCandidateTab();
      return;
    }
    this.candidateTab.set(tab);
    this.pipelineState.listStatus.set(tab);
    this.requestPage.set(1);
    this.reload();
    this.revealCandidateTab();
  }

  private revealCandidateTab(): void {
    queueMicrotask(() => {
      document.querySelector('.candidate-tabs button.active')?.scrollIntoView({ inline: 'center', block: 'nearest' });
    });
  }

  protected applyCandidateFilters(): void {
    this.requestPage.set(1);
    this.reload();
  }

  protected candidatePages(): number[] {
    const count = Math.max(1, Math.ceil(this.total() / this.candidatePageSize));
    return Array.from({ length: count }, (_, index) => index + 1);
  }

  protected initials(name: unknown): string {
    const parts = String(name || '').trim().split(/\s+/).filter(Boolean).slice(0, 2);
    return parts.map((part) => part[0]?.toUpperCase() || '').join('') || '?';
  }

  protected candidateDate(value: unknown): string {
    const text = String(value || '').slice(0, 10);
    if (!text) return '—';
    const date = new Date(`${text}T00:00:00`);
    if (Number.isNaN(date.getTime())) return text;
    return date.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
  }

  protected candidateDateTime(value: unknown): string {
    const date = new Date(String(value || '').replace(' ', 'T'));
    if (Number.isNaN(date.getTime())) return this.candidateDate(value);
    return date.toLocaleString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', hour: 'numeric', minute: '2-digit' });
  }

  protected openCandidate(row: Record<string, unknown>): void {
    const fresh = this.viewedCandidate()?.['id'] !== row['id'];
    this.viewedCandidate.set(row);
    const routedTab = this.routePipelineTab();
    if (fresh) {
      this.candidateProfile.set(null);
      this.candidateDrawerTab.set(routedTab ?? 'screening');
      this.screenDecision.set('Shortlisted');
      this.screenNotes.set('');
      this.screenChecks.set({ experience: 'review', skills: 'review', education: 'review', location: 'review', notice: 'review' });
      this.scheduleOpen.set(false);
      this.cancelOpen.set(false);
      this.cancelReason.set('');
      this.selectedInterviewId.set(null);
      this.feedbackForm.set({ recommendation: 'Next Round' });
      this.formNote.set('');
      this.selectionNote.set('');
      this.selectionDecision.set('Selected');
      this.selectionRemarks.set('');
      this.selectionManagerNote.set('');
      this.offerForm.set({ ctcType: 'Annual' });
      this.offerNote.set('');
      this.interviewForm.set({ mode: 'In person' });
    }
    this.error.set('');
    this.api.get(`/candidates/${row['id']}`).subscribe({
      next: (profile) => {
        this.candidateProfile.set(profile);
        const cards = Array.isArray(profile['roundCards']) ? profile['roundCards'] as Record<string, unknown>[] : [];
        const pending = cards.find((card) => card['workflowStatus'] === 'Completed – Feedback Pending' && card['interviewId']);
        const chosen = pending || cards.find((card) => card['interviewId']);
        if (chosen) this.applyEvaluation(chosen);
        const screening = profile['screening'] as Record<string, unknown> | null;
        const application = Array.isArray(profile['applications']) ? profile['applications'][0] as Record<string, unknown> : null;
        const applicationStatus = String(application?.['status'] || '').toLowerCase();
        const offerStatus = String((Array.isArray(profile['offers']) ? (profile['offers'] as Record<string, unknown>[])[0]?.['status'] : '') || '');
        const person = profile['candidate'];
        if (person && typeof person === 'object') {
          this.viewedCandidate.update((current) => ({ ...(current || {}), ...(person as Record<string, unknown>) }));
        }
        this.pipelineState.setCandidate(Number(row['id']), applicationStatus, offerStatus);
        const selections = Array.isArray(profile['selections']) ? profile['selections'] as Record<string, unknown>[] : [];
        if (selections[0]) {
          const decision = String(selections[0]['decision'] || 'Selected');
          this.selectionDecision.set(decision === 'Hold' ? 'Hold' : decision);
          this.selectionRemarks.set(String(selections[0]['remarks'] || ''));
        }
        if (fresh) {
          const routed = this.routePipelineTab();
          if (routed) this.candidateDrawerTab.set(routed);
          else if (applicationStatus.includes('offer')) this.showCandidateTab('offer');
          else if (applicationStatus.includes('select')) this.showCandidateTab('selection');
          else if (screening) this.showCandidateTab('interview');
        }
        this.applyStoredOffer(profile);
        if (!screening) return;
        const decision = String(screening['decision'] || '');
        if (decision === 'Rejected' || decision === 'On Hold' || decision === 'Shortlisted') this.screenDecision.set(decision);
        if (decision === 'Moved to Interview') this.screenDecision.set('Shortlisted');
        this.screenNotes.set(String(screening['notes'] || screening['rejectionReason'] || ''));
        const mark = (value: unknown) => (value === true || value === 1 || value === '1' ? 'met' : 'gap');
        this.screenChecks.set({
          experience: mark(screening['experienceMatch']),
          skills: mark(screening['technicalMatch']),
          education: mark(screening['qualificationMatch']),
          location: mark(screening['locationFit']),
          notice: mark(screening['noticeFit']),
        });
      },
      error: () => this.error.set('The candidate profile could not be loaded.'),
    });
  }

  protected closeCandidate(): void {
    this.viewedCandidate.set(null);
    this.candidateProfile.set(null);
    this.pipelineState.setCandidate(null);
  }

  protected showCandidateTab(tab: 'profile' | 'screening' | 'interview' | 'selection' | 'offer' | 'notes'): void {
    this.candidateDrawerTab.set(tab);
    if (this.route.snapshot.data['section'] !== 'candidates') return;
    const current = this.route.snapshot.queryParamMap.get('tab') || '';
    if (current === tab) return;
    const id = this.viewedCandidate()?.['id'];
    void this.router.navigate([], {
      relativeTo: this.route,
      queryParams: { tab, ...(id ? { candidateId: id } : {}) },
      queryParamsHandling: 'merge',
      replaceUrl: true,
    });
  }

  private routePipelineTab(): 'screening' | 'interview' | 'selection' | 'offer' | null {
    const tab = this.route.snapshot.queryParamMap.get('tab');
    if (tab === 'screening' || tab === 'interview' || tab === 'selection' || tab === 'offer') return tab;
    const stage = this.route.snapshot.data['pipelineStage'];
    const section = this.route.snapshot.data['section'];
    if (stage === 'selection') return 'selection';
    if (section === 'screening') return 'screening';
    if (section === 'interviews') return 'interview';
    if (section === 'offers') return 'offer';
    return null;
  }

  private openCandidateFromRoute(): void {
    const tab = this.routePipelineTab();
    if (tab) this.candidateDrawerTab.set(tab);
    const id = Number(this.route.snapshot.queryParamMap.get('candidateId') || 0);
    if (!id) return;
    if (Number(this.viewedCandidate()?.['id']) !== id) this.openCandidate({ id });
  }

  protected profileList(key: string): Record<string, unknown>[] {
    const value = this.candidateProfile()?.[key];
    return Array.isArray(value) ? value as Record<string, unknown>[] : [];
  }

  protected profilePerson(): Record<string, unknown> {
    const person = this.candidateProfile()?.['candidate'];
    return person && typeof person === 'object' ? person as Record<string, unknown> : this.viewedCandidate() || {};
  }

  protected screenRemark(field: string): string {
    const value = this.profilePerson()[field];
    return value == null || value === '' ? '—' : String(value);
  }

  protected setScreenCheck(key: string, value: string): void {
    this.screenChecks.update((checks) => ({ ...checks, [key]: value }));
  }

  protected readonly canScreenCandidate = computed(() => this.auth.hasPermission('hr.candidate.screen.manage'));

  protected screeningRecord(): Record<string, unknown> | null {
    const value = this.candidateProfile()?.['screening'];
    return value && typeof value === 'object' ? value as Record<string, unknown> : null;
  }

  protected screeningStillOpen(): boolean {
    const status = String(this.currentApplication()['status'] || this.viewedCandidate()?.['status'] || '').toLowerCase();
    return !status || status === 'applied' || status === 'new' || status === 'new application' || status === 'screening' || status.includes('under screening');
  }

  protected screeningLocked(): boolean {
    return !!this.screeningRecord() || !this.screeningStillOpen();
  }

  protected canEditScreening(): boolean {
    return this.canScreenCandidate() && this.screeningStillOpen() && !this.screeningRecord();
  }

  protected screeningLockMessage(): string {
    const decision = String(this.screeningRecord()?.['decision'] || '');
    if (decision === 'Rejected') {
      return 'Screening is complete. This candidate was rejected, and the original checklist, decision and remarks stay as submitted.';
    }
    return 'Screening is complete and this candidate has moved ahead. The checklist, decision and remarks below are the original record.';
  }
  protected readonly canScheduleInterview = computed(() => this.auth.hasPermission('hr.interview.manage'));
  protected readonly canSubmitFeedback = computed(() => this.auth.hasAnyPermission(['hr.interview.feedback', 'hr.interview.manage']));

  protected parseList(value: unknown): Record<string, unknown>[] {
    if (Array.isArray(value)) return value as Record<string, unknown>[];
    if (typeof value !== 'string' || !value.trim()) return [];
    try {
      const parsed = JSON.parse(value) as unknown;
      return Array.isArray(parsed) ? parsed as Record<string, unknown>[] : [];
    } catch {
      return [];
    }
  }

  protected activeInterview(): Record<string, unknown> | null {
    const rows = this.profileList('interviews');
    const id = this.selectedInterviewId();
    return rows.find((row) => Number(row['id']) === id) || rows[0] || null;
  }

  protected pipelineIndex(): number {
    const status = String(this.currentApplication()['status'] || this.viewedCandidate()?.['status'] || '').toLowerCase();
    if (status.includes('onboard') || status.includes('join') || status.includes('hired')) return 5;
    if (status.includes('offer') || status.includes('pre-joining')) return 4;
    if (status.includes('select')) return 3;
    if (status.includes('interview')) return 2;
    if (status.includes('shortlist')) return 1;
    return 0;
  }

  protected canProceedToSelection(): boolean {
    if (!this.auth.hasPermission('hr.selection.manage')) return false;
    const hr = this.roundCards().find((card) => card['code'] === 'HR');
    if (!hr || hr['workflowStatus'] !== 'Selected') return false;
    const status = String(this.viewedCandidate()?.['status'] || '').toLowerCase();
    return !status.includes('select') && !status.includes('offer') && !status.includes('join') && !status.includes('hired') && !status.includes('onboard');
  }

  protected proceedToSelection(): void {
    this.selectionNote.set('');
    this.showCandidateTab('selection');
  }

  protected readonly offerBusy = signal(false);

  protected proceedToOffer(): void {
    const application = this.currentApplication();
    this.selectionNote.set('');
    if (!this.hodApproved()) {
      this.selectionNote.set('The head of department must approve the selection before an offer.');
      return;
    }
    if (!application['id']) {
      this.selectionNote.set('This candidate is not linked to a job opening.');
      return;
    }
    this.offerBusy.set(true);
    this.api.post(`/applications/${application['id']}/offer`, {}, true).subscribe({
      next: () => {
        this.offerBusy.set(false);
        const row = this.viewedCandidate();
        if (row) this.viewedCandidate.set({ ...row, status: 'Offer' });
        this.candidateProfile.update((profile) => {
          if (!profile) return profile;
          const applications = this.profileList('applications').map((item, index) => index === 0 ? { ...item, status: 'Offer' } : item);
          return { ...profile, applications };
        });
        this.showCandidateTab('offer');
        this.offerNote.set('');
        if (row) this.openCandidate({ ...row, status: 'Offer' });
      },
      error: (err) => {
        this.offerBusy.set(false);
        this.selectionNote.set(err?.error?.detail || 'The candidate could not be moved to offer.');
      },
    });
  }

  protected offerReady(): boolean {
    const status = String(this.currentApplication()['status'] || this.viewedCandidate()?.['status'] || '').toLowerCase();
    return status.includes('offer') || this.profileList('offers').length > 0;
  }

  protected canManageOffer(): boolean {
    return this.auth.hasPermission('hr.offer.manage');
  }

  protected canEditOffer(): boolean {
    if (!this.auth.hasPermission('hr.offer.manage') || !this.hodApproved() || !this.offerReady()) return false;
    return this.offerPhase() === 'draft' || this.offerPhase() === 'rejected';
  }

  protected offerPhase(): 'draft' | 'pending' | 'approved' | 'sent' | 'accepted' | 'rejected' | 'other' {
    const status = String(this.offerForm()['status'] || '');
    if (!status || status === 'Draft' || status === 'Negotiation') return 'draft';
    if (status === 'Pending Approval' || status === 'On Hold') return 'pending';
    if (status === 'Approved') return 'approved';
    if (status === 'Sent' || status === 'Released') return 'sent';
    if (status === 'Accepted') return 'accepted';
    if (status === 'Rejected' || status === 'Sent Back') return 'rejected';
    return 'other';
  }

  protected offerStatusLabel(): string {
    const status = String(this.offerForm()['status'] || '');
    if (status === 'Pending Approval') return 'Awaiting approval';
    if (status === 'Sent Back') return 'Sent back';
    return status || 'Draft';
  }

  protected offerStatusDetail(): string {
    const form = this.offerForm();
    const phase = this.offerPhase();
    if (phase === 'pending') {
      const name = String(form['pendingApprover'] || 'the configured approver');
      const level = form['pendingLevel'] ? ` at level ${form['pendingLevel']}` : '';
      return `${this.offerStatusLabel()}. Waiting for ${name}${level}.`;
    }
    if (phase === 'approved') return 'Every configured approval level has approved this offer.';
    if (phase === 'rejected') return String(form['rejectionReason'] || 'The approver did not record a reason.');
    if (phase === 'sent') return 'This offer has been sent to the candidate.';
    if (phase === 'accepted') return 'The candidate has accepted this offer.';
    return '';
  }

  protected patchOffer(key: string, value: unknown): void {
    this.offerForm.update((form) => ({ ...form, [key]: value }));
  }

  protected offerEmploymentTypes(): string[] {
    const current = String(this.offerForm()['employmentType'] || '');
    return current && !this.employeeTypes.includes(current as typeof this.employeeTypes[number]) ? [current, ...this.employeeTypes] : [...this.employeeTypes];
  }

  protected offerNoticeOptions(): number[] {
    const current = Number(this.offerForm()['noticeDays']);
    return current && !this.noticeChoices.includes(current) ? [current, ...this.noticeChoices] : [...this.noticeChoices];
  }

  protected offerDesignations(): Record<string, unknown>[] {
    const departmentId = this.currentApplication()['departmentId'];
    const rows = this.lookupRows('designations');
    const matched = rows.filter((row) => String(row['departmentId']) === String(departmentId));
    return matched.length ? matched : rows;
  }

  protected offerAnnual(): number {
    const text = String(this.offerForm()['annualCtc'] ?? '').trim().toLowerCase().replace(/,/g, '').replace(/\s+/g, '');
    const lac = text.match(/^(\d+(?:\.\d+)?)(?:lacs?|lakhs?|lpa|l)$/);
    const raw = lac ? Number(lac[1]) * 100000 : Number(text);
    if (!Number.isFinite(raw) || raw <= 0) return 0;
    return this.offerForm()['ctcType'] === 'Monthly' ? raw * 12 : raw;
  }

  protected formatInr(value: number): string {
    if (!value) return '—';
    return `₹ ${value.toLocaleString('en-IN')}`;
  }

  protected offerTermsLength(): number {
    return String(this.offerForm()['terms'] || '').length;
  }

  protected offerNoticeLabel(): string {
    const days = this.offerForm()['noticeDays'];
    return days ? `${days} Days` : '—';
  }

  private applyStoredOffer(profile: Record<string, unknown>): void {
    const offers = Array.isArray(profile['offers']) ? profile['offers'] as Record<string, unknown>[] : [];
    const offer = offers[0];
    const application = Array.isArray(profile['applications']) ? profile['applications'][0] as Record<string, unknown> : {};
    const person = profile['candidate'] && typeof profile['candidate'] === 'object' ? profile['candidate'] as Record<string, unknown> : {};
    const notice = Number(String(person['noticePeriod'] || '').replace(/\D/g, ''));
    const asId = (value: unknown) => {
      const id = Number(value);
      return Number.isFinite(id) && id > 0 ? id : '';
    };
    const base = {
      ctcType: 'Annual',
      employmentType: application['employmentType'] || '',
      designationId: asId(application['designationId']),
      reportingManagerEmployeeId: asId(application['hiringManagerEmployeeId']),
      noticeDays: notice || '',
    };
    if (!offer) {
      this.offerForm.set({ ...base, id: null, annualCtc: '', joiningDate: '', validUntil: '', terms: '', status: '', offerNo: '' });
      return;
    }
    this.offerForm.set({
      ...base,
      id: offer['id'],
      annualCtc: offer['annualCtc'] ?? '',
      joiningDate: String(offer['joiningDate'] || '').slice(0, 10),
      validUntil: String(offer['validUntil'] || '').slice(0, 10),
      noticeDays: asId(offer['noticeDays']) || base.noticeDays,
      employmentType: offer['employmentType'] || base.employmentType,
      designationId: asId(offer['designationId']) || base.designationId,
      reportingManagerEmployeeId: asId(offer['reportingManagerEmployeeId']) || base.reportingManagerEmployeeId,
      terms: offer['terms'] || '',
      status: offer['status'] || '',
      offerNo: offer['offerNo'] || '',
      pendingApprover: offer['pendingApprover'] || '',
      pendingLevel: offer['pendingLevel'] || '',
      rejectionReason: offer['rejectionReason'] || '',
    });
  }

  protected saveOffer(then?: 'preview' | 'submit'): void {
    if (!this.canEditOffer()) {
      this.offerNote.set('This offer can no longer be changed.');
      return;
    }
    const application = this.currentApplication();
    const form = this.offerForm();
    const annual = this.offerAnnual();
    const missing = [
      !form['designationId'] ? 'designation' : '',
      !annual ? 'offer CTC (for example 400000 or 4 lacs)' : '',
      !form['joiningDate'] ? 'joining date' : '',
      !form['validUntil'] ? 'offer validity' : '',
      !form['employmentType'] ? 'employment type' : '',
      !form['reportingManagerEmployeeId'] ? 'reporting manager' : '',
    ].filter(Boolean);
    if (!application['id'] || missing.length) {
      this.offerNote.set(missing.length ? `Enter ${missing.join(', ')}.` : 'This candidate is not linked to a job opening.');
      return;
    }
    const id = Number(form['id'] || 0) || undefined;
    this.offerNote.set('');
    this.offerBusy.set(true);
    this.api.save('/offers', {
      applicationId: application['id'],
      selectionId: this.latestSelection()?.['id'] || null,
      designationId: form['designationId'],
      employmentType: form['employmentType'],
      annualCtc: annual,
      noticeDays: form['noticeDays'] || null,
      reportingManagerEmployeeId: form['reportingManagerEmployeeId'],
      joiningDate: form['joiningDate'],
      validUntil: form['validUntil'],
      terms: String(form['terms'] || '').slice(0, 500) || null,
      jobTitle: application['jobTitle'],
    }, id, true).subscribe({
      next: (saved) => {
        const offerId = Number(saved['id'] || id);
        this.offerForm.update((current) => ({ ...current, id: offerId, status: 'Draft' }));
        this.offerBusy.set(false);
        if (then === 'preview') {
          this.openOfferLetter(offerId);
          return;
        }
        if (then === 'submit') {
          this.submitOffer(offerId);
          return;
        }
        this.offerNote.set('Draft saved.');
        const row = this.viewedCandidate();
        if (row) this.openCandidate(row);
      },
      error: (err) => {
        this.offerBusy.set(false);
        this.offerNote.set(err?.error?.detail || 'The offer could not be saved.');
      },
    });
  }

  protected previewOffer(): void {
    const id = Number(this.offerForm()['id'] || 0);
    if (this.offerPhase() === 'draft' && this.canEditOffer()) {
      this.saveOffer('preview');
      return;
    }
    if (!id) {
      this.offerNote.set('Save the offer before previewing the letter.');
      return;
    }
    this.openOfferLetter(id);
  }

  protected submitForApproval(): void {
    this.saveOffer('submit');
  }

  protected sendOffer(): void {
    const id = Number(this.offerForm()['id'] || 0);
    if (this.offerPhase() !== 'approved' || !id) {
      this.offerNote.set('Send the offer only after every approval level has approved it.');
      return;
    }
    this.releaseOffer(id);
  }

  protected viewSentOffer(): void {
    const id = Number(this.offerForm()['id'] || 0);
    if (!id) return;
    this.openOfferLetter(id);
  }

  protected proceedToOnboarding(): void {
    this.router.navigate(['/hr/recruitment/onboarding']);
  }

  private submitOffer(offerId: number): void {
    this.offerBusy.set(true);
    this.api.post(`/offers/${offerId}/submit`, {}, true).subscribe({
      next: () => {
        this.offerBusy.set(false);
        this.offerNote.set('Submitted for approval. It can be sent to the candidate after approval.');
        const row = this.viewedCandidate();
        if (row) this.openCandidate(row);
      },
      error: (err) => {
        this.offerBusy.set(false);
        this.offerNote.set(err?.error?.detail || 'The offer could not be submitted. Add an offer approver in Recruitment Configuration first.');
      },
    });
  }

  private releaseOffer(offerId: number): void {
    this.offerBusy.set(true);
    this.api.post(`/offers/${offerId}/release`, {}, true).subscribe({
      next: () => {
        this.offerBusy.set(false);
        this.offerNote.set('Offer sent to the candidate.');
        const row = this.viewedCandidate();
        if (row) this.openCandidate(row);
      },
      error: (err) => {
        this.offerBusy.set(false);
        this.offerNote.set(err?.error?.detail || 'The offer could not be sent.');
      },
    });
  }

  private openOfferLetter(offerId: number): void {
    this.api.offerLetter(offerId).subscribe({
      next: (blob) => {
        const url = URL.createObjectURL(blob);
        const opened = window.open(url, '_blank');
        if (!opened) {
          const link = document.createElement('a');
          link.href = url;
          link.download = `${this.offerForm()['offerNo'] || 'Offer-Letter'}.pdf`;
          link.click();
        }
        this.offerNote.set('Offer letter is ready.');
        setTimeout(() => URL.revokeObjectURL(url), 60_000);
      },
      error: () => this.offerNote.set('The offer letter could not be opened. Confirm you can view salary.'),
    });
  }

  private openOfferFromRoute(): void {
    const params = this.route.snapshot.queryParamMap;
    const applicationId = Number(params.get('applicationId') || 0);
    if (!applicationId) return;
    const offerId = Number(params.get('offerId') || 0);
    const form: Record<string, unknown> = {
      applicationId,
      candidateId: Number(params.get('candidateId') || 0) || null,
      requisitionId: Number(params.get('requisitionId') || 0) || null,
      selectionId: Number(params.get('selectionId') || 0) || null,
    };
    if (offerId) form['id'] = offerId;
    this.form.set(form);
    this.formOpen.set(true);
    this.error.set(offerId ? 'An offer already exists for this application. Revise that offer instead of creating another.' : '');
  }

  protected currentApplication(): Record<string, unknown> {
    return this.profileList('applications')[0] || {};
  }

  protected latestSelection(): Record<string, unknown> | null {
    return this.profileList('selections')[0] || null;
  }

  protected hodAction(): string {
    return String(this.latestSelection()?.['hodAction'] || '');
  }

  protected hodDecided(): boolean {
    return ['Approved', 'Rejected', 'Returned', 'Hold'].includes(this.hodAction());
  }

  protected hodApproved(): boolean {
    return this.hodAction() === 'Approved';
  }

  protected hodStatusLabel(): string {
    const action = this.hodAction();
    if (action === 'Approved') return 'Approved';
    if (action === 'Rejected') return 'Rejected';
    if (action === 'Returned') return 'Returned to HR';
    if (action === 'Hold') return 'On Hold';
    return 'Pending';
  }

  protected hodChipClass(): string {
    const action = this.hodAction();
    if (action === 'Approved') return 'chip chip-approved';
    if (action === 'Rejected' || action === 'Returned') return 'chip chip-rejected';
    if (action === 'Hold') return 'chip chip-hold';
    return 'chip chip-pending';
  }

  protected selectionReady(): boolean {
    const hr = this.roundCards().find((card) => card['code'] === 'HR');
    if (hr?.['workflowStatus'] === 'Selected') return true;
    const status = String(this.viewedCandidate()?.['status'] || this.currentApplication()['status'] || '').toLowerCase();
    return status.includes('select') || status.includes('offer');
  }

  protected hrFeedback(): Record<string, unknown> | undefined {
    return this.feedbackRows().find((row) => String(row['roundName'] || '').toLowerCase().includes('hr'));
  }

  protected experienceLabel(): string {
    const value = String(this.profilePerson()['totalExperience'] || '').trim();
    if (!value) return '—';
    return /year/i.test(value) ? value : `${value} Years`;
  }

  protected overallRating(): string {
    const values = this.feedbackRows().flatMap((row) => this.scoreValues(row['scores']));
    if (!values.length) return '—';
    const average = values.reduce((sum, value) => sum + value, 0) / values.length;
    return average.toFixed(1);
  }

  protected overallRecommendation(): string {
    const recommendation = String(this.hrFeedback()?.['recommendation'] || '');
    if (recommendation === 'Selected') return 'Recommended for Hiring';
    if (recommendation === 'Rejected') return 'Not recommended';
    if (recommendation === 'Hold') return 'On hold';
    return this.recommendationLabel(recommendation);
  }

  protected ratingNumber(scores: unknown): number {
    const values = this.scoreValues(scores);
    if (!values.length) return 0;
    return Math.round(values.reduce((sum, value) => sum + value, 0) / values.length);
  }

  private scoreValues(scores: unknown): number[] {
    const parsed = typeof scores === 'string' ? this.parseScores(scores) : (scores && typeof scores === 'object' ? scores as Record<string, unknown> : {});
    return Object.values(parsed).map(Number).filter((value) => !Number.isNaN(value) && value > 0);
  }

  protected saveSelectionDraft(): void {
    if (this.latestSelection()) return;
    this.selectionNote.set('Draft kept on this form. Submit for approval to record the decision.');
  }

  protected submitSelection(): void {
    if (this.latestSelection()) return;
    const application = this.currentApplication();
    const remarks = this.selectionRemarks().trim();
    this.selectionNote.set('');
    if (!application['id']) {
      this.selectionNote.set('This candidate is not linked to a job opening.');
      return;
    }
    if (!remarks) {
      this.selectionNote.set('Enter the remarks.');
      return;
    }
    const managerNote = this.selectionManagerNote().trim();
    const decision = this.selectionDecision() === 'Hold' ? 'Hold' : this.selectionDecision();
    this.api.post('/selection', {
      applicationId: application['id'],
      decision,
      remarks: managerNote ? `${remarks} ${managerNote}` : remarks,
    }, true).subscribe({
      next: () => {
        const row = this.viewedCandidate();
        const status = decision === 'Rejected' ? 'Rejected' : decision === 'Hold' ? 'On Hold' : 'Pending Selection';
        const updated = row ? { ...row, status } : null;
        if (updated) this.viewedCandidate.set(updated);
        const profile = this.candidateProfile();
        if (profile) {
          const saved = {
            decision,
            remarks,
            createdAt: new Date().toISOString().slice(0, 19).replace('T', ' '),
          };
          this.candidateProfile.set({ ...profile, selections: [saved, ...this.profileList('selections')] });
        }
        this.selectionManagerNote.set('');
        this.selectionNote.set('Submitted for approval.');
        this.showCandidateTab('selection');
        this.reload();
        if (updated) this.openCandidate(updated);
      },
      error: (err) => this.selectionNote.set(err?.error?.detail || 'The selection could not be submitted.'),
    });
  }

  protected roundCards(): Record<string, unknown>[] {
    const cards = this.profileList('roundCards');
    return cards.length ? cards : [];
  }

  protected interviewForRound(roundId: unknown): Record<string, unknown> | null {
    const rows = this.profileList('interviews').filter((item) => String(item['roundId']) === String(roundId) && item['status'] !== 'Cancelled');
    return rows.length ? rows[rows.length - 1] : null;
  }

  protected scheduleRound(card: Record<string, unknown>): void {
    if (!card?.['canSchedule']) return;
    this.interviewForm.set({ mode: 'In person', roundId: card['roundId'], roundTitle: card['title'] });
    this.scheduleOpen.set(true);
    this.cancelOpen.set(false);
  }

  protected readonly decisionValue = signal('Next Round');

  protected shownDecision(card: Record<string, unknown>): string {
    const value = this.decisionValue();
    if (card['code'] === 'HR' && value === 'Next Round') return 'Selected';
    if (card['code'] === 'TECH' && value === 'Selected') return 'Next Round';
    return value;
  }

  protected recordDecision(card: Record<string, unknown>): void {
    if (!card['interviewId']) return;
    this.api.post(`/interviews/${card['interviewId']}/decision`, { decision: this.shownDecision(card) }).subscribe({
      next: () => {
        const row = this.viewedCandidate();
        this.reload();
        if (row) this.openCandidate(row);
      },
      error: (err) => this.error.set(err?.error?.detail || 'The round decision could not be saved.'),
    });
  }

  protected evaluationSelected(card: Record<string, unknown>): boolean {
    return Number(card['interviewId']) === this.selectedInterviewId();
  }

  protected feedbackLocked(): boolean {
    return this.feedbackForm()['locked'] === true;
  }

  protected evaluationTitle(): string {
    const card = this.roundCards().find((item) => this.evaluationSelected(item));
    if (!card) return 'Interview evaluation';
    return `Interview evaluation · ${card['title']}`;
  }

  protected applyEvaluation(card: Record<string, unknown>): void {
    const id = Number(card['interviewId']);
    if (!id) return;
    this.selectedInterviewId.set(id);
    this.formNote.set('');
    const interview = this.profileList('interviews').find((item) => Number(item['id']) === id);
    const feedback = interview ? this.parseList(interview['feedback'])[0] : undefined;
    if (!feedback) {
      this.feedbackForm.set({ recommendation: 'Next Round' });
      return;
    }
    const scores = typeof feedback['scores'] === 'string'
      ? this.parseScores(feedback['scores'])
      : (feedback['scores'] && typeof feedback['scores'] === 'object' ? feedback['scores'] as Record<string, unknown> : {});
    this.feedbackForm.set({
      recommendation: feedback['recommendation'] || 'Pending',
      strengths: feedback['strengths'] || '',
      improvements: feedback['improvements'] || feedback['comments'] || '',
      technical: scores['technical'],
      communication: scores['communication'],
      problemSolving: scores['problemSolving'],
      experience: scores['experience'],
      confidence: scores['confidence'],
      locked: true,
    });
  }

  protected roundState(roundId: unknown): { status: string; when: string } {
    const match = this.profileList('interviews').find((row) => String(row['roundId']) === String(roundId));
    if (!match) return { status: 'Pending', when: '' };
    const when = `${this.candidateDate(match['interviewDate'])}, ${this.clock(match['startTime'])}`;
    return { status: String(match['status'] || 'Scheduled'), when };
  }

  protected clock(value: unknown): string {
    const text = String(value || '').slice(0, 5);
    const [hourText, minuteText] = text.split(':');
    const hour = Number(hourText);
    const minute = Number(minuteText);
    if (Number.isNaN(hour) || Number.isNaN(minute)) return text || '—';
    const suffix = hour >= 12 ? 'PM' : 'AM';
    return `${hour % 12 || 12}:${String(minute).padStart(2, '0')} ${suffix}`;
  }

  protected scoreValue(key: string): number {
    return Number(this.feedbackForm()[key] || 0);
  }

  protected setScore(key: string, value: number): void {
    if (this.feedbackLocked()) return;
    this.feedbackForm.update((form) => ({ ...form, [key]: value }));
  }

  protected patchFeedback(key: string, value: unknown): void {
    this.feedbackForm.update((form) => ({ ...form, [key]: value }));
  }

  protected feedbackRows(): Record<string, unknown>[] {
    return this.profileList('interviews').flatMap((interview) => this.parseList(interview['feedback']).map((item) => ({
      ...item,
      roundName: interview['roundName'] || 'Interview',
      interviewerName: item['interviewerName'] || item['interviewer_name'],
      submittedAt: item['submittedAt'] || item['submitted_at'],
    })));
  }

  protected ratingText(scores: unknown): string {
    const values = this.scoreValues(scores);
    if (!values.length) return '—';
    const average = values.reduce((sum, value) => sum + value, 0) / values.length;
    return `${average.toFixed(0)}/5`;
  }

  private parseScores(value: string): Record<string, unknown> {
    try {
      const parsed = JSON.parse(value) as unknown;
      return parsed && typeof parsed === 'object' ? parsed as Record<string, unknown> : {};
    } catch {
      return {};
    }
  }

  protected recommendationLabel(value: unknown): string {
    const key = String(value || '');
    if (key === 'Next Round') return 'Recommend';
    if (key === 'Hold') return 'Hold';
    if (key === 'Rejected') return 'Not recommended';
    return key || '—';
  }

  protected saveScreening(): void {
    if (!this.canEditScreening()) {
      this.error.set('Screening can be changed only while the candidate is still in screening.');
      return;
    }
    const application = this.profileList('applications')[0];
    const notes = this.screenNotes().trim();
    if (!application) {
      this.error.set('This candidate is not linked to a job opening.');
      return;
    }
    if (!notes) {
      this.error.set('Enter the screening remarks.');
      return;
    }
    const checks = this.screenChecks();
    const met = (key: string) => checks[key] === 'met';
    this.api.post('/screening', {
      applicationId: application['id'],
      decision: this.screenDecision(),
      notes,
      rejectionReason: this.screenDecision() === 'Rejected' ? notes : null,
      experienceMatch: met('experience'),
      technicalMatch: met('skills'),
      qualificationMatch: met('education'),
      locationFit: met('location'),
      noticeFit: met('notice'),
    }).subscribe({
      next: () => {
        const row = this.viewedCandidate();
        this.showCandidateTab('interview');
        this.reload();
        if (row) this.openCandidate(row);
      },
      error: (err) => this.error.set(err?.error?.detail || 'The screening decision could not be saved.'),
    });
  }

  protected patchInterview(key: string, value: unknown): void {
    this.interviewForm.update((form) => ({ ...form, [key]: value }));
  }

  protected editInterview(interviewId?: unknown): void {
    if (interviewId != null) this.selectedInterviewId.set(Number(interviewId));
    const interview = this.profileList('interviews').find((item) => Number(item['id']) === Number(interviewId ?? this.selectedInterviewId())) || this.activeInterview();
    if (!interview) return;
    this.interviewForm.set({
      id: interview['id'],
      roundId: interview['roundId'],
      roundTitle: this.roundCards().find((card) => String(card['roundId']) === String(interview['roundId']))?.['title'] || interview['roundName'],
      interviewDate: String(interview['interviewDate'] || '').slice(0, 10),
      startTime: String(interview['startTime'] || '').slice(0, 5),
      endTime: String(interview['endTime'] || '').slice(0, 5),
      mode: interview['mode'] || 'In person',
      placeOrLink: interview['placeOrLink'] || '',
      instructions: interview['instructions'] || '',
      interviewerIds: this.parseList(interview['panel']).map((person) => person['id']),
    });
    this.scheduleOpen.set(true);
    this.cancelOpen.set(false);
  }

  protected saveInterview(): void {
    const application = this.profileList('applications')[0];
    const form = this.interviewForm();
    const interviewers = form['interviewerIds'];
    if (!application) {
      this.error.set('This candidate is not linked to a job opening.');
      return;
    }
    if (!form['interviewDate'] || !form['startTime'] || !form['endTime'] || !Array.isArray(interviewers) || interviewers.length === 0) {
      this.error.set('Date, start, end and at least one interviewer are required.');
      return;
    }
    const body = {
      applicationId: application['id'],
      roundId: form['roundId'] || null,
      interviewDate: form['interviewDate'],
      startTime: form['startTime'],
      endTime: form['endTime'],
      mode: form['mode'] || 'In person',
      placeOrLink: form['placeOrLink'] || null,
      instructions: form['instructions'] || null,
      interviewerIds: interviewers,
    };
    const id = typeof form['id'] === 'number' ? form['id'] : undefined;
    const request = id ? this.api.save('/interviews', body, id) : this.api.post('/interviews', body);
    request.subscribe({
      next: () => {
        this.scheduleOpen.set(false);
        const row = this.viewedCandidate();
        this.reload();
        if (row) this.openCandidate(row);
      },
      error: (err) => this.error.set(err?.error?.detail || 'The interview could not be saved.'),
    });
  }

  protected beginCancel(interviewId: unknown): void {
    this.selectedInterviewId.set(Number(interviewId));
    this.cancelReason.set('');
    this.cancelOpen.set(true);
    this.error.set('');
  }

  protected markInterview(status: 'In Progress' | 'Completed' | 'Cancelled', interviewId?: unknown): void {
    const id = Number(interviewId ?? this.activeInterview()?.['id']);
    if (!id) return;
    this.selectedInterviewId.set(id);
    if (status === 'Cancelled' && !this.cancelReason().trim()) {
      this.cancelOpen.set(true);
      this.error.set('Record why the interview was cancelled.');
      return;
    }
    this.api.post(`/interviews/${id}/status`, { status, comments: this.cancelReason() }).subscribe({
      next: () => {
        this.cancelOpen.set(false);
        this.cancelReason.set('');
        const row = this.viewedCandidate();
        this.reload();
        if (row) this.openCandidate(row);
      },
      error: (err) => this.error.set(err?.error?.detail || 'The interview status could not be updated.'),
    });
  }

  protected submitFeedback(): void {
    const interviewId = this.selectedInterviewId();
    const form = this.feedbackForm();
    this.formNote.set('');
    if (!interviewId) {
      this.formNote.set('Choose the interview round before submitting feedback.');
      return;
    }
    if (form['locked'] === true) {
      this.formNote.set('Submitted feedback cannot be edited.');
      return;
    }
    const scores = {
      technical: Number(form['technical'] || 0),
      communication: Number(form['communication'] || 0),
      problemSolving: Number(form['problemSolving'] || 0),
      experience: Number(form['experience'] || 0),
      confidence: Number(form['confidence'] || 0),
    };
    if (Object.values(scores).some((value) => value < 1)) {
      this.formNote.set('Rate each criterion.');
      return;
    }
    if (!String(form['strengths'] || '').trim()) {
      this.formNote.set('Enter the strengths.');
      return;
    }
    this.api.post('/feedback', {
      interviewId,
      scores,
      recommendation: 'Pending',
      strengths: form['strengths'],
      improvements: form['improvements'] || null,
      comments: form['improvements'] || null,
      submit: true,
    }, true).subscribe({
      next: () => {
        this.formNote.set('');
        this.feedbackForm.set({ recommendation: 'Next Round' });
        const row = this.viewedCandidate();
        if (row) this.openCandidate(row);
      },
      error: (err) => this.formNote.set(err?.error?.detail || 'Only an assigned interviewer or HR Admin can submit this feedback.'),
    });
  }

  protected downloadCandidateFile(documentId: unknown, fileName: unknown): void {
    this.api.downloadDocument(Number(documentId)).subscribe({
      next: (blob) => {
        const url = URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = String(fileName || 'document');
        link.click();
        URL.revokeObjectURL(url);
      },
      error: () => this.error.set('The document could not be downloaded.'),
    });
  }

  protected showRequestPage(page: number): void {
    this.requestPage.set(page);
    this.reload();
  }

  protected setRequestTab(tab: 'all' | 'mine'): void {
    this.requestTab.set(tab);
    this.requestPage.set(1);
    this.reload();
  }

  protected applyRequestFilters(): void {
    this.requestPage.set(1);
    this.reload();
  }

  protected readonly canCreateRequest = computed(() => this.auth.hasPermission('hr.manpower.request.manage'));

  protected departmentLocked(): boolean {
    return this.requestAccess().managerLocked && this.lookupRows('requestDepartments').length <= 1;
  }

  protected managerLocked(): boolean {
    return this.requestAccess().managerLocked;
  }

  protected requestBlocked(): boolean {
    return this.requestAccess().managerLocked && this.lookupRows('requestDepartments').length === 0;
  }

  protected canSubmit(row: Record<string, unknown>): boolean {
    const user = this.auth.user();
    return !!user
      && row['createdByUserId'] === user.id
      && (row['status'] === 'Draft' || row['status'] === 'Sent Back')
      && this.auth.hasPermission('hr.recruitment.submit');
  }

  protected requestText(row: Record<string, unknown>, key: string): string {
    const value = row[key];
    return value == null ? '' : String(value);
  }

  protected requestDate(row: Record<string, unknown>, key: string): string {
    return this.requestText(row, key).slice(0, 10);
  }

  protected approvers(row: Record<string, unknown>): Record<string, unknown>[] {
    const value = row['approvers'];
    if (Array.isArray(value)) return value as Record<string, unknown>[];
    if (typeof value !== 'string' || !value.trim()) return [];
    try {
      const parsed = JSON.parse(value) as unknown;
      return Array.isArray(parsed) ? parsed as Record<string, unknown>[] : [];
    } catch {
      return [];
    }
  }

  protected statusLabel(status: string): string {
    return status === 'Pending Approval' ? 'Pending' : status;
  }

  protected candidateStatusLabel(status: string): string {
    const key = status.trim().toLowerCase();
    if (key === 'applied' || key === 'new' || key === 'new application') return 'New Application';
    if (key.includes('interview')) return 'In Interview';
    return status;
  }

  protected priorityClass(priority: string): string {
    const key = priority.toLowerCase();
    if (key === 'high' || key === 'critical') return 'chip chip-high';
    if (key === 'low') return 'chip chip-low';
    return 'chip chip-medium';
  }

  protected statusClass(status: string): string {
    const key = status.toLowerCase();
    if (key.includes('reject')) return 'chip chip-rejected';
    if (key.includes('hold')) return 'chip chip-hold';
    if (key.startsWith('completed') || key.includes('feedback submitted') || key.includes('selected')) return 'chip chip-approved';
    if (key.includes('progress') || key === 'scheduled' || key.includes('resched')) return 'chip chip-submitted';
    if (key.includes('not scheduled') || key.includes('pending') || key.includes('sent back')) return 'chip chip-pending';
    if (key.includes('approv')) return 'chip chip-approved';
    return 'chip chip-draft';
  }

  protected fieldVisible(field: Field): boolean {
    const approvalField = field.key === 'action' || field.key === 'comments';
    if (this.deciding()) return approvalField;
    if (approvalField) return false;
    return field.key !== 'replacementEmployeeId' || this.form()['requestType'] === 'Replacement';
  }

  protected choiceLabel(choice: string): string {
    const labels: Record<string, string> = {
      Approved: 'Approve',
      Rejected: 'Reject',
      'Sent Back': 'Send Back',
      'On Hold': 'Hold',
    };
    return labels[choice] || choice;
  }

  protected selectedRequisition(): Record<string, unknown> | undefined {
    const id = this.form()['requisitionId'];
    return this.lookupRows('openRequisitions').find((row) => row['id'] === id);
  }

  protected salaryText(row: Record<string, unknown> | undefined): string {
    if (!row || (row['salaryMin'] == null && row['salaryMax'] == null)) return '';
    const money = (value: unknown) => new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 }).format(Number(value));
    if (row['salaryMin'] != null && row['salaryMax'] != null) return `${money(row['salaryMin'])} – ${money(row['salaryMax'])} (CTC)`;
    return `${money(row['salaryMin'] ?? row['salaryMax'])} (CTC)`;
  }

  protected patch(key: string, value: unknown): void {
    this.form.update((form) => {
      const next = { ...form, [key]: value };
      if (key === 'requestType' && value !== 'Replacement') next['replacementEmployeeId'] = null;
      if (key === 'requisitionId' && this.key() === 'postings') {
        const requisition = this.lookupRows('openRequisitions').find((row) => row['id'] === value);
        if (requisition) {
          next['title'] = requisition['jobTitle'];
          next['description'] = requisition['jobDescription'] || '';
          next['recruiterEmployeeId'] = requisition['recruiterEmployeeId'];
        }
      }
      if (key === 'requestId' && this.key() === 'requisitions') {
        const request = this.lookupRows('approvedRequests').find((row) => row['id'] === value);
        if (request) {
          next['departmentId'] = request['departmentId'];
          next['designationId'] = request['designationId'];
          next['branchId'] = request['branchId'];
          next['hiringManagerEmployeeId'] = request['managerEmployeeId'];
          next['employmentType'] = request['employmentType'];
          next['vacancies'] = request['positions'];
          next['jobTitle'] = request['jobTitle'];
        }
      }
      return next;
    });
  }

  private readonly pickedDates = new Map<string, Date>();

  private joiningText(): string | null {
    const value = this.joiningDate;
    if (!value || Number.isNaN(value.getTime())) return null;
    const month = String(value.getMonth() + 1).padStart(2, '0');
    const day = String(value.getDate()).padStart(2, '0');
    return `${value.getFullYear()}-${month}-${day}`;
  }

  protected isoDay(value: Date | null): string | null {
    if (!value || Number.isNaN(value.getTime())) return null;
    const month = String(value.getMonth() + 1).padStart(2, '0');
    const day = String(value.getDate()).padStart(2, '0');
    return `${value.getFullYear()}-${month}-${day}`;
  }

  protected asDate(value: unknown): Date | null {
    if (value instanceof Date && !Number.isNaN(value.getTime())) return value;
    if (typeof value !== 'string' || !value.trim()) return null;
    const day = value.slice(0, 10);
    const cached = this.pickedDates.get(day);
    if (cached) return cached;
    const parsed = new Date(`${day}T00:00:00`);
    if (Number.isNaN(parsed.getTime())) return null;
    this.pickedDates.set(day, parsed);
    return parsed;
  }

  protected patchDate(key: string, value: Date | null): void {
    if (!value || Number.isNaN(value.getTime())) {
      if (this.form()[key] != null) this.patch(key, null);
      return;
    }
    const month = String(value.getMonth() + 1).padStart(2, '0');
    const day = String(value.getDate()).padStart(2, '0');
    const next = `${value.getFullYear()}-${month}-${day}`;
    this.pickedDates.set(next, value);
    if (this.form()[key] === next) return;
    this.patch(key, next);
  }

  protected readonly canManagePosting = computed(() => this.auth.hasPermission('hr.job_posting.manage'));

  protected editPosting(row: Record<string, unknown>): void {
    const close = row['applicationClose'];
    this.form.set({
      id: row['id'],
      requisitionId: row['requisitionId'],
      title: row['title'],
      audience: row['audience'] || 'Internal',
      openDate: String(row['applicationStart'] || '').slice(0, 10),
      closeDate: close ? String(close).slice(0, 10) : null,
      status: row['status'] || 'Draft',
      description: row['description'] || '',
      recruiterEmployeeId: row['recruiterEmployeeId'],
    });
    this.error.set('');
    this.formOpen.set(true);
  }

  protected publishPosting(row: Record<string, unknown>): void {
    const close = row['applicationClose'];
    this.api.save(this.section().path, {
      requisitionId: row['requisitionId'],
      title: row['title'],
      audience: row['audience'] || 'Internal',
      openDate: String(row['applicationStart'] || '').slice(0, 10),
      closeDate: close ? String(close).slice(0, 10) : null,
      description: row['description'] || '',
      recruiterEmployeeId: row['recruiterEmployeeId'],
      status: 'Published',
    }, Number(row['id'])).subscribe({
      next: () => this.reload(),
      error: (err) => this.error.set(err?.error?.detail || 'The posting could not be published.'),
    });
  }

  protected act(action: BoardAction, row: Record<string, unknown>): void {
    if (action.kind === 'profile') {
      this.api.get(`/candidates/${row['id']}`).subscribe({
        next: (data) => this.detail.set(JSON.stringify(data, null, 2)),
        error: () => this.error.set('The candidate profile could not be loaded.'),
      });
      return;
    }
    if (action.kind === 'tasks') {
      this.api.list(`/onboarding/${row['id']}/tasks`).subscribe({
        next: (data) => this.detail.set(JSON.stringify(data, null, 2)),
        error: () => this.error.set('The onboarding tasks could not be loaded.'),
      });
      return;
    }
    if (action.kind === 'feedback') {
      this.form.update((form) => ({ ...form, interviewId: row['id'] }));
      this.detail.set(`Feedback will be saved against interview ${row['id']}.`);
      return;
    }
    if (action.kind === 'submit') {
      this.api.post(`/requests/${row['id']}/submit`, {}).subscribe({
        next: () => this.reload(),
        error: (err) => this.error.set(err?.error?.detail || 'The request could not be submitted. Add an approver in Recruitment Configuration first.'),
      });
    }
  }

  protected lookupName(source: string, id: unknown): string {
    const row = this.lookupRows(source).find((item) => String(item['id']) === String(id));
    return row ? String(row['name']) : '—';
  }

  protected setCandidateFile(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0] ?? null;
    if (file && file.size > 8 * 1024 * 1024) {
      this.error.set('The file must be 8 MB or smaller.');
      input.value = '';
      this.candidateFile = null;
      return;
    }
    this.candidateFile = file;
  }

  protected setCandidatePhoto(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0] ?? null;
    if (file && file.size > 2 * 1024 * 1024) {
      this.error.set('The photo must be 2 MB or smaller.');
      input.value = '';
      this.candidatePhoto = null;
      return;
    }
    this.candidatePhoto = file;
  }

  protected nextCandidateStep(): void {
    if (this.candidateStep() === 0 && !this.candidatePersonalReady()) return;
    this.error.set('');
    this.candidateStep.update((step) => Math.min(step + 1, 5));
  }

  protected saveCandidate(draft: boolean): void {
    if (!this.candidatePersonalReady()) {
      this.candidateStep.set(0);
      return;
    }
    const form = this.form();
    const body: Record<string, unknown> = {
      fullName: String(form['name'] || '').trim(),
      email: form['email'],
      mobile: form['mobile'],
      alternateContact: form['alternateContact'] || null,
      dateOfBirth: form['dateOfBirth'] || null,
      gender: form['gender'],
      maritalStatus: form['maritalStatus'] || null,
      currentLocation: form['currentLocation'] || null,
      preferredLocation: form['preferredLocation'] || null,
      sourceId: form['sourceId'],
      qualification: form['qualification'] || null,
      institution: form['institution'] || null,
      totalExperience: form['totalExperience'] || null,
      relevantExperience: form['relevantExperience'] || null,
      currentEmployer: form['currentEmployer'] || null,
      currentDesignation: form['currentDesignation'] || null,
      noticePeriod: form['noticePeriod'] || null,
      skills: form['skills'] || null,
      availabilityDate: form['availabilityDate'] || null,
      expectedCtc: form['expectedCtc'] || null,
      remarks: form['remarks'] || null,
      status: draft ? 'Draft' : 'Applied',
    };
    this.error.set('');
    this.api.save(this.section().path, body).subscribe({
      next: (saved) => {
        const id = Number(saved['id']);
        const finish = () => {
          this.candidateFile = null;
          this.candidatePhoto = null;
          this.form.set({});
          this.formOpen.set(false);
          this.candidateStep.set(0);
          this.reload();
        };
        const uploadThen = (file: File | null, done: () => void) => {
          if (!file || !id) {
            done();
            return;
          }
          this.api.uploadDocument(id, file).subscribe({
            next: () => done(),
            error: () => {
              this.error.set('The candidate was saved, but a file could not be uploaded.');
              done();
            },
          });
        };
        const afterFiles = () => uploadThen(this.candidatePhoto, () => uploadThen(this.candidateFile, finish));
        if (!draft && form['requisitionId'] && id) {
          this.api.post('/applications', {
            candidateId: id,
            requisitionId: form['requisitionId'],
            sourceId: form['sourceId'],
          }).subscribe({
            next: () => afterFiles(),
            error: (err) => {
              this.error.set(err?.error?.detail || 'The candidate was saved, but the job application could not be created.');
              afterFiles();
            },
          });
          return;
        }
        afterFiles();
      },
      error: (err) => this.error.set(err?.error?.detail || 'The candidate could not be saved.'),
    });
  }

  private candidatePersonalReady(): boolean {
    const form = this.form();
    const name = String(form['name'] || '').trim();
    const email = String(form['email'] || '').trim();
    const mobile = String(form['mobile'] || '').trim();
    if (!name || !email || !mobile || !form['gender'] || !form['sourceId'] || !form['requisitionId']) {
      this.error.set('Full name, email, mobile, gender, source and job opening are required.');
      return false;
    }
    if (!email.includes('@') || !email.includes('.')) {
      this.error.set('Enter a valid email address.');
      return false;
    }
    return true;
  }

  protected save(): void {
    const body = { ...this.form() };
    const key = this.key();
    this.error.set('');
    if (key === 'configuration') {
      const path = body['code'] ? '/configuration/sources' : '/configuration/approvals';
      this.api.post(path, body).subscribe({
        next: () => {
          this.form.set({});
          this.formOpen.set(false);
          this.api.lookups().subscribe((data) => {
            const rules = (data['approvalRules'] as { id: number; name: string }[]) || [];
            this.lookups.update((current) => ({ ...current, approvalRules: rules }));
            this.rows.set(rules);
          });
        },
        error: (err) => this.error.set(err?.error?.detail || 'The configuration could not be saved.'),
      });
      return;
    }
    if (key === 'prejoining' && body['id']) {
      this.api.post(`/prejoining/${body['id']}`, body).subscribe({
        next: () => { this.formOpen.set(false); this.reload(); },
        error: (err) => this.error.set(err?.error?.detail || 'Pre-joining could not be updated.'),
      });
      return;
    }
    if (key === 'offers' && body['decision']) {
      this.api.post('/selection', body).subscribe({
        next: () => { this.formOpen.set(false); this.reload(); },
        error: (err) => this.error.set(err?.error?.detail || 'The selection could not be saved.'),
      });
      return;
    }
    if (key === 'onboarding' && body['onboardingId']) {
      const payload = {
        ...body,
        confirmHiringManager: String(body['confirmHiringManager'] || '').toLowerCase() === 'yes',
      };
      this.api.post('/convert', payload).subscribe({
        next: (data) => {
          this.detail.set(JSON.stringify(data, null, 2));
          this.reload();
        },
        error: (err) => this.error.set(err?.error?.detail || 'The employee could not be created.'),
      });
      return;
    }
    if (key === 'interviews' && body['recommendation']) {
      this.api.post('/feedback', body).subscribe({
        next: () => { this.formOpen.set(false); this.reload(); },
        error: (err) => this.error.set(err?.error?.detail || 'Feedback could not be saved.'),
      });
      return;
    }
    if (this.deciding()) {
      const action = String(body['action'] || '');
      const comments = String(body['comments'] || '').trim();
      if (!action) {
        this.error.set('Select a decision.');
        return;
      }
      if ((action === 'Rejected' || action === 'Sent Back') && !comments) {
        this.error.set('A comment is required to reject or send back.');
        return;
      }
      this.api.post(`/requests/${body['id']}/decide`, { action, comments }).subscribe({
        next: () => {
          this.deciding.set(false);
          this.formOpen.set(false);
          this.reload();
        },
        error: (err) => this.error.set(err?.error?.detail || 'The decision could not be saved.'),
      });
      return;
    }
    if (this.key() === 'requests') {
      if (this.requestBlocked()) {
        this.error.set('No department is assigned to you. Ask an administrator to assign a department before creating a manpower request.');
        return;
      }
      body['requiredJoining'] = this.joiningText();
      const positions = Number(body['positions']);
      if (!Number.isInteger(positions) || positions < 1) {
        this.error.set('Positions must be a positive whole number.');
        return;
      }
      if (!body['departmentId'] || !body['requestingManagerId'] || !body['branchId'] || !body['designationId']) {
        this.error.set('Department, requesting manager, branch and designation are required.');
        return;
      }
      if (!body['requiredJoining']) {
        this.error.set('Select the required joining date.');
        return;
      }
      if (!String(body['justification'] || '').trim()) {
        this.error.set('Enter the justification.');
        return;
      }
      if (body['requestType'] === 'Replacement' && !body['replacementEmployeeId']) {
        this.error.set('Select the employee being replaced.');
        return;
      }
    }
    if (key === 'candidates' && body['name'] && !body['fullName']) body['fullName'] = body['name'];
    if (body['requestingManagerId']) body['managerEmployeeId'] = body['requestingManagerId'];
    if (body['requiredJoining']) body['joiningDate'] = body['requiredJoining'];
    if (body['requestType'] !== 'Replacement') body['replacementEmployeeId'] = null;
    delete body['action'];
    delete body['comments'];
    const id = typeof body['id'] === 'number' ? body['id'] : undefined;
    this.api.save(this.section().path, body, id).subscribe({
      next: () => {
        this.form.set({});
        this.formOpen.set(false);
        this.reload();
      },
      error: (err) => this.error.set(err?.error?.detail || 'The record could not be saved.'),
    });
  }

  protected exportReport(): void {
    const code = this.status() || REPORTS[0];
    this.api.export(code).subscribe({
      next: (blob) => {
        const url = URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = `${code}.xlsx`;
        link.click();
        URL.revokeObjectURL(url);
      },
      error: () => this.error.set('The report could not be exported.'),
    });
  }
}
