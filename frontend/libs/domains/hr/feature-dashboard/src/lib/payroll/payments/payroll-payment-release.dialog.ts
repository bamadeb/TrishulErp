import { ChangeDetectionStrategy, Component, inject } from '@angular/core';
import { MatButton } from '@angular/material/button';
import { MAT_DIALOG_DATA, MatDialogActions, MatDialogContent, MatDialogRef, MatDialogTitle } from '@angular/material/dialog';

export interface PayrollPaymentReleaseData {
  employees: number;
  amount: string;
  excluded: number;
  method: string;
  month: string;
  period: string;
}

/** Confirms a payment release. The API still does not send a bank transfer. */
@Component({
  selector: 'trishul-payroll-payment-release-dialog',
  imports: [MatButton, MatDialogTitle, MatDialogContent, MatDialogActions],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>Confirm payment release</h2>
    <mat-dialog-content class="release">
      <dl>
        <div><dt>Employees</dt><dd>{{ data.employees }}</dd></div>
        <div><dt>Total amount</dt><dd>{{ data.amount }}</dd></div>
        <div><dt>Excluded</dt><dd>{{ data.excluded }}</dd></div>
        <div><dt>Payment method</dt><dd>{{ data.method }}</dd></div>
        <div><dt>Payroll month</dt><dd>{{ data.month }}</dd></div>
        <div><dt>Attendance cycle</dt><dd>{{ data.period }}</dd></div>
      </dl>
      <p>This marks prepared payments as processing. It does not send a bank transfer and does not mark the payroll Paid. Paid is recorded only after a verified bank confirmation.</p>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-stroked-button type="button" (click)="dialogRef.close(false)">Cancel</button>
      <button mat-flat-button color="primary" type="button" (click)="dialogRef.close(true)">Release Payment</button>
    </mat-dialog-actions>
  `,
  styles: `
    .release { display: grid; gap: 0.6rem; }
    .release dl { display: grid; grid-template-columns: 1fr 1fr; gap: 0.4rem; margin: 0; }
    .release dl div { padding: 0.4rem 0.6rem; border: 1px solid #e6ebf2; border-radius: 0.6rem; background: #f8fafc; }
    .release dt { color: #64748b; font-size: 0.72rem; }
    .release dd { margin: 0.05rem 0 0; font-weight: 700; color: #0f2744; }
    .release p { margin: 0; padding: 0.55rem 0.7rem; border-radius: 0.6rem; background: #eff6ff; color: #1e3a8a; }
  `,
})
export class PayrollPaymentReleaseDialog {
  protected readonly data = inject<PayrollPaymentReleaseData>(MAT_DIALOG_DATA);
  protected readonly dialogRef = inject(MatDialogRef<PayrollPaymentReleaseDialog, boolean>);
}

/** Shows the exclusion reason returned for one employee. */
@Component({
  selector: 'trishul-payroll-payment-reason-dialog',
  imports: [MatButton, MatDialogTitle, MatDialogContent, MatDialogActions],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>Exclusion reason</h2>
    <mat-dialog-content class="release">
      <p><strong>{{ data.employee }}</strong></p>
      <p>{{ data.reason }}</p>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-flat-button color="primary" type="button" (click)="dialogRef.close()">Close</button>
    </mat-dialog-actions>
  `,
})
export class PayrollPaymentReasonDialog {
  protected readonly data = inject<{ employee: string; reason: string }>(MAT_DIALOG_DATA);
  protected readonly dialogRef = inject(MatDialogRef<PayrollPaymentReasonDialog>);
}
