import { DatePipe, DecimalPipe } from '@angular/common';
import { HttpErrorResponse } from '@angular/common/http';
import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  OnInit,
  computed,
  inject,
  signal,
  viewChild,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { Router } from '@angular/router';
import { FormsModule } from '@angular/forms';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatCheckbox } from '@angular/material/checkbox';
import { provideNativeDateAdapter } from '@angular/material/core';
import { MatDateRangeInput, MatDateRangePicker, MatEndDate, MatStartDate } from '@angular/material/datepicker';
import { MatFormField, MatPrefix } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatMenu, MatMenuItem, MatMenuTrigger } from '@angular/material/menu';
import { MatPaginator, PageEvent } from '@angular/material/paginator';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatSnackBar } from '@angular/material/snack-bar';
import { MatTooltip } from '@angular/material/tooltip';
import { AuthStore } from '@trishul/core-auth';
import {
  AttendanceApi,
  AttendanceSummary,
  DailyAttendancePage,
  DailyAttendanceRow as ApiDailyAttendanceRow,
  FaceAttendanceApi,
  FacePunch,
  MineAttendanceDay,
  RegularizationRow,
} from '@trishul/hr-data-access';
import { PageHeader, StatusSeverity } from '@trishul/shared-ui';
import {
  Subject,
  catchError,
  debounceTime,
  distinctUntilChanged,
  finalize,
  forkJoin,
  interval,
  map,
  of,
  switchMap,
  tap,
} from 'rxjs';
import { AttendanceAgainstLeaveDrawer } from './attendance-against-leave-drawer';
import { AttendanceDailyDrawer } from './attendance-daily.drawer';
import { AttendanceShiftDrawer } from './attendance-shift.drawer';
import { AttendanceRegularizeDrawer, regularizationViewLabel } from './attendance-regularize-drawer';
import {
  AttendanceKpi,
  AttendancePunch,
  AttendanceStatus,
  ContentTab,
  CurrentPunch,
  DailyAttendanceRow,
  RegularizationRequest,
  currentPunchLabel,
} from './attendance.models';
import { displaySessionWorkingHours, displayWorkingHours, formatWorkedMinutes, kolkataTodayIso } from './live-working-hours';

const STATUS_ICON: Record<AttendanceStatus, string> = {
  Present: 'check_circle',
  Late: 'schedule',
  'Half Day': 'schedule',
  'In Progress': 'more_time',
  'Missing Punch': 'fingerprint',
  Absent: 'cancel',
  'On Leave': 'flight_takeoff',
  'Off Day': 'event_busy',
  Holiday: 'celebration',
  WFH: 'home',
};

const AVATAR_TONES = [
  '#2563eb',
  '#db2777',
  '#ea580c',
  '#7c3aed',
  '#0891b2',
  '#059669',
  '#c2410c',
  '#4f46e5',
  '#be123c',
  '#0d9488',
];

const EMPTY_KPI: AttendanceKpi = {
  total: 0,
  present: 0,
  late: 0,
  absent: 0,
  onLeave: 0,
  wfh: 0,
};

/** One round-trip for ~800 employees (API daily pageSize max = 1000). */
const DAY_PAGE_SIZE = 1000;

/** Daily Attendance — wired to GET /hr/attendance/daily (UI structure unchanged). */
@Component({
  selector: 'trishul-attendance-daily-page',
  imports: [
    DatePipe,
    DecimalPipe,
    FormsModule,
    MatButton,
    MatCheckbox,
    MatDateRangeInput,
    MatDateRangePicker,
    MatEndDate,
    MatFormField,
    MatStartDate,
    MatIcon,
    MatIconButton,
    MatInput,
    MatMenu,
    MatMenuItem,
    MatMenuTrigger,
    MatOption,
    MatPaginator,
    MatPrefix,
    MatProgressBar,
    MatSelect,
    MatTooltip,
    PageHeader,
    AttendanceAgainstLeaveDrawer,
    AttendanceDailyDrawer,
    AttendanceShiftDrawer,
    AttendanceRegularizeDrawer,
  ],
  providers: [provideNativeDateAdapter()],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './attendance-daily.page.html',
  styleUrl: './attendance-daily.page.scss',
})
export class AttendanceDailyPage implements OnInit {
  private readonly auth = inject(AuthStore);
  /** HR can regularize for others. Managers only view their assigned team. */
  protected readonly canManageAttendance = this.auth.hasPermission('core.employee.manage');
  private readonly api = inject(AttendanceApi);
  private readonly router = inject(Router);
  private readonly faces = inject(FaceAttendanceApi);
  private readonly snackBar = inject(MatSnackBar);
  private readonly destroyRef = inject(DestroyRef);
  private readonly picker = viewChild(MatDateRangePicker);
  private readonly reload$ = new Subject<void>();
  private readonly search$ = new Subject<string>();
  /** Bumps every minute so In Progress working hours stay live. */
  private readonly clockTick = signal(Date.now());

  protected readonly severities: Partial<Record<string, StatusSeverity>> = {
    Present: 'success',
    Late: 'warn',
    'Half Day': 'warn',
    'In Progress': 'info',
    'Missing Punch': 'warn',
    Absent: 'danger',
    'On Leave': 'info',
    'Off Day': 'info',
    Holiday: 'neutral',
    WFH: 'info',
    Pending: 'warn',
    Approved: 'success',
    Rejected: 'danger',
  };

  protected readonly regularization = signal<RegularizationRequest[]>([]);
  /** Regularization requests for the selected attendance date, keyed in the table. */
  protected readonly dayRegularizations = signal<RegularizationRow[]>([]);
  protected readonly loading = signal(false);
  protected readonly error = signal<string | null>(null);
  /** Plain object so existing template bindings (`kpi.total`) stay unchanged. */
  protected kpi: AttendanceKpi = EMPTY_KPI;
  protected readonly dayRows = signal<DailyAttendanceRow[]>([]);
  protected readonly departments = signal<string[]>([]);
  protected readonly locations = signal<string[]>([]);
  protected readonly shifts = signal<string[]>([]);

