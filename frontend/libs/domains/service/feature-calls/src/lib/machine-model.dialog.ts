import {
  ChangeDetectionStrategy,
  Component,
  inject,
  signal,
} from '@angular/core';
import {
  FormControl,
  FormGroup,
  ReactiveFormsModule,
  Validators,
} from '@angular/forms';
import { MatButtonModule } from '@angular/material/button';
import {
  MAT_DIALOG_DATA,
  MatDialog,
  MatDialogModule,
  MatDialogRef,
} from '@angular/material/dialog';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatInputModule } from '@angular/material/input';
import { MatSelectModule } from '@angular/material/select';
import {
  ApiClient,
  MachineModelFormOptions,
  MachineModelIn,
  MachineModelItem,
  createMachineModel,
  updateMachineModel,
  withRowVersion,
} from '@trishul/core-api';
import { EMPTY, Observable, catchError, finalize } from 'rxjs';

export interface MachineModelDialogData {
  model: MachineModelItem | null;
  options: MachineModelFormOptions;
  /** Brand picked at the top of the screen: the default for a new model. */
  brandId: number | null;
}

const UNMAPPED = 'UNMAPPED';

function numberOrNull(value: number | string | null): number | null {
  return value === null || value === '' ? null : Number(value);
}

/** Add or change a machine model. Closes with the saved model. */
@Component({
  selector: 'trishul-machine-model-dialog',
  imports: [
    ReactiveFormsModule,
    MatDialogModule,
    MatFormFieldModule,
    MatInputModule,
    MatSelectModule,
    MatButtonModule,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>{{ model ? 'Change model' : 'Add model' }}</h2>
    <mat-dialog-content>
      <form [formGroup]="form" class="grid" id="model-form" (ngSubmit)="save()">
        <mat-form-field appearance="outline">
          <mat-label>Model code</mat-label>
          <input
            matInput
            formControlName="modelCode"
            maxlength="20"
            placeholder="e.g. EX-200 INFRA"
          />
          <mat-hint>Unique across brands; saved in capitals</mat-hint>
          @if (form.controls.modelCode.hasError('required')) {
            <mat-error>Give the model code.</mat-error>
          }
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Brand</mat-label>
          <mat-select formControlName="principalId">
            @for (b of data.options.brands; track b.id) {
              <mat-option [value]="b.id">{{ b.name }}</mat-option>
            }
          </mat-select>
          @if (brandLocked) {
            <mat-hint
              >{{ model?.machineCount }} machine(s) use it: brand
              fixed</mat-hint
            >
          }
          @if (form.controls.principalId.hasError('required')) {
            <mat-error>Choose the brand.</mat-error>
          }
        </mat-form-field>
        <mat-form-field appearance="outline" class="wide">
          <mat-label>Model name</mat-label>
          <input
            matInput
            formControlName="modelName"
            maxlength="100"
            placeholder="As shown in dropdowns"
          />
          @if (form.controls.modelName.hasError('required')) {
            <mat-error>Give the model name.</mat-error>
          }
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Product line</mat-label>
          <mat-select formControlName="productLine">
            @for (line of data.options.productLines; track line) {
              <mat-option [value]="line">{{ line }}</mat-option>
            }
          </mat-select>
          @if (form.controls.productLine.hasError('required')) {
            <mat-error>Choose the product line.</mat-error>
          }
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Engine model</mat-label>
          <input matInput formControlName="engineModel" maxlength="40" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Standard warranty (months)</mat-label>
          <input
            matInput
            type="number"
            min="0"
            max="600"
            step="1"
            formControlName="defaultWarrantyMonths"
          />
          @if (form.controls.defaultWarrantyMonths.invalid) {
            <mat-error>0 to 600 months.</mat-error>
          }
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Standard warranty (hours)</mat-label>
          <input
            matInput
            type="number"
            min="0"
            step="1"
            formControlName="defaultWarrantyHours"
          />
          @if (form.controls.defaultWarrantyHours.invalid) {
            <mat-error>Whole hours, 0 or more.</mat-error>
          }
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Operating weight (kg)</mat-label>
          <input
            matInput
            type="number"
            min="0"
            step="0.01"
            formControlName="operatingWeightKg"
          />
          @if (form.controls.operatingWeightKg.invalid) {
            <mat-error>More than 0.</mat-error>
          }
        </mat-form-field>
      </form>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button type="button" mat-dialog-close>Cancel</button>
      <button
        mat-flat-button
        type="submit"
        form="model-form"
        [disabled]="saving()"
      >
        {{ model ? 'Save' : 'Add' }}
      </button>
    </mat-dialog-actions>
  `,
  styles: `
    .grid {
      display: grid;
      grid-template-columns: 1fr 1fr;
      column-gap: 12px;
      row-gap: 4px;
      padding-top: 4px;
    }
    .wide {
      grid-column: 1 / -1;
    }
  `,
})
export class MachineModelDialog {
  protected readonly data = inject<MachineModelDialogData>(MAT_DIALOG_DATA);
  private readonly ref = inject(
    MatDialogRef<MachineModelDialog, MachineModelItem>,
  );
  private readonly api = inject(ApiClient);
  protected readonly model = this.data.model;
  protected readonly brandLocked = (this.model?.machineCount ?? 0) > 0;
  protected readonly saving = signal(false);

  protected readonly form = new FormGroup({
    modelCode: new FormControl(this.model?.modelCode ?? '', {
      nonNullable: true,
      validators: [Validators.required, Validators.maxLength(20)],
    }),
    modelName: new FormControl(this.model?.modelName ?? '', {
      nonNullable: true,
      validators: [Validators.required, Validators.maxLength(100)],
    }),
    principalId: new FormControl<number | null>(
      this.model?.principalId ?? this.defaultBrand(),
      Validators.required,
    ),
    productLine: new FormControl<string | null>(
      this.model?.productLine ?? null,
      Validators.required,
    ),
    engineModel: new FormControl(this.model?.engineModel ?? '', {
      nonNullable: true,
      validators: [Validators.maxLength(40)],
    }),
    defaultWarrantyMonths: new FormControl<number | null>(
      this.model?.defaultWarrantyMonths ?? null,
      [Validators.min(0), Validators.max(600), Validators.pattern(/^\d+$/)],
    ),
    defaultWarrantyHours: new FormControl<number | null>(
      this.model?.defaultWarrantyHours ?? null,
      [
        Validators.min(0),
        Validators.max(1_000_000),
        Validators.pattern(/^\d+$/),
      ],
    ),
    operatingWeightKg: new FormControl<number | null>(
      this.model?.operatingWeightKg === null ||
        this.model?.operatingWeightKg === undefined
        ? null
        : Number(this.model.operatingWeightKg),
      [Validators.min(0.01)],
    ),
  });

  constructor() {
    if (this.brandLocked) this.form.controls.principalId.disable();
    // The ASC import finds "Model not yet identified" by this code.
    if (this.model?.modelCode === UNMAPPED)
      this.form.controls.modelCode.disable();
  }

  protected save(): void {
    this.form.markAllAsTouched();
    if (this.form.invalid || this.saving()) return;
    const v = this.form.getRawValue();
    const body: MachineModelIn = {
      modelCode: v.modelCode.trim().toUpperCase(),
      modelName: v.modelName.trim(),
      principalId: v.principalId as number,
      productLine: v.productLine as MachineModelIn['productLine'],
      engineModel: v.engineModel.trim() || null,
      defaultWarrantyMonths: numberOrNull(v.defaultWarrantyMonths),
      defaultWarrantyHours: numberOrNull(v.defaultWarrantyHours),
      operatingWeightKg:
        numberOrNull(v.operatingWeightKg) === null
          ? null
          : String(v.operatingWeightKg),
    };
    const model = this.model;
    const request: Observable<MachineModelItem> = model
      ? this.api.call(
          updateMachineModel,
          { modelId: model.id, body },
          withRowVersion(model.rowVersion),
        )
      : this.api.call(createMachineModel, { body });
    this.saving.set(true);
    request
      .pipe(
        finalize(() => this.saving.set(false)),
        catchError(() => EMPTY), // the error toast has been shown
      )
      .subscribe((saved) => this.ref.close(saved));
  }

  private defaultBrand(): number | null {
    const brands = this.data.options.brands;
    if (brands.some((b) => b.id === this.data.brandId))
      return this.data.brandId;
    return brands.length === 1 ? brands[0].id : null;
  }
}

export function openMachineModelDialog(
  dialog: MatDialog,
  data: MachineModelDialogData,
): Observable<MachineModelItem | undefined> {
  return dialog
    .open<MachineModelDialog, MachineModelDialogData, MachineModelItem>(
      MachineModelDialog,
      { data, width: '38rem', autoFocus: 'first-tabbable' },
    )
    .afterClosed();
}
