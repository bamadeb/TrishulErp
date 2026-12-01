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
  RackOut,
  TransferDetail,
  TransferLineOut,
  TransferReceiveLine,
  getTransfer,
  receiveTransfer,
} from '@trishul/core-api';
import { PageHeader, confirmAction } from '@trishul/shared-ui';
import { EMPTY, catchError, filter, finalize, switchMap } from 'rxjs';
import { InventoryLookups, n0 } from '@trishul/inventory-data-access';

/** What the receiving branch records for one line of a transfer in transit. */
interface ReceiptLine {
  line: TransferLineOut;
  qty: ReturnType<typeof signal<number>>;
  toBinId: ReturnType<typeof signal<number | null>>;
  remarks: ReturnType<typeof signal<string>>;
  /** Serialized lines: the serial numbers that arrived (all ticked to start with). */
  arrived: ReturnType<typeof signal<Set<number>>>;
}

/** Receive a transfer from another branch: what arrived goes into stock here in its original GRN batches;
 *  anything less than sent is a shortage and needs a reason. */
@Component({
  selector: 'trishul-transfer-receive-page',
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
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: '../../../data-access/src/lib/inventory.scss',
  template: `
    @if (transfer(); as t) {
      <trishul-page-header
        [title]="'Receive transfer ' + t.transferNo"
        [subtitle]="
          'From ' +
          t.fromBranchName +
          ' · sent ' +
          (t.dispatchedAt | date: 'dd MMM yyyy, HH:mm')
        "
      />
      @if (!t.canReceive) {
        <section class="card">
          <p class="empty">
            This transfer is
            {{
              t.status === 'Dispatched' ? 'in transit' : t.status.toLowerCase()
            }}. Only the receiving branch ({{ t.toBranchName }}) can record what
            arrived.
          </p>
          <a mat-stroked-button routerLink="..">Back to the transfer</a>
        </section>
      } @else {
        <section class="card">
          <h2>What arrived at {{ t.toLocationName }}</h2>
          <div class="lines">
            @for (r of lines(); track r.line.id; let i = $index) {
              <div class="line receipt">
                <span class="index">{{ i + 1 }}</span>
                <div>
                  <span class="name">{{ r.line.itemCode }}</span>
                  <div class="muted">
                    {{ r.line.itemDescription }} · sent
                    {{ r.line.quantity | number: '1.0-3' }} {{ r.line.uomCode }}
                  </div>
                </div>
                @if (r.line.serials.length) {
                  <div class="serial-ticks">
                    @for (s of r.line.serials; track s.id) {
                      <mat-checkbox
                        [checked]="r.arrived().has(s.id)"
                        (change)="tick(r, s.id, $event.checked)"
                        >{{ s.serialNo }}</mat-checkbox
                      >
                    }
                    <span class="muted"
                      >{{ r.arrived().size }} arrived; unticked ones are
                      recorded missing</span
                    >
                  </div>
                } @else {
                  <mat-form-field
                    appearance="outline"
                    subscriptSizing="dynamic"
                  >
                    <mat-label>Received</mat-label>
                    <input
                      matInput
                      type="number"
                      min="0"
                      [max]="n0(r.line.quantity)"
                      [value]="r.qty()"
                      (input)="r.qty.set(+$any($event.target).value)"
                    />
                    @if (r.qty() > n0(r.line.quantity)) {
                      <mat-hint class="negative">More than was sent</mat-hint>
                    }
                  </mat-form-field>
                }
                <mat-form-field appearance="outline" subscriptSizing="dynamic">
                  <mat-label>Put into rack</mat-label>
                  <mat-select
                    [value]="r.toBinId()"
                    (valueChange)="r.toBinId.set($event)"
                  >
                    <mat-option [value]="null">No rack</mat-option>
                    @for (rack of racks(); track rack.id) {
                      <mat-option [value]="rack.id">{{ rack.code }}</mat-option>
                    }
                  </mat-select>
                </mat-form-field>
                @if (isShort(r)) {
                  <mat-form-field
                    appearance="outline"
                    class="line-note"
                    subscriptSizing="dynamic"
                  >
                    <mat-label>Why is it short?</mat-label>
                    <input
                      matInput
                      maxlength="200"
                      [value]="r.remarks()"
                      (input)="r.remarks.set($any($event.target).value)"
                    />
                    @if (tried() && !r.remarks().trim()) {
                      <mat-hint class="negative"
                        >Required when less arrived</mat-hint
                      >
                    }
                  </mat-form-field>
                }
              </div>
            }
          </div>
          <mat-form-field appearance="outline" class="wide-field">
            <mat-label>Remarks</mat-label>
            <input
              matInput
              maxlength="300"
              [value]="remarks()"
              (input)="remarks.set($any($event.target).value)"
            />
          </mat-form-field>
        </section>
        <div class="form-actions">
          <span class="summary">
            @if (shortLines() > 0) {
              <span class="negative">{{ shortLines() }} line(s) short</span>
            } @else {
              Everything arrived
            }
          </span>
          <a mat-button routerLink="..">Cancel</a>
          <button
            mat-flat-button
            type="button"
            [disabled]="saving()"
            (click)="save(t)"
          >
            Receive
          </button>
        </div>
      }
    } @else {
      <mat-progress-bar mode="indeterminate" />
    }
  `,
  styles: `
    .receipt {
      grid-template-columns: 2rem minmax(12rem, 1fr) 10rem 10rem;
    }
    .serial-ticks {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 0 0.75rem;
      grid-column: 2 / -1;
    }
    .wide-field {
      width: 100%;
      margin-top: 1rem;
    }
  `,
})
export class TransferReceivePage {
  private readonly api = inject(ApiClient);
  private readonly router = inject(Router);
  private readonly dialog = inject(MatDialog);
  private readonly lookups = inject(InventoryLookups);

