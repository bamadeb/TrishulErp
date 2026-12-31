import { DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  inject,
  signal,
} from '@angular/core';
import {
  FormControl,
  NonNullableFormBuilder,
  ReactiveFormsModule,
  Validators,
} from '@angular/forms';
import { MatButtonModule } from '@angular/material/button';
import {
  MAT_DIALOG_DATA,
  MatDialogModule,
  MatDialogRef,
} from '@angular/material/dialog';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatInputModule } from '@angular/material/input';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatSelectModule } from '@angular/material/select';
import {
  PlannedServiceHistory,
  PlannedServiceItem,
  ScheduleApi,
  ScheduleEngineer,
  plannedServiceName,
} from '@trishul/service-data-access';
import { EMPTY, Observable, catchError, finalize } from 'rxjs';

export type PlannedServiceAction = 'reschedule' | 'assign' | 'skip';

export interface PlannedServiceDialogData {
  item: PlannedServiceItem;
  action: PlannedServiceAction;
}

const TITLES: Record<PlannedServiceAction, string> = {
  reschedule: 'Change date',
  assign: 'Assign engineer',
  skip: 'Skip service',
};

function localToday(): string {
  const now = new Date();
  const two = (n: number) => String(n).padStart(2, '0');
  return `${now.getFullYear()}-${two(now.getMonth() + 1)}-${two(now.getDate())}`;
}

