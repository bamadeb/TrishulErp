import { DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  signal,
  untracked,
} from '@angular/core';
import {
  MatAutocomplete,
  MatAutocompleteTrigger,
} from '@angular/material/autocomplete';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatCheckbox } from '@angular/material/checkbox';
import { MatDialog } from '@angular/material/dialog';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatSnackBar } from '@angular/material/snack-bar';
import { MatTab, MatTabGroup } from '@angular/material/tabs';
import { RouterLink } from '@angular/router';
import { AccountsContext } from '@trishul/accounts-data-access';
import {
  ApiClient,
  JournalParty,
  OpeningFile,
  OpeningFileError,
  OpeningSummary,
  getOpeningBalances,
  listJournalVoucherParties,
  postOpeningBalances,
  readOpeningFile,
  saveOpeningBills,
  saveOpeningLedgers,
  undoOpeningBalances,
} from '@trishul/core-api';
import { PageHeader, confirmAction } from '@trishul/shared-ui';
import { filter, finalize, switchMap } from 'rxjs';
import { inr } from './ledger.shared';

type PartyType = 'Customer' | 'Supplier';

interface LedgerDraft {
  key: number;
  ledgerId: number | null;
  debit: string;
  credit: string;
  remarks: string;
}

interface BillDraft {
  key: number;
  partyType: PartyType;
  partyId: number | null;
  partyText: string;
  parties: JournalParty[];
  branchId: number | null;
  billNo: string;
  billDate: string;
  dueDate: string;
  amount: string;
  remarks: string;
  settled: number;
}

function round2(n: number): number {
  return Math.round((n + Number.EPSILON) * 100) / 100;
}

