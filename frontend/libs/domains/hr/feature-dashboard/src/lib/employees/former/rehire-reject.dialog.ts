import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButton } from '@angular/material/button';
import { MAT_DIALOG_DATA, MatDialogActions, MatDialogContent, MatDialogRef, MatDialogTitle } from '@angular/material/dialog';
import { MatFormField, MatHint, MatLabel } from '@angular/material/form-field';
import { MatInput } from '@angular/material/input';

export interface RehireRejectDialogData {
  fullName: string;
  employeeCode: string;
  remarks: string;
}

@Component({
  selector: 'trishul-rehire-reject-dialog',
  imports: [FormsModule, MatButton, MatDialogTitle, MatDialogContent, MatDialogActions, MatFormField, MatHint, MatLabel, MatInput],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>Reject Rehire Request</h2>
    <mat-dialog-content>
      <p class="who"><strong>{{ data.fullName }}</strong> · {{ data.employeeCode }}</p>
      <mat-form-field appearance="outline" class="remarks">
        <mat-label>Rejection remarks</mat-label>
        <textarea
          matInput
          rows="4"
          maxlength="500"
          placeholder="Enter your approval or rejection comments..."
          [ngModel]="remarks()"
          (ngModelChange)="remarks.set($event)"
        ></textarea>
        <mat-hint align="end">{{ remarks().length }}/500</mat-hint>
      </mat-form-field>
      @if (error()) {
        <p class="error">{{ error() }}</p>
      }
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button type="button" (click)="cancel()">Cancel</button>
      <button mat-stroked-button type="button" class="confirm" (click)="confirm()">Confirm Rejection</button>
    </mat-dialog-actions>
  `,
  styles: `
    .who { margin: 0 0 0.8rem; color: #1b2a4a; }
    .remarks { width: 100%; }
    .error { margin: 0.4rem 0 0; color: #c62828; font-size: 0.85rem; }
    .confirm { color: #c62828; border-color: #c62828; }
  `,
})
export class RehireRejectDialog {
  protected readonly data = inject<RehireRejectDialogData>(MAT_DIALOG_DATA);
  private readonly dialogRef = inject(MatDialogRef<RehireRejectDialog, string | null>);
  protected readonly remarks = signal(this.data.remarks);
  protected readonly error = signal('');

  protected cancel(): void {
    this.dialogRef.close(null);
  }

  protected confirm(): void {
    const note = this.remarks().trim();
    if (!note) {
      this.error.set('Rejection remarks are mandatory. Please provide a reason.');
      return;
    }
    this.dialogRef.close(note);
  }
}
