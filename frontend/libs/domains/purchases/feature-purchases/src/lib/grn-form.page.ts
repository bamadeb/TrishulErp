import { DecimalPipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  input,
  signal,
} from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import {
  FormControl,
  FormGroup,
  ReactiveFormsModule,
  Validators,
} from '@angular/forms';
import { MatButton, MatIconButton } from '@angular/material/button';
import { provideNativeDateAdapter } from '@angular/material/core';
import {
  MatDatepicker,
  MatDatepickerInput,
  MatDatepickerToggle,
} from '@angular/material/datepicker';
import { MatDialog } from '@angular/material/dialog';
import {
  MatError,
  MatFormField,
  MatHint,
  MatLabel,
  MatSuffix,
} from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatTooltip } from '@angular/material/tooltip';
import { Router, RouterLink } from '@angular/router';
import {
  ApiClient,
  GrnLineIn,
  ItemListItem,
  PoDetail,
  PoListItem,
  RackOut,
  StockRow,
  createGrn,
  getItem,
  getPurchaseOrder,
  listStock,
  listPurchaseOrders,
} from '@trishul/core-api';
import {
  BinMoveApi,
  InventoryLookups,
  ItemPicker,
  RackField,
  ScanBox,
  ScanHit,
  SerialField,
  isoDate,
  locationLabel,
  num,
} from '@trishul/inventory-data-access';
import { PageHeader, confirmAction } from '@trishul/shared-ui';
import {
  EMPTY,
  catchError,
  filter,
  finalize,
  forkJoin,
  map,
  of,
  switchMap,
} from 'rxjs';
import { rupees } from './purchases.shared';

function grnLine() {
  return new FormGroup({
    item: new FormControl<ItemListItem | null>(null, Validators.required),
    quantity: new FormControl<number | null>(null, [
      Validators.required,
      Validators.min(0.001),
    ]),
    uomId: new FormControl<number | null>(null),
    unitCost: new FormControl<number | null>(null, [
      Validators.required,
      Validators.min(0),
    ]),
    rejectedQty: new FormControl<number | null>(null, Validators.min(0)),
    binId: new FormControl<number | null>(null),
    rejectionReason: new FormControl<string | null>(
      null,
      Validators.maxLength(200),
    ),
    purchaseOrderLineId: new FormControl<number | null>(null),
    pending: new FormControl<number | null>(null),
    /** Serialized items: one serial number per stock unit accepted. */
    serialNumbers: new FormControl<string[]>([], { nonNullable: true }),
    /** Batch-tracked items: the manufacturer's batch (required) and its expiry (yyyy-mm-dd). */
    batchNo: new FormControl<string | null>(null, Validators.maxLength(40)),
    expiryDate: new FormControl<string | null>(null),
  });
}
type GrnLineForm = ReturnType<typeof grnLine>;

