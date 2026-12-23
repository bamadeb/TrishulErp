import { DatePipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatDialog } from '@angular/material/dialog';
import { MatFormField, MatHint, MatLabel, MatPrefix } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatPaginator, PageEvent } from '@angular/material/paginator';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatSnackBar } from '@angular/material/snack-bar';
import { MatTableModule } from '@angular/material/table';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { AuthStore } from '@trishul/core-auth';
import {
  FormerEmployeesApi,
  RehireApprovalItem,
  RehireRequestDetail,
  RehireRequestRow,
  RehireStatus,
} from '@trishul/hr-data-access';
import { RehireRejectDialog } from './rehire-reject.dialog';

@Component({
  selector: 'trishul-rehire-requests-page',
  imports: [
    DatePipe,
    FormsModule,
    RouterLink,
    MatTableModule,
    MatPaginator,
    MatProgressBar,
    MatFormField,
    MatHint,
    MatLabel,
    MatPrefix,
    MatInput,
    MatSelect,
    MatOption,
    MatButton,
    MatIconButton,
    MatIcon,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './rehire-requests.page.html',
  styleUrl: './rehire-requests.page.scss',
})
export class RehireRequestsPage {
  private readonly api = inject(FormerEmployeesApi);
  private readonly snack = inject(MatSnackBar);
  private readonly route = inject(ActivatedRoute);
  private readonly auth = inject(AuthStore);
  private readonly dialog = inject(MatDialog);

  protected readonly columns = [
    'fullName',
    'previousExitReason',
    'requestDate',
    'proposedJoiningDate',
    'department',
    'initiatedBy',
    'pendingWith',
    'status',
    'actions',
  ];
  protected readonly loading = signal(false);
  protected readonly rows = signal<RehireRequestRow[]>([]);
  protected readonly total = signal(0);
  protected readonly page = signal(1);
  protected readonly pageSize = signal(10);
  protected readonly search = signal('');
  protected readonly status = signal<RehireStatus | ''>('');
  protected readonly review = signal<RehireRequestDetail | null>(null);
  protected readonly remarks = signal('');
  protected readonly saving = signal(false);
  private searchTimer: ReturnType<typeof setTimeout> | undefined;

  constructor() {
    const search = this.route.snapshot.queryParamMap.get('search');
    if (search) this.search.set(search);
    this.load();
  }

  protected onSearch(value: string): void {
    this.search.set(value);
    if (this.searchTimer) {
      clearTimeout(this.searchTimer);
    }
    this.searchTimer = setTimeout(() => this.apply(), 250);
  }

  protected apply(): void {
    if (this.searchTimer) {
      clearTimeout(this.searchTimer);
      this.searchTimer = undefined;
    }
    this.page.set(1);
    this.load();
  }

  protected onPage(event: PageEvent): void {
    this.page.set(event.pageIndex + 1);
    this.pageSize.set(event.pageSize);
    this.load();
  }

  protected initials(name: string): string {
    return name
      .split(' ')
      .filter(Boolean)
      .slice(0, 2)
      .map((part) => part[0]?.toUpperCase() ?? '')
      .join('');
  }

  protected stageLabel(row: RehireRequestRow): string {
    if (row.status === 'Approved') return row.activated ? 'Activated' : 'Approved – Activation Pending';
    if (row.status === 'Rejected') return 'Rejected';
    if (row.stage === 'HrApproval') return 'Pending HR Approval';
    return 'Pending HOD Approval';
  }

  protected statusTone(row: RehireRequestRow): string {
    if (row.status === 'Approved') return 'Approved';
    if (row.status === 'Rejected') return 'Rejected';
    if (row.stage === 'HrApproval') return 'HrApproval';
    return 'HodApproval';
  }

  protected isAssignedHrApprover(row: RehireRequestRow): boolean {
    const user = this.auth.user();
    if (!user || row.stage !== 'HrApproval' || row.status !== 'Pending') return false;
    if (row.hrApproverUserId != null) return user.id === row.hrApproverUserId;
    return user.employeeId != null && user.employeeId === row.hrApproverEmployeeId;
  }

  protected canHrDecide(row: RehireRequestRow): boolean {
    return row.canDecide && this.isAssignedHrApprover(row);
  }

  protected awaitingAssignedHr(row: RehireRequestRow): boolean {
    return row.stage === 'HrApproval' && row.status === 'Pending' && !this.canHrDecide(row);
  }

  protected historyAction(status: RehireApprovalItem['status']): string {
    if (status === 'Approved') return 'Approved';
    if (status === 'Rejected') return 'Rejected';
    if (status === 'Cancelled') return 'Cancelled';
    if (status === 'Waiting') return 'Waiting';
    return 'Pending';
  }

  protected closeReview(): void {
    this.review.set(null);
    this.remarks.set('');
  }

  protected openReview(row: RehireRequestRow): void {
    this.remarks.set('');
    this.api.requestDetail(row.id).subscribe({
      next: (detail) => this.review.set(detail),
      error: () => this.snack.open('Could not open the rehire request.', 'OK', { duration: 4000 }),
    });
  }

  protected approve(row: RehireRequestRow): void {
    if (row.stage === 'HrApproval' && !this.canHrDecide(row)) {
      this.snack.open('You are not authorized to approve this rehire request. Only the assigned HR approver can take action.', 'OK', {
        duration: 5000,
      });
      return;
    }
    if (this.saving()) return;
    this.saving.set(true);
    const note = row.stage === 'HrApproval' ? this.remarks().trim() || null : null;
    this.api.approve(row.id, note).subscribe({
      next: (updated) => {
        this.saving.set(false);
        this.closeReview();
        this.snack.open(
          updated.status === 'Approved'
            ? updated.activated
              ? `${row.fullName} is activated and available in Active Employees.`
              : `${row.fullName} is approved. Activation is still pending.`
            : 'Department HOD approved. Waiting for HR final approval.',
          'OK',
          { duration: 4000 },
        );
        this.load();
      },
      error: (error: { error?: { detail?: string } }) => {
        this.saving.set(false);
        this.snack.open(error.error?.detail || 'Could not approve the request.', 'OK', { duration: 5000 });
      },
    });
  }

  protected reject(row: RehireRequestRow): void {
    if (row.stage === 'HrApproval') {
      if (!this.canHrDecide(row)) {
        this.snack.open('You are not authorized to approve this rehire request. Only the assigned HR approver can take action.', 'OK', {
          duration: 5000,
        });
        return;
      }
      this.openRejectDialog(row);
      return;
    }
    this.submitReject(row, null);
  }

  private openRejectDialog(row: RehireRequestRow): void {
    this.dialog
      .open(RehireRejectDialog, {
        width: '28rem',
        data: { fullName: row.fullName, employeeCode: row.employeeCode, remarks: this.remarks() },
      })
      .afterClosed()
      .subscribe((note: string | null | undefined) => {
        if (!note) return;
        this.remarks.set(note);
        this.submitReject(row, note);
      });
  }

  private submitReject(row: RehireRequestRow, remarks: string | null): void {
    if (this.saving()) return;
    this.saving.set(true);
    this.api.reject(row.id, remarks).subscribe({
      next: () => {
        this.saving.set(false);
        this.closeReview();
        this.snack.open('Rehire request rejected.', 'OK', { duration: 4000 });
        this.load();
      },
      error: (error: { error?: { detail?: string } }) => {
        this.saving.set(false);
        this.snack.open(error.error?.detail || 'Could not reject the request.', 'OK', { duration: 5000 });
      },
    });
  }

  private load(): void {
    this.loading.set(true);
    this.api.requests(this.page(), this.pageSize(), this.status(), this.search().trim() || undefined).subscribe({
      next: (page) => {
        this.rows.set(page.items);
        this.total.set(page.total);
        this.loading.set(false);
      },
      error: () => {
        this.loading.set(false);
        this.snack.open('Could not load rehire requests.', 'OK', { duration: 4000 });
      },
    });
  }
}
