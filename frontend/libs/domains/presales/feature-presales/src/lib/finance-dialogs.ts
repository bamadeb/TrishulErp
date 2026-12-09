import {
  ChangeDetectionStrategy,
  Component,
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
import {
  AdvanceCreate,
  AdvanceSummary,
  ApiClient,
  FinanceApplicationIn,
  FinanceApplicationOut,
  FinancerOut,
  OpportunityDetail,
  ReceiptAccountOption,
  createFinanceApplication,
  createOpportunityAdvance,
  disburseFinanceApplication,
  listReceiptAccounts,
  sanctionFinanceApplication,
  updateFinanceApplication,
  withRowVersion,
} from '@trishul/core-api';

const FORM = 'display: grid; gap: 0.5rem; min-width: 24rem';

export interface ApplicationDialogData {
  deal: OpportunityDetail;
  financers: FinancerOut[];
  /** Set to change an application that is not sanctioned yet. */
  existing?: FinanceApplicationOut;
}

/** Start or change a loan application for a deal. */
@Component({
  selector: 'trishul-finance-application-dialog',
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
    <h2 mat-dialog-title>
      {{
        data.existing
          ? 'Change ' + data.existing.applicationNo
          : 'Loan application'
      }}
    </h2>
    <mat-dialog-content>
      <form [formGroup]="form" [style]="formStyle">
        <mat-form-field appearance="outline">
          <mat-label>Financer</mat-label>
          <mat-select formControlName="financerId">
            @for (f of data.financers; track f.id) {
              <mat-option [value]="f.id"
                >{{ f.name }} ({{ f.financerType }})</mat-option
              >
            }
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Loan amount (₹)</mat-label>
          <input matInput type="number" min="1" formControlName="loanAmount" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Down payment (₹)</mat-label>
          <input matInput type="number" min="0" formControlName="downPayment" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Tenure (months)</mat-label>
          <input
            matInput
            type="number"
            min="1"
            max="360"
            formControlName="tenureMonths"
          />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Interest rate (% a year)</mat-label>
          <input
            matInput
            type="number"
            min="0"
            max="99.99"
            step="0.01"
            formControlName="interestRate"
          />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Financer's reference</mat-label>
          <input matInput maxlength="60" formControlName="financerReference" />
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
export class FinanceApplicationDialog {
  protected readonly data = inject<ApplicationDialogData>(MAT_DIALOG_DATA);
  private readonly ref =
    inject<MatDialogRef<FinanceApplicationDialog, FinanceApplicationOut>>(
      MatDialogRef,
    );
  private readonly api = inject(ApiClient);
  protected readonly formStyle = FORM;
  protected readonly saving = signal(false);
  private readonly e = this.data.existing;
  protected readonly form = new FormGroup({
    financerId: new FormControl<number | null>(
      this.e?.financerId ?? null,
      Validators.required,
    ),
    loanAmount: new FormControl<number | null>(
      this.e ? Number(this.e.loanAmount) : null,
      [Validators.required, Validators.min(1)],
    ),
    downPayment: new FormControl<number | null>(
      this.e?.downPayment ? Number(this.e.downPayment) : null,
      Validators.min(0),
    ),
    tenureMonths: new FormControl<number | null>(this.e?.tenureMonths ?? null, [
      Validators.min(1),
      Validators.max(360),
    ]),
    interestRate: new FormControl<number | null>(
      this.e?.interestRate ? Number(this.e.interestRate) : null,
      [Validators.min(0), Validators.max(99.99)],
    ),
    financerReference: new FormControl<string | null>(
      this.e?.financerReference ?? null,
    ),
  });

  constructor() {
    if (this.e) this.form.controls.financerId.disable();
  }

  protected save(): void {
    const v = this.form.getRawValue();
    const body: FinanceApplicationIn = {
      financerId: (this.e?.financerId ?? v.financerId) as number,
      loanAmount: v.loanAmount as number,
      downPayment: v.downPayment,
      tenureMonths: v.tenureMonths,
      interestRate: v.interestRate,
      financerReference: v.financerReference || null,
    };
    this.saving.set(true);
    const request = this.e
      ? this.api.call(
          updateFinanceApplication,
          { applicationId: this.e.id, body },
          withRowVersion(this.e.rowVersion),
        )
      : this.api.call(createFinanceApplication, {
          opportunityId: this.data.deal.id,
          body,
        });
    request.subscribe({
      next: (a) => this.ref.close(a),
      error: () => this.saving.set(false),
    });
  }
}

/** The financer's sanction. */
@Component({
  selector: 'trishul-sanction-dialog',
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
    <h2 mat-dialog-title>Sanction · {{ app.applicationNo }}</h2>
    <mat-dialog-content>
      <form [formGroup]="form" [style]="formStyle">
        <mat-form-field appearance="outline">
          <mat-label>Sanctioned amount (₹)</mat-label>
          <input
            matInput
            type="number"
            min="1"
            formControlName="sanctionedAmount"
          />
          <mat-hint>Applied for {{ app.loanAmount }}</mat-hint>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Sanction date</mat-label>
          <input matInput type="date" formControlName="sanctionedOn" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Interest rate (% a year)</mat-label>
          <input
            matInput
            type="number"
            min="0"
            max="99.99"
            step="0.01"
            formControlName="interestRate"
          />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Tenure (months)</mat-label>
          <input
            matInput
            type="number"
            min="1"
            max="360"
            formControlName="tenureMonths"
          />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Financer's reference</mat-label>
          <input matInput maxlength="60" formControlName="financerReference" />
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
        Record sanction
      </button>
    </mat-dialog-actions>
  `,
})
export class SanctionDialog {
  protected readonly app = inject<FinanceApplicationOut>(MAT_DIALOG_DATA);
  private readonly ref =
    inject<MatDialogRef<SanctionDialog, FinanceApplicationOut>>(MatDialogRef);
  private readonly api = inject(ApiClient);
  protected readonly formStyle = FORM;
  protected readonly saving = signal(false);
  protected readonly form = new FormGroup({
    sanctionedAmount: new FormControl<number | null>(
      Number(this.app.loanAmount),
      [Validators.required, Validators.min(1)],
    ),
    sanctionedOn: new FormControl<string | null>(
      new Date().toISOString().slice(0, 10),
    ),
    interestRate: new FormControl<number | null>(
      this.app.interestRate ? Number(this.app.interestRate) : null,
    ),
    tenureMonths: new FormControl<number | null>(this.app.tenureMonths),
    financerReference: new FormControl<string | null>(
      this.app.financerReference,
    ),
  });

  protected save(): void {
    const v = this.form.getRawValue();
    this.saving.set(true);
    this.api
      .call(sanctionFinanceApplication, {
        applicationId: this.app.id,
        body: {
          sanctionedAmount: v.sanctionedAmount as number,
          sanctionedOn: v.sanctionedOn || null,
          interestRate: v.interestRate,
          tenureMonths: v.tenureMonths,
          financerReference: v.financerReference || null,
        },
      })
      .subscribe({
        next: (a) => this.ref.close(a),
        error: () => this.saving.set(false),
      });
  }
}

/** The loan paid out by the financer. */
@Component({
  selector: 'trishul-disbursement-dialog',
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
    <h2 mat-dialog-title>Disbursement · {{ app.applicationNo }}</h2>
    <mat-dialog-content>
      <form [formGroup]="form" [style]="formStyle">
        <mat-form-field appearance="outline">
          <mat-label>Amount paid out (₹)</mat-label>
          <input
            matInput
            type="number"
            min="1"
            formControlName="disbursedAmount"
          />
          <mat-hint>Sanctioned {{ app.sanctionedAmount }}</mat-hint>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Date</mat-label>
          <input matInput type="date" formControlName="disbursedOn" />
        </mat-form-field>
        <p class="hint">
          This records the loan on the deal. The money itself is entered by
          accounts as a receipt (payment mode "Finance disbursement") in Sales >
          Receipts.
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
        Record
      </button>
    </mat-dialog-actions>
  `,
})
export class DisbursementDialog {
  protected readonly app = inject<FinanceApplicationOut>(MAT_DIALOG_DATA);
  private readonly ref =
    inject<MatDialogRef<DisbursementDialog, FinanceApplicationOut>>(
      MatDialogRef,
    );
  private readonly api = inject(ApiClient);
  protected readonly formStyle = FORM;
  protected readonly saving = signal(false);
  protected readonly form = new FormGroup({
    disbursedAmount: new FormControl<number | null>(
      this.app.sanctionedAmount ? Number(this.app.sanctionedAmount) : null,
      [Validators.required, Validators.min(1)],
    ),
    disbursedOn: new FormControl<string | null>(
      new Date().toISOString().slice(0, 10),
    ),
  });

  protected save(): void {
    const v = this.form.getRawValue();
    this.saving.set(true);
    this.api
      .call(disburseFinanceApplication, {
        applicationId: this.app.id,
        body: {
          disbursedAmount: v.disbursedAmount as number,
          disbursedOn: v.disbursedOn || null,
        },
      })
      .subscribe({
        next: (a) => this.ref.close(a),
        error: () => this.saving.set(false),
      });
  }
}

/** Take the booking advance: a receipt posted to the customer advance account. */
@Component({
  selector: 'trishul-advance-dialog',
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
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>Booking advance · {{ deal.opportunityNo }}</h2>
    <!-- The padding keeps the first field's label from being clipped. -->
    <mat-dialog-content style="padding-top: 0.5rem">
      <form [formGroup]="form" [style]="formStyle">
        <mat-form-field appearance="outline">
          <mat-label>Amount (₹)</mat-label>
          <input matInput type="number" min="1" formControlName="amount" />
          @if (deal.estimatedValue) {
            <mat-hint>Deal value {{ deal.estimatedValue }}</mat-hint>
          }
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Received on</mat-label>
          <input
            matInput
            type="date"
            formControlName="receiptDate"
            [max]="today"
          />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Payment mode</mat-label>
          <mat-select formControlName="paymentMode">
            @for (m of modes; track m) {
              <mat-option [value]="m">{{ m }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>{{
            form.controls.paymentMode.value === 'Cheque'
              ? 'Cheque number'
              : 'UTR / reference'
          }}</mat-label>
          <input matInput maxlength="40" formControlName="referenceNo" />
        </mat-form-field>
        @if (form.controls.paymentMode.value === 'Cheque') {
          <mat-form-field appearance="outline">
            <mat-label>Cheque date</mat-label>
            <input
              matInput
              type="date"
              formControlName="chequeDate"
              [max]="today"
            />
          </mat-form-field>
          <mat-form-field appearance="outline">
            <mat-label>Customer's bank</mat-label>
            <input matInput maxlength="100" formControlName="bankName" />
          </mat-form-field>
        }
        <mat-form-field appearance="outline">
          <mat-label>Into our account</mat-label>
          <mat-select formControlName="bankAccountId">
            @for (a of accounts() ?? []; track a.id) {
              <mat-option [value]="a.id">{{ a.label }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        @if (accounts()?.length === 0) {
          <p role="alert" style="color: var(--mat-sys-error); margin: 0">
            No bank or cash account is set up for this company. Add one under
            Accounts → Bank and cash accounts, then open this again.
          </p>
        }
        <mat-form-field appearance="outline">
          <mat-label>Remarks</mat-label>
          <input matInput maxlength="300" formControlName="remarks" />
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
        Record advance
      </button>
    </mat-dialog-actions>
  `,
})
export class AdvanceDialog {
  protected readonly deal = inject<OpportunityDetail>(MAT_DIALOG_DATA);
  private readonly ref =
    inject<MatDialogRef<AdvanceDialog, AdvanceSummary>>(MatDialogRef);
  private readonly api = inject(ApiClient);
  protected readonly formStyle = FORM;
  protected readonly modes: AdvanceCreate['paymentMode'][] = [
    'NEFT',
    'RTGS',
    'UPI',
    'Cheque',
    'Cash',
  ];
  protected readonly today = new Date().toISOString().slice(0, 10);
  protected readonly saving = signal(false);
  protected readonly accounts = toSignal(
    this.api.call(listReceiptAccounts, { branchId: this.deal.branchId }),
    // Undefined while loading, so an empty list can be told apart.
  );
  protected readonly form = new FormGroup({
    amount: new FormControl<number | null>(null, [
      Validators.required,
      Validators.min(1),
    ]),
    receiptDate: new FormControl<string | null>(this.today),
    paymentMode: new FormControl<AdvanceCreate['paymentMode']>('NEFT', {
      nonNullable: true,
    }),
    referenceNo: new FormControl<string | null>(null),
    chequeDate: new FormControl<string | null>(null),
    bankName: new FormControl<string | null>(null),
    bankAccountId: new FormControl<number | null>(null, Validators.required),
    remarks: new FormControl<string | null>(null),
  });

  protected save(): void {
    const v = this.form.getRawValue();
    if (v.paymentMode !== 'Cash' && !v.referenceNo) {
      this.form.controls.referenceNo.setErrors({ required: true });
      return;
    }
    const body: AdvanceCreate = {
      amount: v.amount as number,
      receiptDate: v.receiptDate || null,
      paymentMode: v.paymentMode,
      referenceNo: v.referenceNo || null,
      chequeDate:
        v.paymentMode === 'Cheque' ? v.chequeDate || v.receiptDate : null,
      bankName: v.paymentMode === 'Cheque' ? v.bankName || null : null,
      bankAccountId: v.bankAccountId,
      remarks: v.remarks || null,
    };
    this.saving.set(true);
    this.api
      .call(createOpportunityAdvance, { opportunityId: this.deal.id, body })
      .subscribe({
        next: (s) => this.ref.close(s),
        error: () => this.saving.set(false),
      });
  }
}