/** Receive goods, direct or against an approved order. Each line becomes a batch aged from the GRN date. */
@Component({
  selector: 'trishul-grn-form-page',
  imports: [
    DecimalPipe,
    ReactiveFormsModule,
    RouterLink,
    MatFormField,
    MatLabel,
    MatHint,
    MatError,
    MatSuffix,
    MatInput,
    MatSelect,
    MatOption,
    MatDatepicker,
    MatDatepickerInput,
    MatDatepickerToggle,
    MatButton,
    MatIconButton,
    MatIcon,
    MatTooltip,
    ItemPicker,
    RackField,
    SerialField,
    ScanBox,
    PageHeader,
  ],
  providers: [provideNativeDateAdapter()],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: '../../../../inventory/data-access/src/lib/inventory.scss',
  template: `
    <trishul-page-header
      title="Receive goods (GRN)"
      subtitle="Stock is added when you post; its age counts from the GRN date"
    />
    <form [formGroup]="form" (ngSubmit)="post()">
      <section class="card">
        <h2>Receipt</h2>
        <div class="form-grid">
          <mat-form-field appearance="outline">
            <mat-label>Supplier</mat-label>
            <mat-select
              formControlName="supplierId"
              (valueChange)="supplierChanged($event)"
            >
              @for (s of suppliers(); track s.id) {
                <mat-option [value]="s.id"
                  >{{ s.name }} ({{ s.code }})</mat-option
                >
              }
            </mat-select>
            <mat-error>Choose the supplier.</mat-error>
          </mat-form-field>
          <mat-form-field appearance="outline">
            <mat-label>Against purchase order</mat-label>
            <mat-select
              formControlName="purchaseOrderId"
              (valueChange)="orderChosen($event)"
            >
              <mat-option [value]="null">None (direct GRN)</mat-option>
              @for (o of openOrders(); track o.id) {
                <mat-option [value]="o.id"
                  >{{ o.poNo }} · {{ o.qtyPending }} pending</mat-option
                >
              }
            </mat-select>
            <mat-hint
              >{{ openOrders().length }} open order(s) for this
              supplier</mat-hint
            >
          </mat-form-field>
          <mat-form-field appearance="outline">
            <mat-label>Received at</mat-label>
            <mat-select formControlName="locationId">
              @for (l of locations(); track l.id) {
                <mat-option [value]="l.id">{{ label(l) }}</mat-option>
              }
            </mat-select>
            <mat-error>Choose where the goods arrived.</mat-error>
          </mat-form-field>
          <mat-form-field appearance="outline">
            <mat-label>GRN date</mat-label>
            <input
              matInput
              [matDatepicker]="grnPicker"
              formControlName="grnDate"
              [max]="today"
            />
            <mat-datepicker-toggle matSuffix [for]="grnPicker" /><mat-datepicker
              #grnPicker
            />
            <mat-hint>Inventory age starts here</mat-hint>
          </mat-form-field>
          <mat-form-field appearance="outline">
            <mat-label>Supplier invoice / challan no</mat-label>
            <input matInput formControlName="supplierInvoiceNo" />
          </mat-form-field>
          <mat-form-field appearance="outline">
            <mat-label>Its date</mat-label>
            <input
              matInput
              [matDatepicker]="invoicePicker"
              formControlName="supplierInvoiceDate"
            />
            <mat-datepicker-toggle
              matSuffix
              [for]="invoicePicker"
            /><mat-datepicker #invoicePicker />
          </mat-form-field>
          <mat-form-field appearance="outline">
            <mat-label>Vehicle no</mat-label>
            <input matInput formControlName="vehicleNo" />
          </mat-form-field>
          <mat-form-field appearance="outline">
            <mat-label>LR no</mat-label>
            <input matInput formControlName="lrNo" />
          </mat-form-field>
          <mat-form-field appearance="outline">
            <mat-label>Freight / other charges (₹)</mat-label>
            <input
              matInput
              type="number"
              min="0"
              step="0.01"
              formControlName="otherCharges"
            />
            <mat-hint>{{
              form.controls.purchaseOrderId.value
                ? "Blank = the order's share"
                : 'Goes into the batch cost'
            }}</mat-hint>
          </mat-form-field>
          <mat-form-field appearance="outline" class="wide">
            <mat-label>Remarks</mat-label>
            <input matInput formControlName="remarks" />
          </mat-form-field>
        </div>
      </section>

      <section class="card">
        <h2>Items received</h2>
        <trishul-scan-box
          screen="grn"
          label="Scan what arrived"
          [locationId]="locationId()"
          (scanned)="onScan($event)"
        />
        <div class="lines">
          @for (line of lines(); track line; let i = $index) {
            <div class="line" [formGroup]="line">
              <span class="index">{{ i + 1 }}</span>
              <trishul-item-picker formControlName="item" />
              <mat-form-field appearance="outline" subscriptSizing="dynamic">
                <mat-label>Accepted qty</mat-label>
                <input
                  matInput
                  type="number"
                  min="0"
                  formControlName="quantity"
                />
                @if (line.controls.pending.value !== null) {
                  <mat-hint
                    >{{
                      line.controls.pending.value | number: '1.0-3'
                    }}
                    pending</mat-hint
                  >
                }
              </mat-form-field>
              <mat-form-field appearance="outline" subscriptSizing="dynamic">
                <mat-label>Unit</mat-label>
                <mat-select formControlName="uomId">
                  @if (line.controls.item.value; as picked) {
                    <mat-option [value]="picked.uomId"
                      >{{ picked.uomCode }} (stock unit)</mat-option
                    >
                    @if (line.controls.purchaseOrderLineId.value === null) {
                      @for (u of uoms(); track u.id) {
                        @if (u.id !== picked.uomId) {
                          <mat-option [value]="u.id">{{ u.code }}</mat-option>
                        }
                      }
                    }
                  }
                </mat-select>
              </mat-form-field>
              <mat-form-field appearance="outline" subscriptSizing="dynamic">
                <mat-label>Cost / unit (₹)</mat-label>
                <input
                  matInput
                  type="number"
                  min="0"
                  step="0.01"
                  formControlName="unitCost"
                />
              </mat-form-field>
              <trishul-rack-field
                formControlName="binId"
                [racks]="racks()"
                [itemId]="line.controls.item.value?.id ?? null"
                [locationId]="locationId()"
                disabledHint='Choose "Received at" first'
              />
              <mat-form-field appearance="outline" subscriptSizing="dynamic">
                <mat-label>Rejected qty</mat-label>
                <input
                  matInput
                  type="number"
                  min="0"
                  formControlName="rejectedQty"
                />
              </mat-form-field>
              <button
                mat-icon-button
                type="button"
                class="remove"
                matTooltip="Remove line"
                [disabled]="lines().length === 1"
                (click)="removeLine(i)"
              >
                <mat-icon>delete</mat-icon>
              </button>
              @if ((line.controls.rejectedQty.value ?? 0) > 0) {
                <mat-form-field
                  appearance="outline"
                  class="line-note"
                  subscriptSizing="dynamic"
                >
                  <mat-label>Why rejected</mat-label>
                  <input matInput formControlName="rejectionReason" />
                </mat-form-field>
              }
              @if (line.controls.item.value?.isBatchTracked) {
                <div class="line-note batch-fields">
                  <mat-form-field
                    appearance="outline"
                    subscriptSizing="dynamic"
                  >
                    <mat-label>Batch no</mat-label>
                    <input matInput formControlName="batchNo" />
                    <mat-error>Required for this item.</mat-error>
                  </mat-form-field>
                  <mat-form-field
                    appearance="outline"
                    subscriptSizing="dynamic"
                  >
                    <mat-label>Expiry date</mat-label>
                    <input matInput type="date" formControlName="expiryDate" />
                    <mat-hint>Stock goes out earliest expiry first</mat-hint>
                  </mat-form-field>
                </div>
              }
              @if (line.controls.item.value?.isSerialized) {
                <trishul-serial-field
                  class="line-note"
                  mode="in"
                  [units]="line.controls.quantity.value ?? 0"
                  [numbers]="line.controls.serialNumbers.value"
                  (numbersChange)="line.controls.serialNumbers.setValue($event)"
                />
              }
            </div>
          }
        </div>
        @if (!form.controls.purchaseOrderId.value) {
          <button mat-button type="button" (click)="addLine()">
            <mat-icon>add</mat-icon>Add line
          </button>
        }
      </section>

      <div class="form-actions">
        <span class="summary"
          >{{ lines().length }} line(s) · value {{ money(total()) }}</span
        >
        <a mat-button routerLink="/purchases/grns">Cancel</a>
        <button mat-flat-button type="submit" [disabled]="saving()">
          Post GRN
        </button>
      </div>
    </form>
  `,
})
export class GrnFormPage {
  private readonly api = inject(ApiClient);
  private readonly router = inject(Router);
  private readonly dialog = inject(MatDialog);
  private readonly lookups = inject(InventoryLookups);
  private readonly binMoves = inject(BinMoveApi);

