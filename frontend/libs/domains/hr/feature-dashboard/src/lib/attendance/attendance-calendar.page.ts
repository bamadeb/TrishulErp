import { DatePipe, NgClass } from '@angular/common';
import { HttpErrorResponse } from '@angular/common/http';
import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  computed,
  effect,
  inject,
  signal,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { FormsModule } from '@angular/forms';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatFormField } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatSnackBar } from '@angular/material/snack-bar';
import { Subject, catchError, finalize, of, switchMap, tap } from 'rxjs';
import { AuthStore } from '@trishul/core-auth';
import {
  AttendanceApi,
  MineAttendanceDay,
  MineAttendanceSummary,
  RegularizationRow,
} from '@trishul/hr-data-access';
import { PageHeader, StatusBadge, StatusSeverity } from '@trishul/shared-ui';
import { AttendanceAgainstLeaveDrawer } from './attendance-against-leave-drawer';
import { AttendanceDailyDrawer } from './attendance-daily.drawer';
import {
  AttendanceRegularizeDrawer,
  RegularizeDrawerMode,
  RegularizeMonthSeed,
  regularizationViewLabel,
} from './attendance-regularize-drawer';
import { DailyAttendanceRow } from './attendance.models';

const MONTHS = [
  'January',
  'February',
  'March',
  'April',
  'May',
  'June',
  'July',
  'August',
  'September',
  'October',
  'November',
  'December',
];

interface CalendarCell {
  day: number;
  iso: string;
  tone: string;
  mark: string;
  outside: boolean;
  today: boolean;
  pending: boolean;
}

