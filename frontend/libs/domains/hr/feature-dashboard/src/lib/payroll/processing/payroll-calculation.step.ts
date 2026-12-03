import { ChangeDetectionStrategy, Component, inject } from '@angular/core';
import { MatButton } from '@angular/material/button';
import { MAT_DIALOG_DATA, MatDialogModule } from '@angular/material/dialog';

export interface PayrollCalculationStepData {
  monthLabel: string;
  eligible: number;
}

/** The step after validation. It does not calculate pay, create payslips, or send money. */
@Component({
  selector: 'trishul-payroll-calculation-step',
  imports: [MatButton, MatDialogModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>Payroll calculation</h2>
    <mat-dialog-content>
      <p>{{ data.monthLabel }} passed the mandatory pre-processing checks for {{ data.eligible }} eligible employees.</p>
      <p>Salary calculation has not been run. This step does not transfer money, generate payslips, or approve payroll.</p>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-flat-button color="primary" type="button" mat-dialog-close>Close</button>
    </mat-dialog-actions>
  `,
})
export class PayrollCalculationStep {
  protected readonly data = inject<PayrollCalculationStepData>(MAT_DIALOG_DATA);
}
