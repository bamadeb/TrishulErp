import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  signal,
} from '@angular/core';
import { MatButton } from '@angular/material/button';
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
import { MatInput } from '@angular/material/input';
import { MatOption, MatSelect } from '@angular/material/select';
import {
  AccountGroupItem,
  ApiClient,
  LedgerItem,
  createLedger,
  updateLedger,
  withRowVersion,
} from '@trishul/core-api';
import { finalize } from 'rxjs';
import { GroupOption, LEDGER_TYPES, TYPE_CLASSES } from './chart.shared';

export interface LedgerDialogData {
  companyId: number;
  groups: GroupOption[];
  /** Editing this ledger; empty = a new one. */
  ledger?: LedgerItem;
  /** Pre-picked group for a new ledger. */
  groupId?: number;
}

/** Add or change a ledger: code, name, group and type (the type must suit the group's class). */
@Component({
  selector: 'trishul-ledger-dialog',
  imports: [
    MatDialogTitle,
    MatDialogContent,
    MatDialogActions,
    MatDialogClose,
    MatButton,
    MatFormField,
    MatLabel,
    MatHint,
    MatInput,
    MatSelect,
    MatOption,
    MatCheckbox,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styles: `
    mat-dialog-content {
      display: flex;
      flex-direction: column;
      gap: 4px;
      min-width: min(30rem, 80vw);
    }
  `,
  template: `
    <h2 mat-dialog-title>{{ data.ledger ? 'Edit ledger' : 'Add ledger' }}</h2>
    <mat-dialog-content>
      <mat-form-field appearance="outline">
        <mat-label>Code</mat-label>
        <input
          matInput
          maxlength="20"
          [value]="code()"
          (input)="code.set($any($event.target).value)"
        />
        <mat-hint>Unique in this company, e.g. 6310</mat-hint>
      </mat-form-field>
      <mat-form-field appearance="outline">
        <mat-label>Name</mat-label>
        <input
          matInput
          maxlength="150"
          [value]="name()"
          (input)="name.set($any($event.target).value)"
        />
      </mat-form-field>
      <mat-form-field appearance="outline">
        <mat-label>Group</mat-label>
        <mat-select [value]="groupId()" (valueChange)="pickGroup($event)">
          @for (g of data.groups; track g.id) {
            <mat-option [value]="g.id">{{ g.label }}</mat-option>
          }
        </mat-select>
      </mat-form-field>
      <mat-form-field appearance="outline">
        <mat-label>Type</mat-label>
        <mat-select [value]="type()" (valueChange)="type.set($event)">
          @for (t of types(); track t) {
            <mat-option [value]="t">{{ t }}</mat-option>
          }
        </mat-select>
        <mat-hint>{{ typeHint() }}</mat-hint>
      </mat-form-field>
      <mat-checkbox
        [checked]="manual()"
        [disabled]="isControl()"
        (change)="manual.set($event.checked)"
      >
        Manual journal entries allowed
      </mat-checkbox>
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
export class LedgerDialog {
  protected readonly data = inject<LedgerDialogData>(MAT_DIALOG_DATA);
  private readonly ref = inject(MatDialogRef<LedgerDialog, LedgerItem>);
  private readonly api = inject(ApiClient);

  protected readonly code = signal(this.data.ledger?.accountCode ?? '');
  protected readonly name = signal(this.data.ledger?.accountName ?? '');
  protected readonly groupId = signal<number | null>(
    this.data.ledger?.accountGroupId ?? this.data.groupId ?? null,
  );
  protected readonly type = signal<LedgerItem['accountType']>(
    this.data.ledger?.accountType ?? 'General',
  );
  protected readonly manual = signal(
    this.data.ledger?.allowManualEntry ?? true,
  );
  protected readonly saving = signal(false);

  private readonly group = computed<AccountGroupItem | undefined>(
    () => this.data.groups.find((g) => g.id === this.groupId())?.group,
  );
  /** Types that suit the picked group's class. */
  protected readonly types = computed(() => {
    const cls = this.group()?.classType;
    return LEDGER_TYPES.filter((t) => !cls || TYPE_CLASSES[t].includes(cls));
  });
  protected readonly isControl = computed(
    () => this.type() === 'Receivable' || this.type() === 'Payable',
  );
  protected readonly typeHint = computed(() =>
    this.isControl()
      ? 'Kept per customer / supplier; no manual journals.'
      : this.type() === 'Bank' || this.type() === 'Cash'
        ? 'Usually added with a bank account (Setup › Bank accounts).'
        : '',
  );
  protected readonly valid = computed(
    () =>
      !!this.code().trim() &&
      !!this.name().trim() &&
      !!this.groupId() &&
      this.types().includes(this.type()),
  );

  protected pickGroup(id: number): void {
    this.groupId.set(id);
    if (!this.types().includes(this.type())) {
      this.type.set(this.types()[0] ?? 'General');
    }
  }

  protected save(): void {
    const groupId = this.groupId();
    if (!this.valid() || !groupId) {
      return;
    }
    const body = {
      accountCode: this.code().trim(),
      accountName: this.name().trim(),
      accountGroupId: groupId,
      accountType: this.type(),
      allowManualEntry: this.manual() && !this.isControl(),
    };
    this.saving.set(true);
    const ledger = this.data.ledger;
    const request = ledger
      ? this.api.call(
          updateLedger,
          { ledgerId: ledger.id, body },
          withRowVersion(ledger.rowVersion),
        )
      : this.api.call(createLedger, {
          body: { companyId: this.data.companyId, ...body },
        });
    request
      .pipe(finalize(() => this.saving.set(false)))
      .subscribe((saved) => this.ref.close(saved));
  }
}
