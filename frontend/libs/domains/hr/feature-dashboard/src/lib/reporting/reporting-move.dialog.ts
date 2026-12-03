import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButton } from '@angular/material/button';
import {
  MAT_DIALOG_DATA,
  MatDialogActions,
  MatDialogClose,
  MatDialogContent,
  MatDialogRef,
  MatDialogTitle,
} from '@angular/material/dialog';

export interface ReportingMoveData {
  title: string;
  employeeName: string;
  employeeCode: string;
  previousManager: string;
  newManager: string;
  previousTeam: string;
  newTeam: string;
  showTeams: boolean;
  message: string;
  confirmText: string;
}

export interface ReportingMoveResult {
  effectiveFrom: string;
  reason: string;
}

@Component({
  selector: 'trishul-reporting-move-dialog',
  imports: [FormsModule, MatButton, MatDialogTitle, MatDialogContent, MatDialogActions, MatDialogClose],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>{{ data.title }}</h2>
    <mat-dialog-content>
      @if (data.message) {
        <p class="ask">{{ data.message }}</p>
      }
      <dl>
        <dt>Employee</dt>
        <dd>{{ data.employeeName }} · {{ data.employeeCode }}</dd>
        <dt>Previous reporting manager</dt>
        <dd>{{ data.previousManager }}</dd>
        <dt>New reporting manager</dt>
        <dd>{{ data.newManager }}</dd>
        @if (data.showTeams) {
          <dt>Previous team</dt>
          <dd>{{ data.previousTeam }}</dd>
          <dt>New team</dt>
          <dd>{{ data.newTeam }}</dd>
        }
      </dl>
      <label>
        Effective date
        <input type="date" name="effective" [ngModel]="effective()" (ngModelChange)="effective.set($event)" />
      </label>
      <label>
        Reason for change
        <textarea name="reason" rows="3" [ngModel]="reason()" (ngModelChange)="reason.set($event)"></textarea>
      </label>
      @if (error()) { <p class="error">{{ error() }}</p> }
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button type="button" [mat-dialog-close]="null">Cancel</button>
      <button mat-flat-button color="primary" type="button" (click)="confirm()">{{ data.confirmText }}</button>
    </mat-dialog-actions>
  `,
  styles: `
    .ask { margin: 0 0 0.8rem; color: #0f172a; font-weight: 600; }
    dl { display: grid; grid-template-columns: 11rem 1fr; gap: 0.35rem 0.75rem; margin: 0 0 0.8rem; }
    dt { color: #64748b; font-size: 12px; }
    dd { margin: 0; font-weight: 600; }
    label { display: flex; flex-direction: column; gap: 0.25rem; margin-bottom: 0.65rem; color: #64748b; font-size: 12px; }
    input, textarea { border: 1px solid #dbe3ee; border-radius: 8px; padding: 0.45rem 0.55rem; color: #0f172a; font: inherit; }
    .error { margin: 0; color: #b91c1c; font-size: 12px; }
  `,
})
export class ReportingMoveDialog {
  protected readonly data = inject<ReportingMoveData>(MAT_DIALOG_DATA);
  private readonly dialogRef = inject(MatDialogRef<ReportingMoveDialog, ReportingMoveResult | null>);
  protected readonly effective = signal(today());
  protected readonly reason = signal('');
  protected readonly error = signal('');

  protected confirm(): void {
    if (!this.effective()) {
      this.error.set('Choose the effective date.');
      return;
    }
    if (!this.reason().trim()) {
      this.error.set('Enter the reason for this change.');
      return;
    }
    this.dialogRef.close({ effectiveFrom: this.effective(), reason: this.reason().trim() });
  }
}

function today(): string {
  const date = new Date();
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  return `${date.getFullYear()}-${month}-${day}`;
}
