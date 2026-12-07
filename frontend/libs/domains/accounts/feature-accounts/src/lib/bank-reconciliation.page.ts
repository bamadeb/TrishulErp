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
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { MatButton, MatIconButton } from '@angular/material/button';
import {
  MatButtonToggle,
  MatButtonToggleGroup,
} from '@angular/material/button-toggle';
import { MatCheckbox } from '@angular/material/checkbox';
import { MatDialog } from '@angular/material/dialog';
import {
  MatFormField,
  MatLabel,
  MatPrefix,
} from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatSnackBar } from '@angular/material/snack-bar';
import { MatTooltip } from '@angular/material/tooltip';
import { RouterLink } from '@angular/router';
import {
  ACC_BANK_RECONCILE,
  ACC_VOUCHER_MANAGE,
  AccountsContext,
} from '@trishul/accounts-data-access';
import {
  ApiClient,
  BankAccountItem,
  BankReconciliationItem,
  RecoEntry,
  RecoLine,
  RecoSummary,
  VoucherDetail,
  autoMatchBankAccount,
  closeBankReconciliation,
  createBankMatch,
  getBankReconciliation,
  getReconciliationEntries,
  getReconciliationLines,
  getVoucherOptions,
  listBankAccounts,
  listBankReconciliations,
  reopenBankReconciliation,
  undoBankMatch,
} from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import { PageHeader, confirmAction } from '@trishul/shared-ui';
import { Subject, debounceTime, distinctUntilChanged, finalize } from 'rxjs';
import { inr, sourceLink, sourceName } from './ledger.shared';
import { VoucherFormDialog } from './voucher-form.dialog';

type Show = 'Unmatched' | 'Matched';

interface Filters {
  show: Show;
  dateFrom: string | null;
  dateTo: string | null;
  search: string | null;
}

const PAGE = 500;

function cents(value: number | string | null | undefined): number {
  return Math.round(Number(value ?? 0) * 100);
}

