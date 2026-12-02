import { DatePipe } from '@angular/common';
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
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { Router } from '@angular/router';
import {
  ApiClient,
  BankAccountItem,
  ChequeDetail,
  bankCheque,
  bounceCheque,
  cancelCheque,
  clearCheque,
  depositCheque,
  getCheque,
  listBankAccounts,
} from '@trishul/core-api';
import { StatusBadge, StatusSeverity } from '@trishul/shared-ui';
import { Observable, finalize } from 'rxjs';
import { JournalDialog } from './journal.dialog';
import { inr, sourceLink, sourceName } from './ledger.shared';

export const CHEQUE_STATUS: Record<string, StatusSeverity> = {
  PDC: 'info',
  'In hand': 'warn',
  Deposited: 'info',
  Issued: 'info',
  Cleared: 'success',
  Bounced: 'danger',
  Cancelled: 'contrast',
};

type Action = ChequeDetail['actions'][number];

const LABELS: Record<Action, string> = {
  deposit: 'Deposit',
  clear: 'Cleared',
  bounce: 'Bounced',
  bank: 'Bank it',
  cancel: 'Cancel',
};

function today(): string {
  return new Date().toLocaleDateString('en-CA');
}

/** One cheque: where it came from, its dates, and the next step (deposit, clear, bounce, bank a PDC, cancel). */
@Component({
  selector: 'trishul-cheque-dialog',
  imports: [
    DatePipe,
    MatDialogTitle,
    MatDialogContent,
    MatDialogActions,
    MatDialogClose,
    MatButton,
    MatFormField,
    MatHint,
    MatLabel,
    MatIcon,
    MatInput,
    MatProgressBar,
    MatSelect,
    MatOption,
    StatusBadge,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: '../../../../inventory/data-access/src/lib/inventory.scss',
  styles: `
    mat-dialog-content {
      min-width: min(40rem, 85vw);
    }
    dl {
      display: grid;
      grid-template-columns: max-content 1fr;
      gap: 6px 16px;
      margin: 0 0 12px;
    }
    dt {
      color: var(--mat-sys-on-surface-variant);
    }
    dd {
      margin: 0;
    }
    .form {
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(12rem, 1fr));
      gap: 0 12px;
      margin-top: 8px;
    }
    .wide {
      grid-column: 1 / -1;
    }
    .warn {
      color: var(--mat-sys-error);
    }
  `,
  template: `
    <h2 mat-dialog-title>Cheque {{ cheque()?.chequeNo ?? '' }}</h2>
    <mat-dialog-content>
      @if (!cheque()) {
        <mat-progress-bar mode="indeterminate" />
      }
      @if (cheque(); as c) {
        <dl>
          <dt>Status</dt>
          <dd>
            <trishul-status-badge [status]="c.status" [severities]="severity" />
            @if (c.isDue) {
              <span class="warn"> due to bank</span>
            }
          </dd>
          <dt>{{ c.direction === 'Received' ? 'From' : 'To' }}</dt>
          <dd>{{ c.party ?? '—' }}</dd>
          <dt>Amount</dt>
          <dd>
            <strong>{{ money(c.amount) }}</strong>
          </dd>
          <dt>Cheque date</dt>
          <dd>{{ c.chequeDate | date: 'dd MMM yyyy' }}</dd>
          @if (c.bankName) {
            <dt>Drawn on</dt>
            <dd>{{ c.bankName }}</dd>
          }
          <dt>Our account</dt>
          <dd>{{ c.account ?? '—' }}</dd>
          @if (c.branchName) {
            <dt>Branch</dt>
            <dd>{{ c.branchName }}</dd>
          }
          @if (c.sourceNo) {
            <dt>{{ name(c.sourceDocumentType) }}</dt>
            <dd>{{ c.sourceNo }}</dd>
          }
          @if (c.depositDate) {
            <dt>Deposited</dt>
            <dd>{{ c.depositDate | date: 'dd MMM yyyy' }}</dd>
          }
          @if (c.clearingDate) {
            <dt>Cleared</dt>
            <dd>{{ c.clearingDate | date: 'dd MMM yyyy' }}</dd>
          }
          @if (c.bounceDate) {
            <dt>Bounced</dt>
            <dd>
              {{ c.bounceDate | date: 'dd MMM yyyy' }}: {{ c.bounceReason }}
              @if (Number(c.bankCharges)) {
                · bank charges {{ money(c.bankCharges) }}
              }
            </dd>
          }
          @if (c.remarks) {
            <dt>Remarks</dt>
            <dd>{{ c.remarks }}</dd>
          }
          <dt>Entered</dt>
          <dd class="muted">
            {{ c.enteredBy ?? '' }}
            {{ c.enteredAt | date: 'dd MMM yyyy HH:mm' }}
          </dd>
        </dl>

        @if (action(); as a) {
          <div class="form">
            @if (a !== 'cancel') {
              <mat-form-field appearance="outline">
                <mat-label>{{ dateLabel() }}</mat-label>
                <input
                  matInput
                  type="date"
                  [max]="todayIso"
                  [value]="date()"
                  (change)="date.set($any($event.target).value)"
                />
              </mat-form-field>
            }
            @if (needsAccount()) {
              <mat-form-field appearance="outline">
                <mat-label>Our bank account</mat-label>
                <mat-select
                  [value]="accountId()"
                  (valueChange)="accountId.set($event)"
                >
                  @for (b of banks(); track b.id) {
                    <mat-option [value]="b.id"
                      >{{ b.bankName }}
                      {{ b.accountNumberMasked ?? '' }}</mat-option
                    >
                  }
                </mat-select>
              </mat-form-field>
            }
            @if (a === 'bounce') {
              <mat-form-field appearance="outline">
                <mat-label>Bank charges</mat-label>
                <input
                  matInput
                  type="number"
                  min="0"
                  step="0.01"
                  [value]="charges()"
                  (input)="charges.set($any($event.target).value)"
                />
                <mat-hint>Dr Bank charges / Cr the bank</mat-hint>
              </mat-form-field>
            }
            @if (a === 'bounce' || a === 'cancel') {
              <mat-form-field appearance="outline" class="wide">
                <mat-label>Reason</mat-label>
                <input
                  matInput
                  maxlength="200"
                  [value]="reason()"
                  (input)="reason.set($any($event.target).value)"
                />
              </mat-form-field>
            }
          </div>
          <p class="muted">{{ explain() }}</p>
        }
      }
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      @if (cheque(); as c) {
        @if (action(); as a) {
          <button mat-button (click)="action.set(null)">Back</button>
          <button
            mat-flat-button
            [disabled]="!ready() || busy()"
            (click)="confirm(c, a)"
          >
            {{ confirmLabel() }}
          </button>
        } @else {
          @if (link(c); as route) {
            <button mat-button (click)="go(route)">
              <mat-icon>open_in_new</mat-icon>Open
              {{ name(c.sourceDocumentType).toLowerCase() }}
            </button>
          }
          @if (c.chargesJournalId) {
            <button mat-button (click)="journal(c.chargesJournalId)">
              <mat-icon>receipt_long</mat-icon>Charges journal
            </button>
          }
          @for (a of c.actions; track a) {
            <button mat-stroked-button (click)="start(c, a)">
              {{ labels[a] }}
            </button>
          }
          <button mat-flat-button mat-dialog-close>Close</button>
        }
      }
    </mat-dialog-actions>
  `,
})
export class ChequeDialog {
  private readonly api = inject(ApiClient);
  private readonly dialog = inject(MatDialog);
  private readonly router = inject(Router);
  private readonly ref = inject(MatDialogRef<ChequeDialog>);
  protected readonly cheque = signal<ChequeDetail | null>(null);
  protected readonly action = signal<Action | null>(null);
  protected readonly date = signal(today());
  protected readonly accountId = signal<number | null>(null);
  protected readonly charges = signal('');
  protected readonly reason = signal('');
  protected readonly banks = signal<BankAccountItem[]>([]);
  protected readonly busy = signal(false);
  protected readonly severity = CHEQUE_STATUS;
  protected readonly labels = LABELS;
  protected readonly money = inr;
  protected readonly name = sourceName;
  protected readonly Number = Number;
  protected readonly todayIso = today();
  /** Set once something changed, so the list reloads. */
  changed = false;

  protected readonly needsAccount = computed(() => {
    const a = this.action();
    const c = this.cheque();
    return (a === 'bank' || a === 'deposit') && !!c && !c.bankAccountId;
  });
  protected readonly dateLabel = computed(() => {
    switch (this.action()) {
      case 'deposit':
        return 'Deposited on';
      case 'clear':
        return 'Cleared on';
      case 'bounce':
        return 'Bounced on';
      default:
        return this.cheque()?.direction === 'Received'
          ? 'Receipt date'
          : 'Payment date';
    }
  });
  protected readonly confirmLabel = computed(() => {
    const c = this.cheque();
    switch (this.action()) {
      case 'deposit':
        return 'Mark deposited';
      case 'clear':
        return 'Mark cleared';
      case 'bounce':
        return 'Mark bounced';
      case 'cancel':
        return 'Cancel cheque';
      default:
        return c?.direction === 'Received' ? 'Make receipt' : 'Make payment';
    }
  });
  protected readonly explain = computed(() => {
    const c = this.cheque();
    switch (this.action()) {
      case 'bank':
        return c?.direction === 'Received'
          ? 'Makes an Advance receipt for the customer (allocate it to invoices in Sales › Receipts).'
          : 'Makes a supplier payment (allocate it to bills in Purchases › Payments).';
      case 'bounce':
        return c?.sourceNo
          ? `Undoes ${c.sourceNo}: its allocations come off and its ledger posting is reversed.`
          : '';
      case 'cancel':
        return 'The post-dated cheque is dropped; nothing was posted.';
      default:
        return '';
    }
  });
  protected readonly ready = computed(() => {
    const a = this.action();
    if (a !== 'cancel' && !this.date()) {
      return false;
    }
    if (this.needsAccount() && !this.accountId()) {
      return false;
    }
    if (a === 'bounce' || a === 'cancel') {
      return this.reason().trim().length >= 3;
    }
    return true;
  });

  constructor() {
    const { chequeId } = inject<{ chequeId: number }>(MAT_DIALOG_DATA);
    this.api.call(getCheque, { chequeId }).subscribe((c) => this.cheque.set(c));
  }

  protected start(c: ChequeDetail, a: Action): void {
    this.date.set(today());
    this.reason.set('');
    this.charges.set('');
    this.accountId.set(c.bankAccountId ?? null);
    this.action.set(a);
    if ((a === 'bank' || a === 'deposit') && !c.bankAccountId) {
      this.api
        .call(listBankAccounts, { companyId: c.companyId })
        .subscribe((rows) =>
          this.banks.set(rows.filter((b) => b.accountType !== 'Cash')),
        );
    }
  }

  protected confirm(c: ChequeDetail, a: Action): void {
    const chequeId = c.id;
    const on = this.date();
    let request: Observable<ChequeDetail>;
    switch (a) {
      case 'deposit':
        request = this.api.call(depositCheque, {
          chequeId,
          body: { depositDate: on, bankAccountId: this.accountId() },
        });
        break;
      case 'clear':
        request = this.api.call(clearCheque, {
          chequeId,
          body: { clearingDate: on },
        });
        break;
      case 'bounce':
        request = this.api.call(bounceCheque, {
          chequeId,
          body: {
            bounceDate: on,
            reason: this.reason().trim(),
            bankCharges: this.charges() || '0',
          },
        });
        break;
      case 'bank':
        request = this.api.call(bankCheque, {
          chequeId,
          body: { on, bankAccountId: this.accountId() },
        });
        break;
      default:
        request = this.api.call(cancelCheque, {
          chequeId,
          body: { reason: this.reason().trim() },
        });
    }
    this.busy.set(true);
    request.pipe(finalize(() => this.busy.set(false))).subscribe((saved) => {
      this.changed = true;
      this.action.set(null);
      this.cheque.set(saved);
    });
  }

  protected link(c: ChequeDetail): string[] | null {
    return sourceLink(c.sourceDocumentType, c.sourceDocumentId);
  }

  protected go(route: string[]): void {
    this.ref.close();
    void this.router.navigate(route);
  }

  protected journal(journalId: number): void {
    this.dialog.open(JournalDialog, { data: { journalId } });
  }
}
