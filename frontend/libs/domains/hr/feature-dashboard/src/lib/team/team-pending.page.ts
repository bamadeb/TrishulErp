import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { MatIcon } from '@angular/material/icon';
import { Router, RouterLink } from '@angular/router';
import { AuthStore } from '@trishul/core-auth';
import {
  FormerEmployeesApi,
  RecruitmentApprovalDetail,
  RecruitmentQueueQuery,
  RehireRequestDetail,
  RehireRequestRow,
  ReopeningApprovalRow,
  TeamApi,
  TeamPending,
} from '@trishul/hr-data-access';

type ApprovalTab = 'leave' | 'attendance' | 'recruitment' | 'rehire';
type RecruitmentPane = 'selection' | 'reopening';

@Component({
  selector: 'trishul-team-pending-page',
  imports: [MatIcon, RouterLink],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './team-pending.page.html',
  styleUrl: './team.scss',
})
export class TeamPendingPage {
  private readonly api = inject(TeamApi);
  private readonly rehireApi = inject(FormerEmployeesApi);
  private readonly router = inject(Router);
  private readonly auth = inject(AuthStore);
  protected readonly data = signal<TeamPending | null>(null);
  protected readonly error = signal('');
  protected readonly tab = signal<ApprovalTab>('leave');
  protected readonly recruitmentPane = signal<RecruitmentPane>('selection');
  protected readonly reopenRow = signal<ReopeningApprovalRow | null>(null);
  protected readonly search = signal('');
  protected readonly leaveSearch = signal('');
  protected readonly attendanceSearch = signal('');
  protected readonly departmentId = signal<number | ''>('');
  protected readonly status = signal('');
  protected readonly dateFrom = signal('');
  protected readonly dateTo = signal('');
  protected readonly page = signal(1);
  protected readonly pageSize = 10;
  protected readonly detail = signal<RecruitmentApprovalDetail | null>(null);
  protected readonly detailTab = signal<'details' | 'interview' | 'recommendation' | 'history'>('details');
  protected readonly detailError = signal('');
  protected readonly remarks = signal('');
  protected readonly confirmApprove = signal(false);
  protected readonly saving = signal(false);
  protected readonly rehireSearch = signal('');
  protected readonly rehireReview = signal<RehireRequestDetail | null>(null);

  constructor() {
    this.load();
  }

  protected load(): void {
    const department = this.departmentId();
    const query: RecruitmentQueueQuery = {
      search: this.search(),
      departmentId: department === '' ? null : department,
      status: this.status() || undefined,
      dateFrom: this.dateFrom() || undefined,
      dateTo: this.dateTo() || undefined,
      page: this.page(),
      pageSize: this.pageSize,
    };
    this.api.pending(query).subscribe({
      next: (pending) => {
        this.data.set(pending);
        this.error.set('');
      },
      error: () => this.error.set('Pending approvals could not be loaded.'),
    });
  }

  protected setTab(tab: ApprovalTab): void {
    this.tab.set(tab);
  }

  protected applyFilters(): void {
    this.page.set(1);
    this.tab.set('recruitment');
    this.load();
  }

  protected showPage(page: number): void {
    this.page.set(page);
    this.load();
  }

  protected pages(): number[] {
    const total = this.data()?.recruitment.total ?? 0;
    const count = Math.max(Math.ceil(total / this.pageSize), 1);
    return Array.from({ length: count }, (_, index) => index + 1);
  }

  protected matches(row: { employeeCode: string; employeeName: string; department: string; subject: string }, query: string): boolean {
    const needle = query.trim().toLowerCase();
    if (!needle) return true;
    return [row.employeeCode, row.employeeName, row.department, row.subject].join(' ').toLowerCase().includes(needle);
  }

  protected leaveRows() {
    return (this.data()?.leave ?? []).filter((row) => this.matches(row, this.leaveSearch()));
  }

