import { DatePipe, DecimalPipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  signal,
} from '@angular/core';
import { takeUntilDestroyed, toSignal } from '@angular/core/rxjs-interop';
import { MatButton } from '@angular/material/button';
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
  GetItemSalesReport$Params,
  GetPurchasesReport$Params,
  ItemSalesReport,
  PurchasesReport,
  getItemSalesReport,
  getPurchasesReport,
} from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import { PageHeader } from '@trishul/shared-ui';
import { Subject, debounceTime, distinctUntilChanged } from 'rxjs';
import {
  INV_COUNT_APPROVE,
  INV_COUNT_MANAGE,
  INV_PLANNING_PERMISSIONS,
  INV_STOCK_USER_PERMISSIONS,
  INV_STOCK_VIEW,
  InventoryLookups,
  isoDate,
} from '@trishul/inventory-data-access';

interface ReportLink {
  title: string;
  description: string;
  route: string;
  icon: string;
  permissions: readonly string[];
}

/** The inventory reports, grouped; each shows only to users who may open it. */
const SECTIONS: { title: string; reports: ReportLink[] }[] = [
  {
    title: 'Stock and value',
    reports: [
      { title: 'Stock valuation', icon: 'account_balance_wallet', route: '/inventory/valuation',
        description: 'Quantity and value of every item as on any date, at the batches\' actual cost.',
        permissions: [INV_STOCK_VIEW] },
      { title: 'Stock summary (costed movement)', icon: 'summarize', route: '/inventory/stock-summary',
        description: 'Opening, received, issued, transfers and closing for a period, in quantity and value.',
        permissions: [INV_STOCK_VIEW] },
      { title: 'Stock by batch', icon: 'inventory', route: '/inventory/stock',
        description: 'What is on hand now, batch by batch, with GRN date, rack and cost.',
        permissions: INV_STOCK_USER_PERMISSIONS },
      { title: 'Rack-wise stock', icon: 'grid_view', route: '/inventory/bin-stock',
        description: 'Stock by location, rack and bin, with value and oldest GRN date.',
        permissions: INV_STOCK_USER_PERMISSIONS },
      { title: 'Item status', icon: 'manage_search', route: '/inventory/item-status',
        description: "One item's stock per branch, on order, in transit, demand and age.",
        permissions: INV_STOCK_USER_PERMISSIONS },
    ],
  },
  {
    title: 'Movements',
    reports: [
      { title: 'Movement register', icon: 'receipt', route: '/inventory/movements',
        description: 'Every stock movement of every item, with batch, cost and document.',
        permissions: [INV_STOCK_VIEW] },
      { title: 'Transfers', icon: 'swap_horiz', route: '/inventory/transfers',
        description: 'Transfers between branches, warehouses and racks, and what is in transit.',
        permissions: INV_STOCK_USER_PERMISSIONS },
      { title: 'Adjustments', icon: 'tune', route: '/inventory/adjustments',
        description: 'Stock written up or down, with reasons and approvals.',
        permissions: INV_STOCK_USER_PERMISSIONS },
    ],
  },
  {
    title: 'Sales and purchases',
    reports: [
      { title: 'Item sales', icon: 'point_of_sale', route: '/inventory/reports/item-sales',
        description: 'Sold, returned, net sales, cost and margin by item or customer.',
        permissions: [INV_STOCK_VIEW] },
      { title: 'Purchases (GRN valuation)', icon: 'local_shipping', route: '/inventory/reports/purchases',
        description: 'Goods received by item, supplier or GRN, at price and at landed cost.',
        permissions: [INV_STOCK_VIEW] },
    ],
  },
  {
    title: 'Age, planning and checks',
    reports: [
      { title: 'Item age (ageing)', icon: 'hourglass_bottom', route: '/inventory/ageing',
        description: 'Stock in 0-30 to 180+ day buckets from each batch\'s GRN date.',
        permissions: [INV_STOCK_VIEW] },
      { title: 'Expiry report', icon: 'event_busy', route: '/inventory/expiry',
        description: 'Batches expiring soon or already expired.',
        permissions: INV_STOCK_USER_PERMISSIONS },
      { title: 'Reorder (planning)', icon: 'add_shopping_cart', route: '/inventory/reorder',
        description: 'Items at or below their reorder level, with open orders and reservations.',
        permissions: INV_PLANNING_PERMISSIONS },
      { title: 'Movement analysis', icon: 'speed', route: '/inventory/movement',
        description: 'Fast, slow and non-moving items over 12 months.',
        permissions: INV_PLANNING_PERMISSIONS },
      { title: 'Stock check sheets', icon: 'fact_check', route: '/inventory/stock-counts',
        description: 'Physical count sheets per location or rack, differences and posting.',
        permissions: [INV_COUNT_MANAGE, INV_COUNT_APPROVE, INV_STOCK_VIEW] },
    ],
  },
]; // prettier-ignore

