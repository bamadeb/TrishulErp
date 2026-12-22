import {
  ChangeDetectionStrategy,
  Component,
  inject,
  signal,
} from '@angular/core';
import {
  AbstractControl,
  FormControl,
  FormGroup,
  ReactiveFormsModule,
  ValidationErrors,
  Validators,
} from '@angular/forms';
import { MatButtonModule } from '@angular/material/button';
import { MatCheckboxModule } from '@angular/material/checkbox';
import {
  MAT_DIALOG_DATA,
  MatDialog,
  MatDialogModule,
  MatDialogRef,
} from '@angular/material/dialog';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatInputModule } from '@angular/material/input';
import {
  ApiClient,
  MachineMaintenance,
  ScheduleStepOut,
  addMachineMeterReading,
  addServiceScheduleStep,
  updateServiceScheduleStep,
  withRowVersion,
} from '@trishul/core-api';
import { EMPTY, Observable, catchError, finalize } from 'rxjs';

const STYLES = `
  .sub {
    margin: 0 0 12px;
    color: var(--mat-sys-on-surface-variant);
  }
  .grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    column-gap: 12px;
  }
  .wide {
    grid-column: 1 / -1;
  }
  .error {
    margin: 0 0 8px;
    color: var(--mat-sys-error);
  }
`;

function whole(value: number | null): number | null {
  return value === null || (value as unknown) === '' ? null : Number(value);
}

/** A step needs the hour-meter reading, the days, or both. */
function hoursOrDays(group: AbstractControl): ValidationErrors | null {
  const hours = group.get('dueAtHmr')?.value;
  const days = group.get('dueAfterDays')?.value;
  const blank = (v: unknown) => v === null || v === '';
  return blank(hours) && blank(days) ? { hoursOrDays: true } : null;
}

export interface ScheduleStepDialogData {
  modelId: number;
  modelName: string;
  step?: ScheduleStepOut;
}

