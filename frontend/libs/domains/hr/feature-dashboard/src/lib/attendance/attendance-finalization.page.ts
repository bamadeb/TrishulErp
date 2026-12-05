import { DatePipe, DecimalPipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  ChangeDetectorRef,
  Component,
  computed,
  inject,
  NgZone,
  OnInit,
  signal,
  viewChild,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatCheckbox } from '@angular/material/checkbox';
import {
  MAT_DIALOG_DATA,
  MatDialog,
  MatDialogActions,
  MatDialogRef,
  MatDialogClose,
  MatDialogContent,
  MatDialogTitle,
} from '@angular/material/dialog';
import { provideNativeDateAdapter } from '@angular/material/core';
import { MatDatepicker, MatDatepickerInput } from '@angular/material/datepicker';
import { MatFormField, MatHint, MatLabel, MatPrefix } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatMenu, MatMenuItem, MatMenuTrigger } from '@angular/material/menu';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatSnackBar } from '@angular/material/snack-bar';
import { MatTooltip } from '@angular/material/tooltip';
import { Router } from '@angular/router';
import { AuthStore } from '@trishul/core-auth';
import {
  ATTENDANCE_FINALIZE_PERMISSION,
  AttendanceApi,
  FinalizationAssignee,
  FinalizationChecklistItem,
  FinalizationFollowupWrite,
  FinalizationGroupBy,
  FinalizationGroupRow,
  FinalizationKpi,
  FinalizationRowStatus,
  FinalizationSummary,
  FollowupStatus,
} from '@trishul/hr-data-access';
import { confirmAction } from '@trishul/shared-ui';
import { filter } from 'rxjs';
import { FinalizationTab } from './attendance.models';

const MONTH_LABELS = [
  'Jan',
  'Feb',
  'Mar',
  'Apr',
  'May',
  'Jun',
  'Jul',
  'Aug',
  'Sep',
  'Oct',
  'Nov',
  'Dec',
] as const;

interface FinalizeLockDialogData {
  month: string;
  period: string;
  employees: number;
  present: number;
  absent: number;
  leave: number;
  halfDay: number;
  exceptions: number;
  pendingRegularization: number;
  departments: number;
  validation: string[];
  overrideRequired: boolean;
}

