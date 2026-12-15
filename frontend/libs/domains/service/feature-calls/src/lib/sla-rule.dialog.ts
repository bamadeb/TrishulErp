import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormControl, ReactiveFormsModule, Validators } from '@angular/forms';
import { MatButtonModule } from '@angular/material/button';
import {
  MAT_DIALOG_DATA,
  MatDialogModule,
  MatDialogRef,
} from '@angular/material/dialog';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatInputModule } from '@angular/material/input';
import { MatSelectModule } from '@angular/material/select';
import { EMPTY, catchError, finalize } from 'rxjs';
import {
  SLA_PRIORITIES,
  SlaPriority,
  SlaRuleApi,
  SlaRuleFormOptions,
  SlaRuleItem,
} from '@trishul/service-data-access';

export interface SlaRuleDialogData {
  rule: SlaRuleItem | null;
  options: SlaRuleFormOptions;
}

/** Add an SLA rule or change one (rule null = add). Closes with the saved rule. */
@Component({
  selector: 'trishul-sla-rule-dialog',
  imports: [
    ReactiveFormsModule,
    MatDialogModule,
    MatFormFieldModule,
    MatInputModule,
    MatSelectModule,
    MatButtonModule,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>{{ rule ? 'Edit SLA rule' : 'Add SLA rule' }}</h2>
    <mat-dialog-content>
      <p class="hint">
        Leave a field on "All" to match every call. When several rules fit a
        call, the one naming the most fields wins.
      </p>
      <form class="grid" id="sla-form" (ngSubmit)="save()">
        <mat-form-field appearance="outline">
          <mat-label>Brand</mat-label>
          <mat-select [formControl]="brand">
            <mat-option [value]="null">All brands</mat-option>
            @for (b of options.brands; track b.id) {
              <mat-option [value]="b.id">{{ b.name }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Call type</mat-label>
          <mat-select [formControl]="callType">
            <mat-option [value]="null">All call types</mat-option>
            @for (t of options.callTypes; track t.id) {
              <mat-option [value]="t.id">{{ t.name }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Priority</mat-label>
          <mat-select [formControl]="priority">
            <mat-option [value]="null">All priorities</mat-option>
            @for (p of priorities; track p) {
              <mat-option [value]="p">{{ p }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        <span></span>
        <mat-form-field appearance="outline">
          <mat-label>Close within (hours)</mat-label>
          <input
            matInput
            type="number"
            min="0.5"
            step="0.5"
            [formControl]="hours"
          />
          <mat-hint>{{ hoursHint() }}</mat-hint>
          <mat-error>Required: more than 0, at most 9999.</mat-error>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Warn before due (minutes)</mat-label>
          <input matInput type="number" min="0" step="15" [formControl]="warn" />
          <mat-hint>Blank = 60 minutes</mat-hint>
          <mat-error>0 or more.</mat-error>
        </mat-form-field>
      </form>
      <p class="hint small">
        Applies to calls logged from now on; calls already logged keep their
        due time. Calls imported from BYD keep BYD's "Completion By" time.
      </p>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button mat-dialog-close type="button">Cancel</button>
      <button
        mat-flat-button
        type="submit"
        form="sla-form"
        [disabled]="saving()"
      >
        {{ rule ? 'Save' : 'Add rule' }}
      </button>
    </mat-dialog-actions>
  `,
  styles: `
    .grid {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 0.5rem 0.75rem;
      width: 32rem;
      max-width: 100%;
      padding-top: 0.25rem;
    }
    .hint {
      margin: 0 0 0.75rem;
      color: var(--mat-sys-on-surface-variant);
    }
    .small {
      margin-top: 1rem;
      font-size: 0.85rem;
    }
    @media (max-width: 600px) {
      .grid {
        grid-template-columns: 1fr;
      }
    }
  `,
})
export class SlaRuleDialog {
  private readonly api = inject(SlaRuleApi);
  private readonly ref =
    inject<MatDialogRef<SlaRuleDialog, SlaRuleItem>>(MatDialogRef);
  private readonly data = inject<SlaRuleDialogData>(MAT_DIALOG_DATA);
  protected readonly rule = this.data.rule;
  protected readonly options = this.data.options;
  protected readonly priorities = SLA_PRIORITIES;
  protected readonly saving = signal(false);

  protected readonly brand = new FormControl<number | null>(
    this.rule?.principalId ?? null,
  );
  protected readonly callType = new FormControl<number | null>(
    this.rule?.callTypeLookupId ?? null,
  );
  protected readonly priority = new FormControl<SlaPriority | null>(
    this.rule?.priority ?? null,
  );
  protected readonly hours = new FormControl<number | null>(
    this.rule ? Number(this.rule.resolutionHours) : 24,
    [Validators.required, Validators.min(0.1), Validators.max(9999)],
  );
  protected readonly warn = new FormControl<number | null>(
    this.rule ? this.rule.alertBeforeMinutes : 60,
    [Validators.min(0)],
  );

  protected hoursHint(): string {
    const h = this.hours.value;
    return h && h >= 24 ? `= ${formatHours(h)}` : '';
  }

  protected save(): void {
    this.hours.markAsTouched();
    this.warn.markAsTouched();
    if (this.hours.invalid || this.warn.invalid || this.saving()) return;
    const body = {
      principalId: this.brand.value,
      callTypeLookupId: this.callType.value,
      priority: this.priority.value,
      resolutionHours: Math.round((this.hours.value as number) * 10) / 10,
      alertBeforeMinutes: this.warn.value,
    };
    this.saving.set(true);
    const request = this.rule
      ? this.api.update(this.rule.id, this.rule.rowVersion, body)
      : this.api.create(body);
    request
      .pipe(
        finalize(() => this.saving.set(false)),
        catchError(() => EMPTY),
      )
      .subscribe((saved) => this.ref.close(saved));
  }
}

/** 8 -> "8 h", 48 -> "2 days", 30 -> "1 day 6 h". */
export function formatHours(hours: number): string {
  if (hours < 24) return `${trim(hours)} h`;
  const days = Math.floor(hours / 24);
  const rest = hours - days * 24;
  const dayText = `${days} day${days === 1 ? '' : 's'}`;
  return rest ? `${dayText} ${trim(rest)} h` : dayText;
}

function trim(n: number): string {
  return Number.isInteger(n) ? String(n) : n.toFixed(1);
}
