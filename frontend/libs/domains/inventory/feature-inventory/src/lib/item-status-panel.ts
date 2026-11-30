import { DatePipe, DecimalPipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  signal,
  untracked,
} from '@angular/core';
import { MatSlideToggle } from '@angular/material/slide-toggle';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatTooltip } from '@angular/material/tooltip';
import { RouterLink } from '@angular/router';
import {
  ApiClient,
  ItemStatus,
  ItemStatusBranch,
  getItemStatus,
} from '@trishul/core-api';
import { ageClass, ageText, n0 } from '@trishul/inventory-data-access';
import { EMPTY, catchError, finalize } from 'rxjs';

/**
 * One item across the user's branches: on hand, on order, in transit, demand and the age of its stock.
 * Demand (sales orders and part requests) has no warehouse location, so it is shown per branch.
 */
@Component({
  selector: 'trishul-item-status-panel',
  imports: [
    DatePipe,
    DecimalPipe,
    RouterLink,
    MatSlideToggle,
    MatProgressBar,
    MatTooltip,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: '../../../data-access/src/lib/inventory.scss',
  styles: `
    .headline {
      margin: 0 0 12px;
    }
    .toolbar {
      display: flex;
      justify-content: flex-end;
      margin-bottom: 8px;
    }
    tr.branch td {
      font-weight: 600;
      background: var(--mat-sys-surface-container);
    }
    tr.location td:first-child {
      padding-left: 24px;
    }
    h3 {
      margin: 20px 0 8px;
    }
  `,
  template: `
    @if (loading()) {
      <div class="progress"><mat-progress-bar mode="indeterminate" /></div>
    }
    @if (status(); as s) {
      <p class="headline">
        @if (s.firstReceivedDate) {
          Item total age: <strong>{{ s.totalAgeDays }} days</strong>
          <span class="muted">
            (first received {{ s.firstReceivedDate | date: 'dd MMM yyyy' }},
            {{ ageText(s.firstReceivedDate) }})</span
          >
        } @else {
          <span class="muted">Never received at your locations.</span>
        }
      </p>

      <div class="tiles">
        <div class="tile">
          <div class="value" [class.negative]="s.belowReorder">
            {{ s.qtyOnHand | number: '1.0-3' }}
          </div>
          <div class="label">
            On hand ({{ s.uomCode }}){{
              s.belowReorder ? ' · below reorder' : ''
            }}
          </div>
        </div>
        <div class="tile">
          <div class="value" [class.negative]="n0(s.available) < 0">
            {{ s.available | number: '1.0-3' }}
          </div>
          <div class="label">Available (on hand − demand)</div>
        </div>
        <div class="tile">
          <div class="value">{{ s.demand | number: '1.0-3' }}</div>
          <div class="label">Demand</div>
        </div>
        <div class="tile">
          <div class="value">{{ s.onOrder | number: '1.0-3' }}</div>
          <div class="label">On order</div>
        </div>
        <div class="tile">
          <div class="value">{{ s.inTransit | number: '1.0-3' }}</div>
          <div class="label">In transit</div>
        </div>
        @if (s.value !== null) {
          <div class="tile">
            <div class="value">₹{{ s.value | number: '1.0-0' }}</div>
            <div class="label">Value at GRN cost</div>
          </div>
        }
        <div class="tile">
          <div class="value">
            {{
              s.reorderLevel !== null ? (s.reorderLevel | number: '1.0-3') : '—'
            }}
          </div>
          <div class="label">
            Reorder level{{
              s.reorderQty ? ' (order ' + s.reorderQty + ')' : ''
            }}
          </div>
        </div>
      </div>

      <div class="toolbar">
        <mat-slide-toggle
          [checked]="showAll()"
          (change)="showAll.set($event.checked)"
          >Show locations with nothing</mat-slide-toggle
        >
      </div>
      <div class="table-card">
        <div class="table-scroll">
          <table class="plain wide">
            <thead>
              <tr>
                <th>Branch / location</th>
                <th class="num">On hand</th>
                <th class="num" matTooltip="Minimum set on the home bin">
                  Min
                </th>
                <th class="num">Demand</th>
                <th class="num">Available</th>
                <th class="num">On order</th>
                <th class="num">In transit</th>
                <th>Oldest stock</th>
                <th>Last in</th>
                <th>Last out</th>
                @if (s.value !== null) {
                  <th class="num">Value</th>
                }
              </tr>
            </thead>
            <tbody>
              @for (b of branches(); track b.branchId) {
                <tr class="branch">
                  <td>
                    {{ b.branchName }}
                    <span class="muted"
                      >{{ b.branchType
                      }}{{
                        b.suppliedFrom
                          ? ' · supplied from ' + b.suppliedFrom
                          : ''
                      }}</span
                    >
                  </td>
                  <td class="num">{{ b.qtyOnHand | number: '1.0-3' }}</td>
                  <td></td>
                  <td class="num">{{ b.demand | number: '1.0-3' }}</td>
                  <td class="num" [class.negative]="n0(b.available) < 0">
                    {{ b.available | number: '1.0-3' }}
                  </td>
                  <td class="num">{{ b.onOrder | number: '1.0-3' }}</td>
                  <td class="num">{{ b.inTransit | number: '1.0-3' }}</td>
                  <td></td>
                  <td></td>
                  <td></td>
                  @if (s.value !== null) {
                    <td class="num">{{ b.value | number: '1.2-2' }}</td>
                  }
                </tr>
                @for (l of b.locations; track l.locationId) {
                  @if (showAll() || hasActivity(l)) {
                    <tr class="location">
                      <td>
                        {{ l.locationName }}
                        <span class="muted">{{ l.locationCode }}</span>
                      </td>
                      <td
                        class="num"
                        [class.negative]="
                          l.minQty !== null && n0(l.qtyOnHand) < n0(l.minQty)
                        "
                      >
                        {{ l.qtyOnHand | number: '1.0-3' }}
                      </td>
                      <td class="num">
                        {{
                          l.minQty !== null ? (l.minQty | number: '1.0-3') : '—'
                        }}
                      </td>
                      <td></td>
                      <td></td>
                      <td class="num">{{ l.onOrder | number: '1.0-3' }}</td>
                      <td class="num">{{ l.inTransit | number: '1.0-3' }}</td>
                      <td class="nowrap">
                        @if (l.oldestGrnDate && l.oldestAgeDays !== null) {
                          <span [class]="'age ' + ageClass(l.oldestAgeDays)"
                            >{{ l.oldestAgeDays }} days</span
                          >
                          <div class="muted">
                            {{ l.oldestGrnDate | date: 'dd MMM yyyy' }}
                          </div>
                        } @else {
                          —
                        }
                      </td>
                      <td class="nowrap">
                        {{
                          l.lastInAt ? (l.lastInAt | date: 'dd MMM yyyy') : '—'
                        }}
                      </td>
                      <td class="nowrap">
                        {{
                          l.lastOutAt
                            ? (l.lastOutAt | date: 'dd MMM yyyy')
                            : '—'
                        }}
                      </td>
                      @if (s.value !== null) {
                        <td class="num">{{ l.value | number: '1.2-2' }}</td>
                      }
                    </tr>
                  }
                }
              } @empty {
                <tr>
                  <td colspan="11" class="empty">
                    No stock locations in your branches.
                  </td>
                </tr>
              }
            </tbody>
          </table>
        </div>
      </div>

      <h3>Demand ({{ s.demandLines.length }})</h3>
      <div class="table-card">
        <div class="table-scroll">
          <table class="plain wide">
            <thead>
              <tr>
                <th>For</th>
                <th>Document</th>
                <th>Date</th>
                <th>Branch</th>
                <th>Customer</th>
                <th>Status</th>
                <th class="num">Still needed</th>
              </tr>
            </thead>
            <tbody>
              @for (
                d of s.demandLines;
                track d.source + d.documentId + d.status
              ) {
                <tr>
                  <td>{{ d.source }}</td>
                  <td>
                    <a [routerLink]="demandLink(d.source, d.documentId)">{{
                      d.documentNo
                    }}</a>
                  </td>
                  <td class="nowrap">
                    {{ d.documentDate | date: 'dd MMM yyyy' }}
                  </td>
                  <td>{{ d.branchName }}</td>
                  <td>{{ d.customerName ?? '—' }}</td>
                  <td>{{ d.status }}</td>
                  <td class="num">{{ d.quantity | number: '1.0-3' }}</td>
                </tr>
              } @empty {
                <tr>
                  <td colspan="7" class="empty">
                    No open sales orders or part requests for this item.
                  </td>
                </tr>
              }
            </tbody>
          </table>
        </div>
      </div>

      <h3>On order ({{ s.onOrderLines.length }})</h3>
      <div class="table-card">
        <div class="table-scroll">
          <table class="plain wide">
            <thead>
              <tr>
                <th>PO</th>
                <th>PO date</th>
                <th>Expected</th>
                <th>Supplier</th>
                <th>Deliver to</th>
                <th>Status</th>
                <th class="num">Still to come</th>
              </tr>
            </thead>
            <tbody>
              @for (o of s.onOrderLines; track o.purchaseOrderId) {
                <tr>
                  <td>
                    <a
                      [routerLink]="['/purchases/orders', o.purchaseOrderId]"
                      >{{ o.poNo }}</a
                    >
                  </td>
                  <td class="nowrap">{{ o.poDate | date: 'dd MMM yyyy' }}</td>
                  <td class="nowrap">
                    {{
                      o.expectedDate
                        ? (o.expectedDate | date: 'dd MMM yyyy')
                        : '—'
                    }}
                  </td>
                  <td>{{ o.supplierName }}</td>
                  <td>{{ o.locationName }}</td>
                  <td>{{ o.status }}</td>
                  <td class="num">{{ o.quantity | number: '1.0-3' }}</td>
                </tr>
              } @empty {
                <tr>
                  <td colspan="7" class="empty">No open purchase orders.</td>
                </tr>
              }
            </tbody>
          </table>
        </div>
      </div>
    }
  `,
})
export class ItemStatusPanel {
  private readonly api = inject(ApiClient);

  readonly itemId = input.required<number>();

  protected readonly ageClass = ageClass;
  protected readonly ageText = ageText;
  protected readonly n0 = n0;
  protected readonly status = signal<ItemStatus | null>(null);
  protected readonly loading = signal(false);
  protected readonly showAll = signal(false);

  /** Branches with nothing at all are left out unless "show all" is on. */
  protected readonly branches = computed(() => {
    const rows = this.status()?.branches ?? [];
    return this.showAll() ? rows : rows.filter((b) => this.branchActive(b));
  });

  constructor() {
    effect(() => {
      const id = this.itemId();
      untracked(() => this.load(id));
    });
  }

  /** Reload, e.g. after stock was moved elsewhere on the page. */
  reload(): void {
    this.load(this.itemId());
  }

  private load(id: number): void {
    this.loading.set(true);
    this.api
      .call(getItemStatus, { itemId: id })
      .pipe(
        finalize(() => this.loading.set(false)),
        catchError(() => EMPTY),
      )
      .subscribe((s) => this.status.set(s));
  }

  protected hasActivity(l: {
    qtyOnHand: string;
    onOrder: string;
    inTransit: string;
  }): boolean {
    return (
      n0(l.qtyOnHand) !== 0 || n0(l.onOrder) !== 0 || n0(l.inTransit) !== 0
    );
  }

  private branchActive(b: ItemStatusBranch): boolean {
    return n0(b.demand) !== 0 || b.locations.some((l) => this.hasActivity(l));
  }

  protected demandLink(source: string, id: number): unknown[] {
    return source === 'Sales order'
      ? ['/sales/orders', id]
      : ['/service/calls', id];
  }
}
