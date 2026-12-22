import {
  ChangeDetectionStrategy,
  Component,
  effect,
  inject,
  input,
  signal,
  untracked,
} from '@angular/core';
import { DatePipe } from '@angular/common';
import { RouterLink } from '@angular/router';
import { MatButtonModule } from '@angular/material/button';
import { MatDialog } from '@angular/material/dialog';
import { MatIconModule } from '@angular/material/icon';
import { MatMenuModule } from '@angular/material/menu';
import { MatSnackBar } from '@angular/material/snack-bar';
import {
  ApiClient,
  MachineMaintenance,
  MachineServiceStep,
  decideMachineServiceStep,
  getMachineMaintenance,
  reopenMachineServiceStep,
} from '@trishul/core-api';
import { StatusBadge, StatusSeverity } from '@trishul/shared-ui';
import { EMPTY, Observable, catchError } from 'rxjs';
import { openMeterReadingDialog } from './maintenance.dialogs';

export const MAINTENANCE_SEVERITY: Record<string, StatusSeverity> = {
  Done: 'success',
  Skipped: 'neutral',
  Missed: 'neutral',
  Upcoming: 'info',
  Due: 'warn',
  Overdue: 'danger',
};

/** Hour meter and the maintenance schedule of a machine (client points 68 + 69), on the machine page. */
@Component({
  selector: 'trishul-machine-maintenance-panel',
  imports: [
    DatePipe,
    RouterLink,
    MatButtonModule,
    MatIconModule,
    MatMenuModule,
    StatusBadge,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <section class="panel" aria-label="Maintenance schedule">
      <div class="head">
        <h2>Maintenance</h2>
        @if (canManage()) {
          <button mat-stroked-button type="button" (click)="recordReading()">
            <mat-icon>speed</mat-icon>
            Record HMR
          </button>
        }
      </div>
      @if (data(); as m) {
        <div class="facts">
          <div>
            <span class="label">Hour meter</span>
            @if (m.currentHmr !== null) {
              <b>{{ m.currentHmr }} h</b>
              <span class="muted">
                read {{ m.hmrUpdatedAt | date: 'd MMM y' }}</span
              >
            } @else {
              <span class="muted">No reading yet</span>
            }
          </div>
          <div>
            <span class="label">Schedule starts</span>
            @if (m.startDate) {
              {{ m.startDate | date: 'd MMM y' }}
              <span class="muted">({{ m.startDateSource }} date)</span>
            } @else {
              <span class="muted"
                >No commissioning or sale date: day-based services can't be
                worked out</span
              >
            }
          </div>
          <div>
            <span class="label">Next service</span>
            @if (m.nextStep; as n) {
              <b>{{ n.serviceName }}</b>
              <trishul-status-badge
                [status]="n.status"
                [severities]="severity"
              />
            } @else if (m.hasSchedule) {
              <span class="muted">None left</span>
            } @else {
              <span class="muted">—</span>
            }
          </div>
        </div>

        @if (!m.hasSchedule) {
          <p class="muted">
            This machine's model has no maintenance schedule.
            <a routerLink="/service/schedules">Set one up</a>.
          </p>
        } @else {
          <table>
            <thead>
              <tr>
                <th>Service</th>
                <th>Due</th>
                <th>Status</th>
                @if (canManage()) {
                  <th></th>
                }
              </tr>
            </thead>
            <tbody>
              @for (s of m.steps; track s.stepId) {
                <tr [class.next]="s.stepId === m.nextStep?.stepId">
                  <td>
                    {{ s.serviceName }}
                    @if (s.isFree) {
                      <span class="free">Free</span>
                    }
                  </td>
                  <td>
                    @if (s.dueAtHmr !== null) {
                      {{ s.dueAtHmr }} h
                      @if (s.toleranceHmr) {
                        <span class="muted">± {{ s.toleranceHmr }}</span>
                      }
                    }
                    @if (s.dueAtHmr !== null && s.dueDate) {
                      <span class="muted"> or </span>
                    }
                    @if (s.dueDate) {
                      {{ s.dueDate | date: 'd MMM y' }}
                    }
                  </td>
                  <td>
                    <trishul-status-badge
                      [status]="s.status"
                      [severities]="severity"
                    />
                    <div class="muted">
                      {{ s.reason }}
                      @if (s.doneOn) {
                        · {{ s.doneOn | date: 'd MMM y' }}
                      }
                    </div>
                  </td>
                  @if (canManage()) {
                    <td class="actions">
                      <button
                        mat-icon-button
                        type="button"
                        [matMenuTriggerFor]="menu"
                        [attr.aria-label]="'Actions for ' + s.serviceName"
                      >
                        <mat-icon>more_vert</mat-icon>
                      </button>
                      <mat-menu #menu="matMenu">
                        @if (s.status === 'Done' || s.status === 'Skipped') {
                          <button mat-menu-item (click)="reopen(s)">
                            <mat-icon>undo</mat-icon>Undo "{{ s.status }}"
                          </button>
                        } @else {
                          <button mat-menu-item (click)="decide(s, 'Done')">
                            <mat-icon>check_circle</mat-icon>Mark done
                          </button>
                          <button mat-menu-item (click)="decide(s, 'Skipped')">
                            <mat-icon>skip_next</mat-icon>Skip
                          </button>
                        }
                      </mat-menu>
                    </td>
                  }
                </tr>
              }
            </tbody>
          </table>
        }

        @if (m.readings.length) {
          <h3>Recent readings</h3>
          <ul class="readings">
            @for (r of m.readings; track r.id) {
              <li>
                <b>{{ r.readingHmr }} h</b>
                {{ r.readingAt | date: 'd MMM y, h:mm a' }}
                <span class="muted"
                  >· {{ r.source }}
                  @if (r.callNo) {
                    ({{ r.callNo }})
                  }
                </span>
              </li>
            }
          </ul>
        }
      } @else {
        <p class="muted">
          {{
            failed() ? 'Could not load the maintenance schedule.' : 'Loading…'
          }}
        </p>
      }
    </section>
  `,
  styles: `
    .panel {
      margin-top: 1rem;
      padding: 1.25rem;
      background: var(--mat-sys-surface);
      border: 1px solid var(--mat-sys-outline-variant);
      border-radius: var(--mat-sys-corner-medium);
      overflow-x: auto;
    }
    .head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
    }
    h2 {
      margin: 0;
      font-size: 1rem;
    }
    h3 {
      margin: 12px 0 4px;
      font-size: 0.9rem;
      font-weight: 500;
    }
    .facts {
      display: flex;
      flex-wrap: wrap;
      gap: 8px 32px;
      margin: 12px 0;
    }
    .facts > div {
      display: flex;
      align-items: center;
      flex-wrap: wrap;
      gap: 6px;
    }
    .label {
      color: var(--mat-sys-on-surface-variant);
      margin-right: 2px;
    }
    table {
      width: 100%;
      border-collapse: collapse;
      margin: 8px 0;
    }
    th,
    td {
      text-align: left;
      padding: 6px 8px;
      border-bottom: 1px solid var(--mat-sys-outline-variant);
      vertical-align: top;
    }
    th {
      font-weight: 500;
      color: var(--mat-sys-on-surface-variant);
    }
    tr.next td {
      background: var(--mat-sys-surface-container-low);
    }
    .free {
      margin-left: 6px;
      padding: 0 6px;
      border-radius: 8px;
      font-size: 0.75em;
      background: var(--mat-sys-secondary-container);
      color: var(--mat-sys-on-secondary-container);
    }
    .actions {
      text-align: right;
      white-space: nowrap;
    }
    .readings {
      margin: 0;
      padding-left: 1.2rem;
    }
    .muted {
      color: var(--mat-sys-on-surface-variant);
      font-size: 0.85em;
    }
  `,
})
export class MachineMaintenancePanel {
  private readonly api = inject(ApiClient);
  private readonly dialog = inject(MatDialog);
  private readonly snackBar = inject(MatSnackBar);

  readonly machineId = input.required<number>();
  readonly serialNumber = input.required<string>();
  readonly canManage = input(false);

  protected readonly data = signal<MachineMaintenance | null>(null);
  protected readonly failed = signal(false);
  protected readonly severity = MAINTENANCE_SEVERITY;

  constructor() {
    effect(() => {
      const machineId = this.machineId();
      untracked(() => this.load(machineId));
    });
  }

  protected recordReading(): void {
    openMeterReadingDialog(this.dialog, {
      machineId: this.machineId(),
      serialNumber: this.serialNumber(),
      currentHmr: this.data()?.currentHmr ?? null,
    }).subscribe((m) => {
      if (m) this.done(m, 'Reading saved');
    });
  }

  protected decide(step: MachineServiceStep, status: 'Done' | 'Skipped'): void {
    this.run(
      this.api.call(decideMachineServiceStep, {
        machineId: this.machineId(),
        stepId: step.stepId,
        body: { status },
      }),
      status === 'Done' ? 'Marked done' : 'Marked skipped',
    );
  }

  protected reopen(step: MachineServiceStep): void {
    this.run(
      this.api.call(reopenMachineServiceStep, {
        machineId: this.machineId(),
        stepId: step.stepId,
      }),
      'Undone',
    );
  }

  private run(request: Observable<MachineMaintenance>, message: string): void {
    request
      .pipe(catchError(() => EMPTY))
      .subscribe((m) => this.done(m, message));
  }

  private done(m: MachineMaintenance, message: string): void {
    this.data.set(m);
    this.snackBar.open(message, 'OK', { duration: 4000 });
  }

  private load(machineId: number): void {
    this.data.set(null);
    this.failed.set(false);
    this.api
      .call(getMachineMaintenance, { machineId })
      .pipe(
        catchError(() => {
          this.failed.set(true);
          return EMPTY;
        }),
      )
      .subscribe((m) => this.data.set(m));
  }
}
