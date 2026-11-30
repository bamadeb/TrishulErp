import { DatePipe, DecimalPipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  effect,
  inject,
  signal,
  untracked,
} from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { FormControl, ReactiveFormsModule } from '@angular/forms';
import { MatButton } from '@angular/material/button';
import {
  MatAutocomplete,
  MatAutocompleteTrigger,
} from '@angular/material/autocomplete';
import { MatDialog } from '@angular/material/dialog';
import { MatFormField, MatHint, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatPaginator, PageEvent } from '@angular/material/paginator';
import { MatOption, MatSelect } from '@angular/material/select';
import {
  ApiClient,
  ItemListItem,
  LocationAvailability,
  ReservationOut,
  ReservationOwner,
  createReservation,
  listItemAvailability,
  listReservationOwners,
  listReservations,
  releaseReservation,
} from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import {
  INV_RESERVATION_MANAGE,
  InventoryLookups,
  ItemPicker,
  locationLabel,
  n0,
  pagedList,
} from '@trishul/inventory-data-access';
import { PageHeader, confirmAction } from '@trishul/shared-ui';
import {
  EMPTY,
  Subject,
  catchError,
  debounceTime,
  finalize,
  of,
  switchMap,
} from 'rxjs';

type Shown = 'Active' | 'Expired' | 'Consumed' | 'Released';

