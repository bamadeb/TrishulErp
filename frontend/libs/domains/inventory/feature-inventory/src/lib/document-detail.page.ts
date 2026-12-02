import { DatePipe, DecimalPipe, NgTemplateOutlet } from '@angular/common';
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
import { MatIcon } from '@angular/material/icon';
import { MatProgressBar } from '@angular/material/progress-bar';
import { RouterLink } from '@angular/router';
import { MatDialog } from '@angular/material/dialog';
import {
  AdjustmentDetail,
  ApiClient,
  BatchMoved,
  TransferDetail,
  TransferSerial,
  approveAdjustment,
  cancelTransfer,
  getAdjustment,
  getTransfer,
  rejectAdjustment,
} from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import { PageHeader } from '@trishul/shared-ui';
import { EMPTY, Observable, catchError } from 'rxjs';
import { DocumentKind } from './document-list.page';
import {
  INV_ADJUSTMENT_APPROVE,
  ageClass,
  n0,
  openFieldsDialog,
} from '@trishul/inventory-data-access';

type Detail = TransferDetail | AdjustmentDetail;

/** One transfer or adjustment, with the GRN batches it created or moved. An adjustment waiting for approval
 *  moved nothing yet: approvers approve (the stock moves then) or reject it here. */
@Component({
  selector: 'trishul-document-detail-page',
  imports: [
    DatePipe,
    DecimalPipe,
    NgTemplateOutlet,
    RouterLink,
    MatButton,
    MatIcon,
    MatProgressBar,
    PageHeader,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: '../../../data-access/src/lib/inventory.scss',
  template: `
    @switch (kind()) {
      @case ('transfer') {
        @if (transfer(); as t) {
          <trishul-page-header
            [title]="'Transfer ' + t.transferNo"
            [subtitle]="t.fromBranchName + ' → ' + t.toBranchName"
          >
            @if (t.canReceive) {
              <a mat-flat-button routerLink="receive"
                ><mat-icon>inventory</mat-icon>Receive</a
              >
            }
            @if (t.canCancel) {
              <button mat-stroked-button type="button" (click)="cancel(t)">
                <mat-icon>undo</mat-icon>Call back
              </button>
            }
            @if (t.deliveryChallanNo) {
              <a mat-flat-button routerLink="challan"
                ><mat-icon>print</mat-icon>Delivery challan</a
              >
            }
            <a mat-stroked-button routerLink=".."
              ><mat-icon>arrow_back</mat-icon>All transfers</a
            >
          </trishul-page-header>
          <section class="card">
            <dl class="facts">
              <div>
                <dt>Date</dt>
                <dd>{{ t.transferDate | date: 'dd MMM yyyy' }}</dd>
              </div>
              <div>
                <dt>Status</dt>
                <dd>
                  <span
                    class="status"
                    [class.pending]="t.status === 'Dispatched'"
                    [class.rejected]="t.status === 'Cancelled'"
                    >{{
                      t.status === 'Dispatched' ? 'In transit' : t.status
                    }}</span
                  >
                </dd>
              </div>
              <div>
                <dt>From</dt>
                <dd>{{ t.fromBranchName }} · {{ t.fromLocationName }}</dd>
              </div>
              <div>
                <dt>To</dt>
                <dd>{{ t.toBranchName }} · {{ t.toLocationName }}</dd>
              </div>
              <div>
                <dt>Value</dt>
                <dd>₹{{ t.totalValue | number: '1.2-2' }}</dd>
              </div>
              <div>
                <dt>{{ t.deliveryChallanNo ? 'Sent by' : 'By' }}</dt>
                <dd>
                  {{ t.createdBy ?? '—' }} ·
                  {{ t.createdAt | date: 'dd MMM yyyy, HH:mm' }}
                </dd>
              </div>
              @if (t.deliveryChallanNo && t.status === 'Received') {
                <div>
                  <dt>Received by</dt>
                  <dd>
                    {{ t.receivedBy ?? '—' }} ·
                    {{ t.receivedAt | date: 'dd MMM yyyy, HH:mm' }}
                    @if (t.receiptRemarks) {
                      <div class="muted">{{ t.receiptRemarks }}</div>
                    }
                  </dd>
                </div>
              }
              @if (t.status === 'Cancelled') {
                <div>
                  <dt>Called back by</dt>
                  <dd>
                    {{ t.cancelledBy ?? '—' }} ·
                    {{ t.cancelledAt | date: 'dd MMM yyyy, HH:mm' }}
                    <div class="muted">{{ t.cancelReason }}</div>
                  </dd>
                </div>
              }
              @if (t.deliveryChallanNo) {
                <div>
                  <dt>Delivery challan</dt>
                  <dd>
                    {{ t.deliveryChallanNo }}
                    @if (t.vehicleNo || t.transporterName) {
                      · {{ t.vehicleNo ?? '' }} {{ t.transporterName ?? '' }}
                    }
                  </dd>
                </div>
              }
              @if (t.remarks) {
                <div>
                  <dt>Remarks</dt>
                  <dd>{{ t.remarks }}</dd>
                </div>
              }
            </dl>
          </section>
          <section class="card">
            <h2>Items</h2>
            <table class="plain">
              <thead>
                <tr>
                  <th>Item</th>
                  <th class="num">Sent</th>
                  <th class="num">Received</th>
                  <th>From rack</th>
                  <th>To rack</th>
                  <th class="num">Value</th>
                </tr>
              </thead>
              <tbody>
                @for (l of t.lines; track l.id) {
                  <tr>
                    <td>
                      <a
                        class="name"
                        [routerLink]="['/inventory/items', l.itemId]"
                        >{{ l.itemCode }}</a
                      >
                      <div class="muted">{{ l.itemDescription }}</div>
                    </td>
                    <td class="num">
                      {{ l.quantity | number: '1.0-3' }} {{ l.uomCode }}
                      @if (l.serials.length) {
                        <div class="muted">{{ serialText(l.serials) }}</div>
                      }
                    </td>
                    <td
                      class="num"
                      [class.negative]="
                        l.qtyReceived !== null &&
                        n0(l.qtyReceived) < n0(l.quantity)
                      "
                    >
                      {{
                        l.qtyReceived !== null
                          ? (l.qtyReceived | number: '1.0-3')
                          : '—'
                      }}
                      @if (l.receiptRemarks) {
                        <div class="muted">{{ l.receiptRemarks }}</div>
                      }
                    </td>
                    <td>{{ l.fromBinCode ?? 'Any' }}</td>
                    <td>{{ l.toBinCode ?? '—' }}</td>
                    <td class="num">{{ l.value | number: '1.2-2' }}</td>
                  </tr>
                }
              </tbody>
            </table>
          </section>
          <ng-container
            *ngTemplateOutlet="
              batchTable;
              context: {
                $implicit: t.batches,
                title:
                  t.status === 'Received'
                    ? 'GRN batches moved (each keeps its GRN date)'
                    : 'GRN batches sent (each keeps its GRN date)',
              }
            "
          />
        } @else {
          <mat-progress-bar mode="indeterminate" />
        }
      }
      @case ('adjustment') {
        @if (adjustment(); as a) {
          <trishul-page-header
            [title]="'Adjustment ' + a.adjustmentNo"
            [subtitle]="a.reason + ' · ' + a.branchName"
          >
            @if (a.status === 'Pending approval' && canApprove) {
              <button mat-flat-button type="button" (click)="approve(a)">
                <mat-icon>check</mat-icon>Approve
              </button>
              <button mat-stroked-button type="button" (click)="reject(a)">
                <mat-icon>close</mat-icon>Reject
              </button>
            }
            <a mat-stroked-button routerLink=".."
              ><mat-icon>arrow_back</mat-icon>All adjustments</a
            >
          </trishul-page-header>
          <section class="card">
            <dl class="facts">
              <div>
                <dt>Date</dt>
                <dd>{{ a.adjustmentDate | date: 'dd MMM yyyy' }}</dd>
              </div>
              <div>
                <dt>Location</dt>
                <dd>{{ a.branchName }} · {{ a.locationName }}</dd>
              </div>
              <div>
                <dt>Reason</dt>
                <dd>{{ a.reason }}</dd>
              </div>
              <div>
                <dt>Status</dt>
                <dd>
                  <span
                    class="status"
                    [class.pending]="a.status === 'Pending approval'"
                    [class.rejected]="a.status === 'Rejected'"
                    >{{
                      a.status === 'Pending approval'
                        ? 'Waiting for approval'
                        : a.status
                    }}</span
                  >
                </dd>
              </div>
              @if (a.estimatedValue !== null) {
                <div>
                  <dt>Expected value change</dt>
                  <dd [class.negative]="n0(a.estimatedValue) < 0">
                    ₹{{ a.estimatedValue | number: '1.2-2' }}
                  </dd>
                </div>
              } @else if (a.status === 'Posted') {
                <div>
                  <dt>Value change</dt>
                  <dd [class.negative]="n0(a.valueChange) < 0">
                    ₹{{ a.valueChange | number: '1.2-2' }}
                  </dd>
                </div>
              }
              <div>
                <dt>Requested by</dt>
                <dd>{{ a.requestedBy ?? '—' }}</dd>
              </div>
              @if (a.status === 'Posted') {
                <div>
                  <dt>Posted by</dt>
                  <dd>
                    {{ a.postedBy ?? '—' }} ·
                    {{ a.postedAt | date: 'dd MMM yyyy, HH:mm' }}
                  </dd>
                </div>
              }
              @if (a.decidedBy) {
                <div>
                  <dt>
                    {{
                      a.status === 'Rejected' ? 'Rejected by' : 'Approved by'
                    }}
                  </dt>
                  <dd>
                    {{ a.decidedBy }} ·
                    {{ a.decidedAt | date: 'dd MMM yyyy, HH:mm' }}
                    @if (a.decisionRemarks) {
                      <div class="muted">{{ a.decisionRemarks }}</div>
                    }
                  </dd>
                </div>
              }
              @if (a.remarks) {
                <div>
                  <dt>Remarks</dt>
                  <dd>{{ a.remarks }}</dd>
                </div>
              }
            </dl>
          </section>
          <section class="card">
            <h2>Items</h2>
            <table class="plain">
              <thead>
                <tr>
                  <th>Item</th>
                  <th class="num">Change</th>
                  <th>Rack</th>
                  <th class="num">Cost / unit</th>
                  <th>Remarks</th>
                </tr>
              </thead>
              <tbody>
                @for (l of a.lines; track l.id) {
                  <tr>
                    <td>
                      <a
                        class="name"
                        [routerLink]="['/inventory/items', l.itemId]"
                        >{{ l.itemCode }}</a
                      >
                      <div class="muted">{{ l.itemDescription }}</div>
                    </td>
                    <td
                      class="num"
                      [class.negative]="n0(l.qtyChange) < 0"
                      [class.positive]="n0(l.qtyChange) > 0"
                    >
                      {{ n0(l.qtyChange) > 0 ? '+' : ''
                      }}{{ l.qtyChange | number: '1.0-3' }} {{ l.uomCode }}
                    </td>
                    <td>{{ l.binCode ?? 'Any' }}</td>
                    <td class="num">
                      {{
                        l.unitCost !== null
                          ? (l.unitCost | number: '1.2-4')
                          : '—'
                      }}
                    </td>
                    <td>{{ l.remarks ?? '' }}</td>
                  </tr>
                }
              </tbody>
            </table>
          </section>
          @if (a.status === 'Posted') {
            <ng-container
              *ngTemplateOutlet="
                batchTable;
                context: { $implicit: a.batches, title: 'GRN batches changed' }
              "
            />
          }
        } @else {
          <mat-progress-bar mode="indeterminate" />
        }
      }
    }

    <ng-template #batchTable let-batches let-title="title">
      <section class="card">
        <h2>{{ title }}</h2>
        <table class="plain">
          <thead>
            <tr>
              <th>Batch</th>
              <th>GRN no</th>
              <th>GRN date</th>
              <th>Age</th>
              <th>Rack</th>
              <th class="num">Qty</th>
              <th class="num">Value</th>
            </tr>
          </thead>
          <tbody>
            @for (b of asBatches(batches); track $index) {
              <tr>
                <td>{{ b.lotNo }}</td>
                <td>{{ b.grnNo }}</td>
                <td class="nowrap">{{ b.grnDate | date: 'dd MMM yyyy' }}</td>
                <td>
                  <span [class]="'age ' + ageClass(age(b.grnDate))"
                    >{{ age(b.grnDate) }} days</span
                  >
                </td>
                <td>{{ b.binCode ?? '—' }}</td>
                <td class="num" [class.negative]="n0(b.quantity) < 0">
                  {{ b.quantity | number: '1.0-3' }}
                </td>
                <td class="num">{{ b.value | number: '1.2-2' }}</td>
              </tr>
            }
          </tbody>
        </table>
      </section>
    </ng-template>
  `,
})
export class DocumentDetailPage {
  private readonly api = inject(ApiClient);
  private readonly dialog = inject(MatDialog);
  protected readonly canApprove = inject(AuthStore).hasPermission(
    INV_ADJUSTMENT_APPROVE,
  );
  readonly kind = input.required<DocumentKind>();
  readonly documentId = input.required<string>();

  protected readonly n0 = n0;
  protected readonly ageClass = ageClass;
  private readonly detail = signal<Detail | null>(null);
  protected readonly transfer = computed(() =>
    this.kind() === 'transfer'
      ? (this.detail() as TransferDetail | null)
      : null,
  );
  protected readonly adjustment = computed(() =>
    this.kind() === 'adjustment'
      ? (this.detail() as AdjustmentDetail | null)
      : null,
  );

  constructor() {
    effect(() => {
      const id = Number(this.documentId());
      const kind = this.kind();
      untracked(() => {
        const request: Observable<Detail> =
          kind === 'transfer'
            ? this.api.call(getTransfer, { transferId: id })
            : this.api.call(getAdjustment, { adjustmentId: id });
        request
          .pipe(catchError(() => EMPTY))
          .subscribe((d) => this.detail.set(d));
      });
    });
  }

  /** Calls back a transfer in transit: the same batches go back where they were taken from. */
  protected cancel(t: TransferDetail): void {
    openFieldsDialog(this.dialog, {
      title: `Call back transfer ${t.transferNo}?`,
      submitText: 'Call back',
      fields: [
        {
          key: 'reason',
          label: 'Reason',
          type: 'textarea',
          required: true,
          maxLength: 300,
          wide: true,
          hint: 'The stock goes back to the racks and batches it came from.',
        },
      ],
      save: (v) =>
        this.api.call(cancelTransfer, {
          transferId: t.id,
          body: { reason: v['reason'] as string },
        }),
    }).subscribe((d) => d && this.detail.set(d));
  }

  protected serialText(serials: TransferSerial[]): string {
    return serials.map((s) => s.serialNo).join(', ');
  }

  /** The stock moves now; the server checks it is still there. */
  protected approve(a: AdjustmentDetail): void {
    openFieldsDialog(this.dialog, {
      title: `Approve adjustment ${a.adjustmentNo}?`,
      submitText: 'Approve and post',
      fields: [
        {
          key: 'remarks',
          label: 'Remarks (optional)',
          type: 'textarea',
          maxLength: 300,
          wide: true,
          hint: 'The stock moves now. It is checked again first.',
        },
      ],
      save: (v) =>
        this.api.call(approveAdjustment, {
          adjustmentId: a.id,
          body: { remarks: (v['remarks'] as string | null) ?? null },
        }),
    }).subscribe((d) => d && this.detail.set(d));
  }

  protected reject(a: AdjustmentDetail): void {
    openFieldsDialog(this.dialog, {
      title: `Reject adjustment ${a.adjustmentNo}?`,
      submitText: 'Reject',
      fields: [
        {
          key: 'remarks',
          label: 'Reason',
          type: 'textarea',
          required: true,
          maxLength: 300,
          wide: true,
          hint: 'No stock moves. The person who asked sees this reason.',
        },
      ],
      save: (v) =>
        this.api.call(rejectAdjustment, {
          adjustmentId: a.id,
          body: { remarks: v['remarks'] as string },
        }),
    }).subscribe((d) => d && this.detail.set(d));
  }

  protected asBatches(value: unknown): BatchMoved[] {
    return value as BatchMoved[];
  }

  /** Days since the GRN date: the batch's age today. */
  protected age(grnDate: string): number {
    const [y, m, d] = grnDate.split('-').map(Number);
    const start = new Date(y, m - 1, d).getTime();
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    return Math.round((today.getTime() - start) / 86_400_000);
  }
}