/** Accounts › Bank reconciliation: match statement lines with the books, see the reconciliation statement, close it. */
@Component({
  selector: 'trishul-bank-reconciliation-page',
  imports: [
    DatePipe,
    RouterLink,
    MatButton,
    MatIconButton,
    MatButtonToggleGroup,
    MatButtonToggle,
    MatCheckbox,
    MatFormField,
    MatLabel,
    MatPrefix,
    MatIcon,
    MatInput,
    MatSelect,
    MatOption,
    MatProgressBar,
    MatTooltip,
    PageHeader,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: '../../../../inventory/data-access/src/lib/inventory.scss',
  styles: `
    .num {
      font-variant-numeric: tabular-nums;
      text-align: right;
    }
    .warn {
      color: var(--mat-sys-error);
    }
    .ok {
      color: var(--mat-sys-primary);
    }
    h3 {
      margin: 20px 0 8px;
      font: var(--mat-sys-title-medium);
    }
    .statement {
      display: grid;
      grid-template-columns: minmax(20rem, 34rem) 1fr;
      gap: 16px 32px;
      align-items: start;
    }
    .statement table td:first-child {
      padding-right: 24px;
    }
    .statement tr.total td {
      border-top: 1px solid var(--mat-sys-outline-variant);
      font-weight: 500;
    }
    .side {
      display: flex;
      flex-direction: column;
      gap: 8px;
    }
    .side ul {
      margin: 0;
      padding-left: 18px;
    }
    .panes {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 16px;
      align-items: start;
    }
    @media (max-width: 1200px) {
      .panes,
      .statement {
        grid-template-columns: 1fr;
      }
    }
    .pane-title {
      display: flex;
      justify-content: space-between;
      align-items: baseline;
      margin: 0 0 6px;
      font: var(--mat-sys-title-small);
    }
    .table-scroll {
      max-height: 60vh;
      overflow: auto;
    }
    tr.picked td {
      background: var(--mat-sys-secondary-container);
    }
    td.check {
      width: 36px;
    }
    .selection {
      position: sticky;
      bottom: 0;
      z-index: 2;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 8px 24px;
      padding: 10px 16px;
      margin-top: 12px;
      background: var(--mat-sys-surface-container-high);
      border-radius: 12px;
    }
    .selection .grow {
      flex: 1;
    }
    .tag {
      font: var(--mat-sys-label-small);
      padding: 1px 6px;
      border-radius: 8px;
      background: var(--mat-sys-surface-container-highest);
    }
    input[type='date'] {
      min-width: 9rem;
    }
  `,
  template: `
    <trishul-page-header
      title="Bank reconciliation"
      subtitle="Match the bank statement with the books; close the account once a date is fully reconciled"
    >
      @if (canEdit && accountId()) {
        <button
          mat-flat-button
          [disabled]="busy()"
          (click)="autoMatch()"
          matTooltip="Amount + cheque / UTR number, or amount + a close date when there is only one candidate"
        >
          <mat-icon>auto_fix_high</mat-icon>Auto-match
        </button>
      }
    </trishul-page-header>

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
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>Bank account</mat-label>
        <mat-select [value]="accountId()" (valueChange)="pickAccount($event)">
          @for (b of banks(); track b.id) {
            <mat-option [value]="b.id">{{ label(b) }}</mat-option>
          }
        </mat-select>
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>As of</mat-label>
        <input
          matInput
          type="date"
          [value]="summary()?.asOfDate ?? ''"
          (change)="asOf.set($any($event.target).value || null)"
        />
      </mat-form-field>
    </div>
    @if (busy()) {
      <mat-progress-bar mode="indeterminate" />
    }
    @if (!banks().length && !loadingBanks()) {
      <p class="muted">
        No bank accounts. Add them in Accounts › Bank and cash accounts.
      </p>
    }
    @if (problem()) {
      <p class="warn">{{ problem() }}</p>
    }

    @if (summary(); as s) {
      <h3>
        Reconciliation statement on {{ s.asOfDate | date: 'dd MMM yyyy' }}
      </h3>
      <div class="statement">
        <div class="table-card">
          <table class="plain wide">
            <tbody>
              <tr>
                <td>Balance as per books</td>
                <td class="num">{{ money(s.bookBalance) }}</td>
              </tr>
              <tr>
                <td>Less: deposits not yet credited by the bank</td>
                <td class="num">{{ minus(s.unclearedDeposits) }}</td>
              </tr>
              <tr>
                <td>Add: payments not yet debited by the bank</td>
                <td class="num">{{ money(s.unclearedPayments) }}</td>
              </tr>
              <tr>
                <td>Add: bank credits not in the books</td>
                <td class="num">{{ money(s.bankCreditsNotInBooks) }}</td>
              </tr>
              <tr>
                <td>Less: bank debits not in the books</td>
                <td class="num">{{ minus(s.bankDebitsNotInBooks) }}</td>
              </tr>
              <tr class="total">
                <td>Adjusted balance</td>
                <td class="num">{{ money(s.adjustedBalance) }}</td>
              </tr>
              <tr>
                <td>
                  Balance as per bank statement
                  @if (s.statementBalanceDate) {
                    <span class="muted"
                      >({{ s.statementBalanceDate | date: 'dd MMM' }})</span
                    >
                  }
                </td>
                <td class="num">
                  {{
                    (s.statementBalance ?? null) === null
                      ? 'not known'
                      : money(s.statementBalance)
                  }}
                </td>
              </tr>
              <tr class="total">
                <td>Difference</td>
                <td
                  class="num"
                  [class.warn]="cents(s.difference) !== 0"
                  [class.ok]="
                    (s.difference ?? null) !== null && cents(s.difference) === 0
                  "
                >
                  {{
                    (s.difference ?? null) === null ? '—' : money(s.difference)
                  }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="side">
          <div>
            @if (s.lastReconciledDate) {
              Reconciled up to
              <strong>{{ s.lastReconciledDate | date: 'dd MMM yyyy' }}</strong>
              (bank balance {{ money(s.reconciledBalance) }}).
            } @else {
              Not reconciled yet.
            }
            Statement up to
            {{
              s.lastStatementDate
                ? (s.lastStatementDate | date: 'dd MMM yyyy')
                : '—'
            }}; accounting from
            {{ s.accountingStartDate | date: 'dd MMM yyyy' }}.
          </div>
          <div class="muted">
            {{ s.unmatchedLines }} statement line(s) and
            {{ s.unmatchedEntries }} ledger entr{{
              s.unmatchedEntries === 1 ? 'y' : 'ies'
            }}
            not matched yet.
          </div>
          @if (canEdit) {
            @if (s.canClose) {
              <mat-form-field appearance="outline" subscriptSizing="dynamic">
                <mat-label>Note (optional)</mat-label>
                <input
                  matInput
                  maxlength="500"
                  [value]="closeNote()"
                  (input)="closeNote.set($any($event.target).value)"
                />
              </mat-form-field>
              <div>
                <button mat-flat-button [disabled]="busy()" (click)="close()">
                  <mat-icon>lock</mat-icon>Close at
                  {{ s.asOfDate | date: 'dd MMM yyyy' }}
                </button>
              </div>
            } @else {
              <div class="muted">
                To close at this date:
                <ul>
                  @for (b of s.closeBlockers; track $index) {
                    <li>{{ b }}</li>
                  }
                </ul>
              </div>
            }
          }
        </div>
      </div>

      <h3>
        <mat-button-toggle-group
          hideSingleSelectionIndicator
          [value]="filters().show"
          (change)="setFilters({ show: $event.value })"
          aria-label="Show"
        >
          <mat-button-toggle value="Unmatched">To match</mat-button-toggle>
          <mat-button-toggle value="Matched">Matched</mat-button-toggle>
        </mat-button-toggle-group>
      </h3>
      <div class="filters">
        <mat-form-field appearance="outline" subscriptSizing="dynamic">
          <mat-label>From</mat-label>
          <input
            matInput
            type="date"
            [value]="filters().dateFrom"
            (change)="
              setFilters({ dateFrom: $any($event.target).value || null })
            "
          />
        </mat-form-field>
        <mat-form-field appearance="outline" subscriptSizing="dynamic">
          <mat-label>To</mat-label>
          <input
            matInput
            type="date"
            [value]="filters().dateTo"
            (change)="setFilters({ dateTo: $any($event.target).value || null })"
          />
        </mat-form-field>
        <mat-form-field
          class="search"
          appearance="outline"
          subscriptSizing="dynamic"
        >
          <mat-icon matPrefix>search</mat-icon>
          <input
            matInput
            type="search"
            placeholder="Narration, reference, journal no"
            aria-label="Search"
            (input)="search$.next($any($event.target).value)"
          />
        </mat-form-field>
      </div>

      <div class="panes">
        <div>
          <div class="pane-title">
            <span>Bank statement</span>
            <span class="muted"
              >{{ lineTotal() }} line(s)
              @if (lineTotal() > lines().length) {
                · first {{ lines().length }} shown
              }
            </span>
          </div>
          <div class="table-card">
            <div class="table-scroll">
              <table class="plain wide">
                <thead>
                  <tr>
                    <th></th>
                    <th>Date</th>
                    <th>Narration</th>
                    <th class="num">Withdrawal</th>
                    <th class="num">Deposit</th>
                  </tr>
                </thead>
                <tbody>
                  @for (l of lines(); track l.id) {
                    <tr [class.picked]="pickedLines().has(l.id)">
                      <td class="check">
                        @if (matching()) {
                          <mat-checkbox
                            [checked]="pickedLines().has(l.id)"
                            (change)="toggleLine(l.id)"
                            [aria-label]="'Pick line ' + l.id"
                          />
                        } @else if (canEdit && l.matchId) {
                          <button
                            mat-icon-button
                            matTooltip="Undo this match"
                            aria-label="Undo this match"
                            (click)="undo(l.matchId)"
                          >
                            <mat-icon>link_off</mat-icon>
                          </button>
                        }
                      </td>
                      <td class="nowrap">
                        {{ l.statementDate | date: 'dd MMM yyyy' }}
                      </td>
                      <td>
                        {{ l.description ?? '' }}
                        @if (l.reference) {
                          <div class="muted">{{ l.reference }}</div>
                        }
                        @if (l.matchId) {
                          <span class="tag">{{ l.matchType }}</span>
                        }
                      </td>
                      <td class="num">{{ money(l.debit, true) }}</td>
                      <td class="num">{{ money(l.credit, true) }}</td>
                    </tr>
                  } @empty {
                    <tr>
                      <td colspan="5" class="empty">
                        {{ loading() ? 'Loading…' : 'Nothing here.' }}
                      </td>
                    </tr>
                  }
                </tbody>
              </table>
            </div>
          </div>
        </div>
        <div>
          <div class="pane-title">
            <span>Books (ledger entries)</span>
            <span class="muted"
              >{{ entryTotal() }} entr{{ entryTotal() === 1 ? 'y' : 'ies' }}
              @if (entryTotal() > entries().length) {
                · first {{ entries().length }} shown
              }
            </span>
          </div>
          <div class="table-card">
            <div class="table-scroll">
              <table class="plain wide">
                <thead>
                  <tr>
                    <th></th>
                    <th>Date</th>
                    <th>Document</th>
                    <th class="num">In</th>
                    <th class="num">Out</th>
                  </tr>
                </thead>
                <tbody>
                  @for (e of entries(); track e.id) {
                    <tr [class.picked]="pickedEntries().has(e.id)">
                      <td class="check">
                        @if (matching()) {
                          <mat-checkbox
                            [checked]="pickedEntries().has(e.id)"
                            (change)="toggleEntry(e.id)"
                            [aria-label]="'Pick entry ' + e.id"
                          />
                        } @else if (canEdit && e.matchId) {
                          <button
                            mat-icon-button
                            matTooltip="Undo this match"
                            aria-label="Undo this match"
                            (click)="undo(e.matchId)"
                          >
                            <mat-icon>link_off</mat-icon>
                          </button>
                        }
                      </td>
                      <td class="nowrap">
                        {{ e.entryDate | date: 'dd MMM yyyy' }}
                      </td>
                      <td>
                        @if (link(e); as to) {
                          <a [routerLink]="to">{{
                            e.documentNo ?? e.journalNo
                          }}</a>
                        } @else {
                          {{ e.documentNo ?? e.journalNo }}
                        }
                        <span class="muted">
                          · {{ source(e.sourceType) }}
                          @if (e.isReversal) {
                            (reversal)
                          }
                        </span>
                        <div class="muted">
                          {{ e.party ?? e.narration ?? '' }}
                          @if (e.reference) {
                            · {{ e.reference }}
                          }
                        </div>
                        @if (e.matchId) {
                          <span class="tag">{{ e.matchType }}</span>
                        }
                      </td>
                      <td class="num">{{ money(e.debit, true) }}</td>
                      <td class="num">{{ money(e.credit, true) }}</td>
                    </tr>
                  } @empty {
                    <tr>
                      <td colspan="5" class="empty">
                        {{ loading() ? 'Loading…' : 'Nothing here.' }}
                      </td>
                    </tr>
                  }
                </tbody>
              </table>
            </div>
          </div>
        </div>
      </div>

      @if (matching() && canEdit) {
        <div class="selection">
          <span
            >Bank <strong>{{ money(bankPicked() / 100) }}</strong>
            <span class="muted">({{ pickedLines().size }})</span></span
          >
          <span
            >Books <strong>{{ money(booksPicked() / 100) }}</strong>
            <span class="muted">({{ pickedEntries().size }})</span></span
          >
          <span [class.warn]="bankPicked() !== booksPicked()"
            >Difference
            <strong>{{
              money((bankPicked() - booksPicked()) / 100)
            }}</strong></span
          >
          <span class="grow"></span>
          @if (
            canVoucher && pickedLines().size === 1 && !pickedEntries().size
          ) {
            <button
              mat-stroked-button
              [disabled]="busy()"
              (click)="voucherFromLine()"
              matTooltip="Bank charges, interest ...: enter a voucher for this line; it is matched when it posts"
            >
              <mat-icon>post_add</mat-icon>Voucher from line
            </button>
          }
          <button
            mat-button
            [disabled]="!pickedLines().size && !pickedEntries().size"
            (click)="clearPicks()"
          >
            Clear
          </button>
          <button
            mat-flat-button
            [disabled]="!canMatch() || busy()"
            (click)="match()"
          >
            <mat-icon>link</mat-icon>Match
          </button>
        </div>
      }

      <h3>Closed reconciliations</h3>
      <div class="table-card">
        <div class="table-scroll">
          <table class="plain wide">
            <thead>
              <tr>
                <th>Up to</th>
                <th class="num">Bank balance</th>
                <th class="num">Book balance</th>
                <th class="num">Uncleared deposits</th>
                <th class="num">Uncleared payments</th>
                <th>Closed by</th>
                <th>Status</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              @for (r of history(); track r.id) {
                <tr>
                  <td class="nowrap">
                    {{ r.asOfDate | date: 'dd MMM yyyy' }}
                  </td>
                  <td class="num">{{ money(r.statementBalance) }}</td>
                  <td class="num">{{ money(r.bookBalance) }}</td>
                  <td class="num">{{ money(r.unclearedDeposits) }}</td>
                  <td class="num">{{ money(r.unclearedPayments) }}</td>
                  <td>
                    {{ r.closedBy ?? '' }}
                    <div class="muted">
                      {{ r.closedAt | date: 'dd MMM yyyy HH:mm' }}
                    </div>
                    @if (r.notes) {
                      <div class="muted">{{ r.notes }}</div>
                    }
                  </td>
                  <td>
                    {{ r.status }}
                    @if (r.reopenReason) {
                      <div class="muted">
                        {{ r.reopenedBy ?? '' }}: {{ r.reopenReason }}
                      </div>
                    }
                  </td>
                  <td>
                    @if (canEdit && r.canReopen) {
                      <mat-form-field
                        appearance="outline"
                        subscriptSizing="dynamic"
                      >
                        <mat-label>Reason to reopen</mat-label>
                        <input
                          matInput
                          maxlength="300"
                          [value]="reopenReason()"
                          (input)="reopenReason.set($any($event.target).value)"
                        />
                      </mat-form-field>
                      <button
                        mat-button
                        [disabled]="reopenReason().trim().length < 3 || busy()"
                        (click)="reopen(r)"
                      >
                        Reopen
                      </button>
                    }
                  </td>
                </tr>
              } @empty {
                <tr>
                  <td colspan="8" class="empty">None yet.</td>
                </tr>
              }
            </tbody>
          </table>
        </div>
      </div>
    }
  `,
})
export class BankReconciliationPage {
  private readonly api = inject(ApiClient);
  private readonly dialog = inject(MatDialog);
  private readonly snack = inject(MatSnackBar);
  protected readonly ctx = inject(AccountsContext);
  private readonly auth = inject(AuthStore);
  protected readonly canEdit = this.auth.hasPermission(ACC_BANK_RECONCILE);
  protected readonly canVoucher = this.auth.hasPermission(ACC_VOUCHER_MANAGE);
  protected readonly money = inr;
  protected readonly cents = cents;
  protected readonly source = sourceName;

  protected readonly banks = signal<BankAccountItem[]>([]);
  protected readonly loadingBanks = signal(false);
  private readonly picked = signal<number | null>(null);
  protected readonly accountId = computed(() => {
    const list = this.banks();
    const id = this.picked();
    return id && list.some((b) => b.id === id) ? id : (list[0]?.id ?? null);
  });
  protected readonly asOf = signal<string | null>(null);
  protected readonly filters = signal<Filters>({
    show: 'Unmatched',
    dateFrom: null,
    dateTo: null,
    search: null,
  });
  protected readonly summary = signal<RecoSummary | null>(null);
  protected readonly problem = signal<string | null>(null);
  protected readonly lines = signal<RecoLine[]>([]);
  protected readonly lineTotal = signal(0);
  protected readonly entries = signal<RecoEntry[]>([]);
  protected readonly entryTotal = signal(0);
  protected readonly history = signal<BankReconciliationItem[]>([]);
  protected readonly loading = signal(false);
  protected readonly busy = signal(false);
  protected readonly closeNote = signal('');
  protected readonly reopenReason = signal('');
  protected readonly pickedLines = signal<Set<number>>(new Set());
  protected readonly pickedEntries = signal<Set<number>>(new Set());
  protected readonly search$ = new Subject<string>();
  private readonly reload = signal(0);

  protected readonly matching = computed(
    () => this.filters().show === 'Unmatched',
  );
  protected readonly bankPicked = computed(() =>
    this.lines()
      .filter((l) => this.pickedLines().has(l.id))
      .reduce((s, l) => s + cents(l.credit) - cents(l.debit), 0),
  );
  protected readonly booksPicked = computed(() =>
    this.entries()
      .filter((e) => this.pickedEntries().has(e.id))
      .reduce((s, e) => s + cents(e.debit) - cents(e.credit), 0),
  );
  protected readonly canMatch = computed(
    () =>
      this.pickedLines().size + this.pickedEntries().size >= 2 &&
      this.bankPicked() === this.booksPicked(),
  );

  constructor() {
    this.search$
      .pipe(debounceTime(350), distinctUntilChanged(), takeUntilDestroyed())
      .subscribe((search) =>
        this.setFilters({ search: search.trim() || null }),
      );
    effect(() => {
      const companyId = this.ctx.companyId();
      untracked(() => this.loadBanks(companyId));
    });
    effect(() => {
      const accountId = this.accountId();
      const asOf = this.asOf();
      this.reload();
      untracked(() => this.loadSummary(accountId, asOf));
    });
    effect(() => {
      const accountId = this.accountId();
      const filters = this.filters();
      this.reload();
      untracked(() => this.loadItems(accountId, filters));
    });
  }

  protected label(b: BankAccountItem): string {
    return `${b.bankName} ${b.accountType}${b.accountNumberMasked ? ' ' + b.accountNumberMasked : ''}`;
  }

  protected minus(value: number | string | null | undefined): string {
    return cents(value) ? `(${inr(value)})` : inr(0);
  }

  protected link(e: RecoEntry): string[] | null {
    return sourceLink(e.sourceType, e.sourceId);
  }

  protected pickAccount(id: number): void {
    this.picked.set(id);
    this.asOf.set(null);
  }

  protected setFilters(change: Partial<Filters>): void {
    this.filters.update((f) => ({ ...f, ...change }));
  }

  protected toggleLine(id: number): void {
    this.pickedLines.update((set) => toggle(set, id));
  }

  protected toggleEntry(id: number): void {
    this.pickedEntries.update((set) => toggle(set, id));
  }

  protected clearPicks(): void {
    this.pickedLines.set(new Set());
    this.pickedEntries.set(new Set());
  }

  protected autoMatch(): void {
    const bankAccountId = this.accountId();
    if (!bankAccountId) {
      return;
    }
    this.busy.set(true);
    this.api
      .call(autoMatchBankAccount, { bankAccountId, body: {} })
      .pipe(finalize(() => this.busy.set(false)))
      .subscribe((r) => {
        const made = r.byReference + r.byAmount + r.pairs;
        this.snack.open(
          made
            ? `${made} match(es): ${r.byReference} on reference, ${r.byAmount} on amount and date, ${r.pairs} reversal pair(s).`
            : 'Nothing more could be matched automatically.',
          'OK',
          { duration: 6000 },
        );
        this.refresh();
      });
  }

  protected match(): void {
    const bankAccountId = this.accountId();
    if (!bankAccountId || !this.canMatch()) {
      return;
    }
    this.busy.set(true);
    this.api
      .call(createBankMatch, {
        body: {
          bankAccountId,
          statementLineIds: [...this.pickedLines()],
          glEntryIds: [...this.pickedEntries()],
        },
      })
      .pipe(finalize(() => this.busy.set(false)))
      .subscribe(() => this.refresh());
  }

  protected undo(matchId: number): void {
    confirmAction(this.dialog, {
      title: 'Undo this match?',
      message:
        'Its statement lines and ledger entries go back to the list to match. A cheque it marked cleared goes back to deposited / issued.',
      confirmText: 'Undo',
    }).subscribe((ok) => {
      if (!ok) {
        return;
      }
      this.busy.set(true);
      this.api
        .call(undoBankMatch, { matchId })
        .pipe(finalize(() => this.busy.set(false)))
        .subscribe(() => this.refresh());
    });
  }

  protected voucherFromLine(): void {
    const companyId = this.ctx.companyId();
    const bankAccountId = this.accountId();
    const [lineId] = [...this.pickedLines()];
    const line = this.lines().find((l) => l.id === lineId);
    if (!companyId || !bankAccountId || !line) {
      return;
    }
    this.busy.set(true);
    this.api
      .call(getVoucherOptions, { companyId })
      .pipe(finalize(() => this.busy.set(false)))
      .subscribe((options) => {
        this.dialog
          .open<VoucherFormDialog, unknown, VoucherDetail>(VoucherFormDialog, {
            data: {
              companyId,
              options,
              fromLine: {
                statementLineId: line.id,
                bankAccountId,
                date: line.statementDate,
                amount: (cents(line.credit) - cents(line.debit)) / 100,
                description: line.description,
                reference: line.reference,
              },
            },
            maxWidth: '95vw',
          })
          .afterClosed()
          .subscribe((saved) => {
            if (!saved) {
              return;
            }
            this.snack.open(
              saved.status === 'Posted'
                ? `${saved.voucherNo} posted and matched with the line.`
                : `${saved.voucherNo} sent for approval; match it once it posts.`,
              'OK',
              { duration: 5000 },
            );
            this.refresh();
          });
      });
  }

  protected close(): void {
    const s = this.summary();
    if (!s?.canClose) {
      return;
    }
    confirmAction(this.dialog, {
      title: `Close at ${s.asOfDate}?`,
      message:
        'Matches up to this date are locked until this reconciliation is reopened.',
      confirmText: 'Close',
    }).subscribe((ok) => {
      if (!ok) {
        return;
      }
      this.busy.set(true);
      this.api
        .call(closeBankReconciliation, {
          bankAccountId: s.bankAccountId,
          body: {
            asOfDate: s.asOfDate,
            notes: this.closeNote().trim() || null,
          },
        })
        .pipe(finalize(() => this.busy.set(false)))
        .subscribe(() => {
          this.closeNote.set('');
          this.snack.open('Reconciliation closed.', 'OK', { duration: 3000 });
          this.refresh();
        });
    });
  }

  protected reopen(record: BankReconciliationItem): void {
    this.busy.set(true);
    this.api
      .call(reopenBankReconciliation, {
        reconciliationId: record.id,
        body: { reason: this.reopenReason().trim() },
      })
      .pipe(finalize(() => this.busy.set(false)))
      .subscribe(() => {
        this.reopenReason.set('');
        this.refresh();
      });
  }

  private refresh(): void {
    this.clearPicks();
    this.reload.update((n) => n + 1);
  }

  private loadBanks(companyId: number | null): void {
    this.banks.set([]);
    if (!companyId) {
      return;
    }
    this.loadingBanks.set(true);
    this.api
      .call(listBankAccounts, { companyId })
      .pipe(finalize(() => this.loadingBanks.set(false)))
      .subscribe((rows) =>
        this.banks.set(rows.filter((b) => b.accountType !== 'Cash')),
      );
  }

  private loadSummary(accountId: number | null, asOf: string | null): void {
    this.problem.set(null);
    if (!accountId) {
      this.summary.set(null);
      this.history.set([]);
      return;
    }
    this.api
      .call(getBankReconciliation, { bankAccountId: accountId, asOf })
      .subscribe({
        next: (s) => this.summary.set(s),
        error: (err) => {
          this.summary.set(null);
          this.problem.set(err?.error?.detail ?? 'Could not load the account.');
        },
      });
    this.api
      .call(listBankReconciliations, { bankAccountId: accountId, pageSize: 50 })
      .subscribe((page) => this.history.set(page.items));
  }

  private loadItems(accountId: number | null, filters: Filters): void {
    this.clearPicks();
    this.lines.set([]);
    this.entries.set([]);
    this.lineTotal.set(0);
    this.entryTotal.set(0);
    if (!accountId) {
      return;
    }
    const query = {
      bankAccountId: accountId,
      status: filters.show,
      dateFrom: filters.dateFrom,
      dateTo: filters.dateTo,
      search: filters.search,
      pageSize: PAGE,
    };
    this.loading.set(true);
    let pending = 2;
    const done = () => {
      pending -= 1;
      if (!pending) {
        this.loading.set(false);
      }
    };
    this.api
      .call(getReconciliationLines, query)
      .pipe(finalize(done))
      .subscribe((page) => {
        this.lines.set(page.items);
        this.lineTotal.set(page.total);
      });
    this.api
      .call(getReconciliationEntries, query)
      .pipe(finalize(done))
      .subscribe((page) => {
        this.entries.set(page.items);
        this.entryTotal.set(page.total);
      });
  }
}

function toggle(set: Set<number>, id: number): Set<number> {
  const next = new Set(set);
  if (next.has(id)) {
    next.delete(id);
  } else {
    next.add(id);
  }
  return next;
}
