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
import { toSignal } from '@angular/core/rxjs-interop';
import { MatButton } from '@angular/material/button';
import { MatCheckbox } from '@angular/material/checkbox';
import { MatDialog } from '@angular/material/dialog';
import { MatFormField, MatHint, MatLabel } from '@angular/material/form-field';
import { MatInput } from '@angular/material/input';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { Router, RouterLink } from '@angular/router';
import {
  ApiClient,
  CustomerCreditNoteLineIn,
  ReturnableInvoice,
  RackOut,
  ReturnableLine,
  createCustomerCreditNote,
  getReturnable,
  listReturnReasons,
} from '@trishul/core-api';
import {
  InventoryLookups,
  RackField,
  locationLabel,
  n0,
} from '@trishul/inventory-data-access';
import { PageHeader, confirmAction } from '@trishul/shared-ui';
import { EMPTY, catchError, filter, finalize, of, switchMap } from 'rxjs';
import { rupees } from './sales.shared';

type NoteType = 'Sales return' | 'Price adjustment' | 'Discount';

/** What the user enters for one invoice line. */
interface Entry {
  line: ReturnableLine;
  qty: ReturnType<typeof signal<number>>;
  price: ReturnType<typeof signal<number>>;
  locationId: ReturnType<typeof signal<number | null>>;
  /** Sales return of a stock item: the rack it goes into, among the location's racks. */
  binId: ReturnType<typeof signal<number | null>>;
  racks: ReturnType<typeof signal<RackOut[]>>;
  serials: ReturnType<typeof signal<Set<number>>>;
}

/**
 * A credit note against one invoice (?invoiceId=). A sales return brings goods back into stock in the batches
 * they were sold from; a price adjustment or discount only credits value. GST follows the invoice line.
 */