function csvCell(value: string | number | null | undefined): string {
  const text = value === null || value === undefined ? '' : String(value);
  return /[",\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

function download(name: string, lines: (string | number | null)[][]): void {
  const body = lines.map((row) => row.map(csvCell).join(',')).join('\r\n');
  const url = URL.createObjectURL(
    new Blob(['﻿' + body], { type: 'text/csv;charset=utf-8' }),
  );
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

/**
 * Accounts › Opening balances: what the books hold on the accounting start date. Ledger balances and the old
 * system's unpaid bills are typed or read from a file; Trishul documents before the start date and inventory's
 * opening stock are added automatically. Posted as one Opening journal; can be undone while the month is open.
 */
@Component({
  selector: 'trishul-opening-balances-page',
  imports: [
    DatePipe,
    RouterLink,
    MatAutocomplete,
    MatAutocompleteTrigger,
    MatButton,
    MatIconButton,
    MatCheckbox,
    MatFormField,
    MatLabel,
    MatIcon,
    MatInput,
    MatSelect,
    MatOption,
    MatProgressBar,
    MatTabGroup,
    MatTab,
    PageHeader,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: '../../../../inventory/data-access/src/lib/inventory.scss',
  styles: `
    .banner {
      display: flex;
      flex-wrap: wrap;
      gap: 8px 24px;
      align-items: center;
      padding: 12px 16px;
      border-radius: 8px;
      margin-bottom: 12px;
      background: var(--mat-sys-surface-container-high);
    }
    .banner.posted {
      background: var(--mat-sys-tertiary-container);
      color: var(--mat-sys-on-tertiary-container);
    }
    .totals {
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(10rem, 1fr));
      gap: 8px 16px;
      margin-bottom: 12px;
    }
    .totals div {
      padding: 8px 12px;
      border-radius: 8px;
      background: var(--mat-sys-surface-container-low);
    }
    .totals strong {
      display: block;
      font-variant-numeric: tabular-nums;
    }
    .warn {
      color: var(--mat-sys-error);
    }
    .warnings {
      margin: 0 0 12px;
      padding-left: 20px;
    }
    .bar {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      align-items: center;
      margin: 12px 0;
    }
    .bar .grow {
      flex: 1;
    }
    td mat-form-field {
      width: 100%;
    }
    td {
      vertical-align: top;
    }
    .ledger {
      min-width: 16rem;
    }
    .small {
      width: 8rem;
    }
    .date {
      width: 9.5rem;
    }
    .errors {
      max-height: 12rem;
      overflow: auto;
      color: var(--mat-sys-error);
    }
    .actions {
      display: flex;
      flex-wrap: wrap;
      gap: 12px;
      align-items: center;
      justify-content: flex-end;
      margin-top: 16px;
    }
    .reason {
      min-width: 20rem;
    }
  `,
  template: `
    <trishul-page-header
      title="Opening balances"
      subtitle="Balances and unpaid bills from the old system on the accounting start date"
    />
    <div class="filters">
      @if ((ctx.companies() ?? []).length > 1) {
        <mat-form-field appearance="outline" subscriptSizing="dynamic">
          <mat-label>Company</mat-label>
          <mat-select
            [value]="ctx.companyId()"
            (valueChange)="ctx.pick($event)"
          >
            @for (c of ctx.companies(); track c.id) {
              <mat-option [value]="c.id"
                >{{ c.code }} · {{ c.legalName }}</mat-option
              >
            }
          </mat-select>
        </mat-form-field>
      }
    </div>
    @if (loading()) {
      <mat-progress-bar mode="indeterminate" />
    }
    @if (summary(); as s) {
      <div class="banner" [class.posted]="s.status === 'Posted'">
        <mat-icon>{{
          s.status === 'Posted' ? 'check_circle' : 'edit_note'
        }}</mat-icon>
        @if (s.status === 'Posted') {
          <span
            >Posted as journal <strong>{{ s.journalNo }}</strong> dated
            {{ s.startDate | date: 'dd MMM yyyy' }}</span
          >
        } @else {
          <span
            >Draft ·
            @if (s.startDate) {
              will post dated
              <strong>{{ s.startDate | date: 'dd MMM yyyy' }}</strong>
            } @else {
              <span class="warn">no accounting start date yet</span> (<a
                routerLink="/accounts/setup/go-live"
                >Go live</a
              >)
            }
          </span>
        }
      </div>
      @if (s.warnings.length) {
        <ul class="warnings warn">
          @for (w of s.warnings; track $index) {
            <li>{{ w }}</li>
          }
        </ul>
      }
      <div class="totals">
        <div>
          Ledgers Dr <strong>{{ money(s.totals.ledgersDebit) }}</strong>
        </div>
        <div>
          Ledgers Cr <strong>{{ money(s.totals.ledgersCredit) }}</strong>
        </div>
        <div>
          Debtors <strong>{{ money(s.totals.debtors) }}</strong>
        </div>
        <div>
          Creditors <strong>{{ money(s.totals.creditors) }}</strong>
        </div>
        <div>
          Stock <strong>{{ money(s.totals.stock) }}</strong>
        </div>
        <div>
          Debit / credit
          <strong
            >{{ money(s.totals.debit) }} / {{ money(s.totals.credit) }}</strong
          >
        </div>
        <div [class.warn]="Number(s.totals.difference) !== 0">
          Difference <strong>{{ money(s.totals.difference) }}</strong>
        </div>
      </div>
      @if (dirty()) {
        <p class="warn">
          Unsaved changes: the totals above are from the last save.
        </p>
      }
      @if (fileErrors().length) {
        <div class="errors">
          <strong>Rows not read from the file:</strong>
          @for (e of fileErrors(); track $index) {
            <div>Row {{ e.row }}: {{ e.message }}</div>
          }
        </div>
      }

      <mat-tab-group
        [selectedIndex]="tab()"
        (selectedIndexChange)="tab.set($event)"
      >
        <mat-tab label="Ledger balances">
          <div class="bar">
            <span class="muted grow"
              >Bank and cash included. Debtors, creditors and stock are not
              typed here: they come from the bills and from inventory.</span
            >
            <button mat-button (click)="ledgerTemplate()">
              <mat-icon>download</mat-icon>Template
            </button>
            @if (s.canEdit) {
              <button mat-button (click)="pick(file)">
                <mat-icon>upload_file</mat-icon>Read file
              </button>
            }
          </div>
          <div class="table-scroll">
            <table class="plain wide">
              <thead>
                <tr>
                  <th>Ledger</th>
                  <th class="num">Debit</th>
                  <th class="num">Credit</th>
                  <th>Remarks</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                @for (l of ledgers(); track l.key; let i = $index) {
                  <tr>
                    <td class="ledger">
                      <mat-form-field
                        appearance="outline"
                        subscriptSizing="dynamic"
                      >
                        <mat-select
                          [value]="l.ledgerId"
                          [disabled]="!s.canEdit"
                          (valueChange)="setLedger(i, { ledgerId: $event })"
                          aria-label="Ledger"
                        >
                          @for (g of s.ledgerOptions; track g.id) {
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
                          aria-label="Debit"
                          [readonly]="!s.canEdit"
                          [value]="l.debit"
                          (input)="
                            setLedgerAmount(
                              i,
                              'debit',
                              $any($event.target).value
                            )
                          "
                        />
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
                          aria-label="Credit"
                          [readonly]="!s.canEdit"
                          [value]="l.credit"
                          (input)="
                            setLedgerAmount(
                              i,
                              'credit',
                              $any($event.target).value
                            )
                          "
                        />
                      </mat-form-field>
                    </td>
                    <td>
                      <mat-form-field
                        appearance="outline"
                        subscriptSizing="dynamic"
                      >
                        <input
                          matInput
                          maxlength="200"
                          aria-label="Remarks"
                          [readonly]="!s.canEdit"
                          [value]="l.remarks"
                          (input)="
                            setLedger(i, {
                              remarks: $any($event.target).value,
                            })
                          "
                        />
                      </mat-form-field>
                    </td>
                    <td>
                      @if (s.canEdit) {
                        <button
                          mat-icon-button
                          aria-label="Remove line"
                          (click)="removeLedger(i)"
                        >
                          <mat-icon>delete</mat-icon>
                        </button>
                      }
                    </td>
                  </tr>
                } @empty {
                  <tr>
                    <td colspan="5" class="empty">No ledger balances.</td>
                  </tr>
                }
              </tbody>
              <tfoot>
                <tr>
                  <td>Total</td>
                  <td class="num">{{ money(ledgerDebit()) }}</td>
                  <td class="num">{{ money(ledgerCredit()) }}</td>
                  <td colspan="2"></td>
                </tr>
              </tfoot>
            </table>
          </div>
          @if (s.canEdit) {
            <div class="bar">
              <button mat-button (click)="addLedger()">
                <mat-icon>add</mat-icon>Add ledger
              </button>
              <span class="grow"></span>
              <button
                mat-flat-button
                [disabled]="!ledgersValid() || busy()"
                (click)="saveLedgers()"
              >
                Save ledger balances
              </button>
            </div>
          }
        </mat-tab>

        <mat-tab [label]="'Old bills (' + bills().length + ')'">
          <div class="bar">
            <span class="muted grow"
              >Unpaid customer invoices and supplier bills from the old system;
              a negative amount is an advance. After posting they can be settled
              in Sales › Allocations and Purchases › Allocations.</span
            >
            <button mat-button (click)="billTemplate()">
              <mat-icon>download</mat-icon>Template
            </button>
            @if (s.canEdit) {
              <button mat-button (click)="pick(file)">
                <mat-icon>upload_file</mat-icon>Read file
              </button>
            }
          </div>
          <div class="table-scroll">
            <table class="plain wide">
              <thead>
                <tr>
                  <th>Type</th>
                  <th>Customer / supplier</th>
                  <th>Branch</th>
                  <th>Bill no</th>
                  <th>Bill date</th>
                  <th>Due</th>
                  <th class="num">Amount</th>
                  @if (s.status === 'Posted') {
                    <th class="num">Settled</th>
                  }
                  <th></th>
                </tr>
              </thead>
              <tbody>
                @for (b of bills(); track b.key; let i = $index) {
                  <tr>
                    <td class="small">
                      <mat-form-field
                        appearance="outline"
                        subscriptSizing="dynamic"
                      >
                        <mat-select
                          [value]="b.partyType"
                          [disabled]="!s.canEdit"
                          (valueChange)="
                            setBill(i, {
                              partyType: $event,
                              partyId: null,
                              partyText: '',
                              parties: [],
                            })
                          "
                          aria-label="Type"
                        >
                          <mat-option value="Customer">Customer</mat-option>
                          <mat-option value="Supplier">Supplier</mat-option>
                        </mat-select>
                      </mat-form-field>
                    </td>
                    <td class="ledger">
                      <mat-form-field
                        appearance="outline"
                        subscriptSizing="dynamic"
                      >
                        <input
                          matInput
                          [attr.aria-label]="b.partyType"
                          [readonly]="!s.canEdit"
                          [value]="b.partyText"
                          [matAutocomplete]="auto"
                          (input)="searchParty(i, $any($event.target).value)"
                        />
                        <mat-autocomplete
                          #auto="matAutocomplete"
                          [displayWith]="partyName"
                          (optionSelected)="
                            setBill(i, {
                              partyId: $event.option.value.id,
                              partyText: $event.option.value.name,
                            })
                          "
                        >
                          @for (p of b.parties; track p.id) {
                            <mat-option [value]="p"
                              >{{ p.name }}
                              @if (p.code) {
                                <span class="muted">· {{ p.code }}</span>
                              }
                            </mat-option>
                          }
                        </mat-autocomplete>
                      </mat-form-field>
                    </td>
                    <td class="small">
                      <mat-form-field
                        appearance="outline"
                        subscriptSizing="dynamic"
                      >
                        <mat-select
                          [value]="b.branchId"
                          [disabled]="!s.canEdit"
                          (valueChange)="setBill(i, { branchId: $event })"
                          aria-label="Branch"
                        >
                          <mat-option [value]="null">—</mat-option>
                          @for (br of s.branches; track br.id) {
                            <mat-option [value]="br.id">{{
                              br.name
                            }}</mat-option>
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
                          maxlength="40"
                          aria-label="Bill no"
                          [readonly]="!s.canEdit"
                          [value]="b.billNo"
                          (input)="
                            setBill(i, { billNo: $any($event.target).value })
                          "
                        />
                      </mat-form-field>
                    </td>
                    <td class="date">
                      <mat-form-field
                        appearance="outline"
                        subscriptSizing="dynamic"
                      >
                        <input
                          matInput
                          type="date"
                          aria-label="Bill date"
                          [readonly]="!s.canEdit"
                          [value]="b.billDate"
                          (change)="
                            setBill(i, { billDate: $any($event.target).value })
                          "
                        />
                      </mat-form-field>
                    </td>
                    <td class="date">
                      <mat-form-field
                        appearance="outline"
                        subscriptSizing="dynamic"
                      >
                        <input
                          matInput
                          type="date"
                          aria-label="Due date"
                          [readonly]="!s.canEdit"
                          [value]="b.dueDate"
                          (change)="
                            setBill(i, { dueDate: $any($event.target).value })
                          "
                        />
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
                          step="0.01"
                          aria-label="Amount"
                          [readonly]="!s.canEdit"
                          [value]="b.amount"
                          (input)="
                            setBill(i, { amount: $any($event.target).value })
                          "
                        />
                      </mat-form-field>
                    </td>
                    @if (s.status === 'Posted') {
                      <td class="num">{{ money(b.settled, true) }}</td>
                    }
                    <td>
                      @if (s.canEdit) {
                        <button
                          mat-icon-button
                          aria-label="Remove bill"
                          (click)="removeBill(i)"
                        >
                          <mat-icon>delete</mat-icon>
                        </button>
                      }
                    </td>
                  </tr>
                } @empty {
                  <tr>
                    <td colspan="9" class="empty">No old bills.</td>
                  </tr>
                }
              </tbody>
            </table>
          </div>
          @if (s.canEdit) {
            <div class="bar">
              <button mat-button (click)="addBill()">
                <mat-icon>add</mat-icon>Add bill
              </button>
              <span class="grow"></span>
              <button
                mat-flat-button
                [disabled]="!billsValid() || busy()"
                (click)="saveBills()"
              >
                Save old bills
              </button>
            </div>
          }
        </mat-tab>

        <mat-tab label="Added automatically">
          <p class="muted">
            Trishul documents dated before the start date never posted, so each
            customer's and supplier's net is added to Debtors / Creditors. Stock
            is inventory's opening stock (Inventory › Opening stock) and any
            stock movement before the start date.
          </p>
          <div class="table-scroll">
            <table class="plain wide">
              <thead>
                <tr>
                  <th>Kind</th>
                  <th>Name</th>
                  <th>Ledger</th>
                  <th class="num">Amount</th>
                  <th>From</th>
                </tr>
              </thead>
              <tbody>
                @for (a of s.automatic; track $index) {
                  <tr>
                    <td>{{ a.kind }}</td>
                    <td>{{ a.name }}</td>
                    <td>{{ a.accountCode }}</td>
                    <td class="num">{{ money(a.amount) }}</td>
                    <td class="muted">{{ a.detail }}</td>
                  </tr>
                } @empty {
                  <tr>
                    <td colspan="5" class="empty">Nothing.</td>
                  </tr>
                }
              </tbody>
            </table>
          </div>
        </mat-tab>
      </mat-tab-group>

      <input
        #file
        type="file"
        hidden
        accept=".xlsx,.xls,.csv"
        (change)="readFile($any($event.target))"
      />

      @if (canManage()) {
        <div class="actions">
          @if (s.status === 'Draft') {
            @if (Number(s.totals.difference) !== 0) {
              <mat-checkbox
                [checked]="toDifference()"
                (change)="toDifference.set($event.checked)"
                >Put the difference ({{ money(s.totals.difference) }}) to
                Opening Balance Difference</mat-checkbox
              >
            }
            <button
              mat-flat-button
              [disabled]="
                busy() ||
                dirty() ||
                !s.startDate ||
                (Number(s.totals.difference) !== 0 && !toDifference())
              "
              (click)="post(s)"
            >
              <mat-icon>publish</mat-icon>Post opening balances
            </button>
          } @else if (undoing()) {
            <mat-form-field
              appearance="outline"
              subscriptSizing="dynamic"
              class="reason"
            >
              <mat-label>Why undo?</mat-label>
              <input
                matInput
                maxlength="300"
                [value]="reason()"
                (input)="reason.set($any($event.target).value)"
              />
            </mat-form-field>
            <button mat-button (click)="undoing.set(false)">Back</button>
            <button
              mat-flat-button
              [disabled]="reason().trim().length < 3 || busy()"
              (click)="undo(s)"
            >
              Undo posting
            </button>
          } @else {
            <button mat-stroked-button (click)="undoing.set(true)">
              <mat-icon>undo</mat-icon>Undo posting
            </button>
          }
        </div>
      }
    }
  `,
})
export class OpeningBalancesPage {
  private readonly api = inject(ApiClient);
  private readonly dialog = inject(MatDialog);
  private readonly snack = inject(MatSnackBar);
  protected readonly ctx = inject(AccountsContext);
  protected readonly money = inr;
  protected readonly Number = Number;

  protected readonly summary = signal<OpeningSummary | null>(null);
  protected readonly loading = signal(false);
  protected readonly busy = signal(false);
  protected readonly tab = signal(0);
  protected readonly ledgers = signal<LedgerDraft[]>([]);
  protected readonly bills = signal<BillDraft[]>([]);
  protected readonly dirty = signal(false);
  protected readonly fileErrors = signal<OpeningFileError[]>([]);
  protected readonly toDifference = signal(false);
  protected readonly undoing = signal(false);
  protected readonly reason = signal('');
  private nextKey = 1;

  /** Post / undo: the same right as editing (the server decides; can_edit is false once posted). */
  protected readonly canManage = computed(() => {
    const s = this.summary();
    return !!s && (s.canEdit || s.status === 'Posted');
  });

  protected readonly ledgerDebit = computed(() =>
    round2(this.ledgers().reduce((t, l) => t + (Number(l.debit) || 0), 0)),
  );
  protected readonly ledgerCredit = computed(() =>
    round2(this.ledgers().reduce((t, l) => t + (Number(l.credit) || 0), 0)),
  );
  protected readonly ledgersValid = computed(() => {
    const ids = this.ledgers().map((l) => l.ledgerId);
    return (
      ids.every((id) => !!id) &&
      new Set(ids).size === ids.length &&
      this.ledgers().every(
        (l) => !(Number(l.debit) > 0 && Number(l.credit) > 0),
      )
    );
  });
  protected readonly billsValid = computed(() =>
    this.bills().every(
      (b) =>
        !!b.partyId &&
        b.billNo.trim() !== '' &&
        !!b.billDate &&
        Number(b.amount) !== 0 &&
        (!b.dueDate || b.dueDate >= b.billDate),
    ),
  );

  protected readonly partyName = (p: JournalParty | string | null): string =>
    typeof p === 'string' ? p : (p?.name ?? '');

  constructor() {
    effect(() => {
      const companyId = this.ctx.companyId();
      untracked(() => this.load(companyId));
    });
  }

  // ---------------------------------------------------------------- ledgers
  protected setLedger(index: number, change: Partial<LedgerDraft>): void {
    this.ledgers.update((rows) =>
      rows.map((r, i) => (i === index ? { ...r, ...change } : r)),
    );
    this.dirty.set(true);
  }

  protected setLedgerAmount(
    index: number,
    side: 'debit' | 'credit',
    value: string,
  ): void {
    const other = side === 'debit' ? 'credit' : 'debit';
    this.setLedger(index, {
      [side]: value,
      ...(Number(value) > 0 ? { [other]: '' } : {}),
    });
  }

  protected addLedger(): void {
    this.ledgers.update((rows) => [
      ...rows,
      {
        key: this.nextKey++,
        ledgerId: null,
        debit: '',
        credit: '',
        remarks: '',
      },
    ]);
  }

  protected removeLedger(index: number): void {
    this.ledgers.update((rows) => rows.filter((_, i) => i !== index));
    this.dirty.set(true);
  }

  protected saveLedgers(): void {
    const companyId = this.ctx.companyId();
    if (!companyId || !this.ledgersValid()) {
      return;
    }
    this.busy.set(true);
    this.api
      .call(saveOpeningLedgers, {
        companyId,
        body: {
          lines: this.ledgers().map((l) => ({
            glAccountId: l.ledgerId as number,
            debit: l.debit || '0',
            credit: l.credit || '0',
            remarks: l.remarks.trim() || null,
          })),
        },
      })
      .pipe(finalize(() => this.busy.set(false)))
      .subscribe((s) => {
        this.apply(s);
        this.snack.open('Ledger balances saved.', 'OK', { duration: 3000 });
      });
  }

  // ---------------------------------------------------------------- bills
  protected setBill(index: number, change: Partial<BillDraft>): void {
    this.bills.update((rows) =>
      rows.map((r, i) => (i === index ? { ...r, ...change } : r)),
    );
    this.dirty.set(true);
  }

  protected searchParty(index: number, text: string): void {
    this.setBill(index, { partyText: text, partyId: null });
    const companyId = this.ctx.companyId();
    if (!companyId || text.trim().length < 2) {
      this.setBill(index, { parties: [] });
      return;
    }
    const row = this.bills()[index];
    this.api
      .call(listJournalVoucherParties, {
        companyId,
        party: row.partyType,
        search: text.trim(),
      })
      .subscribe((parties) =>
        this.bills.update((rows) =>
          rows.map((r) =>
            r.key === row.key && r.partyText === text ? { ...r, parties } : r,
          ),
        ),
      );
  }

  protected addBill(): void {
    this.bills.update((rows) => [
      ...rows,
      {
        key: this.nextKey++,
        partyType: rows.at(-1)?.partyType ?? 'Customer',
        partyId: null,
        partyText: '',
        parties: [],
        branchId: null,
        billNo: '',
        billDate: '',
        dueDate: '',
        amount: '',
        remarks: '',
        settled: 0,
      },
    ]);
  }

  protected removeBill(index: number): void {
    this.bills.update((rows) => rows.filter((_, i) => i !== index));
    this.dirty.set(true);
  }

  protected saveBills(): void {
    const companyId = this.ctx.companyId();
    if (!companyId || !this.billsValid()) {
      return;
    }
    this.busy.set(true);
    this.api
      .call(saveOpeningBills, {
        companyId,
        body: {
          bills: this.bills().map((b) => ({
            partyType: b.partyType,
            partyId: b.partyId as number,
            branchId: b.branchId,
            billNo: b.billNo.trim(),
            billDate: b.billDate,
            dueDate: b.dueDate || null,
            amount: b.amount,
            remarks: b.remarks.trim() || null,
          })),
        },
      })
      .pipe(finalize(() => this.busy.set(false)))
      .subscribe((s) => {
        this.apply(s);
        this.snack.open('Old bills saved.', 'OK', { duration: 3000 });
      });
  }

  // ---------------------------------------------------------------- files
  protected pick(input: HTMLInputElement): void {
    input.value = '';
    input.click();
  }

  protected readFile(input: HTMLInputElement): void {
    const file = input.files?.[0];
    const companyId = this.ctx.companyId();
    if (!file || !companyId) {
      return;
    }
    this.busy.set(true);
    this.api
      .call(readOpeningFile, {
        companyId,
        body: { file: file as unknown as string },
      })
      .pipe(finalize(() => this.busy.set(false)))
      .subscribe((result) => this.takeFile(result));
  }

  private takeFile(result: OpeningFile): void {
    this.fileErrors.set(result.errors);
    if (result.ledgers.length) {
      this.ledgers.set(
        result.ledgers.map((l) => ({
          key: this.nextKey++,
          ledgerId: l.glAccountId,
          debit: Number(l.debit) ? String(l.debit) : '',
          credit: Number(l.credit) ? String(l.credit) : '',
          remarks: l.remarks ?? '',
        })),
      );
      this.tab.set(0);
    }
    if (result.bills.length) {
      this.bills.set(
        result.bills.map((b) => ({
          key: this.nextKey++,
          partyType: b.partyType,
          partyId: b.partyId,
          partyText: b.partyName,
          parties: [],
          branchId: b.branchId,
          billNo: b.billNo,
          billDate: b.billDate,
          dueDate: b.dueDate ?? '',
          amount: String(b.amount),
          remarks: b.remarks ?? '',
          settled: 0,
        })),
      );
      this.tab.set(1);
    }
    const rows = result.ledgers.length + result.bills.length;
    this.dirty.set(rows > 0);
    this.snack.open(
      `${rows} row(s) read${result.errors.length ? `, ${result.errors.length} not read` : ''}. Check them, then save.`,
      'OK',
      { duration: 5000 },
    );
  }

  protected ledgerTemplate(): void {
    const s = this.summary();
    download('opening-ledger-balances.csv', [
      ['Code', 'Name', 'Debit', 'Credit', 'Remarks'],
      ...(s?.ledgerOptions ?? []).map((g) => [
        g.accountCode,
        g.accountName,
        '',
        '',
        '',
      ]),
    ]);
  }

  protected billTemplate(): void {
    download('opening-old-bills.csv', [
      [
        'Party type',
        'Party code',
        'Branch code',
        'Bill no',
        'Bill date',
        'Due date',
        'Amount',
        'Remarks',
      ],
      [
        'Customer',
        'C001',
        '',
        'INV/2025/101',
        '15/02/2026',
        '17/03/2026',
        '40000',
        '',
      ],
      ['Supplier', 'S001', '', 'TH-555', '05/03/2026', '', '12000', ''],
    ]);
  }

  // ---------------------------------------------------------------- post / undo
  protected post(s: OpeningSummary): void {
    const companyId = this.ctx.companyId();
    if (!companyId) {
      return;
    }
    confirmAction(this.dialog, {
      title: 'Post the opening balances?',
      message:
        `One Opening journal dated ${s.startDate} for debit ${this.money(s.totals.debit)} / credit ` +
        `${this.money(s.totals.credit)}. Customers' and suppliers' opening balances in Sales and Purchases ` +
        'are set from their old bills. It can be undone while the month is open.',
      confirmText: 'Post',
    })
      .pipe(
        filter(Boolean),
        switchMap(() => {
          this.busy.set(true);
          return this.api
            .call(postOpeningBalances, {
              companyId,
              body: { differenceToLedger: this.toDifference() },
            })
            .pipe(finalize(() => this.busy.set(false)));
        }),
      )
      .subscribe((summary) => {
        this.apply(summary);
        this.snack.open(`Posted as ${summary.journalNo}.`, 'OK', {
          duration: 4000,
        });
      });
  }

  protected undo(s: OpeningSummary): void {
    const companyId = this.ctx.companyId();
    if (!companyId || s.status !== 'Posted') {
      return;
    }
    this.busy.set(true);
    this.api
      .call(undoOpeningBalances, {
        companyId,
        body: { reason: this.reason().trim() },
      })
      .pipe(finalize(() => this.busy.set(false)))
      .subscribe((summary) => {
        this.apply(summary);
        this.snack.open(
          'Posting undone: the opening balances can be changed.',
          'OK',
          {
            duration: 4000,
          },
        );
      });
  }

  // ---------------------------------------------------------------- load
  private load(companyId: number | null): void {
    this.summary.set(null);
    if (!companyId) {
      return;
    }
    this.loading.set(true);
    this.api
      .call(getOpeningBalances, { companyId })
      .pipe(finalize(() => this.loading.set(false)))
      .subscribe((s) => this.apply(s));
  }

  private apply(s: OpeningSummary): void {
    this.summary.set(s);
    this.dirty.set(false);
    this.fileErrors.set([]);
    this.undoing.set(false);
    this.reason.set('');
    this.toDifference.set(false);
    this.ledgers.set(
      s.ledgers.map((l) => ({
        key: this.nextKey++,
        ledgerId: l.glAccountId,
        debit: Number(l.debit) ? String(l.debit) : '',
        credit: Number(l.credit) ? String(l.credit) : '',
        remarks: l.remarks ?? '',
      })),
    );
    this.bills.set(
      s.bills.map((b) => ({
        key: this.nextKey++,
        partyType: b.partyType,
        partyId: b.partyId,
        partyText: b.partyName,
        parties: [],
        branchId: b.branchId,
        billNo: b.billNo,
        billDate: b.billDate ?? '',
        dueDate: b.dueDate ?? '',
        amount: String(b.amount),
        remarks: b.remarks ?? '',
        settled: Number(b.settled),
      })),
    );
  }
}
