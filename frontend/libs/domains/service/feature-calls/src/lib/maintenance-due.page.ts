import { DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  signal,
  untracked,
} from '@angular/core';
import { MatButton } from '@angular/material/button';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatTableModule } from '@angular/material/table';
import { RouterLink } from '@angular/router';
import {
  ApiClient,
  MaintenanceDueItem,
  listMaintenanceDue,
} from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import { SCHEDULE_VIEW_PERMISSIONS } from '@trishul/service-data-access';
import { PageHeader, StatusBadge } from '@trishul/shared-ui';
import { EMPTY, catchError, finalize } from 'rxjs';
import { MAINTENANCE_SEVERITY } from './machine-maintenance.panel';

type StatusFilter = 'all' | 'Overdue' | 'Due';

/** Machines whose next scheduled service is due or overdue (client point 69), for the service desk to call. */
@Component({
  selector: 'trishul-maintenance-due-page',
  imports: [
    DatePipe,
    RouterLink,
    MatTableModule,
    MatProgressBar,
    MatFormField,
    MatLabel,
    MatSelect,
    MatOption,
    MatButton,
    MatIcon,
    PageHeader,
    StatusBadge,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <trishul-page-header
      title="Maintenance due"
      subtitle="Machines without a warranty or ASC schedule, whose next service is due or overdue"
    >
      <button mat-stroked-button type="button" (click)="load()">
        <mat-icon>refresh</mat-icon>
        Refresh
      </button>
    </trishul-page-header>

    @if (canSeeSchedule) {
      <p class="muted">
        Machines with services planned from a warranty or an ASC are under
        <a routerLink="/service/planned-services">Planned services</a>.
      </p>
    }

    <div class="filters">
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Show</mat-label>
        <mat-select [value]="status()" (valueChange)="status.set($event)">
          <mat-option value="all"
            >Due and overdue ({{ rows().length }})</mat-option
          >
          <mat-option value="Overdue"
            >Overdue ({{ count('Overdue') }})</mat-option
          >
          <mat-option value="Due">Due soon ({{ count('Due') }})</mat-option>
        </mat-select>
      </mat-form-field>
    </div>

    <div class="table-card">
      <div class="progress">
        @if (loading()) {
          <mat-progress-bar mode="indeterminate" />
        }
      </div>
      <div class="table-scroll">
        <table mat-table [dataSource]="shown()">
          <ng-container matColumnDef="machine">
            <th mat-header-cell *matHeaderCellDef>Machine</th>
            <td mat-cell *matCellDef="let r">
              <a [routerLink]="['/service/machines', r.machineId]">{{
                r.serialNumber
              }}</a>
              <div class="muted">{{ r.modelName }} · {{ r.principalCode }}</div>
            </td>
          </ng-container>
          <ng-container matColumnDef="customer">
            <th mat-header-cell *matHeaderCellDef>Customer</th>
            <td mat-cell *matCellDef="let r">
              {{ r.customerName ?? '—' }}
              @if (r.branchName) {
                <div class="muted">{{ r.branchName }}</div>
              }
            </td>
          </ng-container>
          <ng-container matColumnDef="service">
            <th mat-header-cell *matHeaderCellDef>Service</th>
            <td mat-cell *matCellDef="let r">
              {{ r.serviceName }}
              @if (r.isFree) {
                <span class="muted">· free</span>
              }
            </td>
          </ng-container>
          <ng-container matColumnDef="hmr">
            <th mat-header-cell *matHeaderCellDef>Hour meter</th>
            <td mat-cell *matCellDef="let r">
              @if (r.currentHmr !== null) {
                {{ r.currentHmr }} h
                <div class="muted">{{ r.hmrUpdatedAt | date: 'd MMM y' }}</div>
              } @else {
                <span class="muted">No reading</span>
              }
            </td>
          </ng-container>
          <ng-container matColumnDef="status">
            <th mat-header-cell *matHeaderCellDef>Status</th>
            <td mat-cell *matCellDef="let r">
              <trishul-status-badge
                [status]="r.status"
                [severities]="severity"
              />
              <div class="muted">{{ r.reason }}</div>
            </td>
          </ng-container>

          <tr mat-header-row *matHeaderRowDef="columns; sticky: true"></tr>
          <tr mat-row *matRowDef="let row; columns: columns"></tr>
          <tr class="mat-mdc-row" *matNoDataRow>
            <td class="empty" [attr.colspan]="columns.length">
              @if (loading()) {
                Loading…
              } @else if (failed()) {
                Could not load the list.
              } @else {
                No machine has a service due. Schedules are set per model under
                <a routerLink="/service/schedules">Service schedules</a>.
              }
            </td>
          </tr>
        </table>
      </div>
    </div>
  `,
  styleUrls: ['./machine-list.page.scss'],
})
export class MaintenanceDuePage {
  private readonly api = inject(ApiClient);
  private readonly auth = inject(AuthStore);
  protected readonly severity = MAINTENANCE_SEVERITY;
  protected readonly canSeeSchedule = this.auth.hasAnyPermission(
    SCHEDULE_VIEW_PERMISSIONS,
  );
  protected readonly columns = [
    'machine',
    'customer',
    'service',
    'hmr',
    'status',
  ];

  protected readonly rows = signal<MaintenanceDueItem[]>([]);
  protected readonly status = signal<StatusFilter>('all');
  protected readonly loading = signal(false);
  protected readonly failed = signal(false);
  protected readonly shown = computed(() => {
    const status = this.status();
    return status === 'all'
      ? this.rows()
      : this.rows().filter((r) => r.status === status);
  });

  constructor() {
    // Load now, and again when the user switches brand.
    effect(() => {
      this.auth.principalId();
      untracked(() => this.load());
    });
  }

  protected count(status: 'Overdue' | 'Due'): number {
    return this.rows().filter((r) => r.status === status).length;
  }

  protected load(): void {
    this.loading.set(true);
    this.failed.set(false);
    this.api
      .call(listMaintenanceDue, {})
      .pipe(
        finalize(() => this.loading.set(false)),
        catchError(() => {
          this.failed.set(true);
          return EMPTY;
        }),
      )
      .subscribe((rows) => this.rows.set(rows));
  }
}
