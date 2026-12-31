import { DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  output,
  signal,
  untracked,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatIcon } from '@angular/material/icon';
import { MatProgressBar } from '@angular/material/progress-bar';
import {
  ScheduleApi,
  ScheduleDay,
  ScheduleQuery,
} from '@trishul/service-data-access';
import { EMPTY, Subject, catchError, switchMap, tap } from 'rxjs';

type Kind = Exclude<keyof ScheduleDay, 'day'>;

/** What a day shows, the most urgent first. */
const KINDS: readonly { key: Kind; label: string; tone: string }[] = [
  { key: 'overdue', label: 'overdue', tone: 'danger' },
  { key: 'due', label: 'due', tone: 'warn' },
  { key: 'upcoming', label: 'upcoming', tone: 'info' },
  { key: 'callRaised', label: 'call raised', tone: 'info' },
  { key: 'done', label: 'done', tone: 'good' },
  { key: 'skipped', label: 'skipped', tone: 'neutral' },
];

interface Cell {
  date: string;
  number: number;
  total: number;
  lines: { count: number; label: string; tone: string }[];
}

function iso(date: Date): string {
  return date.toLocaleDateString('en-CA');
}

/** The service schedule as a month, Monday first. Clicking a day asks the page to list its services. */
@Component({
  selector: 'trishul-schedule-month',
  imports: [DatePipe, MatButton, MatIconButton, MatIcon, MatProgressBar],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="bar">
      <button
        mat-icon-button
        type="button"
        aria-label="Previous month"
        (click)="move(-1)"
      >
        <mat-icon>chevron_left</mat-icon>
      </button>
      <h2 aria-live="polite">{{ month() | date: 'MMMM yyyy' }}</h2>
      <button
        mat-icon-button
        type="button"
        aria-label="Next month"
        (click)="move(1)"
      >
        <mat-icon>chevron_right</mat-icon>
      </button>
      <button mat-button type="button" (click)="toToday()">This month</button>
      <span class="total">{{ total() }} services</span>
    </div>
    <div class="progress">
      @if (loading()) {
        <mat-progress-bar mode="indeterminate" />
      }
    </div>
    @if (failed()) {
      <p class="message" role="alert">
        Could not load the month.
        <button mat-button type="button" (click)="load()">Try again</button>
      </p>
    }
    <div class="grid" role="group" aria-label="Services per day">
      @for (name of weekdays; track name) {
        <span class="weekday">{{ name }}</span>
      }
      @for (blank of blanks(); track $index) {
        <span class="blank"></span>
      }
      @for (cell of cells(); track cell.date) {
        <button
          type="button"
          class="day"
          [class.today]="cell.date === today"
          [class.empty]="!cell.total"
          [disabled]="!cell.total"
          [attr.aria-label]="label(cell)"
          (click)="dayPicked.emit(cell.date)"
        >
          <span class="number">
            {{ cell.number }}
            <span class="name">{{ cell.date | date: 'EEE' }}</span>
          </span>
          @for (line of cell.lines; track line.label) {
            <span class="line" [class]="line.tone"
              >{{ line.count }} {{ line.label }}</span
            >
          }
        </button>
      }
    </div>
    @if (!loading() && !failed() && !total()) {
      <p class="message">No services are planned in this month.</p>
    }
  `,
  styles: `
    .bar {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 0.25rem;
    }
    h2 {
      min-width: 10rem;
      margin: 0;
      font: var(--mat-sys-title-medium);
      text-align: center;
    }
    .total {
      margin-left: auto;
      color: var(--mat-sys-on-surface-variant);
    }
    .progress {
      height: 4px;
    }
    .message {
      color: var(--mat-sys-on-surface-variant);
    }
    .grid {
      display: grid;
      grid-template-columns: repeat(7, minmax(0, 1fr));
      gap: 0.35rem;
    }
    .weekday {
      padding: 0.25rem 0.5rem;
      font: var(--mat-sys-label-medium);
      color: var(--mat-sys-on-surface-variant);
    }
    .day {
      display: flex;
      flex-direction: column;
      gap: 0.2rem;
      min-height: 6rem;
      padding: 0.5rem;
      border: 1px solid var(--mat-sys-outline-variant);
      border-radius: var(--mat-sys-corner-small);
      background: var(--mat-sys-surface);
      color: inherit;
      font: var(--mat-sys-body-small);
      text-align: left;
      cursor: pointer;
    }
    .day.empty {
      background: transparent;
      color: var(--mat-sys-on-surface-variant);
      cursor: default;
    }
    .day:not(.empty):hover,
    .day:focus-visible {
      border-color: var(--mat-sys-primary);
      background: var(--mat-sys-surface-container-high);
    }
    .day.today {
      border: 2px solid var(--mat-sys-primary);
    }
    .number {
      font: var(--mat-sys-title-small);
    }
    .name {
      display: none;
    }
    .line {
      padding: 0 0.35rem;
      border-radius: 0.25rem;
      background: var(--mat-sys-surface-container-high);
    }
    .line.danger {
      color: var(--mat-sys-on-error-container);
      background: var(--mat-sys-error-container);
    }
    .line.warn {
      color: #7c2d12;
      background: #ffedd5;
    }
    .line.info {
      color: var(--mat-sys-on-primary-container);
      background: var(--mat-sys-primary-container);
    }
    .line.good {
      color: #14532d;
      background: #dcfce7;
    }
    /* On a phone the month is a list of the days that have services. */
    @media (max-width: 700px) {
      .grid {
        grid-template-columns: 1fr;
      }
      .weekday,
      .blank,
      .day.empty {
        display: none;
      }
      .day {
        flex-flow: row wrap;
        align-items: center;
        min-height: 3rem;
      }
      .number {
        min-width: 4rem;
      }
      .name {
        display: inline;
      }
    }
  `,
})
export class ScheduleMonth {
  private readonly api = inject(ScheduleApi);
  /** The page's filters; its dates and status don't apply here. */
  readonly query = input.required<ScheduleQuery>();
  /** The day whose services to list, as yyyy-mm-dd. */
  readonly dayPicked = output<string>();

  protected readonly weekdays = [
    'Mon',
    'Tue',
    'Wed',
    'Thu',
    'Fri',
    'Sat',
    'Sun',
  ];
  protected readonly today = iso(new Date());
  protected readonly month = signal(firstOfMonth(new Date()));
  private readonly days = signal<ScheduleDay[]>([]);
  protected readonly loading = signal(false);
  protected readonly failed = signal(false);

  protected readonly blanks = computed(() =>
    Array.from({ length: (this.month().getDay() + 6) % 7 }),
  );
  protected readonly cells = computed((): Cell[] => {
    const first = this.month();
    const byDate = new Map(this.days().map((d) => [d.day, d]));
    const count = new Date(
      first.getFullYear(),
      first.getMonth() + 1,
      0,
    ).getDate();
    return Array.from({ length: count }, (_, i) => {
      const date = iso(new Date(first.getFullYear(), first.getMonth(), i + 1));
      const day = byDate.get(date);
      const lines = day
        ? KINDS.filter((k) => day[k.key]).map((k) => ({
            count: day[k.key],
            label: k.label,
            tone: k.tone,
          }))
        : [];
      return {
        date,
        number: i + 1,
        lines,
        total: lines.reduce((sum, l) => sum + l.count, 0),
      };
    });
  });
  protected readonly total = computed(() =>
    this.cells().reduce((sum, c) => sum + c.total, 0),
  );

  private readonly load$ = new Subject<void>();

  constructor() {
    this.load$
      .pipe(
        tap(() => {
          this.loading.set(true);
          this.failed.set(false);
        }),
        // Going quickly through the months, only the last one counts.
        switchMap(() =>
          this.api.calendar(iso(this.month()).slice(0, 7), this.query()).pipe(
            catchError(() => {
              this.days.set([]);
              this.loading.set(false);
              this.failed.set(true);
              return EMPTY;
            }),
          ),
        ),
        takeUntilDestroyed(),
      )
      .subscribe((calendar) => {
        this.days.set(calendar.days);
        this.loading.set(false);
      });
    effect(() => {
      this.month();
      this.query();
      untracked(() => this.load());
    });
  }

  load(): void {
    this.load$.next();
  }

  protected move(months: number): void {
    this.month.update(
      (m) => new Date(m.getFullYear(), m.getMonth() + months, 1),
    );
  }

  protected toToday(): void {
    this.month.set(firstOfMonth(new Date()));
  }

  protected label(cell: Cell): string {
    const day = new Date(`${cell.date}T00:00`).toLocaleDateString('en-IN', {
      day: 'numeric',
      month: 'long',
    });
    const text = cell.lines.map((l) => `${l.count} ${l.label}`).join(', ');
    return `${day}: ${text || 'no services'}`;
  }
}

function firstOfMonth(date: Date): Date {
  return new Date(date.getFullYear(), date.getMonth(), 1);
}