  /** ?poId=… opens the form against that order. */
  readonly poId = input<string>();

  protected readonly today = new Date();
  protected readonly label = locationLabel;
  protected readonly money = (v: number) => rupees(v);
  protected readonly locations = toSignal(this.lookups.locations(), {
    initialValue: [],
  });
  protected readonly suppliers = toSignal(this.lookups.suppliers(), {
    initialValue: [],
  });
  protected readonly uoms = toSignal(this.lookups.uoms(), { initialValue: [] });
  protected readonly racks = signal<RackOut[]>([]);
  protected readonly openOrders = signal<PoListItem[]>([]);
  protected readonly saving = signal(false);
  private readonly changes = signal(0);

  protected readonly form = new FormGroup({
    supplierId: new FormControl<number | null>(null, Validators.required),
    purchaseOrderId: new FormControl<number | null>(null),
    locationId: new FormControl<number | null>(null, Validators.required),
    grnDate: new FormControl<Date | null>(new Date(), Validators.required),
    supplierInvoiceNo: new FormControl<string | null>(
      null,
      Validators.maxLength(40),
    ),
    supplierInvoiceDate: new FormControl<Date | null>(null),
    vehicleNo: new FormControl<string | null>(null, Validators.maxLength(20)),
    lrNo: new FormControl<string | null>(null, Validators.maxLength(40)),
    remarks: new FormControl<string | null>(null, Validators.maxLength(300)),
    /** Empty on an order receipt: the server takes the order's share of its other charges. */
    otherCharges: new FormControl<number | null>(null, Validators.min(0)),
  });
  protected readonly lines = signal<GrnLineForm[]>([this.watched(grnLine())]);
  protected readonly locationId = toSignal(
    this.form.controls.locationId.valueChanges,
    { initialValue: null },
  );
  /** Order lines scanned at least once: their first scan replaces the pending quantity filled in from the order. */
  private readonly scannedLines = new WeakSet<GrnLineForm>();
  protected readonly total = computed(() => {
    this.changes();
    return this.lines().reduce(
      (sum, l) =>
        sum +
        (l.controls.quantity.value ?? 0) * (l.controls.unitCost.value ?? 0),
      0,
    );
  });