  private readonly today = new Date();
  protected readonly rangeStart = signal(new Date(this.today.getFullYear(), this.today.getMonth(), this.today.getDate()));
  protected readonly rangeEnd = signal(new Date(this.today.getFullYear(), this.today.getMonth(), this.today.getDate()));
  protected readonly contentTab = signal<ContentTab>('records');
  protected readonly search = signal('');
  protected readonly department = signal('');
  protected readonly location = signal('');
  protected readonly shift = signal('');
  protected readonly page = signal(0);
  protected readonly pageSize = signal(10);
  protected readonly selectedIds = signal<Set<number>>(new Set());
  protected readonly punchRows = signal<FacePunch[]>([]);
  protected readonly punchLoading = signal(false);
  protected readonly punchError = signal<string | null>(null);
  protected readonly selected = signal<DailyAttendanceRow | null>(null);
  protected readonly shiftFocus = signal<{
    name: string;
    employeeId: number;
    employeeName: string;
  } | null>(null);
  protected readonly menuRow = signal<DailyAttendanceRow | null>(null);
  protected readonly againstLeaveRow = signal<DailyAttendanceRow | null>(null);

  protected readonly dateLabel = computed(
    () => `${formatDisplayDate(toIsoDate(this.rangeStart()))} – ${formatDisplayDate(toIsoDate(this.rangeEnd()))}`,
  );

  protected readonly multiDay = computed(
    () => toIsoDate(this.rangeStart()) !== toIsoDate(this.rangeEnd()),
  );

  protected readonly filteredRows = computed(() => {
    const tab = this.contentTab();
    const q = this.search().trim().toLowerCase();
    const department = this.department();
    const location = this.location();
    const shift = this.shift();
    return this.dayRows().filter((row) => {
      if (tab === 'exceptions') {
        if (row.status !== 'Late' && row.status !== 'Absent' && row.status !== 'Missing Punch') {
          return false;
        }
      }
      if (department && row.department !== department) return false;
      if (location && row.location !== location) return false;
      if (shift) {
        const name = (row.shift ?? '').split('(')[0]?.trim() ?? '';
        if (name !== shift && row.shift !== shift) return false;
      }
      if (!q) return true;
      return `${row.employeeCode} ${row.employeeName} ${row.department} ${row.location} ${row.shift}`
        .toLowerCase()
        .includes(q);
    });
  });

  protected readonly filteredPunches = computed(() => {
    const q = this.search().trim().toLowerCase();
    const department = this.department();
    const location = this.location();
    return this.punchRows()
      .filter((row) => {
        if (department && (row.departmentName || '') !== department) return false;
        if (location && (row.branchName || '') !== location) return false;
        if (!q) return true;
        return `${row.employeeCode ?? ''} ${row.employeeName ?? ''}`.toLowerCase().includes(q);
      })
      .sort((a, b) => b.effectiveAt.localeCompare(a.effectiveAt) || b.id - a.id);
  });

  protected readonly punchDepartments = computed(() =>
    uniqueSorted(this.punchRows().map((row) => row.departmentName || '').filter(Boolean)),
  );

  protected readonly punchLocations = computed(() =>
    uniqueSorted(this.punchRows().map((row) => row.branchName || '').filter(Boolean)),
  );

  protected readonly punchPageRows = computed(() => {
    const start = this.page() * this.pageSize();
    return this.filteredPunches().slice(start, start + this.pageSize());
  });

  protected readonly total = computed(() => {
    if (this.contentTab() === 'punches') return this.filteredPunches().length;
    if (this.contentTab() === 'regularization') return this.regularization().length;
    return this.filteredRows().length;
  });

  protected readonly pageRows = computed(() => {
    const start = this.page() * this.pageSize();
    return this.filteredRows().slice(start, start + this.pageSize());
  });

  protected readonly pageRequests = computed(() => {
    const start = this.page() * this.pageSize();
    return this.regularization().slice(start, start + this.pageSize());
  });

  protected readonly allPageSelected = computed(() => {
    const rows = this.pageRows();
    return rows.length > 0 && rows.every((row) => this.selectedIds().has(row.id));
  });

  protected readonly somePageSelected = computed(() => {
    const rows = this.pageRows();
    const count = rows.filter((row) => this.selectedIds().has(row.id)).length;
    return count > 0 && count < rows.length;
  });

  /** Session sum + live open IN; frozen when checked out. */
  protected hoursFor(row: DailyAttendanceRow): string {
    this.clockTick();
    if (row.openInAt || (row.closedWorkedMinutes ?? 0) > 0 || row.workingHoursDetail) {
      return displaySessionWorkingHours({
        closedWorkedMinutes: row.closedWorkedMinutes,
        openInAt: row.openInAt,
        attendanceDate: row.dateIso,
        frozenHours: row.workingHours,
        workingHoursDetail: row.workingHoursDetail,
      }).total;
    }
    return displayWorkingHours(row.status, row.dateIso, row.firstIn, row.workingHours);
  }

  protected hoursDetail(row: DailyAttendanceRow): string | null {
    this.clockTick();
    if (row.openInAt || row.workingHoursDetail) {
      return displaySessionWorkingHours({
        closedWorkedMinutes: row.closedWorkedMinutes,
        openInAt: row.openInAt,
        attendanceDate: row.dateIso,
        frozenHours: row.workingHours,
        workingHoursDetail: row.workingHoursDetail,
      }).detail;
    }
    return row.workingHoursDetail;
  }

  protected shortfallFor(row: DailyAttendanceRow): string | null {
    return row.shortfall ?? null;
  }

  protected currentPunchText(row: DailyAttendanceRow): string {
    return currentPunchLabel(row.currentPunch);
  }