/** ESS month calendar for the signed-in employee. Data comes from GET /hr/attendance/mine. */
@Component({
  selector: 'trishul-attendance-calendar-page',
  imports: [
    DatePipe,
    NgClass,
    FormsModule,
    MatButton,
    MatFormField,
    MatIcon,
    MatIconButton,
    MatOption,
    MatProgressBar,
    MatSelect,
    PageHeader,
    StatusBadge,
    AttendanceAgainstLeaveDrawer,
    AttendanceDailyDrawer,
    AttendanceRegularizeDrawer,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './attendance-calendar.page.html',
  styleUrl: './attendance-calendar.page.scss',
})
export class AttendanceCalendarPage {
  private readonly api = inject(AttendanceApi);
  private readonly auth = inject(AuthStore);
  private readonly snackBar = inject(MatSnackBar);
  private readonly destroyRef = inject(DestroyRef);
  private readonly reload$ = new Subject<void>();
  private boundUserId: number | null = null;

  protected readonly months = MONTHS;
  protected readonly years = [2026, 2025, 2024];
  protected readonly weekdays = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
  protected readonly year = signal(new Date().getFullYear());
  protected readonly monthIndex = signal(new Date().getMonth());
  protected readonly loading = signal(false);
  protected readonly error = signal<string | null>(null);
  protected readonly monthLabel = signal('');
  protected readonly employeeName = signal('');
  protected readonly employeeCode = signal('');
  protected readonly employeeId = signal(0);
  protected readonly items = signal<MineAttendanceDay[]>([]);
  protected readonly regularizations = signal<RegularizationRow[]>([]);
  protected readonly canRegularize = signal(false);
  protected readonly summary = signal<MineAttendanceSummary>({
    present: 0,
    late: 0,
    absent: 0,
    onLeave: 0,
    offDay: 0,
    holiday: 0,
    missingPunch: 0,
  });
  protected readonly selectedIso = signal<string | null>(null);
  protected readonly drawerKeys = signal<number[]>([]);
  protected readonly drawerDate = signal<string | null>(null);
  protected readonly drawerMode = signal<RegularizeDrawerMode>('regularize');
  protected readonly againstLeaveDay = signal<MineAttendanceDay | null>(null);
  protected readonly viewRequestOpen = signal(false);

  protected readonly severities: Partial<Record<string, StatusSeverity>> = {
    Present: 'success',
    Late: 'warn',
    'Half Day': 'warn',
    'In Progress': 'info',
    'Missing Punch': 'warn',
    Absent: 'danger',
    'On Leave': 'info',
    'Off Day': 'neutral',
    Holiday: 'neutral',
    Pending: 'warn',
    Approved: 'success',
    Rejected: 'danger',
    Regularized: 'success',
  };

  protected readonly regularizationCount = computed(
    () => this.regularizations().filter((row) => row.status !== 'Rejected').length,
  );

  protected readonly offHolidayCount = computed(() => this.summary().offDay + this.summary().holiday);

  private readonly regByDate = computed(() => {
    const map = new Map<string, RegularizationRow>();
    for (const row of this.regularizations()) map.set(row.attendanceDate.slice(0, 10), row);
    return map;
  });

  protected readonly calendarCells = computed(() => {
    const year = this.year();
    const month = this.monthIndex();
    const byDate = new Map(this.items().map((row) => [row.date.slice(0, 10), row]));
    const today = toIso(new Date());
    const first = new Date(year, month, 1);
    const last = new Date(year, month + 1, 0);
    const start = new Date(year, month, 1 - first.getDay());
    const daySpan = Math.round((last.getTime() - start.getTime()) / 86_400_000) + 1;
    const cellCount = Math.ceil(daySpan / 7) * 7;
    const cells: CalendarCell[] = [];
    for (let i = 0; i < cellCount; i++) {
      const date = new Date(start.getFullYear(), start.getMonth(), start.getDate() + i);
      const iso = toIso(date);
      const outside = date.getMonth() !== month;
      const row = outside ? undefined : byDate.get(iso);
      const pending = this.regByDate().get(iso)?.status === 'Pending';
      const futureAbsent = iso > today && row?.status === 'Absent';
      cells.push({
        day: date.getDate(),
        iso,
        tone: outside || futureAbsent ? 'outside' : calendarTone(row?.status ?? null),
        mark: outside || futureAbsent ? '' : statusMark(row),
        outside,
        today: iso === today,
        pending: !outside && pending,
      });
    }
    return cells;
  });

  protected readonly selectedDay = computed(() => {
    const iso = this.selectedIso();
    if (!iso) return null;
    return this.items().find((row) => row.date.slice(0, 10) === iso) ?? null;
  });

  protected readonly selectedRequest = computed(() => {
    const iso = this.selectedIso();
    return iso ? this.regByDate().get(iso) ?? null : null;
  });

  protected readonly canRequest = computed(() => {
    const row = this.selectedDay();
    if (!row) return false;
    const action = this.dayAction(row);
    return action === 'request' || action === 'compOff' || action === 'againstLeave';
  });

  /** Pending or approved request for the selected date. A rejected request does not block a new one. */
  protected readonly activeRequest = computed(() => {
    const request = this.selectedRequest();
    if (!request || request.status === 'Rejected') return null;
    return request;
  });

  constructor() {
    this.reload$
      .pipe(
        tap(() => {
          this.loading.set(true);
          this.error.set(null);
        }),
        switchMap(() => {
          const linked = this.auth.user()?.employeeId ?? null;
          if (linked == null) {
            this.loading.set(false);
            return of(null);
          }
          return this.api.mine(this.year(), this.monthIndex() + 1).pipe(
            tap((page) => {
              if (page.employeeId !== linked) {
                this.clearMonth();
                this.error.set('Attendance could not be scoped to your employee profile.');
                return;
              }
              this.employeeId.set(page.employeeId);
              this.employeeName.set(page.employeeName);
              this.employeeCode.set(page.employeeCode);
              this.monthLabel.set(page.monthLabel);
              this.summary.set(page.summary);
              this.items.set(page.items);
              this.regularizations.set(page.regularizations ?? []);
              this.canRegularize.set(page.canRegularize !== false && !page.isMonthFinalized);
              const current = this.selectedIso();
              if (!current || !page.items.some((row) => row.date.slice(0, 10) === current)) {
                this.selectedIso.set(null);
              }
            }),
            catchError((err: unknown) => {
              this.clearMonth();
              const message = messageFrom(err);
              this.error.set(message);
              this.snackBar.open(message, 'OK', { duration: 4500 });
              return of(null);
            }),
            finalize(() => this.loading.set(false)),
          );
        }),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe();

    effect(() => {
      const user = this.auth.user();
      const userId = user?.id ?? null;
      if (userId === this.boundUserId) return;
      this.boundUserId = userId;
      this.clearMonth();
      if (userId != null && user?.employeeId != null) this.reload$.next();
    });
  }

  protected onYear(value: number): void {
    this.year.set(value);
    this.reload$.next();
  }

  protected onMonth(value: number): void {
    this.monthIndex.set(value);
    this.reload$.next();
  }

  protected reload(): void {
    this.reload$.next();
  }

  protected selectDay(cell: CalendarCell): void {
    if (cell.outside) return;
    this.selectedIso.set(cell.iso);
  }

  protected shiftTiming(shift: string | null | undefined): string {
    const raw = shift?.trim();
    if (!raw) return '—';
    const match = raw.match(/\(([^)]+)\)/);
    return match?.[1]?.trim() || '—';
  }

  protected shiftName(shift: string | null | undefined): string {
    const raw = shift?.trim();
    if (!raw || raw === '—') return '—';
    return raw.replace(/\s*\([^)]+\)\s*$/, '').trim() || raw;
  }

  protected regularizeSeed(): RegularizeMonthSeed {
    return {
      year: this.year(),
      month: this.monthIndex() + 1,
      employeeId: this.employeeId(),
      employeeCode: this.employeeCode(),
      employeeName: this.employeeName(),
      canRegularize: this.canRegularize(),
      items: this.items(),
      regularizations: this.regularizations(),
    };
  }

  protected requestRegularization(): void {
    const row = this.selectedDay();
    if (!row || !this.canRequest()) return;
    const action = this.dayAction(row);
    if (action === 'againstLeave') {
      this.drawerKeys.set([]);
      this.againstLeaveDay.set(row);
      return;
    }
    this.againstLeaveDay.set(null);
    this.drawerMode.set(action === 'compOff' ? 'compOff' : 'regularize');
    this.drawerDate.set(row.date.slice(0, 10));
    this.drawerKeys.set([Date.now()]);
  }

  protected closeDrawer(): void {
    this.drawerKeys.set([]);
  }

  protected closeAgainstLeave(): void {
    this.againstLeaveDay.set(null);
  }

  protected viewLabel(status: string): string {
    return regularizationViewLabel(status);
  }

  protected viewRequest(): void {
    if (!this.selectedRequest() || !this.selectedDay()) return;
    this.viewRequestOpen.set(true);
  }

  protected requestAgain(): void {
    this.viewRequestOpen.set(false);
    this.requestRegularization();
  }

  protected closeViewRequest(): void {
    this.viewRequestOpen.set(false);
  }

  protected viewRequestRow(): DailyAttendanceRow | null {
    const day = this.selectedDay();
    if (!day) return null;
    return {
      id: this.employeeId(),
      dateIso: day.date.slice(0, 10),
      employeeId: this.employeeId(),
      employeeCode: this.employeeCode(),
      employeeName: this.employeeName(),
      department: '',
      location: '',
      shift: day.shift,
      employeeType: '',
      reportingManager: '',
      firstIn: day.firstIn,
      lastOut: day.lastOut,
      firstInLate: day.firstInLate ?? false,
      workingHours: day.workingHours,
      workingHoursDetail: day.workingHoursDetail ?? null,
      currentPunch: day.currentPunch ?? null,
      currentPunchSince: day.currentPunchSince ?? null,
      requiredHours: day.requiredHours ?? null,
      shortfall: day.shortfall ?? null,
      elapsedHours: day.elapsedHours ?? null,
      breakHours: day.breakHours ?? null,
      excessHours: day.excessHours ?? null,
      openInAt: day.openInAt ?? null,
      closedWorkedMinutes: day.closedWorkedMinutes ?? 0,
      status: day.status,
      remarks: day.remarks,
      lateArrivalMinutes: day.lateArrivalMinutes ?? null,
      earlyExitMinutes: day.earlyExitMinutes ?? null,
      avatarTone: '#0754b8',
      punches: (day.punches ?? []).map((punch) => ({
        kind: punch.kind,
        at: punch.at,
        device: punch.device,
        location: punch.location ?? null,
      })),
      history: [],
      leaveRequestId: day.leaveRequestId ?? null,
      leaveTypeCode: day.leaveTypeCode ?? null,
      leaveTypeName: day.leaveTypeName ?? null,
      pendingLeaveTypeCode: day.pendingLeaveTypeCode ?? null,
      pendingLeaveTypeName: day.pendingLeaveTypeName ?? null,
    };
  }

  protected viewRequestDate(): Date {
    const iso = this.selectedDay()?.date.slice(0, 10) ?? '';
    const [year, month, day] = iso.split('-').map(Number);
    return new Date(year || this.year(), (month || 1) - 1, day || 1);
  }

  protected onSubmitted(): void {
    this.drawerKeys.set([]);
    this.againstLeaveDay.set(null);
    this.reload$.next();
  }

  private dayAction(row: MineAttendanceDay): string {
    const request = this.regByDate().get(row.date.slice(0, 10));
    if (request?.status === 'Pending' || request?.status === 'Approved') return 'submitted';
    if (row.resolved || !this.canRegularize()) return 'locked';
    if (row.status === 'On Leave') {
      if (!row.leaveRequestId) return 'locked';
      return hasValidInPunch(row) ? 'againstLeave' : 'locked';
    }
    if (row.status === 'In Progress') return 'locked';
    if ((row.status === 'Holiday' || row.status === 'Off Day') && row.firstIn && row.lastOut) return 'compOff';
    if (row.status === 'Holiday' || row.status === 'Off Day') return 'locked';
    if (eligibleException(row)) return 'request';
    return 'locked';
  }

  private clearMonth(): void {
    this.items.set([]);
    this.regularizations.set([]);
    this.selectedIso.set(null);
  }
}

