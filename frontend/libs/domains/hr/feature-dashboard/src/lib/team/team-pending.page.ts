import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { MatIcon } from '@angular/material/icon';
import { RouterLink } from '@angular/router';
import {
  RecruitmentApprovalDetail,
  RecruitmentQueueQuery,
  TeamApi,
  TeamPending,
} from '@trishul/hr-data-access';

type ApprovalTab = 'leave' | 'attendance' | 'recruitment';

@Component({
  selector: 'trishul-team-pending-page',
  imports: [MatIcon, RouterLink],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './team-pending.page.html',
  styleUrl: './team.scss',
})
export class TeamPendingPage {
  private readonly api = inject(TeamApi);
  protected readonly data = signal<TeamPending | null>(null);
  protected readonly error = signal('');
  protected readonly tab = signal<ApprovalTab>('leave');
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

  protected totalPending(): number {
    const pending = this.data();
    if (!pending) return 0;
    return pending.leave.length + pending.regularization.length + pending.recruitment.total;
  }

  protected openReview(selectionId: number): void {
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
    this.confirmApprove.set(false);
    this.saving.set(false);
  }

  protected decide(action: 'Approved' | 'Rejected' | 'Returned' | 'Hold'): void {
    const row = this.detail();
    if (!row || this.saving() || !row.canDecide) return;
    if (action === 'Approved' && !this.confirmApprove()) {
      this.confirmApprove.set(true);
      return;
    }
    const note = this.remarks().trim();
    if ((action === 'Rejected' || action === 'Returned') && !note) {
      this.detailError.set('Enter remarks before rejecting or returning this selection.');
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
        this.detailError.set(err?.error?.detail || 'The decision could not be saved.');
      },
    });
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
