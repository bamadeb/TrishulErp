import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  signal,
} from '@angular/core';
import { MatButton, MatIconButton } from '@angular/material/button';
import {
  MatButtonToggle,
  MatButtonToggleGroup,
} from '@angular/material/button-toggle';
import { MatCheckbox } from '@angular/material/checkbox';
import {
  MAT_DIALOG_DATA,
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
import {
  ApiClient,
  VoucherCreate,
  VoucherDetail,
  VoucherOptions,
  createVoucher,
} from '@trishul/core-api';
import { finalize } from 'rxjs';
import { inr } from './ledger.shared';

/** A voucher made from a bank statement line (bank charges, interest ...): matched with the line when it posts. */
export interface VoucherFromLine {
  statementLineId: number;
  bankAccountId: number;
  date: string;
  /** + deposit, - withdrawal. */
  amount: number;
  description: string | null;
  reference: string | null;
}

export interface VoucherFormData {
  companyId: number;
  options: VoucherOptions;
  fromLine?: VoucherFromLine;
}

type VoucherType = VoucherCreate['voucherType'];

interface LineDraft {
  key: number;
  ledgerId: number | null;
  amount: string;
  gstPct: string;
  costCentreId: number | null;
  narration: string;
}

const MODES = ['Cash', 'NEFT', 'RTGS', 'IMPS', 'UPI', 'Cheque', 'Card'];
const RATES = ['0', '5', '12', '18', '28'];

function round2(n: number): number {
  return Math.round((n + Number.EPSILON) * 100) / 100;
}

function today(): string {
  return new Date().toLocaleDateString('en-CA');
}

/** Enter a payment, receipt or contra voucher. Above the approval limit it waits for someone else's approval. */
@Component({
  selector: 'trishul-voucher-form-dialog',
  imports: [
    MatDialogTitle,
    MatDialogContent,
    MatDialogActions,
    MatDialogClose,
    MatButton,
    MatIconButton,
    MatButtonToggleGroup,
    MatButtonToggle,
    MatCheckbox,
    MatFormField,
    MatHint,
    MatLabel,
    MatIcon,
    MatInput,
    MatSelect,
    MatOption,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: '../../../../inventory/data-access/src/lib/inventory.scss',
  styles: `
    mat-dialog-content {
      min-width: min(60rem, 90vw);
    }
    .grid {
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(13rem, 1fr));
      gap: 0 12px;
    }
    .type {
      margin-bottom: 16px;
    }
    .lines td {
      vertical-align: top;
      padding-top: 6px;
    }
    .lines mat-form-field {
      width: 100%;
    }
    .ledger {
      min-width: 16rem;
    }
    .small {
      width: 6.5rem;
    }
    .totals {
      display: flex;
      flex-wrap: wrap;
      justify-content: flex-end;
      gap: 4px 24px;
      margin: 8px 0 16px;
    }
    .totals strong {
      font-variant-numeric: tabular-nums;
    }
    .warn {
      color: var(--mat-sys-error);
    }
  `,
  template: `
    <h2 mat-dialog-title>New voucher</h2>
    <mat-dialog-content>
      @if (fromLine; as f) {
        <p class="muted">
          From the statement line of {{ f.date }}: {{ f.description ?? '' }} ({{
            money(abs(f.amount))
          }}
          {{ f.amount < 0 ? 'withdrawn' : 'deposited' }}). The voucher must come
          to the same amount; it is matched with the line when it posts.
        </p>
      }
      <mat-button-toggle-group
        class="type"
        hideSingleSelectionIndicator
        [value]="type()"
        (change)="type.set($event.value)"
        aria-label="Voucher type"
      >
        <mat-button-toggle value="Payment">Payment</mat-button-toggle>
        <mat-button-toggle value="Receipt">Receipt</mat-button-toggle>
        <mat-button-toggle value="Contra">Contra</mat-button-toggle>
      </mat-button-toggle-group>

      <div class="grid">
        <mat-form-field appearance="outline">
          <mat-label>Date</mat-label>
          <input
            matInput
            type="date"
            [value]="date()"
            (change)="date.set($any($event.target).value)"
          />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>{{ accountLabel() }}</mat-label>
          <mat-select
            [value]="accountId()"
            (valueChange)="accountId.set($event)"
          >
            @for (a of accounts; track a.id) {
              <mat-option [value]="a.id">{{ a.label }}</mat-option>
            }
          </mat-select>
          @if (!accounts.length) {
            <mat-hint class="warn"
              >Add a bank or cash account in Accounts › Bank and cash
              accounts</mat-hint
            >
          }
        </mat-form-field>
        @if (isContra()) {
          <mat-form-field appearance="outline">
            <mat-label>To</mat-label>
            <mat-select
              [value]="toAccountId()"
              (valueChange)="toAccountId.set($event)"
            >
              @for (a of accounts; track a.id) {
                @if (a.id !== accountId()) {
                  <mat-option [value]="a.id">{{ a.label }}</mat-option>
                }
              }
            </mat-select>
          </mat-form-field>
          <mat-form-field appearance="outline">
            <mat-label>Amount</mat-label>
            <input
              matInput
              type="number"
              min="0"
              step="0.01"
              [value]="contraAmount()"
              (input)="contraAmount.set($any($event.target).value)"
            />
          </mat-form-field>
        } @else {
          <mat-form-field appearance="outline">
            <mat-label>{{
              type() === 'Payment' ? 'Paid to' : 'Received from'
            }}</mat-label>
            <input
              matInput
              maxlength="150"
              [value]="party()"
              (input)="party.set($any($event.target).value)"
            />
          </mat-form-field>
        }
        <mat-form-field appearance="outline">
          <mat-label>Mode</mat-label>
          <mat-select [value]="mode()" (valueChange)="mode.set($event)">
            <mat-option [value]="null">—</mat-option>
            @for (m of modes; track m) {
              <mat-option [value]="m">{{ m }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Reference</mat-label>
          <input
            matInput
            maxlength="60"
            [value]="reference()"
            (input)="reference.set($any($event.target).value)"
          />
          <mat-hint>UTR, cheque or bill no</mat-hint>
        </mat-form-field>
      </div>

      @if (!isContra()) {
        <div class="table-scroll">
          <table class="plain wide lines">
            <thead>
              <tr>
                <th>Ledger</th>
                <th class="num">Amount</th>
                <th>GST %</th>
                <th class="num">GST</th>
                <th>Cost centre</th>
                <th>Line note</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              @for (l of lines(); track l.key; let i = $index) {
                <tr>
                  <td class="ledger">
                    <mat-form-field
                      appearance="outline"
                      subscriptSizing="dynamic"
                    >
                      <mat-select
                        [value]="l.ledgerId"
                        (valueChange)="setLine(i, { ledgerId: $event })"
                        aria-label="Ledger"
                      >
                        @for (g of ledgers; track g.id) {
                          <mat-option [value]="g.id"
                            >{{ g.accountCode }} ·
                            {{ g.accountName }}</mat-option
                          >
                        }
                      </mat-select>
                    </mat-form-field>
                  </td>
                  <td class="small">
                    <mat-form-field
                      appearance="outline"
                      subscriptSizing="dynamic"
                    >
                      <input
                        matInput
                        type="number"
                        min="0"
                        step="0.01"
                        aria-label="Amount before GST"
                        [value]="l.amount"
                        (input)="
                          setLine(i, { amount: $any($event.target).value })
                        "
                      />
                    </mat-form-field>
                  </td>
                  <td class="small">
                    <mat-form-field
                      appearance="outline"
                      subscriptSizing="dynamic"
                    >
                      <mat-select
                        [value]="l.gstPct"
                        (valueChange)="setLine(i, { gstPct: $event })"
                        aria-label="GST rate"
                      >
                        @for (r of rates; track r) {
                          <mat-option [value]="r">{{ r }}%</mat-option>
                        }
                      </mat-select>
                    </mat-form-field>
                  </td>
                  <td class="num">{{ money(tax(l), true) }}</td>
                  <td>
                    <mat-form-field
                      appearance="outline"
                      subscriptSizing="dynamic"
                    >
                      <mat-select
                        [value]="l.costCentreId"
                        (valueChange)="setLine(i, { costCentreId: $event })"
                        aria-label="Cost centre"
                      >
                        <mat-option [value]="null">—</mat-option>
                        @for (c of centres; track c.id) {
                          <mat-option [value]="c.id">{{ c.name }}</mat-option>
                        }
                      </mat-select>
                    </mat-form-field>
                  </td>
                  <td>
                    <mat-form-field
                      appearance="outline"
                      subscriptSizing="dynamic"
                    >
                      <input
                        matInput
                        maxlength="300"
                        aria-label="Line note"
                        [value]="l.narration"
                        (input)="
                          setLine(i, { narration: $any($event.target).value })
                        "
                      />
                    </mat-form-field>
                  </td>
                  <td>
                    <button
                      mat-icon-button
                      aria-label="Remove line"
                      [disabled]="lines().length === 1"
                      (click)="removeLine(i)"
                    >
                      <mat-icon>delete</mat-icon>
                    </button>
                  </td>
                </tr>
              }
            </tbody>
          </table>
        </div>
        <button mat-button (click)="addLine()">
          <mat-icon>add</mat-icon>Add line
        </button>
        <div class="grid">
          <mat-checkbox
            [checked]="interState()"
            (change)="interState.set($event.checked)"
            >Inter-state (IGST)</mat-checkbox
          >
          @if (type() === 'Payment') {
            <mat-form-field appearance="outline">
              <mat-label>TDS deducted</mat-label>
              <input
                matInput
                type="number"
                min="0"
                step="0.01"
                [value]="tds()"
                (input)="tds.set($any($event.target).value)"
              />
              <mat-hint>Credited to TDS payable</mat-hint>
            </mat-form-field>
          }
        </div>
        <div class="totals">
          <span
            >Taxable <strong>{{ money(taxable()) }}</strong></span
          >
          <span
            >GST <strong>{{ money(gst()) }}</strong></span
          >
          <span
            >Total <strong>{{ money(total()) }}</strong></span
          >
          @if (type() === 'Payment' && tdsValue() > 0) {
            <span
              >Paid <strong>{{ money(total() - tdsValue()) }}</strong></span
            >
          }
        </div>
      }

      <mat-form-field appearance="outline" class="full">
        <mat-label>Narration</mat-label>
        <textarea
          matInput
          rows="2"
          maxlength="500"
          [value]="narration()"
          (input)="narration.set($any($event.target).value)"
        ></textarea>
      </mat-form-field>
      @if (needsApproval()) {
        <p class="muted">
          Above {{ money(limit) }}: this voucher waits for approval by someone
          else before it posts.
        </p>
      }
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button mat-dialog-close>Cancel</button>
      <button
        mat-flat-button
        [disabled]="!valid() || saving()"
        (click)="save()"
      >
        {{ needsApproval() ? 'Send for approval' : 'Save and post' }}
      </button>
    </mat-dialog-actions>
  `,
})
export class VoucherFormDialog {
  private readonly data = inject<VoucherFormData>(MAT_DIALOG_DATA);
  private readonly ref = inject(MatDialogRef<VoucherFormDialog, VoucherDetail>);
  private readonly api = inject(ApiClient);
  protected readonly money = inr;
  protected readonly modes = MODES;
  protected readonly rates = RATES;
  protected readonly accounts = this.data.options.accounts;
  protected readonly ledgers = this.data.options.ledgers;
  protected readonly centres = this.data.options.costCentres;
  protected readonly limit = Number(this.data.options.approvalLimit);
  protected readonly fromLine = this.data.fromLine ?? null;
  protected readonly abs = Math.abs;

  private nextKey = 1;
  protected readonly type = signal<VoucherType>('Payment');
  protected readonly date = signal(today());
  protected readonly accountId = signal<number | null>(
    this.accounts[0]?.id ?? null,
  );
  protected readonly toAccountId = signal<number | null>(null);
  protected readonly contraAmount = signal('');
  protected readonly party = signal('');
  protected readonly mode = signal<string | null>(null);
  protected readonly reference = signal('');
  protected readonly interState = signal(false);
  protected readonly tds = signal('');
  protected readonly narration = signal('');
  protected readonly lines = signal<LineDraft[]>([this.blank()]);
  protected readonly saving = signal(false);

  constructor() {
    const f = this.fromLine;
    if (f) {
      this.type.set(f.amount < 0 ? 'Payment' : 'Receipt');
      this.date.set(f.date);
      this.accountId.set(f.bankAccountId);
      this.reference.set((f.reference ?? '').slice(0, 60));
      this.narration.set((f.description ?? '').slice(0, 500));
      this.lines.set([{ ...this.blank(), amount: String(Math.abs(f.amount)) }]);
    }
  }

  protected readonly isContra = computed(() => this.type() === 'Contra');
  protected readonly accountLabel = computed(() =>
    this.type() === 'Payment'
      ? 'Paid from'
      : this.type() === 'Receipt'
        ? 'Received into'
        : 'From',
  );
  protected readonly taxable = computed(() =>
    round2(this.lines().reduce((s, l) => s + (Number(l.amount) || 0), 0)),
  );
  protected readonly gst = computed(() =>
    round2(this.lines().reduce((s, l) => s + this.tax(l), 0)),
  );
  protected readonly tdsValue = computed(() =>
    this.type() === 'Payment' ? Number(this.tds()) || 0 : 0,
  );
  protected readonly total = computed(() =>
    this.isContra()
      ? Number(this.contraAmount()) || 0
      : round2(this.taxable() + this.gst()),
  );
  protected readonly needsApproval = computed(() => this.total() > this.limit);
  protected readonly valid = computed(() => {
    if (!this.date() || !this.accountId()) {
      return false;
    }
    if (this.isContra()) {
      return (
        !!this.toAccountId() &&
        this.toAccountId() !== this.accountId() &&
        this.total() > 0
      );
    }
    const lines = this.lines();
    return (
      lines.every((l) => l.ledgerId && Number(l.amount) > 0) &&
      this.tdsValue() >= 0 &&
      this.tdsValue() < this.total()
    );
  });

  protected tax(l: LineDraft): number {
    const amount = Number(l.amount) || 0;
    const rate = Number(l.gstPct) || 0;
    // Same as the server: the line's GST, then split into CGST + SGST (or all IGST).
    return round2((amount * rate) / 100);
  }

  protected setLine(index: number, change: Partial<LineDraft>): void {
    this.lines.update((rows) =>
      rows.map((r, i) => (i === index ? { ...r, ...change } : r)),
    );
  }

  protected addLine(): void {
    this.lines.update((rows) => [...rows, this.blank()]);
  }

  protected removeLine(index: number): void {
    this.lines.update((rows) => rows.filter((_, i) => i !== index));
  }

  protected save(): void {
    if (!this.valid()) {
      return;
    }
    const contra = this.isContra();
    const body: VoucherCreate = {
      companyId: this.data.companyId,
      voucherType: this.type(),
      voucherDate: this.date(),
      bankAccountId: this.accountId() as number,
      toBankAccountId: contra ? this.toAccountId() : null,
      amount: contra ? this.contraAmount() : null,
      partyName: contra ? null : this.party().trim() || null,
      paymentMode: this.mode(),
      referenceNo: this.reference().trim() || null,
      isInterState: !contra && this.interState(),
      tdsAmount: this.type() === 'Payment' ? this.tds() || '0' : '0',
      narration: this.narration().trim() || null,
      statementLineId: this.fromLine?.statementLineId ?? null,
      lines: contra
        ? []
        : this.lines().map((l) => ({
            glAccountId: l.ledgerId as number,
            amount: l.amount,
            gstPct: l.gstPct,
            costCentreId: l.costCentreId,
            narration: l.narration.trim() || null,
          })),
    };
    this.saving.set(true);
    this.api
      .call(createVoucher, { body })
      .pipe(finalize(() => this.saving.set(false)))
      .subscribe((saved) => this.ref.close(saved));
  }

  private blank(): LineDraft {
    return {
      key: this.nextKey++,
      ledgerId: null,
      amount: '',
      gstPct: '0',
      costCentreId: null,
      narration: '',
    };
  }
}
