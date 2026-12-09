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
import { MatDialog } from '@angular/material/dialog';
import {
  MatFormField,
  MatLabel,
  MatPrefix,
} from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatPaginator, PageEvent } from '@angular/material/paginator';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatSnackBar } from '@angular/material/snack-bar';
import { MatTooltip } from '@angular/material/tooltip';
import {
  ACC_BANK_RECONCILE,
  AccountsContext,
} from '@trishul/accounts-data-access';
import {
  ApiClient,
  BankAccountItem,
  StatementImportItem,
  StatementLineOut,
  listBankAccounts,
  listStatementImports,
  getStatementLines,
  previewStatement,
  removeStatementImport,
} from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import { PageHeader, confirmAction } from '@trishul/shared-ui';
import { Subject, debounceTime, distinctUntilChanged, finalize } from 'rxjs';
import { inr } from './ledger.shared';
import { StatementImportDialog } from './statement-import.dialog';

interface LineQuery {
  importId: number | null;
  dateFrom: string | null;
  dateTo: string | null;
  search: string | null;
  page: number;
  pageSize: number;
}

/** Accounts › Bank statements: import a bank's statement file per account and see its lines. */
@Component({
  selector: 'trishul-bank-statements-page',
  imports: [
    DatePipe,
    MatButton,
    MatIconButton,
    MatFormField,
    MatLabel,
    MatPrefix,
    MatIcon,
    MatInput,
    MatSelect,
    MatOption,
    MatPaginator,
    MatProgressBar,
    MatTooltip,
    PageHeader,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: '../../../../inventory/data-access/src/lib/inventory.scss',
  styles: `
    .num {
      font-variant-numeric: tabular-nums;
    }
    tr.picked td {
      background: var(--mat-sys-secondary-container);
    }
    tr.row {
      cursor: pointer;
    }
    .warn {
      color: var(--mat-sys-error);
    }
    h3 {
      margin: 20px 0 8px;
      font: var(--mat-sys-title-medium);
    }
    input[type='date'] {
      min-width: 9rem;
    }
    .hidden {
      display: none;
    }
  `,
  template: `
    <trishul-page-header
      title="Bank statements"
      subtitle="Import each bank's statement file (Excel or CSV); lines already imported are skipped"
    >
      @if (canImport && accountId()) {
        <button mat-flat-button [disabled]="reading()" (click)="picker.click()">
          <mat-icon>upload_file</mat-icon>Import statement
        </button>
        <input
          #picker
          class="hidden"
          type="file"
          accept=".xlsx,.xls,.csv"
          (change)="fileChosen($event)"
        />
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
    </div>
    @if (reading()) {
      <mat-progress-bar mode="indeterminate" />
    }
    @if (!banks().length && !loadingBanks()) {
      <p class="muted">
        No bank accounts. Add them in Accounts › Bank and cash accounts.
      </p>
    }

    @if (accountId()) {
      <h3>Imports</h3>
      <div class="table-card">
        <div class="table-scroll">
          <table class="plain wide">
            <thead>
              <tr>
                <th>Period</th>
                <th>File</th>
                <th class="num">Opening</th>
                <th class="num">Closing</th>
                <th class="num">Added</th>
                <th class="num">Already there</th>
                <th>Checks</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              @for (i of imports(); track i.id) {
                <tr
                  class="row"
                  [class.picked]="lineQuery().importId === i.id"
                  (click)="showImport(i.id)"
                >
                  <td class="nowrap">
                    {{ i.periodFrom | date: 'dd MMM yyyy' }} –
                    {{ i.periodTo | date: 'dd MMM yyyy' }}
                  </td>
                  <td>
                    {{ i.fileName }}
                    <div class="muted">
                      {{ i.uploadedBy ?? '' }}
                      {{ i.uploadedAt | date: 'dd MMM yyyy HH:mm' }}
                    </div>
                  </td>
                  <td class="num">
                    {{
                      (i.openingBalance ?? null) === null
                        ? ''
                        : money(i.openingBalance)
                    }}
                  </td>
                  <td class="num">
                    {{
                      (i.closingBalance ?? null) === null
                        ? ''
                        : money(i.closingBalance)
                    }}
                  </td>
                  <td class="num">{{ i.linesAdded }}</td>
                  <td class="num">{{ i.duplicates }}</td>
                  <td>
                    @if (i.balanceBreaks) {
                      <div class="warn">
                        {{ i.balanceBreaks }} balance break(s)
                      </div>
                    }
                    @if (i.unreadable) {
                      <div class="muted">
                        {{ i.unreadable }} row(s) not read
                      </div>
                    }
                    @if (i.notes) {
                      <mat-icon
                        class="warn"
                        [matTooltip]="i.notes"
                        aria-label="Notes"
                        >info</mat-icon
                      >
                    }
                  </td>
                  <td>
                    @if (canImport) {
                      <button
                        mat-icon-button
                        matTooltip="Remove this import"
                        aria-label="Remove this import"
                        (click)="$event.stopPropagation(); remove(i)"
                      >
                        <mat-icon>delete</mat-icon>
                      </button>
                    }
                  </td>
                </tr>
              } @empty {
                <tr>
                  <td colspan="8" class="empty">
                    No statements imported for this account yet.
                  </td>
                </tr>
              }
            </tbody>
          </table>
        </div>
      </div>

      <h3>
        Lines
        @if (lineQuery().importId) {
          <button mat-button (click)="showImport(null)">
            <mat-icon>close</mat-icon>All imports
          </button>
        }
      </h3>
      <div class="filters">
        <mat-form-field appearance="outline" subscriptSizing="dynamic">
          <mat-label>From</mat-label>
          <input
            matInput
            type="date"
            [value]="lineQuery().dateFrom"
            (change)="
              updateLines({ dateFrom: $any($event.target).value || null })
            "
          />
        </mat-form-field>
        <mat-form-field appearance="outline" subscriptSizing="dynamic">
          <mat-label>To</mat-label>
          <input
            matInput
            type="date"
            [value]="lineQuery().dateTo"
            (change)="
              updateLines({ dateTo: $any($event.target).value || null })
            "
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
            placeholder="Narration or reference"
            aria-label="Search lines"
            (input)="search$.next($any($event.target).value)"
          />
        </mat-form-field>
      </div>
      <div class="table-card">
        <div class="progress">
          @if (loadingLines()) {
            <mat-progress-bar mode="indeterminate" />
          }
        </div>
        <div class="table-scroll">
          <table class="plain wide">
            <thead>
              <tr>
                <th>Date</th>
                <th>Narration</th>
                <th>Reference</th>
                <th class="num">Withdrawal</th>
                <th class="num">Deposit</th>
                <th class="num">Balance</th>
              </tr>
            </thead>
            <tbody>
              @for (l of lines(); track l.id) {
                <tr>
                  <td class="nowrap">
                    {{ l.statementDate | date: 'dd MMM yyyy' }}
                    @if (l.valueDate && l.valueDate !== l.statementDate) {
                      <div class="muted">
                        value {{ l.valueDate | date: 'dd MMM' }}
                      </div>
                    }
                  </td>
                  <td>{{ l.description ?? '' }}</td>
                  <td>{{ l.reference ?? '' }}</td>
                  <td class="num">{{ money(l.debit, true) }}</td>
                  <td class="num">{{ money(l.credit, true) }}</td>
                  <td class="num">
                    {{ (l.balance ?? null) === null ? '' : money(l.balance) }}
                  </td>
                </tr>
              } @empty {
                <tr>
                  <td colspan="6" class="empty">
                    {{ loadingLines() ? 'Loading…' : 'No lines.' }}
                  </td>
                </tr>
              }
            </tbody>
            @if (lineTotal()) {
              <tfoot>
                <tr>
                  <td colspan="3">Total ({{ lineTotal() }} lines)</td>
                  <td class="num">{{ money(totals().debit) }}</td>
                  <td class="num">{{ money(totals().credit) }}</td>
                  <td></td>
                </tr>
              </tfoot>
            }
          </table>
        </div>
        <mat-paginator
          [length]="lineTotal()"
          [pageIndex]="lineQuery().page - 1"
          [pageSize]="lineQuery().pageSize"
          [pageSizeOptions]="[100, 200, 500]"
          aria-label="Pages"
          (page)="onPage($event)"
        />
      </div>
    }
  `,
})
export class BankStatementsPage {
  private readonly api = inject(ApiClient);
  private readonly dialog = inject(MatDialog);
  private readonly snack = inject(MatSnackBar);
  protected readonly ctx = inject(AccountsContext);
  protected readonly canImport =
    inject(AuthStore).hasPermission(ACC_BANK_RECONCILE);
  protected readonly money = inr;

  protected readonly banks = signal<BankAccountItem[]>([]);
  protected readonly loadingBanks = signal(false);
  private readonly picked = signal<number | null>(null);
  protected readonly accountId = computed(() => {
    const list = this.banks();
    const id = this.picked();
    return id && list.some((b) => b.id === id) ? id : (list[0]?.id ?? null);
  });
  protected readonly imports = signal<StatementImportItem[]>([]);
  protected readonly lines = signal<StatementLineOut[]>([]);
  protected readonly lineTotal = signal(0);
  protected readonly totals = signal({ debit: '0', credit: '0' } as {
    debit: number | string;
    credit: number | string;
  });
  protected readonly lineQuery = signal<LineQuery>({
    importId: null,
    dateFrom: null,
    dateTo: null,
    search: null,
    page: 1,
    pageSize: 100,
  });
  protected readonly loadingLines = signal(false);
  protected readonly reading = signal(false);
  protected readonly search$ = new Subject<string>();

  constructor() {
    this.search$
      .pipe(debounceTime(350), distinctUntilChanged(), takeUntilDestroyed())
      .subscribe((search) =>
        this.updateLines({ search: search.trim() || null }),
      );
    effect(() => {
      const companyId = this.ctx.companyId();
      untracked(() => this.loadBanks(companyId));
    });
    effect(() => {
      const accountId = this.accountId();
      untracked(() => this.loadImports(accountId));
    });
    effect(() => {
      const accountId = this.accountId();
      const query = this.lineQuery();
      untracked(() => this.loadLines(accountId, query));
    });
  }

  protected label(b: BankAccountItem): string {
    return `${b.bankName} ${b.accountType}${b.accountNumberMasked ? ' ' + b.accountNumberMasked : ''}`;
  }

  protected pickAccount(id: number): void {
    this.picked.set(id);
    this.lineQuery.update((q) => ({ ...q, importId: null, page: 1 }));
  }

  protected showImport(importId: number | null): void {
    this.updateLines({ importId });
  }

  protected updateLines(change: Partial<LineQuery>): void {
    this.lineQuery.update((q) => ({ ...q, ...change, page: change.page ?? 1 }));
  }

  protected onPage(event: PageEvent): void {
    this.updateLines({ page: event.pageIndex + 1, pageSize: event.pageSize });
  }

  protected fileChosen(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    input.value = '';
    const accountId = this.accountId();
    const account = this.banks().find((b) => b.id === accountId);
    if (!file || !accountId || !account) {
      return;
    }
    this.reading.set(true);
    this.api
      .call(previewStatement, {
        bankAccountId: accountId,
        body: { file: file as unknown as string },
      })
      .pipe(finalize(() => this.reading.set(false)))
      .subscribe((preview) => {
        this.dialog
          .open<StatementImportDialog, unknown, StatementImportItem>(
            StatementImportDialog,
            {
              data: {
                bankAccountId: accountId,
                accountLabel: this.label(account),
                file,
                preview,
              },
              maxWidth: '96vw',
            },
          )
          .afterClosed()
          .subscribe((item) => {
            if (!item) {
              return;
            }
            this.snack.open(
              `${item.linesAdded} line(s) added, ${item.duplicates} already there.`,
              'OK',
              { duration: 4000 },
            );
            this.loadImports(accountId);
            this.updateLines({ importId: item.id });
          });
      });
  }

  protected remove(item: StatementImportItem): void {
    confirmAction(this.dialog, {
      title: 'Remove this import?',
      message: `The ${item.linesAdded} line(s) it added are deleted. The file can be imported again.`,
      confirmText: 'Remove',
      destructive: true,
    }).subscribe((ok) => {
      if (!ok) {
        return;
      }
      this.api
        .call(removeStatementImport, { importId: item.id })
        .subscribe(() => {
          this.loadImports(item.bankAccountId);
          this.updateLines({ importId: null });
        });
    });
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

  private loadImports(accountId: number | null): void {
    this.imports.set([]);
    const companyId = this.ctx.companyId();
    if (!accountId || !companyId) {
      return;
    }
    this.api
      .call(listStatementImports, {
        companyId,
        bankAccountId: accountId,
        pageSize: 200,
      })
      .subscribe((page) => this.imports.set(page.items));
  }

  private loadLines(accountId: number | null, query: LineQuery): void {
    this.lines.set([]);
    this.lineTotal.set(0);
    if (!accountId) {
      return;
    }
    this.loadingLines.set(true);
    this.api
      .call(getStatementLines, { ...query, bankAccountId: accountId })
      .pipe(finalize(() => this.loadingLines.set(false)))
      .subscribe((page) => {
        this.lines.set(page.items);
        this.lineTotal.set(page.total);
        this.totals.set({ debit: page.totalDebit, credit: page.totalCredit });
      });
  }
}
