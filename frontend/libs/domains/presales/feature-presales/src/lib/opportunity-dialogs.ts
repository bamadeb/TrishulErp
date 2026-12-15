import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  signal,
} from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import {
  FormControl,
  FormGroup,
  ReactiveFormsModule,
  Validators,
} from '@angular/forms';
import { MatButton } from '@angular/material/button';
import {
  MAT_DIALOG_DATA,
  MatDialogActions,
  MatDialogClose,
  MatDialogContent,
  MatDialogRef,
  MatDialogTitle,
} from '@angular/material/dialog';
import { MatFormField, MatHint, MatLabel } from '@angular/material/form-field';
import { MatInput } from '@angular/material/input';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatSlideToggle } from '@angular/material/slide-toggle';
import {
  ApiClient,
  ConvertLead,
  DealItemIn,
  DuplicateMatch,
  LeadDetail,
  OpportunityDetail,
  OpportunityUpdate,
  convertLead,
  findLeadDuplicates,
  updateOpportunity,
  withRowVersion,
} from '@trishul/core-api';
import {
  NO_PRESALES_OPTIONS,
  PresalesLookups,
} from '@trishul/presales-data-access';

import { MachineLinesEditor, linesComplete } from './machine-lines.editor';

const FORM = 'display: grid; gap: 0.5rem; min-width: 24rem';

