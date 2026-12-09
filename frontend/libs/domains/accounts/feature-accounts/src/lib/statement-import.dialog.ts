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
import {
  ApiClient,
  StatementFormat,
  StatementImportItem,
  StatementPreview,
  importStatement,
  previewStatement,
} from '@trishul/core-api';
import { finalize } from 'rxjs';
import { inr } from './ledger.shared';

export interface StatementImportData {
  bankAccountId: number;
  accountLabel: string;
  file: File;
  preview: StatementPreview;
}

type Mode = StatementFormat['amountMode'];
type Order = StatementFormat['dateOrder'];
type ColumnKey =
  | 'date'
  | 'valueDate'
  | 'description'
  | 'reference'
  | 'debit'
  | 'credit'
  | 'amount'
  | 'drcr'
  | 'balance';

const MODES: { value: Mode; label: string }[] = [
  { value: 'Debit and credit', label: 'Withdrawal and deposit columns' },
  { value: 'Signed amount', label: 'One amount column (minus = withdrawal)' },
  { value: 'Amount and Dr/Cr', label: 'Amount plus a Dr/Cr column' },
];

function blankFormat(): StatementFormat {
  return {
    headerRow: 1,
    date: '',
    valueDate: null,
    description: null,
    reference: null,
    amountMode: 'Debit and credit',
    debit: null,
    credit: null,
    amount: null,
    drcr: null,
    balance: null,
    dateOrder: 'DMY',
  };
}

/** Map a statement file's columns, check the preview, then import it into the account. */
@Component({
  selector: 'trishul-statement-import-dialog',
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
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: '../../../../inventory/data-access/src/lib/inventory.scss',
  styles: `
    mat-dialog-content {
      min-width: min(64rem, 92vw);
    }
    .grid {
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(12rem, 1fr));
      gap: 0 12px;
    }
    .wide {
      grid-column: span 2;
    }
    .facts {
      display: flex;
      flex-wrap: wrap;
      gap: 4px 24px;
      margin: 4px 0 12px;
    }
    .warn {
      color: var(--mat-sys-error);
    }
    details {
      margin: 8px 0;
    }
    .num {
      font-variant-numeric: tabular-nums;
    }
  `,
  template: `
    <h2 mat-dialog-title>Import statement · {{ data.accountLabel }}</h2>
    <mat-dialog-content>
      <p class="muted">
        {{ data.file.name }} ·
        {{
          source() === 'Saved'
            ? 'using the column map saved for this account'
            : source() === 'Guessed'
              ? 'columns guessed from the headers: check them'
              : source() === 'Given'
                ? 'your column map'
                : 'no header row found: pick the header row and columns'
        }}
      </p>
      <div class="grid">
        <mat-form-field appearance="outline">
          <mat-label>Header row</mat-label>
          <input
            matInput
            type="number"
            min="1"
            [value]="format().headerRow"
            (change)="set({ headerRow: +$any($event.target).value || 1 })"
          />
          <mat-hint>Row number in the file</mat-hint>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Date</mat-label>
          <mat-select
            [value]="format().date"
            (valueChange)="set({ date: $event })"
          >
            @for (h of headers(); track $index) {
              <mat-option [value]="h">{{ h }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Dates written as</mat-label>
          <mat-select
            [value]="format().dateOrder ?? 'DMY'"
            (valueChange)="set({ dateOrder: $event })"
          >
            @for (o of orders; track o.value) {
              <mat-option [value]="o.value">{{ o.label }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        @for (c of optional; track c.key) {
          <mat-form-field appearance="outline">
            <mat-label>{{ c.label }}</mat-label>
            <mat-select
              [value]="format()[c.key] ?? null"
              (valueChange)="setColumn(c.key, $event)"
            >
              <mat-option [value]="null">—</mat-option>
              @for (h of headers(); track $index) {
                <mat-option [value]="h">{{ h }}</mat-option>
              }
            </mat-select>
          </mat-form-field>
        }
        <mat-form-field appearance="outline" class="wide">
          <mat-label>Amounts</mat-label>
          <mat-select
            [value]="format().amountMode"
            (valueChange)="set({ amountMode: $event })"
          >
            @for (m of modes; track m.value) {
              <mat-option [value]="m.value">{{ m.label }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        @for (c of amountColumns(); track c.key) {
          <mat-form-field appearance="outline">
            <mat-label>{{ c.label }}</mat-label>
            <mat-select
              [value]="format()[c.key] ?? null"
              (valueChange)="setColumn(c.key, $event)"
            >
              @for (h of headers(); track $index) {
                <mat-option [value]="h">{{ h }}</mat-option>
              }
            </mat-select>
          </mat-form-field>
        }
      </div>
      <button mat-stroked-button [disabled]="busy()" (click)="refresh()">
        <mat-icon>refresh</mat-icon>Read again with these columns
      </button>

      @if (busy()) {
        <mat-progress-bar mode="indeterminate" />
      }
      @if (preview(); as p) {
        <div class="facts">
          <span
            ><strong>{{ p.linesFound }}</strong> transactions</span
          >
          @if (p.periodFrom) {
            <span
              >{{ p.periodFrom | date: 'dd MMM yyyy' }} –
              {{ p.periodTo | date: 'dd MMM yyyy' }}</span
            >
          }
          <span>Withdrawals {{ money(p.totalDebit) }}</span>
          <span>Deposits {{ money(p.totalCredit) }}</span>
          @if (p.balanceBreaks) {
            <span class="warn"
              >{{ p.balanceBreaks }} row(s) where the balance does not add
              up</span
            >
          }
        </div>
        @if (p.skippedCount) {
          <details>
            <summary>{{ p.skippedCount }} row(s) not read</summary>
            <ul>
              @for (s of p.skipped; track $index) {
                <li class="muted">{{ s }}</li>
              }
            </ul>
          </details>
        }
        @if (p.lines.length) {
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
                @for (l of p.lines; track $index) {
                  <tr>
                    <td class="nowrap">
                      {{ l.statementDate | date: 'dd MMM yyyy' }}
                    </td>
                    <td>{{ l.description ?? '' }}</td>
                    <td>{{ l.reference ?? '' }}</td>
                    <td class="num">{{ money(l.debit, true) }}</td>
                    <td class="num">{{ money(l.credit, true) }}</td>
                    <td class="num">
                      {{ (l.balance ?? null) === null ? '' : money(l.balance) }}
                    </td>
                  </tr>
                }
              </tbody>
            </table>
          </div>
          @if (p.linesFound > p.lines.length) {
            <p class="muted">
              First {{ p.lines.length }} of {{ p.linesFound }} shown.
            </p>
          }
        } @else {
          <p class="warn">
            No transactions read. Check the header row and the date and amount
            columns.
          </p>
          @if (p.rawRows.length) {
            <div class="table-scroll">
              <table class="plain wide">
                <tbody>
                  @for (r of p.rawRows.slice(0, 8); track $index) {
                    <tr>
                      @for (c of r; track $index) {
                        <td>{{ c ?? '' }}</td>
                      }
                    </tr>
                  }
                </tbody>
              </table>
            </div>
          }
        }
      }
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button mat-dialog-close>Cancel</button>
      <button
        mat-flat-button
        [disabled]="!canImport() || busy()"
        (click)="save()"
      >
        Import {{ preview()?.linesFound ?? 0 }} transactions
      </button>
    </mat-dialog-actions>
  `,
})
export class StatementImportDialog {
  protected readonly data = inject<StatementImportData>(MAT_DIALOG_DATA);
  private readonly ref = inject(
    MatDialogRef<StatementImportDialog, StatementImportItem>,
  );
  private readonly api = inject(ApiClient);
  protected readonly money = inr;
  protected readonly modes = MODES;
  protected readonly orders: { value: Order; label: string }[] = [
    { value: 'DMY', label: '31/03/2026 (day first)' },
    { value: 'MDY', label: '03/31/2026 (month first)' },
    { value: 'YMD', label: '2026-03-31 (year first)' },
  ];
  protected readonly optional: { key: ColumnKey; label: string }[] = [
    { key: 'description', label: 'Narration' },
    { key: 'reference', label: 'Cheque / reference' },
    { key: 'valueDate', label: 'Value date' },
    { key: 'balance', label: 'Balance' },
  ];