  /** From the route. */
  readonly documentId = input.required<string>();

  protected readonly n0 = n0;
  protected readonly transfer = signal<TransferDetail | null>(null);
  protected readonly lines = signal<ReceiptLine[]>([]);
  protected readonly racks = signal<RackOut[]>([]);
  protected readonly remarks = signal('');
  protected readonly saving = signal(false);
  protected readonly tried = signal(false);
  protected readonly shortLines = computed(
    () => this.lines().filter((r) => this.isShort(r)).length,
  );

  constructor() {
    effect(() => {
      const id = Number(this.documentId());
      untracked(() =>
        this.api
          .call(getTransfer, { transferId: id })
          .pipe(catchError(() => EMPTY))
          .subscribe((t) => this.load(t)),
      );
    });
  }

  private load(t: TransferDetail): void {
    this.transfer.set(t);
    this.lines.set(
      t.lines.map((line) => ({
        line,
        qty: signal(n0(line.quantity)),
        toBinId: signal(line.toBinId ?? null),
        remarks: signal(''),
        arrived: signal(new Set(line.serials.map((s) => s.id))),
      })),
    );
    if (t.canReceive) {
      this.lookups
        .putAwayRacks(t.toLocationId)
        .subscribe((racks) => this.racks.set(racks));
    }
  }

  protected tick(r: ReceiptLine, serialId: number, checked: boolean): void {
    const next = new Set(r.arrived());
    if (checked) next.add(serialId);
    else next.delete(serialId);
    r.arrived.set(next);
  }

  private received(r: ReceiptLine): number {
    return r.line.serials.length ? r.arrived().size : r.qty();
  }

  protected isShort(r: ReceiptLine): boolean {
    return this.received(r) < n0(r.line.quantity);
  }

  protected save(t: TransferDetail): void {
    this.tried.set(true);
    const rows = this.lines();
    const invalid = rows.some(
      (r) =>
        !Number.isFinite(this.received(r)) ||
        this.received(r) < 0 ||
        this.received(r) > n0(r.line.quantity) ||
        (this.isShort(r) && !r.remarks().trim()),
    );
    if (invalid || this.saving()) return;
    const lines: TransferReceiveLine[] = rows.map((r) => ({
      lineId: r.line.id,
      qtyReceived: this.received(r),
      toBinId: r.toBinId(),
      remarks: r.remarks().trim() || null,
      serialIds:
        r.line.serials.length && this.isShort(r) ? [...r.arrived()] : null,
    }));
    const short = this.shortLines();
    confirmAction(this.dialog, {
      title: `Receive transfer ${t.transferNo}?`,
      message: short
        ? `${short} line(s) arrived short. What arrived goes into stock at ${t.toLocationName} now; the shortage is recorded with your reasons.`
        : `Everything sent goes into stock at ${t.toLocationName} now.`,
      confirmText: 'Receive',
    })
      .pipe(
        filter(Boolean),
        switchMap(() => {
          this.saving.set(true);
          return this.api
            .call(receiveTransfer, {
              transferId: t.id,
              body: { remarks: this.remarks().trim() || null, lines },
            })
            .pipe(
              finalize(() => this.saving.set(false)),
              catchError(() => EMPTY),
            );
        }),
      )
      .subscribe(
        () => void this.router.navigate(['/inventory/transfers', t.id]),
      );
  }
}