/** Stock held for a sales order or service call: reserve free stock, see what is held, release it. */
@Component({
  selector: 'trishul-reservations-page',
  imports: [
    DatePipe,
    DecimalPipe,
    ReactiveFormsModule,
    MatButton,
    MatAutocomplete,
    MatAutocompleteTrigger,
    MatFormField,
    MatHint,
    MatLabel,
    MatIcon,
    MatInput,
    MatPaginator,
    MatSelect,
    MatOption,
    ItemPicker,
    PageHeader,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: '../../../data-access/src/lib/inventory.scss',
  styles: `
    .grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(14rem, 1fr));
      gap: 0.75rem;
      align-items: start;
    }
    .bar {
      display: flex;
      flex-wrap: wrap;
      gap: 0.75rem;
      align-items: center;
      margin-bottom: 0.75rem;
    }
    .bar mat-form-field {
      width: 14rem;
    }
    .status.Active {
      color: var(--mat-sys-primary);
      font-weight: 500;
    }
    .status.Expired {
      color: var(--mat-sys-error);
    }
    .status.Released,
    .status.Consumed {
      color: var(--mat-sys-on-surface-variant);
    }
    table.avail {
      margin-top: 0.75rem;
    }
  `,
  template: `
    <trishul-page-header
      title="Stock reservations"
      subtitle="Hold free stock for a sales order or service call; nobody else can sell, issue or transfer it"
    />

    @if (canReserve) {
      <section class="card">
        <h2>Reserve stock</h2>
        <div class="grid">
          <trishul-item-picker [formControl]="item" />
          <mat-form-field appearance="outline" subscriptSizing="dynamic">
            <mat-label>For (order or call number)</mat-label>
            <input
              matInput
              [value]="ownerText()"
              (input)="onOwnerType($any($event.target).value)"
              [matAutocomplete]="owners"
              autocomplete="off"
            />
            <mat-autocomplete
              #owners="matAutocomplete"
              (optionSelected)="pickOwner($event.option.value)"
            >
              @for (o of ownerOptions(); track o.reservedForType + o.id) {
                <mat-option [value]="o">
                  {{ o.reservedForType === 'Sales order' ? 'Order' : 'Call' }}
                  <strong>{{ o.number }}</strong> · {{ o.customerName }} ·
                  {{ o.status }}
                </mat-option>
              }
            </mat-autocomplete>
            @if (owner(); as o) {
              <mat-hint
                >{{ o.reservedForType }} · {{ o.customerName }}</mat-hint
              >
            }
          </mat-form-field>
          <mat-form-field appearance="outline" subscriptSizing="dynamic">
            <mat-label>Location</mat-label>
            <mat-select
              [value]="locationId()"
              (valueChange)="locationId.set($event)"
            >
              @for (l of locations(); track l.id) {
                <mat-option [value]="l.id">{{ label(l) }}</mat-option>
              }
            </mat-select>
            @if (freeAt(); as a) {
              <mat-hint>{{ a.qtyFree | number: '1.0-3' }} free here</mat-hint>
            }
          </mat-form-field>
          <mat-form-field appearance="outline" subscriptSizing="dynamic">
            <mat-label>Quantity</mat-label>
            <input
              matInput
              type="number"
              min="0"
              [value]="quantity()"
              (input)="quantity.set($any($event.target).value)"
            />
          </mat-form-field>
          <mat-form-field appearance="outline" subscriptSizing="dynamic">
            <mat-label>Hold until (optional)</mat-label>
            <input
              matInput
              type="datetime-local"
              [value]="until()"
              (input)="until.set($any($event.target).value)"
            />
          </mat-form-field>
          <mat-form-field appearance="outline" subscriptSizing="dynamic">
            <mat-label>Remarks</mat-label>
            <input
              matInput
              maxlength="300"
              [value]="remarks()"
              (input)="remarks.set($any($event.target).value)"
            />
          </mat-form-field>
        </div>
        <p>
          <button
            mat-flat-button
            type="button"
            [disabled]="!canSave() || busy()"
            (click)="save()"
          >
            <mat-icon>bookmark_add</mat-icon>Reserve
          </button>
        </p>
        @if (availability().length) {
          <table class="plain avail">
            <thead>
              <tr>
                <th>Location</th>
                <th class="num">On hand</th>
                <th class="num">In blocked bins</th>
                <th class="num">Reserved</th>
                <th class="num">Free</th>
              </tr>
            </thead>
            <tbody>
              @for (a of availability(); track a.locationId) {
                <tr>
                  <td>{{ a.branchName }} · {{ a.locationName }}</td>
                  <td class="num">{{ a.qtyOnHand | number: '1.0-3' }}</td>
                  <td class="num">{{ a.qtyBlocked | number: '1.0-3' }}</td>
                  <td class="num">{{ a.qtyReserved | number: '1.0-3' }}</td>
                  <td class="num">
                    <strong>{{ a.qtyFree | number: '1.0-3' }}</strong>
                  </td>
                </tr>
              }
            </tbody>
          </table>
        }
      </section>
    }

    <section class="card">
      <div class="bar">
        <mat-form-field appearance="outline" subscriptSizing="dynamic">
          <mat-label>Status</mat-label>
          <mat-select
            [value]="status()"
            (valueChange)="status.set($event); page.set(1)"
          >
            <mat-option [value]="null">All</mat-option>
            @for (s of statuses; track s) {
              <mat-option [value]="s">{{ s }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline" subscriptSizing="dynamic">
          <mat-label>Search</mat-label>
          <input
            matInput
            placeholder="Item, order or call"
            (input)="search$.next($any($event.target).value)"
          />
        </mat-form-field>
      </div>
      <div class="table-wrap">
        <table class="plain">
          <thead>
            <tr>
              <th>Item</th>
              <th>Location</th>
              <th>For</th>
              <th class="num">Reserved</th>
              <th class="num">Used</th>
              <th class="num">Left</th>
              <th>Until</th>
              <th>Status</th>
              <th>By</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            @for (r of list.items(); track r.id) {
              <tr>
                <td>
                  <strong>{{ r.itemCode }}</strong>
                  <div class="muted">{{ r.itemDescription }}</div>
                </td>
                <td>{{ r.branchName }} · {{ r.locationName }}</td>
                <td>
                  {{ r.orderNo ?? r.callNo }}
                  <div class="muted">{{ r.customerName }}</div>
                </td>
                <td class="num">
                  {{ r.quantity | number: '1.0-3' }} {{ r.uomCode }}
                </td>
                <td class="num">{{ r.qtyConsumed | number: '1.0-3' }}</td>
                <td class="num">{{ r.qtyRemaining | number: '1.0-3' }}</td>
                <td>{{ r.reservedUntil | date: 'dd MMM yyyy HH:mm' }}</td>
                <td>
                  <span class="status" [class]="r.status">{{ r.status }}</span>
                  @if (r.releaseReason) {
                    <div class="muted">{{ r.releaseReason }}</div>
                  }
                </td>
                <td>
                  {{ r.reservedBy }}
                  <div class="muted">{{ r.createdAt | date: 'dd MMM' }}</div>
                </td>
                <td>
                  @if (
                    canReserve &&
                    (r.status === 'Active' || r.status === 'Expired')
                  ) {
                    <button mat-button type="button" (click)="release(r)">
                      Release
                    </button>
                  }
                </td>
              </tr>
            } @empty {
              <tr>
                <td colspan="10" class="empty">
                  {{ list.loading() ? 'Loading…' : 'No reservations.' }}
                </td>
              </tr>
            }
          </tbody>
        </table>
      </div>
      <mat-paginator
        [length]="list.total()"
        [pageIndex]="page() - 1"
        [pageSize]="20"
        [hidePageSize]="true"
        (page)="onPage($event)"
      />
    </section>
  `,
})
export class ReservationsPage {
  private readonly api = inject(ApiClient);
  private readonly dialog = inject(MatDialog);
  private readonly lookups = inject(InventoryLookups);
  protected readonly canReserve = inject(AuthStore).hasPermission(
    INV_RESERVATION_MANAGE,
  );
  protected readonly label = locationLabel;
  protected readonly statuses: Shown[] = [
    'Active',
    'Expired',
    'Consumed',
    'Released',
  ];
  protected readonly locations = toSignal(this.lookups.locations(), {
    initialValue: [],
  });

  // new reservation
  protected readonly item = new FormControl<ItemListItem | null>(null);
  private readonly itemValue = toSignal(this.item.valueChanges, {
    initialValue: null,
  });
  protected readonly ownerText = signal('');
  protected readonly ownerOptions = signal<ReservationOwner[]>([]);
  protected readonly owner = signal<ReservationOwner | null>(null);
  private readonly owner$ = new Subject<string>();
  protected readonly locationId = signal<number | null>(null);
  protected readonly quantity = signal('');
  protected readonly until = signal('');
  protected readonly remarks = signal('');
  protected readonly availability = signal<LocationAvailability[]>([]);
  protected readonly busy = signal(false);

  // list
  protected readonly status = signal<Shown | null>('Active');
  protected readonly searchText = signal<string | null>(null);
  protected readonly page = signal(1);
  protected readonly search$ = new Subject<string>();
  private readonly query = signal({ page: 1 } as {
    page: number;
    status: Shown | null;
    search: string | null;
  });
  protected readonly list = pagedList(this.query, (q) =>
    this.api.call(listReservations, { ...q, pageSize: 20 }),
  );

  constructor() {
    effect(() => {
      const q = {
        page: this.page(),
        status: this.status(),
        search: this.searchText(),
      };
      untracked(() => this.query.set(q));
    });
    this.search$.pipe(debounceTime(300)).subscribe((text) => {
      this.searchText.set(text.trim() || null);
      this.page.set(1);
    });
    this.owner$
      .pipe(
        debounceTime(250),
        switchMap((text) =>
          this.api
            .call(listReservationOwners, { search: text || null })
            .pipe(catchError(() => of([] as ReservationOwner[]))),
        ),
      )
      .subscribe((options) => this.ownerOptions.set(options));
    effect(() => {
      const item = this.itemValue();
      untracked(() => this.loadAvailability(item?.id ?? null));
    });
  }

  protected freeAt(): LocationAvailability | undefined {
    return this.availability().find((a) => a.locationId === this.locationId());
  }

  protected onOwnerType(text: string): void {
    this.ownerText.set(text);
    this.owner.set(null);
    this.owner$.next(text.trim());
  }

  protected pickOwner(owner: ReservationOwner): void {
    this.owner.set(owner);
    this.ownerText.set(owner.number);
  }

  protected canSave(): boolean {
    return (
      !!this.itemValue() &&
      !!this.owner() &&
      !!this.locationId() &&
      n0(this.quantity()) > 0
    );
  }

  protected save(): void {
    const item = this.itemValue();
    const owner = this.owner();
    const locationId = this.locationId();
    if (!item || !owner || !locationId) return;
    const forOrder = owner.reservedForType === 'Sales order';
    this.busy.set(true);
    this.api
      .call(createReservation, {
        body: {
          itemId: item.id,
          locationId,
          quantity: this.quantity(),
          reservedForType: owner.reservedForType,
          salesOrderId: forOrder ? owner.id : null,
          serviceCallId: forOrder ? null : owner.id,
          reservedUntil: this.until()
            ? new Date(this.until()).toISOString()
            : null,
          remarks: this.remarks().trim() || null,
        },
      })
      .pipe(
        finalize(() => this.busy.set(false)),
        catchError(() => EMPTY),
      )
      .subscribe(() => {
        this.quantity.set('');
        this.remarks.set('');
        this.list.reload();
        this.loadAvailability(item.id);
      });
  }

  protected release(row: ReservationOut): void {
    confirmAction(this.dialog, {
      title: 'Release reservation',
      message: `Give ${n0(row.qtyRemaining)} ${row.uomCode} of ${row.itemCode} back to free stock?`,
      confirmText: 'Release',
    })
      .pipe(
        switchMap((yes) =>
          yes
            ? this.api.call(releaseReservation, {
                reservationId: row.id,
                body: { reason: 'Released by hand' },
              })
            : EMPTY,
        ),
        catchError(() => EMPTY),
      )
      .subscribe(() => {
        this.list.reload();
        this.loadAvailability(this.itemValue()?.id ?? null);
      });
  }

  protected onPage(event: PageEvent): void {
    this.page.set(event.pageIndex + 1);
  }

  private loadAvailability(itemId: number | null): void {
    this.availability.set([]);
    if (!itemId) return;
    this.api
      .call(listItemAvailability, { itemId })
      .pipe(catchError(() => of([] as LocationAvailability[])))
      .subscribe((rows) => this.availability.set(rows));
  }
}
