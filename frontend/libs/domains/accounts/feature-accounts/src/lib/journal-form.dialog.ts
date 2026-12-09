import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  signal,
} from '@angular/core';
import {
  MatAutocomplete,
  MatAutocompleteTrigger,
} from '@angular/material/autocomplete';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatCheckbox } from '@angular/material/checkbox';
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
import { MatOption, MatSelect } from '@angular/material/select';
import { MatSnackBar } from '@angular/material/snack-bar';
import {
  ApiClient,
  JournalOptionLedger,
  JournalOptions,
  JournalParty,
  JournalVoucherCreate,
  VoucherDetail,
  VoucherTemplateDetail,
  createJournalVoucher,
  listJournalVoucherParties,
} from '@trishul/core-api';
import { finalize } from 'rxjs';
import { inr } from './ledger.shared';
import {
  QuickEntryRef,
  fillNarration,
  saveQuickEntry,
} from './quick-entry.shared';

export interface JournalFormData {
  companyId: number;
  options: JournalOptions;
  /** A quick entry to fill the form from. */
  template?: VoucherTemplateDetail;
}

interface LineDraft {
  key: number;
  ledgerId: number | null;
  debit: string;
  credit: string;
  partyId: number | null;
  partyText: string;
  parties: JournalParty[];
  costCentreId: number | null;
  narration: string;
  /** Dr or Cr from a quick entry whose amount is typed each time. */
  side: 'Dr' | 'Cr' | null;
  problem?: string | null;
}

function round2(n: number): number {
  return Math.round((n + Number.EPSILON) * 100) / 100;
}

function today(): string {
  return new Date().toLocaleDateString('en-CA');
}

/** The first day of the month after `date` (yyyy-mm-dd): the usual date to reverse a month-end accrual. */
function nextMonthStart(date: string): string {
  const [y, m] = date.split('-').map(Number);
  return m === 12
    ? `${y + 1}-01-01`
    : `${y}-${String(m + 1).padStart(2, '0')}-01`;
}

/**
 * Enter a journal voucher: debit and credit lines that must balance. Debtors / creditors lines name the customer /
 * supplier. Bank and cash go through payment, receipt or contra vouchers. Above the approval limit it waits for
 * someone else's approval.
 */
