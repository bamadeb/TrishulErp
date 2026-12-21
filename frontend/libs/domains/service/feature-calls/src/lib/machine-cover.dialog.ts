import {
  ChangeDetectionStrategy,
  Component,
  inject,
  signal,
} from '@angular/core';
import {
  AbstractControl,
  FormControl,
  FormGroup,
  ReactiveFormsModule,
  ValidationErrors,
  Validators,
} from '@angular/forms';
import { MatButtonModule } from '@angular/material/button';
import {
  MAT_DIALOG_DATA,
  MatDialog,
  MatDialogModule,
  MatDialogRef,
} from '@angular/material/dialog';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatInputModule } from '@angular/material/input';
import { MatSelectModule } from '@angular/material/select';
import {
  ApiClient,
  FinancerOption,
  MachineCover,
  MachineFinanceOut,
  MachineInsuranceOut,
  addMachineFinance,
  addMachineInsurance,
  updateMachineFinance,
  updateMachineInsurance,
  withRowVersion,
} from '@trishul/core-api';
import { EMPTY, Observable, catchError, finalize } from 'rxjs';

export type MachineCoverDialogData =
  | {
      kind: 'insurance';
      machineId: number;
      serialNumber: string;
      policy?: MachineInsuranceOut;
    }
  | {
      kind: 'finance';
      machineId: number;
      serialNumber: string;
      financers: FinancerOption[];
      loan?: MachineFinanceOut;
    };

export const COVER_TYPES = [
  'Comprehensive',
  'Third party',
  'Fire and theft',
  'Other',
] as const;

/** Start (or first EMI) date not after the end date. */
function datesInOrder(group: AbstractControl): ValidationErrors | null {
  const start = group.get('startDate')?.value as string | null;
  const end = group.get('endDate')?.value as string | null;
  return start && end && start > end ? { datesOutOfOrder: true } : null;
}

function text(value: string | null | undefined): string | null {
  return value?.trim() || null;
}

function money(value: string | null | undefined): string | null {
  const v = value?.toString().trim();
  return v ? v : null;
}

const MONEY = Validators.pattern(/^\d{1,16}(\.\d{1,2})?$/);