/** All inventory reports in one place. */
@Component({
  selector: 'trishul-inventory-reports-page',
  imports: [RouterLink, MatIcon, PageHeader],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: '../../../data-access/src/lib/inventory.scss',
  template: `
    <trishul-page-header
      title="Inventory reports"
      subtitle="Stock, value, movements, sales, purchases, age and planning"
    />
    @for (section of sections; track section.title) {
      <section class="card">
        <h2>{{ section.title }}</h2>
        <div class="report-links">
          @for (r of section.reports; track r.route) {
            <a class="report-link" [routerLink]="r.route">
              <mat-icon>{{ r.icon }}</mat-icon>
              <span>
                <strong>{{ r.title }}</strong>
                <span class="muted">{{ r.description }}</span>
              </span>
            </a>
          }
        </div>
      </section>
    }
  `,
  styles: `
    .report-links {
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(18rem, 1fr));
      gap: 0.5rem;
    }
    .report-link {
      display: flex;
      gap: 0.75rem;
      align-items: flex-start;
      padding: 0.75rem;
      border-radius: 0.5rem;
      color: inherit;
      text-decoration: none;
      border: 1px solid var(--mat-sys-outline-variant);
    }
    .report-link:hover {
      background: var(--mat-sys-surface-container);
    }
    .report-link span {
      display: flex;
      flex-direction: column;
      gap: 0.15rem;
    }
  `,
})
export class InventoryReportsPage {
  private readonly auth = inject(AuthStore);
  protected readonly sections = SECTIONS.map((s) => ({
    ...s,
    reports: s.reports.filter((r) => this.auth.hasAnyPermission(r.permissions)),
  })).filter((s) => s.reports.length);
}

function monthStart(): string {
  const day = new Date();
  day.setDate(1);
  return isoDate(day);
}

