import { DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  signal,
  untracked,
} from '@angular/core';
import { MatButton } from '@angular/material/button';
import { MatDialog } from '@angular/material/dialog';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { AccountsContext } from '@trishul/accounts-data-access';
import {
  AccountLedger,
  ApiClient,
  LedgerItem,
  getAccountLedger,
  listLedgers,
} from '@trishul/core-api';
import { PageHeader } from '@trishul/shared-ui';
import { finalize } from 'rxjs';
import { JournalDialog } from './journal.dialog';
import {
  downloadCsv,
  drCr,
  inr,
  sourceName,
  yearToDate,
} from './ledger.shared';

/** Accounts › Account ledger: one ledger's entries between two dates, with opening, running and closing balance. */
@Component({
  selector: 'trishul-account-ledger-page',
  imports: [
    DatePipe,
    MatButton,
    MatFormField,
    MatLabel,
    MatIcon,
    MatInput,
    MatSelect,
    MatOption,
    MatProgressBar,
    PageHeader,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: '../../../../inventory/data-access/src/lib/inventory.scss',
  styles: `
    .ledger-pick {
      min-width: 20rem;
    }
    tr.row {
      cursor: pointer;
    }
    tr.row:hover td {
      background: var(--mat-sys-surface-container-low);
    }
    tr.balance td {
      font-weight: 600;
      background: var(--mat-sys-surface-container-high);
    }
    .no {
      white-space: nowrap;
    }
  `,
  template: `
    <trishul-page-header
      title="Account ledger"
      subtitle="A ledger's entries with opening, running and closing balance; open an entry to see its journal"
    >
      @if (result()) {
        <button mat-stroked-button (click)="export()">
          <mat-icon>download</mat-icon>Export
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
      <mat-form-field
        class="ledger-pick"
        appearance="outline"
        subscriptSizing="dynamic"
      >
        <mat-label>Ledger</mat-label>
        <mat-select [value]="picked()" (valueChange)="picked.set($event)">
          @for (l of ledgers(); track l.id) {
            <mat-option [value]="l.id"
              >{{ l.accountCode }} · {{ l.accountName }}</mat-option
            >
          }
        </mat-select>
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>From</mat-label>
        <input
          matInput
          type="date"
          [value]="from()"
          (change)="from.set($any($event.target).value)"
        />
      </mat-form-field>
      <mat-form-field appearance="outline" subscriptSizing="dynamic">
        <mat-label>To</mat-label>
        <input
          matInput
          type="date"
          [value]="to()"
          (change)="to.set($any($event.target).value)"
        />
      </mat-form-field>
    </div>

    <div class="table-card">
      <div class="progress">
        @if (loading()) {
          <mat-progress-bar mode="indeterminate" />
        }
      </div>
      @if (result(); as r) {
        <div class="table-scroll">
          <table class="plain wide">
            <thead>
              <tr>
                <th>Date</th>
                <th>Journal</th>
                <th>Narration</th>
                <th>Party</th>
                <th class="num">Debit</th>
                <th class="num">Credit</th>
                <th class="num">Balance</th>
              </tr>
            </thead>
            <tbody>
              <tr class="balance">
                <td colspan="6">Opening balance</td>
                <td class="num">{{ balance(r.opening) }}</td>
              </tr>
              @for (e of r.entries; track $index) {
                <tr
                  class="row"
                  tabindex="0"
                  (click)="open(e.journalId)"
                  (keydown.enter)="open(e.journalId)"
                >
                  <td class="nowrap">
                    {{ e.entryDate | date: 'dd MMM yyyy' }}
                  </td>
                  <td class="no">
                    {{ e.journalNo }}
                    <div class="muted">{{ name(e.sourceDocumentType) }}</div>
                  </td>
                  <td>{{ e.narration }}</td>
                  <td>{{ e.party ?? '' }}</td>
                  <td class="num">{{ money(e.debit, true) }}</td>
                  <td class="num">{{ money(e.credit, true) }}</td>
                  <td class="num">{{ balance(e.balance) }}</td>
                </tr>
              } @empty {
                <tr>
                  <td colspan="7" class="empty">No entries in these dates.</td>
                </tr>
              }
              <tr class="balance">
                <td colspan="4">Total / closing balance</td>
                <td class="num">{{ money(r.totalDebit) }}</td>
                <td class="num">{{ money(r.totalCredit) }}</td>
                <td class="num">{{ balance(r.closing) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        @if (r.truncated) {
          <p class="muted">
            Showing the first 2,000 entries; the totals cover them all. Narrow
            the dates to see the rest.
          </p>
        }
      } @else if (!loading()) {
        <p class="empty">Pick a ledger.</p>
      }
    </div>
  `,
})
export class AccountLedgerPage {
  private readonly api = inject(ApiClient);
  private readonly dialog = inject(MatDialog);
  protected readonly ctx = inject(AccountsContext);
  protected readonly money = inr;
  protected readonly balance = drCr;
  protected readonly name = sourceName;

  /** Query parameters (from the trial balance). */
  readonly ledgerId = input<string>();
  readonly dateFrom = input<string>();
  readonly dateTo = input<string>();

  private readonly range = yearToDate();
  protected readonly ledgers = signal<LedgerItem[]>([]);
  protected readonly picked = signal<number | null>(null);
  protected readonly from = signal(this.range.from);
  protected readonly to = signal(this.range.to);
  protected readonly result = signal<AccountLedger | null>(null);
  protected readonly loading = signal(false);
  private readonly request = computed(() => ({
    companyId: this.ctx.companyId(),
    glAccountId: this.picked(),
    dateFrom: this.from(),
    dateTo: this.to(),
  }));

  constructor() {
    effect(() => {
      const companyId = this.ctx.companyId();
      untracked(() => this.loadLedgers(companyId));
    });
    effect(() => {
      const r = this.request();
      untracked(() => this.load(r));
    });
    // Opened from the trial balance with a ledger and dates.
    effect(() => {
      const id = Number(this.ledgerId());
      const from = this.dateFrom();
      const to = this.dateTo();
      untracked(() => {
        if (from) this.from.set(from);
        if (to) this.to.set(to);
        if (id) this.picked.set(id);
      });
    });
  }

  protected open(journalId: number): void {
    this.dialog.open(JournalDialog, { data: { journalId } });
  }

  protected export(): void {
    const r = this.result();
    if (!r) return;
    downloadCsv(
      `ledger-${r.accountCode}-${r.dateFrom}-${r.dateTo}.csv`,
      [
        'Date',
        'Journal',
        'Source',
        'Narration',
        'Party',
        'Debit',
        'Credit',
        'Balance',
      ],
      [
        ['', '', '', 'Opening balance', '', '', '', Number(r.opening)],
        ...r.entries.map((e) => [
          e.entryDate,
          e.journalNo,
          sourceName(e.sourceDocumentType),
          e.narration ?? '',
          e.party ?? '',
          Number(e.debit),
          Number(e.credit),
          Number(e.balance),
        ]),
        [
          '',
          '',
          '',
          'Closing balance',
          '',
          Number(r.totalDebit),
          Number(r.totalCredit),
          Number(r.closing),
        ],
      ],
    );
  }

  private loadLedgers(companyId: number | null): void {
    this.ledgers.set([]);
    this.result.set(null);
    if (!companyId) return;
    this.api
      .call(listLedgers, { companyId, status: 'all' })
      .subscribe((list) => this.ledgers.set(list));
  }

  private load(r: {
    companyId: number | null;
    glAccountId: number | null;
    dateFrom: string;
    dateTo: string;
  }): void {
    this.result.set(null);
    if (!r.companyId || !r.glAccountId || !r.dateFrom || !r.dateTo) return;
    this.loading.set(true);
    this.api
      .call(getAccountLedger, {
        companyId: r.companyId,
        glAccountId: r.glAccountId,
        dateFrom: r.dateFrom,
        dateTo: r.dateTo,
      })
      .pipe(finalize(() => this.loading.set(false)))
      .subscribe((ledger) => this.result.set(ledger));
  }
}
