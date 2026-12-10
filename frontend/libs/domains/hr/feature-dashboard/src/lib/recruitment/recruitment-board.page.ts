import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButtonModule } from '@angular/material/button';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatIconModule } from '@angular/material/icon';
import { MatInputModule } from '@angular/material/input';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatSelectModule } from '@angular/material/select';
import { ActivatedRoute } from '@angular/router';
import { RecruitmentApi } from '@trishul/hr-data-access';

interface Field {
  key: string;
  label: string;
  type?: 'text' | 'number' | 'date' | 'textarea' | 'select';
  source?: string;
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
  'manpower-requests', 'requisitions', 'vacancies', 'applications', 'sources', 'screening',
  'interviews', 'feedback', 'selection', 'offers', 'offer-acceptance', 'prejoining',
  'onboarding', 'joiners', 'recruiters', 'time-to-hire', 'cost', 'department', 'monthly', 'funnel',
];

function sectionFor(key: string): BoardSection {
  const people = { type: 'select' as const, source: 'employees' };
  const dept = { type: 'select' as const, source: 'departments' };
  const branch = { type: 'select' as const, source: 'branches' };
  const desig = { type: 'select' as const, source: 'designations' };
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
        { key: 'departmentId', label: 'Department', ...dept },
        { key: 'requestingManagerId', label: 'Requesting manager', ...people },
        { key: 'branchId', label: 'Branch', ...branch },
        { key: 'designationId', label: 'Designation', ...desig },
        { key: 'positions', label: 'Positions', type: 'number' },
        { key: 'employmentType', label: 'Employment type' },
        { key: 'requestType', label: 'Request type' },
        { key: 'priority', label: 'Priority' },
        { key: 'requiredJoining', label: 'Required joining', type: 'date' },
        { key: 'justification', label: 'Justification', type: 'textarea' },
        { key: 'action', label: 'Decision (Approve, Reject, Send Back, Hold)' },
        { key: 'comments', label: 'Comments', type: 'textarea' },
      ],
    },
    requisitions: {
      title: 'Job Requisitions',
      note: 'Create a requisition from an approved manpower request.',
      path: '/requisitions',
      actions: [],
      fields: [
        { key: 'requestId', label: 'Manpower request id', type: 'number' },
        { key: 'jobTitle', label: 'Job title' },
        { key: 'departmentId', label: 'Department', ...dept },
        { key: 'designationId', label: 'Designation', ...desig },
        { key: 'branchId', label: 'Branch', ...branch },
        { key: 'hiringManagerEmployeeId', label: 'Hiring manager', ...people },
        { key: 'recruiterEmployeeId', label: 'Recruiter', ...people },
        { key: 'vacancies', label: 'Vacancies', type: 'number' },
        { key: 'employmentType', label: 'Employment type' },
        { key: 'status', label: 'Status (Open, On Hold, Closed, Cancelled)' },
        { key: 'reason', label: 'Reason for hold, close or cancel', type: 'textarea' },
      ],
    },
    postings: {
      title: 'Job Postings',
      note: 'External portals are not connected. A posting is stored in Trishul only.',
      path: '/postings',
      actions: [],
      fields: [
        { key: 'requisitionId', label: 'Requisition id', type: 'number' },
        { key: 'title', label: 'Title' },
        { key: 'audience', label: 'Audience (Internal or External)' },
        { key: 'openDate', label: 'Application start', type: 'date' },
        { key: 'closeDate', label: 'Application close', type: 'date' },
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
  imports: [FormsModule, MatButtonModule, MatFormFieldModule, MatIconModule, MatInputModule, MatProgressBar, MatSelectModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './recruitment-board.page.html',
  styleUrl: './recruitment.scss',
})
export class RecruitmentBoardPage {
  private readonly api = inject(RecruitmentApi);
  private readonly route = inject(ActivatedRoute);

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
  protected readonly counts = signal<Record<string, unknown>>({});
  protected readonly lookups = signal<Record<string, { id: number; name: string }[]>>({});

  constructor() {
    this.route.data.subscribe((data) => {
      const key = (data['section'] as string) || 'plans';
      this.key.set(key);
      this.section.set(sectionFor(key));
      this.status.set(key === 'reports' ? REPORTS[0] : '');
      this.form.set({});
      this.detail.set('');
      this.reload();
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
        ['Total requests', 'requestsTotal', 'kpi-blue', 'assignment'],
        ['Pending approval', 'requestsPending', 'kpi-amber', 'hourglass_top'],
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
    this.form.set({});
    this.formOpen.set(true);
  }

  protected closeForm(): void {
    this.formOpen.set(false);
  }

  protected reload(): void {
    if (this.key() === 'configuration') {
      this.rows.set(this.lookups()['approvalRules'] || []);
      return;
    }
    this.loading.set(true);
    this.error.set('');
    const path = this.key() === 'reports' ? `/reports/${this.status() || REPORTS[0]}` : this.section().path;
    this.api.list(path, { search: this.search(), status: this.key() === 'reports' ? undefined : this.status() }).subscribe({
      next: (data) => {
        const items = (data['items'] as Record<string, unknown>[]) || data.items || [];
        this.rows.set(items);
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

  protected patch(key: string, value: unknown): void {
    this.form.update((form) => ({ ...form, [key]: value }));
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
