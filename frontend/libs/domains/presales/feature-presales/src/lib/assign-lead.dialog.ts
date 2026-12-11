import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  signal,
} from '@angular/core';
import { MatButton } from '@angular/material/button';
import {
  MAT_DIALOG_DATA,
  MatDialogActions,
  MatDialogClose,
  MatDialogContent,
  MatDialogTitle,
} from '@angular/material/dialog';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatInput } from '@angular/material/input';
import { MatProgressBar } from '@angular/material/progress-bar';
import {
  ApiClient,
  LeadWorkloadItem,
  listLeadAssignmentWorkload,
} from '@trishul/core-api';

export interface AssignLeadData {
  /** Shown in the title, e.g. "Lead BBSR/LD/00012". */
  label: string;
  /** The salesperson who has the lead now, marked in the list. */
  current?: number | null;
}

/**
 * Choose the salesperson a lead goes to, seeing how busy each one is: open leads, leads nobody has contacted, new
 * this week, overdue follow-ups, open deals and today's planned work. The lightest load is listed first and marked.
 */
@Component({
  selector: 'trishul-assign-lead-dialog',
  imports: [
    MatButton,
    MatDialogTitle,
    MatDialogContent,
    MatDialogActions,
    MatDialogClose,
    MatFormField,
    MatLabel,
    MatInput,
    MatProgressBar,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styles: `
    .scroll {
      max-height: 55vh;
      overflow: auto;
    }
    table {
      width: 100%;
      border-collapse: collapse;
    }
    th,
    td {
      padding: 0.5rem 0.625rem;
      text-align: right;
      white-space: nowrap;
    }
    th:first-child,
    td:first-child {
      text-align: left;
    }
    th {
      font: var(--mat-sys-label-medium);
      position: sticky;
      top: 0;
      background: var(--mat-sys-surface);
    }
    tbody tr {
      cursor: pointer;
      border-top: 1px solid var(--mat-sys-outline-variant);
    }
    tbody tr:hover {
      background: var(--mat-sys-surface-container-low);
    }
    tbody tr.picked {
      background: var(--mat-sys-secondary-container);
    }
    .tag {
      margin-left: 0.5rem;
      padding: 0.0625rem 0.5rem;
      border-radius: 1rem;
      font: var(--mat-sys-label-small);
      background: var(--mat-sys-tertiary-container);
      color: var(--mat-sys-on-tertiary-container);
    }
    .warn {
      color: var(--mat-sys-error);
      font-weight: 600;
    }
    .muted {
      color: var(--mat-sys-on-surface-variant);
    }
  `,
  template: `
    <h2 mat-dialog-title>Assign {{ data.label }}</h2>
    <mat-dialog-content>
      <mat-form-field
        appearance="outline"
        subscriptSizing="dynamic"
        style="width: 100%"
      >
        <mat-label>Find a salesperson</mat-label>
        <input
          matInput
          type="search"
          (input)="filter.set($any($event.target).value)"
        />
      </mat-form-field>
      @if (loading()) {
        <mat-progress-bar mode="indeterminate" />
      }
      <div class="scroll">
        <table>
          <thead>
            <tr>
              <th>Salesperson</th>
              <th title="New, contacted or qualified">Open leads</th>
              <th title="Still New: nobody has contacted the prospect">
                Not contacted
              </th>
              <th title="Open leads captured in the last 7 days">New (7d)</th>
              <th title="Next follow-up date has passed">Overdue</th>
              <th>Open deals</th>
              <th title="Planned for today and not done">Today</th>
            </tr>
          </thead>
          <tbody>
            @for (p of shown(); track p.employeeId) {
              <tr
                [class.picked]="choice() === p.employeeId"
                (click)="choice.set(p.employeeId)"
                (dblclick)="choice.set(p.employeeId)"
              >
                <td>
                  {{ p.name }}
                  @if (p.branchName) {
                    <span class="muted">· {{ p.branchName }}</span>
                  }
                  @if (p.isLightest) {
                    <span class="tag">Lightest load</span>
                  }
                  @if (p.employeeId === data.current) {
                    <span class="tag">Has it now</span>
                  }
                </td>
                <td>
                  <strong>{{ p.openLeads }}</strong>
                </td>
                <td>{{ p.notContacted }}</td>
                <td>{{ p.newLast7Days }}</td>
                <td [class.warn]="p.overdueFollowUps > 0">
                  {{ p.overdueFollowUps }}
                </td>
                <td>{{ p.openDeals }}</td>
                <td>{{ p.activitiesToday }}</td>
              </tr>
            } @empty {
              <tr>
                <td colspan="7" class="muted">
                  {{ loading() ? 'Loading…' : 'No salesperson matches.' }}
                </td>
              </tr>
            }
          </tbody>
        </table>
      </div>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button mat-dialog-close>Cancel</button>
      <button
        mat-flat-button
        [disabled]="choice() === null || choice() === data.current"
        [mat-dialog-close]="choice()"
      >
        Assign
      </button>
    </mat-dialog-actions>
  `,
})
export class AssignLeadDialog {
  protected readonly data = inject<AssignLeadData>(MAT_DIALOG_DATA);
  private readonly api = inject(ApiClient);

  protected readonly people = signal<LeadWorkloadItem[]>([]);
  protected readonly loading = signal(true);
  protected readonly filter = signal('');
  protected readonly choice = signal<number | null>(null);
  protected readonly shown = computed(() => {
    const term = this.filter().trim().toLowerCase();
    return this.people().filter((p) => p.name.toLowerCase().includes(term));
  });

  constructor() {
    this.api.call(listLeadAssignmentWorkload, {}).subscribe({
      next: (people) => {
        this.people.set(people);
        this.loading.set(false);
      },
      error: () => this.loading.set(false),
    });
  }
}
