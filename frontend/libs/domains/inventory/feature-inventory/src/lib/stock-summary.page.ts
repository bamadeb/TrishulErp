import { DecimalPipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  input,
  signal,
} from '@angular/core';
import { takeUntilDestroyed, toSignal } from '@angular/core/rxjs-interop';
import { MatCheckbox } from '@angular/material/checkbox';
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
  GetStockSummary$Params,
  StockSummaryReport,
  getStockSummary,
} from '@trishul/core-api';
import { PageHeader } from '@trishul/shared-ui';
import { Subject, debounceTime, distinctUntilChanged } from 'rxjs';
import { InventoryLookups, isoDate } from '@trishul/inventory-data-access';

export type SummaryMode = 'summary' | 'valuation';

function daysAgo(days: number): string {
  const day = new Date();
  day.setDate(day.getDate() - days);
  return isoDate(day);
}

/**
 * Stock summary for a period (opening, received, issued, transfers, closing) or the stock valuation as on a
 * date (the route's data.mode). Both come from the stock ledger, each movement at its batch's actual cost.
 */
@Component({
  selector: 'trishul-stock-summary-page',
  imports: [
    DecimalPipe,
    RouterLink,
    MatCheckbox,
    MatFormField,
    MatLabel,
    MatPrefix,
    MatIcon,
    MatInput,
    MatSelect,
    MatOption,
    MatPaginator,
    MatProgressBar,
    PageHeader,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: '../../../data-access/src/lib/inventory.scss',
  template: `
    <trishul-page-header
      [title]="isSummary() ? 'Stock summary' : 'Stock valuation'"
      [subtitle]="subtitle()"
    />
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
          placeholder="Item code or description"
          aria-label="Search"
          (input)="search$.next($any($event.target).value)"
        />
      </mat-form-field>
      @if (isSummary()) {
        <mat-form-field appearance="outline" subscriptSizing="dynamic">
          <mat-label>From</mat-label>
          <input
            matInput
            type="date"
            [value]="query().fromDate"
            (change)="update({ fromDate: $any($event.target).value || null })"
          />
        </mat-form-field>
      }
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>{{ isSummary() ? 'To' : 'As on' }}</mat-label>
        <input
          matInput
          type="date"
          [value]="query().toDate"
          (change)="update({ toDate: $any($event.target).value || null })"
        />
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Branch / warehouse</mat-label>
        <mat-select
          [value]="query().branchId ?? null"
          (valueChange)="update({ branchId: $event })"
        >
          <mat-option [value]="null">All</mat-option>
          @for (b of branches(); track b.id) {
            <mat-option [value]="b.id">{{ b.name }}</mat-option>
          }
        </mat-select>
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Show</mat-label>
        <mat-select
          [value]="query().groupBy"
          (valueChange)="update({ groupBy: $event })"
        >
          <mat-option value="item">Items (all locations)</mat-option>
          <mat-option value="location">Items per location</mat-option>
        </mat-select>
      </mat-form-field>
      @if (isSummary()) {
        <mat-checkbox
          [checked]="!!query().withActivityOnly"
          (change)="update({ withActivityOnly: $event.checked })"
          >Moved in the period only</mat-checkbox
        >
      }
    </div>

    <div class="table-card">
      <div class="progress">
        @if (loading()) {
          <mat-progress-bar mode="indeterminate" />
        }
      </div>
      <div class="table-scroll">
        <table class="plain wide">
          <thead>
            <tr>
              <th>Item</th>
              @if (query().groupBy === 'location') {
                <th>Location</th>
              }
              @if (isSummary()) {
                <th class="num">Opening</th>
                <th class="num">Received</th>
                <th class="num">Issued</th>
                <th class="num">Transfers</th>
              }
              <th class="num">{{ isSummary() ? 'Closing' : 'Quantity' }}</th>
              <th class="num">Value (₹)</th>
              @if (!isSummary()) {
                <th class="num">Average cost</th>
              }
            </tr>
          </thead>
          <tbody>
            @if (report(); as r) {
              @for (row of r.rows; track $index) {
                <tr>
                  <td>
                    <a
                      class="name"
                      [routerLink]="['/inventory/items', row.itemId]"
                      >{{ row.itemCode }}</a
                    >
                    <div class="muted">
                      {{ row.itemDescription
                      }}{{ row.categoryName ? ' · ' + row.categoryName : '' }}
                    </div>
                  </td>
                  @if (query().groupBy === 'location') {
                    <td>
                      {{ row.branchName }}
                      <div class="muted">{{ row.locationName }}</div>
                    </td>
                  }
                  @if (isSummary()) {
                    <td class="num">
                      {{ row.openingQty | number: '1.0-3' }}
                      <div class="muted">
                        {{ row.openingValue | number: '1.2-2' }}
                      </div>
                    </td>
                    <td class="num positive">
                      {{ row.inQty | number: '1.0-3' }}
                      <div class="muted">
                        {{ row.inValue | number: '1.2-2' }}
                      </div>
                    </td>
                    <td class="num negative">
                      {{ row.outQty | number: '1.0-3' }}
                      <div class="muted">
                        {{ row.outValue | number: '1.2-2' }}
                      </div>
                    </td>
                    <td class="num">
                      {{ row.transferQty | number: '1.0-3' }}
                      <div class="muted">
                        {{ row.transferValue | number: '1.2-2' }}
                      </div>
                    </td>
                  }
                  <td class="num">
                    <strong>{{ row.closingQty | number: '1.0-3' }}</strong>
                    {{ row.uomCode }}
                  </td>
                  <td class="num">{{ row.closingValue | number: '1.2-2' }}</td>
                  @if (!isSummary()) {
                    <td class="num">
                      {{ average(row.closingValue, row.closingQty) }}
                    </td>
                  }
                </tr>
              } @empty {
                <tr>
                  <td [attr.colspan]="columns()" class="empty">
                    {{ loading() ? 'Loading…' : 'No stock for these filters.' }}
                  </td>
                </tr>
              }
              @if (r.rows.length) {
                <tr class="totals">
                  <td [attr.colspan]="query().groupBy === 'location' ? 2 : 1">
                    <strong>Total ({{ r.total }} rows)</strong>
                  </td>
                  @if (isSummary()) {
                    <td class="num">
                      {{ r.totals.openingValue | number: '1.2-2' }}
                    </td>
                    <td class="num">
                      {{ r.totals.inValue | number: '1.2-2' }}
                    </td>
                    <td class="num">
                      {{ r.totals.outValue | number: '1.2-2' }}
                    </td>
                    <td class="num">
                      {{ r.totals.transferValue | number: '1.2-2' }}
                    </td>
                  }
                  <td class="num"></td>
                  <td class="num">
                    <strong>{{
                      r.totals.closingValue | number: '1.2-2'
                    }}</strong>
                  </td>
                  @if (!isSummary()) {
                    <td></td>
                  }
                </tr>
              }
            }
          </tbody>
        </table>
      </div>
      <mat-paginator
        [length]="report()?.total ?? 0"
        [pageIndex]="(query().page ?? 1) - 1"
        [pageSize]="query().pageSize"
        [pageSizeOptions]="[50, 100, 200]"
        aria-label="Pages"
        (page)="onPage($event)"
      />
    </div>
    @if (isSummary()) {
      <p class="muted">
        Values in each column at the batches' cost; totals are values. Transfers
        between locations and racks net to nil for the company, except stock
        still in transit.
      </p>
    }
  `,
})
export class StockSummaryPage {
  private readonly api = inject(ApiClient);
  private readonly lookups = inject(InventoryLookups);

  /** From the route's data. */
  readonly mode = input.required<SummaryMode>();

  protected readonly isSummary = computed(() => this.mode() === 'summary');
  protected readonly subtitle = computed(() =>
    this.isSummary()
      ? "Opening + received - issued +/- transfers = closing, at each batch's actual cost"
      : "What was in stock on the date and what it was worth, at each batch's actual cost",
  );
  protected readonly branches = toSignal(this.lookups.branches(), {
    initialValue: [],
  });
  protected readonly query = signal<GetStockSummary$Params>({
    toDate: isoDate(new Date()),
    groupBy: 'item',
    page: 1,
    pageSize: 50,
  });
  protected readonly report = signal<StockSummaryReport | null>(null);
  protected readonly loading = signal(false);
  protected readonly search$ = new Subject<string>();
  protected readonly columns = computed(
    () =>
      (this.isSummary() ? 7 : 4) +
      (this.query().groupBy === 'location' ? 1 : 0),
  );

  constructor() {
    this.search$
      .pipe(debounceTime(350), distinctUntilChanged(), takeUntilDestroyed())
      .subscribe((search) => this.update({ search: search.trim() || null }));
    queueMicrotask(() => {
      // A summary starts with the month so far; a valuation is as on today.
      if (this.isSummary()) {
        const first = new Date();
        first.setDate(1);
        this.query.update((q) => ({
          ...q,
          fromDate:
            first.getDate() === new Date().getDate()
              ? daysAgo(30)
              : isoDate(first),
        }));
      }
      this.load();
    });
  }

  protected update(change: Partial<GetStockSummary$Params>): void {
    this.query.update((q) => ({ ...q, ...change, page: change.page ?? 1 }));
    this.load();
  }

  protected onPage(event: PageEvent): void {
    this.update({ page: event.pageIndex + 1, pageSize: event.pageSize });
  }

  protected average(value: string | number, qty: string | number): string {
    const q = Number(qty);
    return q ? (Number(value) / q).toFixed(2) : '—';
  }

  private load(): void {
    this.loading.set(true);
    const q = this.query();
    this.api
      .call(getStockSummary, this.isSummary() ? q : { ...q, fromDate: null })
      .subscribe({
        next: (report) => {
          this.report.set(report);
          this.loading.set(false);
        },
        error: () => this.loading.set(false),
      });
  }
}
