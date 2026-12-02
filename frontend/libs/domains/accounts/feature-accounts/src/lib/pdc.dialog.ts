import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  signal,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import {
  MatAutocomplete,
  MatAutocompleteTrigger,
} from '@angular/material/autocomplete';
import { MatButton } from '@angular/material/button';
import {
  MatButtonToggle,
  MatButtonToggleGroup,
} from '@angular/material/button-toggle';
import {
  MAT_DIALOG_DATA,
  MatDialogActions,
  MatDialogClose,
  MatDialogContent,
  MatDialogRef,
  MatDialogTitle,
} from '@angular/material/dialog';
import { MatFormField, MatHint, MatLabel } from '@angular/material/form-field';
import { MatInput } from '@angular/material/input';
import { MatOption, MatSelect } from '@angular/material/select';
import {
  ApiClient,
  BankAccountItem,
  ChequeDetail,
  ChequeParty,
  OptionItem,
  PdcCreate,
  createCheque,
  listChequeParties,
} from '@trishul/core-api';
import { Subject, debounceTime, finalize, switchMap } from 'rxjs';

export interface PdcDialogData {
  companyId: number;
  branches: OptionItem[];
  banks: BankAccountItem[];
}

type Direction = PdcCreate['direction'];

function tomorrow(): string {
  const d = new Date();
  d.setDate(d.getDate() + 1);
  return d.toLocaleDateString('en-CA');
}