@Component({
  selector: 'trishul-journal-form-dialog',
  imports: [
    MatDialogTitle,
    MatDialogContent,
    MatDialogActions,
    MatDialogClose,
    MatAutocomplete,
    MatAutocompleteTrigger,
    MatButton,
    MatIconButton,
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
      min-width: min(70rem, 92vw);
    }
    .grid {
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(13rem, 1fr));
      gap: 0 12px;
      align-items: center;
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
    .party {
      min-width: 12rem;
    }
    .small {
      width: 7.5rem;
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
    .grow {
      flex: 1;
    }
  `,
  template: `
    <h2 mat-dialog-title>
      {{ quickEntry() ? quickEntry()?.name : 'New journal' }}
    </h2>
    <mat-dialog-content>
      @if (templateProblems.length) {
        <ul class="warn">
          @for (p of templateProblems; track $index) {
            <li>{{ p }}</li>
          }
        </ul>
      }
      <div class="grid">
        <mat-form-field appearance="outline">
          <mat-label>Date</mat-label>
          <input
            matInput
            type="date"
            [value]="date()"
            (change)="setDate($any($event.target).value)"
          />
        </mat-form-field>
        @if (branches.length) {
          <mat-form-field appearance="outline">
            <mat-label>Branch</mat-label>
            <mat-select
              [value]="branchId()"
              (valueChange)="branchId.set($event)"
            >
              <mat-option [value]="null">—</mat-option>
              @for (b of branches; track b.id) {
                <mat-option [value]="b.id">{{ b.name }}</mat-option>
              }
            </mat-select>
          </mat-form-field>
        }
        <mat-form-field appearance="outline">
          <mat-label>Reference</mat-label>
          <input
            matInput
            maxlength="60"
            [value]="reference()"
            (input)="reference.set($any($event.target).value)"
          />
          <mat-hint>Bill or working paper no</mat-hint>
        </mat-form-field>
        <mat-checkbox
          [checked]="reverse()"
          (change)="setReverse($event.checked)"
          >Reverse automatically</mat-checkbox
        >
        @if (reverse()) {
          <mat-form-field appearance="outline">
            <mat-label>Reverse on</mat-label>
            <input
              matInput
              type="date"
              [min]="date()"
              [value]="reverseOn()"
              (change)="reverseOn.set($any($event.target).value)"
            />
            <mat-hint>For a month-end accrual</mat-hint>
          </mat-form-field>
        }
      </div>

      <div class="table-scroll">
        <table class="plain wide lines">
          <thead>
            <tr>
              <th>Ledger</th>
              <th>Customer / supplier</th>
              <th class="num">Debit</th>
              <th class="num">Credit</th>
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
                      (valueChange)="setLedger(i, $event)"
                      aria-label="Ledger"
                    >
                      @for (g of ledgers; track g.id) {
                        <mat-option
                          [value]="g.id"
                          [disabled]="g.automatic && !canUseAutomatic"
                          >{{ g.accountCode }} · {{ g.accountName
                          }}{{ g.automatic ? ' (automatic)' : '' }}</mat-option
                        >
                      }
                    </mat-select>
                  </mat-form-field>
                  @if (l.problem) {
                    <div class="warn">{{ l.problem }}</div>
                  }
                </td>
                <td class="party">
                  @if (partyOf(l); as kind) {
                    <mat-form-field
                      appearance="outline"
                      subscriptSizing="dynamic"
                    >
                      <input
                        matInput
                        [attr.aria-label]="kind"
                        [placeholder]="kind"
                        [value]="l.partyText"
                        [matAutocomplete]="auto"
                        (input)="
                          searchParty(i, kind, $any($event.target).value)
                        "
                      />
                      <mat-autocomplete
                        #auto="matAutocomplete"
                        [displayWith]="partyName"
                        (optionSelected)="pickParty(i, $event.option.value)"
                      >
                        @for (p of l.parties; track p.id) {
                          <mat-option [value]="p"
                            >{{ p.name }}
                            @if (p.code) {
                              <span class="muted">· {{ p.code }}</span>
                            }
                          </mat-option>
                        }
                      </mat-autocomplete>
                    </mat-form-field>
                  }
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
                      [placeholder]="l.side === 'Dr' ? 'Dr' : ''"
                      [value]="l.debit"
                      (input)="setAmount(i, 'debit', $any($event.target).value)"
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
                      [placeholder]="l.side === 'Cr' ? 'Cr' : ''"
                      [value]="l.credit"
                      (input)="
                        setAmount(i, 'credit', $any($event.target).value)
                      "
                    />
                  </mat-form-field>
                </td>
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
                    [disabled]="lines().length <= 2"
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
      <div class="totals">
        <span
          >Debit <strong>{{ money(debit()) }}</strong></span
        >
        <span
          >Credit <strong>{{ money(credit()) }}</strong></span
        >
        @if (difference()) {
          <span class="warn"
            >Difference <strong>{{ money(difference()) }}</strong></span
          >
        }
      </div>

      <mat-form-field appearance="outline" class="full">
        <mat-label>Narration</mat-label>
        <textarea
          matInput
          rows="2"
          maxlength="500"
          [value]="narration()"
          (input)="narration.set($any($event.target).value)"
        ></textarea>
        <mat-hint>Why the entry is made (required)</mat-hint>
      </mat-form-field>
      @if (needsApproval()) {
        <p class="muted">
          Above {{ money(limit) }}: this journal waits for approval by someone
          else before it posts.
        </p>
      }
      @if (!canUseAutomatic) {
        <p class="muted">
          Ledgers marked (automatic) take postings from invoices, GRNs and stock
          documents; using them on a journal needs the "automatic ledgers"
          permission.
        </p>
      }
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button
        mat-button
        [disabled]="!templateValid() || saving()"
        (click)="saveTemplate()"
      >
        <mat-icon>bookmark_add</mat-icon>Save as quick entry
      </button>
      <span class="grow"></span>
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
export class JournalFormDialog {
  private readonly data = inject<JournalFormData>(MAT_DIALOG_DATA);
  private readonly ref = inject(MatDialogRef<JournalFormDialog, VoucherDetail>);
  private readonly api = inject(ApiClient);
  private readonly dialog = inject(MatDialog);
  private readonly snack = inject(MatSnackBar);
  protected readonly money = inr;
  protected readonly ledgers = this.data.options.ledgers;
  protected readonly centres = this.data.options.costCentres;
  protected readonly branches = this.data.options.branches;
  protected readonly canUseAutomatic = this.data.options.canUseAutomatic;
  protected readonly limit = Number(this.data.options.approvalLimit);
  private readonly byId = new Map<number, JournalOptionLedger>(
    this.ledgers.map((g) => [g.id, g]),
  );

  private nextKey = 1;
  protected readonly date = signal(today());
  protected readonly branchId = signal<number | null>(null);
  protected readonly reference = signal('');
  protected readonly reverse = signal(false);
  protected readonly reverseOn = signal('');
  protected readonly narration = signal('');
  protected readonly lines = signal<LineDraft[]>([this.blank(), this.blank()]);
  protected readonly saving = signal(false);
  /** The quick entry this form came from (or was saved as). */
  protected readonly quickEntry = signal<QuickEntryRef | null>(null);
  protected readonly templateProblems: string[] = [];
  /** The quick entry's narration with {month} / {date}; refilled when the date changes. */
  private narrationPattern: string | null = null;

  constructor() {
    if (this.data.template) {
      this.fill(this.data.template);
    }
  }

  protected readonly debit = computed(() =>
    round2(this.lines().reduce((s, l) => s + (Number(l.debit) || 0), 0)),
  );
  protected readonly credit = computed(() =>
    round2(this.lines().reduce((s, l) => s + (Number(l.credit) || 0), 0)),
  );
  protected readonly difference = computed(() =>
    round2(Math.abs(this.debit() - this.credit())),
  );
  protected readonly needsApproval = computed(() => this.debit() > this.limit);
  protected readonly valid = computed(() => {
    if (!this.date() || this.narration().trim().length < 3) {
      return false;
    }
    if (this.reverse() && !(this.reverseOn() > this.date())) {
      return false;
    }
    const lines = this.lines();
    return (
      lines.length >= 2 &&
      lines.every(
        (l) =>
          l.ledgerId &&
          Number(l.debit) > 0 !== Number(l.credit) > 0 &&
          (!this.partyOf(l) || l.partyId),
      ) &&
      this.debit() > 0 &&
      this.difference() === 0
    );
  });

  protected readonly partyName = (p: JournalParty | string | null): string =>
    typeof p === 'string' ? p : (p?.name ?? '');

  protected partyOf(l: LineDraft): 'Customer' | 'Supplier' | null {
    const party = l.ledgerId ? this.byId.get(l.ledgerId)?.party : null;
    return party === 'Customer' || party === 'Supplier' ? party : null;
  }

  protected setDate(value: string): void {
    const pattern = this.narrationPattern;
    if (pattern && this.narration() === fillNarration(pattern, this.date())) {
      this.narration.set(fillNarration(pattern, value));
    }
    this.date.set(value);
    if (this.reverse() && value) {
      this.reverseOn.set(nextMonthStart(value));
    }
  }

  protected setReverse(on: boolean): void {
    this.reverse.set(on);
    this.reverseOn.set(on && this.date() ? nextMonthStart(this.date()) : '');
  }

  protected setLine(index: number, change: Partial<LineDraft>): void {
    this.lines.update((rows) =>
      rows.map((r, i) => (i === index ? { ...r, ...change } : r)),
    );
  }

  protected setLedger(index: number, ledgerId: number): void {
    const was = this.partyOf(this.lines()[index]);
    this.setLine(index, { ledgerId, problem: null });
    if (this.partyOf(this.lines()[index]) !== was) {
      this.setLine(index, { partyId: null, partyText: '', parties: [] });
    }
  }

  /** Typing a debit clears the credit of the same line, and the other way round. */
  protected setAmount(
    index: number,
    side: 'debit' | 'credit',
    value: string,
  ): void {
    const other = side === 'debit' ? 'credit' : 'debit';
    this.setLine(index, {
      [side]: value,
      ...(Number(value) > 0
        ? { [other]: '', side: side === 'debit' ? 'Dr' : 'Cr' }
        : {}),
    });
  }

  protected searchParty(
    index: number,
    party: 'Customer' | 'Supplier',
    text: string,
  ): void {
    this.setLine(index, { partyText: text, partyId: null });
    if (text.trim().length < 2) {
      this.setLine(index, { parties: [] });
      return;
    }
    const key = this.lines()[index].key;
    this.api
      .call(listJournalVoucherParties, {
        companyId: this.data.companyId,
        party,
        search: text.trim(),
      })
      .subscribe((parties) =>
        this.lines.update((rows) =>
          rows.map((r) =>
            r.key === key && r.partyText === text ? { ...r, parties } : r,
          ),
        ),
      );
  }

  protected pickParty(index: number, p: JournalParty): void {
    this.setLine(index, { partyId: p.id, partyText: p.name });
  }

  /** Dr / Cr of a line: from its amount, else from the quick entry. */
  private sideOf(l: LineDraft): 'Dr' | 'Cr' | null {
    return Number(l.debit) > 0 ? 'Dr' : Number(l.credit) > 0 ? 'Cr' : l.side;
  }

  /** A quick entry needs a ledger and a side on every line; amounts may stay empty. */
  protected readonly templateValid = computed(() => {
    const sides = this.lines().map((l) => this.sideOf(l));
    return (
      this.lines().length >= 2 &&
      this.lines().every((l) => !!l.ledgerId) &&
      sides.includes('Dr') &&
      sides.includes('Cr') &&
      !sides.includes(null)
    );
  });

  protected saveTemplate(): void {
    if (!this.templateValid()) {
      return;
    }
    const pattern = this.narrationPattern;
    const narration =
      pattern && this.narration() === fillNarration(pattern, this.date())
        ? pattern
        : this.narration().trim() || null;
    saveQuickEntry(
      this.dialog,
      this.api,
      this.data.companyId,
      this.quickEntry(),
      {
        voucherType: 'Journal',
        branchId: this.branchId(),
        reverseNextMonth: this.reverse(),
        narration,
        lines: this.lines().map((l) => {
          const party = this.partyOf(l);
          const amount =
            Number(l.debit) > 0
              ? l.debit
              : Number(l.credit) > 0
                ? l.credit
                : null;
          return {
            glAccountId: l.ledgerId as number,
            entrySide: this.sideOf(l),
            amount,
            customerId: party === 'Customer' ? l.partyId : null,
            supplierId: party === 'Supplier' ? l.partyId : null,
            costCentreId: l.costCentreId,
            narration: l.narration.trim() || null,
          };
        }),
      },
    ).subscribe((saved) => {
      if (saved) {
        this.quickEntry.set({
          id: saved.id,
          name: saved.name,
          rowVersion: saved.rowVersion,
        });
        this.snack.open(`Quick entry “${saved.name}” saved.`, 'OK', {
          duration: 3000,
        });
      }
    });
  }

  private fill(t: VoucherTemplateDetail): void {
    const byId = this.byId;
    const centreIds = new Set(this.centres.map((c) => c.id));
    this.quickEntry.set({ id: t.id, name: t.name, rowVersion: t.rowVersion });
    this.templateProblems.push(...t.problems);
    this.branchId.set(
      t.branchId && this.branches.some((b) => b.id === t.branchId)
        ? t.branchId
        : null,
    );
    this.narrationPattern = t.narration;
    this.narration.set(fillNarration(t.narration, this.date()));
    this.setReverse(t.reverseNextMonth);
    this.lines.set(
      t.lines.map((l) => {
        const ledger = byId.get(l.glAccountId);
        const usable =
          !l.problem && !!ledger && (!ledger.automatic || this.canUseAutomatic);
        const amount = l.amount ? String(Number(l.amount)) : '';
        return {
          ...this.blank(),
          ledgerId: usable ? l.glAccountId : null,
          debit: l.entrySide === 'Dr' ? amount : '',
          credit: l.entrySide === 'Cr' ? amount : '',
          side: l.entrySide,
          partyId: l.customerId ?? l.supplierId ?? null,
          partyText: l.party ?? '',
          costCentreId:
            l.costCentreId && centreIds.has(l.costCentreId)
              ? l.costCentreId
              : null,
          narration: l.narration ?? '',
          problem: usable
            ? null
            : (l.problem ??
              `${l.accountCode} ${l.accountName} can no longer be used: pick another ledger.`),
        };
      }),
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
    const body: JournalVoucherCreate = {
      companyId: this.data.companyId,
      voucherDate: this.date(),
      branchId: this.branchId(),
      referenceNo: this.reference().trim() || null,
      narration: this.narration().trim(),
      reverseOn: this.reverse() ? this.reverseOn() : null,
      lines: this.lines().map((l) => {
        const party = this.partyOf(l);
        return {
          glAccountId: l.ledgerId as number,
          debit: l.debit || '0',
          credit: l.credit || '0',
          customerId: party === 'Customer' ? l.partyId : null,
          supplierId: party === 'Supplier' ? l.partyId : null,
          costCentreId: l.costCentreId,
          narration: l.narration.trim() || null,
        };
      }),
    };
    this.saving.set(true);
    this.api
      .call(createJournalVoucher, { body })
      .pipe(finalize(() => this.saving.set(false)))
      .subscribe((saved) => this.ref.close(saved));
  }

  private blank(): LineDraft {
    return {
      key: this.nextKey++,
      ledgerId: null,
      debit: '',
      credit: '',
      partyId: null,
      partyText: '',
      parties: [],
      costCentreId: null,
      narration: '',
      side: null,
    };
  }
}
