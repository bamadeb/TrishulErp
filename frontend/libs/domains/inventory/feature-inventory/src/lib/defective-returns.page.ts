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
import { MatFormField, MatHint, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatPaginator, PageEvent } from '@angular/material/paginator';
import { MatOption, MatSelect } from '@angular/material/select';
import {
  ApiClient,
  DefectiveOut,
  ItemListItem,
  SerialOut,
  createDefectiveReturn,
  decideDefectiveReturn,
  listDefectiveReturns,
  listSerials,
} from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import {
  INV_DEFECTIVE_MANAGE,
  InventoryLookups,
  ItemPicker,
  locationLabel,
  n0,
  pagedList,
} from '@trishul/inventory-data-access';
import { PageHeader } from '@trishul/shared-ui';
import { EMPTY, Subject, catchError, debounceTime, finalize, of } from 'rxjs';

type Disposition = 'Pending' | 'Return to OEM' | 'Scrap' | 'Repair';

/** Faulty parts received back from the field, kept apart from saleable stock until someone decides. */
@Component({
  selector: 'trishul-defective-returns-page',
  imports: [
    DatePipe,
    DecimalPipe,
    ReactiveFormsModule,
    MatButton,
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
    .decide {
      display: flex;
      gap: 0.5rem;
      align-items: center;
      flex-wrap: wrap;
    }
    .decide mat-form-field {
      width: 10rem;
    }
    .Pending {
      color: var(--mat-sys-error);
      font-weight: 500;
    }
  `,
  template: `
    <trishul-page-header
      title="Defective returns"
      subtitle="Faulty parts received back from the field; they stay out of saleable stock until you decide what happens to them"
    />

    @if (canManage) {
      <section class="card">
        <h2>Receive a defective part</h2>
        <div class="grid">
          <trishul-item-picker [formControl]="item" [stockOnly]="false" />
          <mat-form-field appearance="outline" subscriptSizing="dynamic">
            <mat-label>Received at</mat-label>
            <mat-select
              [value]="locationId()"
              (valueChange)="locationId.set($event)"
            >
              @for (l of locations(); track l.id) {
                <mat-option [value]="l.id">{{ label(l) }}</mat-option>
              }
            </mat-select>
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
          @if (serials().length) {
            <mat-form-field appearance="outline" subscriptSizing="dynamic">
              <mat-label>Serial number</mat-label>
              <mat-select
                [value]="serialId()"
                (valueChange)="serialId.set($event); quantity.set('1')"
              >
                <mat-option [value]="null">—</mat-option>
                @for (s of serials(); track s.id) {
                  <mat-option [value]="s.id"
                    >{{ s.serialNo }} · {{ s.status }}</mat-option
                  >
                }
              </mat-select>
              <mat-hint>Units that went out (issued or sold)</mat-hint>
            </mat-form-field>
          }
          <mat-form-field appearance="outline" subscriptSizing="dynamic">
            <mat-label>Fault</mat-label>
            <input
              matInput
              maxlength="300"
              [value]="fault()"
              (input)="fault.set($any($event.target).value)"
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
            (click)="receive()"
          >
            <mat-icon>assignment_return</mat-icon>Receive
          </button>
        </p>
      </section>
    }

    <section class="card">
      <div class="bar">
        <mat-form-field appearance="outline" subscriptSizing="dynamic">
          <mat-label>Decision</mat-label>
          <mat-select
            [value]="filter()"
            (valueChange)="filter.set($event); page.set(1)"
          >
            <mat-option [value]="null">All</mat-option>
            @for (d of dispositions; track d) {
              <mat-option [value]="d">{{ d }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline" subscriptSizing="dynamic">
          <mat-label>Search</mat-label>
          <input
            matInput
            placeholder="Number, item, call or serial"
            (input)="search$.next($any($event.target).value)"
          />
        </mat-form-field>
      </div>
      <div class="table-wrap">
        <table class="plain">
          <thead>
            <tr>
              <th>Return</th>
              <th>Received</th>
              <th>Item</th>
              <th class="num">Qty</th>
              <th>Call</th>
              <th>Fault</th>
              <th>Decision</th>
            </tr>
          </thead>
          <tbody>
            @for (r of list.items(); track r.id) {
              <tr>
                <td>{{ r.returnNo }}</td>
                <td>
                  {{ r.receivedAt | date: 'dd MMM yyyy' }}
                  <div class="muted">{{ r.receivedLocationName }}</div>
                </td>
                <td>
                  <strong>{{ r.itemCode }}</strong> · {{ r.itemDescription }}
                  @if (r.serialNo) {
                    <div class="muted">S/N {{ r.serialNo }}</div>
                  }
                </td>
                <td class="num">
                  {{ r.quantity | number: '1.0-3' }} {{ r.uomCode }}
                </td>
                <td>{{ r.callNo ?? '' }}</td>
                <td>{{ r.faultDescription ?? '' }}</td>
                <td>
                  @if (r.disposition === 'Pending' && canManage) {
                    <div class="decide">
                      <mat-form-field
                        appearance="outline"
                        subscriptSizing="dynamic"
                      >
                        <mat-label>Decide</mat-label>
                        <mat-select
                          [value]="choice()[r.id] ?? null"
                          (valueChange)="choose(r.id, $event)"
                        >
                          <mat-option value="Return to OEM"
                            >Return to OEM</mat-option
                          >
                          <mat-option value="Repair">Repair</mat-option>
                          <mat-option value="Scrap">Scrap</mat-option>
                        </mat-select>
                      </mat-form-field>
                      <mat-form-field
                        appearance="outline"
                        subscriptSizing="dynamic"
                      >
                        <mat-label>RMA / docket</mat-label>
                        <input
                          matInput
                          maxlength="60"
                          (input)="references[r.id] = $any($event.target).value"
                        />
                      </mat-form-field>
                      <button
                        mat-stroked-button
                        type="button"
                        [disabled]="!choice()[r.id] || busy()"
                        (click)="decide(r)"
                      >
                        Save
                      </button>
                    </div>
                  } @else {
                    <span [class]="r.disposition">{{ r.disposition }}</span>
                    @if (r.dispositionReference) {
                      <div class="muted">{{ r.dispositionReference }}</div>
                    }
                  }
                </td>
              </tr>
            } @empty {
              <tr>
                <td colspan="7" class="empty">
                  {{ list.loading() ? 'Loading…' : 'No defective returns.' }}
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
export class DefectiveReturnsPage {
  private readonly api = inject(ApiClient);
  private readonly lookups = inject(InventoryLookups);
  protected readonly canManage =
    inject(AuthStore).hasPermission(INV_DEFECTIVE_MANAGE);
  protected readonly label = locationLabel;
  protected readonly dispositions: Disposition[] = [
    'Pending',
    'Return to OEM',
    'Repair',
    'Scrap',
  ];
  protected readonly locations = toSignal(this.lookups.locations(), {
    initialValue: [],
  });

  protected readonly item = new FormControl<ItemListItem | null>(null);
  private readonly itemValue = toSignal(this.item.valueChanges, {
    initialValue: null,
  });
  protected readonly locationId = signal<number | null>(null);
  protected readonly quantity = signal('1');
  protected readonly serials = signal<SerialOut[]>([]);
  protected readonly serialId = signal<number | null>(null);
  protected readonly fault = signal('');
  protected readonly remarks = signal('');
  protected readonly busy = signal(false);
  protected readonly choice = signal<Record<number, Disposition>>({});
  protected readonly references: Record<number, string> = {};

  protected readonly filter = signal<Disposition | null>('Pending');
  protected readonly searchText = signal<string | null>(null);
  protected readonly page = signal(1);
  protected readonly search$ = new Subject<string>();
  private readonly query = signal({
    page: 1,
    disposition: 'Pending' as Disposition | null,
    search: null as string | null,
  });
  protected readonly list = pagedList(this.query, (q) =>
    this.api.call(listDefectiveReturns, { ...q, pageSize: 20 }),
  );

  constructor() {
    effect(() => {
      const q = {
        page: this.page(),
        disposition: this.filter(),
        search: this.searchText(),
      };
      untracked(() => this.query.set(q));
    });
    this.search$.pipe(debounceTime(300)).subscribe((text) => {
      this.searchText.set(text.trim() || null);
      this.page.set(1);
    });
    effect(() => {
      const item = this.itemValue();
      untracked(() => {
        this.serials.set([]);
        this.serialId.set(null);
        if (!item?.isSerialized) return;
        this.api
          .call(listSerials, { itemId: item.id, pageSize: 200 })
          .pipe(catchError(() => of({ items: [] as SerialOut[] })))
          .subscribe((page) =>
            this.serials.set(page.items.filter((s) => s.status !== 'In stock')),
          );
      });
    });
  }

  protected canSave(): boolean {
    return !!this.itemValue() && !!this.locationId() && n0(this.quantity()) > 0;
  }

  protected receive(): void {
    const item = this.itemValue();
    const locationId = this.locationId();
    if (!item || !locationId) return;
    this.busy.set(true);
    this.api
      .call(createDefectiveReturn, {
        body: {
          receivedLocationId: locationId,
          itemId: item.id,
          quantity: this.quantity(),
          serialId: this.serialId(),
          faultDescription: this.fault().trim() || null,
          remarks: this.remarks().trim() || null,
        },
      })
      .pipe(
        finalize(() => this.busy.set(false)),
        catchError(() => EMPTY),
      )
      .subscribe(() => {
        this.item.setValue(null);
        this.fault.set('');
        this.remarks.set('');
        this.quantity.set('1');
        this.list.reload();
      });
  }

  protected choose(id: number, value: Disposition): void {
    this.choice.update((c) => ({ ...c, [id]: value }));
  }

  protected decide(row: DefectiveOut): void {
    const disposition = this.choice()[row.id];
    if (!disposition) return;
    this.busy.set(true);
    this.api
      .call(decideDefectiveReturn, {
        returnId: row.id,
        body: {
          disposition,
          reference: this.references[row.id]?.trim() || null,
        },
      })
      .pipe(
        finalize(() => this.busy.set(false)),
        catchError(() => EMPTY),
      )
      .subscribe(() => this.list.reload());
  }

  protected onPage(event: PageEvent): void {
    this.page.set(event.pageIndex + 1);
  }
}
