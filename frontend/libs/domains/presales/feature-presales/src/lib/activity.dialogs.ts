import { DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  signal,
} from '@angular/core';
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
  MatDialogRef,
  MatDialogTitle,
} from '@angular/material/dialog';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatInput } from '@angular/material/input';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatSnackBar } from '@angular/material/snack-bar';
import {
  ActivityCreate,
  ActivityListItem,
  ActivityUpdate,
  ApiClient,
  CheckResult,
  checkIn,
  checkOut,
  completeSalesActivity,
  createSalesActivity,
  listTaskTypes,
  TaskHistoryItem,
  TaskTypeOut,
  getTaskHistory,
  updateSalesActivity,
  withRowVersion,
} from '@trishul/core-api';
import {
  NO_PRESALES_OPTIONS,
  PresalesLookups,
} from '@trishul/presales-data-access';
import {
  ACTIVITY_TYPES,
  currentFix,
  isoToLocal,
  localToIso,
} from './presales.shared';

export interface PlanData {
  leadId?: number | null;
  customerId?: number | null;
  opportunityId?: number | null;
  subject: string;
}

/** Plan (or log) a call, visit, demo or meeting for a lead or customer. */
@Component({
  selector: 'trishul-plan-activity-dialog',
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
    <h2 mat-dialog-title>Plan an activity · {{ data.subject }}</h2>
    <mat-dialog-content>
      <form
        [formGroup]="form"
        style="display: grid; gap: 0.5rem; min-width: 22rem"
      >
        <mat-form-field appearance="outline">
          <mat-label>Type</mat-label>
          <mat-select formControlName="activityType">
            @for (t of types; track t) {
              <mat-option [value]="t">{{ t }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        @if (isTask()) {
          <mat-form-field appearance="outline">
            <mat-label>Task</mat-label>
            <mat-select formControlName="taskTypeId">
              <mat-option [value]="null">—</mat-option>
              @for (t of taskTypes(); track t.id) {
                <mat-option [value]="t.id"
                  >{{ t.categoryName }} · {{ t.name }}</mat-option
                >
              }
            </mat-select>
          </mat-form-field>
          <mat-form-field appearance="outline">
            <mat-label>Title (if not one of the tasks)</mat-label>
            <input matInput formControlName="title" maxlength="150" />
          </mat-form-field>
        }
        <mat-form-field appearance="outline">
          <mat-label>Priority</mat-label>
          <mat-select formControlName="priority">
            <mat-option value="Low">Low</mat-option>
            <mat-option value="Normal">Normal</mat-option>
            <mat-option value="High">High</mat-option>
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>When</mat-label>
          <input matInput type="datetime-local" formControlName="plannedAt" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Notes</mat-label>
          <textarea
            matInput
            formControlName="notes"
            maxlength="1000"
            rows="3"
          ></textarea>
        </mat-form-field>
      </form>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button mat-dialog-close>Cancel</button>
      <button
        mat-flat-button
        [disabled]="form.invalid || saving()"
        (click)="save()"
      >
        Plan
      </button>
    </mat-dialog-actions>
  `,
})
export class PlanActivityDialog {
  protected readonly data = inject<PlanData>(MAT_DIALOG_DATA);
  private readonly ref =
    inject<MatDialogRef<PlanActivityDialog, ActivityListItem>>(MatDialogRef);
  private readonly api = inject(ApiClient);
  protected readonly types = [...ACTIVITY_TYPES, 'Task'] as const;
  protected readonly saving = signal(false);
  protected readonly taskTypes = signal<TaskTypeOut[]>([]);
  protected readonly form = new FormGroup({
    activityType: new FormControl<ActivityCreate['activityType']>('Call', {
      nonNullable: true,
      validators: Validators.required,
    }),
    taskTypeId: new FormControl<number | null>(null),
    title: new FormControl<string | null>(null),
    priority: new FormControl<NonNullable<ActivityCreate['priority']>>(
      'Normal',
      { nonNullable: true },
    ),
    plannedAt: new FormControl(isoToLocal(new Date().toISOString()), {
      nonNullable: true,
    }),
    notes: new FormControl<string | null>(null),
  });

  private readonly kind = toSignal(
    this.form.controls.activityType.valueChanges,
    {
      initialValue: this.form.controls.activityType.value,
    },
  );
  protected readonly isTask = computed(() => this.kind() === 'Task');

  constructor() {
    this.api
      .call(listTaskTypes, { includeInactive: false })
      .subscribe((t) => this.taskTypes.set(t));
  }

  protected save(): void {
    const v = this.form.getRawValue();
    const task = v.activityType === 'Task';
    if (task && !v.taskTypeId && !v.title?.trim()) {
      this.form.controls.title.setErrors({ required: true });
      return;
    }
    this.saving.set(true);
    this.api
      .call(createSalesActivity, {
        body: {
          activityType: v.activityType,
          leadId: this.data.leadId ?? null,
          customerId: this.data.customerId ?? null,
          opportunityId: this.data.opportunityId ?? null,
          plannedAt: localToIso(v.plannedAt),
          notes: v.notes || null,
          priority: v.priority,
          taskTypeId: task ? v.taskTypeId : null,
          title: task ? v.title?.trim() || null : null,
        },
      })
      .subscribe({
        next: (a) => this.ref.close(a),
        error: () => this.saving.set(false),
      });
  }
}

/** Complete an activity: outcome, notes and when to follow up. */
@Component({
  selector: 'trishul-complete-activity-dialog',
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
    <h2 mat-dialog-title>Complete {{ data.activityType.toLowerCase() }}</h2>
    <mat-dialog-content>
      <form
        [formGroup]="form"
        style="display: grid; gap: 0.5rem; min-width: 22rem"
      >
        <mat-form-field appearance="outline">
          <mat-label>Outcome</mat-label>
          <mat-select formControlName="outcomeLookupId">
            <mat-option [value]="null">—</mat-option>
            @for (o of options().outcomes; track o.id) {
              <mat-option [value]="o.id">{{ o.label }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Notes</mat-label>
          <textarea
            matInput
            formControlName="notes"
            maxlength="1000"
            rows="3"
          ></textarea>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Follow up on</mat-label>
          <input
            matInput
            type="datetime-local"
            formControlName="nextFollowUpAt"
          />
        </mat-form-field>
      </form>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button mat-dialog-close>Cancel</button>
      <button mat-flat-button [disabled]="saving()" (click)="save()">
        Complete
      </button>
    </mat-dialog-actions>
  `,
})
export class CompleteActivityDialog {
  protected readonly data = inject<ActivityListItem>(MAT_DIALOG_DATA);
  private readonly ref =
    inject<MatDialogRef<CompleteActivityDialog, ActivityListItem>>(
      MatDialogRef,
    );
  private readonly api = inject(ApiClient);
  protected readonly options = toSignal(inject(PresalesLookups).options(), {
    initialValue: NO_PRESALES_OPTIONS,
  });
  protected readonly saving = signal(false);
  protected readonly form = new FormGroup({
    outcomeLookupId: new FormControl<number | null>(null),
    notes: new FormControl<string | null>(this.data.notes),
    nextFollowUpAt: new FormControl(''),
  });

  protected save(): void {
    const v = this.form.getRawValue();
    this.saving.set(true);
    this.api
      .call(
        completeSalesActivity,
        {
          activityId: this.data.id,
          body: {
            outcomeLookupId: v.outcomeLookupId,
            notes: v.notes || null,
            nextFollowUpAt: localToIso(v.nextFollowUpAt),
          },
        },
        withRowVersion(this.data.rowVersion),
      )
      .subscribe({
        next: (a) => this.ref.close(a),
        error: () => this.saving.set(false),
      });
  }
}

/** Takes the phone's position and checks in or out; says plainly when it was flagged. */
export function checkInOut(
  api: ApiClient,
  snack: MatSnackBar,
  activity: ActivityListItem,
  direction: 'in' | 'out',
  done: (result: CheckResult) => void,
): void {
  currentFix().subscribe({
    next: (fix) => {
      const call = direction === 'in' ? checkIn : checkOut;
      api
        .call(call, {
          activityId: activity.id,
          body: {
            latitude: fix.latitude,
            longitude: fix.longitude,
            accuracyM: fix.accuracyM,
          },
        })
        .subscribe((result) => {
          const notes: string[] = [];
          if (result.flags.includes('outsideGeofence')) {
            notes.push(
              `${result.check.distanceFromTargetM} m from the customer`,
            );
          }
          if (result.flags.includes('mockLocation'))
            notes.push('mock location');
          if (result.flags.includes('noTarget'))
            notes.push('no customer location to verify against');
          snack.open(
            `Checked ${direction}${notes.length ? ' — flagged: ' + notes.join(', ') : ''}`,
            'OK',
            { duration: 6000 },
          );
          done(result);
        });
    },
    error: (e: Error) => snack.open(e.message, 'OK', { duration: 6000 }),
  });
}

/** Change a planned or started activity: what it is, when, how urgent. A completed one can't be changed. */
@Component({
  selector: 'trishul-edit-activity-dialog',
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
    <h2 mat-dialog-title>Change {{ describe() }}</h2>
    <mat-dialog-content>
      <form
        [formGroup]="form"
        style="display: grid; gap: 0.5rem; min-width: 22rem"
      >
        <mat-form-field appearance="outline">
          <mat-label>Type</mat-label>
          <mat-select formControlName="activityType">
            @for (t of types; track t) {
              <mat-option [value]="t">{{ t }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        @if (isTask()) {
          <mat-form-field appearance="outline">
            <mat-label>Task</mat-label>
            <mat-select formControlName="taskTypeId">
              <mat-option [value]="null">—</mat-option>
              @for (t of taskTypes(); track t.id) {
                <mat-option [value]="t.id"
                  >{{ t.categoryName }} · {{ t.name }}</mat-option
                >
              }
            </mat-select>
          </mat-form-field>
          <mat-form-field appearance="outline">
            <mat-label>Title (if not one of the tasks)</mat-label>
            <input matInput formControlName="title" maxlength="150" />
          </mat-form-field>
        }
        <mat-form-field appearance="outline">
          <mat-label>Priority</mat-label>
          <mat-select formControlName="priority">
            <mat-option value="Low">Low</mat-option>
            <mat-option value="Normal">Normal</mat-option>
            <mat-option value="High">High</mat-option>
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>When</mat-label>
          <input matInput type="datetime-local" formControlName="plannedAt" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Notes</mat-label>
          <textarea
            matInput
            formControlName="notes"
            maxlength="1000"
            rows="3"
          ></textarea>
        </mat-form-field>
      </form>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button mat-dialog-close>Cancel</button>
      <button
        mat-flat-button
        [disabled]="form.invalid || saving()"
        (click)="save()"
      >
        Save
      </button>
    </mat-dialog-actions>
  `,
})
export class EditActivityDialog {
  protected readonly data = inject<ActivityListItem>(MAT_DIALOG_DATA);
  private readonly ref =
    inject<MatDialogRef<EditActivityDialog, ActivityListItem>>(MatDialogRef);
  private readonly api = inject(ApiClient);
  protected readonly types = [...ACTIVITY_TYPES, 'Task'] as const;
  protected readonly saving = signal(false);
  protected readonly taskTypes = signal<TaskTypeOut[]>([]);
  protected readonly form = new FormGroup({
    activityType: new FormControl<ActivityUpdate['activityType']>(
      this.data.activityType,
      { nonNullable: true, validators: Validators.required },
    ),
    taskTypeId: new FormControl<number | null>(this.data.taskTypeId),
    title: new FormControl<string | null>(this.data.title),
    priority: new FormControl<NonNullable<ActivityUpdate['priority']>>(
      this.data.priority,
      { nonNullable: true },
    ),
    plannedAt: new FormControl(
      this.data.plannedAt ? isoToLocal(this.data.plannedAt) : '',
      { nonNullable: true },
    ),
    notes: new FormControl<string | null>(this.data.notes),
  });
  private readonly kind = toSignal(
    this.form.controls.activityType.valueChanges,
    { initialValue: this.form.controls.activityType.value },
  );
  protected readonly isTask = computed(() => this.kind() === 'Task');

  constructor() {
    this.api
      .call(listTaskTypes, { includeInactive: false })
      .subscribe((t) => this.taskTypes.set(t));
  }

  protected describe(): string {
    return (
      this.data.taskTypeName ??
      this.data.title ??
      this.data.activityType
    ).toLowerCase();
  }

  protected save(): void {
    const v = this.form.getRawValue();
    const task = v.activityType === 'Task';
    if (task && !v.taskTypeId && !v.title?.trim()) {
      this.form.controls.title.setErrors({ required: true });
      return;
    }
    this.saving.set(true);
    this.api
      .call(
        updateSalesActivity,
        {
          activityId: this.data.id,
          body: {
            activityType: v.activityType,
            plannedAt: v.plannedAt ? localToIso(v.plannedAt) : null,
            nextFollowUpAt: this.data.nextFollowUpAt,
            notes: v.notes || null,
            priority: v.priority,
            taskTypeId: task ? v.taskTypeId : null,
            title: task ? v.title?.trim() || null : null,
          },
        },
        withRowVersion(this.data.rowVersion),
      )
      .subscribe({
        next: (a) => this.ref.close(a),
        error: () => this.saving.set(false),
      });
  }
}

/** What happened to an activity or task, step by step. */
@Component({
  selector: 'trishul-activity-history-dialog',
  imports: [
    DatePipe,
    MatButton,
    MatDialogTitle,
    MatDialogContent,
    MatDialogActions,
    MatDialogClose,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>
      History: {{ data.taskTypeName ?? data.title ?? data.activityType }}
    </h2>
    <mat-dialog-content>
      <table class="plain" style="min-width: 24rem">
        <tbody>
          @for (h of history(); track h.changedAt + h.toStatus) {
            <tr>
              <td class="nowrap">{{ h.changedAt | date: 'dd MMM, HH:mm' }}</td>
              <td>
                {{ h.toStatus }}
                @if (h.remarks) {
                  <div class="muted">{{ h.remarks }}</div>
                }
              </td>
              <td class="muted">{{ h.changedBy ?? '' }}</td>
            </tr>
          } @empty {
            <tr>
              <td class="empty">Nothing recorded yet.</td>
            </tr>
          }
        </tbody>
      </table>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button mat-dialog-close>Close</button>
    </mat-dialog-actions>
  `,
})
export class ActivityHistoryDialog {
  protected readonly data = inject<ActivityListItem>(MAT_DIALOG_DATA);
  protected readonly history = toSignal(
    inject(ApiClient).call(getTaskHistory, { activityId: this.data.id }),
    { initialValue: [] as TaskHistoryItem[] },
  );
}
