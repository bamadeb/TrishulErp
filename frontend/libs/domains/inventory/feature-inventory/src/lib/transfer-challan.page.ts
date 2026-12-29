import { DatePipe, DecimalPipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  effect,
  inject,
  input,
  signal,
  untracked,
} from '@angular/core';
import { MatButton } from '@angular/material/button';
import { MatIcon } from '@angular/material/icon';
import { RouterLink } from '@angular/router';
import {
  ApiClient,
  DeliveryChallan,
  getTransferChallan,
} from '@trishul/core-api';
import { EMPTY, catchError } from 'rxjs';

/** The delivery challan of a transfer between branches, laid out for printing on A4. */
@Component({
  selector: 'trishul-transfer-challan-page',
  // Printed documents show text exactly as stored (no Title Case recasing).
  host: { class: 'keep-case' },
  imports: [DatePipe, DecimalPipe, RouterLink, MatButton, MatIcon],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styles: `
    .toolbar {
      display: flex;
      gap: 0.5rem;
      margin-bottom: 1rem;
    }
    .sheet {
      background: #fff;
      color: #111;
      max-width: 210mm;
      margin: 0 auto;
      padding: 12mm;
      border: 1px solid #ccc;
      font-size: 10pt;
    }
    h1 {
      text-align: center;
      font-size: 16pt;
      margin: 0 0 0.25rem;
      letter-spacing: 0.05em;
    }
    .sub {
      text-align: center;
      margin: 0 0 1rem;
      color: #444;
    }
    .meta,
    .parties {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 0.5rem 1rem;
      margin-bottom: 0.75rem;
    }
    .party {
      border: 1px solid #999;
      padding: 0.5rem;
    }
    .party h3 {
      margin: 0 0 0.25rem;
      font-size: 9pt;
      text-transform: uppercase;
      color: #555;
    }
    table {
      width: 100%;
      border-collapse: collapse;
      margin: 0.75rem 0;
    }
    th,
    td {
      border: 1px solid #999;
      padding: 0.3rem 0.4rem;
      text-align: left;
      vertical-align: top;
    }
    th {
      background: #eee;
    }
    .num {
      text-align: right;
    }
    .signs {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 2rem;
      margin-top: 3rem;
    }
    .signs div {
      border-top: 1px solid #333;
      padding-top: 0.25rem;
      text-align: center;
    }
    @media print {
      .toolbar {
        display: none;
      }
      .sheet {
        border: none;
        padding: 0;
      }
    }
  `,
  template: `
    <div class="toolbar">
      <a mat-stroked-button routerLink=".."
        ><mat-icon>arrow_back</mat-icon>Back to transfer</a
      >
      <button mat-flat-button type="button" (click)="print()">
        <mat-icon>print</mat-icon>Print
      </button>
    </div>
    @if (challan(); as c) {
      <div class="sheet">
        <h1>DELIVERY CHALLAN</h1>
        <p class="sub">{{ c.reason }}</p>
        <div class="meta">
          <div>
            <strong>Challan no:</strong> {{ c.deliveryChallanNo }}<br />
            <strong>Date:</strong> {{ c.challanDate | date: 'dd MMM yyyy' }}
          </div>
          <div>
            <strong>Transfer no:</strong> {{ c.transferNo }}<br />
            <strong>Vehicle:</strong> {{ c.vehicleNo ?? '—' }} ·
            <strong>Transporter:</strong> {{ c.transporterName ?? '—' }}
          </div>
        </div>
        <div class="parties">
          <div class="party">
            <h3>Consignor (from)</h3>
            @let f = c.consignor;
            <strong>{{ f.companyName }}</strong
            ><br />
            {{ f.branchName }} · {{ f.locationName }}<br />
            {{ f.address ?? '' }} {{ f.pincode ?? '' }}<br />
            {{ f.stateName ?? '' }}
            {{ f.stateCode ? '(' + f.stateCode + ')' : '' }}<br />
            GSTIN: {{ f.gstin ?? '—' }}
          </div>
          <div class="party">
            <h3>Consignee (to)</h3>
            @let t = c.consignee;
            <strong>{{ t.companyName }}</strong
            ><br />
            {{ t.branchName }} · {{ t.locationName }}<br />
            {{ t.address ?? '' }} {{ t.pincode ?? '' }}<br />
            {{ t.stateName ?? '' }}
            {{ t.stateCode ? '(' + t.stateCode + ')' : '' }}<br />
            GSTIN: {{ t.gstin ?? '—' }}
          </div>
        </div>
        <table>
          <thead>
            <tr>
              <th>#</th>
              <th>Item</th>
              <th>HSN</th>
              <th class="num">Qty</th>
              <th>Unit</th>
              <th class="num">Rate (₹)</th>
              <th class="num">Value (₹)</th>
            </tr>
          </thead>
          <tbody>
            @for (l of c.lines; track l.lineNo) {
              <tr>
                <td>{{ l.lineNo }}</td>
                <td>{{ l.itemCode }} · {{ l.description }}</td>
                <td>{{ l.hsnCode ?? '' }}</td>
                <td class="num">{{ l.quantity | number: '1.0-3' }}</td>
                <td>{{ l.uomCode }}</td>
                <td class="num">{{ l.unitValue | number: '1.2-2' }}</td>
                <td class="num">{{ l.taxableValue | number: '1.2-2' }}</td>
              </tr>
            }
            <tr>
              <th colspan="3">Total</th>
              <th class="num">{{ c.totalQty | number: '1.0-3' }}</th>
              <th colspan="2"></th>
              <th class="num">{{ c.totalValue | number: '1.2-2' }}</th>
            </tr>
          </tbody>
        </table>
        @if (c.remarks) {
          <p><strong>Remarks:</strong> {{ c.remarks }}</p>
        }
        <p>
          Goods sent for stock transfer between branches of the same
          organisation; not a sale. Value at cost.
        </p>
        <div class="signs">
          <div>Received by (consignee)</div>
          <div>For {{ c.consignor.companyName }}</div>
        </div>
      </div>
    }
  `,
})
export class TransferChallanPage {
  private readonly api = inject(ApiClient);
  /** Route parameter. */
  readonly documentId = input.required<string>();
  protected readonly challan = signal<DeliveryChallan | null>(null);

  constructor() {
    effect(() => {
      const id = Number(this.documentId());
      untracked(() =>
        this.api
          .call(getTransferChallan, { transferId: id })
          .pipe(catchError(() => EMPTY))
          .subscribe((c) => this.challan.set(c)),
      );
    });
  }

  protected print(): void {
    window.print();
  }
}
