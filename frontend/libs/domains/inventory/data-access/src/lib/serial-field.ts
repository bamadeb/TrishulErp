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
import { MatFormField, MatHint, MatLabel } from '@angular/material/form-field';
import { MatInput } from '@angular/material/input';
import { MatOption, MatSelect } from '@angular/material/select';
import { ApiClient, SerialOut, listSerials } from '@trishul/core-api';
import { catchError, of } from 'rxjs';

/** Splits typed serial numbers: one per line, or separated by commas / spaces. */
export function parseSerials(text: string): string[] {
  return text
    .split(/[\s,;]+/)
    .map((s) => s.trim().toUpperCase())
    .filter((s) => s.length > 0);
}

/**
 * Serial numbers of a serialized item on a document line.
 *
 *  - mode "in": stock arriving (GRN, opening stock, an increase): type one serial number per unit.
 *  - mode "out": stock leaving a location: pick the units in stock there (none picked = the oldest go).
 */
@Component({
  selector: 'trishul-serial-field',
  imports: [MatFormField, MatLabel, MatHint, MatInput, MatSelect, MatOption],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (mode() === 'in') {
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Serial numbers</mat-label>
        <textarea
          matInput
          rows="2"
          [value]="text()"
          (input)="onText($any($event.target).value)"
          placeholder="One per unit: a line each, or separated by commas"
        ></textarea>
        <mat-hint [class.bad]="typed().length !== units()"
          >{{ typed().length }} of {{ units() }} entered</mat-hint
        >
      </mat-form-field>
    } @else {
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Serial numbers</mat-label>
        <mat-select
          multiple
          [value]="ids()"
          (valueChange)="ids.set($event)"
          [disabled]="!locationId()"
        >
          @for (s of available(); track s.id) {
            <mat-option [value]="s.id"
              >{{ s.serialNo }}{{ s.lotNo ? ' · ' + s.lotNo : '' }}</mat-option
            >
          }
        </mat-select>
        <mat-hint [class.bad]="ids().length > 0 && ids().length !== units()">
          @if (!locationId()) {
            Choose the location first
          } @else if (ids().length) {
            {{ ids().length }} of {{ units() }} chosen
          } @else {
            {{ available().length }} in stock · none chosen = oldest go
          }
        </mat-hint>
      </mat-form-field>
    }
  `,
  styles: `
    :host {
      display: block;
    }
    mat-form-field {
      width: 100%;
    }
    .bad {
      color: var(--mat-sys-error);
    }
  `,
})
export class SerialField {
  private readonly api = inject(ApiClient);

  readonly mode = input<'in' | 'out'>('in');
  readonly itemId = input<number | null>(null);
  readonly locationId = input<number | null>(null);
  /** Units on the line: the number of serial numbers needed. */
  readonly units = input(0);
  /** Typed serial numbers (mode in). */
  readonly numbers = model<string[]>([]);
  /** Chosen serial ids (mode out). */
  readonly ids = model<number[]>([]);

  protected readonly text = signal('');
  protected readonly typed = computed(() => this.numbers());
  protected readonly available = signal<SerialOut[]>([]);

  constructor() {
    effect(() => {
      const itemId = this.itemId();
      const locationId = this.locationId();
      const out = this.mode() === 'out';
      untracked(() => {
        this.available.set([]);
        this.ids.set([]);
        if (!out || !itemId || !locationId) return;
        this.api
          .call(listSerials, {
            itemId,
            locationId,
            status: 'In stock',
            pageSize: 200,
            sort: 'serialNo',
          })
          .pipe(catchError(() => of({ items: [] as SerialOut[] })))
          .subscribe((page) => this.available.set(page.items));
      });
    });
  }

  protected onText(value: string): void {
    this.text.set(value);
    this.numbers.set(parseSerials(value));
  }
}
