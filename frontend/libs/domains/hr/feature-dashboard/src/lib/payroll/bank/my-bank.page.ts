import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatIconButton } from '@angular/material/button';
import { MatIcon } from '@angular/material/icon';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatSnackBar } from '@angular/material/snack-bar';
import { BankDetailsApi, BankMine, BankStatus, BankWrite } from '@trishul/hr-data-access';
import { PageHeader } from '@trishul/shared-ui';

@Component({
  selector: 'trishul-my-bank-page',
  imports: [FormsModule, MatIcon, MatIconButton, MatProgressBar, PageHeader],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './my-bank.page.html',
  styleUrl: './my-bank.page.scss',
})
export class MyBankPage {
  private readonly api = inject(BankDetailsApi);
  private readonly snackBar = inject(MatSnackBar);

  protected readonly loading = signal(true);
  protected readonly saving = signal(false);
  protected readonly error = signal('');
  protected readonly record = signal<BankMine | null>(null);
  protected readonly showAccount = signal(false);
  protected readonly showConfirm = signal(false);
  protected holder = '';
  protected bank = '';
  protected branch = '';
  protected account = '';
  protected confirm = '';
  protected ifsc = '';
  protected accountType: BankWrite['accountType'] | '' = '';
  protected accepted = false;
  protected proofName = '';

  constructor() {
    this.reload();
  }

  protected reload(): void {
    this.loading.set(true);
    this.api.mine().subscribe({
      next: (record) => {
        this.record.set(record);
        this.holder = record.accountHolderName ?? '';
        this.bank = record.bankName ?? '';
        this.branch = record.bankBranch ?? '';
        this.account = record.accountNumber ?? '';
        this.confirm = record.accountNumber ?? '';
        this.ifsc = record.ifsc ?? '';
        this.accountType = (record.accountType as BankWrite['accountType'] | null) ?? '';
        this.proofName = record.proofFileName ?? '';
        this.accepted = record.status === 'To Be Reviewed' || record.status === 'Approved';
        this.loading.set(false);
      },
      error: (error: { error?: { detail?: string } }) => {
        this.error.set(this.detail(error, 'Bank details could not be loaded.'));
        this.loading.set(false);
      },
    });
  }

  protected upload(file: File | undefined): void {
    if (!file || !this.record()?.canEdit) return;
    this.saving.set(true);
    this.api.upload(file).subscribe({
      next: (record) => {
        this.record.set(record);
        this.proofName = record.proofFileName ?? file.name;
        this.saving.set(false);
        this.snackBar.open('Bank proof uploaded.', 'OK', { duration: 3000 });
      },
      error: (error: { error?: { detail?: string } }) => {
        this.saving.set(false);
        this.snackBar.open(this.detail(error, 'The proof could not be uploaded.'), 'OK', { duration: 4000 });
      },
    });
  }

  protected save(submit: boolean): void {
    const record = this.record();
    if (!record?.canEdit || this.saving()) return;
    const message = this.invalid(submit);
    if (message) {
      this.error.set(message);
      return;
    }
    if (submit && !record.rowVersion) {
      this.error.set('Save a draft before submitting.');
      return;
    }
    this.saving.set(true);
    this.error.set('');
    const body = this.body();
    const request = submit
      ? this.api.submit(body, record.rowVersion ?? '')
      : this.api.save(body, record.rowVersion);
    request.subscribe({
      next: (saved) => {
        this.record.set(saved);
        this.saving.set(false);
        this.snackBar.open(submit ? 'Bank details submitted.' : 'Draft saved.', 'OK', { duration: 3000 });
      },
      error: (error: { error?: { detail?: string } }) => {
        this.saving.set(false);
        this.error.set(this.detail(error, submit ? 'The bank details could not be submitted.' : 'The draft could not be saved.'));
      },
    });
  }

  protected tone(status: BankStatus): string {
    if (status === 'Approved') return 'ok';
    if (status === 'Rejected') return 'bad';
    if (status === 'To Be Reviewed') return 'info';
    if (status === 'Returned for Correction') return 'warn';
    return 'muted';
  }

  private body(): BankWrite {
    return {
      accountHolderName: this.holder.trim(),
      bankName: this.bank.trim(),
      bankBranch: this.branch.trim(),
      accountNumber: this.account.trim(),
      confirmAccountNumber: this.confirm.trim(),
      ifsc: this.ifsc.trim().toUpperCase(),
      accountType: this.accountType as BankWrite['accountType'],
      confirmed: this.accepted,
    };
  }

  private invalid(submit: boolean): string {
    if (!this.holder.trim() || !this.bank.trim() || !this.branch.trim()) return 'Enter the account holder, bank and branch.';
    if (!/^\d{6,30}$/.test(this.account.trim())) return 'Enter an account number of 6 to 30 digits.';
    if (this.account.trim() !== this.confirm.trim()) return 'Account number and confirmation do not match.';
    if (!/^[A-Z]{4}0[A-Z0-9]{6}$/.test(this.ifsc.trim().toUpperCase())) {
      return 'Enter an 11-character IFSC. This check does not prove who owns the account.';
    }
    if (!this.accountType) return 'Select the account type.';
    if (submit && !this.accepted) return 'Confirm the account details before submitting.';
    return '';
  }

  private detail(error: { error?: { detail?: string } }, fallback: string): string {
    const detail = error.error?.detail;
    return typeof detail === 'string' && detail ? detail : fallback;
  }
}