  constructor() {
    this.form.controls.locationId.valueChanges.subscribe((id) => {
      this.racks.set([]);
      for (const line of this.lines()) line.controls.binId.setValue(null);
      this.lookups.putAwayRacks(id).subscribe((racks) => {
        this.racks.set(racks);
        // A location with a receiving bin takes stock there first, to be put away into racks later.
        const receiving = this.receivingBin();
        if (receiving)
          for (const line of this.lines())
            if (line.controls.binId.value === null)
              line.controls.binId.setValue(receiving);
        // Lines whose item was picked before the location now get their rack.
        for (const line of this.lines()) {
          const item = line.controls.item.value;
          if (item && line.controls.binId.value === null)
            this.defaultRack(line, item);
        }
      });
      this.syncRackAccess();
    });
    queueMicrotask(() => {
      const id = Number(this.poId());
      if (id) {
        this.api
          .call(getPurchaseOrder, { poId: id })
          .pipe(catchError(() => EMPTY))
          .subscribe((po) => {
            this.form.controls.supplierId.setValue(po.supplierId);
            this.loadOpenOrders(po.supplierId);
            this.form.controls.purchaseOrderId.setValue(po.id);
            this.fillFromOrder(po);
          });
      }
    });
  }

  private watched(line: GrnLineForm): GrnLineForm {
    if (line.controls.binId.value === null) {
      line.controls.binId.setValue(this.receivingBin());
    }
    line.valueChanges.subscribe(() => this.changes.update((n) => n + 1));
    this.syncRackAccess(line);
    // Picking an item fills in its unit and rack.
    line.controls.item.valueChanges.subscribe((item) => {
      if (item) this.defaultsFor(line, item);
    });
    // A batch-tracked item needs its batch number.
    line.controls.item.valueChanges.subscribe((item) => {
      const batch = line.controls.batchNo;
      batch.setValidators(
        item?.isBatchTracked
          ? [Validators.required, Validators.maxLength(40)]
          : Validators.maxLength(40),
      );
      batch.updateValueAndValidity({ emitEvent: false });
    });
    return line;
  }

  /** The location's receiving bin, where new GRN lines go by default (none = the user picks a bin, or none). */
  private receivingBin(): number | null {
    return this.racks().find((r) => r.isReceiving)?.id ?? null;
  }

  protected supplierChanged(supplierId: number): void {
    this.form.controls.purchaseOrderId.setValue(null);
    this.lines.set([this.watched(grnLine())]);
    this.loadOpenOrders(supplierId);
  }

  private loadOpenOrders(supplierId: number): void {
    this.api
      .call(listPurchaseOrders, {
        supplierId,
        outstandingOnly: true,
        pageSize: 100,
      })
      .pipe(catchError(() => of({ items: [] as PoListItem[] })))
      .subscribe((page) => this.openOrders.set(page.items));
  }

  protected orderChosen(poId: number | null): void {
    if (!poId) {
      this.lines.set([this.watched(grnLine())]);
      return;
    }
    this.api
      .call(getPurchaseOrder, { poId })
      .pipe(catchError(() => EMPTY))
      .subscribe((po) => this.fillFromOrder(po));
  }

