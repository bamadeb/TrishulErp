import { DecimalPipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  signal,
  untracked,
} from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { MatButton } from '@angular/material/button';
import { MatCheckbox } from '@angular/material/checkbox';
import { MatFormField, MatHint, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatPaginator, PageEvent } from '@angular/material/paginator';
import { MatOption, MatSelect } from '@angular/material/select';
import { Router } from '@angular/router';
import {
  ApiClient,
  ReorderRow,
  createReorderOrder,
  listReorder,
} from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import {
  InventoryLookups,
  PUR_PO_MANAGE,
  locationLabel,
  n0,
  pagedList,
} from '@trishul/inventory-data-access';
import { PageHeader } from '@trishul/shared-ui';
import { EMPTY, Subject, catchError, debounceTime, finalize } from 'rxjs';

/** Items at or below their reorder level, and a draft purchase order for the ones picked. */
@Component({
  selector: 'trishul-reorder-page',
  imports: [
    DecimalPipe,
    MatButton,
    MatCheckbox,
    MatFormField,
    MatHint,
    MatLabel,
    MatIcon,
    MatInput,
    MatPaginator,
    MatSelect,
    MatOption,
    PageHeader,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: '../../../data-access/src/lib/inventory.scss',
  styles: `
    .bar {
      display: flex;
      flex-wrap: wrap;
      gap: 0.75rem;
      align-items: center;
      margin-bottom: 0.75rem;
    }
    .bar mat-form-field {
      width: 16rem;
    }
    input.qty {
      width: 6rem;
      text-align: right;
    }
  `,
  template: `
    <trishul-page-header
      title="Reorder"
      subtitle="Items whose available stock (on hand less reserved) plus open purchase orders is at or below the reorder level"
    />

    <section class="card">
      <div class="bar">
        <mat-form-field appearance="outline" subscriptSizing="dynamic">
          <mat-label>Branch</mat-label>
          <mat-select
            [value]="branchId()"
            (valueChange)="branchId.set($event); page.set(1)"
          >
            <mat-option [value]="null">All my branches</mat-option>
            @for (b of branches(); track b.id) {
              <mat-option [value]="b.id">{{ b.name }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline" subscriptSizing="dynamic">
          <mat-label>Search</mat-label>
          <input
            matInput
            placeholder="Item code or description"
            (input)="search$.next($any($event.target).value)"
          />
        </mat-form-field>
      </div>
      <div class="table-wrap">
        <table class="plain">
          <thead>
            <tr>
              @if (canOrder) {
                <th></th>
              }
              <th>Item</th>
              <th class="num">Level</th>
              <th class="num">On hand</th>
              <th class="num">Reserved</th>
              <th class="num">Available</th>
              <th class="num">On order</th>
              <th>Last supplier</th>
              <th class="num">Order qty</th>
            </tr>
          </thead>
          <tbody>
            @for (r of list.items(); track r.itemId) {
              <tr>
                @if (canOrder) {
                  <td>
                    <mat-checkbox
                      [checked]="picked().has(r.itemId)"
                      (change)="toggle(r, $event.checked)"
                      [aria-label]="'Order ' + r.itemCode"
                    />
                  </td>
                }
                <td>
                  <strong>{{ r.itemCode }}</strong>
                  <div class="muted">{{ r.itemDescription }}</div>
                </td>
                <td class="num">{{ r.reorderLevel | number: '1.0-3' }}</td>
                <td class="num">{{ r.qtyOnHand | number: '1.0-3' }}</td>
                <td class="num">{{ r.qtyReserved | number: '1.0-3' }}</td>
                <td class="num negative">
                  {{ r.qtyAvailable | number: '1.0-3' }}
                </td>
                <td class="num">{{ r.qtyOnOrder | number: '1.0-3' }}</td>
                <td>
                  {{ r.lastSupplierName ?? '' }}
                  @if (r.lastCost) {
                    <div class="muted">
                      ₹ {{ r.lastCost | number: '1.2-2' }}
                    </div>
                  }
                </td>
                <td class="num">
                  <input
                    class="qty"
                    type="number"
                    min="0"
                    [value]="qty(r)"
                    (input)="setQty(r, $any($event.target).value)"
                  />
                  {{ r.uomCode }}
                </td>
              </tr>
            } @empty {
              <tr>
                <td colspan="9" class="empty">
                  {{
                    list.loading()
                      ? 'Loading…'
                      : 'Nothing to reorder: every item with a reorder level is above it.'
                  }}
                </td>
              </tr>
            }
          </tbody>
        </table>
      </div>
      <mat-paginator
        [length]="list.total()"
        [pageIndex]="page() - 1"
        [pageSize]="50"
        [hidePageSize]="true"
        (page)="onPage($event)"
      />
    </section>

    @if (canOrder) {
      <section class="card">
        <h2>Draft purchase order ({{ picked().size }} items)</h2>
        <div class="bar">
          <mat-form-field appearance="outline" subscriptSizing="dynamic">
            <mat-label>Supplier</mat-label>
            <mat-select
              [value]="supplierId()"
              (valueChange)="supplierId.set($event)"
            >
              @for (s of suppliers(); track s.id) {
                <mat-option [value]="s.id">{{ s.name }}</mat-option>
              }
            </mat-select>
            @if (suggestedSupplier(); as name) {
              <mat-hint>Last bought from {{ name }}</mat-hint>
            }
          </mat-form-field>
          <mat-form-field appearance="outline" subscriptSizing="dynamic">
            <mat-label>Deliver to</mat-label>
            <mat-select
              [value]="locationId()"
              (valueChange)="locationId.set($event)"
            >
              @for (l of locations(); track l.id) {
                <mat-option [value]="l.id">{{ label(l) }}</mat-option>
              }
            </mat-select>
          </mat-form-field>
          <button
            mat-flat-button
            type="button"
            [disabled]="!canCreate() || busy()"
            (click)="createOrder()"
          >
            <mat-icon>shopping_cart</mat-icon>Create draft PO
          </button>
        </div>
        <p class="muted">
          Prices default to each item's last purchase cost; review them on the
          order before submitting it.
        </p>
      </section>
    }
  `,
})
export class ReorderPage {
  private readonly api = inject(ApiClient);
  private readonly router = inject(Router);
  private readonly lookups = inject(InventoryLookups);
  protected readonly canOrder = inject(AuthStore).hasPermission(PUR_PO_MANAGE);
  protected readonly label = locationLabel;
  protected readonly branches = toSignal(this.lookups.branches(), {
    initialValue: [],
  });
  protected readonly locations = toSignal(this.lookups.locations(), {
    initialValue: [],
  });
  protected readonly suppliers = toSignal(this.lookups.suppliers(), {
    initialValue: [],
  });

  protected readonly branchId = signal<number | null>(null);
  protected readonly searchText = signal<string | null>(null);
  protected readonly page = signal(1);
  protected readonly search$ = new Subject<string>();
  private readonly query = signal({
    page: 1,
    branchId: null as number | null,
    search: null as string | null,
  });
  protected readonly list = pagedList(this.query, (q) =>
    this.api.call(listReorder, { ...q, pageSize: 50 }),
  );

  /** Picked items and the quantity to order of each. */
  protected readonly picked = signal(new Map<number, ReorderRow>());
  private readonly quantities = signal(new Map<number, string>());
  protected readonly supplierId = signal<number | null>(null);
  protected readonly locationId = signal<number | null>(null);
  protected readonly busy = signal(false);
  protected readonly suggestedSupplier = computed(() => {
    const names = [...this.picked().values()]
      .map((r) => r.lastSupplierName)
      .filter((n): n is string => !!n);
    return names[0] ?? null;
  });

  constructor() {
    effect(() => {
      const q = {
        page: this.page(),
        branchId: this.branchId(),
        search: this.searchText(),
      };
      untracked(() => this.query.set(q));
    });
    this.search$.pipe(debounceTime(300)).subscribe((text) => {
      this.searchText.set(text.trim() || null);
      this.page.set(1);
    });
  }

  protected qty(row: ReorderRow): string {
    return this.quantities().get(row.itemId) ?? String(n0(row.suggestedQty));
  }

  protected setQty(row: ReorderRow, value: string): void {
    this.quantities.update((m) => new Map(m).set(row.itemId, value));
  }

  protected toggle(row: ReorderRow, on: boolean): void {
    this.picked.update((m) => {
      const next = new Map(m);
      if (on) next.set(row.itemId, row);
      else next.delete(row.itemId);
      return next;
    });
    if (on && !this.supplierId() && row.lastSupplierId) {
      this.supplierId.set(row.lastSupplierId);
    }
  }

  protected canCreate(): boolean {
    return (
      this.picked().size > 0 &&
      !!this.supplierId() &&
      !!this.locationId() &&
      [...this.picked().values()].every((r) => n0(this.qty(r)) > 0)
    );
  }

  protected createOrder(): void {
    const supplierId = this.supplierId();
    const locationId = this.locationId();
    if (!supplierId || !locationId || !this.canCreate()) return;
    this.busy.set(true);
    this.api
      .call(createReorderOrder, {
        body: {
          supplierId,
          deliveryLocationId: locationId,
          lines: [...this.picked().values()].map((r) => ({
            itemId: r.itemId,
            quantity: this.qty(r),
          })),
        },
      })
      .pipe(
        finalize(() => this.busy.set(false)),
        catchError(() => EMPTY),
      )
      .subscribe(
        (order) =>
          void this.router.navigate([
            '/purchases/orders',
            order.purchaseOrderId,
          ]),
      );
  }

  protected onPage(event: PageEvent): void {
    this.page.set(event.pageIndex + 1);
  }
}
