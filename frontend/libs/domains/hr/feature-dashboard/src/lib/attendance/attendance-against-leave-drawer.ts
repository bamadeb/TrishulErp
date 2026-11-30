import { HttpErrorResponse } from '@angular/common/http';
import {
  ChangeDetectionStrategy,
  Component,
  OnInit,
  computed,
  inject,
  input,
  output,
  signal,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButton, MatIconButton } from '@angular/material/button';
import { provideNativeDateAdapter } from '@angular/material/core';
import { MatDatepicker, MatDatepickerInput, MatDatepickerToggle } from '@angular/material/datepicker';
import { MatFormField, MatLabel, MatSuffix } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatSnackBar } from '@angular/material/snack-bar';
import { AttendanceApi, MineAttendanceDay, RegularizationRow } from '@trishul/hr-data-access';

/** Side drawer: request Present attendance for an approved leave day that has an IN punch. */
@Component({
  selector: 'trishul-attendance-against-leave-drawer',
  imports: [
    FormsModule,
    MatButton,
    MatDatepicker,
    MatDatepickerInput,
    MatDatepickerToggle,
    MatFormField,
    MatIcon,
    MatIconButton,
    MatInput,
    MatLabel,
    MatSuffix,
  ],
  providers: [provideNativeDateAdapter()],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './attendance-against-leave-drawer.html',
  styleUrl: './attendance-against-leave-drawer.scss',
})
export class AttendanceAgainstLeaveDrawer implements OnInit {
  private readonly api = inject(AttendanceApi);
  private readonly snackBar = inject(MatSnackBar);

  /** Seed day when opened from a table row. */
  readonly day = input.required<MineAttendanceDay>();
  readonly employeeId = input.required<number>();
  readonly employeeCode = input<string>('');
  readonly employeeName = input<string>('');
  /** When true, uses HR create endpoint (Daily Attendance on-behalf). */
  readonly onBehalf = input(false);
  readonly closed = output<void>();
  readonly submitted = output<void>();

  protected readonly selectedDate = signal<Date | null>(null);
  protected readonly selectedDay = signal<MineAttendanceDay | null>(null);
  protected readonly items = signal<MineAttendanceDay[]>([]);
  protected readonly regularizations = signal<RegularizationRow[]>([]);
  protected readonly loading = signal(false);
  protected readonly reason = signal('');
  protected readonly submitting = signal(false);
  protected readonly formError = signal('');

  private readonly loadedMonths = new Set<string>();
  private readonly lockedMonths = new Set<string>();
  private readonly pendingMonthLoads = new Set<string>();

  protected readonly reasonCount = computed(() => this.reason().length);
  protected readonly leaveLabel = computed(() => {
    const row = this.selectedDay();
    if (!row) return 'Approved leave';
    const code = row.leaveTypeCode?.trim();
    const name = row.leaveTypeName?.trim();
    if (code && name) return `${name} (${code}) · Approved`;
    if (code) return `${code} · Approved`;
    if (name) return `${name} · Approved`;
    return 'Approved leave';
  });
  protected readonly totalHours = computed(() => {
    const row = this.selectedDay();
    if (row?.workingHours?.trim()) return row.workingHours.trim();
    return '—';
  });
  protected readonly canSubmit = computed(
    () =>
      !!this.selectedDay()?.leaveRequestId &&
      this.reason().trim().length > 0 &&
      this.reason().trim().length <= 250 &&
      !this.submitting() &&
      !this.loading(),
  );

  private readonly dayByIso = computed(() => {
    const map = new Map<string, MineAttendanceDay>();
    for (const row of this.items()) map.set(isoDate(row.date), row);
    return map;
  });

  private readonly regByDate = computed(() => {
    const map = new Map<string, RegularizationRow>();
    for (const row of this.regularizations()) map.set(isoDate(row.attendanceDate), row);
    return map;
  });

  ngOnInit(): void {
    const seed = this.day();
    const iso = isoDate(seed.date);
    const year = Number(iso.slice(0, 4));
    const month = Number(iso.slice(5, 7));
    this.selectedDate.set(parseIso(iso));
    this.selectedDay.set(seed);
    this.items.set([seed]);
    // Preload neighbouring months so the datepicker can move between months.
    this.loadMonth(year, month, iso);
    this.loadMonth(year, month - 1);
    this.loadMonth(year, month + 1);
  }

  /** Only approved leave dates with a valid IN punch (and no blocking request) are selectable. */
  protected eligibleDate = (value: Date | null): boolean => {
    if (!value) return false;
    const key = monthKey(value.getFullYear(), value.getMonth() + 1);
    if (!this.loadedMonths.has(key) || this.lockedMonths.has(key)) return false;
    const row = this.dayByIso().get(toIso(value));
    if (!row) return false;
    return this.isEligible(row);
  };

  protected onDatePicked(value: Date | null): void {
    this.selectedDate.set(value);
    this.formError.set('');
    if (!value) {
      this.selectedDay.set(null);
      return;
    }
    const iso = toIso(value);
    const year = value.getFullYear();
    const month = value.getMonth() + 1;
    if (!this.loadedMonths.has(monthKey(year, month))) {
      this.loadMonth(year, month, iso);
      this.loadMonth(year, month - 1);
      this.loadMonth(year, month + 1);
      return;
    }
    this.applyDay(iso);
  }

  protected onPickerOpened(): void {
    const selected = this.selectedDate() ?? new Date();
    const year = selected.getFullYear();
    const month = selected.getMonth() + 1;
    this.loadMonth(year, month);
    this.loadMonth(year, month - 1);
    this.loadMonth(year, month + 1);
  }

  protected onReasonInput(event: Event): void {
    const value = (event.target as HTMLTextAreaElement).value ?? '';
    this.reason.set(value.slice(0, 250));
    if (this.formError()) this.formError.set('');
  }

