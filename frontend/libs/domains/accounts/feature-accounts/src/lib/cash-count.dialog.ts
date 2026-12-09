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
  MatDialogTitle,
} from '@angular/material/dialog';
import { MatFormField, MatHint, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { ACC_CASH_RECONCILE } from '@trishul/accounts-data-access';
import {
  ApiClient,
  BankAccountItem,
  CashCollector,
  CashCountDetail,
  CashDay,
  Denomination,
  approveCashCount,
  createCashCount,
  escalateCashCount,
  getCashCount,
  getCashDay,
  recountCash,
} from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import { StatusBadge, StatusSeverity } from '@trishul/shared-ui';
import { Observable, finalize } from 'rxjs';
import { JournalDialog } from './journal.dialog';
import { inr } from './ledger.shared';

export const CASH_STATUS: Record<string, StatusSeverity> = {
  Matched: 'success',
  Mismatch: 'warn',
  Escalated: 'danger',
  Approved: 'info',
  Open: 'contrast',
};

/** Notes and coins, in rupees (backend: cash_schemas.DENOMINATIONS). */
const NOTES = [500, 200, 100, 50, 20, 10, 5, 2, 1];

type Mode = 'count' | 'recount' | 'approve' | 'escalate' | null;

export interface CashCountDialogData {
  /** An existing count to show; else a new count for one of these cash accounts. */
  countId?: number;
  cashAccounts?: BankAccountItem[];
}

interface Figures {
  openingAmount: string | null;
  cashInAmount: string | null;
  cashOutAmount: string | null;
  depositedAmount: string;
  expectedAmount: string;
  collectors: CashCollector[];
}

function today(): string {
  return new Date().toLocaleDateString('en-CA');
}

/**
 * A branch's cash count for one day: what the books say (opening, cash in, cash out, deposits, the day's
 * receipts by collector), the amount counted (optionally note by note) and, when they differ, the reason and the
 * decision (approve or escalate) by someone other than the counter.
 */
@Component({
  selector: 'trishul-cash-count-dialog',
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
      min-width: min(44rem, 88vw);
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
    table.figures td.num,
    table.notes td.num {
      text-align: right;
      font-variant-numeric: tabular-nums;
    }
    table.figures tr.total td {
      font-weight: 600;
      border-top: 1px solid var(--mat-sys-outline-variant);
    }
    table.notes input {
      width: 5rem;
      text-align: right;
      font: inherit;
      padding: 2px 4px;
    }
    .diff {
      font-weight: 600;
    }
    .short {
      color: var(--mat-sys-error);
    }
    .excess {
      color: var(--mat-sys-tertiary);
    }
    .warn {
      color: var(--mat-sys-error);
    }
    h3 {
      margin: 16px 0 4px;
      font: var(--mat-sys-title-small);
    }
    dl {
      display: grid;
      grid-template-columns: max-content 1fr;
      gap: 6px 16px;
      margin: 8px 0;
    }
    dt {
      color: var(--mat-sys-on-surface-variant);
    }
    dd {
      margin: 0;
    }
  `,
  template: `
    <h2 mat-dialog-title>
      @if (count(); as c) {
        Cash count · {{ c.branchName }} ·
        {{ c.reconDate | date: 'dd MMM yyyy' }}
      } @else {
        Count cash
      }
    </h2>
    <mat-dialog-content>
      @if (busy()) {
        <mat-progress-bar mode="indeterminate" />
      }
      @if (!count()) {
        <div class="form">
          <mat-form-field appearance="outline">
            <mat-label>Branch cash</mat-label>
            <mat-select
              [value]="accountId()"
              (valueChange)="accountId.set($event); loadDay()"
            >
              @for (a of accounts; track a.id) {
                <mat-option [value]="a.id">{{
                  a.branchName ?? a.accountName
                }}</mat-option>
              }
            </mat-select>
          </mat-form-field>
          <mat-form-field appearance="outline">
            <mat-label>Day</mat-label>
            <input
              matInput
              type="date"
              [max]="todayIso"
              [value]="date()"
              (change)="date.set($any($event.target).value); loadDay()"
            />
          </mat-form-field>
        </div>
        @if (day()?.countId) {
          <p class="warn">
            This day is already counted.
            <button mat-button type="button" (click)="openExisting()">
              Open it
            </button>
          </p>
        }
      } @else {
        @let c = count()!;
        <dl>
          <dt>Status</dt>
          <dd>
            <trishul-status-badge [status]="c.status" [severities]="severity" />
          </dd>
          <dt>Counted by</dt>
          <dd>{{ c.countedBy ?? '' }}</dd>
          @if (c.reason) {
            <dt>Reason</dt>
            <dd>{{ c.reason }}</dd>
          }
          @if (c.decisionNote) {
            <dt>{{ c.status === 'Escalated' ? 'Escalated' : 'Note' }}</dt>
            <dd>{{ c.decisionNote }}</dd>
          }
          @if (c.approvedBy) {
            <dt>Approved by</dt>
            <dd>
              {{ c.approvedBy }} ·
              {{ c.approvedAt | date: 'dd MMM yyyy, HH:mm' }}
            </dd>
          }
          @if (c.journalId) {
            <dt>Posted</dt>
            <dd>
              <button mat-button type="button" (click)="journal(c.journalId)">
                {{ c.journalNo }}
              </button>
            </dd>
          }
        </dl>
      }

      @if (figures(); as f) {
        <h3>The books</h3>
        <table class="plain figures">
          <tbody>
            <tr>
              <td>Opening balance</td>
              <td class="num">{{ money(f.openingAmount) }}</td>
            </tr>
            <tr>
              <td>Cash in</td>
              <td class="num">{{ money(f.cashInAmount) }}</td>
            </tr>
            <tr>
              <td>
                Cash out
                @if (+f.depositedAmount) {
                  <span class="muted"
                    >(of which {{ money(f.depositedAmount) }} to bank)</span
                  >
                }
              </td>
              <td class="num">− {{ money(f.cashOutAmount) }}</td>
            </tr>
            <tr class="total">
              <td>Cash expected</td>
              <td class="num">{{ money(f.expectedAmount) }}</td>
            </tr>
          </tbody>
        </table>
        @if (f.collectors.length) {
          <h3>Cash receipts by collector</h3>
          <table class="plain figures">
            <tbody>
              @for (p of f.collectors; track p.employeeId) {
                <tr>
                  <td>{{ p.name }}</td>
                  <td class="muted">
                    {{ p.receipts }} receipt{{ p.receipts === 1 ? '' : 's' }}
                  </td>
                  <td class="num">{{ money(p.amount) }}</td>
                </tr>
              }
            </tbody>
          </table>
        }
      }

      @if (count(); as c) {
        @if (mode() === null) {
          <h3>The count</h3>
          <table class="plain figures">
            <tbody>
              <tr>
                <td>Counted</td>
                <td class="num">{{ money(c.countedAmount) }}</td>
              </tr>
              <tr>
                <td>Difference</td>
                <td
                  class="num diff"
                  [class.short]="+c.differenceAmount < 0"
                  [class.excess]="+c.differenceAmount > 0"
                >
                  {{ differenceText(c.differenceAmount) }}
                </td>
              </tr>
            </tbody>
          </table>
          @if (c.denominations?.length) {
            <p class="muted">
              @for (d of c.denominations; track d.value) {
                ₹{{ d.value }} × {{ d.count }}{{ $last ? '' : ' · ' }}
              }
            </p>
          }
        }
      }

      @if (mode() === 'count' || mode() === 'recount') {
        @if (figures()) {
          <h3>Count the cash</h3>
          <table class="plain notes">
            <tbody>
              @for (n of notes; track n; let i = $index) {
                <tr>
                  <td>₹{{ n }} ×</td>
                  <td>
                    <input
                      type="number"
                      min="0"
                      [attr.aria-label]="'Number of ₹' + n"
                      [value]="pieces()[i] || ''"
                      (input)="setPieces(i, $any($event.target).value)"
                    />
                  </td>
                  <td class="num">{{ money(n * (pieces()[i] || 0), true) }}</td>
                </tr>
              }
            </tbody>
          </table>
          <div class="form">
            <mat-form-field appearance="outline">
              <mat-label>Cash counted (₹)</mat-label>
              <input
                matInput
                type="number"
                min="0"
                step="0.01"
                [value]="counted()"
                (input)="typed.set($any($event.target).value)"
              />
              <mat-hint>{{
                notesTotal()
                  ? 'From the notes and coins above'
                  : 'Or list notes and coins above'
              }}</mat-hint>
            </mat-form-field>
            <div>
              @if (counted() !== '') {
                <p
                  class="diff"
                  [class.short]="difference() < 0"
                  [class.excess]="difference() > 0"
                >
                  {{ differenceText(difference()) }}
                </p>
              }
            </div>
            @if (difference() !== 0 && counted() !== '') {
              <mat-form-field appearance="outline" class="wide">
                <mat-label>Why does it differ?</mat-label>
                <input
                  matInput
                  maxlength="300"
                  [value]="reason()"
                  (input)="reason.set($any($event.target).value)"
                />
                <mat-hint
                  >Someone else approves the difference before it is
                  booked.</mat-hint
                >
              </mat-form-field>
            }
          </div>
        }
      }

      @if (mode() === 'approve' || mode() === 'escalate') {
        <div class="form">
          <mat-form-field appearance="outline" class="wide">
            <mat-label>{{
              mode() === 'approve' ? 'Note (optional)' : 'Why escalate?'
            }}</mat-label>
            <input
              matInput
              maxlength="300"
              [value]="note()"
              (input)="note.set($any($event.target).value)"
            />
            @if (mode() === 'approve') {
              <mat-hint>{{ approveHint() }}</mat-hint>
            }
          </mat-form-field>
        </div>
      }
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      @if (mode() === null) {
        @if (count(); as c) {
          @if (canCount && open(c)) {
            <button mat-button type="button" (click)="start('recount')">
              <mat-icon>calculate</mat-icon>Recount
            </button>
            @if (!isCounter(c)) {
              @if (c.status === 'Mismatch') {
                <button mat-button type="button" (click)="start('escalate')">
                  Escalate
                </button>
              }
              <button mat-flat-button type="button" (click)="start('approve')">
                Approve difference
              </button>
            }
          }
        }
        <button mat-button mat-dialog-close>Close</button>
      } @else {
        @if (count()) {
          <button mat-button type="button" (click)="mode.set(null)">
            Back
          </button>
        } @else {
          <button mat-button mat-dialog-close>Cancel</button>
        }
        <button
          mat-flat-button
          type="button"
          [disabled]="!ready() || busy()"
          (click)="save()"
        >
          {{ saveLabel() }}
        </button>
      }
    </mat-dialog-actions>
  `,
})
export class CashCountDialog {
  private readonly api = inject(ApiClient);
  private readonly dialog = inject(MatDialog);
  private readonly auth = inject(AuthStore);
  private readonly data = inject<CashCountDialogData>(MAT_DIALOG_DATA);
  protected readonly canCount = this.auth.hasPermission(ACC_CASH_RECONCILE);
  protected readonly accounts = this.data.cashAccounts ?? [];
  protected readonly severity = CASH_STATUS;
  protected readonly notes = NOTES;
  protected readonly todayIso = today();
  protected readonly money = inr;

  protected readonly count = signal<CashCountDetail | null>(null);
  protected readonly day = signal<CashDay | null>(null);
  protected readonly mode = signal<Mode>(null);
  protected readonly accountId = signal<number | null>(
    this.accounts.length === 1 ? this.accounts[0].id : null,
  );
  protected readonly date = signal(today());
  protected readonly pieces = signal<number[]>(NOTES.map(() => 0));
  protected readonly typed = signal('');
  protected readonly reason = signal('');
  protected readonly note = signal('');
  protected readonly busy = signal(false);
  /** Set once something changed, so the list reloads. */
  changed = false;

  /** The books shown: the live day while counting, else what was stored with the count. */
  protected readonly figures = computed<Figures | null>(() => {
    const d = this.day();
    const c = this.count();
    if (d && (this.mode() === 'count' || this.mode() === 'recount' || !c)) {
      return d;
    }
    return c;
  });
  protected readonly notesTotal = computed(() =>
    this.pieces().reduce((sum, n, i) => sum + n * NOTES[i], 0),
  );
  protected readonly counted = computed(() =>
    this.notesTotal() ? String(this.notesTotal()) : this.typed(),
  );
  protected readonly difference = computed(() => {
    const f = this.figures();
    const counted = this.counted();
    if (!f || counted === '') {
      return 0;
    }
    return round(Number(counted) - Number(f.expectedAmount));
  });
  protected readonly ready = computed(() => {
    switch (this.mode()) {
      case 'count':
      case 'recount':
        return (
          !!this.figures() &&
          this.counted() !== '' &&
          Number(this.counted()) >= 0 &&
          !(this.mode() === 'count' && this.day()?.countId) &&
          (this.difference() === 0 || this.reason().trim().length >= 3)
        );
      case 'escalate':
        return this.note().trim().length >= 3;
      default:
        return true;
    }
  });
  protected readonly saveLabel = computed(() => {
    switch (this.mode()) {
      case 'approve':
        return 'Approve and book';
      case 'escalate':
        return 'Escalate';
      default:
        return 'Save count';
    }
  });
  protected readonly approveHint = computed(() => {
    const c = this.count();
    const d = Number(c?.differenceAmount ?? 0);
    const amount = inr(Math.abs(d));
    return d < 0
      ? `Books ${amount} as cash short (Cash Short / Excess, an expense).`
      : `Books ${amount} as cash excess (Cash Short / Excess).`;
  });

  constructor() {
    if (this.data.countId) {
      this.load(this.data.countId);
    } else {
      this.mode.set('count');
      this.loadDay();
    }
  }

  protected open(c: CashCountDetail): boolean {
    return c.status === 'Mismatch' || c.status === 'Escalated';
  }

  protected isCounter(c: CashCountDetail): boolean {
    return c.countedByUserId === this.auth.user()?.id;
  }

  protected differenceText(value: string | number): string {
    const d = Number(value);
    if (d === 0) {
      return 'Matches the books';
    }
    return d < 0 ? `Short by ${inr(-d)}` : `Excess of ${inr(d)}`;
  }

  protected setPieces(index: number, value: string): void {
    const n = Math.max(0, Math.floor(Number(value) || 0));
    this.pieces.update((list) => list.map((v, i) => (i === index ? n : v)));
  }

  protected start(mode: Mode): void {
    this.note.set('');
    if (mode === 'recount') {
      const c = this.count();
      this.pieces.set(NOTES.map(() => 0));
      this.typed.set('');
      this.reason.set(c?.reason ?? '');
      if (c) {
        this.busy.set(true);
        this.api
          .call(getCashDay, { branchId: c.branchId, reconDate: c.reconDate })
          .pipe(finalize(() => this.busy.set(false)))
          .subscribe((d) => this.day.set(d));
      }
    }
    this.mode.set(mode);
  }

  protected loadDay(): void {
    const account = this.accounts.find((a) => a.id === this.accountId());
    const date = this.date();
    this.day.set(null);
    if (!account?.branchId || !date) {
      return;
    }
    this.busy.set(true);
    this.api
      .call(getCashDay, { branchId: account.branchId, reconDate: date })
      .pipe(finalize(() => this.busy.set(false)))
      .subscribe((d) => this.day.set(d));
  }

  protected openExisting(): void {
    const id = this.day()?.countId;
    if (id) {
      this.day.set(null);
      this.load(id);
    }
  }

  protected save(): void {
    const denominations = this.denominations();
    const counted = this.counted();
    const reason = this.reason().trim() || null;
    let request: Observable<CashCountDetail>;
    const c = this.count();
    switch (this.mode()) {
      case 'count': {
        const d = this.day();
        if (!d) {
          return;
        }
        request = this.api.call(createCashCount, {
          body: {
            branchId: d.branchId,
            reconDate: d.reconDate,
            countedAmount: counted,
            denominations,
            reason,
          },
        });
        break;
      }
      case 'recount':
        if (!c) {
          return;
        }
        request = this.api.call(recountCash, {
          countId: c.id,
          body: { countedAmount: counted, denominations, reason },
        });
        break;
      case 'approve':
        if (!c) {
          return;
        }
        request = this.api.call(approveCashCount, {
          countId: c.id,
          body: { note: this.note().trim() || null },
        });
        break;
      default:
        if (!c) {
          return;
        }
        request = this.api.call(escalateCashCount, {
          countId: c.id,
          body: { note: this.note().trim() },
        });
    }
    this.busy.set(true);
    request.pipe(finalize(() => this.busy.set(false))).subscribe((saved) => {
      this.changed = true;
      this.day.set(null);
      this.mode.set(null);
      this.count.set(saved);
    });
  }

  protected journal(journalId: number): void {
    this.dialog.open(JournalDialog, { data: { journalId } });
  }

  private denominations(): Denomination[] | null {
    if (!this.notesTotal()) {
      return null;
    }
    return NOTES.map((value, i) => ({ value, count: this.pieces()[i] })).filter(
      (d) => d.count > 0,
    );
  }

  private load(countId: number): void {
    this.busy.set(true);
    this.api
      .call(getCashCount, { countId })
      .pipe(finalize(() => this.busy.set(false)))
      .subscribe((c) => {
        this.mode.set(null);
        this.count.set(c);
      });
  }
}

function round(value: number): number {
  return Math.round(value * 100) / 100;
}