/** Move, assign or skip one planned service. Closes with the changed service. */
@Component({
  selector: 'trishul-planned-service-dialog',
  imports: [
    DatePipe,
    ReactiveFormsModule,
    MatDialogModule,
    MatFormFieldModule,
    MatInputModule,
    MatSelectModule,
    MatButtonModule,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>{{ title }}</h2>
    <mat-dialog-content>
      <p class="for">
        <b>{{ item.serialNumber }}</b> · {{ name }}, planned for
        {{ item.dueDate | date: 'dd MMM yyyy' }}
      </p>
      <form [formGroup]="form" (ngSubmit)="save()" id="planned-form">
        @if (data.action === 'reschedule') {
          <mat-form-field appearance="outline">
            <mat-label>New date</mat-label>
            <input
              matInput
              type="date"
              formControlName="dueDate"
              [min]="today"
              [max]="item.contractEnd ?? ''"
            />
            @if (item.contractEnd) {
              <mat-hint
                >The ASC ends on
                {{ item.contractEnd | date: 'dd MMM yyyy' }}.</mat-hint
              >
            }
            <mat-error>Choose the new date.</mat-error>
          </mat-form-field>
        }
        @if (data.action === 'assign') {
          <mat-form-field appearance="outline">
            <mat-label>Engineer</mat-label>
            <mat-select formControlName="engineerId">
              <mat-option [value]="null">Nobody</mat-option>
              @for (e of engineers(); track e.id) {
                <mat-option [value]="e.id"
                  >{{ e.name }} ({{ e.employeeCode }})</mat-option
                >
              }
            </mat-select>
            <mat-hint
              >The ASC's own engineer stays as it is; only this service
              changes.</mat-hint
            >
          </mat-form-field>
        } @else {
          <mat-form-field appearance="outline">
            <mat-label>Reason</mat-label>
            <textarea
              matInput
              rows="2"
              maxlength="300"
              formControlName="reason"
            ></textarea>
            <mat-error>Say why, in 3 letters or more.</mat-error>
          </mat-form-field>
        }
      </form>
      @if (data.action === 'skip') {
        <p class="note">
          This visit won't be done and won't be planned again. You can put it
          back later.
        </p>
      } @else {
        <p class="note">
          Automatic updates will leave this service alone from now on.
        </p>
      }
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button mat-dialog-close type="button">Cancel</button>
      <button
        mat-flat-button
        type="submit"
        form="planned-form"
        [disabled]="saving()"
      >
        {{ data.action === 'skip' ? 'Skip' : 'Save' }}
      </button>
    </mat-dialog-actions>
  `,
  styles: `
    .for {
      margin: 0 0 1rem;
    }
    form {
      display: flex;
      flex-direction: column;
      gap: 0.75rem;
      width: 26rem;
      max-width: 100%;
    }
    .note {
      margin: 0.75rem 0 0;
      color: var(--mat-sys-on-surface-variant);
      font: var(--mat-sys-body-small);
    }
  `,
})
export class PlannedServiceDialog {
  private readonly api = inject(ScheduleApi);
  private readonly fb = inject(NonNullableFormBuilder);
  private readonly ref =
    inject<MatDialogRef<PlannedServiceDialog, PlannedServiceItem>>(
      MatDialogRef,
    );
  protected readonly data = inject<PlannedServiceDialogData>(MAT_DIALOG_DATA);
  protected readonly item = this.data.item;
  protected readonly title = TITLES[this.data.action];
  protected readonly name = plannedServiceName(this.item);
  protected readonly today = localToday();
  protected readonly saving = signal(false);
  protected readonly engineers = signal<ScheduleEngineer[]>([]);

  protected readonly form = this.fb.group({
    dueDate: this.fb.control(
      '',
      this.data.action === 'reschedule' ? Validators.required : [],
    ),
    engineerId: new FormControl<number | null>(this.item.engineerId),
    reason: this.fb.control(
      '',
      this.data.action === 'assign'
        ? []
        : [Validators.required, Validators.pattern(/\S.*\S.*\S|\S{3,}/s)],
    ),
  });

  constructor() {
    if (this.data.action === 'assign') {
      this.api
        .engineers()
        .pipe(catchError(() => EMPTY))
        .subscribe((engineers) => this.engineers.set(engineers));
    }
  }

  protected save(): void {
    this.form.markAllAsTouched();
    if (this.form.invalid || this.saving()) return;
    const { dueDate, engineerId, reason } = this.form.getRawValue();
    const requests: Record<
      PlannedServiceAction,
      () => Observable<PlannedServiceItem>
    > = {
      reschedule: () => this.api.reschedule(this.item, dueDate, reason.trim()),
      assign: () => this.api.assign(this.item, engineerId),
      skip: () => this.api.skip(this.item, reason.trim()),
    };
    this.saving.set(true);
    requests[this.data.action]()
      .pipe(
        finalize(() => this.saving.set(false)),
        catchError(() => EMPTY), // the error toast has been shown
      )
      .subscribe((changed) => this.ref.close(changed));
  }
}

/** What happened to a planned service, newest first. */
@Component({
  selector: 'trishul-planned-service-history-dialog',
  imports: [DatePipe, MatDialogModule, MatButtonModule, MatProgressBar],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>History</h2>
    <mat-dialog-content>
      <p>
        <b>{{ item.serialNumber }}</b> · {{ name }}
      </p>
      @if (loading()) {
        <mat-progress-bar mode="indeterminate" />
      }
      <ol>
        @for (h of rows(); track h.id) {
          <li>
            <b>{{ h.action }}</b>
            @if (h.fromDate && h.toDate) {
              from {{ h.fromDate | date: 'dd MMM yyyy' }} to
              {{ h.toDate | date: 'dd MMM yyyy' }}
            } @else if (h.toDate) {
              for {{ h.toDate | date: 'dd MMM yyyy' }}
            }
            @if (h.reason) {
              <div>{{ h.reason }}</div>
            }
            <div class="muted">
              {{ h.createdAt | date: 'dd MMM yyyy, h:mm a' }} ·
              {{ h.byName ?? 'Automatic' }}
            </div>
          </li>
        }
      </ol>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button mat-dialog-close type="button">Close</button>
    </mat-dialog-actions>
  `,
  styles: `
    ol {
      margin: 0;
      padding: 0;
      list-style: none;
      width: 28rem;
      max-width: 100%;
    }
    li {
      padding: 0.6rem 0;
      border-top: 1px solid var(--mat-sys-outline-variant);
    }
    .muted {
      color: var(--mat-sys-on-surface-variant);
      font: var(--mat-sys-body-small);
    }
  `,
})
export class PlannedServiceHistoryDialog {
  protected readonly item = inject<PlannedServiceItem>(MAT_DIALOG_DATA);
  protected readonly name = plannedServiceName(this.item);
  protected readonly rows = signal<PlannedServiceHistory[]>([]);
  protected readonly loading = signal(true);

  constructor() {
    inject(ScheduleApi)
      .history(this.item.id)
      .pipe(
        finalize(() => this.loading.set(false)),
        catchError(() => EMPTY),
      )
      .subscribe((rows) => this.rows.set(rows));
  }
}
