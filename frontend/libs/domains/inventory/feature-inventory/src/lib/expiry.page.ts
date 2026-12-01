import { DatePipe, DecimalPipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  inject,
  signal,
} from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatPaginator, PageEvent } from '@angular/material/paginator';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { RouterLink } from '@angular/router';
import {
  ApiClient,
  ListStock$Params,
  StockRow,
  listStock,
} from '@trishul/core-api';
import { PageHeader } from '@trishul/shared-ui';
import { InventoryLookups } from '@trishul/inventory-data-access';

/** Batches of batch-tracked items expiring soon or already expired, earliest first, with what they hold. */
@Component({
  selector: 'trishul-expiry-page',
  imports: [
    DatePipe,
    DecimalPipe,
    RouterLink,
    MatFormField,
    MatLabel,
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
      title="Expiry report"
      subtitle="Batches expiring soon or already expired. Expired stock can't be sold or issued: scrap it with an adjustment"
    />
    <div class="filters">
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Expiring within</mat-label>
        <mat-select
          [value]="query().expiringWithinDays"
          (valueChange)="update({ expiringWithinDays: $event })"
        >
          @for (days of [0, 30, 60, 90, 180, 365]; track days) {
            <mat-option [value]="days">{{
              days === 0 ? 'Expired or due today' : days + ' days'
            }}</mat-option>
          }
        </mat-select>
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
              <th>Batch</th>
              <th>Expiry</th>
              <th>Location</th>
              <th class="num">Qty</th>
              <th class="num">Value</th>
            </tr>
          </thead>
          <tbody>
            @for (r of rows(); track r.lotBalanceId) {
              <tr>
                <td>
                  <a
                    class="name"
                    [routerLink]="['/inventory/items', r.itemId]"
                    >{{ r.itemCode }}</a
                  >
                  <div class="muted">{{ r.itemDescription }}</div>
                </td>
                <td>
                  {{ r.batchNo ?? '—' }}
                  <div class="muted">{{ r.grnNo }}</div>
                </td>
                <td class="nowrap">
                  {{ r.expiryDate | date: 'dd MMM yyyy' }}
                  <div>
                    <span
                      class="status"
                      [class.rejected]="daysLeft(r) < 0"
                      [class.pending]="daysLeft(r) >= 0 && daysLeft(r) <= 30"
                      >{{
                        daysLeft(r) < 0
                          ? 'Expired ' + -daysLeft(r) + ' days ago'
                          : daysLeft(r) + ' days left'
                      }}</span
                    >
                  </div>
                </td>
                <td>
                  {{ r.branchName }}
                  <div class="muted">
                    {{ r.locationName }}{{ r.binCode ? ' · ' + r.binCode : '' }}
                  </div>
                </td>
                <td class="num">
                  {{ r.qtyOnHand | number: '1.0-3' }} {{ r.uomCode }}
                </td>
                <td class="num">{{ r.value | number: '1.2-2' }}</td>
              </tr>
            } @empty {
              <tr>
                <td colspan="6" class="empty">
                  {{
                    loading() ? 'Loading…' : 'Nothing expires in this period.'
                  }}
                </td>
              </tr>
            }
          </tbody>
        </table>
      </div>
      <mat-paginator
        [length]="total()"
        [pageIndex]="(query().page ?? 1) - 1"
        [pageSize]="query().pageSize"
        [pageSizeOptions]="[50, 100, 200]"
        aria-label="Pages"
        (page)="onPage($event)"
      />
    </div>
  `,
})
export class ExpiryPage {
  private readonly api = inject(ApiClient);
  private readonly lookups = inject(InventoryLookups);

  protected readonly branches = toSignal(this.lookups.branches(), {
    initialValue: [],
  });
  protected readonly query = signal<ListStock$Params>({
    expiringWithinDays: 90,
    sort: 'expiryDate',
    page: 1,
    pageSize: 50,
  });
  protected readonly rows = signal<StockRow[]>([]);
  protected readonly total = signal(0);
  protected readonly loading = signal(false);

  constructor() {
    queueMicrotask(() => this.load());
  }

  protected update(change: Partial<ListStock$Params>): void {
    this.query.update((q) => ({ ...q, ...change, page: change.page ?? 1 }));
    this.load();
  }

  protected onPage(event: PageEvent): void {
    this.update({ page: event.pageIndex + 1, pageSize: event.pageSize });
  }

  /** Days from today to the expiry date: negative once expired. */
  protected daysLeft(row: StockRow): number {
    if (!row.expiryDate) return 0;
    const [y, m, d] = row.expiryDate.split('-').map(Number);
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    return Math.round(
      (new Date(y, m - 1, d).getTime() - today.getTime()) / 86_400_000,
    );
  }

  private load(): void {
    this.loading.set(true);
    this.api.call(listStock, this.query()).subscribe({
      next: (page) => {
        this.rows.set(page.items);
        this.total.set(page.total);
        this.loading.set(false);
      },
      error: () => this.loading.set(false),
    });
  }
}
