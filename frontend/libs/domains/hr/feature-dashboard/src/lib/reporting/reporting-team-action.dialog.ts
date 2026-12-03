import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { MatButton } from '@angular/material/button';
import {
  MAT_DIALOG_DATA,
  MatDialogActions,
  MatDialogClose,
  MatDialogContent,
  MatDialogRef,
  MatDialogTitle,
} from '@angular/material/dialog';

export interface TeamChoice {
  id: number;
  name: string;
}

export interface TeamActionData {
  mode: 'add' | 'move' | 'remove';
  employeeName: string;
  sourceTeams: TeamChoice[];
  destinationTeams: TeamChoice[];
  sourceTeamId: number | null;
}

export interface TeamActionResult {
  sourceTeamId: number | null;
  destinationTeamId: number;
}

@Component({
  selector: 'trishul-reporting-team-action-dialog',
  imports: [MatButton, MatDialogTitle, MatDialogContent, MatDialogActions, MatDialogClose],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>{{ data.mode === 'add' ? 'Add to Another Team' : data.mode === 'remove' ? 'Remove from Team' : 'Move Employee Between Teams' }}</h2>
    <mat-dialog-content>
      <p class="ask">{{ sentence() }}</p>
      @if (data.mode !== 'add') {
        <label>
          From team
          <select [value]="sourceId() ?? ''" (change)="sourceId.set(numberValue($event))">
            <option value="">Choose a team</option>
            @for (team of data.sourceTeams; track team.id) {
              <option [value]="team.id">{{ team.name }}</option>
            }
          </select>
        </label>
      }
      @if (data.mode !== 'remove') {
      <label>
        {{ data.mode === 'add' ? 'Team' : 'To team' }}
        <select [value]="destinationId() ?? ''" (change)="destinationId.set(numberValue($event))">
          <option value="">Choose a team</option>
          @for (team of destinations(); track team.id) {
            <option [value]="team.id">{{ team.name }}</option>
          }
        </select>
      </label>
      }
      <p class="note">{{ note() }}</p>
      @if (error()) { <p class="error">{{ error() }}</p> }
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button type="button" [mat-dialog-close]="null">Cancel</button>
      <button mat-flat-button color="primary" type="button" (click)="confirm()">Confirm</button>
    </mat-dialog-actions>
  `,
  styles: `
    .ask { margin: 0 0 0.85rem; color: #0f172a; font-weight: 600; }
    .note { margin: 0; color: #64748b; font-size: 12px; }
    label { display: flex; flex-direction: column; gap: 0.25rem; margin-bottom: 0.7rem; color: #64748b; font-size: 12px; }
    select { border: 1px solid #dbe3ee; border-radius: 8px; padding: 0.45rem 0.55rem; color: #0f172a; font: inherit; }
    .error { margin: 0.4rem 0 0; color: #b91c1c; font-size: 12px; }
  `,
})
export class ReportingTeamActionDialog {
  protected readonly data = inject<TeamActionData>(MAT_DIALOG_DATA);
  private readonly dialogRef = inject(MatDialogRef<ReportingTeamActionDialog, TeamActionResult | null>);
  protected readonly sourceId = signal<number | null>(this.data.sourceTeamId);
  protected readonly destinationId = signal<number | null>(null);
  protected readonly error = signal('');
  protected readonly destinations = computed(() =>
    this.data.destinationTeams.filter((team) => team.id !== this.sourceId()),
  );
  protected readonly sentence = computed(() => {
    const name = this.data.employeeName;
    const destination = this.destinations().find((team) => team.id === this.destinationId())?.name;
    if (this.data.mode === 'add') {
      return destination ? `Add ${name} to ${destination}?` : `Add ${name} to another team?`;
    }
    const source = this.data.sourceTeams.find((team) => team.id === this.sourceId())?.name;
    if (this.data.mode === 'remove') return source ? `Remove ${name} from ${source}?` : `Remove ${name} from a team?`;
    if (source && destination) return `Move ${name} from ${source} to ${destination}?`;
    return `Move ${name} from one team to another?`;
  });

  protected note(): string {
    if (this.data.mode === 'add') return 'Existing team memberships stay in place. Reporting manager is not changed.';
    if (this.data.mode === 'remove') return 'Other team memberships and the reporting manager stay as they are.';
    return 'Only the selected source membership ends. Other teams and the reporting manager stay as they are.';
  }

  protected numberValue(event: Event): number | null {
    const value = Number((event.target as HTMLSelectElement).value);
    this.error.set('');
    return Number.isInteger(value) && value > 0 ? value : null;
  }

  protected confirm(): void {
    if (this.data.mode === 'remove') {
      const sourceTeamId = this.sourceId();
      if (sourceTeamId == null) {
        this.error.set('Choose the team.');
        return;
      }
      this.dialogRef.close({ sourceTeamId, destinationTeamId: sourceTeamId });
      return;
    }
    const destinationTeamId = this.destinationId();
    if (destinationTeamId == null) {
      this.error.set('Choose the destination team.');
      return;
    }
    if (this.data.mode === 'move') {
      const sourceTeamId = this.sourceId();
      if (sourceTeamId == null) {
        this.error.set('Choose the source team.');
        return;
      }
      this.dialogRef.close({ sourceTeamId, destinationTeamId });
      return;
    }
    this.dialogRef.close({ sourceTeamId: null, destinationTeamId });
  }
}
