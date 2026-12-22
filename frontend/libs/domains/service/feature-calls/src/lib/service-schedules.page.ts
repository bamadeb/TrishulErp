import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  signal,
} from '@angular/core';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatDialog } from '@angular/material/dialog';
import { MatIcon } from '@angular/material/icon';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatSnackBar } from '@angular/material/snack-bar';
import {
  ApiClient,
  ScheduleModelItem,
  ScheduleStepOut,
  listServiceScheduleModels,
  listServiceScheduleSteps,
  removeServiceScheduleStep,
} from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import { SLA_RULES_PERMISSION } from '@trishul/service-data-access';
import { PageHeader, confirmAction } from '@trishul/shared-ui';
import { EMPTY, catchError, filter, finalize, switchMap } from 'rxjs';
import { openScheduleStepDialog } from './maintenance.dialogs';

/** Maintenance schedule of each machine model (client point 68): services due by hour meter and / or days. */
@Component({
  selector: 'trishul-service-schedules-page',
  imports: [MatButton, MatIconButton, MatIcon, MatProgressBar, PageHeader],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <trishul-page-header
      title="Service schedules"
      subtitle="Periodic services of each machine model, by hour meter or days after commissioning"
    />

    <section class="explain" aria-label="How schedules work">
      <mat-icon aria-hidden="true">info</mat-icon>
      <div>
        Each service is due at an <b>hour-meter reading</b>, after a number of
        <b>days from commissioning</b> (or sale), or both, whichever comes
        first. A machine's hour meter is updated by every submitted service
        report, or by hand on the machine page. A service shows <b>Due</b>
        {{ dueSoonHours }} hours or {{ dueSoonDays }} days ahead, and
        <b>Overdue</b> once past it (plus the tolerance). Turn on the
        "Maintenance" option of the coverage alert to be told.
      </div>
    </section>

    <div class="layout">
      <div class="card models">
        <div class="progress">
          @if (loadingModels()) {
            <mat-progress-bar mode="indeterminate" />
          }
        </div>
        <h2>Models</h2>
        <ul>
          @for (m of models(); track m.modelId) {
            <li>
              <button
                type="button"
                [class.selected]="m.modelId === selected()?.modelId"
                [attr.aria-pressed]="m.modelId === selected()?.modelId"
                (click)="select(m)"
              >
                <span>
                  {{ m.modelName }}
                  <span class="muted">{{ m.principalName }}</span>
                </span>
                <span class="count" [class.none]="!m.steps">{{
                  m.steps || 'none'
                }}</span>
              </button>
            </li>
          } @empty {
            <li class="muted">No machine models.</li>
          }
        </ul>
      </div>

      <div class="card steps">
        @if (selected(); as model) {
          <div class="head">
            <h2>
              {{ model.modelName }}
              <span class="muted">{{ model.modelCode }}</span>
            </h2>
            @if (canEdit) {
              <button mat-flat-button type="button" (click)="edit(model, null)">
                <mat-icon>add</mat-icon>
                Add service
              </button>
            }
          </div>
          <div class="progress">
            @if (loadingSteps()) {
              <mat-progress-bar mode="indeterminate" />
            }
          </div>
          @if (steps().length === 0 && !loadingSteps()) {
            <p class="muted">
              No services yet. Add them in any order, e.g. "50 Hr first service"
              at 50 h or 30 days, "250 Hr service" at 250 h.
            </p>
          } @else {
            <table>
              <thead>
                <tr>
                  <th>Service</th>
                  <th class="num">Hour meter</th>
                  <th class="num">Or days</th>
                  <th class="num">Tolerance</th>
                  <th>Free</th>
                  @if (canEdit) {
                    <th></th>
                  }
                </tr>
              </thead>
              <tbody>
                @for (s of steps(); track s.id) {
                  <tr>
                    <td>{{ s.serviceName }}</td>
                    <td class="num">
                      {{ s.dueAtHmr !== null ? s.dueAtHmr + ' h' : '—' }}
                    </td>
                    <td class="num">{{ s.dueAfterDays ?? '—' }}</td>
                    <td class="num">
                      {{ s.toleranceHmr ? '± ' + s.toleranceHmr + ' h' : '—' }}
                    </td>
                    <td>{{ s.isFree ? 'Yes' : '' }}</td>
                    @if (canEdit) {
                      <td class="actions">
                        <button
                          mat-icon-button
                          type="button"
                          [attr.aria-label]="'Change ' + s.serviceName"
                          (click)="edit(model, s)"
                        >
                          <mat-icon>edit</mat-icon>
                        </button>
                        <button
                          mat-icon-button
                          type="button"
                          [attr.aria-label]="'Remove ' + s.serviceName"
                          (click)="remove(model, s)"
                        >
                          <mat-icon>delete</mat-icon>
                        </button>
                      </td>
                    }
                  </tr>
                }
              </tbody>
            </table>
          }
        } @else {
          <p class="muted">Pick a model to see or set its schedule.</p>
        }
      </div>
    </div>
  `,
  styleUrls: ['./sla-rules.page.scss'],
  styles: `
    .layout {
      display: grid;
      grid-template-columns: minmax(14rem, 22rem) 1fr;
      gap: 1rem;
      align-items: start;
    }
    @media (max-width: 800px) {
      .layout {
        grid-template-columns: 1fr;
      }
    }
    .card {
      background: var(--mat-sys-surface);
      border: 1px solid var(--mat-sys-outline-variant);
      border-radius: var(--mat-sys-corner-medium);
      padding: 0 1rem 1rem;
      overflow-x: auto;
    }
    .progress {
      height: 4px;
    }
    h2 {
      margin: 0.75rem 0;
      font-size: 1rem;
      font-weight: 600;
    }
    .head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
    }
    ul {
      list-style: none;
      margin: 0;
      padding: 0;
      max-height: 65vh;
      overflow-y: auto;
    }
    li button {
      width: 100%;
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 8px;
      padding: 8px;
      border: 0;
      border-radius: 8px;
      background: none;
      color: inherit;
      font: inherit;
      text-align: left;
      cursor: pointer;
    }
    li button:hover {
      background: var(--mat-sys-surface-container);
    }
    li button.selected {
      background: var(--mat-sys-secondary-container);
      color: var(--mat-sys-on-secondary-container);
    }
    .count {
      font-weight: 600;
    }
    .count.none {
      font-weight: 400;
      color: var(--mat-sys-on-surface-variant);
    }
    table {
      width: 100%;
      min-width: 0;
      border-collapse: collapse;
    }
    th,
    td {
      text-align: left;
      padding: 6px 8px;
      border-bottom: 1px solid var(--mat-sys-outline-variant);
    }
    th {
      font-weight: 500;
      color: var(--mat-sys-on-surface-variant);
    }
    .num {
      text-align: right;
      white-space: nowrap;
    }
    .actions {
      text-align: right;
      white-space: nowrap;
    }
    .muted {
      color: var(--mat-sys-on-surface-variant);
      font-size: 0.85em;
      font-weight: 400;
    }
  `,
})
export class ServiceSchedulesPage {
  private readonly api = inject(ApiClient);
  private readonly dialog = inject(MatDialog);
  private readonly snackBar = inject(MatSnackBar);
  protected readonly canEdit =
    inject(AuthStore).hasPermission(SLA_RULES_PERMISSION);
  protected readonly dueSoonHours = 50;
  protected readonly dueSoonDays = 15;

  protected readonly models = signal<ScheduleModelItem[]>([]);
  protected readonly selectedId = signal<number | null>(null);
  protected readonly selected = computed(
    () => this.models().find((m) => m.modelId === this.selectedId()) ?? null,
  );
  protected readonly steps = signal<ScheduleStepOut[]>([]);
  protected readonly loadingModels = signal(false);
  protected readonly loadingSteps = signal(false);

  constructor() {
    this.loadModels();
  }

  protected select(model: ScheduleModelItem): void {
    this.selectedId.set(model.modelId);
    this.steps.set([]);
    this.loadingSteps.set(true);
    this.api
      .call(listServiceScheduleSteps, { modelId: model.modelId })
      .pipe(
        finalize(() => this.loadingSteps.set(false)),
        catchError(() => EMPTY),
      )
      .subscribe((steps) => this.steps.set(steps));
  }

  protected edit(model: ScheduleModelItem, step: ScheduleStepOut | null): void {
    openScheduleStepDialog(this.dialog, {
      modelId: model.modelId,
      modelName: model.modelName,
      step: step ?? undefined,
    }).subscribe((steps) => {
      if (steps) this.saved(steps, step ? 'Service saved' : 'Service added');
    });
  }

  protected remove(model: ScheduleModelItem, step: ScheduleStepOut): void {
    confirmAction(this.dialog, {
      title: 'Remove service?',
      message: `Take "${step.serviceName}" off the ${model.modelName} schedule? Machines that had it marked done keep that history.`,
      confirmText: 'Remove',
      destructive: true,
    })
      .pipe(
        filter(Boolean),
        switchMap(() =>
          this.api
            .call(removeServiceScheduleStep, { stepId: step.id })
            .pipe(catchError(() => EMPTY)),
        ),
      )
      .subscribe((steps) => this.saved(steps, 'Service removed'));
  }

  private saved(steps: ScheduleStepOut[], message: string): void {
    this.steps.set(steps);
    const id = this.selectedId();
    this.models.update((models) =>
      models.map((m) => (m.modelId === id ? { ...m, steps: steps.length } : m)),
    );
    this.snackBar.open(message, 'OK', { duration: 4000 });
  }

  private loadModels(): void {
    this.loadingModels.set(true);
    this.api
      .call(listServiceScheduleModels, {})
      .pipe(
        finalize(() => this.loadingModels.set(false)),
        catchError(() => EMPTY),
      )
      .subscribe((models) => this.models.set(models));
  }
}