  /** One line per order line still pending, at the order's net price. */
  private fillFromOrder(po: PoDetail): void {
    this.form.controls.locationId.setValue(po.deliveryLocationId);
    const pending = po.lines.filter((l) => (num(l.qtyPending) ?? 0) > 0);
    if (!pending.length) {
      this.lines.set([]);
      return;
    }
    forkJoin(
      pending.map((l) => this.api.call(getItem, { itemId: l.itemId })),
    ).subscribe((items) => {
      this.lines.set(
        pending.map((l, i) => {
          const line = this.watched(grnLine());
          line.patchValue({
            purchaseOrderLineId: l.id, // first: the item's defaults depend on it
            item: items[i] as unknown as ItemListItem,
            quantity: num(l.qtyPending),
            unitCost: num(l.netPrice),
            pending: num(l.qtyPending),
          });
          line.controls.item.disable();
          if ((items[i] as unknown as ItemListItem).isBatchTracked)
            line.controls.batchNo.addValidators(Validators.required);
          line.controls.quantity.addValidators(
            Validators.max(num(l.qtyPending) ?? 0),
          );
          return line;
        }),
      );
    });
  }

  protected addLine(): void {
    this.lines.update((lines) => [...lines, this.followingLine(lines)]);
  }

  /** A new line starts with the rack of the line before it, so it need not be picked again. */
  private followingLine(lines: GrnLineForm[]): GrnLineForm {
    const line = this.watched(grnLine());
    const previous = lines.at(-1);
    if (previous && !previous.controls.purchaseOrderLineId.value) {
      line.patchValue({ binId: previous.controls.binId.value });
    }
    return line;
  }

  /**
   * What a picked item starts with. Unit: its own stock unit, or the other unit chosen on the line above (for
   * a run of items received in boxes, say). Rack: the location's receiving rack when it has one (stock is put
   * away from there later), else the rack of the line above, else the item's home rack at this location.
   */
  private defaultsFor(line: GrnLineForm, item: ItemListItem): void {
    const lines = this.lines();
    const at = lines.indexOf(line);
    const previous = at > 0 ? lines[at - 1] : at < 0 ? lines.at(-1) : null;
    const previousItem = previous?.controls.item.value;
    const previousUnit = previous?.controls.uomId.value ?? null;
    const chosenElsewhere =
      previousUnit !== null &&
      !!previousItem &&
      previousUnit !== previousItem.uomId;
    const direct = line.controls.purchaseOrderLineId.value === null;
    line.controls.uomId.setValue(
      direct && chosenElsewhere && previousUnit !== item.uomId
        ? previousUnit
        : item.uomId,
    );
    this.defaultRack(line, item);
  }

  /** Racks belong to a location: without one, no rack can be picked (a line given is not yet in the list). */
  private syncRackAccess(only?: GrnLineForm): void {
    const known = this.form.controls.locationId.value !== null;
    for (const line of only ? [only] : this.lines()) {
      if (known) line.controls.binId.enable({ emitEvent: false });
      else line.controls.binId.disable({ emitEvent: false });
    }
  }

  /** The line above, as the new line will see it (a line not yet in the list follows the last one). */
  private previousOf(line: GrnLineForm): GrnLineForm | null {
    const lines = this.lines();
    const at = lines.indexOf(line);
    return at > 0 ? lines[at - 1] : at < 0 ? (lines.at(-1) ?? null) : null;
  }

  /** The rack a line starts with (see defaultsFor). Needs the location: racks belong to one. */
  private defaultRack(line: GrnLineForm, item: ItemListItem): void {
    const locationId = this.form.controls.locationId.value;
    if (locationId === null || this.receivingBin() !== null) return;
    const rack =
      line.controls.binId.value ??
      this.previousOf(line)?.controls.binId.value ??
      null;
    if (rack !== null) line.controls.binId.setValue(rack);
    // The rack the item is in now, else its home rack: never over a rack chosen by the user or a scan since.
    const apply = (bin: number | null): boolean => {
      const usable =
        this.racks().length === 0 || this.racks().some((r) => r.id === bin);
      if (bin === null || !usable || line.controls.binId.value !== rack)
        return false;
      line.controls.binId.setValue(bin);
      return true;
    };
    this.api
      .call(listStock, { itemId: item.id, locationId, pageSize: 200 })
      .pipe(
        map((page) => this.rackWithMostStock(page.items)),
        catchError(() => of(null)),
      )
      .subscribe((current) => {
        if (apply(current)) return;
        this.binMoves
          .storage(item.id)
          .pipe(catchError(() => EMPTY))
          .subscribe((storage) =>
            apply(
              storage.rules.find((r) => r.locationId === locationId)?.binId ??
                null,
            ),
          );
      });
  }

