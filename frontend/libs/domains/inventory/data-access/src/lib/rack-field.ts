import { DatePipe, DecimalPipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  model,
  signal,
  untracked,
} from '@angular/core';
import { ControlValueAccessor, NgControl } from '@angular/forms';
import { MatOptgroup } from '@angular/material/core';
import { MatFormField, MatHint, MatLabel } from '@angular/material/form-field';
import {
  MatOption,
  MatSelect,
  MatSelectTrigger,
} from '@angular/material/select';
import {
  ApiClient,
  RackHistoryOut,
  RackOut,
  listItemRackHistory,
} from '@trishul/core-api';
import { catchError, of } from 'rxjs';

/** A rack of the location with what is known about the item in it. */
interface RackChoice {
  rack: RackOut;
  history: RackHistoryOut | null;
}

/**
 * A rack dropdown for a line about an item at a location. The racks the item is in now, or has been in,
 * come first with what is there and what happened last, then the other racks of the location. It is only a
 * reference: any rack of the location can be chosen, and none ("No rack") too.
 *
 * History comes from the stock ledger (GET /inv/items/{id}/rack-history), item by item, location by
 * location and rack by rack; without a permission to see it the dropdown is simply the racks.
 */
@Component({
  selector: 'trishul-rack-field',
  imports: [
    DatePipe,
    DecimalPipe,
    MatFormField,
    MatLabel,
    MatHint,
    MatSelect,
    MatSelectTrigger,
    MatOption,
    MatOptgroup,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <mat-form-field appearance="outline" subscriptSizing="dynamic">
      <mat-label>{{ label() }}</mat-label>
      <mat-select
        [value]="value()"
        [disabled]="disabled()"
        (valueChange)="choose($event)"
        (closed)="onTouched()"
      >
        <mat-select-trigger>{{ selectedCode() }}</mat-select-trigger>
        <mat-option [value]="null">{{ noneLabel() }}</mat-option>
        @if (known().length) {
          <mat-optgroup label="Where this item is or has been">
            @for (c of known(); track c.rack.id) {
              <mat-option [value]="c.rack.id">
                {{ c.rack.code }}
                <span class="rack-note">
                  @if (c.history && +c.history.qtyOnHand > 0) {
                    · {{ c.history.qtyOnHand | number: '1.0-3' }} here now
                  } @else {
                    · used before
                  }
                  @if (c.history) {
                    · {{ c.history.lastMovement }}
                    {{ c.history.lastMoveAt | date: 'd MMM' }}
                  }
                </span>
              </mat-option>
            }
          </mat-optgroup>
        }
        @if (others().length) {
          <mat-optgroup [label]="known().length ? 'Other racks' : 'Racks'">
            @for (c of others(); track c.rack.id) {
              <mat-option [value]="c.rack.id">{{ c.rack.code }}</mat-option>
            }
          </mat-optgroup>
        }
      </mat-select>
      @if (hint(); as text) {
        <mat-hint>{{ text }}</mat-hint>
      }
    </mat-form-field>
  `,
  styles: `
    .rack-note {
      font-size: 0.8em;
      color: var(--mat-sys-on-surface-variant);
    }
  `,
})
export class RackField implements ControlValueAccessor {
  private readonly api = inject(ApiClient);
  private readonly ngControl = inject(NgControl, {
    self: true,
    optional: true,
  });

  readonly label = input('Rack');
  /** The empty choice: "No rack" when putting stock in, "Any rack" when taking it out. */
  readonly noneLabel = input('No rack');
  /** The racks of the location (blocked ones left out by the caller when stock goes in). */
  readonly racks = input<RackOut[]>([]);
  readonly itemId = input<number | null>(null);
  readonly locationId = input<number | null>(null);
  /** Shown while the field is disabled, e.g. "Choose the location first". */
  readonly disabledHint = input<string | null>(null);

  /** The chosen rack: bound with a form control, or two-way with [(value)]. */
  readonly value = model<number | null>(null);
  protected readonly disabled = signal(false);
  private readonly history = signal<RackHistoryOut[]>([]);
  private onChange: (value: number | null) => void = () => undefined;
  protected onTouched: () => void = () => undefined;
  private asked = 0;

  /** The location's racks the item has stock in or has been in, those holding most first. */
  protected readonly known = computed<RackChoice[]>(() => {
    const byId = new Map(this.racks().map((r) => [r.id, r]));
    return this.history()
      .filter((h) => byId.has(h.binId))
      .map((h) => ({ rack: byId.get(h.binId) as RackOut, history: h }));
  });
  protected readonly others = computed<RackChoice[]>(() => {
    const seen = new Set(this.known().map((c) => c.rack.id));
    return this.racks()
      .filter((r) => !seen.has(r.id))
      .map((rack) => ({ rack, history: null }));
  });
  protected readonly selectedCode = computed(
    () => this.racks().find((r) => r.id === this.value())?.code ?? '',
  );
  /** A reminder where the item was, when a rack outside that is chosen (or none): only a reference. */
  protected readonly hint = computed(() => {
    if (this.disabled()) return this.disabledHint();
    const known = this.known();
    if (!known.length) return null;
    const chosen = this.value();
    if (chosen !== null && known.some((c) => c.rack.id === chosen)) return null;
    const names = known.slice(0, 3).map((c) => c.rack.code);
    return `Item was in ${names.join(', ')}${known.length > 3 ? '…' : ''}${
      chosen !== null ? ': a new rack for it' : ''
    }`;
  });

  constructor() {
    if (this.ngControl) this.ngControl.valueAccessor = this;
    effect(() => {
      const item = this.itemId();
      const location = this.locationId();
      untracked(() => this.load(item, location));
    });
  }

  private load(item: number | null, location: number | null): void {
    const ask = ++this.asked;
    if (!item || !location) {
      this.history.set([]);
      return;
    }
    this.api
      .call(listItemRackHistory, { itemId: item, locationId: location })
      .pipe(catchError(() => of([] as RackHistoryOut[])))
      .subscribe((history) => {
        if (ask === this.asked) this.history.set(history);
      });
  }

  protected choose(bin: number | null): void {
    this.value.set(bin);
    this.onChange(bin);
  }

  writeValue(value: number | null): void {
    this.value.set(value ?? null);
  }

  registerOnChange(fn: (value: number | null) => void): void {
    this.onChange = fn;
  }

  registerOnTouched(fn: () => void): void {
    this.onTouched = fn;
  }

  setDisabledState(isDisabled: boolean): void {
    this.disabled.set(isDisabled);
  }
}
