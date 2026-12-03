import { ChangeDetectionStrategy, Component, inject, signal, ViewEncapsulation } from '@angular/core';
import { MatButton } from '@angular/material/button';
import { MAT_DIALOG_DATA, MatDialogActions, MatDialogContent, MatDialogRef, MatDialogTitle } from '@angular/material/dialog';
import { MatFormField, MatHint, MatLabel } from '@angular/material/form-field';
import { MatInput } from '@angular/material/input';
import { MatProgressBar } from '@angular/material/progress-bar';
import { PayrollApprovalDecision, PayrollApprovalDecisionBody, PayrollRunsApi } from '@trishul/hr-data-access';

export interface PayrollApprovalConfirmData {
  action: PayrollApprovalDecisionBody['action'];
  month: string;
  monthLabel: string;
  periodLabel: string;
  eligible: number;
  netPayable: string;
  onHold: number;
  employeeIds: number[];
  allReady: boolean;
}

/** Confirmation for one existing payroll approval decision. Counts come from the open run. */
@Component({
  selector: 'trishul-payroll-approval-confirm-dialog',
  imports: [MatButton, MatDialogTitle, MatDialogContent, MatDialogActions, MatFormField, MatHint, MatLabel, MatInput, MatProgressBar],
  changeDetection: ChangeDetectionStrategy.OnPush,
  encapsulation: ViewEncapsulation.None,
  template: `
    @if (submitting()) {
      <mat-progress-bar mode="indeterminate" />
    }
    <h2 mat-dialog-title>{{ title() }}</h2>
    <mat-dialog-content class="payroll-approval-confirm">
      <dl>
        <div>
          <dt>Eligible employees</dt>
          <dd>{{ data.eligible }}</dd>
        </div>
        <div>
          <dt>Total net payable</dt>
          <dd>{{ data.netPayable }}</dd>
        </div>
        <div>
          <dt>Payroll month</dt>
          <dd>{{ data.monthLabel }}</dd>
        </div>
        <div>
          <dt>Attendance cycle</dt>
          <dd>{{ data.periodLabel }}</dd>
        </div>
        <div>
          <dt>Employees on hold</dt>
          <dd>{{ data.onHold }}</dd>
        </div>
      </dl>
      @if (data.action === 'approve') {
        <p class="note">This action approves eligible employee payroll records only. On-hold records remain unchanged. No bank payment will be initiated.</p>
      }
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>{{ remarksRequired() ? 'Remarks' : 'Remarks (optional)' }}</mat-label>
        <textarea
          matInput
          rows="2"
          maxlength="500"
          [value]="reason()"
          [disabled]="submitting()"
          (input)="reason.set($any($event.target).value)"
        ></textarea>
        <mat-hint>{{ remarksRequired() ? 'Required. At least 10 characters.' : 'Optional for this approval.' }}</mat-hint>
      </mat-form-field>
      @if (error()) {
        <p class="error">{{ error() }}</p>
      }
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-stroked-button type="button" [disabled]="submitting()" (click)="cancel()">Cancel</button>
      <button mat-flat-button type="button" class="confirm-approval" [disabled]="submitting()" (click)="confirm()">
        {{ confirmLabel() }}
      </button>
    </mat-dialog-actions>
  `,
  styles: `
    .payroll-approval-confirm-panel .mat-mdc-dialog-surface {
      border-radius: 1rem;
      overflow: hidden;
    }
    .payroll-approval-confirm-panel .mat-mdc-dialog-title {
      padding: 0.85rem 1.1rem 0.25rem;
    }
    .payroll-approval-confirm-panel .mat-mdc-dialog-content {
      padding: 0.15rem 1.1rem 0.35rem;
    }
    .payroll-approval-confirm-panel .mat-mdc-dialog-actions {
      padding: 0.15rem 1.1rem 0.75rem;
      min-height: 0;
    }
    .payroll-approval-confirm {
      display: grid;
      gap: 0.45rem;
    }
    .payroll-approval-confirm dl {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 0.4rem;
      margin: 0;
    }
    .payroll-approval-confirm dl div {
      padding: 0.4rem 0.65rem;
      border: 1px solid #e6ebf2;
      border-radius: 0.65rem;
      background: #f8fafc;
    }
    .payroll-approval-confirm dl div:last-child:nth-child(odd) {
      grid-column: 1 / -1;
    }
    .payroll-approval-confirm dt {
      color: #64748b;
      font-size: 0.72rem;
    }
    .payroll-approval-confirm dd {
      margin: 0.05rem 0 0;
      color: #0f2744;
      font-weight: 700;
    }
    .payroll-approval-confirm .note {
      margin: 0;
      padding: 0.5rem 0.7rem;
      border-radius: 0.65rem;
      background: #eff6ff;
      color: #1e3a8a;
      line-height: 1.35;
    }
    .payroll-approval-confirm .mat-mdc-form-field {
      margin: 0;
    }
    .payroll-approval-confirm .error {
      margin: 0;
      color: #b91c1c;
    }
    .confirm-approval {
      --mat-button-filled-container-color: #16a34a;
      --mat-button-filled-label-text-color: #fff;
    }
    @media (max-width: 520px) {
      .payroll-approval-confirm dl { grid-template-columns: 1fr; }
    }
  `,
})
export class PayrollApprovalConfirmDialog {
  protected readonly data = inject<PayrollApprovalConfirmData>(MAT_DIALOG_DATA);
  private readonly dialogRef = inject(MatDialogRef<PayrollApprovalConfirmDialog, PayrollApprovalDecision>);
  private readonly api = inject(PayrollRunsApi);
  protected readonly reason = signal('');
  protected readonly submitting = signal(false);
  protected readonly error = signal('');

  protected title(): string {
    if (this.data.action === 'approve') return 'Confirm Payroll Approval';
    if (this.data.action === 'return') return 'Return for Correction';
    if (this.data.action === 'hold') return 'Place On Hold';
    if (this.data.action === 'reject') return 'Reject Payroll';
    return 'Release Hold';
  }

  protected confirmLabel(): string {
    if (this.data.action === 'approve') return 'Confirm Approval';
    if (this.data.action === 'return') return 'Confirm Return';
    if (this.data.action === 'hold') return 'Confirm Hold';
    if (this.data.action === 'reject') return 'Confirm Rejection';
    return 'Confirm Release';
  }

  protected remarksRequired(): boolean {
    return this.data.action === 'return' || this.data.action === 'reject' || this.data.action === 'hold';
  }

  protected cancel(): void {
    if (this.submitting()) return;
    this.dialogRef.close();
  }

  protected confirm(): void {
    if (this.submitting()) return;
    const reason = this.reason().trim();
    if (this.remarksRequired() && reason.length < 10) {
      this.error.set('Enter remarks of at least 10 characters.');
      return;
    }
    this.error.set('');
    this.submitting.set(true);
    this.dialogRef.disableClose = true;
    const body: PayrollApprovalDecisionBody = {
      action: this.data.action,
      employeeIds: this.data.employeeIds,
      reason,
      allReady: this.data.allReady,
    };
    this.api.decideApproval(`${this.data.month}-01`, body).subscribe({
      next: (result) => {
        this.submitting.set(false);
        this.dialogRef.disableClose = false;
        this.dialogRef.close(result);
      },
      error: (error: { error?: { detail?: string } }) => {
        this.submitting.set(false);
        this.dialogRef.disableClose = false;
        this.error.set(error.error?.detail || 'The approval could not be saved.');
      },
    });
  }
}