/** Add or correct an insurance policy or a loan on a machine. Closes with the machine's updated cover. */
@Component({
  selector: 'trishul-machine-cover-dialog',
  imports: [
    ReactiveFormsModule,
    MatDialogModule,
    MatFormFieldModule,
    MatInputModule,
    MatSelectModule,
    MatButtonModule,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>{{ title }}</h2>
    <mat-dialog-content>
      <p class="sub">Machine {{ data.serialNumber }}</p>
      @if (data.kind === 'insurance') {
        <form
          [formGroup]="insurance"
          class="grid"
          id="cover-form"
          (ngSubmit)="save()"
        >
          <mat-form-field appearance="outline" class="wide">
            <mat-label>Insurer</mat-label>
            <input matInput formControlName="insurerName" maxlength="120" />
            @if (insurance.controls.insurerName.hasError('required')) {
              <mat-error>Enter the insurance company.</mat-error>
            }
          </mat-form-field>
          <mat-form-field appearance="outline">
            <mat-label>Policy number</mat-label>
            <input matInput formControlName="policyNumber" maxlength="60" />
          </mat-form-field>
          <mat-form-field appearance="outline">
            <mat-label>Cover</mat-label>
            <mat-select formControlName="coverType">
              <mat-option [value]="null">—</mat-option>
              @for (c of coverTypes; track c) {
                <mat-option [value]="c">{{ c }}</mat-option>
              }
            </mat-select>
          </mat-form-field>
          <mat-form-field appearance="outline">
            <mat-label>From</mat-label>
            <input matInput type="date" formControlName="startDate" />
          </mat-form-field>
          <mat-form-field appearance="outline">
            <mat-label>To (expiry)</mat-label>
            <input matInput type="date" formControlName="endDate" />
            @if (insurance.controls.endDate.hasError('required')) {
              <mat-error>Enter the expiry date.</mat-error>
            }
          </mat-form-field>
          <mat-form-field appearance="outline">
            <mat-label>Insured value (₹)</mat-label>
            <input
              matInput
              inputmode="decimal"
              formControlName="insuredValue"
            />
            @if (insurance.controls.insuredValue.invalid) {
              <mat-error>Amount, up to 2 decimals.</mat-error>
            }
          </mat-form-field>
          <mat-form-field appearance="outline">
            <mat-label>Premium (₹)</mat-label>
            <input matInput inputmode="decimal" formControlName="premium" />
            @if (insurance.controls.premium.invalid) {
              <mat-error>Amount, up to 2 decimals.</mat-error>
            }
          </mat-form-field>
          <mat-form-field appearance="outline" class="wide">
            <mat-label>Remarks</mat-label>
            <textarea
              matInput
              rows="2"
              formControlName="remarks"
              maxlength="500"
            ></textarea>
          </mat-form-field>
          @if (insurance.hasError('datesOutOfOrder')) {
            <p class="error wide">The start date is after the expiry date.</p>
          }
        </form>
      } @else {
        <form
          [formGroup]="finance"
          class="grid"
          id="cover-form"
          (ngSubmit)="save()"
        >
          <mat-form-field appearance="outline" class="wide">
            <mat-label>Financer</mat-label>
            <mat-select formControlName="financerId">
              @for (f of financers; track f.id) {
                <mat-option [value]="f.id"
                  >{{ f.name }} · {{ f.financerType }}</mat-option
                >
              }
            </mat-select>
            @if (finance.controls.financerId.hasError('required')) {
              <mat-error>Pick the bank or NBFC.</mat-error>
            }
          </mat-form-field>
          <mat-form-field appearance="outline">
            <mat-label>Loan account no.</mat-label>
            <input matInput formControlName="loanAccountNo" maxlength="60" />
          </mat-form-field>
          <mat-form-field appearance="outline">
            <mat-label>Loan amount (₹)</mat-label>
            <input matInput inputmode="decimal" formControlName="loanAmount" />
            @if (finance.controls.loanAmount.invalid) {
              <mat-error>Amount, up to 2 decimals.</mat-error>
            }
          </mat-form-field>
          <mat-form-field appearance="outline">
            <mat-label>EMI (₹)</mat-label>
            <input matInput inputmode="decimal" formControlName="emiAmount" />
            @if (finance.controls.emiAmount.invalid) {
              <mat-error>Amount, up to 2 decimals.</mat-error>
            }
          </mat-form-field>
          <mat-form-field appearance="outline">
            <mat-label>First EMI</mat-label>
            <input matInput type="date" formControlName="startDate" />
          </mat-form-field>
          <mat-form-field appearance="outline">
            <mat-label>Last EMI</mat-label>
            <input matInput type="date" formControlName="endDate" />
            @if (finance.controls.endDate.hasError('required')) {
              <mat-error>Enter the last EMI date.</mat-error>
            }
          </mat-form-field>
          <mat-form-field appearance="outline">
            <mat-label>Paid off on</mat-label>
            <input matInput type="date" formControlName="closedOn" />
            <mat-hint>Only when the loan is closed</mat-hint>
          </mat-form-field>
          <mat-form-field appearance="outline" class="wide">
            <mat-label>Remarks</mat-label>
            <textarea
              matInput
              rows="2"
              formControlName="remarks"
              maxlength="500"
            ></textarea>
          </mat-form-field>
          @if (finance.hasError('datesOutOfOrder')) {
            <p class="error wide">The first EMI is after the last EMI.</p>
          }
        </form>
      }
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button type="button" mat-dialog-close>Cancel</button>
      <button
        mat-flat-button
        type="submit"
        form="cover-form"
        [disabled]="saving()"
      >
        {{ editing ? 'Save' : 'Add' }}
      </button>
    </mat-dialog-actions>
  `,
  styles: `
    .sub {
      margin: 0 0 12px;
      color: var(--mat-sys-on-surface-variant);
    }
    .grid {
      display: grid;
      grid-template-columns: 1fr 1fr;
      column-gap: 12px;
    }
    .wide {
      grid-column: 1 / -1;
    }
    .error {
      margin: 0 0 8px;
      color: var(--mat-sys-error);
    }
  `,
})
export class MachineCoverDialog {
  protected readonly data = inject<MachineCoverDialogData>(MAT_DIALOG_DATA);
  private readonly ref = inject(MatDialogRef<MachineCoverDialog, MachineCover>);
  private readonly api = inject(ApiClient);

  protected readonly saving = signal(false);
  protected readonly coverTypes = COVER_TYPES;
  protected readonly financers =
    this.data.kind === 'finance' ? this.data.financers : [];
  protected readonly editing =
    this.data.kind === 'insurance' ? !!this.data.policy : !!this.data.loan;
  protected readonly title =
    this.data.kind === 'insurance'
      ? this.editing
        ? 'Change insurance policy'
        : 'Add insurance policy'
      : this.editing
        ? 'Change loan'
        : 'Add loan';

  protected readonly insurance = new FormGroup(
    {
      insurerName: new FormControl('', {
        nonNullable: true,
        validators: [Validators.required, Validators.maxLength(120)],
      }),
      policyNumber: new FormControl<string | null>(null),
      coverType: new FormControl<string | null>(null),
      startDate: new FormControl<string | null>(null),
      endDate: new FormControl<string | null>(null, Validators.required),
      insuredValue: new FormControl<string | null>(null, MONEY),
      premium: new FormControl<string | null>(null, MONEY),
      remarks: new FormControl<string | null>(null),
    },
    { validators: datesInOrder },
  );

  protected readonly finance = new FormGroup(
    {
      financerId: new FormControl<number | null>(null, Validators.required),
      loanAccountNo: new FormControl<string | null>(null),
      loanAmount: new FormControl<string | null>(null, MONEY),
      emiAmount: new FormControl<string | null>(null, MONEY),
      startDate: new FormControl<string | null>(null),
      endDate: new FormControl<string | null>(null, Validators.required),
      closedOn: new FormControl<string | null>(null),
      remarks: new FormControl<string | null>(null),
    },
    { validators: datesInOrder },
  );

  constructor() {
    if (this.data.kind === 'insurance' && this.data.policy) {
      const p = this.data.policy;
      this.insurance.setValue({
        insurerName: p.insurerName,
        policyNumber: p.policyNumber,
        coverType: p.coverType,
        startDate: p.startDate,
        endDate: p.endDate,
        insuredValue: p.insuredValue,
        premium: p.premium,
        remarks: p.remarks,
      });
    }
    if (this.data.kind === 'finance' && this.data.loan) {
      const l = this.data.loan;
      this.finance.setValue({
        financerId: l.financerId,
        loanAccountNo: l.loanAccountNo,
        loanAmount: l.loanAmount,
        emiAmount: l.emiAmount,
        startDate: l.startDate,
        endDate: l.endDate,
        closedOn: l.closedOn,
        remarks: l.remarks,
      });
    }
  }

  protected save(): void {
    const form = this.data.kind === 'insurance' ? this.insurance : this.finance;
    form.markAllAsTouched();
    if (form.invalid || this.saving()) return;
    this.saving.set(true);
    this.request()
      .pipe(
        finalize(() => this.saving.set(false)),
        catchError(() => EMPTY), // the error toast has been shown
      )
      .subscribe((cover) => this.ref.close(cover));
  }

  private request(): Observable<MachineCover> {
    const d = this.data;
    if (d.kind === 'insurance') {
      const v = this.insurance.getRawValue();
      const body = {
        insurerName: v.insurerName.trim(),
        policyNumber: text(v.policyNumber),
        coverType: v.coverType,
        startDate: v.startDate || null,
        endDate: v.endDate as string,
        insuredValue: money(v.insuredValue),
        premium: money(v.premium),
        remarks: text(v.remarks),
      };
      return d.policy
        ? this.api.call(
            updateMachineInsurance,
            { insuranceId: d.policy.id, body },
            withRowVersion(d.policy.rowVersion),
          )
        : this.api.call(addMachineInsurance, { machineId: d.machineId, body });
    }
    const v = this.finance.getRawValue();
    const body = {
      financerId: v.financerId as number,
      loanAccountNo: text(v.loanAccountNo),
      loanAmount: money(v.loanAmount),
      emiAmount: money(v.emiAmount),
      startDate: v.startDate || null,
      endDate: v.endDate as string,
      closedOn: v.closedOn || null,
      remarks: text(v.remarks),
    };
    return d.loan
      ? this.api.call(
          updateMachineFinance,
          { financeId: d.loan.id, body },
          withRowVersion(d.loan.rowVersion),
        )
      : this.api.call(addMachineFinance, { machineId: d.machineId, body });
  }
}

export function openMachineCoverDialog(
  dialog: MatDialog,
  data: MachineCoverDialogData,
): Observable<MachineCover | undefined> {
  return dialog
    .open<MachineCoverDialog, MachineCoverDialogData, MachineCover>(
      MachineCoverDialog,
      { data, width: '36rem', autoFocus: 'first-tabbable' },
    )
    .afterClosed();
}