@Component({
  selector: 'trishul-credit-note-form-page',
  imports: [
    DatePipe,
    DecimalPipe,
    RouterLink,
    MatButton,
    MatCheckbox,
    MatFormField,
    MatLabel,
    MatHint,
    MatInput,
    MatSelect,
    MatOption,
    MatProgressBar,
    PageHeader,
    RackField,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: '../../../../inventory/data-access/src/lib/inventory.scss',
  template: `
    @if (invoice(); as inv) {
      <trishul-page-header
        [title]="'Credit note against ' + inv.invoiceNo"
        [subtitle]="
          inv.customerName +
          ' · invoiced ' +
          (inv.invoiceDate | date: 'dd MMM yyyy')
        "
      />
      <section class="card">
        <div class="form-grid">
          <mat-form-field appearance="outline">
            <mat-label>Type</mat-label>
            <mat-select [value]="noteType()" (valueChange)="setType($event)">
              <mat-option value="Sales return"
                >Sales return (goods back)</mat-option
              >
              <mat-option value="Price adjustment">Price adjustment</mat-option>
              <mat-option value="Discount">Discount</mat-option>
            </mat-select>
            <mat-hint>{{
              isReturn()
                ? 'Goods go back into stock in the batches they were sold from'
                : 'Value only: no goods move'
            }}</mat-hint>
          </mat-form-field>
          <mat-form-field appearance="outline">
            <mat-label>Reason</mat-label>
            <mat-select
              [value]="reasonId()"
              (valueChange)="reasonId.set($event)"
            >
              <mat-option [value]="null">—</mat-option>
              @for (r of reasons(); track r.id) {
                <mat-option [value]="r.id">{{ r.label }}</mat-option>
              }
            </mat-select>
          </mat-form-field>
          <mat-form-field appearance="outline" class="wide">
            <mat-label>Remarks</mat-label>
            <input
              matInput
              maxlength="300"
              [value]="remarks()"
              (input)="remarks.set($any($event.target).value)"
            />
          </mat-form-field>
        </div>
      </section>

      <section class="card">
        <h2>{{ isReturn() ? 'What comes back' : 'What is credited' }}</h2>
        <p class="muted">Leave the quantity at 0 for lines not credited.</p>
        <div class="lines">
          @for (
            e of entries();
            track e.line.salesInvoiceLineId;
            let i = $index
          ) {
            <div class="line credit-line">
              <span class="index">{{ i + 1 }}</span>
              <div>
                <span class="name">{{
                  e.line.itemCode ?? e.line.description
                }}</span>
                <div class="muted">
                  {{ e.line.description }} · invoiced
                  {{ e.line.quantity | number: '1.0-3' }} at
                  {{ e.line.unitPrice | number: '1.2-2' }} +
                  {{ e.line.gstPct }}% GST
                </div>
                <div class="muted">
                  @if (isReturn()) {
                    {{ e.line.qtyReturnable | number: '1.0-3' }} can still come
                    back ·
                  }
                  {{ money(e.line.valueCreditable) }} can still be credited
                </div>
              </div>
              @if (e.line.serials.length && isReturn()) {
                <div class="serial-ticks">
                  @for (s of e.line.serials; track s.id) {
                    <mat-checkbox
                      [checked]="e.serials().has(s.id)"
                      (change)="tick(e, s.id, $event.checked)"
                      >{{ s.serialNo }}</mat-checkbox
                    >
                  }
                </div>
              } @else {
                <mat-form-field appearance="outline" subscriptSizing="dynamic">
                  <mat-label>Quantity</mat-label>
                  <input
                    matInput
                    type="number"
                    min="0"
                    [max]="maxQty(e.line)"
                    [value]="e.qty()"
                    (input)="e.qty.set(+$any($event.target).value)"
                  />
                </mat-form-field>
              }
              <mat-form-field appearance="outline" subscriptSizing="dynamic">
                <mat-label
                  >{{
                    isReturn() ? 'Price / unit' : 'Credit / unit'
                  }}
                  (₹)</mat-label
                >
                <input
                  matInput
                  type="number"
                  min="0"
                  [max]="n0(e.line.unitPrice)"
                  [value]="e.price()"
                  (input)="e.price.set(+$any($event.target).value)"
                />
              </mat-form-field>
              @if (isReturn() && e.line.isStock) {
                <mat-form-field appearance="outline" subscriptSizing="dynamic">
                  <mat-label>Back into</mat-label>
                  <mat-select
                    [value]="e.locationId()"
                    (valueChange)="setLocation(e, $event)"
                  >
                    @for (l of locations(); track l.id) {
                      <mat-option [value]="l.id">{{ label(l) }}</mat-option>
                    }
                  </mat-select>
                  <mat-hint
                    >A damaged-goods location keeps it out of sale</mat-hint
                  >
                </mat-form-field>
                <trishul-rack-field
                  [(value)]="e.binId"
                  [racks]="e.racks()"
                  [itemId]="e.line.itemId"
                  [locationId]="e.locationId()"
                />
              }
            </div>
          }
        </div>
      </section>

      <div class="form-actions">
        <span class="summary">
          Taxable {{ money(totals().taxable) }} · GST
          {{ money(totals().tax) }} ·
          <strong>Total {{ money(totals().taxable + totals().tax) }}</strong>
          @if (problem(); as p) {
            <div class="negative">{{ p }}</div>
          }
        </span>
        <a mat-button [routerLink]="['/sales/invoices', inv.salesInvoiceId]"
          >Cancel</a
        >
        <button
          mat-flat-button
          type="button"
          [disabled]="saving() || !!problem() || totals().taxable <= 0"
          (click)="save(inv)"
        >
          Post credit note
        </button>
      </div>
    } @else {
      <mat-progress-bar mode="indeterminate" />
    }
  `,
  styles: `
    .credit-line {
      grid-template-columns: 2rem minmax(14rem, 1fr) 9rem 10rem 14rem 12rem;
    }
    .serial-ticks {
      display: flex;
      flex-wrap: wrap;
      gap: 0 0.75rem;
      align-items: center;
    }
  `,
})
export class CreditNoteFormPage {
  private readonly api = inject(ApiClient);
  private readonly router = inject(Router);
  private readonly dialog = inject(MatDialog);
  private readonly lookups = inject(InventoryLookups);

  /** ?invoiceId=… */
  readonly invoiceId = input<string>();

  protected readonly n0 = n0;
  protected readonly label = locationLabel;
  protected readonly money = rupees;
  protected readonly invoice = signal<ReturnableInvoice | null>(null);
  protected readonly entries = signal<Entry[]>([]);
  protected readonly noteType = signal<NoteType>('Sales return');
  protected readonly reasonId = signal<number | null>(null);
  protected readonly remarks = signal('');
  protected readonly saving = signal(false);
  protected readonly isReturn = computed(
    () => this.noteType() === 'Sales return',
  );
  protected readonly reasons = toSignal(
    this.api.call(listReturnReasons).pipe(catchError(() => of([]))),
    { initialValue: [] },
  );
  protected readonly locations = toSignal(
    this.lookups.locations().pipe(catchError(() => of([]))),
    { initialValue: [] },
  );

  protected readonly totals = computed(() => {
    let taxable = 0;
    let tax = 0;
    for (const e of this.entries()) {
      const value = Math.round(this.qty(e) * e.price() * 100) / 100;
      taxable += value;
      tax += Math.round(value * n0(e.line.gstPct)) / 100;
    }
    return { taxable, tax };
  });

  /** The first thing that stops the note being posted, if any. */
  protected readonly problem = computed(() => {
    for (const e of this.entries()) {
      const qty = this.qty(e);
      if (!qty) continue;
      const name = e.line.itemCode ?? e.line.description;
      if (qty > this.maxQty(e.line))
        return `${name}: more than can be credited.`;
      if (e.price() > n0(e.line.unitPrice))
        return `${name}: above the invoiced price.`;
      if (qty * e.price() > n0(e.line.valueCreditable) + 0.005)
        return `${name}: more value than is left to credit.`;
      if (this.isReturn() && e.line.isStock && !e.locationId())
        return `${name}: say where it goes back into stock.`;
    }
    return null;
  });

  constructor() {
    effect(() => {
      const id = Number(this.invoiceId());
      if (!id) return;
      untracked(() =>
        this.api
          .call(getReturnable, { invoiceId: id })
          .pipe(catchError(() => EMPTY))
          .subscribe((inv) => this.load(inv)),
      );
    });
  }

  private load(inv: ReturnableInvoice): void {
    this.invoice.set(inv);
    const entries: Entry[] = inv.lines.map((line) => ({
      line,
      qty: signal(0),
      price: signal(n0(line.unitPrice)),
      locationId: signal(inv.locationId ?? null),
      binId: signal<number | null>(null),
      racks: signal<RackOut[]>([]),
      serials: signal(new Set<number>()),
    }));
    this.entries.set(entries);
    for (const e of entries) this.loadRacks(e);
  }

  /** The location the goods go back into: its racks replace the old ones, and no rack stays chosen. */
  protected setLocation(e: Entry, locationId: number | null): void {
    e.locationId.set(locationId);
    e.binId.set(null);
    this.loadRacks(e);
  }

  private loadRacks(e: Entry): void {
    e.racks.set([]);
    if (!e.line.isStock) return;
    this.lookups
      .putAwayRacks(e.locationId())
      .pipe(catchError(() => of([] as RackOut[])))
      .subscribe((racks) => e.racks.set(racks));
  }

  protected setType(type: NoteType): void {
    this.noteType.set(type);
    // A return defaults to the invoiced price; a price adjustment or discount starts from nothing.
    for (const e of this.entries())
      e.price.set(type === 'Sales return' ? n0(e.line.unitPrice) : 0);
  }

  protected maxQty(line: ReturnableLine): number {
    return this.isReturn() ? n0(line.qtyReturnable) : n0(line.quantity);
  }

  private qty(e: Entry): number {
    return e.line.serials.length && this.isReturn()
      ? e.serials().size
      : e.qty();
  }

  protected tick(e: Entry, id: number, checked: boolean): void {
    const next = new Set(e.serials());
    if (checked) next.add(id);
    else next.delete(id);
    e.serials.set(next);
  }

  protected save(inv: ReturnableInvoice): void {
    if (this.problem() || this.saving()) return;
    const lines: CustomerCreditNoteLineIn[] = this.entries()
      .filter((e) => this.qty(e) > 0)
      .map((e) => ({
        salesInvoiceLineId: e.line.salesInvoiceLineId,
        quantity: this.qty(e),
        unitPrice: e.price(),
        locationId: this.isReturn() && e.line.isStock ? e.locationId() : null,
        binId: this.isReturn() && e.line.isStock ? e.binId() : null,
        serialIds:
          this.isReturn() && e.line.serials.length ? [...e.serials()] : null,
      }));
    if (!lines.length) return;
    const total = this.totals().taxable + this.totals().tax;
    confirmAction(this.dialog, {
      title: `Post this ${this.noteType().toLowerCase()} credit note?`,
      message: `${this.money(total)} is credited to ${inv.customerName} and set against ${inv.invoiceNo}.${
        this.isReturn() ? ' The goods go back into stock now.' : ''
      } A posted credit note can't be edited.`,
      confirmText: 'Post credit note',
    })
      .pipe(
        filter(Boolean),
        switchMap(() => {
          this.saving.set(true);
          return this.api
            .call(createCustomerCreditNote, {
              body: {
                salesInvoiceId: inv.salesInvoiceId,
                noteType: this.noteType(),
                reasonId: this.reasonId(),
                remarks: this.remarks().trim() || null,
                lines,
              },
            })
            .pipe(
              finalize(() => this.saving.set(false)),
              catchError(() => EMPTY),
            );
        }),
      )
      .subscribe(
        (note) => void this.router.navigate(['/sales/credit-notes', note.id]),
      );
  }
}
