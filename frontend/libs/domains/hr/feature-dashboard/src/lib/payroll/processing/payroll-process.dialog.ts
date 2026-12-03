import { ChangeDetectionStrategy, Component, inject } from '@angular/core';
import { MatButton } from '@angular/material/button';
import { MAT_DIALOG_DATA, MatDialogModule } from '@angular/material/dialog';

export interface PayrollProcessConfirmData {
  monthLabel: string;
  employees: number;
  gross: string;
  tada: string;
}

/** Confirms a payroll calculation. Approval and bank payment stay on later screens. */
@Component({
  selector: 'trishul-payroll-process-dialog',
  imports: [MatButton, MatDialogModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>Process {{ data.monthLabel }} payroll?</h2>
    <mat-dialog-content>
      <p>{{ data.employees }} eligible employees will be calculated from their own approved salary structures.</p>
      <p>Approved monthly gross on file: {{ data.gross }}. Payroll TA/DA already settled: {{ data.tada }}.</p>
      <p>Paid days, loss of pay, deductions and net payable are calculated from the locked attendance snapshot. The run is saved as Processed. It is not approved and no bank transfer is sent.</p>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button type="button" mat-dialog-close>Cancel</button>
      <button mat-flat-button color="primary" type="button" [mat-dialog-close]="true">Process Payroll</button>
    </mat-dialog-actions>
  `,
})
export class PayrollProcessConfirm {
  protected readonly data = inject<PayrollProcessConfirmData>(MAT_DIALOG_DATA);
}
