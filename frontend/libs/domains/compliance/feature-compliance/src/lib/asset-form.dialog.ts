import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import {
  AbstractControl,
  FormControl,
  FormGroup,
  ReactiveFormsModule,
  ValidationErrors,
  Validators,
} from '@angular/forms';
import { MatButtonModule } from '@angular/material/button';
import { MAT_DIALOG_DATA, MatDialog, MatDialogModule, MatDialogRef } from '@angular/material/dialog';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatInputModule } from '@angular/material/input';
import { MatSelectModule } from '@angular/material/select';
import {
  ASSET_CONDITIONS,
  AssetApi,
  AssetCondition,
  AssetDetail,
  AssetFormOptions,
} from '@trishul/compliance-data-access';
import { EMPTY, Observable, catchError, finalize } from 'rxjs';

export interface AssetFormData {
  options: AssetFormOptions;
  /** The asset to correct; absent to add one. */
  asset?: AssetDetail;
}

const MONEY = Validators.pattern(/^\d{1,16}(\.\d{1,2})?$/);

function datesInOrder(group: AbstractControl): ValidationErrors | null {
  const bought = group.get('purchaseDate')?.value as string | null;
  if (!bought) return null;
  for (const name of ['warrantyEndDate', 'replacementDueDate']) {
    const value = group.get(name)?.value as string | null;
    if (value && value < bought) return { datesOutOfOrder: true };
  }
  return null;
}

function text(value: string | null | undefined): string | null {
  return value?.trim() || null;
}