function calendarTone(status: string | null): string {
  switch (status) {
    case 'Present':
    case 'Regularized':
      return 'present';
    case 'Late':
      return 'late';
    case 'Half Day':
      return 'half-day';
    case 'Absent':
      return 'absent';
    case 'On Leave':
      return 'leave';
    case 'Holiday':
      return 'holiday';
    case 'Off Day':
      return 'off';
    case 'Missing Punch':
    case 'In Progress':
      return 'in-progress';
    default:
      return '';
  }
}

function statusMark(row: MineAttendanceDay | undefined): string {
  if (!row) return '';
  switch (row.status) {
    case 'Present':
      return 'P';
    case 'Late':
      return 'L';
    case 'Half Day':
      return 'HD';
    case 'Absent':
      return 'A';
    case 'On Leave':
      return row.leaveTypeCode?.trim() || 'CL';
    case 'Holiday':
      return 'H';
    case 'Off Day':
      return 'WO';
    case 'Missing Punch':
      return 'M';
    case 'In Progress':
      return 'IN';
    default:
      return '';
  }
}

function eligibleException(row: MineAttendanceDay): boolean {
  if (row.status === 'Present') return false;
  if (row.status === 'Late' || row.status === 'Half Day' || row.status === 'Missing Punch' || row.status === 'Absent') {
    return true;
  }
  if ((row.earlyExitMinutes ?? 0) > 0) return true;
  if (hasShortfall(row.shortfall)) return true;
  return incompletePunch(row);
}

