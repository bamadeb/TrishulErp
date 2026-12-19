import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormControl, ReactiveFormsModule, Validators } from '@angular/forms';
import { MatButton } from '@angular/material/button';
import {
  MAT_DIALOG_DATA,
  MatDialog,
  MatDialogActions,
  MatDialogContent,
  MatDialogRef,
  MatDialogTitle,
} from '@angular/material/dialog';
import { MatError, MatFormField, MatHint, MatLabel } from '@angular/material/form-field';
import { MatInput } from '@angular/material/input';
import { EMPTY, Observable, catchError, finalize, tap } from 'rxjs';
import { CallTripHistoryItem, TripApi, TripOut } from '@trishul/service-data-access';

interface ForceStopDialogData {
  trip: CallTripHistoryItem;
}

/**
 * Team Lead closes a trip the engineer left running, so the engineer can start the next one. The trip
 * ends at its last GPS point as "Auto closed"; no arrival is recorded. Closes with the updated trip.
 */
@Component({
  selector: 'trishul-force-stop-dialog',
  imports: [
    ReactiveFormsModule,
    MatDialogTitle,
    MatDialogContent,
    MatDialogActions,
    MatFormField,
    MatLabel,
    MatInput,
    MatHint,
    MatError,
    MatButton,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>Stop this trip</h2>
    <mat-dialog-content>
      <p class="sub">{{ trip.tripType }} · visit {{ trip.visitNo }} · trip #{{ trip.id }}</p>
      <p>
        The trip ends at its last GPS point and is marked <b>Auto closed</b>. The engineer is not
        recorded as having reached the site; the visit goes back to planned.
      </p>
      <mat-form-field appearance="outline">
        <mat-label>Reason</mat-label>
        <textarea matInput [formControl]="reason" rows="3" maxlength="500"></textarea>
        <mat-hint>Kept with the trip, e.g. "Engineer forgot to stop it".</mat-hint>
        @if (reason.invalid && reason.touched) {
          <mat-error>Give a reason (at least 3 characters).</mat-error>
        }
      </mat-form-field>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button type="button" (click)="dialogRef.close()">Cancel</button>
      <button mat-flat-button type="button" [disabled]="saving()" (click)="save()">
        {{ saving() ? 'Stopping…' : 'Stop trip' }}
      </button>
    </mat-dialog-actions>
  `,
  styles: `
    .sub {
      margin: 0 0 1rem;
      color: var(--mat-sys-on-surface-variant);
      font: var(--mat-sys-body-small);
    }
    mat-form-field {
      width: 100%;
    }
  `,
})
export class ForceStopDialog {
  protected readonly dialogRef = inject<MatDialogRef<ForceStopDialog, TripOut>>(MatDialogRef);
  private readonly data = inject<ForceStopDialogData>(MAT_DIALOG_DATA);
  private readonly api = inject(TripApi);

  protected readonly trip = this.data.trip;
  protected readonly saving = signal(false);
  protected readonly reason = new FormControl('', {
    nonNullable: true,
    validators: [Validators.required, Validators.minLength(3), Validators.maxLength(500)],
  });

  protected save(): void {
    if (this.reason.invalid || this.saving()) {
      this.reason.markAsTouched();
      return;
    }
    this.saving.set(true);
    this.api
      .forceStop(this.trip.id, this.reason.value.trim(), this.trip.rowVersion)
      .pipe(
        tap((updated) => this.dialogRef.close(updated)),
        catchError(() => EMPTY), // the global interceptor shows the error toast
        finalize(() => this.saving.set(false)),
      )
      .subscribe();
  }
}

/** Opens the force-stop dialog; emits the stopped trip on success, undefined if cancelled. */
export function openForceStopDialog(
  dialog: MatDialog,
  trip: CallTripHistoryItem,
): Observable<TripOut | undefined> {
  return dialog
    .open<ForceStopDialog, ForceStopDialogData, TripOut>(ForceStopDialog, {
      data: { trip },
      width: '30rem',
      autoFocus: 'dialog',
    })
    .afterClosed();
}