/** Item sales for a period: sold, returned, net sales, cost and margin, by item or customer. */
@Component({
  selector: 'trishul-item-sales-report-page',
  imports: [
    DecimalPipe,
    RouterLink,
    MatButton,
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
      title="Item sales"
      subtitle="Invoices in the period less credit notes (returns, price adjustments, discounts); cost at the batches' cost"
    >
      <a mat-stroked-button routerLink="/inventory/reports"
        ><mat-icon>arrow_back</mat-icon>Reports</a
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
          placeholder="Item or customer"
          aria-label="Search"
          (input)="search$.next($any($event.target).value)"
        />
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>From</mat-label>
        <input
          matInput
          type="date"
          [value]="query().fromDate"
          (change)="update({ fromDate: $any($event.target).value || null })"
        />
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>To</mat-label>
        <input
          matInput
          type="date"
          [value]="query().toDate"
          (change)="update({ toDate: $any($event.target).value || null })"
        />
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Branch</mat-label>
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
        <mat-label>By</mat-label>
        <mat-select
          [value]="query().groupBy"
          (valueChange)="update({ groupBy: $event })"
        >
          <mat-option value="item">Item</mat-option>
          <mat-option value="customer">Customer</mat-option>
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
        <table class="plain wide">
          <thead>
            <tr>
              <th>
                {{ query().groupBy === 'customer' ? 'Customer' : 'Item' }}
              </th>
              <th class="num">Sold</th>
              <th class="num">Returned</th>
              <th class="num">Net qty</th>
              <th class="num">Net sales (₹)</th>
              <th class="num">Cost (₹)</th>
              <th class="num">Margin (₹)</th>
              <th class="num">Margin %</th>
            </tr>
          </thead>
          <tbody>
            @if (report(); as r) {
              @for (row of r.rows; track row.key) {
                <tr>
                  <td>
                    @if (query().groupBy === 'item') {
                      <a
                        class="name"
                        [routerLink]="['/inventory/items', row.key]"
                        >{{ row.code }}</a
                      >
                    } @else {
                      <span class="name">{{ row.code }}</span>
                    }
                    <div class="muted">{{ row.name }}</div>
                  </td>
                  <td class="num">{{ row.qtySold | number: '1.0-3' }}</td>
                  <td class="num">{{ row.qtyReturned | number: '1.0-3' }}</td>
                  <td class="num">
                    {{ row.netQty | number: '1.0-3' }} {{ row.uomCode ?? '' }}
                  </td>
                  <td class="num">
                    {{ row.netSales | number: '1.2-2' }}
                    @if (+row.creditedValue) {
                      <div class="muted">
                        after {{ row.creditedValue | number: '1.2-2' }} credited
                      </div>
                    }
                  </td>
                  <td class="num">{{ row.cost | number: '1.2-2' }}</td>
                  <td class="num" [class.negative]="+row.margin < 0">
                    {{ row.margin | number: '1.2-2' }}
                  </td>
                  <td class="num">
                    {{
                      row.marginPct !== null
                        ? (row.marginPct | number: '1.1-1') + '%'
                        : '—'
                    }}
                  </td>
                </tr>
              } @empty {
                <tr>
                  <td colspan="8" class="empty">
                    {{ loading() ? 'Loading…' : 'No sales in this period.' }}
                  </td>
                </tr>
              }
              @if (r.rows.length) {
                <tr class="totals">
                  <td>
                    <strong>Total ({{ r.total }})</strong>
                  </td>
                  <td colspan="3"></td>
                  <td class="num">
                    <strong>{{ r.totals.netSales | number: '1.2-2' }}</strong>
                  </td>
                  <td class="num">{{ r.totals.cost | number: '1.2-2' }}</td>
                  <td class="num">
                    <strong>{{ r.totals.margin | number: '1.2-2' }}</strong>
                  </td>
                  <td class="num">
                    {{
                      r.totals.marginPct !== null
                        ? (r.totals.marginPct | number: '1.1-1') + '%'
                        : '—'
                    }}
                  </td>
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
  `,
})
export class ItemSalesReportPage {
  private readonly api = inject(ApiClient);
  private readonly lookups = inject(InventoryLookups);
  protected readonly branches = toSignal(this.lookups.branches(), {
    initialValue: [],
  });
  protected readonly query = signal<GetItemSalesReport$Params>({
    fromDate: monthStart(),
    toDate: isoDate(new Date()),
    groupBy: 'item',
    page: 1,
    pageSize: 50,
  });
  protected readonly report = signal<ItemSalesReport | null>(null);
  protected readonly loading = signal(false);
  protected readonly search$ = new Subject<string>();

  constructor() {
    this.search$
      .pipe(debounceTime(350), distinctUntilChanged(), takeUntilDestroyed())
      .subscribe((search) => this.update({ search: search.trim() || null }));
    queueMicrotask(() => this.load());
  }

  protected update(change: Partial<GetItemSalesReport$Params>): void {
    this.query.update((q) => ({ ...q, ...change, page: change.page ?? 1 }));
    this.load();
  }

  protected onPage(event: PageEvent): void {
    this.update({ page: event.pageIndex + 1, pageSize: event.pageSize });
  }

  private load(): void {
    this.loading.set(true);
    this.api.call(getItemSalesReport, this.query()).subscribe({
      next: (r) => {
        this.report.set(r);
        this.loading.set(false);
      },
      error: () => this.loading.set(false),
    });
  }
}

/** Goods received in a period (GRN valuation / purchasing): by item, supplier or GRN, at price and landed cost. */
@Component({
  selector: 'trishul-purchases-report-page',
  imports: [
    DatePipe,
    DecimalPipe,
    RouterLink,
    MatButton,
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
      title="Purchases (GRN valuation)"
      subtitle="Goods accepted on GRNs in the period, at the supplier's price and at landed cost (with freight and charges)"
    >
      <a mat-stroked-button routerLink="/inventory/reports"
        ><mat-icon>arrow_back</mat-icon>Reports</a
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
          placeholder="Item or supplier"
          aria-label="Search"
          (input)="search$.next($any($event.target).value)"
        />
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>From</mat-label>
        <input
          matInput
          type="date"
          [value]="query().fromDate"
          (change)="update({ fromDate: $any($event.target).value || null })"
        />
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>To</mat-label>
        <input
          matInput
          type="date"
          [value]="query().toDate"
          (change)="update({ toDate: $any($event.target).value || null })"
        />
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Branch</mat-label>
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
        <mat-label>By</mat-label>
        <mat-select
          [value]="query().groupBy"
          (valueChange)="update({ groupBy: $event })"
        >
          <mat-option value="item">Item</mat-option>
          <mat-option value="supplier">Supplier</mat-option>
          <mat-option value="grn">GRN (transaction)</mat-option>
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
        <table class="plain wide">
          <thead>
            <tr>
              <th>{{ heading() }}</th>
              <th class="num">Lines</th>
              <th class="num">Accepted</th>
              <th class="num">Rejected</th>
              <th class="num">Value (₹)</th>
              <th class="num">Charges (₹)</th>
              <th class="num">Landed value (₹)</th>
            </tr>
          </thead>
          <tbody>
            @if (report(); as r) {
              @for (row of r.rows; track row.key) {
                <tr>
                  <td>
                    @switch (query().groupBy) {
                      @case ('grn') {
                        <a
                          class="name"
                          [routerLink]="['/purchases/grns', row.key]"
                          >{{ row.code }}</a
                        >
                        <div class="muted">
                          {{ row.date | date: 'dd MMM yyyy' }} · {{ row.name }}
                        </div>
                      }
                      @case ('item') {
                        <a
                          class="name"
                          [routerLink]="['/inventory/items', row.key]"
                          >{{ row.code }}</a
                        >
                        <div class="muted">{{ row.name }}</div>
                      }
                      @default {
                        <span class="name">{{ row.code }}</span>
                        <div class="muted">{{ row.name }}</div>
                      }
                    }
                  </td>
                  <td class="num">{{ row.lines }}</td>
                  <td class="num">
                    {{ row.qtyAccepted | number: '1.0-3' }}
                    {{ query().groupBy === 'item' ? (row.context ?? '') : '' }}
                  </td>
                  <td class="num">
                    {{
                      +row.qtyRejected
                        ? (row.qtyRejected | number: '1.0-3')
                        : '—'
                    }}
                  </td>
                  <td class="num">{{ row.value | number: '1.2-2' }}</td>
                  <td class="num">{{ row.charges | number: '1.2-2' }}</td>
                  <td class="num">{{ row.landedValue | number: '1.2-2' }}</td>
                </tr>
              } @empty {
                <tr>
                  <td colspan="7" class="empty">
                    {{
                      loading()
                        ? 'Loading…'
                        : 'Nothing received in this period.'
                    }}
                  </td>
                </tr>
              }
              @if (r.rows.length) {
                <tr class="totals">
                  <td>
                    <strong>Total ({{ r.total }})</strong>
                  </td>
                  <td colspan="3"></td>
                  <td class="num">
                    <strong>{{ r.totals.value | number: '1.2-2' }}</strong>
                  </td>
                  <td class="num">{{ r.totals.charges | number: '1.2-2' }}</td>
                  <td class="num">
                    <strong>{{
                      r.totals.landedValue | number: '1.2-2'
                    }}</strong>
                  </td>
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
  `,
})
export class PurchasesReportPage {
  private readonly api = inject(ApiClient);
  private readonly lookups = inject(InventoryLookups);
  protected readonly branches = toSignal(this.lookups.branches(), {
    initialValue: [],
  });
  protected readonly query = signal<GetPurchasesReport$Params>({
    fromDate: monthStart(),
    toDate: isoDate(new Date()),
    groupBy: 'item',
    page: 1,
    pageSize: 50,
  });
  protected readonly heading = computed(
    () =>
      ({ item: 'Item', supplier: 'Supplier', grn: 'GRN' })[
        this.query().groupBy ?? 'item'
      ],
  );
  protected readonly report = signal<PurchasesReport | null>(null);
  protected readonly loading = signal(false);
  protected readonly search$ = new Subject<string>();

  constructor() {
    this.search$
      .pipe(debounceTime(350), distinctUntilChanged(), takeUntilDestroyed())
      .subscribe((search) => this.update({ search: search.trim() || null }));
    queueMicrotask(() => this.load());
  }

  protected update(change: Partial<GetPurchasesReport$Params>): void {
    this.query.update((q) => ({ ...q, ...change, page: change.page ?? 1 }));
    this.load();
  }

  protected onPage(event: PageEvent): void {
    this.update({ page: event.pageIndex + 1, pageSize: event.pageSize });
  }

  private load(): void {
    this.loading.set(true);
    this.api.call(getPurchasesReport, this.query()).subscribe({
      next: (r) => {
        this.report.set(r);
        this.loading.set(false);
      },
      error: () => this.loading.set(false),
    });
  }
}
