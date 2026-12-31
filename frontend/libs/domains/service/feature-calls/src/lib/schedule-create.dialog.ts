import { DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  signal,
} from '@angular/core';
import { MatButtonModule } from '@angular/material/button';
import {
  MAT_DIALOG_DATA,
  MatDialogModule,
  MatDialogRef,
} from '@angular/material/dialog';
import { MatProgressBar } from '@angular/material/progress-bar';
import { RouterLink } from '@angular/router';
import {
  ScheduleApi,
  ScheduleChange,
  SchedulePlan,
  plannedServiceName,
} from '@trishul/service-data-access';
import { EMPTY, catchError, finalize } from 'rxjs';

export interface ScheduleCreateDialogData {
  branchId?: number;
  branchName: string;
}

/** Preview of the schedule made from warranties and ASCs, then "Create". Closes with what was saved. */
@Component({
  selector: 'trishul-schedule-create-dialog',
  imports: [
    DatePipe,
    MatDialogModule,
    MatButtonModule,
    MatProgressBar,
    RouterLink,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>Create the schedule from warranties and ASCs</h2>
    <mat-dialog-content>
      @if (busy()) {
        <mat-progress-bar mode="indeterminate" />
      }
      @if (plan(); as p) {
        <p>
          {{ data.branchName }}: {{ p.machines }}
          {{ p.machines === 1 ? 'machine' : 'machines' }} checked. Nothing is
          saved yet.
        </p>
        <dl>
          <div>
            <dt>New services</dt>
            <dd>{{ p.create }}</dd>
          </div>
          <div>
            <dt>Changed</dt>
            <dd>{{ p.change }}</dd>
          </div>
          <div>
            <dt>Cancelled</dt>
            <dd>{{ p.cancel }}</dd>
          </div>
          <div>
            <dt>New without an engineer</dt>
            <dd>{{ p.withoutEngineer }}</dd>
          </div>
        </dl>

        @if (p.warrantyWithoutServices) {
          <p class="note">
            {{ p.warrantyWithoutServices }}
            {{
              p.warrantyWithoutServices === 1 ? 'machine is' : 'machines are'
            }}
            under warranty, but the model has no service schedule, so nothing is
            planned for the warranty. An admin adds it under Service schedules.
          </p>
        }

        @if (p.months.length) {
          <h3>New services per month</h3>
          <ul class="months">
            @for (m of p.months; track m.month) {
              <li>
                <span>{{ m.month | date: 'MMM yyyy' }}</span>
                <span class="track"
                  ><span class="bar" [style.width.%]="share(m.visits)"></span
                ></span>
                <b>{{ m.visits }}</b>
              </li>
            }
          </ul>
        }

        @if (p.reviews.length) {
          <h3>Please check ({{ p.reviews.length }})</h3>
          <ul class="reviews">
            @for (r of p.reviews; track $index) {
              <li>
                <a
                  [routerLink]="['/service/asc', r.contractId]"
                  mat-dialog-close
                  >{{ r.contractNo ?? 'ASC' }}</a
                >
                · {{ r.serialNumber }}: {{ r.message }}
              </li>
            }
          </ul>
        }

        @if (p.changes.length) {
          <h3>
            Changes
            @if (total() > p.changes.length) {
              (first {{ p.changes.length }} of {{ total() }})
            }
          </h3>
          <div class="scroll">
            <table>
              <thead>
                <tr>
                  <th>Date</th>
                  <th>Machine</th>
                  <th>Service</th>
                  <th>Change</th>
                </tr>
              </thead>
              <tbody>
                @for (c of p.changes; track $index) {
                  <tr>
                    <td>
                      {{
                        (c.dueDate ?? c.fromDate | date: 'dd MMM yyyy') ?? '—'
                      }}
                      @if (c.dueHmr) {
                        <div class="muted">or {{ c.dueHmr }} h</div>
                      }
                    </td>
                    <td>
                      {{ c.serialNumber }}
                      <div class="muted">{{ c.customerName }}</div>
                    </td>
                    <td>
                      {{ name(c) }}
                      <div class="muted">{{ c.contractNo ?? 'Warranty' }}</div>
                    </td>
                    <td>
                      {{ labels[c.action] }}
                      @if (c.reason) {
                        <div class="muted">{{ c.reason }}</div>
                      }
                    </td>
                  </tr>
                }
              </tbody>
            </table>
          </div>
        } @else {
          <p>The schedule is already up to date.</p>
        }
      } @else if (failed()) {
        <p>Could not work out the schedule. Close this and try again.</p>
      } @else {
        <p>Working out the services…</p>
      }
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button mat-dialog-close type="button">Close</button>
      <button
        mat-flat-button
        type="button"
        [disabled]="busy() || total() === 0"
        (click)="create()"
      >
        Create schedule
      </button>
    </mat-dialog-actions>
  `,
  styles: `
    dl {
      display: flex;
      flex-wrap: wrap;
      gap: 0.5rem 2rem;
      margin: 0 0 1rem;
    }
    dt,
    .muted {
      color: var(--mat-sys-on-surface-variant);
      font: var(--mat-sys-body-small);
    }
    dd {
      margin: 0;
      font: var(--mat-sys-headline-small);
    }
    h3 {
      margin: 1rem 0 0.5rem;
      font: var(--mat-sys-title-small);
    }
    ul {
      margin: 0;
      padding: 0;
      list-style: none;
    }
    .months li {
      display: grid;
      grid-template-columns: 5rem 1fr 3rem;
      align-items: center;
      gap: 0.75rem;
    }
    .months b {
      text-align: right;
    }
    .note {
      padding: 0.75rem 1rem;
      border-radius: var(--mat-sys-corner-small);
      background: var(--mat-sys-surface-container-high);
    }
    .bar {
      display: block;
      height: 0.6rem;
      border-radius: 0.3rem;
      background: var(--mat-sys-primary);
    }
    .reviews {
      max-height: 10rem;
      overflow: auto;
    }
    a {
      color: var(--mat-sys-primary);
    }
    .reviews li {
      padding: 0.25rem 0;
    }
    .scroll {
      max-height: 18rem;
      overflow: auto;
    }
    table {
      width: 100%;
      border-collapse: collapse;
    }
    th,
    td {
      padding: 0.4rem 0.75rem 0.4rem 0;
      text-align: left;
      vertical-align: top;
      border-bottom: 1px solid var(--mat-sys-outline-variant);
    }
  `,
})
export class ScheduleCreateDialog {
  private readonly api = inject(ScheduleApi);
  private readonly ref =
    inject<MatDialogRef<ScheduleCreateDialog, SchedulePlan>>(MatDialogRef);
  protected readonly data = inject<ScheduleCreateDialogData>(MAT_DIALOG_DATA);
  protected readonly labels = {
    Create: 'New',
    Update: 'Changed',
    Cancel: 'Cancelled',
  } as const;
  protected readonly plan = signal<SchedulePlan | null>(null);
  protected readonly busy = signal(false);
  protected readonly failed = signal(false);
  protected readonly total = computed(() => {
    const p = this.plan();
    return p ? p.create + p.change + p.cancel : 0;
  });
  private readonly most = computed(() =>
    Math.max(1, ...(this.plan()?.months ?? []).map((m) => m.visits)),
  );

  constructor() {
    this.preview();
  }

  protected name(change: ScheduleChange): string {
    return plannedServiceName({ ...change, visitsIncluded: null });
  }

  protected share(visits: number): number {
    return (visits / this.most()) * 100;
  }

  protected create(): void {
    if (this.busy()) return;
    this.busy.set(true);
    this.api
      .generate(this.data.branchId)
      .pipe(
        finalize(() => this.busy.set(false)),
        catchError(() => EMPTY), // the error toast has been shown
      )
      .subscribe((saved) => this.ref.close(saved));
  }

  private preview(): void {
    this.busy.set(true);
    this.api
      .preview(this.data.branchId)
      .pipe(
        finalize(() => this.busy.set(false)),
        catchError(() => {
          this.failed.set(true);
          return EMPTY;
        }),
      )
      .subscribe((plan) => this.plan.set(plan));
  }
}