/** Turn a qualified lead into a deal: pick or create the customer, set the value and the owner. */
@Component({
  selector: 'trishul-convert-lead-dialog',
  imports: [
    ReactiveFormsModule,
    MachineLinesEditor,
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
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>
      {{
        again
          ? 'Another deal for ' + lead.leadNo
          : 'Convert ' + lead.leadNo + ' to a deal'
      }}
    </h2>
    <mat-dialog-content>
      <form [formGroup]="form" [style]="formStyle">
        <trishul-machine-lines [models]="options().models" [(lines)]="lines" />
        @if (again) {
          <p class="muted">
            The deal is for the same customer as this lead's first deal.
          </p>
        } @else {
          <mat-form-field appearance="outline">
            <mat-label>Customer</mat-label>
            <mat-select formControlName="existingCustomerId">
              @if (!lead.customerId) {
                <mat-option [value]="null"
                  >Create a new customer ({{
                    lead.companyName || lead.prospectName
                  }})</mat-option
                >
              }
              @for (c of customers(); track c.id) {
                <mat-option [value]="c.id"
                  >Use existing: {{ c.name
                  }}{{ c.detail ? ' (' + c.detail + ')' : '' }}</mat-option
                >
              }
            </mat-select>
            @if (customers().length) {
              <mat-hint
                >A customer with this phone or GSTIN already exists</mat-hint
              >
            }
          </mat-form-field>
          @if (!form.controls.existingCustomerId.value) {
            <mat-form-field appearance="outline">
              <mat-label>Customer type</mat-label>
              <mat-select formControlName="customerType">
                <mat-option value="Company">Company</mat-option>
                <mat-option value="Contractor">Contractor</mat-option>
                <mat-option value="Individual">Individual</mat-option>
              </mat-select>
            </mat-form-field>
            <mat-form-field appearance="outline">
              <mat-label>GSTIN</mat-label>
              <input matInput formControlName="gstin" maxlength="15" />
            </mat-form-field>
            <mat-form-field appearance="outline">
              <mat-label>Billing address</mat-label>
              <textarea
                matInput
                formControlName="billingAddress"
                maxlength="500"
                rows="2"
              ></textarea>
            </mat-form-field>
          }
        }
        <mat-form-field appearance="outline">
          <mat-label>Estimated value (₹)</mat-label>
          <input
            matInput
            type="number"
            min="0"
            formControlName="estimatedValue"
          />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Expected close</mat-label>
          <input matInput type="date" formControlName="expectedCloseDate" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Payment mode</mat-label>
          <mat-select formControlName="financeMode">
            <mat-option [value]="null">Not decided</mat-option>
            <mat-option value="Cash">Cash</mat-option>
            <mat-option value="Financed">Financed</mat-option>
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Deal owner</mat-label>
          <mat-select formControlName="salespersonEmployeeId">
            <mat-option [value]="null">{{
              lead.assignedToName ?? 'Me'
            }}</mat-option>
            @for (e of options().employees; track e.id) {
              <mat-option [value]="e.id">{{ e.name }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
      </form>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button mat-dialog-close>Cancel</button>
      <button
        mat-flat-button
        [disabled]="saving() || !complete()"
        (click)="save()"
      >
        Create deal
      </button>
    </mat-dialog-actions>
  `,
})
export class ConvertLeadDialog {
  protected readonly lead = inject<LeadDetail>(MAT_DIALOG_DATA);
  private readonly ref =
    inject<MatDialogRef<ConvertLeadDialog, OpportunityDetail>>(MatDialogRef);
  private readonly api = inject(ApiClient);
  protected readonly formStyle = FORM;
  protected readonly options = toSignal(inject(PresalesLookups).options(), {
    initialValue: NO_PRESALES_OPTIONS,
  });
  protected readonly saving = signal(false);
  /** The lead already became a deal: this one is another requirement of the same customer. */
  protected readonly again = this.lead.status === 'Converted';
  protected readonly lines = signal<DealItemIn[]>(
    this.lead.interestedModelId
      ? [
          {
            machineModelId: this.lead.interestedModelId,
            quantity: this.lead.quantity ?? 1,
            expectedUnitPrice: null,
          },
        ]
      : [{ machineModelId: 0, quantity: 1, expectedUnitPrice: null }],
  );
  protected readonly complete = computed(() => linesComplete(this.lines()));
  protected readonly customers = signal<DuplicateMatch[]>([]);
  protected readonly form = new FormGroup({
    existingCustomerId: new FormControl<number | null>(null),
    customerType: new FormControl<'Company' | 'Contractor' | 'Individual'>(
      this.lead.companyName ? 'Company' : 'Individual',
      { nonNullable: true },
    ),
    gstin: new FormControl<string | null>(null),
    billingAddress: new FormControl<string | null>(null),
    estimatedValue: new FormControl<number | null>(null, Validators.min(0)),
    expectedCloseDate: new FormControl<string | null>(
      this.lead.expectedPurchaseMonth,
    ),
    financeMode: new FormControl<'Cash' | 'Financed' | null>(null),
    salespersonEmployeeId: new FormControl<number | null>(null),
  });

  constructor() {
    if (this.lead.customerId) {
      // The enquiry came from a customer we already have: the deal goes on their account.
      this.customers.set([
        {
          id: this.lead.customerId,
          kind: 'Customer',
          name: this.lead.customerName ?? 'Customer',
        } as DuplicateMatch,
      ]);
      this.form.patchValue({ existingCustomerId: this.lead.customerId });
      return;
    }
    if (this.again) return;
    this.api
      .call(findLeadDuplicates, {
        phone: this.lead.phone,
        excludeLeadId: this.lead.id,
      })
      .subscribe((m) => {
        const found = m.filter((x) => x.kind === 'Customer');
        this.customers.set(found);
        if (found.length)
          this.form.patchValue({ existingCustomerId: found[0].id });
      });
  }

  protected save(): void {
    const v = this.form.getRawValue();
    const body: ConvertLead = {
      items: this.lines(),
      existingCustomerId: v.existingCustomerId,
      customerType: v.existingCustomerId ? null : v.customerType,
      gstin: v.gstin || null,
      billingAddress: v.billingAddress || null,
      estimatedValue: v.estimatedValue,
      expectedCloseDate: v.expectedCloseDate || null,
      financeMode: v.financeMode,
      salespersonEmployeeId: v.salespersonEmployeeId,
    };
    this.saving.set(true);
    this.api.call(convertLead, { leadId: this.lead.id, body }).subscribe({
      next: (deal) => this.ref.close(deal),
      error: () => this.saving.set(false),
    });
  }
}

/** Change the commercial details of a deal. */
@Component({
  selector: 'trishul-edit-deal-dialog',
  imports: [
    ReactiveFormsModule,
    MachineLinesEditor,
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
    MatSlideToggle,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>Edit {{ deal.opportunityNo }}</h2>
    <mat-dialog-content>
      <form [formGroup]="form" [style]="formStyle">
        <trishul-machine-lines [models]="models()" [(lines)]="lines" />
        <mat-form-field appearance="outline">
          <mat-label>Estimated value (₹)</mat-label>
          <input
            matInput
            type="number"
            min="0"
            formControlName="estimatedValue"
          />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Chance of winning (%)</mat-label>
          <input
            matInput
            type="number"
            min="0"
            max="100"
            formControlName="probabilityPct"
          />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Expected close</mat-label>
          <input matInput type="date" formControlName="expectedCloseDate" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Payment mode</mat-label>
          <mat-select formControlName="financeMode">
            <mat-option [value]="null">Not decided</mat-option>
            <mat-option value="Cash">Cash</mat-option>
            <mat-option value="Financed">Financed</mat-option>
          </mat-select>
        </mat-form-field>
        <mat-slide-toggle formControlName="isExchangeOffered"
          >Old machine offered in exchange</mat-slide-toggle
        >
        <mat-form-field appearance="outline">
          <mat-label>Main competitor</mat-label>
          <mat-select formControlName="competitorId">
            <mat-option [value]="null">None</mat-option>
            @for (c of options().competitors; track c.id) {
              <mat-option [value]="c.id">{{ c.name }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Competitor price (₹)</mat-label>
          <input
            matInput
            type="number"
            min="0"
            formControlName="competitorPrice"
          />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Deal owner</mat-label>
          <mat-select formControlName="salespersonEmployeeId">
            @for (e of employees; track e.id) {
              <mat-option [value]="e.id">{{ e.name }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
      </form>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button mat-dialog-close>Cancel</button>
      <button
        mat-flat-button
        [disabled]="form.invalid || saving() || !complete()"
        (click)="save()"
      >
        Save
      </button>
    </mat-dialog-actions>
  `,
})
export class EditDealDialog {
  protected readonly deal = inject<OpportunityDetail>(MAT_DIALOG_DATA);
  private readonly ref =
    inject<MatDialogRef<EditDealDialog, OpportunityDetail>>(MatDialogRef);
  private readonly api = inject(ApiClient);
  protected readonly formStyle = FORM;
  protected readonly options = toSignal(inject(PresalesLookups).options(), {
    initialValue: NO_PRESALES_OPTIONS,
  });
  protected readonly models = signal(
    this.options().models.filter(
      (m) => m.principalId === this.deal.principalId,
    ),
  );
  /** The owner may be outside the list the user can pick from (another branch): keep them selectable. */
  protected readonly employees = this.options().employees.some(
    (e) => e.id === this.deal.salespersonEmployeeId,
  )
    ? this.options().employees
    : [
        ...this.options().employees,
        {
          id: this.deal.salespersonEmployeeId,
          name: this.deal.salespersonName,
        },
      ];
  protected readonly saving = signal(false);
  protected readonly lines = signal<DealItemIn[]>(
    this.deal.items.map((i) => ({
      machineModelId: i.machineModelId,
      quantity: i.quantity,
      expectedUnitPrice: num(i.expectedUnitPrice),
      remarks: i.remarks,
    })),
  );
  protected readonly complete = computed(() => linesComplete(this.lines()));
  protected readonly form = new FormGroup({
    estimatedValue: new FormControl<number | null>(
      num(this.deal.estimatedValue),
      Validators.min(0),
    ),
    probabilityPct: new FormControl<number | null>(
      num(this.deal.probabilityPct),
      [Validators.min(0), Validators.max(100)],
    ),
    expectedCloseDate: new FormControl<string | null>(
      this.deal.expectedCloseDate,
    ),
    financeMode: new FormControl<'Cash' | 'Financed' | null>(
      this.deal.financeMode,
    ),
    isExchangeOffered: new FormControl(this.deal.isExchangeOffered, {
      nonNullable: true,
    }),
    competitorId: new FormControl<number | null>(this.deal.competitorId),
    competitorPrice: new FormControl<number | null>(
      num(this.deal.competitorPrice),
      Validators.min(0),
    ),
    salespersonEmployeeId: new FormControl<number>(
      this.deal.salespersonEmployeeId,
      { nonNullable: true },
    ),
  });

  protected save(): void {
    const v = this.form.getRawValue();
    const body: OpportunityUpdate = {
      contactId: this.deal.contactId,
      items: this.lines(),
      estimatedValue: v.estimatedValue,
      probabilityPct: v.probabilityPct,
      expectedCloseDate: v.expectedCloseDate || null,
      financeMode: v.financeMode,
      isExchangeOffered: v.isExchangeOffered,
      competitorId: v.competitorId,
      competitorPrice: v.competitorPrice,
      salespersonEmployeeId: v.salespersonEmployeeId,
    };
    this.saving.set(true);
    this.api
      .call(
        updateOpportunity,
        { opportunityId: this.deal.id, body },
        withRowVersion(this.deal.rowVersion),
      )
      .subscribe({
        next: (d) => this.ref.close(d),
        error: () => this.saving.set(false),
      });
  }
}

function num(value: string | number | null): number | null {
  return value === null ? null : Number(value);
}

export interface ReasonData {
  title: string;
  label: string;
  confirmText: string;
  required: boolean;
  hint?: string;
}

/** A short free-text reason or note. */
@Component({
  selector: 'trishul-reason-dialog',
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
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>{{ data.title }}</h2>
    <mat-dialog-content>
      <mat-form-field appearance="outline" style="min-width: 22rem">
        <mat-label>{{ data.label }}</mat-label>
        <textarea
          matInput
          [formControl]="text"
          maxlength="300"
          rows="3"
        ></textarea>
        @if (data.hint) {
          <mat-hint>{{ data.hint }}</mat-hint>
        }
      </mat-form-field>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button mat-dialog-close>Cancel</button>
      <button
        mat-flat-button
        [disabled]="text.invalid"
        [mat-dialog-close]="text.value ?? ''"
      >
        {{ data.confirmText }}
      </button>
    </mat-dialog-actions>
  `,
})
export class ReasonDialog {
  protected readonly data = inject<ReasonData>(MAT_DIALOG_DATA);
  protected readonly text = new FormControl<string | null>(
    '',
    this.data.required ? Validators.required : [],
  );
}

export interface LoseDealResult {
  reasonLookupId: number;
  lostToCompetitorId: number | null;
  note: string | null;
}

/** Why a deal was lost, and to whom. */
@Component({
  selector: 'trishul-lose-deal-dialog',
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
    <h2 mat-dialog-title>Mark deal as lost</h2>
    <mat-dialog-content>
      <form [formGroup]="form" [style]="formStyle">
        <mat-form-field appearance="outline">
          <mat-label>Reason</mat-label>
          <mat-select formControlName="reasonLookupId">
            @for (r of options().lostReasons; track r.id) {
              <mat-option [value]="r.id">{{ r.label }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Lost to</mat-label>
          <mat-select formControlName="lostToCompetitorId">
            <mat-option [value]="null">Nobody / not known</mat-option>
            @for (c of options().competitors; track c.id) {
              <mat-option [value]="c.id">{{ c.name }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Note</mat-label>
          <textarea
            matInput
            formControlName="note"
            maxlength="300"
            rows="3"
          ></textarea>
        </mat-form-field>
      </form>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button mat-dialog-close>Cancel</button>
      <button
        mat-flat-button
        [disabled]="form.invalid"
        [mat-dialog-close]="result()"
      >
        Mark as lost
      </button>
    </mat-dialog-actions>
  `,
})
export class LoseDealDialog {
  protected readonly formStyle = FORM;
  protected readonly options = toSignal(inject(PresalesLookups).options(), {
    initialValue: NO_PRESALES_OPTIONS,
  });
  protected readonly form = new FormGroup({
    reasonLookupId: new FormControl<number | null>(null, Validators.required),
    lostToCompetitorId: new FormControl<number | null>(null),
    note: new FormControl<string | null>(null),
  });

  protected result(): LoseDealResult {
    const v = this.form.getRawValue();
    return {
      reasonLookupId: v.reasonLookupId as number,
      lostToCompetitorId: v.lostToCompetitorId,
      note: v.note || null,
    };
  }
}