  /** Of an item's stock at one location, the rack holding most of it (stock kept without a rack is left out). */
  private rackWithMostStock(rows: StockRow[]): number | null {
    const held = new Map<number, number>();
    for (const row of rows)
      if (row.binId !== null)
        held.set(row.binId, (held.get(row.binId) ?? 0) + Number(row.qtyOnHand));
    let best: number | null = null;
    for (const [bin, qty] of held)
      if (qty > 0 && (best === null || qty > (held.get(best) ?? 0))) best = bin;
    return best;
  }

  /**
   * A scanned item: onto its line (same item, and the scanned bin when one was scanned), or a new line. Lines
   * filled from the order start counting from the first scan, so the scans say what really arrived.
   */
  protected onScan(hit: ScanHit): void {
    const lines = this.lines();
    const same = lines.find(
      (l) =>
        l.controls.item.value?.id === hit.item.id &&
        (hit.binId === null || l.controls.binId.value === hit.binId),
    );
    if (same) {
      const fresh =
        same.controls.purchaseOrderLineId.value !== null &&
        !this.scannedLines.has(same);
      const before = fresh ? 0 : (same.controls.quantity.value ?? 0);
      same.controls.quantity.setValue(
        Math.round((before + hit.quantity) * 1000) / 1000,
      );
      this.scannedLines.add(same);
      return;
    }
    const empty = lines.find((l) => !l.controls.item.value);
    const line = empty ?? this.followingLine(lines);
    const cost = hit.item.standardCost;
    line.patchValue({
      item: hit.item,
      quantity: hit.quantity,
      unitCost: line.controls.unitCost.value ?? num(cost),
    });
    if (hit.binId !== null) line.controls.binId.setValue(hit.binId);
    this.scannedLines.add(line);
    if (!empty) this.lines.set([...lines, line]);
  }

  protected removeLine(index: number): void {
    this.lines.update((lines) => lines.filter((_, i) => i !== index));
  }

  protected post(): void {
    this.form.markAllAsTouched();
    for (const line of this.lines()) line.markAllAsTouched();
    if (
      this.form.invalid ||
      !this.lines().length ||
      this.lines().some((l) => l.invalid) ||
      this.saving()
    )
      return;
    const v = this.form.getRawValue();
    const lines: GrnLineIn[] = this.lines().map((l) => {
      const x = l.getRawValue();
      return {
        itemId: (x.item as ItemListItem).id,
        quantity: x.quantity as number,
        uomId: x.uomId,
        unitCost: x.unitCost as number,
        rejectedQty: x.rejectedQty ?? 0,
        binId: x.binId,
        rejectionReason: x.rejectionReason?.trim() || null,
        serialNumbers: x.serialNumbers.length ? x.serialNumbers : null,
        purchaseOrderLineId: x.purchaseOrderLineId,
        batchNo: x.batchNo?.trim() || null,
        expiryDate: x.expiryDate || null,
      };
    });
    confirmAction(this.dialog, {
      title: 'Post this GRN?',
      message: `${lines.length} line(s) will be added to stock as new batches dated ${isoDate(v.grnDate as Date)}. A posted GRN can't be edited.`,
      confirmText: 'Post GRN',
    })
      .pipe(
        filter(Boolean),
        switchMap(() => {
          this.saving.set(true);
          return this.api
            .call(createGrn, {
              body: {
                locationId: v.locationId as number,
                supplierId: v.supplierId as number,
                purchaseOrderId: v.purchaseOrderId,
                grnDate: isoDate(v.grnDate as Date),
                supplierInvoiceNo: v.supplierInvoiceNo?.trim() || null,
                supplierInvoiceDate: v.supplierInvoiceDate
                  ? isoDate(v.supplierInvoiceDate)
                  : null,
                vehicleNo: v.vehicleNo?.trim() || null,
                lrNo: v.lrNo?.trim() || null,
                remarks: v.remarks?.trim() || null,
                otherCharges: v.otherCharges ?? null,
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
        (grn) => void this.router.navigate(['/purchases/grns', grn.id]),
      );
  }
}