  protected punchSinceLabel(row: DailyAttendanceRow): string {
    if (!row.currentPunchSince) return '';
    return `Since ${row.currentPunchSince}`;
  }

  ngOnInit(): void {
    interval(60_000)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe(() => this.clockTick.set(Date.now()));

    this.reload$
      .pipe(
        tap(() => {
          this.loading.set(true);
          this.error.set(null);
        }),
        switchMap(() => this.loadDay$()),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe();

    this.search$
      .pipe(debounceTime(350), distinctUntilChanged(), takeUntilDestroyed(this.destroyRef))
      .subscribe((value) => {
        this.search.set(value);
        this.page.set(0);
        // Records/exceptions filter client-side from dayRows — no API reload.
        // Punch Logs keep server/client hybrid via filteredPunches.
      });

    this.reload$.next();
  }

  protected statusIcon(status: AttendanceStatus): string {
    return STATUS_ICON[status] ?? 'info';
  }

  protected minuteLabel(value: number | null | undefined): string {
    if (value == null) return '—';
    return `${value} min`;
  }

  /** Reference board shows a dash when there is no early exit (including 0). */
  protected earlyExitLabel(value: number | null | undefined): string {
    if (value == null || value <= 0) return '—';
    return `${value} min`;
  }

  protected avatarColor(id: number): string {
    return avatarTone(id);
  }

  protected initials(name: string): string {
    return name
      .split(/\s+/)
      .slice(0, 2)
      .map((part) => part[0]?.toUpperCase() ?? '')
      .join('');
  }

  protected shiftDate(delta: number): void {
    const span = this.rangeSpanDays();
    this.rangeStart.set(addDays(this.rangeStart(), delta * span));
    this.rangeEnd.set(addDays(this.rangeEnd(), delta * span));
    this.page.set(0);
    this.selectedIds.set(new Set());
    this.selected.set(null);
    this.reload$.next();
    if (this.contentTab() === 'punches') this.loadPunches();
  }

  protected openPicker(): void {
    this.picker()?.open();
  }

  protected onRangeStart(value: Date | null): void {
    if (!value || toIsoDate(value) === toIsoDate(this.rangeStart())) return;
    this.rangeStart.set(value);
    const end = this.rangeEnd();
    if (end && toIsoDate(value) <= toIsoDate(end)) this.applyPickedRange();
  }

  protected onRangeEnd(value: Date | null): void {
    if (!value || toIsoDate(value) === toIsoDate(this.rangeEnd())) return;
    this.rangeEnd.set(value);
    const start = this.rangeStart();
    if (start && toIsoDate(start) <= toIsoDate(value)) this.applyPickedRange();
  }

  protected rowDate(row: DailyAttendanceRow): Date {
    return row.dateIso ? parseIsoDate(row.dateIso) : this.rangeEnd();
  }

  protected rowDateLabel(row: DailyAttendanceRow): string {
    return row.dateIso ? formatDisplayDate(row.dateIso) : '';
  }

  protected setTab(tab: ContentTab): void {
    if (tab === 'exceptions') {
      void this.router.navigateByUrl('/hr/attendance/exceptions');
      return;
    }
    if (tab === 'regularization') {
      void this.router.navigateByUrl('/hr/attendance/regularization');
      return;
    }
    this.contentTab.set(tab);
    this.page.set(0);
    this.selectedIds.set(new Set());
    if (tab === 'punches') this.loadPunches();
  }

  protected onSearch(value: string): void {
    this.search$.next(value.trim());
  }

  protected onDepartment(value: string): void {
    this.department.set(value);
    this.page.set(0);
  }

  protected onLocation(value: string): void {
    this.location.set(value);
    this.page.set(0);
  }

  protected onShift(value: string): void {
    this.shift.set(value);
    this.page.set(0);
  }

  protected onPage(event: PageEvent): void {
    this.page.set(event.pageIndex);
    this.pageSize.set(event.pageSize);
  }

  protected isSelected(id: number): boolean {
    return this.selectedIds().has(id);
  }

  protected toggleRow(id: number, checked: boolean): void {
    const next = new Set(this.selectedIds());
    if (checked) next.add(id);
    else next.delete(id);
    this.selectedIds.set(next);
  }

  protected togglePage(checked: boolean): void {
    const next = new Set(this.selectedIds());
    for (const row of this.pageRows()) {
      if (checked) next.add(row.id);
      else next.delete(row.id);
    }
    this.selectedIds.set(next);
  }

  protected readonly detailRequest = signal<RegularizationRow | null>(null);

  protected openDetails(row: DailyAttendanceRow): void {
    this.shiftFocus.set(null);
    this.detailRequest.set(null);
    this.selected.set(row);
  }

  /** Regularization status opens that request. Attendance status stays on the row. */
  protected viewLabel(status: string): string {
    return regularizationViewLabel(status);
  }

  protected canOfferRegularization(row: DailyAttendanceRow): boolean {
    const hasIn = !!row.firstIn;
    const hasOut = !!row.lastOut;
    if (row.status === 'Absent') return !hasIn && !hasOut;
    if (row.status === 'Missing Punch') return hasIn !== hasOut;
    return false;
  }

  protected openRequest(row: DailyAttendanceRow): void {
    this.shiftFocus.set(null);
    this.detailRequest.set(this.regFor(row.employeeId, row.dateIso));
    this.selected.set(row);
  }

  protected closeDetails(): void {
    this.selected.set(null);
    this.detailRequest.set(null);
  }

  protected openShift(row: { shift: string; employeeId: number; employeeName: string }): void {
    const name = shiftDisplayName(row.shift);
    if (!name) return;
    this.shiftFocus.set({ name, employeeId: row.employeeId, employeeName: row.employeeName });
  }

  protected closeShift(): void {
    this.shiftFocus.set(null);
  }

  protected shiftLabel(value: string): string {
    return shiftDisplayName(value) || '—';
  }

  /** Shift name bold + assigned window muted — never employee punch times. */
  protected shiftParts(value: string | null | undefined): { name: string; hours: string } | null {
    const raw = (value ?? '').trim();
    if (!raw || raw === '—' || raw === '-') return null;
    const match = raw.match(/^(.+?)\s*\(([^)]+)\)\s*$/);
    if (match) {
      const name = match[1]!.trim();
      const range = match[2]!
        .split(/\s*[-–—]\s*/)
        .map((part) => formatShiftClock(part.trim()));
      return {
        name,
        hours: range.length >= 2 ? `${range[0]} – ${range[1]}` : range[0]!,
      };
    }
    const name = shiftDisplayName(raw);
    return name ? { name, hours: '' } : null;
  }

