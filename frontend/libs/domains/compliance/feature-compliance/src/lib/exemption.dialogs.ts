import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import {
  FormControl,
  FormGroup,
  ReactiveFormsModule,
  Validators,
} from '@angular/forms';
import { MatButtonModule } from '@angular/material/button';
import {
  MAT_DIALOG_DATA,
  MatDialog,
  MatDialogModule,
  MatDialogRef,
} from '@angular/material/dialog';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatInputModule } from '@angular/material/input';
import {
  ComplianceApi,
  ComplianceGap,
  ExemptionOut,
} from '@trishul/compliance-data-access';
import { EMPTY, Observable, catchError, finalize } from 'rxjs';

/** Ask for an exemption: this required document does not apply to this target. Closes with the request. */
@Component({
  selector: 'trishul-exemption-request-dialog',
  imports: [ReactiveFormsModule, MatDialogModule, MatFormFieldModule, MatInputModule, MatButtonModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>Not applicable?</h2>
    <mat-dialog-content>
      <p class="sub">
        {{ gap.documentTypeName }} for <strong>{{ gap.targetLabel }}</strong>. Once approved, it no longer shows as
        missing.
      </p>
      <form [formGroup]="form" id="exemption-form" (ngSubmit)="save()">
        <mat-form-field appearance="outline" class="full">
          <mat-label>Why it does not apply</mat-label>
          <textarea matInput rows="3" formControlName="reason" maxlength="300"></textarea>
          @if (form.controls.reason.invalid && form.controls.reason.touched) {
            <mat-error>Give the reason (at least 5 characters).</mat-error>
          }
        </mat-form-field>
        <mat-form-field appearance="outline" class="full">
          <mat-label>Until (optional)</mat-label>
          <input matInput type="date" formControlName="validUntil" />
          <mat-hint>Blank: until withdrawn</mat-hint>
        </mat-form-field>
      </form>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button type="button" mat-dialog-close>Cancel</button>
      <button mat-flat-button type="submit" form="exemption-form" [disabled]="saving()">Ask for exemption</button>
    </mat-dialog-actions>
  `,
  styles: `
    .sub {
      margin: 0 0 12px;
      color: var(--mat-sys-on-surface-variant);
    }
    .full {
      width: 100%;
    }
  `,
})
export class ExemptionRequestDialog {
  protected readonly gap = inject<ComplianceGap>(MAT_DIALOG_DATA);
  private readonly ref = inject(MatDialogRef<ExemptionRequestDialog, ExemptionOut>);
  private readonly api = inject(ComplianceApi);
  protected readonly saving = signal(false);

  protected readonly form = new FormGroup({
    reason: new FormControl('', {
      nonNullable: true,
      validators: [Validators.required, Validators.minLength(5), Validators.maxLength(300)],
    }),
    validUntil: new FormControl<string | null>(null),
  });

  protected save(): void {
    this.form.markAllAsTouched();
    if (this.form.invalid || this.saving()) return;
    const v = this.form.getRawValue();
    this.saving.set(true);
    this.api
      .requestExemption({
        documentRequirementId: this.gap.documentRequirementId,
        targetKey: this.gap.targetKey,
        reason: v.reason.trim(),
        validUntil: v.validUntil || null,
      })
      .pipe(
        finalize(() => this.saving.set(false)),
        catchError(() => EMPTY),
      )
      .subscribe((saved) => this.ref.close(saved));
  }
}

export interface ExemptionDecisionData {
  exemption: ExemptionOut;
  approve: boolean;
}

/** Approve or reject an exemption request, with a note (required to reject). Closes with the decided exemption. */
@Component({
  selector: 'trishul-exemption-decision-dialog',
  imports: [ReactiveFormsModule, MatDialogModule, MatFormFieldModule, MatInputModule, MatButtonModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>{{ data.approve ? 'Approve exemption' : 'Reject exemption' }}</h2>
    <mat-dialog-content>
      <p class="sub">
        {{ data.exemption.documentTypeName }} for <strong>{{ data.exemption.targetLabel }}</strong
        >: “{{ data.exemption.reason }}” ({{ data.exemption.requestedByName ?? 'unknown' }})
      </p>
      <mat-form-field appearance="outline" class="full">
        <mat-label>{{ data.approve ? 'Note (optional)' : 'Why it is rejected' }}</mat-label>
        <textarea matInput rows="3" [formControl]="note" maxlength="300"></textarea>
        @if (note.invalid && note.touched) {
          <mat-error>Say why, so the requester knows what to do.</mat-error>
        }
      </mat-form-field>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button type="button" mat-dialog-close>Cancel</button>
      <button mat-flat-button type="button" [disabled]="saving()" (click)="save()">
        {{ data.approve ? 'Approve' : 'Reject' }}
      </button>
    </mat-dialog-actions>
  `,
  styles: `
    .sub {
      margin: 0 0 12px;
      color: var(--mat-sys-on-surface-variant);
    }
    .full {
      width: 100%;
    }
  `,
})
export class ExemptionDecisionDialog {
  protected readonly data = inject<ExemptionDecisionData>(MAT_DIALOG_DATA);
  private readonly ref = inject(MatDialogRef<ExemptionDecisionDialog, ExemptionOut>);
  private readonly api = inject(ComplianceApi);
  protected readonly saving = signal(false);
  protected readonly note = new FormControl('', {
    nonNullable: true,
    validators: this.data.approve ? [] : [Validators.required],
  });

  protected save(): void {
    this.note.markAsTouched();
    if (this.note.invalid || this.saving()) return;
    const text = this.note.value.trim();
    this.saving.set(true);
    const request = this.data.approve
      ? this.api.approve(this.data.exemption.id, text || null)
      : this.api.reject(this.data.exemption.id, text);
    request
      .pipe(
        finalize(() => this.saving.set(false)),
        catchError(() => EMPTY),
      )
      .subscribe((saved) => this.ref.close(saved));
  }
}

export function openExemptionRequest(dialog: MatDialog, gap: ComplianceGap): Observable<ExemptionOut | undefined> {
  return dialog
    .open<ExemptionRequestDialog, ComplianceGap, ExemptionOut>(ExemptionRequestDialog, {
      data: gap,
      width: '30rem',
      maxWidth: '95vw',
      autoFocus: 'first-tabbable',
    })
    .afterClosed();
}

export function openExemptionDecision(
  dialog: MatDialog,
  data: ExemptionDecisionData,
): Observable<ExemptionOut | undefined> {
  return dialog
    .open<ExemptionDecisionDialog, ExemptionDecisionData, ExemptionOut>(ExemptionDecisionDialog, {
      data,
      width: '30rem',
      maxWidth: '95vw',
      autoFocus: 'first-tabbable',
    })
    .afterClosed();
}