/** Add or change one service in a model's maintenance schedule. Closes with the model's updated schedule. */
@Component({
  selector: 'trishul-schedule-step-dialog',
  imports: [
    ReactiveFormsModule,
    MatDialogModule,
    MatFormFieldModule,
    MatInputModule,
    MatCheckboxModule,
    MatButtonModule,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>{{ data.step ? 'Change service' : 'Add service' }}</h2>
    <mat-dialog-content>
      <p class="sub">Model {{ data.modelName }}</p>
      <form [formGroup]="form" class="grid" id="step-form" (ngSubmit)="save()">
        <mat-form-field appearance="outline" class="wide">
          <mat-label>Service</mat-label>
          <input
            matInput
            formControlName="serviceName"
            maxlength="80"
            placeholder="e.g. 250 Hr service"
          />
          @if (form.controls.serviceName.hasError('required')) {
            <mat-error>Name the service.</mat-error>
          }
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Due at hour meter (h)</mat-label>
          <input
            matInput
            type="number"
            min="1"
            step="1"
            formControlName="dueAtHmr"
          />
          @if (form.controls.dueAtHmr.invalid) {
            <mat-error>Whole hours, 1 or more.</mat-error>
          }
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Or days after commissioning</mat-label>
          <input
            matInput
            type="number"
            min="1"
            max="7300"
            step="1"
            formControlName="dueAfterDays"
          />
          <mat-hint>Whichever comes first</mat-hint>
          @if (form.controls.dueAfterDays.invalid) {
            <mat-error>1 to 7300 days.</mat-error>
          }
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Tolerance (± hours)</mat-label>
          <input
            matInput
            type="number"
            min="0"
            max="1000"
            step="1"
            formControlName="toleranceHmr"
          />
          <mat-hint>Overdue only after this many hours past due</mat-hint>
          @if (form.controls.toleranceHmr.invalid) {
            <mat-error>0 to 1000 hours.</mat-error>
          }
        </mat-form-field>
        <mat-checkbox formControlName="isFree" class="free"
          >Free service</mat-checkbox
        >
        @if (form.touched && form.hasError('hoursOrDays')) {
          <p class="error wide">
            Give the hour-meter reading, the days, or both.
          </p>
        }
      </form>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button type="button" mat-dialog-close>Cancel</button>
      <button
        mat-flat-button
        type="submit"
        form="step-form"
        [disabled]="saving()"
      >
        {{ data.step ? 'Save' : 'Add' }}
      </button>
    </mat-dialog-actions>
  `,
  styles: STYLES + `.free { align-self: center; margin-top: 8px; }`,
})
export class ScheduleStepDialog {
  protected readonly data = inject<ScheduleStepDialogData>(MAT_DIALOG_DATA);
  private readonly ref = inject(
    MatDialogRef<ScheduleStepDialog, ScheduleStepOut[]>,
  );
  private readonly api = inject(ApiClient);
  protected readonly saving = signal(false);
  protected readonly form = new FormGroup(
    {
      serviceName: new FormControl(this.data.step?.serviceName ?? '', {
        nonNullable: true,
        validators: [Validators.required, Validators.maxLength(80)],
      }),
      dueAtHmr: new FormControl<number | null>(
        this.data.step?.dueAtHmr ?? null,
        [
          Validators.min(1),
          Validators.max(1_000_000),
          Validators.pattern(/^\d+$/),
        ],
      ),
      dueAfterDays: new FormControl<number | null>(
        this.data.step?.dueAfterDays ?? null,
        [Validators.min(1), Validators.max(7300), Validators.pattern(/^\d+$/)],
      ),
      toleranceHmr: new FormControl<number | null>(
        this.data.step?.toleranceHmr ?? null,
        [Validators.min(0), Validators.max(1000), Validators.pattern(/^\d+$/)],
      ),
      isFree: new FormControl(this.data.step?.isFree ?? false, {
        nonNullable: true,
      }),
    },
    { validators: hoursOrDays },
  );

  protected save(): void {
    this.form.markAllAsTouched();
    if (this.form.invalid || this.saving()) return;
    const v = this.form.getRawValue();
    const body = {
      serviceName: v.serviceName.trim(),
      dueAtHmr: whole(v.dueAtHmr),
      dueAfterDays: whole(v.dueAfterDays),
      toleranceHmr: whole(v.toleranceHmr),
      isFree: v.isFree,
    };
    const step = this.data.step;
    const request: Observable<ScheduleStepOut[]> = step
      ? this.api.call(
          updateServiceScheduleStep,
          { stepId: step.id, body },
          withRowVersion(step.rowVersion),
        )
      : this.api.call(addServiceScheduleStep, {
          modelId: this.data.modelId,
          body,
        });
    this.saving.set(true);
    request
      .pipe(
        finalize(() => this.saving.set(false)),
        catchError(() => EMPTY), // the error toast has been shown
      )
      .subscribe((steps) => this.ref.close(steps));
  }
}

export function openScheduleStepDialog(
  dialog: MatDialog,
  data: ScheduleStepDialogData,
): Observable<ScheduleStepOut[] | undefined> {
  return dialog
    .open<ScheduleStepDialog, ScheduleStepDialogData, ScheduleStepOut[]>(
      ScheduleStepDialog,
      { data, width: '34rem', autoFocus: 'first-tabbable' },
    )
    .afterClosed();
}

export interface MeterReadingDialogData {
  machineId: number;
  serialNumber: string;
  currentHmr: string | null;
}

function localNow(): string {
  const now = new Date();
  now.setMinutes(now.getMinutes() - now.getTimezoneOffset());
  return now.toISOString().slice(0, 16);
}

/** Record an hour-meter reading told by the customer. Closes with the machine's updated maintenance. */
@Component({
  selector: 'trishul-meter-reading-dialog',
  imports: [
    ReactiveFormsModule,
    MatDialogModule,
    MatFormFieldModule,
    MatInputModule,
    MatButtonModule,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>Record hour-meter reading</h2>
    <mat-dialog-content>
      <p class="sub">
        Machine {{ data.serialNumber }}
        @if (data.currentHmr) {
          · last {{ data.currentHmr }} h
        }
      </p>
      <form
        [formGroup]="form"
        class="grid"
        id="reading-form"
        (ngSubmit)="save()"
      >
        <mat-form-field appearance="outline">
          <mat-label>Reading (h)</mat-label>
          <input matInput inputmode="decimal" formControlName="readingHmr" />
          @if (form.controls.readingHmr.invalid) {
            <mat-error>Hours, up to 1 decimal.</mat-error>
          }
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Read on</mat-label>
          <input matInput type="datetime-local" formControlName="readingAt" />
          @if (form.controls.readingAt.hasError('required')) {
            <mat-error>When was it read?</mat-error>
          }
        </mat-form-field>
      </form>
      <p class="sub">
        Service reports add their reading on their own when submitted.
      </p>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button type="button" mat-dialog-close>Cancel</button>
      <button
        mat-flat-button
        type="submit"
        form="reading-form"
        [disabled]="saving()"
      >
        Save
      </button>
    </mat-dialog-actions>
  `,
  styles: STYLES,
})
export class MeterReadingDialog {
  protected readonly data = inject<MeterReadingDialogData>(MAT_DIALOG_DATA);
  private readonly ref = inject(
    MatDialogRef<MeterReadingDialog, MachineMaintenance>,
  );
  private readonly api = inject(ApiClient);
  protected readonly saving = signal(false);
  protected readonly form = new FormGroup({
    readingHmr: new FormControl('', {
      nonNullable: true,
      validators: [Validators.required, Validators.pattern(/^\d{1,9}(\.\d)?$/)],
    }),
    readingAt: new FormControl(localNow(), {
      nonNullable: true,
      validators: [Validators.required],
    }),
  });

  protected save(): void {
    this.form.markAllAsTouched();
    if (this.form.invalid || this.saving()) return;
    const v = this.form.getRawValue();
    this.saving.set(true);
    this.api
      .call(addMachineMeterReading, {
        machineId: this.data.machineId,
        body: {
          readingHmr: v.readingHmr.trim(),
          readingAt: new Date(v.readingAt).toISOString(),
        },
      })
      .pipe(
        finalize(() => this.saving.set(false)),
        catchError(() => EMPTY),
      )
      .subscribe((maintenance) => this.ref.close(maintenance));
  }
}

export function openMeterReadingDialog(
  dialog: MatDialog,
  data: MeterReadingDialogData,
): Observable<MachineMaintenance | undefined> {
  return dialog
    .open<MeterReadingDialog, MeterReadingDialogData, MachineMaintenance>(
      MeterReadingDialog,
      { data, width: '30rem', autoFocus: 'first-tabbable' },
    )
    .afterClosed();
}
