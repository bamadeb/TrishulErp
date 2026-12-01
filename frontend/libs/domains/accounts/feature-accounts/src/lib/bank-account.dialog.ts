import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  signal,
} from '@angular/core';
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
  ApiClient,
  BankAccountItem,
  LedgerItem,
  OptionItem,
  createBankAccount,
  updateBankAccount,
  withRowVersion,
} from '@trishul/core-api';
import { finalize } from 'rxjs';

export interface BankAccountDialogData {
  companyId: number;
  branches: OptionItem[];
  /** Unused Bank / Cash ledgers that a new account may take over. */
  freeLedgers: LedgerItem[];
  /** Editing this account (opened with its full number); empty = a new one. */
  account?: BankAccountItem;
}

type AccountType = BankAccountItem['accountType'];
const TYPES: AccountType[] = [
  'Current',
  'Savings',
  'Cash credit',
  'Overdraft',
  'Cash',
];
const IFSC = /^[A-Z]{4}0[A-Z0-9]{6}$/;
const NUMBER = /^[0-9A-Za-z-]{4,30}$/;

/** Add a bank or cash account (a new ledger is made for it unless an unused one is picked), or edit its details. */
@Component({
  selector: 'trishul-bank-account-dialog',
  imports: [
    MatDialogTitle,
    MatDialogContent,
    MatDialogActions,
    MatDialogClose,
    MatButton,
    MatFormField,
    MatLabel,
    MatHint,
    MatInput,
    MatSelect,
    MatOption,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styles: `
    mat-dialog-content {
      display: flex;
      flex-direction: column;
      gap: 4px;
      min-width: min(30rem, 80vw);
    }
  `,
  template: `
    <h2 mat-dialog-title>
      {{
        data.account
          ? 'Edit ' + data.account.ledgerName
          : 'Add bank or cash account'
      }}
    </h2>
    <mat-dialog-content>
      @if (!data.account) {
        <mat-form-field appearance="outline">
          <mat-label>Account type</mat-label>
          <mat-select [value]="type()" (valueChange)="pickType($event)">
            @for (t of types; track t) {
              <mat-option [value]="t">{{ t }}</mat-option>
            }
          </mat-select>
          <mat-hint>{{ typeHint() }}</mat-hint>
        </mat-form-field>
      }
      <mat-form-field appearance="outline">
        <mat-label>{{ isCash() ? 'Name' : 'Bank' }}</mat-label>
        <input
          matInput
          maxlength="100"
          [value]="bankName()"
          (input)="bankName.set($any($event.target).value)"
        />
      </mat-form-field>
      @if (!isCash()) {
        <mat-form-field appearance="outline">
          <mat-label>Account number</mat-label>
          <input
            matInput
            maxlength="30"
            autocomplete="off"
            [value]="accountNumber()"
            (input)="accountNumber.set($any($event.target).value.trim())"
          />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>IFSC</mat-label>
          <input
            matInput
            maxlength="11"
            [value]="ifsc()"
            (input)="ifsc.set($any($event.target).value.toUpperCase().trim())"
          />
          <mat-hint>{{ ifscHint() }}</mat-hint>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Bank branch</mat-label>
          <input
            matInput
            maxlength="100"
            [value]="bankBranch()"
            (input)="bankBranch.set($any($event.target).value)"
          />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Name on the account</mat-label>
          <input
            matInput
            maxlength="150"
            [value]="accountName()"
            (input)="accountName.set($any($event.target).value)"
          />
        </mat-form-field>
      }
      <mat-form-field appearance="outline">
        <mat-label>Our branch</mat-label>
        <mat-select [value]="branchId()" (valueChange)="branchId.set($event)">
          <mat-option [value]="null">Company-wide</mat-option>
          @for (b of data.branches; track b.id) {
            <mat-option [value]="b.id">{{ b.name }}</mat-option>
          }
        </mat-select>
      </mat-form-field>
      @if (!data.account) {
        <mat-form-field appearance="outline">
          <mat-label>Ledger</mat-label>
          <mat-select [value]="ledgerId()" (valueChange)="ledgerId.set($event)">
            <mat-option [value]="null">Make a new ledger for it</mat-option>
            @for (l of ledgerChoices(); track l.id) {
              <mat-option [value]="l.id"
                >{{ l.accountCode }} · {{ l.accountName }}</mat-option
              >
            }
          </mat-select>
        </mat-form-field>
      }
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button mat-dialog-close>Cancel</button>
      <button
        mat-flat-button
        [disabled]="!valid() || saving()"
        (click)="save()"
      >
        Save
      </button>
    </mat-dialog-actions>
  `,
})
export class BankAccountDialog {
  protected readonly data = inject<BankAccountDialogData>(MAT_DIALOG_DATA);
  private readonly ref = inject(
    MatDialogRef<BankAccountDialog, BankAccountItem>,
  );
  private readonly api = inject(ApiClient);
  protected readonly types = TYPES;

  private readonly a = this.data.account;
  protected readonly type = signal<AccountType>(
    this.a?.accountType ?? 'Current',
  );
  protected readonly bankName = signal(this.a?.bankName ?? '');
  protected readonly accountNumber = signal(this.a?.accountNumber ?? '');
  protected readonly ifsc = signal(this.a?.ifsc ?? '');
  protected readonly bankBranch = signal(this.a?.bankBranch ?? '');
  protected readonly accountName = signal(this.a?.accountName ?? '');
  protected readonly branchId = signal<number | null>(this.a?.branchId ?? null);
  protected readonly ledgerId = signal<number | null>(null);
  protected readonly saving = signal(false);

  protected readonly isCash = computed(() => this.type() === 'Cash');
  protected readonly typeHint = computed(() =>
    this.isCash()
      ? 'A cash box, usually one per branch'
      : this.type() === 'Cash credit' || this.type() === 'Overdraft'
        ? 'Its ledger goes under Bank OD Accounts (a liability)'
        : 'Its ledger goes under Bank Accounts',
  );
  protected readonly ifscHint = computed(() =>
    this.ifsc() && !IFSC.test(this.ifsc())
      ? '11 characters: 4 letters, 0, then 6 letters or digits'
      : 'e.g. SBIN0001234',
  );
  protected readonly ledgerChoices = computed(() =>
    this.data.freeLedgers.filter((l) =>
      this.isCash() ? l.accountType === 'Cash' : l.accountType === 'Bank',
    ),
  );
  protected readonly valid = computed(() => {
    if (!this.bankName().trim()) {
      return false;
    }
    if (this.isCash()) {
      return true;
    }
    return (
      NUMBER.test(this.accountNumber()) &&
      (!this.ifsc() || IFSC.test(this.ifsc()))
    );
  });

  protected pickType(type: AccountType): void {
    this.type.set(type);
    this.ledgerId.set(null);
    if (type === 'Cash' && !this.bankName()) {
      this.bankName.set('Cash');
    }
  }

  protected save(): void {
    if (!this.valid()) {
      return;
    }
    const cash = this.isCash();
    const details = {
      bankName: this.bankName().trim(),
      branchId: this.branchId(),
      accountName: this.accountName().trim() || null,
      accountNumber: cash ? null : this.accountNumber() || null,
      ifsc: cash ? null : this.ifsc() || null,
      bankBranch: cash ? null : this.bankBranch().trim() || null,
    };
    this.saving.set(true);
    const request = this.a
      ? this.api.call(
          updateBankAccount,
          { bankAccountId: this.a.id, body: details },
          withRowVersion(this.a.rowVersion),
        )
      : this.api.call(createBankAccount, {
          body: {
            ...details,
            companyId: this.data.companyId,
            accountType: this.type(),
            glAccountId: this.ledgerId(),
          },
        });
    request
      .pipe(finalize(() => this.saving.set(false)))
      .subscribe((saved) => this.ref.close(saved));
  }
}