  protected readonly preview = signal<StatementPreview>(this.data.preview);
  protected readonly format = signal<StatementFormat>(
    this.data.preview.format ?? blankFormat(),
  );
  protected readonly busy = signal(false);
  protected readonly headers = computed(() =>
    this.preview().headers.filter((h) => !!h),
  );
  protected readonly source = computed(() => this.preview().formatSource);
  protected readonly amountColumns = computed<
    { key: ColumnKey; label: string }[]
  >(() => {
    switch (this.format().amountMode) {
      case 'Signed amount':
        return [{ key: 'amount', label: 'Amount' }];
      case 'Amount and Dr/Cr':
        return [
          { key: 'amount', label: 'Amount' },
          { key: 'drcr', label: 'Dr/Cr' },
        ];
      default:
        return [
          { key: 'debit', label: 'Withdrawal (debit)' },
          { key: 'credit', label: 'Deposit (credit)' },
        ];
    }
  });
  protected readonly canImport = computed(() => {
    const f = this.format();
    return (
      !!f.date &&
      this.amountColumns().every((c) => !!f[c.key]) &&
      this.preview().linesFound > 0
    );
  });

  protected set(change: Partial<StatementFormat>): void {
    this.format.update((f) => ({ ...f, ...change }));
  }

  protected setColumn(key: ColumnKey, value: string | null): void {
    this.set({ [key]: value } as Partial<StatementFormat>);
  }

  protected refresh(): void {
    const format = this.format();
    this.busy.set(true);
    this.api
      .call(previewStatement, {
        bankAccountId: this.data.bankAccountId,
        body: {
          file: this.data.file as unknown as string,
          format: format.date ? JSON.stringify(format) : null,
        },
      })
      .pipe(finalize(() => this.busy.set(false)))
      .subscribe((p) => {
        this.preview.set(p);
        if (p.format) {
          this.format.set(p.format);
        }
      });
  }

  protected save(): void {
    if (!this.canImport()) {
      return;
    }
    this.busy.set(true);
    this.api
      .call(importStatement, {
        bankAccountId: this.data.bankAccountId,
        body: {
          file: this.data.file as unknown as string,
          format: JSON.stringify(this.format()),
        },
      })
      .pipe(finalize(() => this.busy.set(false)))
      .subscribe((item) => this.ref.close(item));
  }
}
