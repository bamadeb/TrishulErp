import { DecimalPipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  signal,
} from '@angular/core';
import { toObservable, toSignal } from '@angular/core/rxjs-interop';
import { MatButton } from '@angular/material/button';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { RouterLink } from '@angular/router';
import { ApiClient, Board, getOpportunityBoard } from '@trishul/core-api';
import {
  NO_PRESALES_OPTIONS,
  PresalesLookups,
} from '@trishul/presales-data-access';
import { PageHeader } from '@trishul/shared-ui';
import { catchError, finalize, of, switchMap, tap } from 'rxjs';
import { rupees } from './presales.shared';

const EMPTY: Board = { columns: [], onHold: 0, truncated: false };

/** The pipeline: open deals in a column per SOP stage, oldest in the stage first; red = late for the stage. */
@Component({
  selector: 'trishul-pipeline-page',
  imports: [
    DecimalPipe,
    RouterLink,
    MatButton,
    MatIcon,
    MatFormField,
    MatLabel,
    MatSelect,
    MatOption,
    MatProgressBar,
    PageHeader,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: './presales.scss',
  styles: `
    .board {
      display: flex;
      gap: 0.75rem;
      overflow-x: auto;
      padding-bottom: 0.75rem;
      align-items: flex-start;
    }
    .column {
      flex: 0 0 15.5rem;
      background: var(--mat-sys-surface-container-low);
      border: 1px solid var(--mat-sys-outline-variant);
      border-radius: var(--mat-sys-corner-medium);
      padding: 0.5rem;
    }
    .column h2 {
      margin: 0.25rem 0.25rem 0;
      font: var(--mat-sys-title-small);
      font-weight: 600;
    }
    .column .sum {
      margin: 0 0.25rem 0.5rem;
      font: var(--mat-sys-body-small);
      color: var(--mat-sys-on-surface-variant);
    }
    .deal {
      display: block;
      margin-bottom: 0.5rem;
      padding: 0.5rem 0.625rem;
      color: inherit;
      text-decoration: none;
      background: var(--mat-sys-surface);
      border: 1px solid var(--mat-sys-outline-variant);
      border-left: 4px solid var(--trishul-info);
      border-radius: var(--mat-sys-corner-small);
    }
    .deal.late {
      border-left-color: var(--trishul-danger);
    }
    .deal .no {
      font: var(--mat-sys-label-small);
      color: var(--mat-sys-on-surface-variant);
    }
    .deal .who {
      font-weight: 600;
    }
    .deal .meta {
      display: flex;
      justify-content: space-between;
      font: var(--mat-sys-body-small);
      color: var(--mat-sys-on-surface-variant);
    }
    .empty-col {
      padding: 0.5rem;
      font: var(--mat-sys-body-small);
      color: var(--mat-sys-on-surface-variant);
    }
  `,
  template: `
    <trishul-page-header title="Pipeline" subtitle="Open deals by SOP stage">
      <a mat-stroked-button routerLink="../opportunities"
        ><mat-icon>list</mat-icon>List view</a
      >
    </trishul-page-header>
    <div class="filters">
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Brand</mat-label>
        <mat-select
          [value]="principalId()"
          (valueChange)="principalId.set($event)"
        >
          <mat-option [value]="null">All</mat-option>
          @for (b of options().brands; track b.id) {
            <mat-option [value]="b.id">{{ b.name }}</mat-option>
          }
        </mat-select>
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Branch</mat-label>
        <mat-select [value]="branchId()" (valueChange)="branchId.set($event)">
          <mat-option [value]="null">All</mat-option>
          @for (b of options().branches; track b.id) {
            <mat-option [value]="b.id">{{ b.name }}</mat-option>
          }
        </mat-select>
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Salesperson</mat-label>
        <mat-select
          [value]="salespersonId()"
          (valueChange)="salespersonId.set($event)"
        >
          <mat-option [value]="null">Everyone</mat-option>
          @for (e of options().owners; track e.id) {
            <mat-option [value]="e.id">{{ e.name }}</mat-option>
          }
        </mat-select>
      </mat-form-field>
    </div>
    @if (loading()) {
      <mat-progress-bar mode="indeterminate" />
    }
    @if (board().truncated) {
      <p class="muted">
        Showing the 300 oldest open deals. Narrow the filters to see the rest.
      </p>
    }
    <div class="board">
      @for (c of board().columns; track c.sequence) {
        <section class="column" [attr.aria-label]="c.name">
          <h2>{{ c.sequence }}. {{ c.name }}</h2>
          <p class="sum">
            {{ c.count }} deal{{ c.count === 1 ? '' : 's' }} ·
            {{ money(c.value) }}
            @if (c.expectedDays !== null) {
              · {{ c.expectedDays }} d allowed
            }
          </p>
          @for (d of c.cards; track d.id) {
            <a
              class="deal"
              [class.late]="d.isOverdue"
              [routerLink]="['../opportunities', d.id]"
            >
              <div class="no">{{ d.opportunityNo }}</div>
              <div class="who">{{ d.customerName }}</div>
              <div>
                {{ d.machineModelName ?? '—'
                }}{{ d.quantity > 1 ? ' × ' + d.quantity : '' }}
              </div>
              <div class="meta">
                <span>{{ d.salespersonName }}</span>
                <span
                  >{{ d.daysInStage | number }} d{{
                    d.isOverdue ? ' · late' : ''
                  }}</span
                >
              </div>
              @if (d.estimatedValue) {
                <div class="meta">
                  <span>{{ money(d.estimatedValue) }}</span>
                </div>
              }
            </a>
          } @empty {
            <div class="empty-col">No deals</div>
          }
        </section>
      }
    </div>
    @if (board().onHold) {
      <p class="muted">
        {{ board().onHold }} deal(s) on hold are not shown. See the list view.
      </p>
    }
  `,
})
export class PipelinePage {
  private readonly api = inject(ApiClient);
  protected readonly money = rupees;
  protected readonly options = toSignal(inject(PresalesLookups).options(), {
    initialValue: NO_PRESALES_OPTIONS,
  });
  protected readonly principalId = signal<number | null>(null);
  protected readonly branchId = signal<number | null>(null);
  protected readonly salespersonId = signal<number | null>(null);
  protected readonly loading = signal(false);
  private readonly query = computed(() => ({
    principalId: this.principalId(),
    branchId: this.branchId(),
    salespersonEmployeeId: this.salespersonId(),
  }));
  protected readonly board = toSignal(
    toObservable(this.query).pipe(
      tap(() => this.loading.set(true)),
      switchMap((q) =>
        this.api.call(getOpportunityBoard, q).pipe(
          catchError(() => of(EMPTY)),
          finalize(() => this.loading.set(false)),
        ),
      ),
    ),
    { initialValue: EMPTY },
  );
}