  protected refresh(): void {
    if (this.contentTab() === 'punches') {
      this.loadPunches();
      return;
    }
    this.reload$.next();
  }

  protected punchKind(row: FacePunch): 'IN' | 'OUT' {
    return row.punchType === 'Out' ? 'OUT' : 'IN';
  }

  /** Same labels as Face Attendance punches and review. */
  protected punchStatusLabel(row: FacePunch): string {
    if (row.status === 'Present') return 'Accepted';
    if (row.status === 'Pending') return 'With HR';
    return row.status;
  }

  protected punchClock(row: FacePunch): string {
    const date = new Date(row.effectiveAt);
    if (Number.isNaN(date.getTime())) return row.effectiveAt;
    return new Intl.DateTimeFormat('en-US', {
      hour: 'numeric',
      minute: '2-digit',
      hour12: true,
    }).format(date);
  }

  protected punchDevice(row: FacePunch): string {
    const platform = (row.platform || '').toLowerCase();
    if (platform.includes('ios')) return 'iOS';
    if (platform.includes('android')) return 'Android';
    return row.platform || 'Mobile';
  }

  protected punchVerified(row: FacePunch): string {
    if (row.status === 'Present') return 'Verified';
    return row.status;
  }

  protected punchMap(row: FacePunch): string | null {
    if (row.latitude == null || row.longitude == null) return null;
    return `https://www.google.com/maps?q=${row.latitude},${row.longitude}`;
  }

  protected openPunchDetails(row: FacePunch): void {
    const history = this.punchRows()
      .filter((item) => item.employeeId === row.employeeId && item.attendanceDate === row.attendanceDate)
      .sort((a, b) => a.effectiveAt.localeCompare(b.effectiveAt));
    const firstIn = history.find((item) => item.punchType === 'In');
    const lastOut = [...history].reverse().find((item) => item.punchType === 'Out');
    this.selected.set({
      id: row.employeeId,
      dateIso: row.attendanceDate?.slice(0, 10),
      employeeId: row.employeeId,
      employeeCode: row.employeeCode || '',
      employeeName: row.employeeName || '',
      department: row.departmentName || '—',
      location: row.branchName || row.workLocationName || '—',
      shift: '—',
      employeeType: '',
      reportingManager: '',
      firstIn: firstIn ? this.punchClock(firstIn) : null,
      lastOut: lastOut ? this.punchClock(lastOut) : null,
      firstInLate: false,
      workingHours: null,
      workingHoursDetail: null,
      currentPunch: null,
      currentPunchSince: null,
      requiredHours: null,
      shortfall: null,
      openInAt: null,
      closedWorkedMinutes: 0,
      status: 'Present',
      remarks: this.punchVerified(row),
      lateArrivalMinutes: null,
      earlyExitMinutes: null,
      avatarTone: avatarTone(row.employeeId),
      punches: history.map((item) => ({
        kind: this.punchKind(item),
        at: item.effectiveAt,
        device: `${this.punchDevice(item)} · ${this.punchVerified(item)}`,
        location:
          item.latitude != null && item.longitude != null
            ? {
                latitude: Number(item.latitude),
                longitude: Number(item.longitude),
                accuracyM: item.gpsAccuracyM != null ? Number(item.gpsAccuracyM) : null,
                place: item.workLocationName,
                insideOffice: item.insideGeofence,
                distanceM: item.distanceM != null ? Number(item.distanceM) : null,
                fakeGps: item.isMockLocation,
              }
            : null,
      })),
      history: [],
    });
  }

  private punchRequest = 0;

  private loadPunches(): void {
    const toDate = toIsoDate(this.rangeEnd());
    const start = this.rangeStart();
    const request = ++this.punchRequest;
    this.punchLoading.set(true);
    this.punchError.set(null);
    this.faces
      .listPunches({ fromDate: toIsoDate(start), toDate, limit: 1000 })
      .pipe(
        catchError((err: unknown) => {
          if (request !== this.punchRequest) return of([] as FacePunch[]);
          const message =
            err instanceof HttpErrorResponse
              ? extractHttpError(err)
              : 'Failed to load punch logs.';
          this.punchRows.set([]);
          this.punchError.set(message);
          this.snackBar.open(message, 'OK', { duration: 4000 });
          return of([] as FacePunch[]);
        }),
        finalize(() => {
          if (request === this.punchRequest) this.punchLoading.set(false);
        }),
      )
      .subscribe((rows) => {
        if (request === this.punchRequest && !this.punchError()) this.punchRows.set(rows);
      });
  }

  protected exportExcel(): void {
    if (this.contentTab() === 'punches') {
      const punches = this.filteredPunches();
      if (!punches.length) {
        this.snackBar.open('No punch logs to export.', 'OK', { duration: 2200 });
        return;
      }
      downloadPunchCsv(`punch-logs-${toIsoDate(this.rangeStart())}_${toIsoDate(this.rangeEnd())}.csv`, punches);
      this.snackBar.open(`Exported ${punches.length} punch log(s).`, 'OK', { duration: 2500 });
      return;
    }
    const rows = this.filteredRows();
    if (!rows.length) {
      this.snackBar.open('No attendance rows to export.', 'OK', { duration: 2200 });
      return;
    }
    downloadCsv(
      `daily-attendance-${toIsoDate(this.rangeStart())}_${toIsoDate(this.rangeEnd())}.csv`,
      rows,
      (row) => this.regFor(row.employeeId, row.dateIso)?.status ?? '',
    );
    this.snackBar.open(`Exported ${rows.length} attendance row(s).`, 'OK', { duration: 2500 });
  }