  protected attendanceRows() {
    return (this.data()?.regularization ?? []).filter((row) => this.matches(row, this.attendanceSearch()));
  }

  protected rehireRows(): RehireRequestRow[] {
    const needle = this.rehireSearch().trim().toLowerCase();
    const rows = this.data()?.rehire.items ?? [];
    if (!needle) return rows;
    return rows.filter((row) =>
      [row.fullName, row.employeeCode, row.previousDepartment, row.department, row.previousExitReason, row.initiatedBy, row.pendingWith]
        .join(' ')
        .toLowerCase()
        .includes(needle),
    );
  }

  protected rehirePending(): number {
    return this.data()?.rehire.total ?? 0;
  }

  protected canHrDecide(row: RehireRequestRow): boolean {
    const user = this.auth.user();
    if (!user || !row.canDecide || row.stage !== 'HrApproval' || row.status !== 'Pending') return false;
    if (row.hrApproverUserId != null) return user.id === row.hrApproverUserId;
    return user.employeeId != null && user.employeeId === row.hrApproverEmployeeId;
  }

  protected awaitingAssignedHr(row: RehireRequestRow): boolean {
    return row.stage === 'HrApproval' && row.status === 'Pending' && !this.canHrDecide(row);
  }

  protected rehireStage(row: RehireRequestRow): string {
    if (row.status === 'Approved') return row.activated ? 'Activated' : 'Approved – Activation Pending';
    if (row.status === 'Rejected') return 'Rejected';
    if (row.stage === 'HrApproval') return 'Pending HR Approval';
    return 'Pending HOD Approval';
  }

  protected initials(name: string): string {
    return name
      .split(' ')
      .filter(Boolean)
      .slice(0, 2)
      .map((part) => part[0]?.toUpperCase() ?? '')
      .join('');
  }

  protected openRehire(row: RehireRequestRow): void {
    this.detail.set(null);
    this.reopenRow.set(null);
    this.rehireReview.set(null);
    this.detailError.set('');
    this.remarks.set('');
    this.confirmApprove.set(false);
    this.rehireApi.requestDetail(row.id).subscribe({
      next: (detail) => this.rehireReview.set(detail),
      error: () => this.detailError.set('This rehire request could not be loaded.'),
    });
  }

  protected decideRehire(approve: boolean): void {
    const row = this.rehireReview();
    if (!row || this.saving() || !row.canDecide || row.stage !== 'HodApproval') return;
    const note = this.remarks().trim();
    if (!note) {
      this.detailError.set('Enter remarks before approving or rejecting this rehire request.');
      return;
    }
    this.saving.set(true);
    this.detailError.set('');
    const request = approve ? this.rehireApi.approve(row.id, note) : this.rehireApi.reject(row.id, note);
    request.subscribe({
      next: () => {
        this.saving.set(false);
        this.closeReview();
        this.load();
      },
      error: (err) => {
        this.saving.set(false);
        this.detailError.set(this.failure(err, 'The rehire decision could not be saved.'));
      },
    });
  }

  protected openHrFinal(row: RehireRequestRow): void {
    void this.router.navigate(['/hr/employees/rehire-requests'], { queryParams: { search: row.employeeCode } });
  }

  protected selectionPending(): number {
    const recruitment = this.data()?.recruitment;
    if (!recruitment) return 0;
    return recruitment.pendingCount ?? recruitment.total;
  }

  protected reopeningPending(): number {
    return this.data()?.reopening?.total ?? 0;
  }

  protected recruitmentPending(): number {
    return this.selectionPending() + this.reopeningPending();
  }

  protected totalPending(): number {
    const pending = this.data();
    if (!pending) return 0;
    return pending.leave.length + pending.regularization.length + this.recruitmentPending() + this.rehirePending();
  }

