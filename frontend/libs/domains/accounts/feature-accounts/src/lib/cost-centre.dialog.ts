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
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatInput } from '@angular/material/input';
import { MatOption, MatSelect } from '@angular/material/select';
import {
  ApiClient,
  CostCentreItem,
  CostCentreOptions,
  createCostCentre,
  updateCostCentre,
  withRowVersion,
} from '@trishul/core-api';
import { finalize } from 'rxjs';

export interface CostCentreDialogData {
  companyId: number;
  options: CostCentreOptions;
  /** Editing this cost centre; empty = a new one. */
  centre?: CostCentreItem;
}

export const COST_CENTRE_TYPES: CostCentreItem['costCentreType'][] = [
  'Branch',
  'Warehouse',
  'Machines',
  'Parts',
  'Service',
  'Admin',
];

/** Add or change a cost centre: a branch and / or a line of business (and optionally a brand). */
@Component({
  selector: 'trishul-cost-centre-dialog',
  imports: [
    MatDialogTitle,
    MatDialogContent,
    MatDialogActions,
    MatDialogClose,
    MatButton,
    MatFormField,
    MatLabel,
    MatInput,
    MatSelect,
    MatOption,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styles: `
    mat-dialog-content {
      display: flex;
      flex-direction: column;
      gap: 4px;
      min-width: min(28rem, 80vw);
    }
  `,
  template: `
    <h2 mat-dialog-title>
      {{ data.centre ? 'Edit ' + data.centre.code : 'Add cost centre' }}
    </h2>
    <mat-dialog-content>
      @if (!data.centre) {
        <mat-form-field appearance="outline">
          <mat-label>Code</mat-label>
          <input
            matInput
            maxlength="20"
            [value]="code()"
            (input)="code.set($any($event.target).value)"
          />
        </mat-form-field>
      }
      <mat-form-field appearance="outline">
        <mat-label>Name</mat-label>
        <input
          matInput
          maxlength="100"
          [value]="name()"
          (input)="name.set($any($event.target).value)"
        />
      </mat-form-field>
      <mat-form-field appearance="outline">
        <mat-label>Type</mat-label>
        <mat-select [value]="type()" (valueChange)="type.set($event)">
          @for (t of types; track t) {
            <mat-option [value]="t">{{ t }}</mat-option>
          }
        </mat-select>
      </mat-form-field>
      <mat-form-field appearance="outline">
        <mat-label>Branch</mat-label>
        <mat-select [value]="branchId()" (valueChange)="branchId.set($event)">
          <mat-option [value]="null">None</mat-option>
          @for (b of data.options.branches; track b.id) {
            <mat-option [value]="b.id">{{ b.name }}</mat-option>
          }
        </mat-select>
      </mat-form-field>
      <mat-form-field appearance="outline">
        <mat-label>Brand</mat-label>
        <mat-select
          [value]="principalId()"
          (valueChange)="principalId.set($event)"
        >
          <mat-option [value]="null">None</mat-option>
          @for (p of data.options.brands; track p.id) {
            <mat-option [value]="p.id">{{ p.name }}</mat-option>
          }
        </mat-select>
      </mat-form-field>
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
export class CostCentreDialog {
  protected readonly data = inject<CostCentreDialogData>(MAT_DIALOG_DATA);
  private readonly ref = inject(MatDialogRef<CostCentreDialog, CostCentreItem>);
  private readonly api = inject(ApiClient);
  protected readonly types = COST_CENTRE_TYPES;

  private readonly c = this.data.centre;
  protected readonly code = signal('');
  protected readonly name = signal(this.c?.name ?? '');
  protected readonly type = signal<CostCentreItem['costCentreType']>(
    this.c?.costCentreType ?? 'Branch',
  );
  protected readonly branchId = signal<number | null>(this.c?.branchId ?? null);
  protected readonly principalId = signal<number | null>(
    this.c?.principalId ?? null,
  );
  protected readonly saving = signal(false);
  protected readonly valid = computed(
    () => !!this.name().trim() && (!!this.c || !!this.code().trim()),
  );

  protected save(): void {
    if (!this.valid()) {
      return;
    }
    const common = {
      name: this.name().trim(),
      costCentreType: this.type(),
      branchId: this.branchId(),
      principalId: this.principalId(),
    };
    this.saving.set(true);
    const request = this.c
      ? this.api.call(
          updateCostCentre,
          { costCentreId: this.c.id, body: common },
          withRowVersion(this.c.rowVersion),
        )
      : this.api.call(createCostCentre, {
          body: {
            ...common,
            companyId: this.data.companyId,
            code: this.code().trim(),
          },
        });
    request
      .pipe(finalize(() => this.saving.set(false)))
      .subscribe((saved) => this.ref.close(saved));
  }
}