  protected close(): void {
    if (this.submitting()) return;
    this.closed.emit();
  }

  protected submit(): void {
    const row = this.selectedDay();
    if (!row?.leaveRequestId) {
      this.formError.set('Select an approved leave date with a valid IN punch.');
      return;
    }
    if (this.reason().trim().length === 0 || this.reason().trim().length > 250) {
      this.formError.set('Enter a reason for this request (max 250 characters).');
      return;
    }
    if (this.submitting()) return;
    this.submitting.set(true);
    this.formError.set('');
    const body = {
      employeeId: this.employeeId(),
      attendanceDate: isoDate(row.date),
      requestType: 'Attendance Against Leave' as const,
      requestedIn: row.firstIn,
      requestedOut: row.lastOut,
      reason: this.reason().trim(),
      leaveRequestId: row.leaveRequestId,
    };
    const request = this.onBehalf()
      ? this.api.createRegularization(body)
      : this.api.createMineRegularization(body);
    request.subscribe({
      next: () => {
        this.submitting.set(false);
        this.snackBar.open('Attendance Against Leave request submitted.', 'OK', { duration: 2500 });
        this.submitted.emit();
      },
      error: (err: unknown) => {
        this.submitting.set(false);
        this.formError.set(messageFrom(err));
      },
    });
  }

  private loadMonth(year: number, month: number, preferIso?: string): void {
    const normalized = normalizeYearMonth(year, month);
    const key = monthKey(normalized.year, normalized.month);
    if (this.loadedMonths.has(key)) {
      if (preferIso) this.applyDay(preferIso);
      return;
    }
    if (this.pendingMonthLoads.has(key)) return;
    this.pendingMonthLoads.add(key);
    this.loading.set(true);
    const employeeId = this.onBehalf() ? this.employeeId() : undefined;
    this.api.mine(normalized.year, normalized.month, employeeId).subscribe({
      next: (page) => {
        this.pendingMonthLoads.delete(key);
        this.loadedMonths.add(key);
        this.loading.set(this.pendingMonthLoads.size > 0);
        const prefix = key;
        this.items.update((prev) => [
          ...prev.filter((row) => !isoDate(row.date).startsWith(prefix)),
          ...(page.items ?? []),
        ]);
        this.regularizations.update((prev) => [
          ...prev.filter((row) => !isoDate(row.attendanceDate).startsWith(prefix)),
          ...(page.regularizations ?? []),
        ]);
        if (page.canRegularize === false || page.isMonthFinalized) this.lockedMonths.add(key);
        else this.lockedMonths.delete(key);
        const target =
          preferIso ??
          (this.selectedDate() ? toIso(this.selectedDate()!) : null) ??
          isoDate(this.day().date);
        if (preferIso || target.startsWith(prefix)) this.applyDay(target);
      },
      error: (err: unknown) => {
        this.pendingMonthLoads.delete(key);
        this.loading.set(this.pendingMonthLoads.size > 0);
        if (preferIso) {
          this.formError.set(messageFrom(err) || 'Could not load attendance for this month.');
        }
      },
    });
  }

  private applyDay(iso: string): void {
    const row = this.dayByIso().get(iso) ?? null;
    if (row && this.isEligible(row)) {
      this.selectedDay.set(row);
      this.selectedDate.set(parseIso(iso));
      return;
    }
    // Keep seed day visible if the picker landed on a non-eligible cell.
    if (iso === isoDate(this.day().date)) {
      this.selectedDay.set(this.day());
      this.selectedDate.set(parseIso(iso));
      return;
    }
    this.selectedDay.set(row);
    if (row) this.selectedDate.set(parseIso(iso));
  }

  private isEligible(row: MineAttendanceDay): boolean {
    if (row.status !== 'On Leave') return false;
    if (!row.leaveRequestId) return false;
    if (!hasValidInPunch(row)) return false;
    const existing = this.regByDate().get(isoDate(row.date));
    if (existing?.status === 'Pending') return false;
    if (existing?.status === 'Approved' && existing.requestType === 'Attendance Against Leave') {
      return false;
    }
    if (existing?.status === 'Approved') return false;
    return true;
  }
}

function hasValidInPunch(row: MineAttendanceDay): boolean {
  if (row.firstIn) return true;
  if (row.currentPunch === 'IN') return true;
  return (row.punches ?? []).some((punch) => punch.kind === 'IN');
}

function isoDate(value: string | Date): string {
  if (typeof value === 'string') return value.slice(0, 10);
  return toIso(value);
}

function toIso(value: Date): string {
  const y = value.getFullYear();
  const m = String(value.getMonth() + 1).padStart(2, '0');
  const d = String(value.getDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
}

function parseIso(iso: string): Date {
  const [y, m, d] = iso.slice(0, 10).split('-').map(Number);
  return new Date(y, (m || 1) - 1, d || 1);
}

function monthKey(year: number, month: number): string {
  const normalized = normalizeYearMonth(year, month);
  return `${normalized.year}-${String(normalized.month).padStart(2, '0')}`;
}

function normalizeYearMonth(year: number, month: number): { year: number; month: number } {
  const date = new Date(year, month - 1, 1);
  return { year: date.getFullYear(), month: date.getMonth() + 1 };
}

function messageFrom(err: unknown): string {
  if (err instanceof HttpErrorResponse) {
    const detail = err.error?.detail ?? err.error?.message;
    if (typeof detail === 'string') return detail;
    if (Array.isArray(detail) && detail.length) {
      const first = detail[0];
      if (typeof first === 'string') return first;
      if (first && typeof first.msg === 'string') return first.msg;
    }
  }
  return err instanceof Error ? err.message : 'Could not submit the request.';
}