  protected openReview(selectionId: number): void {
    this.rehireReview.set(null);
    this.detail.set(null);
    this.detailError.set('');
    this.remarks.set('');
    this.confirmApprove.set(false);
    this.detailTab.set('details');
    this.api.recruitmentDetail(selectionId).subscribe({
      next: (row) => this.detail.set(row),
      error: () => this.detailError.set('This selection could not be loaded.'),
    });
  }

  protected closeReview(): void {
    this.detail.set(null);
    this.reopenRow.set(null);
    this.rehireReview.set(null);
    this.detailError.set('');
    this.confirmApprove.set(false);
    this.saving.set(false);
  }

  protected openReopen(row: ReopeningApprovalRow): void {
    this.rehireReview.set(null);
    this.detail.set(null);
    this.reopenRow.set(row);
    this.detailError.set('');
    this.remarks.set('');
    this.confirmApprove.set(false);
    this.saving.set(false);
  }

  protected decideReopen(action: 'Approved' | 'Rejected'): void {
    const row = this.reopenRow();
    if (!row || this.saving()) return;
    const note = this.remarks().trim();
    if (!note) {
      this.detailError.set('Enter remarks before approving or rejecting this request.');
      return;
    }
    this.saving.set(true);
    this.detailError.set('');
    this.api.decideReopening(row.applicationId, action, note).subscribe({
      next: () => {
        this.saving.set(false);
        this.closeReview();
        this.load();
      },
      error: (err) => {
        this.saving.set(false);
        this.detailError.set(err?.error?.detail || 'The reopening decision could not be saved.');
      },
    });
  }

  protected stageLabel(stage: string | null | undefined, status: string): string {
    if (status === 'On Hold') return 'On Hold';
    if (stage === 'Hiring Manager') return 'Pending Hiring Manager';
    if (stage === 'HOD Approval') return 'Pending HOD Approval';
    return status || 'Pending approval';
  }

  protected decide(action: 'Approved' | 'Rejected' | 'Returned' | 'Hold'): void {
    const row = this.detail();
    if (!row || this.saving() || !row.canDecide) return;
    if (action === 'Returned' && row.stage !== 'HOD Approval') {
      this.detailError.set('Return to HR is available to the head of department.');
      return;
    }
    const note = this.remarks().trim();
    if (!note) {
      this.detailError.set('Enter remarks before approving, rejecting, returning or holding this selection.');
      return;
    }
    this.saving.set(true);
    this.detailError.set('');
    this.api.decideRecruitment(row.selectionId, action, note).subscribe({
      next: () => {
        this.saving.set(false);
        this.closeReview();
        this.load();
      },
      error: (err) => {
        this.saving.set(false);
        this.detailError.set(this.failure(err, 'The decision could not be saved.'));
      },
    });
  }

  private failure(err: unknown, fallback: string): string {
    const detail = (err as { error?: { detail?: unknown } })?.error?.detail;
    if (typeof detail === 'string' && detail.trim()) return detail;
    if (Array.isArray(detail)) {
      const message = detail
        .map((item) => item && typeof item === 'object' && 'msg' in item ? String(item.msg) : '')
        .filter(Boolean)
        .join(' ');
      if (message) return message;
    }
    return fallback;
  }

  protected day(value: string | null): string {
    if (!value) return '—';
    const date = new Date(String(value).slice(0, 10) + 'T00:00:00');
    if (Number.isNaN(date.getTime())) return value;
    return date.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
  }

  protected when(value: string | null): string {
    if (!value) return '—';
    const date = new Date(String(value).replace(' ', 'T'));
    if (Number.isNaN(date.getTime())) return value;
    return date.toLocaleString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', hour: 'numeric', minute: '2-digit' });
  }

  protected money(value: string | null): string {
    return value ? value : '—';
  }

  protected fromInput(event: Event): string {
    return (event.target as HTMLInputElement).value;
  }

  protected fromDepartment(event: Event): void {
    const value = (event.target as HTMLSelectElement).value;
    this.departmentId.set(value === '' ? '' : Number(value));
  }
}
