import { DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  inject,
  signal,
} from '@angular/core';
import { takeUntilDestroyed, toSignal } from '@angular/core/rxjs-interop';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatDialog } from '@angular/material/dialog';
import { MatTooltip } from '@angular/material/tooltip';
import {
  MatFormField,
  MatLabel,
  MatPrefix,
} from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatPaginator, PageEvent } from '@angular/material/paginator';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { RouterLink } from '@angular/router';
import {
  ApiClient,
  ListOpportunities$Params,
  listOpportunities,
} from '@trishul/core-api';
import {
  NO_PRESALES_OPTIONS,
  PresalesLookups,
} from '@trishul/presales-data-access';
import { PageHeader, StatusBadge } from '@trishul/shared-ui';
import { Subject, debounceTime, distinctUntilChanged } from 'rxjs';
import {
  OPPORTUNITY_STATUS,
  OPPORTUNITY_STATUSES,
  pagedList,
  rupees,
} from './presales.shared';
import { starsText } from './rating-card.component';
import { SalesOngoingTripDialog } from './sales-ongoing-trip.dialog';

/** Deals (opportunities) as a list: by status, salesperson and lateness. */
@Component({
  selector: 'trishul-opportunity-list-page',
  imports: [
    DatePipe,
    RouterLink,
    MatButton,
    MatIconButton,
    MatTooltip,
    MatIcon,
    MatFormField,
    MatLabel,
    MatPrefix,
    MatInput,
    MatSelect,
    MatOption,
    MatPaginator,
    MatProgressBar,
    PageHeader,
    StatusBadge,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: './presales.scss',
  styles: `
    .live-trip {
      display: inline-flex;
      align-items: center;
      gap: 0.25rem;
      border: 0;
      background: none;
      padding: 0;
      cursor: pointer;
      font: var(--mat-sys-label-small);
      color: var(--mat-sys-primary);
    }
  `,
  template: `
    <trishul-page-header
      title="Deals"
      subtitle="Qualified leads moving through the sales SOP"
    >
      <a mat-stroked-button routerLink="../pipeline"
        ><mat-icon>view_kanban</mat-icon>Pipeline board</a
      >
    </trishul-page-header>
    <div class="filters">
      <mat-form-field
        class="search"
        appearance="outline"
        subscriptSizing="dynamic"
      >
        <mat-icon matPrefix>search</mat-icon>
        <input
          matInput
          type="search"
          placeholder="Deal no or customer"
          aria-label="Search deals"
          (input)="search$.next($any($event.target).value)"
        />
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Status</mat-label>
        <mat-select
          multiple
          [value]="query().status ?? []"
          (valueChange)="update({ status: $event })"
        >
          @for (s of statuses; track s) {
            <mat-option [value]="s">{{ s }}</mat-option>
          }
        </mat-select>
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Salesperson</mat-label>
        <mat-select
          [value]="query().salespersonEmployeeId ?? null"
          (valueChange)="update({ salespersonEmployeeId: $event })"
        >
          <mat-option [value]="null">Everyone</mat-option>
          @for (e of options().owners; track e.id) {
            <mat-option [value]="e.id">{{ e.name }}</mat-option>
          }
        </mat-select>
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Show</mat-label>
        <mat-select
          [value]="query().overdue ?? false"
          (valueChange)="update({ overdue: $event })"
        >
          <mat-option [value]="false">All deals</mat-option>
          <mat-option [value]="true">Late for their stage</mat-option>
        </mat-select>
      </mat-form-field>
    </div>
    <div class="table-card">
      <div class="progress">
        @if (list.loading()) {
          <mat-progress-bar mode="indeterminate" />
        }
      </div>
      <div class="table-scroll">
        <table class="plain wide">
          <thead>
            <tr>
              <th>Deal</th>
              <th>Customer</th>
              <th>Machine</th>
              <th class="num">Value</th>
              <th>Expected close</th>
              <th>Stage</th>
              <th>Owner</th>
              <th>Rating</th>
              <th>Status</th>
              <th>Ongoing trip</th>
              <th><span class="cdk-visually-hidden">Trips</span></th>
            </tr>
          </thead>
          <tbody>
            @for (o of list.items(); track o.id) {
              <tr>
                <td>
                  <a class="name" [routerLink]="[o.id]">{{
                    o.opportunityNo
                  }}</a>
                </td>
                <td>
                  {{ o.customerName }}
                  <div class="muted">
                    {{ o.principalName }} · {{ o.branchName }}
                  </div>
                </td>
                <td>
                  {{ o.machineModelName ?? '—'
                  }}{{ o.quantity > 1 ? ' × ' + o.quantity : '' }}
                </td>
                <td class="num">{{ money(o.estimatedValue) }}</td>
                <td class="nowrap">
                  {{
                    o.expectedCloseDate
                      ? (o.expectedCloseDate | date: 'MMM yyyy')
                      : '—'
                  }}
                </td>
                <td>
                  {{ o.stageName ?? '—' }}
                  @if (o.daysInStage !== null && o.status === 'Open') {
                    <div [class]="o.isOverdue ? 'negative' : 'muted'">
                      {{ o.daysInStage }} d{{ o.isOverdue ? ' · late' : '' }}
                    </div>
                  }
                </td>
                <td>{{ o.salespersonName }}</td>
                <td
                  class="nowrap"
                  [attr.aria-label]="(o.stars ?? 0) + ' stars'"
                >
                  {{ stars(o.stars) }}
                </td>
                <td>
                  <trishul-status-badge
                    [status]="o.status"
                    [severities]="severity"
                  />
                </td>
                <td>
                  @if (o.ongoingTripBy; as by) {
                    <button
                      type="button"
                      class="live-trip"
                      matTooltip="Show the ongoing trip"
                      (click)="showOngoingTrip(o.id, o.opportunityNo)"
                    >
                      <mat-icon inline>directions_car</mat-icon>{{ by }}
                    </button>
                  } @else {
                    <span class="muted">—</span>
                  }
                </td>
                <td>
                  <a
                    mat-icon-button
                    [routerLink]="[o.id, 'trips']"
                    aria-label="Trip history"
                    matTooltip="Trip history"
                    ><mat-icon>route</mat-icon></a
                  >
                </td>
              </tr>
            } @empty {
              <tr>
                <td colspan="11" class="empty">
                  {{ list.loading() ? 'Loading…' : 'No deals match.' }}
                </td>
              </tr>
            }
          </tbody>
        </table>
      </div>
      <mat-paginator
        [length]="list.total()"
        [pageIndex]="(query().page ?? 1) - 1"
        [pageSize]="query().pageSize ?? 20"
        [pageSizeOptions]="[20, 50, 100]"
        aria-label="Pages of deals"
        (page)="onPage($event)"
      />
    </div>
  `,
})
export class OpportunityListPage {
  private readonly api = inject(ApiClient);
  private readonly dialog = inject(MatDialog);

  /** Show the trip(s) running now for the deal. */
  protected showOngoingTrip(opportunityId: number, dealNo: string): void {
    this.dialog.open(SalesOngoingTripDialog, {
      data: { opportunityId, label: 'Deal ' + dealNo },
      width: '32rem',
      maxWidth: '95vw',
    });
  }
  protected readonly statuses = OPPORTUNITY_STATUSES;
  protected readonly severity = OPPORTUNITY_STATUS;
  protected readonly money = rupees;
  protected readonly stars = starsText;
  protected readonly options = toSignal(inject(PresalesLookups).options(), {
    initialValue: NO_PRESALES_OPTIONS,
  });
  protected readonly query = signal<ListOpportunities$Params>({
    page: 1,
    pageSize: 20,
  });
  protected readonly list = pagedList(this.query, (q) =>
    this.api.call(listOpportunities, q),
  );
  protected readonly search$ = new Subject<string>();

  constructor() {
    this.search$
      .pipe(debounceTime(350), distinctUntilChanged(), takeUntilDestroyed())
      .subscribe((search) => this.update({ search: search.trim() || null }));
  }

  protected update(change: Partial<ListOpportunities$Params>): void {
    this.query.update((q) => ({ ...q, ...change, page: change.page ?? 1 }));
  }

  protected onPage(event: PageEvent): void {
    this.update({ page: event.pageIndex + 1, pageSize: event.pageSize });
  }
}
