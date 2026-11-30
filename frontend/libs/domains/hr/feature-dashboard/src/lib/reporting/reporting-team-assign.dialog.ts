import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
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
import { MatOption, MatSelect } from '@angular/material/select';
import { ReportingTeam } from '@trishul/hr-data-access';

export interface TeamAssignData {
  count: number;
  teams: readonly ReportingTeam[];
}

/** Picks an existing team. Saving still goes through the teams API after this closes. */
@Component({
  selector: 'trishul-reporting-team-assign-dialog',
  imports: [
    MatButton,
    MatDialogTitle,
    MatDialogContent,
    MatDialogActions,
    MatDialogClose,
    MatFormField,
    MatLabel,
    MatSelect,
    MatOption,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>Assign team</h2>
    <mat-dialog-content>
      <p>Assign {{ data.count }} employee{{ data.count === 1 ? '' : 's' }} to a team. Their reporting manager stays the same.</p>
      <mat-form-field appearance="outline" class="full">
        <mat-label>Team</mat-label>
        <mat-select [value]="teamId()" (valueChange)="teamId.set($event)">
          @for (team of data.teams; track team.id) {
            <mat-option [value]="team.id">{{ team.name }} · {{ team.teamType }}</mat-option>
          }
        </mat-select>
      </mat-form-field>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button type="button" [mat-dialog-close]="null">Cancel</button>
      <button mat-flat-button color="primary" type="button" [disabled]="teamId() == null" (click)="save()">Assign</button>
    </mat-dialog-actions>
  `,
  styles: `
    p { margin: 0 0 0.8rem; font-size: 13px; }
    .full { width: 100%; }
  `,
})
export class ReportingTeamAssignDialog {
  protected readonly data = inject<TeamAssignData>(MAT_DIALOG_DATA);
  private readonly ref = inject(MatDialogRef<ReportingTeamAssignDialog, number | null>);
  protected readonly teamId = signal<number | null>(null);

  protected save(): void {
    const id = this.teamId();
    if (id != null) this.ref.close(id);
  }
}
