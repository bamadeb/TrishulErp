import { DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  input,
  output,
  effect,
  signal,
  untracked,
} from '@angular/core';
import {
  FormControl,
  FormGroup,
  ReactiveFormsModule,
  Validators,
} from '@angular/forms';
import { MatButton } from '@angular/material/button';
import {
  MAT_DIALOG_DATA,
  MatDialog,
  MatDialogActions,
  MatDialogClose,
  MatDialogContent,
  MatDialogRef,
  MatDialogTitle,
} from '@angular/material/dialog';
import { MatFormField, MatHint, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatSlideToggle } from '@angular/material/slide-toggle';
import { RouterLink } from '@angular/router';
import {
  ApiClient,
  DealOrder,
  DealQuotation,
  ExchangeOut,
  OpportunityDetail,
  convertOpportunityToOrder,
  getOpportunityOrder,
  reopenOpportunity,
  requestOpportunityInstallation,
  setOpportunityExchangeMachine,
} from '@trishul/core-api';
import { HasPermission } from '@trishul/core-auth';
import {
  PRE_OPPORTUNITY_MANAGE,
  PRE_OPPORTUNITY_OVERRIDE,
} from '@trishul/presales-data-access';
import { ReasonData, ReasonDialog } from './opportunity-dialogs';
import { rupees } from './presales.shared';

const FORM = 'display: grid; gap: 0.5rem; min-width: 24rem';

export interface WinData {
  deal: OpportunityDetail;
  quotations: DealQuotation[];
}