  protected readonly regDrawerKeys = signal<number[]>([]);
  protected readonly regEmployeeId = signal<number | null>(null);
  protected readonly regDate = signal<string | null>(null);
  protected readonly regEmployees = computed(() => {
    const seen = new Set<number>();
    const employees: { employeeId: number; employeeCode: string; employeeName: string }[] = [];
    for (const row of this.dayRows()) {
      if (seen.has(row.employeeId)) continue;
      seen.add(row.employeeId);
      employees.push({
        employeeId: row.employeeId,
        employeeCode: row.employeeCode,
        employeeName: row.employeeName,
      });
    }
    return employees;
  });

  protected resubmitRequest(): void {
    const row = this.selected();
    this.closeDetails();
    if (row) this.regularize(row);
  }

  protected regularize(row?: DailyAttendanceRow | null): void {
    const target = this.resolveRegularizeEmployee(row);
    if (target && this.regFor(target.employeeId, target.dateIso)) {
      this.openRequest(target);
      return;
    }
    this.regEmployeeId.set(target?.employeeId ?? null);
    this.regDate.set(target?.dateIso ?? toIsoDate(this.rangeEnd()));
    this.regDrawerKeys.set([Date.now()]);
  }

  protected closeRegularize(): void {
    this.regDrawerKeys.set([]);
  }

  protected onRegularized(): void {
    this.regDrawerKeys.set([]);
    this.reload$.next();
  }

  protected onDrawerSubmitted(): void {
    this.closeDetails();
    this.onRegularized();
  }

  protected menuView(): void {
    const row = this.menuRow();
    if (row) this.openDetails(row);
  }

  protected menuRegularize(): void {
    this.regularize(this.menuRow());
  }

  protected againstLeaveAction(
    row: DailyAttendanceRow,
  ): 'againstLeave' | 'againstLeaveDisabled' | 'pending' | 'regularized' | null {
    if (row.status !== 'On Leave' || !row.leaveRequestId) return null;
    const existing = this.regFor(row.employeeId, row.dateIso);
    if (existing?.status === 'Pending') return 'pending';
    if (existing?.status === 'Approved' && existing.requestType === 'Attendance Against Leave') {
      return 'regularized';
    }
    // Rejected Against Leave can be resubmitted; other approved regs still block this date.
    if (existing?.status === 'Approved') return null;
    return this.hasValidInPunch(row) ? 'againstLeave' : 'againstLeaveDisabled';
  }

  protected canOpenAgainstLeave(row: DailyAttendanceRow | null): boolean {
    return !!row && this.againstLeaveAction(row) === 'againstLeave';
  }

  protected menuAgainstLeave(): void {
    const row = this.menuRow();
    if (!this.canOpenAgainstLeave(row) || !row) return;
    this.againstLeaveRow.set(row);
  }

  protected closeAgainstLeave(): void {
    this.againstLeaveRow.set(null);
  }

  protected onAgainstLeaveSubmitted(): void {
    this.againstLeaveRow.set(null);
    this.reload$.next();
  }

  protected againstLeaveDay(): MineAttendanceDay | null {
    const row = this.againstLeaveRow();
    if (!row || row.status !== 'On Leave') return null;
    return {
      date: row.dateIso ?? toIsoDate(this.rangeEnd()),
      status: 'On Leave',
      firstIn: row.firstIn,
      lastOut: row.lastOut,
      firstInLate: row.firstInLate,
      workingHours: row.workingHours,
      workingHoursDetail: row.workingHoursDetail,
      currentPunch: row.currentPunch,
      currentPunchSince: row.currentPunchSince,
      requiredHours: row.requiredHours,
      shortfall: row.shortfall,
      openInAt: row.openInAt,
      closedWorkedMinutes: row.closedWorkedMinutes,
      shift: row.shift,
      remarks: row.remarks,
      punches: row.punches,
      leaveRequestId: row.leaveRequestId,
      leaveTypeCode: row.leaveTypeCode,
      leaveTypeName: row.leaveTypeName,
      pendingLeaveTypeCode: row.pendingLeaveTypeCode,
      pendingLeaveTypeName: row.pendingLeaveTypeName,
    };
  }

  private hasValidInPunch(row: DailyAttendanceRow): boolean {
    if (row.firstIn) return true;
    if (row.currentPunch === 'IN') return true;
    return (row.punches ?? []).some((punch) => punch.kind === 'IN');
  }

  /** Approved request wins when an employee has more than one request on this date. */
  protected regFor(employeeId: number, dateIso?: string): RegularizationRow | null {
    const matches = this.dayRegularizations().filter((row) => {
      if (row.employeeId !== employeeId) return false;
      if (!dateIso) return true;
      return row.attendanceDate.slice(0, 10) === dateIso;
    });
    return (
      matches.find((row) => row.status === 'Approved') ??
      matches.find((row) => row.status === 'Pending') ??
      matches[0] ??
      null
    );
  }

  private resolveRegularizeEmployee(
    row?: DailyAttendanceRow | null,
  ): DailyAttendanceRow | null {
    if (row) return row;
    const selectedIds = [...this.selectedIds()];
    if (selectedIds.length === 1) {
      return this.dayRows().find((item) => item.id === selectedIds[0]) ?? null;
    }
    return this.selected();
  }

