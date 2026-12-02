import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  signal,
  untracked,
} from '@angular/core';
import { MatButton } from '@angular/material/button';
import { MatCheckbox } from '@angular/material/checkbox';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { Router } from '@angular/router';
import { AccountsContext } from '@trishul/accounts-data-access';
import {
  ApiClient,
  TrialBalance,
  TrialBalanceRow,
  getTrialBalance,
} from '@trishul/core-api';
import { PageHeader, StatusBadge } from '@trishul/shared-ui';
import { finalize } from 'rxjs';
import { CLASS_ORDER } from './chart.shared';
import { downloadCsv, drCr, inr, yearToDate } from './ledger.shared';

type Line =
  | { kind: 'class'; key: string; label: string; closing: number }
  | { kind: 'group'; key: string; label: string; closing: number }
  | { kind: 'ledger'; key: string; row: TrialBalanceRow };

/** Accounts › Trial balance: opening, period debit / credit and closing balance per ledger, by class and group. */
@Component({
  selector: 'trishul-trial-balance-page',
  imports: [
    MatButton,
    MatCheckbox,
    MatFormField,
    MatLabel,
    MatIcon,
    MatInput,
    MatSelect,
    MatOption,
    MatProgressBar,
    PageHeader,
    StatusBadge,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: '../../../../inventory/data-access/src/lib/inventory.scss',
  styles: `
    tr.class-row td {
      background: var(--mat-sys-surface-container-high);
      font-weight: 600;
      text-transform: uppercase;
      font-size: 0.8rem;
      letter-spacing: 0.04em;
    }
    tr.group-row td {
      font-weight: 600;
      background: var(--mat-sys-surface-container-low);
    }
    tr.row {
      cursor: pointer;
    }
    tr.row:hover td {
      background: var(--mat-sys-surface-container-low);
    }
    tfoot td {
      font-weight: 600;
      border-top: 2px solid var(--mat-sys-outline-variant);
    }
    .code {
      white-space: nowrap;
      font-variant-numeric: tabular-nums;
    }
    .status {
      margin-left: auto;
    }
  `,
  template: `
    <trishul-page-header
      title="Trial balance"
      subtitle="Every ledger's opening, debits, credits and closing balance; open a ledger to see its entries"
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
      <mat-checkbox
        [checked]="includeZero()"
        (change)="includeZero.set($event.checked)"
      >
        Show ledgers with no balance
      </mat-checkbox>
      @if (result(); as r) {
        <span class="status">
          <trishul-status-badge
            [status]="r.balanced ? 'Balanced' : 'Not balanced'"
            [severities]="{ Balanced: 'success', 'Not balanced': 'danger' }"
          />
        </span>
      }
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
                <th>Code</th>
                <th>Ledger</th>
                <th class="num">Opening</th>
                <th class="num">Debit</th>
                <th class="num">Credit</th>
                <th class="num">Closing</th>
              </tr>
            </thead>
            <tbody>
              @for (line of lines(); track line.key) {
                @switch (line.kind) {
                  @case ('class') {
                    <tr class="class-row">
                      <td colspan="5">{{ line.label }}</td>
                      <td class="num">{{ balance(line.closing) }}</td>
                    </tr>
                  }
                  @case ('group') {
                    <tr class="group-row">
                      <td></td>
                      <td colspan="4">{{ line.label }}</td>
                      <td class="num">{{ balance(line.closing) }}</td>
                    </tr>
                  }
                  @case ('ledger') {
                    <tr
                      class="row"
                      tabindex="0"
                      (click)="openLedger(line.row)"
                      (keydown.enter)="openLedger(line.row)"
                    >
                      <td class="code">{{ line.row.accountCode }}</td>
                      <td>{{ line.row.accountName }}</td>
                      <td class="num">{{ balance(line.row.opening) }}</td>
                      <td class="num">{{ money(line.row.debit, true) }}</td>
                      <td class="num">{{ money(line.row.credit, true) }}</td>
                      <td class="num">{{ balance(line.row.closing) }}</td>
                    </tr>
                  }
                }
              } @empty {
                <tr>
                  <td colspan="6" class="empty">
                    Nothing posted in these dates.
                  </td>
                </tr>
              }
            </tbody>
            <tfoot>
              <tr>
                <td colspan="3">Total</td>
                <td class="num">{{ money(r.totalDebit) }}</td>
                <td class="num">{{ money(r.totalCredit) }}</td>
                <td class="num">
                  {{ money(r.closingDebit) }} Dr /
                  {{ money(r.closingCredit) }} Cr
                </td>
              </tr>
            </tfoot>
          </table>
        </div>
      }
    </div>
  `,
})
export class TrialBalancePage {
  private readonly api = inject(ApiClient);
  private readonly router = inject(Router);
  protected readonly ctx = inject(AccountsContext);
  protected readonly money = inr;
  protected readonly balance = drCr;

  private readonly range = yearToDate();
  protected readonly from = signal(this.range.from);
  protected readonly to = signal(this.range.to);
  protected readonly includeZero = signal(false);
  protected readonly result = signal<TrialBalance | null>(null);
  protected readonly loading = signal(false);

  /** Rows grouped by class, then group, each with its closing subtotal. */
  protected readonly lines = computed<Line[]>(() => {
    const rows = this.result()?.rows ?? [];
    const out: Line[] = [];
    for (const cls of CLASS_ORDER) {
      const inClass = rows.filter((r) => r.classType === cls.type);
      if (!inClass.length) continue;
      out.push({
        kind: 'class',
        key: `c-${cls.type}`,
        label: cls.label,
        closing: sum(inClass),
      });
      const groups = new Map<number, TrialBalanceRow[]>();
      for (const r of inClass) {
        groups.set(r.groupId, [...(groups.get(r.groupId) ?? []), r]);
      }
      for (const [groupId, list] of groups) {
        out.push({
          kind: 'group',
          key: `g-${groupId}`,
          label: list[0].groupName,
          closing: sum(list),
        });
        for (const row of list) {
          out.push({ kind: 'ledger', key: `l-${row.glAccountId}`, row });
        }
      }
    }
    return out;
  });

  constructor() {
    effect(() => {
      const request = {
        companyId: this.ctx.companyId(),
        dateFrom: this.from(),
        dateTo: this.to(),
        includeZero: this.includeZero(),
      };
      untracked(() => this.load(request));
    });
  }

  protected openLedger(row: TrialBalanceRow): void {
    void this.router.navigate(['/accounts/ledger'], {
      queryParams: {
        ledgerId: row.glAccountId,
        dateFrom: this.from(),
        dateTo: this.to(),
      },
    });
  }

  protected export(): void {
    const r = this.result();
    if (!r) return;
    downloadCsv(
      `trial-balance-${r.dateFrom}-${r.dateTo}.csv`,
      [
        'Code',
        'Ledger',
        'Group',
        'Class',
        'Opening (Dr+)',
        'Debit',
        'Credit',
        'Closing (Dr+)',
      ],
      r.rows.map((x) => [
        x.accountCode,
        x.accountName,
        x.groupName,
        x.classType,
        Number(x.opening),
        Number(x.debit),
        Number(x.credit),
        Number(x.closing),
      ]),
    );
  }

  private load(request: {
    companyId: number | null;
    dateFrom: string;
    dateTo: string;
    includeZero: boolean;
  }): void {
    this.result.set(null);
    if (!request.companyId || !request.dateFrom || !request.dateTo) return;
    this.loading.set(true);
    this.api
      .call(getTrialBalance, { ...request, companyId: request.companyId })
      .pipe(finalize(() => this.loading.set(false)))
      .subscribe((tb) => this.result.set(tb));
  }
}

function sum(rows: TrialBalanceRow[]): number {
  return rows.reduce((total, r) => total + Number(r.closing), 0);
}
