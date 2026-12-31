import { DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  effect,
  inject,
  input,
  signal,
  untracked,
} from '@angular/core';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatTableModule } from '@angular/material/table';
import {
  PlannedServiceItem,
  ScheduleApi,
  plannedServiceName,
} from '@trishul/service-data-access';
import { StatusBadge } from '@trishul/shared-ui';
import { EMPTY, catchError, finalize } from 'rxjs';
import {
  PLANNED_SERVICE_SEVERITY,
  PlannedServiceActions,
} from './planned-service.actions';

/** The planned services of one machine or one ASC, on its page. */
@Component({
  selector: 'trishul-planned-service-panel',
  imports: [
    DatePipe,
    MatProgressBar,
    MatTableModule,
    PlannedServiceActions,
    StatusBadge,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2>Planned services</h2>
    <div class="progress">
      @if (loading()) {
        <mat-progress-bar mode="indeterminate" />
      }
    </div>
    <div class="table-scroll">
      <table mat-table [dataSource]="rows()" aria-label="Planned services">
        <ng-container matColumnDef="date">
          <th mat-header-cell *matHeaderCellDef>Date</th>
          <td mat-cell *matCellDef="let r">
            <b>{{ (r.dueDate | date: 'dd MMM yyyy') ?? '—' }}</b>
            @if (r.dueHmr) {
              <div class="muted">
                {{ r.dueDate ? 'or at' : 'At' }} {{ r.dueHmr }} h
              </div>
            }
          </td>
        </ng-container>
        <ng-container matColumnDef="service">
          <th mat-header-cell *matHeaderCellDef>Service</th>
          <td mat-cell *matCellDef="let r">
            {{ name(r) }}
            @if (machineId()) {
              <div class="muted">
                {{
                  r.contractNo ?? (r.source === 'Warranty' ? 'Warranty' : '')
                }}
              </div>
            }
          </td>
        </ng-container>
        <ng-container matColumnDef="engineer">
          <th mat-header-cell *matHeaderCellDef>Engineer</th>
          <td mat-cell *matCellDef="let r">
            {{ r.engineerName ?? 'No engineer' }}
          </td>
        </ng-container>
        <ng-container matColumnDef="status">
          <th mat-header-cell *matHeaderCellDef>Status</th>
          <td mat-cell *matCellDef="let r">
            <trishul-status-badge [status]="r.status" [severities]="severity" />
          </td>
        </ng-container>
        <ng-container matColumnDef="actions">
          <th mat-header-cell *matHeaderCellDef></th>
          <td mat-cell *matCellDef="let r">
            <trishul-planned-service-actions [item]="r" (changed)="load()" />
          </td>
        </ng-container>
        <tr mat-header-row *matHeaderRowDef="columns"></tr>
        <tr mat-row *matRowDef="let row; columns: columns"></tr>
        <tr class="mat-mdc-row" *matNoDataRow>
          <td class="empty" [attr.colspan]="columns.length">
            @if (loading()) {
              Loading…
            } @else if (failed()) {
              Could not load the schedule.
            } @else {
              No services are planned.
            }
          </td>
        </tr>
      </table>
    </div>
  `,
  styles: `
    h2 {
      margin: 0 0 0.5rem;
      font: var(--mat-sys-title-medium);
    }
    .progress {
      height: 4px;
    }
    .table-scroll {
      overflow-x: auto;
    }
    table {
      width: 100%;
    }
    .muted {
      font: var(--mat-sys-body-small);
      color: var(--mat-sys-on-surface-variant);
    }
    .empty {
      padding: 1rem;
      color: var(--mat-sys-on-surface-variant);
    }
    .mat-column-actions {
      width: 3.5rem;
      text-align: right;
    }
  `,
})
export class PlannedServicePanel {
  private readonly api = inject(ScheduleApi);
  readonly machineId = input<number>();
  readonly contractId = input<number>();

  protected readonly columns = [
    'date',
    'service',
    'engineer',
    'status',
    'actions',
  ];
  protected readonly severity = PLANNED_SERVICE_SEVERITY;
  protected readonly name = plannedServiceName;
  protected readonly rows = signal<PlannedServiceItem[]>([]);
  protected readonly loading = signal(false);
  protected readonly failed = signal(false);

  constructor() {
    effect(() => {
      this.machineId();
      this.contractId();
      untracked(() => this.load());
    });
  }

  protected load(): void {
    this.loading.set(true);
    this.failed.set(false);
    this.api
      .list({
        machineUnitId: this.machineId(),
        serviceContractId: this.contractId(),
        status: 'all',
        pageSize: 100,
      })
      .pipe(
        finalize(() => this.loading.set(false)),
        catchError(() => {
          this.failed.set(true);
          return EMPTY;
        }),
      )
      .subscribe((page) =>
        // Cancelled plans are in each service's history and under "Cancelled" on the schedule page.
        this.rows.set(page.items.filter((r) => r.status !== 'Cancelled')),
      );
  }
}