  private applyPickedRange(): void {
    if (toIsoDate(this.rangeStart()) > toIsoDate(this.rangeEnd())) {
      const start = this.rangeStart();
      this.rangeStart.set(this.rangeEnd());
      this.rangeEnd.set(start);
    }
    if (this.rangeSpanDays() > 31) {
      this.rangeEnd.set(addDays(this.rangeStart(), 30));
      this.snackBar.open('Date range is limited to 31 days.', 'OK', { duration: 3000 });
    }
    this.page.set(0);
    this.selectedIds.set(new Set());
    this.selected.set(null);
    this.reload$.next();
    if (this.contentTab() === 'punches') this.loadPunches();
    else this.punchRows.set([]);
  }

  private rangeSpanDays(): number {
    const start = parseIsoDate(toIsoDate(this.rangeStart()));
    const end = parseIsoDate(toIsoDate(this.rangeEnd()));
    return Math.max(1, Math.round((end.getTime() - start.getTime()) / 86_400_000) + 1);
  }

  private datesInRange(): Date[] {
    const start = parseIsoDate(toIsoDate(this.rangeStart()));
    const count = Math.min(this.rangeSpanDays(), 31);
    return Array.from({ length: count }, (_, index) => addDays(start, index));
  }

  private loadDay$() {
    const days = this.datesInRange();
    const from = toIsoDate(days[0]!);
    const to = toIsoDate(days[days.length - 1]!);
    const regQuery = {
      from,
      to,
      pageSize: DAY_PAGE_SIZE,
      statusTab: 'all' as const,
      search: this.search() || undefined,
      department: this.department() || undefined,
      location: this.location() || undefined,
    };
    const emptyRegs = {
      items: [] as RegularizationRow[],
      total: 0,
      page: 1,
      pageSize: DAY_PAGE_SIZE,
      pendingCount: 0,
      approvedCount: 0,
      rejectedCount: 0,
      dateFrom: from,
      dateTo: to,
      summary: { total: 0, pending: 0, approved: 0, rejected: 0 },
      filterOptions: { departments: [], locations: [], requestTypes: [] },
    };
    const regs$ = this.api.listRegularizations({ ...regQuery, page: 1 }).pipe(
      switchMap((first) => {
        const pages = Math.max(1, Math.ceil(first.total / Math.max(first.pageSize, 1)));
        if (pages <= 1) return of(first);
        const rest = Array.from({ length: pages - 1 }, (_, index) =>
          this.api.listRegularizations({ ...regQuery, page: index + 2 }),
        );
        return forkJoin(rest).pipe(
          map((extra) => ({
            ...first,
            items: [...first.items, ...extra.flatMap((page) => page.items)],
          })),
        );
      }),
      catchError((err: unknown) => {
        const message =
          err instanceof HttpErrorResponse
            ? extractHttpError(err)
            : 'Failed to load regularization requests.';
        this.snackBar.open(message, 'OK', { duration: 4000 });
        return of(emptyRegs);
      }),
    );

    // Progressive rows as daily arrives; progress bar stays until regs also finish.
    return forkJoin(days.map((day) => this.fetchDaily(toIsoDate(day)))).pipe(
      tap((daily) => this.applyPages(daily)),
      switchMap((daily) =>
        regs$.pipe(
          tap((regs) => {
            const allowed = new Set(days.map((day) => toIsoDate(day)));
            this.dayRegularizations.set(
              regs.items.filter((row) => allowed.has(row.attendanceDate.slice(0, 10))),
            );
            this.regularization.set(
              regs.items.map((row) => ({
                id: row.id,
                employeeCode: row.employeeCode,
                employeeName: row.employeeName,
                date: formatDisplayDate(row.attendanceDate),
                requestType: row.requestType,
                reason: row.reason,
                status: row.status,
                avatarTone: avatarTone(row.employeeId || row.id),
              })),
            );
          }),
          map(() => daily),
        ),
      ),
      catchError((err: unknown) => {
        const message =
          err instanceof HttpErrorResponse
            ? extractHttpError(err)
            : 'Failed to load daily attendance.';
        this.error.set(message);
        this.dayRows.set([]);
        this.regularization.set([]);
        this.dayRegularizations.set([]);
        this.kpi = EMPTY_KPI;
        this.snackBar.open(message, 'OK', { duration: 4000 });
        return of(null);
      }),
      finalize(() => this.loading.set(false)),
    );
  }

  private fetchDaily(date: string) {
    // Load the full day once (filters applied client-side). Avoids N× recompute on search/filter.
    const base = {
      date,
      pageSize: DAY_PAGE_SIZE,
      statusTab: 'all' as const,
      includePunches: true,
      includeHistory: false,
    };
    return this.api.listDaily({ ...base, page: 1 }).pipe(
      switchMap((first) => {
        const pages = Math.max(1, Math.ceil(first.total / Math.max(first.pageSize, 1)));
        if (pages <= 1) return of(first);
        const rest = Array.from({ length: pages - 1 }, (_, index) =>
          this.api.listDaily({ ...base, page: index + 2 }),
        );
        return forkJoin(rest).pipe(
          map((extra) => ({
            ...first,
            items: [...first.items, ...extra.flatMap((page) => page.items)],
          })),
        );
      }),
    );
  }

  private applyPages(pages: DailyAttendancePage[]): void {
    this.kpi = pages.reduce((sum, page) => addKpi(sum, mapKpi(page.summary)), { ...EMPTY_KPI });
    this.departments.set(uniqueSorted(pages.flatMap((page) => page.filterOptions.departments)));
    this.locations.set(uniqueSorted(pages.flatMap((page) => page.filterOptions.locations)));
    this.shifts.set(uniqueSorted(pages.flatMap((page) => page.filterOptions.shifts)));
    this.dayRows.set(
      pages
        .flatMap((page) =>
          page.items.map((item) => normalizeRow(item, String(page.date).slice(0, 10))),
        )
        .sort(
          (a, b) =>
            (b.dateIso ?? '').localeCompare(a.dateIso ?? '') ||
            a.employeeName.localeCompare(b.employeeName),
        ),
    );
    this.error.set(null);

    const selected = this.selected();
    if (selected) {
      const refreshed = this.dayRows().find((row) => row.id === selected.id) ?? null;
      this.selected.set(refreshed);
    }
  }
}

