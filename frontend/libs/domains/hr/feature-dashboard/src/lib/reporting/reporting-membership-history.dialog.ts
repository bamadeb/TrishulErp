import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { MatButton } from '@angular/material/button';
import {
  MAT_DIALOG_DATA,
  MatDialogActions,
  MatDialogClose,
  MatDialogContent,
  MatDialogTitle,
} from '@angular/material/dialog';
import { ReportingApi } from '@trishul/hr-data-access';

export interface MembershipHistoryData {
  employeeId: number;
  name: string;
}

interface MembershipRow {
  teamName: string;
  role: string;
  fromDate: string;
  toDate: string | null;
  status: 'Active' | 'Closed';
}

@Component({
  selector: 'trishul-membership-history-dialog',
  imports: [MatButton, MatDialogTitle, MatDialogContent, MatDialogActions, MatDialogClose],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>Team membership history</h2>
    <mat-dialog-content>
      <p class="who">{{ data.name }}</p>
      @if (error()) {
        <p class="error">{{ error() }}</p>
      } @else if (rows() === null) {
        <p>Loading membership history…</p>
      } @else if (!rows()!.length) {
        <p>No team membership history.</p>
      } @else {
        <table>
          <thead>
            <tr><th>Team</th><th>Role</th><th>From</th><th>To</th><th>Status</th></tr>
          </thead>
          <tbody>
            @for (row of rows(); track row.teamName + row.fromDate + row.status) {
              <tr>
                <td>{{ row.teamName }}</td>
                <td>{{ row.role }}</td>
                <td>{{ day(row.fromDate) }}</td>
                <td>{{ row.toDate ? day(row.toDate) : '—' }}</td>
                <td>{{ row.status }}</td>
              </tr>
            }
          </tbody>
        </table>
      }
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button type="button" mat-dialog-close>Close</button>
    </mat-dialog-actions>
  `,
  styles: `
    .who { margin: 0 0 0.75rem; font-weight: 600; }
    .error { color: #b91c1c; }
    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    th, td { padding: 0.4rem 0.5rem; border-bottom: 1px solid #e2e8f0; text-align: left; }
    th { color: #64748b; font-size: 11px; }
  `,
})
export class MembershipHistoryDialog {
  private readonly api = inject(ReportingApi);
  protected readonly data = inject<MembershipHistoryData>(MAT_DIALOG_DATA);
  protected readonly rows = signal<MembershipRow[] | null>(null);
  protected readonly error = signal('');

  constructor() {
    this.api.membershipHistory(this.data.employeeId).subscribe({
      next: (rows) => this.rows.set(rows),
      error: () => {
        this.rows.set([]);
        this.error.set('The team membership history could not be loaded.');
      },
    });
  }

  protected day(value: string): string {
    const [year, month, day] = value.slice(0, 10).split('-');
    return year && month && day ? `${day}-${month}-${year}` : value;
  }
}