function hasShortfall(value: string | null | undefined): boolean {
  const text = value?.trim();
  if (!text || text === '—') return false;
  const match = text.match(/(\d+)\s*h\s*(\d+)\s*m/i);
  if (!match) return true;
  return Number(match[1]) > 0 || Number(match[2]) > 0;
}

function incompletePunch(row: MineAttendanceDay): boolean {
  const punches = row.punches ?? [];
  const hasIn = !!row.firstIn || punches.some((punch) => punch.kind === 'IN');
  const hasOut = !!row.lastOut || punches.some((punch) => punch.kind === 'OUT');
  return hasIn !== hasOut;
}

function hasValidInPunch(row: MineAttendanceDay): boolean {
  if (row.firstIn) return true;
  if (row.currentPunch === 'IN') return true;
  return (row.punches ?? []).some((punch) => punch.kind === 'IN');
}

function toIso(value: Date): string {
  const y = value.getFullYear();
  const m = String(value.getMonth() + 1).padStart(2, '0');
  const d = String(value.getDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
}

function messageFrom(err: unknown): string {
  if (err instanceof HttpErrorResponse) {
    const detail = err.error?.detail ?? err.error?.message;
    if (typeof detail === 'string') return detail;
  }
  return err instanceof Error ? err.message : 'Failed to load the attendance calendar.';
}