function addKpi(left: AttendanceKpi, right: AttendanceKpi): AttendanceKpi {
  return {
    total: left.total + right.total,
    present: left.present + right.present,
    late: left.late + right.late,
    absent: left.absent + right.absent,
    onLeave: left.onLeave + right.onLeave,
    wfh: left.wfh + right.wfh,
  };
}

function addDays(value: Date, days: number): Date {
  const next = new Date(value.getFullYear(), value.getMonth(), value.getDate());
  next.setDate(next.getDate() + days);
  return next;
}

function parseIsoDate(value: string): Date {
  const [year, month, day] = value.split('-').map(Number);
  return new Date(year!, (month ?? 1) - 1, day ?? 1);
}

function mapKpi(summary: AttendanceSummary): AttendanceKpi {
  const presentOnly = Math.max(0, summary.present - summary.late - summary.missingPunch);
  return {
    total: summary.total,
    present: presentOnly,
    late: summary.late,
    absent: summary.absent,
    onLeave: summary.onLeave,
    // API has no WFH yet; keep the existing KPI card at zero.
    wfh: 0,
  };
}

function normalizeRow(row: ApiDailyAttendanceRow, dateIso: string): DailyAttendanceRow {
  const day = Number(dateIso.replaceAll('-', ''));
  const punches = row.punches ?? [];
  const derived = deriveSessionBoard(punches, dateIso);
  const fromApi = row.currentPunch !== undefined || row.openInAt !== undefined;
  const currentPunch = fromApi ? (row.currentPunch ?? null) : derived.currentPunch;
  const openInAt = fromApi ? (row.openInAt ?? null) : derived.openInAt;
  const closedWorkedMinutes = row.closedWorkedMinutes ?? derived.closedWorkedMinutes;
  const currentPunchSince = formatTime(fromApi ? (row.currentPunchSince ?? null) : derived.currentPunchSince);
  return {
    id: row.employeeId * 100_000_000 + day,
    dateIso,
    employeeId: row.employeeId,
    employeeCode: row.employeeCode,
    employeeName: row.employeeName,
    department: row.department,
    location: row.location,
    shift: row.shift,
    employeeType: row.employeeType,
    reportingManager: row.reportingManager,
    firstIn: formatTime(row.firstIn),
    lastOut: formatTime(row.lastOut),
    firstInLate: row.firstInLate,
    workingHours: row.workingHours,
    workingHoursDetail: row.workingHoursDetail ?? null,
    currentPunch,
    currentPunchSince,
    requiredHours: row.requiredHours ?? null,
    shortfall: row.shortfall ?? null,
    elapsedHours: row.elapsedHours ?? null,
    breakHours: row.breakHours ?? null,
    excessHours: row.excessHours ?? null,
    openInAt,
    closedWorkedMinutes,
    status: row.status,
    remarks: row.remarks,
    lateArrivalMinutes: row.lateArrivalMinutes ?? null,
    earlyExitMinutes: row.earlyExitMinutes ?? null,
    avatarTone: avatarTone(row.employeeId || row.id),
    punches,
    history: (row.history ?? []).map((item) => ({
      date: item.date,
      status: item.status,
      firstIn: formatTime(item.firstIn),
      lastOut: formatTime(item.lastOut),
      workingHours: item.workingHours,
    })),
    leaveRequestId: row.leaveRequestId ?? null,
    leaveTypeCode: row.leaveTypeCode ?? null,
    leaveTypeName: row.leaveTypeName ?? null,
    pendingLeaveTypeCode: row.pendingLeaveTypeCode ?? null,
    pendingLeaveTypeName: row.pendingLeaveTypeName ?? null,
  };
}

/** Fallback when an older API payload omits session board fields — keeps UI aligned with punch logs. */
function deriveSessionBoard(
  punches: AttendancePunch[],
  dateIso: string,
): {
  currentPunch: CurrentPunch | null;
  currentPunchSince: string | null;
  openInAt: string | null;
  closedWorkedMinutes: number;
  workingHours: string | null;
  workingHoursDetail: string | null;
} {
  const ordered = [...punches].sort((a, b) => a.at.localeCompare(b.at));
  let openIn: string | null = null;
  const closed: { start: string; end: string }[] = [];
  for (const punch of ordered) {
    const kind = punch.kind === 'IN' || punch.kind === 'OUT' ? punch.kind : null;
    if (kind === 'IN') {
      if (!openIn) openIn = punch.at;
    } else if (kind === 'OUT' && openIn) {
      closed.push({ start: openIn, end: punch.at });
      openIn = null;
    }
  }
  const closedMinutes = closed.reduce((sum, session) => sum + clockMinutes(session.start, session.end), 0);
  const previousDay = dateIso.slice(0, 10) < kolkataTodayIso();
  if (openIn) {
    return {
      currentPunch: previousDay ? 'MISSING_OUT' : 'IN',
      currentPunchSince: previousDay ? null : openIn,
      openInAt: previousDay ? null : openIn,
      closedWorkedMinutes: closedMinutes,
      workingHours: null,
      workingHoursDetail: null,
    };
  }
  if (closed.length) {
    const last = closed[closed.length - 1]!;
    return {
      currentPunch: 'OUT',
      currentPunchSince: last.end,
      openInAt: null,
      closedWorkedMinutes: closedMinutes,
      workingHours: formatWorkedMinutes(closedMinutes),
      workingHoursDetail:
        closed.length > 1
          ? closed.map((s) => formatWorkedMinutes(clockMinutes(s.start, s.end)) ?? '0h 00m').join(' + ')
          : null,
    };
  }
  const hasOut = ordered.some((punch) => punch.kind === 'OUT');
  const hasIn = ordered.some((punch) => punch.kind === 'IN');
  if (hasOut && !hasIn && previousDay) {
    return {
      currentPunch: 'MISSING_IN',
      currentPunchSince: null,
      openInAt: null,
      closedWorkedMinutes: closedMinutes,
      workingHours: null,
      workingHoursDetail: null,
    };
  }
  return {
    currentPunch: null,
    currentPunchSince: null,
    openInAt: null,
    closedWorkedMinutes: 0,
    workingHours: null,
    workingHoursDetail: null,
  };
}