@Component({
  selector: 'trishul-finalize-lock-dialog',
  imports: [
    FormsModule,
    MatDialogTitle,
    MatDialogContent,
    MatDialogActions,
    MatDialogClose,
    MatButton,
    MatFormField,
    MatHint,
    MatLabel,
    MatInput,
    DecimalPipe,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>Finalize &amp; Lock Attendance</h2>
    <mat-dialog-content>
      <dl class="facts">
        <div><dt>Attendance Period</dt><dd>{{ data.period }}</dd></div>
        <div><dt>Payroll Month</dt><dd>{{ data.month }}</dd></div>
        <div><dt>Total Employees</dt><dd>{{ data.employees | number }}</dd></div>
        <div><dt>Total Present</dt><dd>{{ data.present | number }}</dd></div>
        <div><dt>Total Absent</dt><dd>{{ data.absent | number }}</dd></div>
        <div><dt>Total Leave</dt><dd>{{ data.leave | number }}</dd></div>
        <div><dt>Total Half Day</dt><dd>{{ data.halfDay | number }}</dd></div>
        <div><dt>Total Exceptions</dt><dd>{{ data.exceptions | number }}</dd></div>
        <div><dt>Pending Approvals</dt><dd>{{ data.pendingRegularization | number }}</dd></div>
        <div><dt>Departments Covered</dt><dd>{{ data.departments | number }}</dd></div>
      </dl>
      <ul class="checks">
        @for (line of data.validation; track line) {
          <li>{{ line }}</li>
        }
      </ul>
      @if (data.overrideRequired) {
        <mat-form-field class="reason" appearance="outline">
          <mat-label>HR cutoff / override reason</mat-label>
          <textarea matInput rows="3" maxlength="500" [(ngModel)]="reason"></textarea>
          <mat-hint>Required while approvals, exceptions, or department verification remain open. {{ reason.length }}/500</mat-hint>
        </mat-form-field>
      }
      <p>
        Confirming locks this attendance cycle. Pending regularization requests stay pending, original attendance
        results are preserved, and a later correction requires an authorized unlock with a reason.
      </p>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button type="button" [mat-dialog-close]="false">Cancel</button>
      <button mat-flat-button color="primary" type="button" [disabled]="!canConfirm" (click)="confirm()">
        Confirm &amp; Lock Attendance
      </button>
    </mat-dialog-actions>
  `,
  styles: `
    .facts { display: grid; grid-template-columns: 1fr 1fr; gap: 0.35rem 1rem; margin: 0 0 0.8rem; }
    .facts div { display: flex; justify-content: space-between; gap: 0.5rem; }
    .facts dt { color: #64748b; }
    .facts dd { margin: 0; font-weight: 700; }
    .checks { margin: 0 0 0.8rem; padding-left: 1.1rem; color: #334155; }
    .reason { width: 100%; margin-bottom: 0.4rem; }
    p { margin: 0; line-height: 1.45; }
  `,
})
class FinalizeLockDialog {
  private readonly dialogRef = inject(MatDialogRef<FinalizeLockDialog, string | false>);
  protected readonly data = inject<FinalizeLockDialogData>(MAT_DIALOG_DATA);
  protected reason = '';

  protected get canConfirm(): boolean {
    return !this.data.overrideRequired || this.reason.trim().length >= 10;
  }

  protected confirm(): void {
    if (!this.canConfirm) return;
    this.dialogRef.close(this.reason.trim());
  }
}

@Component({
  selector: 'trishul-unlock-attendance-dialog',
  imports: [FormsModule, MatDialogTitle, MatDialogContent, MatDialogActions, MatDialogClose, MatButton, MatFormField, MatHint, MatLabel, MatInput],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>Unlock attendance</h2>
    <mat-dialog-content>
      <p>Unlocking keeps the previous snapshot in the audit history and requires a reason.</p>
      <mat-form-field class="reason" appearance="outline">
        <mat-label>Unlock reason</mat-label>
        <textarea matInput rows="3" maxlength="500" [(ngModel)]="reason"></textarea>
        <mat-hint>{{ reason.length }}/500</mat-hint>
      </mat-form-field>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button type="button" [mat-dialog-close]="false">Cancel</button>
      <button mat-flat-button color="primary" type="button" [disabled]="reason.trim().length < 10" (click)="confirm()">
        Unlock
      </button>
    </mat-dialog-actions>
  `,
  styles: `
    .reason { width: 100%; }
    p { margin: 0 0 0.8rem; line-height: 1.45; }
  `,
})
class UnlockAttendanceDialog {
  private readonly dialogRef = inject(MatDialogRef<UnlockAttendanceDialog, string | false>);
  protected reason = '';

  protected confirm(): void {
    if (this.reason.trim().length < 10) return;
    this.dialogRef.close(this.reason.trim());
  }
}

const EMPTY_KPI: FinalizationKpi = {
  totalEmployees: 0,
  attendanceReady: 0,
  withExceptions: 0,
  pendingRegularization: 0,
  finalized: 0,
};

/** Attendance Finalization — API-backed monthly readiness and lock. */
@Component({
  selector: 'trishul-attendance-finalization-page',
  imports: [
    DecimalPipe,
    DatePipe,
    FormsModule,
    MatButton,
    MatCheckbox,
    MatFormField,
    MatIcon,
    MatIconButton,
    MatInput,
    MatDatepicker,
    MatDatepickerInput,
    MatMenu,
    MatMenuItem,
    MatMenuTrigger,
    MatOption,
    MatPrefix,
    MatProgressBar,
    MatSelect,
    MatTooltip,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  providers: [provideNativeDateAdapter()],
  templateUrl: './attendance-finalization.page.html',
  styleUrl: './attendance-finalization.page.scss',
})
export class AttendanceFinalizationPage implements OnInit {
  private readonly api = inject(AttendanceApi);
  private readonly auth = inject(AuthStore);
  private readonly snackBar = inject(MatSnackBar);
  private readonly dialog = inject(MatDialog);
  private readonly router = inject(Router);
  private readonly zone = inject(NgZone);
  private readonly cdr = inject(ChangeDetectorRef);
  private readonly picker = viewChild(MatDatepicker);

  protected readonly canLockAttendance = this.auth.hasPermission(ATTENDANCE_FINALIZE_PERMISSION);

  private readonly now = new Date();
  protected readonly year = signal(this.now.getFullYear());
  protected readonly monthIndex = signal(this.now.getMonth());

  protected readonly contentTab = signal<FinalizationTab>('department');
  protected readonly search = signal('');
  protected readonly groupFilter = signal('');
  protected readonly statusFilter = signal<FinalizationRowStatus | ''>('');
  protected readonly selectedIds = signal<Set<number>>(new Set());
  protected readonly menuRow = signal<FinalizationGroupRow | null>(null);

  protected readonly loading = signal(false);
  protected readonly error = signal('');
  protected readonly locking = signal(false);
  protected readonly savingId = signal<string | null>(null);
  protected readonly reminding = signal(false);

  protected readonly kpi = signal<FinalizationKpi>(EMPTY_KPI);
  protected readonly summary = signal<FinalizationSummary | null>(null);
  protected readonly checklist = signal<FinalizationChecklistItem[]>([]);
  protected readonly groups = signal<FinalizationGroupRow[]>([]);
  protected readonly assignees = signal<FinalizationAssignee[]>([]);
  protected readonly openItemId = signal<string | null>(null);
  protected readonly sideTab = signal<'tasks' | 'history'>('tasks');
  protected readonly drafts = signal<Record<string, FollowupDraft>>({});
  protected readonly canFinalize = signal(false);
  protected readonly canUnlock = signal(false);
  protected readonly unlockBlock = signal('');
  protected readonly isFinalized = signal(false);

  protected readonly overrideRequired = computed(() => {
    const summary = this.summary();
    const openFollowUp = this.checklist().some(
      (item) => (item.id === 'ready' || item.id === 'pending' || item.id === 'exceptions' || item.id === 'regularization') && !item.done,
    );
    return openFollowUp || (summary?.pendingRegularization ?? 0) > 0 || (summary?.withExceptions ?? 0) > 0;
  });

  protected periodLabel(): string {
    const summary = this.summary();
    if (!summary?.periodStart || !summary.periodEnd) return this.monthLabel();
    const start = new Date(summary.periodStart);
    const end = new Date(summary.periodEnd);
    const format = new Intl.DateTimeFormat('en-GB', { day: '2-digit', month: 'short', year: 'numeric' });
    return `${format.format(start)} – ${format.format(end)}`;
  }

  protected readonly blockingReasons = computed(() =>
    this.checklist()
      .filter((item) => item.blocksLock !== false && !item.done)
      .map((item) => item.detail || item.label),
  );

  protected readonly monthLabel = computed(
    () => `${MONTH_LABELS[this.monthIndex()]!} ${this.year()}`,
  );

  protected readonly pickedMonth = computed(() => new Date(this.year(), this.monthIndex(), 1));

  protected readonly groupLabel = computed(() =>
    this.contentTab() === 'department' ? 'Department' : 'Location',
  );

  protected readonly groupOptions = computed(() =>
    [...new Set(this.groups().map((row) => row.name))].sort((a, b) => a.localeCompare(b)),
  );

  protected readonly filteredRows = computed(() => {
    const q = this.search().trim().toLowerCase();
    const group = this.groupFilter();
    const status = this.statusFilter();
    return this.groups().filter((row) => {
      if (group && row.name !== group) return false;
      if (status && row.status !== status) return false;
      if (!q) return true;
      return row.name.toLowerCase().includes(q);
    });
  });

  protected readonly allSelected = computed(() => {
    const rows = this.filteredRows();
    return rows.length > 0 && rows.every((row) => this.selectedIds().has(row.id));
  });

  protected readonly someSelected = computed(() => {
    const rows = this.filteredRows();
    const selected = rows.filter((row) => this.selectedIds().has(row.id)).length;
    return selected > 0 && selected < rows.length;
  });

  protected readonly checklistDoneCount = computed(
    () => this.checklist().filter((item) => item.done).length,
  );

  protected readonly pendingGroups = computed(
    () => this.groups().filter((row) => row.status === 'Pending').length,
  );

  protected readonly overallStatus = computed(() => {
    if (this.isFinalized()) return 'Finalized & Locked';
    if (this.checklist().length > 0 && this.checklist().every((item) => item.done)) return 'Ready';
    return 'In Progress';
  });

  protected readonly notificationHistory = computed(() =>
    this.checklist()
      .flatMap((item) =>
        item.reminders.map((entry) => ({
          ...entry,
          task: taskTitle(item.id),
        })),
      )
      .sort((left, right) => right.id - left.id),
  );

  ngOnInit(): void {
    this.reload();
  }

  protected setTab(tab: FinalizationTab): void {
    this.contentTab.set(tab);
    this.search.set('');
    this.groupFilter.set('');
    this.statusFilter.set('');
    this.selectedIds.set(new Set());
    this.reload();
  }

  protected shiftMonth(delta: number): void {
    const date = new Date(this.year(), this.monthIndex() + delta, 1);
    this.year.set(date.getFullYear());
    this.monthIndex.set(date.getMonth());
    this.selectedIds.set(new Set());
    this.reload();
  }

  protected openPicker(): void {
    this.picker()?.open();
  }

  protected onMonthPicked(value: Date, picker: MatDatepicker<Date>): void {
    picker.close();
    if (value.getFullYear() === this.year() && value.getMonth() === this.monthIndex()) return;
    this.year.set(value.getFullYear());
    this.monthIndex.set(value.getMonth());
    this.selectedIds.set(new Set());
    this.reload();
  }

  protected onSearch(value: string): void {
    this.search.set(value);
  }

  protected onGroupFilter(value: string): void {
    this.groupFilter.set(value);
  }

  protected onStatusFilter(value: FinalizationRowStatus | ''): void {
    this.statusFilter.set(value);
  }

  protected isSelected(id: number): boolean {
    return this.selectedIds().has(id);
  }

  protected toggleRow(id: number, checked: boolean): void {
    this.selectedIds.update((set) => {
      const next = new Set(set);
      if (checked) next.add(id);
      else next.delete(id);
      return next;
    });
  }

  protected toggleAll(checked: boolean): void {
    this.selectedIds.update((set) => {
      const next = new Set(set);
      for (const row of this.filteredRows()) {
        if (checked) next.add(row.id);
        else next.delete(row.id);
      }
      return next;
    });
  }

  protected refresh(): void {
    this.reload();
  }

  protected exportExcel(): void {
    const rows = this.filteredRows();
    if (!rows.length) {
      this.snackBar.open('No rows to export.', 'OK', { duration: 2000 });
      return;
    }
    const label = this.groupLabel();
    const header = [
      label,
      'Employees',
      'Present',
      'Absent',
      'Leave',
      'Exceptions',
      'Pending Regularization',
      'Readiness %',
      'Status',
    ];
    const lines = [
      header.join(','),
      ...rows.map((row) =>
        [
          csv(row.name),
          row.employees,
          row.present,
          row.absent,
          row.leave,
          row.exceptions,
          row.pendingRegularization,
          row.readiness,
          row.status,
        ].join(','),
      ),
    ];
    const blob = new Blob([lines.join('\n')], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `attendance-finalization-${this.year()}-${String(this.monthIndex() + 1).padStart(2, '0')}.csv`;
    a.click();
    URL.revokeObjectURL(url);
    this.snackBar.open(`Exported ${rows.length} ${label.toLowerCase()}(s).`, 'OK', { duration: 2200 });
  }

  protected viewDetails(row?: FinalizationGroupRow | null): void {
    const target = row ?? this.menuRow();
    if (!target) return;
    const groupBy = this.contentTab();
    const queryParams =
      groupBy === 'department'
        ? { department: target.name, year: this.year(), month: this.monthIndex() + 1 }
        : { location: target.name, year: this.year(), month: this.monthIndex() + 1 };
    void this.router.navigate(['/hr/attendance/monthly-muster'], { queryParams });
    this.snackBar.open(
      `${target.name}: ${target.readiness}% ready · ${target.exceptions} exception(s) · ${target.pendingRegularization} pending regularization(s)`,
      'OK',
      { duration: 3200 },
    );
  }

  protected finalizeAttendance(): void {
    if (this.locking()) return;
    if (!this.canLockAttendance) {
      this.snackBar.open('You do not have permission to finalize attendance.', 'OK', {
        duration: 3500,
      });
      return;
    }
    if (this.isFinalized()) {
      this.snackBar.open(`Attendance for ${this.monthLabel()} is already locked.`, 'OK', {
        duration: 2800,
      });
      return;
    }
    if (!this.canFinalize()) {
      const open = this.blockingReasons();
      this.snackBar.open(
        open.length
          ? `Cannot finalize yet: ${open.join(' ')}`
          : 'Cannot finalize attendance for this month yet.',
        'OK',
        { duration: 5000 },
      );
      return;
    }
    const summary = this.summary();
    this.locking.set(true);
    this.dialog
      .open<FinalizeLockDialog, FinalizeLockDialogData, boolean>(FinalizeLockDialog, {
        data: {
          month: this.monthLabel(),
          period: this.periodLabel(),
          employees: summary?.totalEmployees ?? 0,
          present: summary?.present ?? 0,
          absent: summary?.absent ?? 0,
          leave: summary?.leave ?? 0,
          halfDay: summary?.halfDay ?? 0,
          exceptions: summary?.withExceptions ?? 0,
          pendingRegularization: summary?.pendingRegularization ?? 0,
          departments: summary?.departmentsCovered ?? 0,
          validation: this.checklist().map((item) => `${item.done ? 'Passed' : 'Open'}: ${item.label}. ${item.detail}`),
          overrideRequired: this.overrideRequired(),
        },
        width: '32rem',
        autoFocus: 'dialog',
      })
      .afterClosed()
      .subscribe((confirmed) => {
      if (typeof confirmed !== 'string') {
        this.locking.set(false);
        return;
      }
      this.api.lockFinalization(this.year(), this.monthIndex() + 1, confirmed).subscribe({
        next: (result) => {
          this.locking.set(false);
          this.snackBar.open(result.message, 'OK', { duration: 3500 });
          this.reload();
        },
        error: (err: unknown) => {
          this.locking.set(false);
          this.snackBar.open(problem(err, 'Could not finalize attendance.'), 'OK', {
            duration: 4500,
          });
          this.reload();
        },
      });
    });
  }

  protected unlockAttendance(): void {
    if (this.locking() || !this.canLockAttendance || !this.isFinalized() || !this.canUnlock()) return;
    this.dialog
      .open<UnlockAttendanceDialog, void, string | false>(UnlockAttendanceDialog, { width: '28rem' })
      .afterClosed()
      .subscribe((reason) => {
        if (typeof reason !== 'string') return;
        this.locking.set(true);
        this.api.unlockFinalization(this.year(), this.monthIndex() + 1, reason).subscribe({
          next: (result) => {
            this.locking.set(false);
            this.snackBar.open(result.message, 'OK', { duration: 3500 });
            this.reload();
          },
          error: (err: unknown) => {
            this.locking.set(false);
            this.snackBar.open(problem(err, 'Could not unlock attendance.'), 'OK', { duration: 4500 });
          },
        });
      });
  }

  protected followupClass(status: FollowupStatus): string {
    return `followup ${status.toLowerCase().replace(' ', '-')}`;
  }

  protected taskTitle(id: string): string {
    return taskTitle(id);
  }

  protected ownerText(item: FinalizationChecklistItem): string {
    if (item.ownerName) return item.ownerName;
    switch (item.id) {
      case 'exceptions':
        return 'HR Attendance Officer';
      case 'regularization':
        return 'Reporting Managers';
      case 'ready':
        return 'Department Heads';
      case 'pending':
        return 'HR / Responsible Manager';
      default:
        return '';
    }
  }

  protected openLabel(id: string): string {
    switch (id) {
      case 'exceptions':
        return 'Open Exceptions';
      case 'regularization':
        return 'Open Requests';
      case 'ready':
        return 'Open Departments';
      case 'pending':
        return 'View Missing Data';
      default:
        return 'Open';
    }
  }

  protected taskCount(item: FinalizationChecklistItem): number | null {
    if (item.done) return null;
    if (item.id === 'exceptions') return this.kpi().withExceptions;
    if (item.id === 'regularization') return this.kpi().pendingRegularization;
    if (item.id === 'ready') return this.groups().filter((row) => row.status !== 'Ready').length;
    return null;
  }

  protected dueText(item: FinalizationChecklistItem): string {
    if (item.done) return '';
    return formatDue(item.dueDate || this.defaultDue());
  }

  protected alertState(item: FinalizationChecklistItem): 'sent' | 'failed' | null {
    if (item.reminders.some((entry) => entry.status === 'Sent')) return 'sent';
    if (item.reminders.some((entry) => entry.status === 'Failed')) return 'failed';
    return null;
  }

  private defaultDue(): string {
    const today = new Date();
    const inViewedMonth =
      today.getFullYear() === this.year() && today.getMonth() === this.monthIndex();
    const due = inViewedMonth ? today : new Date(this.year(), this.monthIndex() + 1, 0);
    const pad = (value: number) => String(value).padStart(2, '0');
    return `${due.getFullYear()}-${pad(due.getMonth() + 1)}-${pad(due.getDate())}`;
  }

  protected toggleItem(id: string): void {
    this.openItemId.update((current) => (current === id ? null : id));
  }

  protected draft(id: string): FollowupDraft {
    return this.drafts()[id] ?? { ownerUserId: null, dueDate: '', comment: '' };
  }

  protected patchDraft(id: string, patch: Partial<FollowupDraft>): void {
    this.drafts.update((current) => ({
      ...current,
      [id]: {
        ...(current[id] ?? { ownerUserId: null, dueDate: '', comment: '' }),
        ...patch,
      },
    }));
  }

  protected openModule(item: FinalizationChecklistItem): void {
    if (!item.route) return;
    const year = this.year();
    const month = this.monthIndex() + 1;
    const last = new Date(year, month, 0).getDate();
    const pad = (value: number) => String(value).padStart(2, '0');
    void this.router.navigate([item.route], {
      queryParams: {
        year,
        month,
        from: `${year}-${pad(month)}-01`,
        to: `${year}-${pad(month)}-${pad(last)}`,
      },
    });
  }

  protected saveFollowup(item: FinalizationChecklistItem): void {
    const draft = this.draft(item.id);
    const body: FinalizationFollowupWrite = {
      year: this.year(),
      month: this.monthIndex() + 1,
      checklistId: item.id,
      ownerUserId: draft.ownerUserId,
      dueDate: draft.dueDate || null,
      comment: draft.comment,
    };
    this.savingId.set(item.id);
    this.api.saveFinalizationFollowup(body).subscribe({
      next: (updated) => {
        this.zone.run(() => {
          this.checklist.update((items) => items.map((entry) => (entry.id === updated.id ? updated : entry)));
          this.savingId.set(null);
          this.snackBar.open('Follow-up saved. Checklist completion still comes from attendance records.', 'OK', {
            duration: 2800,
          });
          this.cdr.markForCheck();
        });
      },
      error: (err: unknown) => {
        this.zone.run(() => {
          this.savingId.set(null);
          this.snackBar.open(problem(err, 'Could not save the follow-up.'), 'OK', { duration: 4000 });
          this.cdr.markForCheck();
        });
      },
    });
  }

  protected remind(item?: FinalizationChecklistItem): void {
    const label = item ? item.label : 'every open checklist item';
    confirmAction(this.dialog, {
      title: item ? 'Send reminder?' : 'Remind all open items?',
      message: `This records a reminder for ${label}. It does not approve requests or resolve exceptions. A reminder already recorded today for the same person is skipped.`,
      confirmText: item ? 'Send Reminder' : 'Remind All',
    })
      .pipe(filter(Boolean))
      .subscribe(() => {
        this.reminding.set(true);
        this.api
          .remindFinalization({
            year: this.year(),
            month: this.monthIndex() + 1,
            checklistId: item?.id ?? null,
          })
          .subscribe({
            next: (result) => {
              this.zone.run(() => {
                this.reminding.set(false);
                this.snackBar.open(result.message, 'OK', { duration: 4500 });
                this.reload();
              });
            },
            error: (err: unknown) => {
              this.zone.run(() => {
                this.reminding.set(false);
                this.snackBar.open(problem(err, 'Could not send reminders.'), 'OK', { duration: 4000 });
                this.cdr.markForCheck();
              });
            },
          });
      });
  }

  protected statusClass(status: FinalizationRowStatus): string {
    switch (status) {
      case 'Ready':
        return 'status ready';
      case 'Review':
        return 'status review';
      case 'Pending':
        return 'status pending';
    }
  }

  protected statusIcon(status: FinalizationRowStatus): string {
    switch (status) {
      case 'Ready':
        return 'check_circle';
      case 'Review':
        return 'schedule';
      case 'Pending':
        return 'hourglass_empty';
    }
  }

  protected readinessTone(value: number): string {
    if (value >= 90) return 'high';
    if (value >= 80) return 'mid';
    return 'low';
  }

  private reload(): void {
    this.loading.set(true);
    this.error.set('');
    const groupBy: FinalizationGroupBy =
      this.contentTab() === 'department' ? 'department' : 'location';
    this.api
      .finalization({
        year: this.year(),
        month: this.monthIndex() + 1,
        groupBy,
      })
      .subscribe({
        next: (page) => {
          this.zone.run(() => {
            this.kpi.set(page.kpi);
            this.summary.set(page.summary);
            this.checklist.set(page.checklist);
            this.groups.set(page.groups);
            this.assignees.set(page.assignees ?? []);
            this.drafts.set(draftsFrom(page.checklist));
            this.canFinalize.set(page.canFinalize);
            this.canUnlock.set(page.canUnlock);
            this.unlockBlock.set(page.unlockBlock);
            this.isFinalized.set(page.isFinalized);
            this.loading.set(false);
            this.cdr.markForCheck();
          });
        },
        error: (err: unknown) => {
          this.zone.run(() => {
            this.loading.set(false);
            this.kpi.set(EMPTY_KPI);
            this.summary.set(null);
            this.checklist.set([]);
            this.groups.set([]);
            this.assignees.set([]);
            this.drafts.set({});
            this.canFinalize.set(false);
            this.canUnlock.set(false);
            this.unlockBlock.set('');
            this.isFinalized.set(false);
            this.error.set(problem(err, 'Attendance finalization could not be loaded.'));
            this.cdr.markForCheck();
          });
        },
      });
  }
}

function taskTitle(id: string): string {
  switch (id) {
    case 'processed':
      return 'Attendance Processing';
    case 'exceptions':
      return 'Exception Review';
    case 'regularization':
      return 'Regularization Approval';
    case 'ready':
      return 'Department Verification';
    case 'pending':
      return 'Attendance Data Validation';
    default:
      return id;
  }
}

function formatDue(iso: string): string {
  const [year, month, day] = iso.split('-').map(Number);
  if (!year || !month || !day) return iso;
  return new Intl.DateTimeFormat('en-GB', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
  }).format(new Date(year, month - 1, day));
}

function draftsFrom(items: FinalizationChecklistItem[]): Record<string, FollowupDraft> {
  return Object.fromEntries(
    items.map((item) => [
      item.id,
      {
        ownerUserId: item.ownerUserId,
        dueDate: item.dueDate ?? '',
        comment: item.comment ?? '',
      },
    ]),
  );
}

interface FollowupDraft {
  ownerUserId: number | null;
  dueDate: string;
  comment: string;
}

function csv(value: string): string {
  if (/[",\n]/.test(value)) return `"${value.replace(/"/g, '""')}"`;
  return value;
}

function problem(error: unknown, fallback: string): string {
  const detail = (error as { error?: { detail?: string; title?: string } })?.error;
  if (typeof detail?.detail === 'string' && detail.detail) return detail.detail;
  if (typeof detail?.title === 'string' && detail.title) return detail.title;
  return fallback;
}