/** Win the deal: choose the accepted quotation the sales order is made from. */
@Component({
  selector: 'trishul-win-deal-dialog',
  imports: [
    ReactiveFormsModule,
    MatButton,
    MatDialogTitle,
    MatDialogContent,
    MatDialogActions,
    MatDialogClose,
    MatFormField,
    MatLabel,
    MatHint,
    MatInput,
    MatSelect,
    MatOption,
    MatSlideToggle,
    HasPermission,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>
      Win {{ data.deal.opportunityNo }}: make the sales order
    </h2>
    <mat-dialog-content>
      <form [formGroup]="form" [style]="formStyle">
        <mat-form-field appearance="outline">
          <mat-label>Quotation</mat-label>
          <mat-select formControlName="quotationId">
            @for (q of data.quotations; track q.id) {
              <mat-option
                [value]="q.id"
                [disabled]="q.state !== 'Accepted' && q.state !== 'Converted'"
              >
                {{ q.quotationNo }} · {{ q.state }} · {{ money(q.total) }}
              </mat-option>
            }
          </mat-select>
          <mat-hint>Only an accepted quotation can become an order</mat-hint>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Customer PO number</mat-label>
          <input matInput maxlength="40" formControlName="customerPoNo" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>PO date</mat-label>
          <input matInput type="date" formControlName="customerPoDate" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Expected delivery</mat-label>
          <input matInput type="date" formControlName="expectedDeliveryDate" />
        </mat-form-field>
        <mat-slide-toggle formControlName="isPrepaid"
          >Customer pays in advance</mat-slide-toggle
        >
        @if (data.deal.openTasks.length || !isLastStage()) {
          <p class="negative" role="status">
            The SOP is not finished{{
              isLastStage()
                ? ': ' + data.deal.openTasks.join('; ')
                : ' (the deal is not at its last stage)'
            }}.
          </p>
          <ng-container *trishulHasPermission="override">
            <mat-slide-toggle formControlName="override"
              >Win anyway</mat-slide-toggle
            >
            @if (form.controls.override.value) {
              <mat-form-field appearance="outline">
                <mat-label>Why is the SOP skipped?</mat-label>
                <input matInput maxlength="300" formControlName="remarks" />
              </mat-form-field>
            }
          </ng-container>
        }
        <p class="muted">
          The order is made as a draft from the quotation. Booking advances
          taken for the deal move onto it. Approving the order (credit check),
          reserving stock and delivery continue in Sales.
        </p>
      </form>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button mat-dialog-close>Cancel</button>
      <button
        mat-flat-button
        [disabled]="form.invalid || saving()"
        (click)="save()"
      >
        Make the order
      </button>
    </mat-dialog-actions>
  `,
})
export class WinDealDialog {
  protected readonly data = inject<WinData>(MAT_DIALOG_DATA);
  private readonly ref =
    inject<MatDialogRef<WinDealDialog, DealOrder>>(MatDialogRef);
  private readonly api = inject(ApiClient);
  protected readonly formStyle = FORM;
  protected readonly override = PRE_OPPORTUNITY_OVERRIDE;
  protected readonly money = rupees;
  protected readonly saving = signal(false);
  protected readonly form = new FormGroup({
    quotationId: new FormControl<number | null>(
      this.data.quotations.find((q) => q.state === 'Accepted')?.id ?? null,
      Validators.required,
    ),
    customerPoNo: new FormControl<string | null>(null),
    customerPoDate: new FormControl<string | null>(null),
    expectedDeliveryDate: new FormControl<string | null>(
      this.data.deal.expectedCloseDate,
    ),
    isPrepaid: new FormControl(false, { nonNullable: true }),
    override: new FormControl(false, { nonNullable: true }),
    remarks: new FormControl<string | null>(null),
  });

  protected isLastStage(): boolean {
    const stages = this.data.deal.stages;
    return stages.length > 0 && stages[stages.length - 1].state === 'Current';
  }

  protected save(): void {
    const v = this.form.getRawValue();
    this.saving.set(true);
    this.api
      .call(convertOpportunityToOrder, {
        opportunityId: this.data.deal.id,
        body: {
          quotationId: v.quotationId as number,
          customerPoNo: v.customerPoNo || null,
          customerPoDate: v.customerPoDate || null,
          expectedDeliveryDate: v.expectedDeliveryDate || null,
          isPrepaid: v.isPrepaid,
          override: v.override,
          remarks: v.remarks || null,
        },
      })
      .subscribe({
        next: (o) => this.ref.close(o),
        error: () => this.saving.set(false),
      });
  }
}

/** The customer's old machine taken in exchange. */
@Component({
  selector: 'trishul-exchange-dialog',
  imports: [
    ReactiveFormsModule,
    MatButton,
    MatDialogTitle,
    MatDialogContent,
    MatDialogActions,
    MatDialogClose,
    MatFormField,
    MatLabel,
    MatInput,
    MatSelect,
    MatOption,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>Exchange machine</h2>
    <mat-dialog-content>
      <form [formGroup]="form" [style]="formStyle">
        <mat-form-field appearance="outline">
          <mat-label>Make</mat-label>
          <input matInput maxlength="60" formControlName="make" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Model</mat-label>
          <input matInput maxlength="60" formControlName="model" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Serial number</mat-label>
          <input matInput maxlength="40" formControlName="serialNumber" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Year of manufacture</mat-label>
          <input
            matInput
            type="number"
            min="1950"
            max="2100"
            formControlName="yearOfManufacture"
          />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Hour meter</mat-label>
          <input
            matInput
            type="number"
            min="0"
            step="0.1"
            formControlName="hmr"
          />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Evaluated value (₹)</mat-label>
          <input
            matInput
            type="number"
            min="0"
            formControlName="evaluatedValue"
          />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Agreed value (₹)</mat-label>
          <input matInput type="number" min="0" formControlName="agreedValue" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Status</mat-label>
          <mat-select formControlName="status">
            @for (s of statuses; track s) {
              <mat-option [value]="s">{{ s }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
      </form>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button mat-dialog-close>Cancel</button>
      <button
        mat-flat-button
        [disabled]="form.invalid || saving()"
        (click)="save()"
      >
        Save
      </button>
    </mat-dialog-actions>
  `,
})
export class ExchangeDialog {
  protected readonly data = inject<{
    dealId: number;
    exchange: ExchangeOut | null;
  }>(MAT_DIALOG_DATA);
  private readonly ref =
    inject<MatDialogRef<ExchangeDialog, ExchangeOut>>(MatDialogRef);
  private readonly api = inject(ApiClient);
  protected readonly formStyle = FORM;
  protected readonly statuses: ExchangeOut['status'][] = [
    'Evaluated',
    'Agreed',
    'Received',
    'Cancelled',
  ];
  protected readonly saving = signal(false);
  private readonly e = this.data.exchange;
  protected readonly form = new FormGroup({
    make: new FormControl(this.e?.make ?? '', {
      nonNullable: true,
      validators: Validators.required,
    }),
    model: new FormControl<string | null>(this.e?.model ?? null),
    serialNumber: new FormControl<string | null>(this.e?.serialNumber ?? null),
    yearOfManufacture: new FormControl<number | null>(
      this.e?.yearOfManufacture ?? null,
    ),
    hmr: new FormControl<number | null>(
      this.e?.hmr ? Number(this.e.hmr) : null,
    ),
    evaluatedValue: new FormControl<number | null>(
      this.e?.evaluatedValue ? Number(this.e.evaluatedValue) : null,
    ),
    agreedValue: new FormControl<number | null>(
      this.e?.agreedValue ? Number(this.e.agreedValue) : null,
    ),
    status: new FormControl<ExchangeOut['status']>(
      this.e?.status ?? 'Evaluated',
      { nonNullable: true },
    ),
  });

  protected save(): void {
    const v = this.form.getRawValue();
    this.saving.set(true);
    this.api
      .call(setOpportunityExchangeMachine, {
        opportunityId: this.data.dealId,
        body: {
          ...v,
          model: v.model || null,
          serialNumber: v.serialNumber || null,
        },
      })
      .subscribe({
        next: (x) => this.ref.close(x),
        error: () => this.saving.set(false),
      });
  }
}

/** Hand the sold machine to the service team. */
@Component({
  selector: 'trishul-installation-dialog',
  imports: [
    ReactiveFormsModule,
    MatButton,
    MatDialogTitle,
    MatDialogContent,
    MatDialogActions,
    MatDialogClose,
    MatFormField,
    MatLabel,
    MatInput,
    MatSelect,
    MatOption,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>Hand over to service</h2>
    <mat-dialog-content>
      <form [formGroup]="form" [style]="formStyle">
        <mat-form-field appearance="outline">
          <mat-label>What is needed</mat-label>
          <mat-select formControlName="callType">
            <mat-option value="INSTALLATION"
              >Installation and commissioning</mat-option
            >
            <mat-option value="PDI">Pre-delivery inspection (PDI)</mat-option>
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Priority</mat-label>
          <mat-select formControlName="priority">
            @for (p of priorities; track p) {
              <mat-option [value]="p">{{ p }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label
            >Site contact phone (default: the deal's contact)</mat-label
          >
          <input matInput formControlName="callerPhone" inputmode="tel" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Notes for the engineer</mat-label>
          <textarea
            matInput
            maxlength="1500"
            rows="3"
            formControlName="notes"
          ></textarea>
        </mat-form-field>
      </form>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button mat-dialog-close>Cancel</button>
      <button
        mat-flat-button
        [disabled]="form.invalid || saving()"
        (click)="save()"
      >
        Log service call
      </button>
    </mat-dialog-actions>
  `,
})
export class InstallationDialog {
  protected readonly dealId = inject<number>(MAT_DIALOG_DATA);
  private readonly ref =
    inject<MatDialogRef<InstallationDialog, DealOrder>>(MatDialogRef);
  private readonly api = inject(ApiClient);
  protected readonly formStyle = FORM;
  protected readonly priorities = [
    'Low',
    'Normal',
    'High',
    'Critical',
  ] as const;
  protected readonly saving = signal(false);
  protected readonly form = new FormGroup({
    callType: new FormControl<'INSTALLATION' | 'PDI'>('INSTALLATION', {
      nonNullable: true,
    }),
    priority: new FormControl<(typeof this.priorities)[number]>('Normal', {
      nonNullable: true,
    }),
    callerPhone: new FormControl<string | null>(
      null,
      Validators.pattern(/^\+?[0-9]{8,14}$/),
    ),
    notes: new FormControl<string | null>(null),
  });

  protected save(): void {
    const v = this.form.getRawValue();
    this.saving.set(true);
    this.api
      .call(requestOpportunityInstallation, {
        opportunityId: this.dealId,
        body: {
          callType: v.callType,
          priority: v.priority,
          callerPhone: v.callerPhone || null,
          notes: v.notes || null,
        },
      })
      .subscribe({
        next: (o) => this.ref.close(o),
        error: () => this.saving.set(false),
      });
  }
}

/** The sales order of a won deal, with what still has to happen: delivery, the old machine, the installation. */
@Component({
  selector: 'trishul-deal-order',
  imports: [DatePipe, RouterLink, MatButton, MatIcon, HasPermission],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: './presales.scss',
  template: `
    @if (isWon() ? order() : null; as o) {
      <div class="card">
        <h2>
          Sales order
          <span class="actions" style="float: right">
            @if (o.status === 'Cancelled') {
              <button
                mat-flat-button
                *trishulHasPermission="manage"
                (click)="reopen()"
              >
                <mat-icon>undo</mat-icon>Reopen the deal
              </button>
            }
            <a mat-stroked-button [routerLink]="['/sales/orders', o.orderId]">
              <mat-icon>open_in_new</mat-icon>Open the order
            </a>
          </span>
        </h2>
        @if (o.status === 'Cancelled') {
          <p class="negative" role="status">
            This order was cancelled in Sales. Reopen the deal to quote and win
            it again; its quotation can then be converted or revised.
          </p>
        }
        <dl class="facts">
          <div>
            <dt>Order</dt>
            <dd>{{ o.orderNo }} · {{ o.status }}</dd>
          </div>
          <div>
            <dt>Total</dt>
            <dd>{{ money(o.total) }}</dd>
          </div>
          <div>
            <dt>Advance on the order</dt>
            <dd>{{ money(o.advanceReceived) }}</dd>
          </div>
          <div>
            <dt>Credit check</dt>
            <dd>{{ o.creditCheckStatus }}</dd>
          </div>
          <div>
            <dt>Payment</dt>
            <dd>
              {{ o.financeMode
              }}{{
                o.financeApplicationNo
                  ? ' · loan ' + o.financeApplicationNo
                  : ''
              }}
            </dd>
          </div>
          <div>
            <dt>Customer PO</dt>
            <dd>{{ o.customerPoNo ?? '—' }}</dd>
          </div>
          <div>
            <dt>Delivery</dt>
            <dd>
              {{
                o.expectedDeliveryDate
                  ? (o.expectedDeliveryDate | date: 'dd MMM yyyy')
                  : '—'
              }}
            </dd>
          </div>
          <div>
            <dt>Installation</dt>
            <dd>
              @if (o.serviceCallId) {
                <a [routerLink]="['/service/calls', o.serviceCallId]">{{
                  o.serviceCallNo
                }}</a>
              } @else {
                Not handed to service yet
              }
            </dd>
          </div>
          <div>
            <dt>Exchange machine</dt>
            <dd>
              @if (o.exchange; as x) {
                {{ x.make }} {{ x.model ?? '' }} · {{ x.status
                }}{{ x.agreedValue ? ' · ' + money(x.agreedValue) : '' }}
              } @else {
                None
              }
            </dd>
          </div>
        </dl>
        <div class="form-actions" style="justify-content: flex-start">
          <button
            mat-stroked-button
            *trishulHasPermission="manage"
            (click)="exchange(o)"
          >
            <mat-icon>swap_horiz</mat-icon
            >{{ o.exchange ? 'Change exchange machine' : 'Exchange machine' }}
          </button>
          @if (!o.serviceCallId) {
            <button
              mat-flat-button
              *trishulHasPermission="manage"
              (click)="handOver()"
            >
              <mat-icon>engineering</mat-icon>Hand over to service
            </button>
          }
        </div>
        <p class="muted">
          Approve the order (credit check), reserve stock and deliver it from
          Sales. Booking advances are already on it.
        </p>
      </div>
    }
  `,
})
export class DealOrderCard {
  private readonly api = inject(ApiClient);
  private readonly dialog = inject(MatDialog);
  readonly deal = input.required<OpportunityDetail>();
  /** Fires when the order changes so the page can refresh what depends on it. */
  readonly changed = output<void>();
  protected readonly manage = PRE_OPPORTUNITY_MANAGE;
  protected readonly money = rupees;
  protected readonly order = signal<DealOrder | null>(null);
  protected readonly isWon = computed(() => this.deal().status === 'Won');

  constructor() {
    // Reload when the deal is won or reopened (the order it points at changes).
    effect(() => {
      void this.deal().wonSalesOrderId;
      untracked(() => this.load());
    });
  }

  private load(): void {
    if (!this.isWon()) return;
    this.api
      .call(getOpportunityOrder, { opportunityId: this.deal().id })
      .subscribe((o) => this.order.set(o ?? null));
  }

  protected reopen(): void {
    const data: ReasonData = {
      title: 'Reopen the deal',
      label: 'Why is the deal open again',
      confirmText: 'Reopen',
      required: true,
    };
    this.dialog
      .open<ReasonDialog, ReasonData, string>(ReasonDialog, { data })
      .afterClosed()
      .subscribe((note) => {
        if (!note) return;
        this.api
          .call(reopenOpportunity, {
            opportunityId: this.deal().id,
            body: { note },
          })
          .subscribe(() => this.changed.emit());
      });
  }

  protected exchange(o: DealOrder): void {
    this.dialog
      .open<
        ExchangeDialog,
        { dealId: number; exchange: ExchangeOut | null },
        ExchangeOut
      >(ExchangeDialog, {
        data: { dealId: this.deal().id, exchange: o.exchange },
      })
      .afterClosed()
      .subscribe((x) => x && this.load());
  }

  protected handOver(): void {
    this.dialog
      .open<InstallationDialog, number, DealOrder>(InstallationDialog, {
        data: this.deal().id,
      })
      .afterClosed()
      .subscribe((x) => {
        if (x) {
          this.order.set(x);
          this.changed.emit();
        }
      });
  }
}
