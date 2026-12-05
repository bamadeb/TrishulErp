import { ChangeDetectionStrategy, Component, inject } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import {
  FormControl,
  FormGroup,
  ReactiveFormsModule,
  Validators,
} from '@angular/forms';
import { MatButton } from '@angular/material/button';
import {
  MAT_DIALOG_DATA,
  MatDialogActions,
  MatDialogClose,
  MatDialogContent,
  MatDialogTitle,
} from '@angular/material/dialog';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatInput } from '@angular/material/input';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatDialogRef } from '@angular/material/dialog';
import {
  NO_PRESALES_OPTIONS,
  PresalesLookups,
} from '@trishul/presales-data-access';

export interface LoseResult {
  reasonLookupId: number;
  note: string | null;
}

/** Why a lead is lost. */
@Component({
  selector: 'trishul-lose-lead-dialog',
  imports: [
    ReactiveFormsModule,
    MatButton,
    MatDialogTitle,
    MatDialogContent,
    MatDialogActions,
    MatDialogClose,
    MatFormField,
    MatLabel,
    MatInput,
    MatSelect,
    MatOption,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>Mark lead as lost</h2>
    <mat-dialog-content>
      <form
        [formGroup]="form"
        style="display: grid; gap: 0.5rem; min-width: 20rem"
      >
        <mat-form-field appearance="outline">
          <mat-label>Reason</mat-label>
          <mat-select formControlName="reasonLookupId">
            @for (r of options().lostReasons; track r.id) {
              <mat-option [value]="r.id">{{ r.label }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Note</mat-label>
          <textarea
            matInput
            formControlName="note"
            maxlength="300"
            rows="3"
          ></textarea>
        </mat-form-field>
      </form>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button mat-dialog-close>Cancel</button>
      <button
        mat-flat-button
        [disabled]="form.invalid"
        (click)="ref.close(result())"
      >
        Mark as lost
      </button>
    </mat-dialog-actions>
  `,
})
export class LoseLeadDialog {
  protected readonly ref =
    inject<MatDialogRef<LoseLeadDialog, LoseResult>>(MatDialogRef);
  protected readonly options = toSignal(inject(PresalesLookups).options(), {
    initialValue: NO_PRESALES_OPTIONS,
  });
  protected readonly form = new FormGroup({
    reasonLookupId: new FormControl<number | null>(null, Validators.required),
    note: new FormControl<string | null>(null),
  });

  protected result(): LoseResult {
    const v = this.form.getRawValue();
    return { reasonLookupId: v.reasonLookupId as number, note: v.note || null };
  }
}

export interface PickData {
  title: string;
  label: string;
  confirmText: string;
  options: { id: number; name: string }[];
  current?: number | null;
}

/** Pick one entry of a list (a salesperson, a brand). */
@Component({
  selector: 'trishul-pick-dialog',
  imports: [
    ReactiveFormsModule,
    MatButton,
    MatDialogTitle,
    MatDialogContent,
    MatDialogActions,
    MatDialogClose,
    MatFormField,
    MatLabel,
    MatSelect,
    MatOption,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>{{ data.title }}</h2>
    <mat-dialog-content>
      <mat-form-field appearance="outline" style="min-width: 20rem">
        <mat-label>{{ data.label }}</mat-label>
        <mat-select [formControl]="choice">
          @for (o of data.options; track o.id) {
            <mat-option [value]="o.id">{{ o.name }}</mat-option>
          }
        </mat-select>
      </mat-form-field>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button mat-dialog-close>Cancel</button>
      <button
        mat-flat-button
        [disabled]="choice.invalid"
        [mat-dialog-close]="choice.value"
      >
        {{ data.confirmText }}
      </button>
    </mat-dialog-actions>
  `,
})
export class PickDialog {
  protected readonly data = inject<PickData>(MAT_DIALOG_DATA);
  protected readonly choice = new FormControl<number | null>(
    this.data.current ?? null,
    Validators.required,
  );
}
