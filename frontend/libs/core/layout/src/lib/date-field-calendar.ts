import {
  ChangeDetectionStrategy,
  Component,
  ElementRef,
  computed,
  inject,
  output,
  signal,
} from '@angular/core';
import { MatButton } from '@angular/material/button';
import { provideNativeDateAdapter } from '@angular/material/core';
import { MatCalendar } from '@angular/material/datepicker';
import {
  DateFieldKind,
  dateOf,
  fieldValue,
  lastDayOf,
  timeOf,
} from './date-field-value';

/** The calendar shown under a date, month or date-and-time field. See installDatePickers. */
@Component({
  selector: 'trishul-date-field-calendar',
  imports: [MatButton, MatCalendar],
  providers: [provideNativeDateAdapter()],
  changeDetection: ChangeDetectionStrategy.OnPush,
  host: {
    role: 'dialog',
    '[attr.aria-label]': "kind() === 'month' ? 'Choose month' : 'Choose date'",
  },
  template: `
    <mat-calendar
      [startAt]="selected()"
      [startView]="kind() === 'month' ? 'year' : 'month'"
      [selected]="selected()"
      [minDate]="minDate()"
      [maxDate]="maxDate()"
      (selectedChange)="pickDate($event)"
      (monthSelected)="pickMonth($event)"
    />
    @if (kind() === 'datetime-local') {
      <label class="time">
        Time
        <input
          type="time"
          [value]="time()"
          (change)="pickTime($any($event.target).value)"
        />
      </label>
    }
    <div class="buttons">
      @if (clearable()) {
        <button mat-button type="button" (click)="clear()">Clear</button>
      }
      <span class="gap"></span>
      @if (kind() === 'datetime-local') {
        <button mat-button type="button" (click)="done.emit()">Done</button>
      } @else {
        <button
          mat-button
          type="button"
          [disabled]="!todayAllowed()"
          (click)="pickToday()"
        >
          {{ kind() === 'month' ? 'This month' : 'Today' }}
        </button>
      }
    </div>
  `,
  styles: `
    :host {
      display: block;
      width: 296px;
      border-radius: 12px;
      background: var(--mat-sys-surface-container-high, #fff);
      color: var(--mat-sys-on-surface, #1a1b1f);
      box-shadow: var(--mat-sys-level2, 0 2px 8px rgb(0 0 0 / 30%));
    }
    .time {
      display: flex;
      align-items: center;
      gap: 12px;
      padding: 0 16px 8px;
      font: var(--mat-sys-body-medium);
    }
    .time input {
      flex: 1;
      padding: 6px 8px;
      border: 1px solid var(--mat-sys-outline, #74777f);
      border-radius: 4px;
      background: transparent;
      color: inherit;
      font: inherit;
    }
    .buttons {
      display: flex;
      padding: 0 8px 8px;
    }
    .gap {
      flex: 1;
    }
  `,
})
export class DateFieldCalendar {
  readonly kind = signal<DateFieldKind>('date');
  /** The field's own value, as the browser keeps it: 2026-12-30, 2026-12 or 2026-12-30T10:30. */
  readonly value = signal('');
  readonly min = signal('');
  readonly max = signal('');
  readonly clearable = signal(true);

  readonly picked = output<string>();
  readonly done = output<void>();

  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef);

  protected readonly selected = computed(() => dateOf(this.value()));
  protected readonly minDate = computed(() => dateOf(this.min()));
  protected readonly maxDate = computed(() => lastDayOf(this.max()));
  protected readonly time = computed(() => timeOf(this.value()));
  protected readonly todayAllowed = computed(() => {
    const today = fieldValue(this.kind(), new Date());
    const min = this.min();
    const max = this.max();
    return (!min || today >= min) && (!max || today <= max);
  });

  /** Moves the keyboard into the calendar. */
  focus(): void {
    this.host.nativeElement
      .querySelector<HTMLElement>('.mat-calendar-body-active')
      ?.focus();
  }

  protected pickDate(date: Date | null): void {
    if (!date || this.kind() === 'month') return;
    this.pick(fieldValue(this.kind(), date, this.time()));
    if (this.kind() === 'date') this.done.emit();
  }

  protected pickMonth(date: Date): void {
    if (this.kind() !== 'month') return;
    this.pick(fieldValue('month', date));
    this.done.emit();
  }

  protected pickTime(time: string): void {
    if (time)
      this.pick(
        fieldValue('datetime-local', this.selected() ?? new Date(), time),
      );
  }

  protected pickToday(): void {
    this.pick(fieldValue(this.kind(), new Date()));
    this.done.emit();
  }

  protected clear(): void {
    this.pick('');
    this.done.emit();
  }

  private pick(value: string): void {
    this.value.set(value);
    this.picked.emit(value);
  }
}
