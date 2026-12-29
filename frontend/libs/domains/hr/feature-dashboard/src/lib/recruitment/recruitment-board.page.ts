import { NgTemplateOutlet } from '@angular/common';
import { HttpErrorResponse, HttpEventType } from '@angular/common/http';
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
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { AuthStore } from '@trishul/core-auth';
import { NavPipelineState } from '@trishul/core-layout';
import { EMPLOYEE_TYPES, RecruitmentApi } from '@trishul/hr-data-access';
import { OnboardingPage } from './onboarding.page';
import { PrejoiningPanel } from './prejoining-panel.component';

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
      note: 'Resume upload is optional. Duplicate email or mobile is blocked unless you confirm it.',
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
  imports: [FormsModule, NgTemplateOutlet, RouterLink, MatButtonModule, MatDatepickerModule, MatFormFieldModule, MatIconModule, MatInputModule, MatMenuModule, MatProgressBar, MatSelectModule, OnboardingPage, PrejoiningPanel],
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
  protected readonly loading = signal(['requisitions', 'requests'].includes(String(this.route.snapshot.data['section'] || '')));
  protected readonly lookupsLoading = signal(true);
  protected readonly saving = signal(false);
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
  protected readonly candidateDetailLoading = signal(false);
  private candidateRequest = 0;
  protected readonly candidateDrawerTab = signal<'profile' | 'screening' | 'interview' | 'selection' | 'offer' | 'notes' | 'prejoining' | 'onboarding'>('profile');
  private preferPrejoining = false;
  private tabChosen = false;
  protected readonly employeeTypes = EMPLOYEE_TYPES;
  protected readonly noticeChoices = [15, 30, 45, 60, 90];
  protected readonly offerForm = signal<Record<string, unknown>>({ ctcType: 'Annual' });
  protected readonly offerNote = signal('');
  protected readonly offerError = signal('');
  protected readonly offerMissing = signal<string[]>([]);
  protected readonly screenDecision = signal('Shortlisted');
  protected readonly holdReason = signal('');
  protected readonly laterHoldRemarks = signal('');
  protected readonly showHoldForm = signal(false);
  protected readonly holdReasons = ['Candidate requested more time', 'Awaiting documents', 'Position on hold', 'Hiring freeze', 'Other'];
  protected readonly screeningBusy = signal(false);
  protected readonly candidateSaving = signal(false);
  protected readonly resumeOpen = signal(false);
  protected readonly resumeBusy = signal(false);
  protected readonly resumeRemarks = signal('');
  protected readonly resumeStage = signal('');
  protected readonly resumeCandidateId = signal(0);
  protected readonly holdHistoryOpen = signal(false);
  protected readonly holdHistory = signal<Record<string, unknown>[]>([]);
  protected readonly holdGap = signal<Record<string, unknown> | null>(null);
  protected readonly repairOpen = signal(false);
  protected readonly repairBusy = signal(false);
  protected readonly repairStage = signal('');
  protected readonly repairReason = signal('');
  protected readonly repairRemarks = signal('');
  protected readonly repairStages = [
    ['Screening', 'Screening'],
    ['Shortlisted', 'Shortlisted / Interview'],
    ['Moved to Interview', 'Interview'],
    ['Pending Selection', 'Selection'],
    ['Offer', 'Offer'],
    ['Pre-Joining', 'Pre-Joining'],
    ['Onboarding', 'Onboarding'],
  ] as const;
  protected readonly rejectConfirm = signal(false);
  protected readonly notice = signal('');
  protected readonly screenNotes = signal('');
  protected readonly screenChecks = signal<Record<string, string>>({
    experience: 'review', skills: 'review', education: 'review', location: 'review', notice: 'review',
  });
  protected readonly scheduleOpen = signal(false);
  protected readonly interviewSaving = signal(false);
  protected readonly cancelOpen = signal(false);
  protected readonly cancelReason = signal('');
  protected readonly selectedInterviewId = signal<number | null>(null);
  protected readonly selectedRoundId = signal<number | null>(null);
  private interviewScroll = 0;
  protected readonly interviewForm = signal<Record<string, unknown>>({});
  protected readonly feedbackForm = signal<Record<string, unknown>>({ recommendation: 'Next Round' });
  protected readonly formNote = signal('');
  protected readonly selectionNote = signal('');
  protected readonly selectionNoteError = signal(false);
  protected readonly selectionBusy = signal(false);
  protected readonly selectionDecision = signal('Selected');
  protected readonly selectionRemarks = signal('');
  protected readonly hodRemarks = signal('');
  protected readonly selectionManagerNote = signal('');
  protected readonly scoreKeys = [
    ['technical', 'Technical knowledge'],
    ['communication', 'Communication skills'],
    ['problemSolving', 'Problem solving'],
    ['experience', 'Relevant experience'],
    ['confidence', 'Confidence'],
  ] as const;
  protected readonly pipeline = ['Application', 'Screening', 'Interview', 'Selection', 'Offer', 'Pre-Joining', 'Onboarding'];
  private readonly roadmapTabs = ['profile', 'screening', 'interview', 'selection', 'offer', 'prejoining', 'onboarding'] as const;
  protected readonly onboardingPreview = signal<Record<string, unknown> | null>(null);
  protected readonly onboardingNote = signal('');
  protected readonly prejoiningConfirmed = signal(false);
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
  protected readonly resumeParsing = signal(false);
  protected readonly resumeProgress = signal(0);
  protected readonly resumeNote = signal('');
  protected readonly resumeMarks = signal<Record<string, boolean>>({});
  protected readonly candidateSteps = ['Personal Details', 'Education', 'Experience', 'Additional Info', 'Documents', 'Review & Save'];
  protected readonly qualificationOptions = ['10th', '12th', 'ITI', 'Diploma', 'Graduation', 'Post Graduation', 'B.Tech / B.E.', 'M.Tech / M.E.', 'MBA', 'MCA', 'PhD'];
  protected readonly requestPage = signal(1);
  protected readonly requestPageSize = 5;
  protected readonly period = signal('');
  protected readonly total = signal(0);
  protected readonly requestStatuses = ['Draft', 'Pending Approval', 'Approved', 'Rejected', 'Sent Back', 'On Hold'];
  protected joiningDate: Date | null = null;
  protected readonly counts = signal<Record<string, unknown>>({});
  protected readonly lookups = signal<Record<string, { id: number; name: string; status?: string }[]>>({});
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
        this.lookupsLoading.set(false);
        if (this.key() === 'configuration') this.rows.set(mapped['approvalRules'] || []);
      },
      error: () => {
        this.lookupsLoading.set(false);
        this.error.set('Recruitment lookups could not be loaded.');
      },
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
      this.clearResumeState();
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

  protected options(field: Field): { id: number; name: string; status?: string }[] {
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

  protected stageAction(row: Record<string, unknown>): { label: string; route: string; inDrawer?: boolean } | null {
    const status = this.requestText(row, 'status').trim().toLowerCase();
    if (!Number(row['id'] || 0) || status === 'draft' || status === 'on hold' || status.includes('reject')) return null;
    const allow = (...codes: string[]) => this.auth.hasAnyPermission(codes);
    if (status === 'pre-joining' || status === 'prejoining') {
      return allow('hr.prejoining.view', 'hr.prejoining.manage', 'hr.background.view', 'hr.background.manage')
        ? { label: 'Open Pre-Joining', route: '', inDrawer: true } : null;
    }
    if (status === 'onboarding' || status === 'joined' || status === 'hired') {
      return allow('hr.onboarding.view', 'hr.onboarding.manage')
        ? { label: 'Open Onboarding', route: '/hr/recruitment/onboarding' } : null;
    }
    if (status.includes('offer')) {
      return allow('hr.offer.view', 'hr.offer.manage', 'hr.recruitment.approve')
        ? { label: 'Open Offer', route: '/hr/recruitment/offers' } : null;
    }
    if (status.includes('select')) {
      return allow('hr.candidate.view', 'hr.candidate.manage', 'hr.selection.view', 'hr.selection.manage')
        ? { label: 'Open Selection', route: '/hr/recruitment/selection' } : null;
    }
    if (status.includes('interview') || status.includes('shortlist')) {
      return allow('hr.interview.view', 'hr.interview.manage', 'hr.interview.feedback')
        ? { label: 'Open Interview', route: '/hr/recruitment/interviews' } : null;
    }
    if (status.includes('screen')) {
      return allow('hr.candidate.screen.view', 'hr.candidate.screen.manage', 'hr.candidate.view', 'hr.candidate.manage')
        ? { label: 'Open Screening', route: '/hr/recruitment/screening' } : null;
    }
    return null;
  }

  protected isPrejoiningStatus(row: Record<string, unknown>): boolean {
    const status = this.requestText(row, 'status').trim().toLowerCase();
    return status === 'pre-joining' || status === 'prejoining';
  }

  protected openPrejoining(row: Record<string, unknown>): void {
    this.preferPrejoining = true;
    this.openCandidate(row);
    if (this.route.snapshot.data['section'] !== 'candidates') return;
    void this.router.navigate([], {
      relativeTo: this.route,
      queryParams: { tab: 'prejoining', candidateId: row['id'] },
      queryParamsHandling: 'merge',
      replaceUrl: true,
    });
  }

  protected openCandidate(row: Record<string, unknown>): void {
    const stayOnPrejoining = this.preferPrejoining;
    this.preferPrejoining = false;
    const fresh = Number(this.viewedCandidate()?.['id']) !== Number(row['id']);
    this.viewedCandidate.set(row);
    if (fresh) this.tabChosen = false;
    if (!this.tabChosen && (stayOnPrejoining || (fresh && this.stageTab(String(row['status'] || row['overallStatus'] || '')) === 'prejoining'))) {
      this.candidateDrawerTab.set('prejoining');
    }
    if (fresh) {
      this.candidateProfile.set(null);
      this.applyOpenedStage = !this.tabChosen;
      this.showHoldForm.set(false);
      if (!this.tabChosen) this.candidateDrawerTab.set(this.stageTab(String(row['status'] || row['overallStatus'] || '')));
      this.holdGap.set(null);
      this.repairOpen.set(false);
      this.resumeOpen.set(false);
      this.resumeRemarks.set('');
      this.screenDecision.set('Shortlisted');
      this.holdReason.set('');
      this.rejectConfirm.set(false);
      this.notice.set('');
      this.screenNotes.set('');
      this.screenChecks.set({ experience: 'review', skills: 'review', education: 'review', location: 'review', notice: 'review' });
      this.scheduleOpen.set(false);
      this.cancelOpen.set(false);
      this.cancelReason.set('');
      this.selectedInterviewId.set(null);
      this.selectedRoundId.set(null);
      this.interviewScroll = 0;
      this.feedbackForm.set({ recommendation: 'Next Round' });
      this.formNote.set('');
      this.showSelectionNote('');
      this.selectionDecision.set('Selected');
      this.selectionRemarks.set('');
      this.selectionManagerNote.set('');
      this.offerForm.set({ ctcType: 'Annual' });
      this.clearOfferFeedback();
      this.interviewForm.set({ mode: 'In person' });
    }
    this.error.set('');
    if (!fresh) this.rememberInterviewScroll();
    const request = ++this.candidateRequest;
    this.candidateDetailLoading.set(true);
    this.api.get(`/candidates/${row['id']}`).subscribe({
      next: (profile) => {
        if (request !== this.candidateRequest) return;
        this.candidateProfile.set(profile);
        this.candidateDetailLoading.set(false);
        const cards = Array.isArray(profile['roundCards']) ? profile['roundCards'] as Record<string, unknown>[] : [];
        this.restoreInterviewSelection(cards);
        if (!fresh) this.restoreInterviewScroll();
        const screening = profile['screening'] as Record<string, unknown> | null;
        const application = Array.isArray(profile['applications']) ? profile['applications'][0] as Record<string, unknown> : null;
        const applicationStatus = String(application?.['status'] || '').toLowerCase();
        const offerStatus = String((Array.isArray(profile['offers']) ? (profile['offers'] as Record<string, unknown>[])[0]?.['status'] : '') || '');
        const person = profile['candidate'];
        if (person && typeof person === 'object') {
          this.viewedCandidate.update((current) => ({ ...(current || {}), ...(person as Record<string, unknown>) }));
        }
        const overall = String(application?.['status'] || (person as Record<string, unknown> | undefined)?.['overallStatus'] || '').toLowerCase();
        const rejected = overall === 'rejected';
        const held = overall === 'on hold';
        if (person && typeof person === 'object') {
          this.viewedCandidate.update((current) => ({ ...(current || {}), overallStatus: (person as Record<string, unknown>)['overallStatus'] }));
        }
        const stage = this.stageTab(String(application?.['status'] || overall));
        if (this.tabChosen) {
          this.applyOpenedStage = false;
        } else if (stayOnPrejoining || stage === 'prejoining') {
          this.applyOpenedStage = false;
          this.candidateDrawerTab.set('prejoining');
        } else if (this.applyOpenedStage) {
          this.applyOpenedStage = false;
          this.candidateDrawerTab.set(rejected || held ? 'profile' : this.stageTab(String(application?.['status'] || overall)));
        } else if ((rejected || held) && ['interview', 'selection', 'offer'].includes(this.candidateDrawerTab())) {
          this.scheduleOpen.set(false);
          this.candidateDrawerTab.set('profile');
        }
        const gap = profile['holdGap'];
        if (gap && typeof gap === 'object') {
          const record = gap as Record<string, unknown>;
          this.holdGap.set(record);
          this.repairStage.set(String(record['previousStatus'] || ''));
          this.repairReason.set(String(record['holdReason'] || ''));
          this.repairRemarks.set(String(record['holdRemarks'] || ''));
        } else {
          this.holdGap.set(null);
        }
        this.pipelineState.setCandidate(Number(row['id']), applicationStatus, offerStatus);
        const selections = Array.isArray(profile['selections']) ? profile['selections'] as Record<string, unknown>[] : [];
        if (selections[0]) {
          const decision = String(selections[0]['decision'] || '');
          this.selectionDecision.set(decision === 'Selected' || decision === 'Rejected' || decision === 'Hold' ? decision : '');
          this.selectionRemarks.set(String(selections[0]['remarks'] || ''));
        }
        this.applyStoredOffer(profile);
        if (!screening) return;
        const decision = String(screening['decision'] || '');
        if (decision === 'On Hold' && !held) this.screenDecision.set('Shortlisted');
        else if (decision === 'Rejected' || decision === 'On Hold' || decision === 'Shortlisted') this.screenDecision.set(decision);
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
      error: () => {
        if (request !== this.candidateRequest) return;
        this.candidateDetailLoading.set(false);
        this.error.set('The candidate profile could not be loaded.');
      },
    });
  }

  protected continueCandidate(row: Record<string, unknown>): void {
    this.api.get(`/candidates/${row['id']}`).subscribe({
      next: (profile) => {
        const person = (profile['candidate'] as Record<string, unknown>) || {};
        const application = Array.isArray(profile['applications']) ? profile['applications'][0] as Record<string, unknown> : null;
        const documents = Array.isArray(profile['documents']) ? profile['documents'] as Record<string, unknown>[] : [];
        this.form.set({
          id: person['id'],
          name: person['fullName'] || '',
          email: person['email'] || '',
          mobile: person['mobile'] || '',
          alternateContact: person['alternateContact'] || '',
          dateOfBirth: person['dateOfBirth'] || '',
          gender: person['gender'] || '',
          maritalStatus: person['maritalStatus'] || '',
          currentLocation: person['currentLocation'] || '',
          preferredLocation: person['preferredLocation'] || '',
          sourceId: person['sourceId'] || '',
          requisitionId: application?.['requisitionId'] || '',
          remarks: person['remarks'] || '',
          ...this.educationFields('qualification', String(person['qualification'] || '')),
          ...this.educationFields('institution', String(person['institution'] || '')),
          totalExperience: person['totalExperience'] || '',
          relevantExperience: person['relevantExperience'] || '',
          currentEmployer: person['currentEmployer'] || '',
          currentDesignation: person['currentDesignation'] || '',
          noticePeriod: person['noticePeriod'] || '',
          skills: person['skills'] || '',
          availabilityDate: person['availabilityDate'] || '',
          expectedCtc: person['expectedCtc'] || '',
          documents,
        });
        this.candidateFile = null;
        this.candidatePhoto = null;
        this.clearResumeState();
        this.candidateStep.set(0);
        this.error.set('');
        this.formOpen.set(true);
      },
      error: () => this.error.set('The candidate draft could not be opened.'),
    });
  }

  protected closeCandidate(): void {
    this.candidateRequest += 1;
    this.candidateDetailLoading.set(false);
    this.viewedCandidate.set(null);
    this.candidateProfile.set(null);
    this.pipelineState.setCandidate(null);
  }

  protected showCandidateTab(tab: 'profile' | 'screening' | 'interview' | 'selection' | 'offer' | 'notes' | 'prejoining' | 'onboarding'): void {
    this.tabChosen = true;
    this.applyOpenedStage = false;
    if (tab === 'onboarding') this.loadOnboarding();
    if ((this.candidateRejected() || this.screeningStopped()) && (tab === 'interview' || tab === 'selection' || tab === 'offer' || tab === 'prejoining' || tab === 'onboarding')) {
      this.scheduleOpen.set(false);
      this.candidateDrawerTab.set(this.screeningStopped() ? 'screening' : 'profile');
      return;
    }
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

  private applyOpenedStage = false;

  private stageTab(status: string): 'profile' | 'screening' | 'interview' | 'selection' | 'offer' | 'prejoining' | 'onboarding' {
    const key = status.trim().toLowerCase();
    if (!key || key === 'draft' || key === 'rejected' || key === 'on hold' || key.includes('new')) return 'profile';
    if (key === 'onboarding' || key === 'joined' || key === 'hired') return 'onboarding';
    if (key === 'pre-joining' || key === 'prejoining') return 'prejoining';
    if (key === 'screening' || key.includes('under screening')) return 'screening';
    if (key.includes('shortlist') || key.includes('interview')) return 'interview';
    if (key.includes('select')) return 'selection';
    if (key.includes('offer')) return 'offer';
    return 'profile';
  }

  private openCandidateFromRoute(): void {
    const onCandidates = this.route.snapshot.data['section'] === 'candidates' || this.key() === 'candidates';
    if (!onCandidates) {
      const tab = this.routePipelineTab();
      if (tab) this.candidateDrawerTab.set(tab);
    }
    const id = Number(this.route.snapshot.queryParamMap.get('candidateId') || 0);
    if (!id) return;
    if (this.route.snapshot.queryParamMap.get('tab') === 'prejoining') this.preferPrejoining = true;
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

  protected setScreenDecision(value: string): void {
    this.screenDecision.set(value);
    if (value !== 'Rejected') this.rejectConfirm.set(false);
    this.error.set('');
  }

  protected screeningStopped(): boolean {
    return this.candidateOnHold();
  }

  protected openHoldStage(): string {
    const rows = this.candidateProfile()?.['holds'];
    const open = Array.isArray(rows) ? (rows as Record<string, unknown>[]).find((item) => !item['resumedAt']) : null;
    return String(open?.['stageLabel'] || open?.['previousStatus'] || 'the previous stage');
  }

  protected openHoldForm(): void {
    this.holdReason.set('');
    this.laterHoldRemarks.set('');
    this.error.set('');
    this.showHoldForm.set(true);
  }

  protected cancelHoldForm(): void {
    this.showHoldForm.set(false);
    this.holdReason.set('');
    this.laterHoldRemarks.set('');
    this.error.set('');
  }

  protected canPlaceOnHold(): boolean {
    if (!this.canScreenCandidate() || this.candidateOnHold() || this.candidateRejected()) return false;
    const status = String(this.currentApplication()['status'] || this.viewedCandidate()?.['overallStatus'] || this.viewedCandidate()?.['status'] || '').trim().toLowerCase();
    if (!status || status === 'draft' || status.includes('join') || status.includes('hired') || status.includes('withdraw')) return false;
    return !this.screeningStillOpen();
  }

  protected placeOnHold(): void {
    const id = Number(this.viewedCandidate()?.['id'] || 0);
    const remarks = this.laterHoldRemarks().trim();
    if (!id || this.screeningBusy()) return;
    if (!this.holdReason().trim()) {
      this.error.set('Select the hold reason.');
      return;
    }
    if (!remarks) {
      this.error.set('Enter the hold remarks.');
      return;
    }
    this.screeningBusy.set(true);
    this.error.set('');
    this.api.post(`/candidates/${id}/hold`, { holdReason: this.holdReason(), remarks }).subscribe({
      next: () => {
        this.screeningBusy.set(false);
        this.showHoldForm.set(false);
        this.notice.set('The candidate was put on hold.');
        this.scheduleOpen.set(false);
        this.candidateDrawerTab.set('profile');
        this.reload();
        this.openCandidate({ id, status: 'On Hold', overallStatus: 'On Hold' });
      },
      error: (err) => {
        this.screeningBusy.set(false);
        this.error.set(err?.error?.detail || 'The candidate could not be placed on hold.');
      },
    });
  }

  protected candidateOnHold(): boolean {
    const status = String(
      this.currentApplication()['status']
      || this.profilePerson()['overallStatus']
      || this.viewedCandidate()?.['overallStatus']
      || this.viewedCandidate()?.['status']
      || '',
    ).trim().toLowerCase();
    return status === 'on hold';
  }

  protected readonly canScreenCandidate = computed(() => this.auth.hasPermission('hr.candidate.screen.manage'));
  protected readonly canResumeCandidate = computed(() => this.auth.hasAnyPermission(['hr.candidate.screen.manage', 'hr.candidate.manage']));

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

  protected canGoForScreening(): boolean {
    if (!this.canScreenCandidate() || this.candidateRejected() || this.candidateOnHold()) return false;
    const status = String(this.currentApplication()['status'] || this.viewedCandidate()?.['status'] || '').toLowerCase();
    return status === 'applied' || status === 'new' || status === 'new application';
  }

  protected goForScreening(): void {
    if (this.screeningBusy()) return;
    if (!this.canGoForScreening()) {
      this.error.set('Only a new application can be moved into screening.');
      return;
    }
    const application = this.profileList('applications').find((row) => {
      const status = String(row['status'] || '').trim().toLowerCase();
      return status === 'applied' || status === 'new' || status === 'new application';
    });
    const applicationId = Number(application?.['id'] || 0);
    const candidateId = Number(this.viewedCandidate()?.['id'] || 0);
    this.screeningBusy.set(true);
    this.error.set('');
    if (applicationId) {
      this.moveApplicationToScreening(applicationId);
      return;
    }
    const openings = this.lookupRows('openRequisitions');
    const requisitionId = openings.length === 1 ? Number(openings[0]['id'] || 0) : 0;
    if (!candidateId || !requisitionId) {
      this.screeningBusy.set(false);
      this.error.set('Choose the job opening for this candidate before screening.');
      return;
    }
    this.api.post('/applications', { candidateId, requisitionId }, true).subscribe({
      next: (created) => this.moveApplicationToScreening(Number(created['id'] || 0)),
      error: (err) => {
        this.screeningBusy.set(false);
        this.error.set(err?.error?.detail || 'Screening could not be started.');
      },
    });
  }

  private moveApplicationToScreening(applicationId: number): void {
    if (!applicationId) {
      this.screeningBusy.set(false);
      this.error.set('This candidate is not linked to a job opening.');
      return;
    }
    this.api.post(`/applications/${applicationId}/screening`, {}, true).subscribe({
      next: () => {
        this.screeningBusy.set(false);
        this.notice.set('The candidate is in screening.');
        const row = this.viewedCandidate();
        if (row) this.viewedCandidate.set({ ...row, status: 'Under Screening', overallStatus: 'Under Screening' });
        this.showCandidateTab('screening');
        this.reload();
        if (row) this.openCandidate({ ...row, status: 'Under Screening', overallStatus: 'Under Screening' });
      },
      error: (err) => {
        this.screeningBusy.set(false);
        this.error.set(err?.error?.detail || 'Screening could not be started.');
      },
    });
  }

  protected canEditScreening(): boolean {
    if (!this.canScreenCandidate() || this.candidateOnHold() || !this.screeningStillOpen()) return false;
    const decision = String(this.screeningRecord()?.['decision'] || '');
    return !this.screeningRecord() || decision === 'On Hold';
  }

  protected screeningLockMessage(): string {
    const decision = String(this.screeningRecord()?.['decision'] || '');
    if (decision === 'Rejected') {
      return 'Screening is complete. This candidate was rejected, and the original checklist, decision and remarks stay as submitted.';
    }
    if (decision === 'On Hold') {
      return 'Screening is complete. This candidate is on hold. Interview, selection and offer stay closed, and the original checklist, decision and remarks stay as submitted.';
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
    const id = this.selectedInterviewId();
    if (!id) return null;
    return this.profileList('interviews').find((row) => Number(row['id']) === id) || null;
  }

  private rememberInterviewScroll(): void {
    const body = document.querySelector('.candidate-profile-drawer .drawer-body');
    if (body instanceof HTMLElement) this.interviewScroll = body.scrollTop;
  }

  private restoreInterviewScroll(): void {
    const top = this.interviewScroll;
    setTimeout(() => {
      const body = document.querySelector('.candidate-profile-drawer .drawer-body');
      if (body instanceof HTMLElement) body.scrollTop = top;
    });
  }

  private restoreInterviewSelection(cards: Record<string, unknown>[]): void {
    const id = this.selectedInterviewId();
    if (id) {
      const same = cards.find((card) => Number(card['interviewId']) === id);
      if (same) {
        this.applyEvaluation(same);
        return;
      }
      const roundId = this.selectedRoundId();
      const round = cards.find((card) => roundId != null && String(card['roundId']) === String(roundId));
      if (round?.['interviewId']) this.applyEvaluation(round);
      return;
    }
    const pending = cards.find((card) => card['workflowStatus'] === 'Pending Feedback' && card['interviewId']);
    const chosen = pending || cards.find((card) => card['interviewId']);
    if (chosen) this.applyEvaluation(chosen);
  }

  protected readonly reopenOpen = signal(false);
  protected readonly reopenRemarks = signal('');
  protected readonly reopenBusy = signal(false);
  protected readonly canReopenCandidate = computed(() => this.auth.hasPermission('hr.candidate.manage'));

  protected reopenRequest(): Record<string, unknown> | null {
    const value = this.candidateProfile()?.['reopenRequest'];
    return value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : null;
  }

  protected canShowReopen(): boolean {
    const request = this.reopenRequest();
    return this.canReopenCandidate() || request?.['canRequest'] === true || request?.['pending'] === true;
  }

  protected headerStatus(person: Record<string, unknown>): string {
    return String(person['overallStatus'] || this.currentApplication()['status'] || person['status'] || '');
  }

  protected candidateRejected(): boolean {
    const person = this.profilePerson();
    const status = String(
      person['overallStatus']
      || this.currentApplication()['status']
      || this.viewedCandidate()?.['overallStatus']
      || this.viewedCandidate()?.['status']
      || '',
    ).trim().toLowerCase();
    return status === 'rejected';
  }

  protected rejectedSteps(): { label: string; state: 'done' | 'rejected' }[] {
    let stop = 0;
    if (this.profileList('offers').length) stop = 3;
    else if (this.profileList('selections').length) stop = 2;
    else if (this.profileList('interviews').length) stop = 1;
    const prior = [
      { label: 'Shortlisted', index: 0 },
      { label: 'Selection', index: 2 },
      { label: 'Offer', index: 3 },
    ].filter((item) => item.index < stop);
    return [...prior.map((item) => ({ label: item.label, state: 'done' as const })), { label: 'Rejected', state: 'rejected' }];
  }

  protected confirmReopen(): void {
    const remarks = this.reopenRemarks().trim();
    const id = Number(this.viewedCandidate()?.['id'] || 0);
    if (!id || !remarks) {
      this.error.set('Enter the remarks for reopening this candidate.');
      return;
    }
    this.reopenBusy.set(true);
    this.error.set('');
    this.api.post(`/candidates/${id}/reopen`, { confirm: true, remarks }).subscribe({
      next: (saved) => {
        this.reopenBusy.set(false);
        this.reopenOpen.set(false);
        this.reopenRemarks.set('');
        const row = this.viewedCandidate();
        if (saved['requestStatus'] === 'Pending') {
          this.notice.set('Reopening request sent for HR approval.');
          if (row) this.openCandidate(row);
          return;
        }
        if (row) this.viewedCandidate.set({ ...row, status: saved['status'] || row['status'] });
        if (row) this.openCandidate({ ...row, status: saved['status'] || row['status'] });
      },
      error: (err) => {
        this.reopenBusy.set(false);
        this.error.set(err?.error?.detail || 'The candidate could not be reopened.');
      },
    });
  }

  protected pipelineIndex(): number {
    const status = String(this.currentApplication()['status'] || this.viewedCandidate()?.['overallStatus'] || this.viewedCandidate()?.['status'] || '').toLowerCase();
    if (status === 'onboarding' || status === 'joined' || status === 'hired') return 6;
    if (status === 'pre-joining' || status === 'prejoining') return 5;
    if (status.includes('offer')) return 4;
    if (status.includes('select')) return 3;
    if (status.includes('interview') || status.includes('shortlist')) return 2;
    if (status.includes('screen')) return 1;
    return 0;
  }

  protected onboardingCompleted(): boolean {
    const status = String(this.currentApplication()['status'] || this.viewedCandidate()?.['overallStatus'] || this.viewedCandidate()?.['status'] || '').toLowerCase();
    return status === 'hired' || status === 'joined';
  }

  protected roadmapState(index: number): 'done' | 'current' | 'wait' {
    const stage = this.pipelineIndex();
    if (this.onboardingCompleted()) return index <= stage ? 'done' : 'wait';
    if (index < stage) return 'done';
    if (index === stage) return 'current';
    return 'wait';
  }

  protected refreshHiredStatus(): void {
    if (this.onboardingCompleted()) return;
    const row = this.viewedCandidate();
    if (row?.['id']) this.openCandidate(row);
  }

  protected openRoadmap(index: number): void {
    const tab = this.roadmapTabs[index];
    if (tab) this.showCandidateTab(tab);
  }

  private loadOnboarding(): void {
    const candidateId = Number(this.viewedCandidate()?.['id'] || 0);
    if (!candidateId) return;
    this.onboardingNote.set('');
    this.api.list('/onboarding', { candidateId, page: 1, pageSize: 5 }).subscribe({
      next: (data) => {
        const items = data.items || [];
        const match = items.find((row) => Number(row['candidateId']) === candidateId) || (items.length === 1 ? items[0] : null);
        this.onboardingPreview.set(match);
        if (!match) this.onboardingNote.set('Onboarding opens after pre-joining is confirmed. Accepting the offer does not complete pre-joining.');
      },
      error: () => this.onboardingNote.set('Onboarding could not be loaded.'),
    });
    this.api.list('/prejoining', { candidateId, page: 1, pageSize: 1 }).subscribe({
      next: (data) => {
        const row = (data.items || [])[0];
        this.prejoiningConfirmed.set(row?.['stage'] === 'Completed' || row?.['prejoiningStatus'] === 'Confirmed');
      },
      error: () => this.prejoiningConfirmed.set(false),
    });
  }

  protected startOnboarding(): void {
    const offers = this.candidateProfile()?.['offers'];
    const offerId = Number((Array.isArray(offers) ? offers[0] as Record<string, unknown> : {})['id'] || 0);
    if (!offerId || !this.prejoiningConfirmed() || this.offerBusy()) return;
    this.offerBusy.set(true);
    this.api.post('/onboarding', { offerId }, true).subscribe({
      next: () => {
        this.offerBusy.set(false);
        this.loadOnboarding();
        const row = this.viewedCandidate();
        if (row) this.openCandidate(row);
      },
      error: (err) => {
        this.offerBusy.set(false);
        this.onboardingNote.set(err?.error?.detail || 'Onboarding could not be started.');
      },
    });
  }

  protected readonly selectionMove = signal(false);

  protected canProceedToSelection(): boolean {
    if (this.candidateRejected() || this.screeningStopped() || this.selectionMove()) return false;
    if (!this.auth.hasPermission('hr.selection.manage')) return false;
    const hr = this.roundCards().find((card) => card['finalRound']);
    if (!hr || hr['workflowStatus'] !== 'Selected') return false;
    const status = String(this.currentApplication()['status'] || this.viewedCandidate()?.['overallStatus'] || this.viewedCandidate()?.['status'] || '').toLowerCase();
    return status.includes('interview') && !status.includes('select') && !status.includes('offer') && !status.includes('join') && !status.includes('hired') && !status.includes('onboard');
  }

  protected proceedToSelection(): void {
    const applicationId = Number(this.currentApplication()['id'] || 0);
    if (!applicationId || !this.canProceedToSelection()) return;
    this.selectionMove.set(true);
    this.showSelectionNote('');
    this.api.post('/selection', { applicationId, draft: true }, true).subscribe({
      next: () => {
        this.selectionMove.set(false);
        const row = this.viewedCandidate();
        const updated = row ? { ...row, status: 'Pending Selection', overallStatus: 'Pending Selection' } : null;
        if (updated) this.viewedCandidate.set(updated);
        this.candidateProfile.update((profile) => {
          if (!profile) return profile;
          const applications = Array.isArray(profile['applications']) ? [...(profile['applications'] as Record<string, unknown>[])] : [];
          if (applications[0]) applications[0] = { ...applications[0], status: 'Pending Selection' };
          const candidate = profile['candidate'] && typeof profile['candidate'] === 'object'
            ? { ...(profile['candidate'] as Record<string, unknown>), status: 'Pending Selection', overallStatus: 'Pending Selection' }
            : profile['candidate'];
          return { ...profile, applications, candidate };
        });
        this.showCandidateTab('selection');
        this.reload();
        if (updated) this.openCandidate(updated);
      },
      error: (err) => {
        this.selectionMove.set(false);
        this.showSelectionNote(err?.error?.detail || 'Selection could not be started.', true);
      },
    });
  }

  protected readonly offerBusy = signal(false);

  protected canProceedToOffer(): boolean {
    if (!this.hodApproved() || this.candidateRejected() || this.screeningStopped()) return false;
    if (this.profileList('offers').length > 0) return false;
    const status = String(this.currentApplication()['status'] || this.viewedCandidate()?.['status'] || '').toLowerCase();
    return !status.includes('offer') && status !== 'pre-joining' && status !== 'prejoining' && !status.includes('onboard') && status !== 'joined' && status !== 'hired';
  }

  protected proceedToOffer(): void {
    if (!this.canProceedToOffer()) return;
    if (this.candidateRejected() || this.screeningStopped()) {
      this.showSelectionNote('This candidate cannot move to an offer from the current screening decision.', true);
      return;
    }
    const application = this.currentApplication();
    this.showSelectionNote('');
    if (!this.hodApproved()) {
      this.showSelectionNote('The head of department must approve the selection before an offer.', true);
      return;
    }
    if (!application['id']) {
      this.showSelectionNote('This candidate is not linked to a job opening.', true);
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
        this.clearOfferFeedback();
        if (row) this.openCandidate({ ...row, status: 'Offer' });
      },
      error: (err) => {
        this.offerBusy.set(false);
        this.showSelectionNote(err?.error?.detail || 'The candidate could not be moved to offer.', true);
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

  protected offerFieldInvalid(key: string): boolean {
    return this.offerMissing().includes(key);
  }

  protected patchOffer(key: string, value: unknown): void {
    this.offerForm.update((form) => ({ ...form, [key]: value }));
    if (!this.offerError()) return;
    const missing = this.offerMissing().filter((item) => item !== key);
    this.offerMissing.set(missing);
    if (!missing.length) this.offerError.set('');
  }

  protected chooseOfferTemplate(templateId: unknown): void {
    this.patchOffer('templateId', templateId || null);
    const template = this.lookupRows('offerTemplates').find((row) => String(row['id']) === String(templateId));
    const days = Number(template?.['validityDays'] || 0);
    if (!template || !days || this.offerForm()['validUntil']) return;
    const valid = new Date();
    valid.setDate(valid.getDate() + days);
    this.patchOffer('validUntil', valid.toISOString().slice(0, 10));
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

  private failOffer(message: string, missing: string[] = []): void {
    this.offerError.set(message);
    this.offerMissing.set(missing);
    this.offerNote.set('');
  }

  private succeedOffer(message: string): void {
    this.offerError.set('');
    this.offerMissing.set([]);
    this.offerNote.set(message);
  }

  private clearOfferFeedback(): void {
    this.offerError.set('');
    this.offerMissing.set([]);
    this.offerNote.set('');
  }

  protected saveOffer(then?: 'preview' | 'submit'): void {
    if (!this.canEditOffer()) {
      this.failOffer('This offer can no longer be changed.');
      return;
    }
    const application = this.currentApplication();
    const form = this.offerForm();
    const annual = this.offerAnnual();
    const missing = [
      !form['designationId'] ? 'designationId' : '',
      !annual ? 'annualCtc' : '',
      !form['joiningDate'] ? 'joiningDate' : '',
      !form['validUntil'] ? 'validUntil' : '',
      !form['employmentType'] ? 'employmentType' : '',
      !form['reportingManagerEmployeeId'] ? 'reportingManagerEmployeeId' : '',
    ].filter(Boolean);
    if (!application['id'] || missing.length) {
      const labels: Record<string, string> = {
        designationId: 'designation',
        annualCtc: 'offer CTC (for example 400000 or 4 lacs)',
        joiningDate: 'joining date',
        validUntil: 'offer validity',
        employmentType: 'employment type',
        reportingManagerEmployeeId: 'reporting manager',
      };
      this.failOffer(missing.length ? `Enter ${missing.map((key) => labels[key]).join(', ')}.` : 'This candidate is not linked to a job opening.', missing);
      return;
    }
    const id = Number(form['id'] || 0) || undefined;
    this.clearOfferFeedback();
    this.offerBusy.set(true);
    this.api.save('/offers', {
      applicationId: application['id'],
      selectionId: this.hodApproved() ? this.newestSelection()?.['id'] || null : null,
      designationId: form['designationId'],
      employmentType: form['employmentType'],
      annualCtc: annual,
      noticeDays: form['noticeDays'] || null,
      reportingManagerEmployeeId: form['reportingManagerEmployeeId'],
      joiningDate: form['joiningDate'],
      validUntil: form['validUntil'],
      terms: String(form['terms'] || '').slice(0, 500) || null,
      jobTitle: application['jobTitle'],
      templateId: form['templateId'] || null,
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
        this.succeedOffer('Draft saved.');
        const row = this.viewedCandidate();
        if (row) this.openCandidate(row);
      },
      error: (err) => {
        this.offerBusy.set(false);
        this.failOffer(err?.error?.detail || 'The offer could not be saved.');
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
      this.failOffer('Save the offer before previewing the letter.');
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
      this.failOffer('Send the offer only after every approval level has approved it.');
      return;
    }
    this.releaseOffer(id);
  }

  protected viewSentOffer(): void {
    const id = Number(this.offerForm()['id'] || 0);
    if (!id) return;
    this.openOfferLetter(id);
  }

  protected canProceedToPrejoining(): boolean {
    if (this.offerPhase() !== 'accepted' || this.candidateRejected() || this.screeningStopped()) return false;
    if (!this.auth.hasPermission('hr.prejoining.manage') && !this.auth.hasPermission('hr.background.manage')) return false;
    const status = String(this.currentApplication()['status'] || this.viewedCandidate()?.['status'] || '').toLowerCase();
    return status.includes('offer') && !status.includes('pre-joining') && status !== 'prejoining';
  }

  protected proceedToPrejoining(): void {
    const offerId = Number(this.offerForm()['id'] || 0);
    if (!this.canProceedToPrejoining() || !offerId || this.offerBusy()) return;
    this.offerBusy.set(true);
    this.showSelectionNote('');
    this.api.post('/prejoining/start', { offerId }, true).subscribe({
      next: () => {
        this.offerBusy.set(false);
        const row = this.viewedCandidate();
        this.showCandidateTab('prejoining');
        if (row) this.openCandidate({ ...row, status: 'Pre-Joining', overallStatus: 'Pre-Joining' });
      },
      error: (err) => {
        this.offerBusy.set(false);
        this.failOffer(err?.error?.detail || 'The candidate could not be moved to pre-joining.');
      },
    });
  }

  private submitOffer(offerId: number): void {
    this.offerBusy.set(true);
    this.api.post(`/offers/${offerId}/submit`, {}, true).subscribe({
      next: () => {
        this.offerBusy.set(false);
        this.succeedOffer('Submitted for approval. It can be sent to the candidate after approval.');
        const row = this.viewedCandidate();
        if (row) this.openCandidate(row);
      },
      error: (err) => {
        this.offerBusy.set(false);
        this.failOffer(err?.error?.detail || 'The offer could not be submitted. Add an offer approver in Recruitment Configuration first.');
      },
    });
  }

  private releaseOffer(offerId: number): void {
    this.offerBusy.set(true);
    this.api.post(`/offers/${offerId}/release`, {}, true).subscribe({
      next: () => {
        this.offerBusy.set(false);
        this.succeedOffer('Offer sent to the candidate.');
        const row = this.viewedCandidate();
        if (row) this.openCandidate(row);
      },
      error: (err) => {
        this.offerBusy.set(false);
        this.failOffer(err?.error?.detail || 'The offer could not be sent.');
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
        this.succeedOffer('Offer letter is ready.');
        setTimeout(() => URL.revokeObjectURL(url), 60_000);
      },
      error: () => this.failOffer('The offer letter could not be opened. Confirm you can view salary.'),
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

  protected newestSelection(): Record<string, unknown> | null {
    return this.profileList('selections')[0] || null;
  }

  protected activeSelection(): Record<string, unknown> | null {
    return this.profileList('selections').find((row) => row['cycleOpen'] === true) || null;
  }

  protected latestSelection(): Record<string, unknown> | null {
    return this.activeSelection();
  }

  protected approvalStage(): string {
    return String(this.activeSelection()?.['approvalStage'] || '');
  }

  protected hodAction(): string {
    const active = this.activeSelection();
    if (active) return String(active['hodAction'] || '');
    return String(this.newestSelection()?.['hodAction'] || '');
  }

  protected hodDecided(): boolean {
    return ['Approved', 'Rejected', 'Returned', 'Hold'].includes(this.hodAction());
  }

  protected hodApproved(): boolean {
    if (this.activeSelection()) return false;
    return String(this.newestSelection()?.['hodAction'] || '') === 'Approved';
  }

  protected managerSubmitted(): boolean {
    const action = String(this.activeSelection()?.['managerAction'] || this.newestSelection()?.['managerAction'] || '');
    if (action === 'Approved' || action === 'Rejected') return true;
    return this.approvalStage() === 'HOD Approval' || this.approvalStage() === 'Final Selection' || this.hodApproved();
  }

  protected hrRecommended(): boolean {
    return String(this.hrFeedback()?.['recommendation'] || '') === 'Selected';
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

  protected canEditSelection(): boolean {
    if (this.candidateRejected() || this.hodApproved() || !this.selectionReady()) return false;
    const cycle = this.activeSelection();
    if (cycle?.['canSubmit']) return true;
    if (cycle) return false;
    return this.auth.hasPermission('hr.selection.manage');
  }

  protected showSelectionForm(): boolean {
    return this.canEditSelection() && !this.activeSelection()?.['canDecide'] && !this.canProceedToOffer();
  }

  protected hiringManagerLabel(): string {
    const name = String(this.currentApplication()['hiringManagerName'] || this.activeSelection()?.['hiringManagerName'] || '').trim();
    return name || 'Hiring Manager not assigned';
  }

  protected hodLabel(): string {
    const name = String(this.activeSelection()?.['approverName'] || this.currentApplication()['hodName'] || '').trim();
    return name || 'Head of department not assigned';
  }

  protected selectionWaiting(): boolean {
    const cycle = this.activeSelection();
    if (!cycle?.['cycleOpen'] || this.canProceedToOffer()) return false;
    return !cycle['canSubmit'] && !cycle['canDecide'] && !cycle['canDecideManager'];
  }

  protected stageApproverLabel(): string {
    const named = String(this.activeSelection()?.['stageApproverName'] || '').trim();
    if (named) return named;
    if (this.approvalStage() === 'HOD Approval') return this.hodLabel();
    if (this.approvalStage() === 'Hiring Manager') return this.hiringManagerLabel();
    return 'the assigned approver';
  }

  protected selectionReady(): boolean {
    const hr = this.roundCards().find((card) => card['finalRound']);
    if (hr?.['workflowStatus'] === 'Selected') return true;
    const status = String(this.viewedCandidate()?.['status'] || this.currentApplication()['status'] || '').toLowerCase();
    return status.includes('select') || status.includes('offer');
  }

  protected hrFeedback(): Record<string, unknown> | undefined {
    const final = this.roundCards().find((card) => card['finalRound']);
    if (!final) return undefined;
    return this.feedbackRows().find((row) => String(row['roundId']) === String(final['roundId']));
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

  private showSelectionNote(message: string, error = false): void {
    this.selectionNote.set(message);
    this.selectionNoteError.set(error && !!message);
  }

  protected saveSelectionDraft(): void {
    if (this.selectionBusy()) return;
    const cycle = this.activeSelection();
    if (cycle ? !cycle['canSubmit'] : !this.canEditSelection()) return;
    const application = this.currentApplication();
    if (!application['id']) {
      this.showSelectionNote('This candidate is not linked to a job opening.', true);
      return;
    }
    this.selectionBusy.set(true);
    this.showSelectionNote('');
    this.api.post('/selection', {
      applicationId: application['id'],
      draft: true,
      remarks: this.selectionRemarks().trim(),
    }, true).subscribe({
      next: () => {
        this.selectionBusy.set(false);
        this.showSelectionNote('Draft saved. Submit for approval when the hiring decision is ready.');
        this.reload();
      },
      error: (err) => {
        this.selectionBusy.set(false);
        this.showSelectionNote(err?.error?.detail || 'The draft could not be saved.', true);
      },
    });
  }

  protected submitSelection(): void {
    if (this.selectionBusy()) return;
    const cycle = this.activeSelection();
    if (cycle ? !cycle['canSubmit'] : !this.canEditSelection()) return;
    const application = this.currentApplication();
    const remarks = this.selectionRemarks().trim();
    this.showSelectionNote('');
    if (!application['id']) {
      this.showSelectionNote('This candidate is not linked to a job opening.', true);
      return;
    }
    if (!remarks) {
      this.showSelectionNote('Enter the remarks.', true);
      return;
    }
    const decision = this.selectionDecision();
    if (this.hiringManagerLabel() === 'Hiring Manager not assigned' && decision === 'Selected') {
      this.showSelectionNote('Hiring Manager not assigned. Assign a hiring manager on the requisition before continuing.', true);
      return;
    }
    if (decision !== 'Selected' && decision !== 'Rejected' && decision !== 'Hold') {
      this.showSelectionNote('Select Approve, Reject, or Put On Hold.', true);
      return;
    }
    const managerNote = this.selectionManagerNote().trim();
    this.selectionBusy.set(true);
    this.api.post('/selection', {
      applicationId: application['id'],
      decision,
      remarks: managerNote ? `${remarks} ${managerNote}` : remarks,
    }, true).subscribe({
      next: (saved) => {
        this.selectionBusy.set(false);
        const row = this.viewedCandidate();
        const status = decision === 'Rejected' ? 'Rejected' : decision === 'Hold' ? 'On Hold' : 'Pending Selection';
        const updated = row ? { ...row, status } : null;
        if (updated) this.viewedCandidate.set(updated);
        this.selectionManagerNote.set('');
        const stage = String(saved?.['approvalStage'] || '');
        this.showSelectionNote(stage === 'Hiring Manager'
          ? 'Submitted. The hiring manager can now approve this selection.'
          : stage === 'HOD Approval'
            ? 'Submitted. The head of department can now approve this selection.'
            : 'Submitted for approval.');
        this.showCandidateTab('selection');
        this.reload();
        if (updated) this.openCandidate(updated);
      },
      error: (err) => {
        this.selectionBusy.set(false);
        this.showSelectionNote(err?.error?.detail || 'The selection could not be submitted.', true);
      },
    });
  }

  protected decideSelection(action: 'Approved' | 'Rejected' | 'Hold'): void {
    const cycle = this.activeSelection();
    const remarks = this.hodRemarks().trim();
    if ((!cycle?.['canDecide'] && !cycle?.['canDecideManager']) || !cycle['id']) return;
    if (!remarks) {
      this.showSelectionNote('Enter the approval remarks.', true);
      return;
    }
    if (this.selectionBusy()) return;
    this.selectionBusy.set(true);
    this.showSelectionNote('');
    this.api.post(`/selection/${cycle['id']}/decision`, { action, remarks }, true).subscribe({
      next: () => {
        this.selectionBusy.set(false);
        this.hodRemarks.set('');
        this.showSelectionNote(action === 'Approved' ? 'Selection approved.' : action === 'Hold' ? 'Selection put on hold.' : 'Selection rejected.');
        const row = this.viewedCandidate();
        const status = action === 'Approved' ? 'Selected' : action === 'Hold' ? 'On Hold' : 'Rejected';
        if (row) this.openCandidate({ ...row, status, overallStatus: status });
        this.reload();
      },
      error: (err) => {
        this.selectionBusy.set(false);
        this.showSelectionNote(err?.error?.detail || 'The decision could not be saved.', true);
      },
    });
  }

  protected roundCards(): Record<string, unknown>[] {
    const progress = new Map(this.profileList('roundCards').map((card) => [String(card['roundId']), card]));
    const seen = new Set<string>();
    const rows: Record<string, unknown>[] = this.lookupRows('rounds').map((round) => {
      const id = String(round['id']);
      seen.add(id);
      const card = progress.get(id);
      const blank: Record<string, unknown> = {
        roundId: round['id'],
        code: round['code'],
        name: round['name'],
        sequenceNo: round['sequenceNo'],
        title: round['name'],
        isActive: true,
        finalRound: false,
        workflowStatus: 'Not Scheduled',
        canSchedule: false,
      };
      return card ? { ...blank, ...card } : blank;
    });
    for (const card of this.profileList('roundCards')) {
      if (!seen.has(String(card['roundId']))) rows.push(card);
    }
    return rows.sort((left, right) => Number(left['sequenceNo'] || 0) - Number(right['sequenceNo'] || 0) || Number(left['roundId'] || 0) - Number(right['roundId'] || 0));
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
    if (card['finalRound'] && value === 'Next Round') return 'Selected';
    if (!card['finalRound'] && value === 'Selected') return 'Next Round';
    return value;
  }

  protected recordDecision(card: Record<string, unknown>): void {
    if (!card['interviewId']) return;
    const decision = this.shownDecision(card);
    const moveToSelection = !!card['finalRound'] && decision === 'Selected';
    this.api.post(`/interviews/${card['interviewId']}/decision`, { decision }).subscribe({
      next: () => {
        const row = this.viewedCandidate();
        const updated = moveToSelection && row
          ? { ...row, status: 'Pending Selection', overallStatus: 'Pending Selection' }
          : row;
        if (updated) this.viewedCandidate.set(updated);
        if (moveToSelection) this.showCandidateTab('selection');
        this.reload();
        if (updated) this.openCandidate(updated);
      },
      error: (err) => this.error.set(err?.error?.detail || 'The round decision could not be saved.'),
    });
  }

  protected evaluationSelected(card: Record<string, unknown>): boolean {
    const id = this.selectedInterviewId();
    if (id && Number(card['interviewId']) === id) return true;
    const roundId = this.selectedRoundId();
    return roundId != null && String(card['roundId']) === String(roundId) && (!card['interviewId'] || !id);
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
    this.selectedRoundId.set(Number(card['roundId']) || null);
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
      ...scores,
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

  protected evaluationCriteria(): [string, string][] {
    const configured = this.lookupRows('criteria')
      .map((row) => [String(row['code'] || ''), String(row['name'] || '')] as [string, string])
      .filter((item) => item[0]);
    const reserved = new Set(['recommendation', 'strengths', 'improvements', 'locked']);
    const stored = Object.entries(this.feedbackForm())
      .filter(([key, value]) => !reserved.has(key) && Number(value) > 0)
      .map(([key]) => key);
    const known = new Set(configured.map((item) => item[0]));
    const labels = new Map<string, string>(this.scoreKeys.map((item) => [item[0], item[1]]));
    const extra = stored.filter((key) => !known.has(key)).map((key) => [key, labels.get(key) || key] as [string, string]);
    const rows = this.feedbackLocked() ? [...configured, ...extra] : configured;
    return rows.length ? rows : this.scoreKeys.map((item) => [item[0], item[1]]);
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
      roundId: interview['roundId'],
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

  protected askRejectCandidate(): void {
    if (!this.screeningReady()) return;
    this.error.set('');
    this.rejectConfirm.set(true);
  }

  protected confirmRejectCandidate(): void {
    this.persistScreening(false);
  }

  protected openHoldHistory(row: Record<string, unknown>): void {
    this.api.get(`/candidates/${row['id']}`).subscribe({
      next: (profile) => {
        const rows = Array.isArray(profile['holds']) ? profile['holds'] as Record<string, unknown>[] : [];
        this.holdHistory.set(rows);
        this.holdHistoryOpen.set(true);
        this.error.set('');
      },
      error: () => this.error.set('The hold history could not be loaded.'),
    });
  }

  protected openResume(row: Record<string, unknown>): void {
    const id = Number(row['id'] || this.viewedCandidate()?.['id'] || 0);
    if (!id) return;
    if (Number(this.viewedCandidate()?.['id']) !== id) this.openCandidate(row);
    this.resumeCandidateId.set(id);
    this.error.set('');
    this.resumeOpen.set(true);
    this.showCandidateTab('profile');
  }

  protected confirmRepair(): void {
    const id = this.resumeCandidateId() || Number(this.viewedCandidate()?.['id'] || 0);
    this.resumeCandidateId.set(id);
    const gap = this.holdGap();
    const previous = String(gap?.['previousStatus'] || this.repairStage() || '').trim();
    const reason = String(gap?.['holdReason'] || this.repairReason() || '').trim();
    const remarks = String(gap?.['holdRemarks'] || this.repairRemarks() || '').trim();
    if (!id || this.repairBusy()) return;
    if (!previous) {
      this.error.set('Select the previous recruitment stage.');
      return;
    }
    if (!reason) {
      this.error.set('Select the hold reason.');
      return;
    }
    if (!remarks) {
      this.error.set('Enter the hold remarks.');
      return;
    }
    this.repairBusy.set(true);
    this.error.set('');
    this.api.post(`/candidates/${id}/hold-repair`, { previousStatus: previous, holdReason: reason, remarks }).subscribe({
      next: (saved) => {
        this.repairBusy.set(false);
        this.repairOpen.set(false);
        this.holdGap.set(null);
        this.resumeStage.set(String(saved['stageLabel'] || saved['previousStatus'] || previous));
        this.resumeRemarks.set('');
        this.notice.set('The hold record was restored.');
        this.resumeOpen.set(true);
        this.openCandidate({ id, status: 'On Hold', overallStatus: 'On Hold' });
      },
      error: (err) => {
        this.repairBusy.set(false);
        this.error.set(err?.error?.detail || 'The hold record could not be restored.');
      },
    });
  }

  protected confirmResume(): void {
    const id = this.resumeCandidateId() || Number(this.viewedCandidate()?.['id'] || 0);
    const remarks = this.resumeRemarks().trim();
    if (!id || this.resumeBusy()) return;
    if (!remarks) {
      this.error.set('Enter the remarks for resuming recruitment.');
      return;
    }
    this.resumeBusy.set(true);
    this.error.set('');
    this.api.post(`/candidates/${id}/resume`, { confirm: true, remarks }).subscribe({
      next: (saved) => {
        this.resumeBusy.set(false);
        this.resumeOpen.set(false);
        this.resumeRemarks.set('');
        const status = String(saved['status'] || '');
        this.notice.set(`Recruitment resumed at ${saved['stage'] || this.resumeStage()}.`);
        this.reload();
        this.openCandidate({ id, status, overallStatus: status });
      },
      error: (err) => {
        this.resumeBusy.set(false);
        this.error.set(err?.error?.detail || 'Recruitment could not be resumed.');
      },
    });
  }

  protected scheduleFromScreening(): void {
    if (this.screenDecision() !== 'Shortlisted') return;
    this.persistScreening(true);
  }

  protected saveScreening(): void {
    if (this.screenDecision() === 'Rejected') {
      this.askRejectCandidate();
      return;
    }
    this.persistScreening(false);
  }

  private screeningReady(): boolean {
    if (this.screeningBusy()) return false;
    if (!this.canEditScreening()) {
      this.error.set('Screening can be changed only while the candidate is still in screening.');
      return false;
    }
    if (!this.profileList('applications')[0]) {
      this.error.set('This candidate is not linked to a job opening.');
      return false;
    }
    if (!this.screenNotes().trim()) {
      this.error.set('Enter the screening remarks.');
      return false;
    }
    if (this.screenDecision() === 'On Hold' && !this.holdReason().trim()) {
      this.error.set('Select the hold reason.');
      return false;
    }
    return true;
  }

  private persistScreening(openSchedule: boolean): void {
    if (!this.screeningReady()) return;
    const application = this.profileList('applications')[0];
    const decision = this.screenDecision();
    const notes = this.screenNotes().trim();
    const checks = this.screenChecks();
    const met = (key: string) => checks[key] === 'met';
    this.screeningBusy.set(true);
    this.error.set('');
    this.notice.set('');
    this.api.post('/screening', {
      applicationId: application['id'],
      decision,
      notes,
      holdReason: decision === 'On Hold' ? this.holdReason() : null,
      rejectionReason: decision === 'Rejected' ? notes : null,
      experienceMatch: met('experience'),
      technicalMatch: met('skills'),
      qualificationMatch: met('education'),
      locationFit: met('location'),
      noticeFit: met('notice'),
    }).subscribe({
      next: () => {
        this.screeningBusy.set(false);
        this.rejectConfirm.set(false);
        const row = this.viewedCandidate();
        const status = decision === 'Rejected' ? 'Rejected' : decision === 'On Hold' ? 'On Hold' : 'Shortlisted';
        const updated = row ? { ...row, status, overallStatus: status } : null;
        if (decision === 'Shortlisted') {
          this.notice.set(openSchedule ? 'Screening saved. Schedule the interview.' : 'Screening saved. The candidate is shortlisted.');
          if (updated) this.viewedCandidate.set(updated);
          this.showCandidateTab('interview');
          this.scheduleOpen.set(openSchedule);
        } else {
          this.scheduleOpen.set(false);
          this.candidateDrawerTab.set('screening');
          this.notice.set(decision === 'Rejected' ? 'The candidate was rejected.' : 'The candidate was put on hold.');
          if (updated) this.viewedCandidate.set(updated);
        }
        this.reload();
        if (updated) this.openCandidate(updated);
      },
      error: (err) => {
        this.screeningBusy.set(false);
        this.error.set(err?.error?.detail || 'The screening decision could not be saved.');
      },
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
    if (this.interviewSaving()) return;
    this.interviewSaving.set(true);
    if (this.candidateRejected() || this.screeningStopped()) {
      this.interviewSaving.set(false);
      this.error.set('Interview scheduling is not available for this candidate.');
      this.scheduleOpen.set(false);
      return;
    }
    const application = this.profileList('applications')[0];
    const form = this.interviewForm();
    const interviewers = form['interviewerIds'];
    if (!application) {
      this.interviewSaving.set(false);
      this.error.set('This candidate is not linked to a job opening.');
      return;
    }
    if (!form['interviewDate'] || !form['startTime'] || !form['endTime'] || !Array.isArray(interviewers) || interviewers.length === 0) {
      this.interviewSaving.set(false);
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
        this.interviewSaving.set(false);
        this.scheduleOpen.set(false);
        const row = this.viewedCandidate();
        this.reload();
        if (row) this.openCandidate(row);
      },
      error: (err) => {
        this.interviewSaving.set(false);
        this.error.set(err?.error?.detail || 'The interview could not be saved.');
      },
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
    const scores = Object.fromEntries(this.evaluationCriteria().map(([key]) => [key, Number(form[key] || 0)]));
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
    if (key === 'pending selection' || key.includes('select')) return 'Selection';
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
    if (key.includes('approv') || key === 'hired' || key === 'joined') return 'chip chip-approved';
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
    if (this.resumeMarks()[key]) this.resumeMarks.update((marks) => ({ ...marks, [key]: false }));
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

  protected resumeFilled(key: string): boolean {
    return !!this.resumeMarks()[key];
  }

  protected resumeSize(): string {
    const size = this.candidateFile?.size || 0;
    if (size >= 1024 * 1024) return `${(size / (1024 * 1024)).toFixed(1)} MB`;
    return `${Math.max(1, Math.round(size / 1024))} KB`;
  }

  protected dropResume(event: DragEvent): void {
    event.preventDefault();
    const file = event.dataTransfer?.files?.[0];
    if (file) this.readResume(file);
  }

  protected chooseResume(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    if (file) this.readResume(file);
    input.value = '';
  }

  protected removeResume(): void {
    this.candidateFile = null;
    this.clearResumeState();
  }

  protected previewResume(): void {
    if (!this.candidateFile) return;
    const url = URL.createObjectURL(this.candidateFile);
    window.open(url, '_blank');
    setTimeout(() => URL.revokeObjectURL(url), 60_000);
  }

  private clearResumeState(): void {
    this.resumeParsing.set(false);
    this.resumeProgress.set(0);
    this.resumeNote.set('');
    this.resumeMarks.set({});
  }

  private readResume(file: File): void {
    const extension = file.name.split('.').pop()?.toLowerCase() || '';
    if (!['pdf', 'doc', 'docx'].includes(extension)) {
      this.error.set('Upload a PDF, DOC, or DOCX resume.');
      return;
    }
    if (file.size > 5 * 1024 * 1024) {
      this.error.set('The resume must be 5 MB or smaller.');
      return;
    }
    this.candidateFile = file;
    this.error.set('');
    this.resumeNote.set('');
    this.resumeParsing.set(true);
    this.resumeProgress.set(0);
    this.api.parseResume(file).subscribe({
      next: (event) => {
        if (event.type === HttpEventType.UploadProgress && event.total) {
          this.resumeProgress.set(Math.round((100 * event.loaded) / event.total));
        }
        if (event.type === HttpEventType.Response) {
          this.resumeParsing.set(false);
          this.resumeProgress.set(100);
          const body = event.body || {};
          const fields = (body['fields'] as Record<string, string>) || {};
          this.applyResume(fields);
          this.resumeNote.set(Object.keys(fields).length
            ? 'Resume parsed successfully! Your details have been automatically filled. Please review and update if needed.'
            : String(body['message'] || 'Resume uploaded successfully.'));
        }
      },
      error: (err: HttpErrorResponse) => {
        this.resumeParsing.set(false);
        this.resumeProgress.set(0);
        this.error.set(err?.error?.detail || 'The resume could not be read. You can still enter the details.');
      },
    });
  }

  private applyResume(fields: Record<string, string>): void {
    const current = this.form();
    const occupied = Object.keys(fields).filter((key) => String(current[key] || '').trim());
    const replace = occupied.length > 0
      && window.confirm('Some details are already entered. Replace those fields with the resume?');
    const marks: Record<string, boolean> = { ...this.resumeMarks() };
    const next = { ...current };
    for (const [key, value] of Object.entries(fields)) {
      if (!value) continue;
      if (String(current[key] || '').trim() && !replace) continue;
      if (key === 'qualification' || key === 'institution') {
        Object.assign(next, this.educationFields(key, value));
      } else {
        next[key] = value;
      }
      marks[key] = true;
    }
    this.form.set(next);
    this.resumeMarks.set(marks);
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

  protected institutionOptions(): Record<string, unknown>[] {
    return this.lookupRows('institutions').filter((row) => String(row['name'] || '').trim().toLowerCase() !== 'other');
  }

  protected setEducationChoice(kind: 'qualification' | 'institution', value: string): void {
    if (this.resumeMarks()[kind]) this.resumeMarks.update((marks) => ({ ...marks, [kind]: false }));
    const choiceKey = kind === 'qualification' ? 'qualificationChoice' : 'institutionChoice';
    const otherKey = kind === 'qualification' ? 'qualificationOther' : 'institutionOther';
    const other = value === 'Other' ? String(this.form()[otherKey] || '') : '';
    this.form.update((form) => ({
      ...form,
      [choiceKey]: value,
      [otherKey]: other,
      [kind]: value === 'Other' ? other.trim().slice(0, 200) : value,
    }));
  }

  protected setEducationOther(kind: 'qualification' | 'institution', value: string): void {
    const otherKey = kind === 'qualification' ? 'qualificationOther' : 'institutionOther';
    this.form.update((form) => ({ ...form, [otherKey]: value, [kind]: value.trim().slice(0, 200) }));
  }

  protected nextCandidateStep(): void {
    if (this.candidateStep() === 0 && !this.candidatePersonalReady()) return;
    if (this.candidateStep() === 1 && !this.educationReady()) return;
    this.error.set('');
    this.candidateStep.update((step) => Math.min(step + 1, 5));
  }

  protected candidateFormSaving(): boolean {
    return this.screeningBusy() || this.interviewSaving() || this.selectionBusy() || this.offerBusy() || this.candidateSaving();
  }

  protected saveCandidate(draft: boolean): void {
    if (this.candidateSaving()) return;
    if (!this.candidatePersonalReady()) {
      this.candidateStep.set(0);
      return;
    }
    if (!this.educationReady()) {
      this.candidateStep.set(1);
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
      requisitionId: form['requisitionId'] || null,
      status: draft ? 'Draft' : 'Applied',
    };
    this.error.set('');
    this.candidateSaving.set(true);
    const existingId = Number(form['id'] || 0) || undefined;
    this.api.save(this.section().path, body, existingId).subscribe({
      next: (saved) => {
        const id = Number(saved['id']);
        const finish = () => {
          this.candidateSaving.set(false);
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
        afterFiles();
      },
      error: (err) => {
        this.candidateSaving.set(false);
        this.error.set(err?.error?.detail || 'The candidate could not be saved.');
      },
    });
  }

  private candidatePersonalReady(): boolean {
    const form = this.form();
    const name = String(form['name'] || '').trim();
    const email = String(form['email'] || '').trim();
    const mobile = String(form['mobile'] || '').trim();
    const missing = [
      !name ? 'full name' : '',
      !email ? 'email' : '',
      !mobile ? 'mobile' : '',
      !form['gender'] ? 'gender' : '',
      !form['sourceId'] ? 'source' : '',
      !form['requisitionId'] ? 'job opening' : '',
    ].filter(Boolean);
    if (missing.length) {
      this.error.set(`${missing.join(', ')} ${missing.length === 1 ? 'is' : 'are'} required.`);
      return false;
    }
    if (!email.includes('@') || !email.includes('.')) {
      this.error.set('Enter a valid email address.');
      return false;
    }
    return true;
  }

  private educationFields(kind: 'qualification' | 'institution', saved: string): Record<string, string> {
    const value = saved.trim();
    const options = kind === 'qualification'
      ? this.qualificationOptions
      : this.institutionOptions().map((row) => String(row['name'] || ''));
    const match = options.find((option) => option.toLowerCase() === value.toLowerCase());
    const choiceKey = kind === 'qualification' ? 'qualificationChoice' : 'institutionChoice';
    const otherKey = kind === 'qualification' ? 'qualificationOther' : 'institutionOther';
    if (!value) return { [kind]: '', [choiceKey]: '', [otherKey]: '' };
    if (match) return { [kind]: match, [choiceKey]: match, [otherKey]: '' };
    return { [kind]: value.slice(0, 200), [choiceKey]: 'Other', [otherKey]: value.slice(0, 200) };
  }

  private educationReady(): boolean {
    const form = this.form();
    if (form['qualificationChoice'] === 'Other' && !String(form['qualificationOther'] || '').trim()) {
      this.error.set('Enter the qualification.');
      return false;
    }
    if (form['institutionChoice'] === 'Other' && !String(form['institutionOther'] || '').trim()) {
      this.error.set('Enter the institution name.');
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
    if (key === 'requisitions' || key === 'requests') this.saving.set(true);
    this.api.save(this.section().path, body, id).subscribe({
      next: () => {
        this.saving.set(false);
        this.form.set({});
        this.formOpen.set(false);
        this.reload();
      },
      error: (err) => {
        this.saving.set(false);
        this.error.set(err?.error?.detail || 'The record could not be saved.');
      },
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