function clockMinutes(startIso: string, endIso: string): number {
  const start = new Date(startIso);
  const end = new Date(endIso);
  if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime()) || end <= start) return 0;
  start.setSeconds(0, 0);
  end.setSeconds(0, 0);
  return Math.max(0, Math.floor((end.getTime() - start.getTime()) / 60_000));
}

function parseHoursLabel(value: string | null | undefined): number | null {
  if (!value || value === '—') return null;
  const match = value.trim().match(/^(\d+)\s*h\s*(\d{1,2})\s*m$/i);
  if (!match) return null;
  return Number(match[1]) * 60 + Number(match[2]);
}

function formatTime(value: string | null | undefined): string | null {
  if (!value) return null;
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat('en-US', {
    hour: 'numeric',
    minute: '2-digit',
    hour12: true,
  }).format(date);
}

function shiftDisplayName(value: string | null | undefined): string {
  const name = (value ?? '').split('(')[0]?.trim() ?? '';
  return name === '—' || name === '-' ? '' : name;
}

/** Assigned shift window only (e.g. 09:30 AM) — not punch-in/out. */
function formatShiftClock(value: string): string {
  if (/am|pm/i.test(value)) {
    const ampm = value.match(/^(\d{1,2}):(\d{2})\s*(AM|PM)$/i);
    if (!ampm) return value;
    return `${ampm[1]!.padStart(2, '0')}:${ampm[2]} ${ampm[3]!.toUpperCase()}`;
  }
  const hm = value.match(/^(\d{1,2}):(\d{2})$/);
  if (!hm) return value;
  let hour = Number(hm[1]);
  const minute = hm[2]!;
  const meridiem = hour >= 12 ? 'PM' : 'AM';
  const display = hour % 12 || 12;
  return `${String(display).padStart(2, '0')}:${minute} ${meridiem}`;
}

function avatarTone(id: number): string {
  return AVATAR_TONES[Math.abs(id) % AVATAR_TONES.length]!;
}

function toIsoDate(value: Date): string {
  const year = value.getFullYear();
  const month = String(value.getMonth() + 1).padStart(2, '0');
  const day = String(value.getDate()).padStart(2, '0');
  return `${year}-${month}-${day}`;
}

function formatDisplayDate(value: string): string {
  const [year, month, day] = value.slice(0, 10).split('-').map(Number);
  const date = new Date(year!, (month ?? 1) - 1, day ?? 1);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat('en-GB', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
  }).format(date);
}

function downloadCsv(
  filename: string,
  rows: DailyAttendanceRow[],
  regularizationStatus: (row: DailyAttendanceRow) => string = () => '',
): void {
  const header = [
    'Emp ID',
    'Employee Name',
    'Department',
    'Location',
    'Shift',
    'First IN',
    'Last OUT',
    'Worked Hours',
    'Current Punch',
    'Required Hours',
    'Shortfall',
    'Attendance Status',
    'Late Arrival',
    'Early Exit',
    'Remarks',
  ];
  const body = rows.map((row) =>
    [
      row.employeeCode,
      row.employeeName,
      row.department,
      row.location,
      row.shift,
      row.firstIn ?? '',
      row.lastOut ?? '',
      row.workingHours ?? '',
      currentPunchLabel(row.currentPunch),
      row.requiredHours ?? '',
      row.shortfall ?? '',
      row.status,
      row.lateArrivalMinutes == null ? '' : String(row.lateArrivalMinutes),
      row.earlyExitMinutes == null ? '' : String(row.earlyExitMinutes),
      row.remarks,
    ]
      .map(csvEscape)
      .join(','),
  );
  const blob = new Blob([[header.join(','), ...body].join('\n')], {
    type: 'text/csv;charset=utf-8',
  });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}

function uniqueSorted(values: string[]): string[] {
  return [...new Set(values)].sort((a, b) => a.localeCompare(b));
}

function downloadPunchCsv(filename: string, rows: FacePunch[]): void {
  const header = [
    'Employee ID',
    'Employee Name',
    'Punch Time',
    'IN/OUT',
    'Latitude',
    'Longitude',
    'GPS Accuracy (m)',
  ];
  const lines = [
    header.join(','),
    ...rows.map((row) =>
      [
        row.employeeCode || '',
        row.employeeName || '',
        row.effectiveAt,
        row.punchType === 'Out' ? 'OUT' : 'IN',
        row.latitude ?? '',
        row.longitude ?? '',
        row.gpsAccuracyM ?? '',
      ]
        .map((value) => csvEscape(String(value)))
        .join(','),
    ),
  ];
  const blob = new Blob([lines.join('\n')], { type: 'text/csv;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}

function csvEscape(value: string): string {
  if (/[",\n]/.test(value)) return `"${value.replaceAll('"', '""')}"`;
  return value;
}

function extractHttpError(err: HttpErrorResponse): string {
  const detail = err.error?.detail;
  if (typeof detail === 'string' && detail.trim()) return detail;
  if (err.status === 401) return 'Sign in required to load attendance.';
  if (err.status === 403) return 'You do not have permission to view attendance.';
  if (err.status === 0) return 'Cannot reach the API server.';
  return `Failed to load daily attendance (${err.status || 'error'}).`;
}