/** Add an asset (in the store at its branch) or correct one. Closes with the saved asset. */
@Component({
  selector: 'trishul-asset-form-dialog',
  imports: [ReactiveFormsModule, MatDialogModule, MatFormFieldModule, MatInputModule, MatSelectModule, MatButtonModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>{{ data.asset ? 'Correct asset ' + data.asset.assetTag : 'Add asset' }}</h2>
    <mat-dialog-content>
      <form [formGroup]="form" class="grid" id="asset-form" (ngSubmit)="save()">
        <mat-form-field appearance="outline">
          <mat-label>Category</mat-label>
          <mat-select formControlName="assetCategoryId">
            @for (c of categories; track c.id) {
              <mat-option [value]="c.id">{{ c.name }}</mat-option>
            }
          </mat-select>
          @if (form.controls.assetCategoryId.hasError('required')) {
            <mat-error>Choose the kind of asset.</mat-error>
          }
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Asset tag</mat-label>
          <input matInput formControlName="assetTag" maxlength="30" />
          @if (!data.asset) {
            <mat-hint>Blank: the next tag of the category</mat-hint>
          }
        </mat-form-field>
        <mat-form-field appearance="outline" class="wide">
          <mat-label>Description</mat-label>
          <input matInput formControlName="description" maxlength="200" />
          @if (form.controls.description.hasError('required')) {
            <mat-error>Say what it is.</mat-error>
          }
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Make</mat-label>
          <input matInput formControlName="make" maxlength="60" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Model</mat-label>
          <input matInput formControlName="model" maxlength="80" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Serial number</mat-label>
          <input matInput formControlName="serialNo" maxlength="60" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Condition</mat-label>
          <mat-select formControlName="condition">
            @for (c of conditions; track c) {
              <mat-option [value]="c">{{ c }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        @if (!data.asset) {
          <mat-form-field appearance="outline">
            <mat-label>Branch</mat-label>
            <mat-select formControlName="branchId">
              @for (b of data.options.branches; track b.id) {
                <mat-option [value]="b.id">{{ b.name }}</mat-option>
              }
            </mat-select>
            @if (form.controls.branchId.hasError('required')) {
              <mat-error>Choose where it is.</mat-error>
            }
          </mat-form-field>
          <mat-form-field appearance="outline">
            <mat-label>Place in the branch</mat-label>
            <input matInput formControlName="locationText" maxlength="120" />
          </mat-form-field>
          <mat-form-field appearance="outline" class="wide">
            <mat-label>Department</mat-label>
            <mat-select formControlName="departmentId">
              <mat-option [value]="null">—</mat-option>
              @for (d of data.options.departments; track d.id) {
                <mat-option [value]="d.id">{{ d.name }}</mat-option>
              }
            </mat-select>
          </mat-form-field>
        }
        <mat-form-field appearance="outline">
          <mat-label>Supplier</mat-label>
          <mat-select formControlName="supplierId">
            <mat-option [value]="null">—</mat-option>
            @for (s of data.options.suppliers; track s.id) {
              <mat-option [value]="s.id">{{ s.name }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Invoice number</mat-label>
          <input matInput formControlName="invoiceNo" maxlength="40" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Purchase date</mat-label>
          <input matInput type="date" formControlName="purchaseDate" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Purchase cost (₹)</mat-label>
          <input matInput inputmode="decimal" formControlName="purchaseValue" />
          @if (form.controls.purchaseValue.invalid) {
            <mat-error>Amount, up to 2 decimals.</mat-error>
          }
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Warranty ends</mat-label>
          <input matInput type="date" formControlName="warrantyEndDate" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Expected life (months)</mat-label>
          <input matInput type="number" min="1" max="600" formControlName="expectedLifeMonths" />
          <mat-hint>Blank: the category's usual life</mat-hint>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Replace by</mat-label>
          <input matInput type="date" formControlName="replacementDueDate" />
          <mat-hint>Blank: purchase date plus the life</mat-hint>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Responsible person</mat-label>
          <mat-select formControlName="responsibleEmployeeId">
            <mat-option [value]="null">—</mat-option>
            @for (e of data.options.employees; track e.id) {
              <mat-option [value]="e.id">{{ e.name }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline" class="wide">
          <mat-label>Notes</mat-label>
          <textarea matInput rows="2" formControlName="notes" maxlength="500"></textarea>
        </mat-form-field>
        @if (form.hasError('datesOutOfOrder')) {
          <p class="error wide">The warranty or replacement date is before the purchase.</p>
        }
      </form>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button type="button" mat-dialog-close>Cancel</button>
      <button mat-flat-button type="submit" form="asset-form" [disabled]="saving()">
        {{ data.asset ? 'Save' : 'Add' }}
      </button>
    </mat-dialog-actions>
  `,
  styles: `
    .grid {
      display: grid;
      grid-template-columns: 1fr 1fr;
      column-gap: 12px;
      row-gap: 4px;
    }
    .wide {
      grid-column: 1 / -1;
    }
    .error {
      margin: 0 0 8px;
      color: var(--mat-sys-error);
    }
  `,
})
export class AssetFormDialog {
  protected readonly data = inject<AssetFormData>(MAT_DIALOG_DATA);
  private readonly ref = inject(MatDialogRef<AssetFormDialog, AssetDetail>);
  private readonly api = inject(AssetApi);

  protected readonly saving = signal(false);
  protected readonly conditions = ASSET_CONDITIONS;
  protected readonly categories = this.data.options.categories.filter(
    (c) => c.isActive || c.id === this.data.asset?.assetCategoryId,
  );

  protected readonly form = new FormGroup(
    {
      assetCategoryId: new FormControl<number | null>(null, Validators.required),
      assetTag: new FormControl<string | null>(null),
      description: new FormControl('', { nonNullable: true, validators: [Validators.required] }),
      make: new FormControl<string | null>(null),
      model: new FormControl<string | null>(null),
      serialNo: new FormControl<string | null>(null),
      condition: new FormControl<AssetCondition | null>('Good'),
      branchId: new FormControl<number | null>(null),
      locationText: new FormControl<string | null>(null),
      departmentId: new FormControl<number | null>(null),
      supplierId: new FormControl<number | null>(null),
      invoiceNo: new FormControl<string | null>(null),
      purchaseDate: new FormControl<string | null>(null),
      purchaseValue: new FormControl<string | null>(null, MONEY),
      warrantyEndDate: new FormControl<string | null>(null),
      expectedLifeMonths: new FormControl<number | null>(null, [Validators.min(1), Validators.max(600)]),
      replacementDueDate: new FormControl<string | null>(null),
      responsibleEmployeeId: new FormControl<number | null>(null),
      notes: new FormControl<string | null>(null),
    },
    { validators: datesInOrder },
  );

  constructor() {
    const a = this.data.asset;
    if (a) {
      this.form.patchValue({
        assetCategoryId: a.assetCategoryId,
        assetTag: a.assetTag,
        description: a.description ?? '',
        make: a.make,
        model: a.model,
        serialNo: a.serialNo,
        condition: a.condition as AssetCondition | null,
        supplierId: a.supplierId,
        invoiceNo: a.invoiceNo,
        purchaseDate: a.purchaseDate,
        purchaseValue: a.purchaseValue,
        warrantyEndDate: a.warrantyEndDate,
        expectedLifeMonths: a.expectedLifeMonths,
        replacementDueDate: a.enteredReplacementDueDate,
        responsibleEmployeeId: a.responsibleEmployeeId,
        notes: a.notes,
      });
      this.form.controls.assetTag.setValidators(Validators.required);
    } else {
      this.form.controls.branchId.setValidators(Validators.required);
      if (this.data.options.branches.length === 1) {
        this.form.controls.branchId.setValue(this.data.options.branches[0].id);
      }
    }
  }

  protected save(): void {
    this.form.markAllAsTouched();
    if (this.form.invalid || this.saving()) return;
    const v = this.form.getRawValue();
    const details = {
      assetCategoryId: v.assetCategoryId as number,
      description: v.description.trim(),
      make: text(v.make),
      model: text(v.model),
      serialNo: text(v.serialNo),
      supplierId: v.supplierId,
      invoiceNo: text(v.invoiceNo),
      purchaseDate: v.purchaseDate || null,
      purchaseValue: text(v.purchaseValue),
      warrantyEndDate: v.warrantyEndDate || null,
      expectedLifeMonths: v.expectedLifeMonths || null,
      replacementDueDate: v.replacementDueDate || null,
      condition: v.condition,
      responsibleEmployeeId: v.responsibleEmployeeId,
      notes: text(v.notes),
    };
    const a = this.data.asset;
    const request = a
      ? this.api.update(a, { ...details, assetTag: (v.assetTag ?? '').trim() })
      : this.api.create({
          ...details,
          assetTag: text(v.assetTag),
          branchId: v.branchId as number,
          locationText: text(v.locationText),
          departmentId: v.departmentId,
        });
    this.saving.set(true);
    request
      .pipe(
        finalize(() => this.saving.set(false)),
        catchError(() => EMPTY),
      )
      .subscribe((saved) => this.ref.close(saved));
  }
}

export function openAssetForm(dialog: MatDialog, data: AssetFormData): Observable<AssetDetail | undefined> {
  return dialog
    .open<AssetFormDialog, AssetFormData, AssetDetail>(AssetFormDialog, {
      data,
      width: '42rem',
      maxWidth: '95vw',
      autoFocus: 'first-tabbable',
      disableClose: true,
    })
    .afterClosed();
}