/** Enter a post-dated cheque taken from a customer or given to a supplier. Nothing posts until it is banked. */
@Component({
  selector: 'trishul-pdc-dialog',
  imports: [
    MatDialogTitle,
    MatDialogContent,
    MatDialogActions,
    MatDialogClose,
    MatButton,
    MatButtonToggleGroup,
    MatButtonToggle,
    MatAutocomplete,
    MatAutocompleteTrigger,
    MatFormField,
    MatHint,
    MatLabel,
    MatInput,
    MatSelect,
    MatOption,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styles: `
    mat-dialog-content {
      min-width: min(36rem, 85vw);
    }
    .grid {
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(13rem, 1fr));
      gap: 0 12px;
    }
    .wide {
      grid-column: 1 / -1;
    }
    mat-button-toggle-group {
      margin-bottom: 16px;
    }
  `,
  template: `
    <h2 mat-dialog-title>Post-dated cheque</h2>
    <mat-dialog-content>
      <mat-button-toggle-group
        hideSingleSelectionIndicator
        [value]="direction()"
        (change)="pickDirection($event.value)"
        aria-label="Direction"
      >
        <mat-button-toggle value="Received">From a customer</mat-button-toggle>
        <mat-button-toggle value="Issued">To a supplier</mat-button-toggle>
      </mat-button-toggle-group>
      <div class="grid">
        <mat-form-field appearance="outline" class="wide">
          <mat-label>{{
            direction() === 'Received' ? 'Customer' : 'Supplier'
          }}</mat-label>
          <input
            matInput
            [matAutocomplete]="auto"
            [value]="partyText()"
            (input)="typed($any($event.target).value)"
          />
          <mat-autocomplete
            #auto="matAutocomplete"
            (optionSelected)="pickParty($event.option.value)"
          >
            @for (p of parties(); track p.id) {
              <mat-option [value]="p"
                >{{ p.name }}{{ p.code ? ' · ' + p.code : '' }}</mat-option
              >
            }
          </mat-autocomplete>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Branch</mat-label>
          <mat-select [value]="branchId()" (valueChange)="branchId.set($event)">
            @for (b of data.branches; track b.id) {
              <mat-option [value]="b.id">{{ b.name }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Cheque no</mat-label>
          <input
            matInput
            maxlength="40"
            [value]="chequeNo()"
            (input)="chequeNo.set($any($event.target).value)"
          />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Cheque date</mat-label>
          <input
            matInput
            type="date"
            [min]="minDate"
            [value]="chequeDate()"
            (change)="chequeDate.set($any($event.target).value)"
          />
          <mat-hint>After today</mat-hint>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Amount</mat-label>
          <input
            matInput
            type="number"
            min="0"
            step="0.01"
            [value]="amount()"
            (input)="amount.set($any($event.target).value)"
          />
        </mat-form-field>
        @if (direction() === 'Received') {
          <mat-form-field appearance="outline">
            <mat-label>Drawn on (their bank)</mat-label>
            <input
              matInput
              maxlength="100"
              [value]="bankName()"
              (input)="bankName.set($any($event.target).value)"
            />
          </mat-form-field>
        }
        <mat-form-field appearance="outline">
          <mat-label>{{
            direction() === 'Received'
              ? 'To deposit in'
              : 'Drawn on (our account)'
          }}</mat-label>
          <mat-select
            [value]="accountId()"
            (valueChange)="accountId.set($event)"
          >
            @if (direction() === 'Received') {
              <mat-option [value]="null">Decide when banking</mat-option>
            }
            @for (b of data.banks; track b.id) {
              <mat-option [value]="b.id"
                >{{ b.bankName }} {{ b.accountNumberMasked ?? '' }}</mat-option
              >
            }
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline" class="wide">
          <mat-label>Remarks</mat-label>
          <input
            matInput
            maxlength="300"
            [value]="remarks()"
            (input)="remarks.set($any($event.target).value)"
          />
        </mat-form-field>
      </div>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button mat-dialog-close>Cancel</button>
      <button
        mat-flat-button
        [disabled]="!valid() || saving()"
        (click)="save()"
      >
        Save
      </button>
    </mat-dialog-actions>
  `,
})
export class PdcDialog {
  protected readonly data = inject<PdcDialogData>(MAT_DIALOG_DATA);
  private readonly ref = inject(MatDialogRef<PdcDialog, ChequeDetail>);
  private readonly api = inject(ApiClient);
  protected readonly minDate = tomorrow();

  protected readonly direction = signal<Direction>('Received');
  protected readonly party = signal<ChequeParty | null>(null);
  protected readonly partyText = signal('');
  protected readonly parties = signal<ChequeParty[]>([]);
  protected readonly branchId = signal<number | null>(
    this.data.branches.length === 1 ? this.data.branches[0].id : null,
  );
  protected readonly chequeNo = signal('');
  protected readonly chequeDate = signal(tomorrow());
  protected readonly amount = signal('');
  protected readonly bankName = signal('');
  protected readonly accountId = signal<number | null>(null);
  protected readonly remarks = signal('');
  protected readonly saving = signal(false);
  private readonly search$ = new Subject<string>();

  protected readonly valid = computed(
    () =>
      !!this.party() &&
      !!this.branchId() &&
      !!this.chequeNo().trim() &&
      this.chequeDate() >= this.minDate &&
      Number(this.amount()) > 0 &&
      (this.direction() === 'Received' || !!this.accountId()),
  );

  constructor() {
    this.search$
      .pipe(
        debounceTime(250),
        switchMap((search) =>
          this.api.call(listChequeParties, {
            companyId: this.data.companyId,
            direction: this.direction(),
            search: search.trim() || null,
          }),
        ),
        takeUntilDestroyed(),
      )
      .subscribe((rows) => this.parties.set(rows));
    this.search$.next('');
  }

  protected pickDirection(direction: Direction): void {
    this.direction.set(direction);
    this.party.set(null);
    this.partyText.set('');
    this.search$.next('');
  }

  protected typed(text: string): void {
    this.partyText.set(text);
    this.party.set(null);
    this.search$.next(text);
  }

  protected pickParty(p: ChequeParty): void {
    this.party.set(p);
    this.partyText.set(p.name);
  }

  protected save(): void {
    const party = this.party();
    if (!this.valid() || !party) {
      return;
    }
    const received = this.direction() === 'Received';
    const body: PdcCreate = {
      companyId: this.data.companyId,
      branchId: this.branchId() as number,
      direction: this.direction(),
      customerId: received ? party.id : null,
      supplierId: received ? null : party.id,
      chequeNo: this.chequeNo().trim(),
      chequeDate: this.chequeDate(),
      amount: this.amount(),
      bankName: received ? this.bankName().trim() || null : null,
      bankAccountId: this.accountId(),
      remarks: this.remarks().trim() || null,
    };
    this.saving.set(true);
    this.api
      .call(createCheque, { body })
      .pipe(finalize(() => this.saving.set(false)))
      .subscribe((saved) => this.ref.close(saved));
  }
}
