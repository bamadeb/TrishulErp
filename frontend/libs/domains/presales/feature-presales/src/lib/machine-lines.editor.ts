import {
  ChangeDetectionStrategy,
  Component,
  computed,
  input,
  model,
} from '@angular/core';
import { MatButton } from '@angular/material/button';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatInput } from '@angular/material/input';
import { MatOption, MatSelect } from '@angular/material/select';
import { DealItemIn, ModelOption } from '@trishul/core-api';

/**
 * The machines of a deal: model, how many and the price the salesperson expects. One deal covers one brand, so once
 * the first machine is chosen only models of that brand are offered for the others.
 */
@Component({
  selector: 'trishul-machine-lines',
  imports: [MatButton, MatFormField, MatLabel, MatInput, MatSelect, MatOption],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styles: `
    .line {
      display: grid;
      grid-template-columns: minmax(10rem, 1fr) 5rem 8rem auto;
      gap: 0.5rem;
      align-items: start;
    }
    .head {
      margin: 0.5rem 0 0.25rem;
      font: var(--mat-sys-title-small);
    }
  `,
  template: `
    <div class="head">Machines</div>
    @for (line of lines(); track $index; let i = $index) {
      <div class="line">
        <mat-form-field appearance="outline" subscriptSizing="dynamic">
          <mat-label>Model</mat-label>
          <mat-select
            [value]="line.machineModelId"
            (valueChange)="change(i, { machineModelId: $event })"
          >
            @for (m of allowed(); track m.id) {
              <mat-option [value]="m.id">{{ m.name }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline" subscriptSizing="dynamic">
          <mat-label>Qty</mat-label>
          <input
            matInput
            type="number"
            min="1"
            max="999"
            [value]="line.quantity ?? 1"
            (change)="change(i, { quantity: toQty($any($event.target).value) })"
          />
        </mat-form-field>
        <mat-form-field appearance="outline" subscriptSizing="dynamic">
          <mat-label>Price each (₹)</mat-label>
          <input
            matInput
            type="number"
            min="0"
            [value]="line.expectedUnitPrice ?? ''"
            (change)="
              change(i, {
                expectedUnitPrice: toPrice($any($event.target).value),
              })
            "
          />
        </mat-form-field>
        <button
          mat-button
          type="button"
          [attr.aria-label]="'Remove machine ' + (i + 1)"
          (click)="remove(i)"
        >
          Remove
        </button>
      </div>
    }
    <button mat-stroked-button type="button" (click)="add()">
      Add a machine
    </button>
  `,
})
export class MachineLinesEditor {
  readonly models = input.required<ModelOption[]>();
  readonly lines = model.required<DealItemIn[]>();

  /** Models of the brand already chosen (all models while no machine has been chosen). */
  protected readonly allowed = computed(() => {
    const first = this.lines().find((l) => l.machineModelId);
    const brand = first
      ? this.models().find((m) => m.id === first.machineModelId)?.principalId
      : null;
    return brand == null
      ? this.models()
      : this.models().filter((m) => m.principalId === brand);
  });

  protected change(index: number, patch: Partial<DealItemIn>): void {
    this.lines.update((all) =>
      all.map((l, i) => (i === index ? { ...l, ...patch } : l)),
    );
  }

  protected add(): void {
    this.lines.update((all) => [
      ...all,
      { machineModelId: 0, quantity: 1, expectedUnitPrice: null },
    ]);
  }

  protected remove(index: number): void {
    this.lines.update((all) => all.filter((_, i) => i !== index));
  }

  protected toQty(raw: string): number {
    return Math.min(999, Math.max(1, Math.round(+raw || 1)));
  }

  protected toPrice(raw: string): number | null {
    return raw === '' ? null : Math.max(0, +raw);
  }
}

/** True when every line has a model chosen (a new line starts with none). */
export function linesComplete(lines: DealItemIn[]): boolean {
  return lines.every((l) => l.machineModelId > 0 && (l.quantity ?? 1) >= 1);
}
