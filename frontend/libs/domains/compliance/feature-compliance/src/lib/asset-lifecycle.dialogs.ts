import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormControl, FormGroup, ReactiveFormsModule, Validators } from '@angular/forms';
import { MatButtonModule } from '@angular/material/button';
import { MAT_DIALOG_DATA, MatDialog, MatDialogModule, MatDialogRef } from '@angular/material/dialog';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatInputModule } from '@angular/material/input';
import { MatSelectModule } from '@angular/material/select';
import {
  AssetAmcOut,
  AssetApi,
  AssetDetail,
  AssetFormOptions,
  AssetMaintenanceOut,
  MAINTENANCE_TYPES,
  MaintenanceType,
} from '@trishul/compliance-data-access';
import { EMPTY, Observable, catchError, finalize } from 'rxjs';

const MONEY = Validators.pattern(/^\d{1,16}(\.\d{1,2})?$/);

function text(value: string | null | undefined): string | null {
  return value?.trim() || null;
}

function today(): string {
  const d = new Date();
  return new Date(d.getTime() - d.getTimezoneOffset() * 60_000).toISOString().slice(0, 10);
}

export interface AmcDialogData {
  asset: AssetDetail;
  options: AssetFormOptions;
  amc?: AssetAmcOut;
}

/** Add a maintenance contract (a renewal is a new one) or correct one. Closes with the asset. */
@Component({
  selector: 'trishul-asset-amc-dialog',
  imports: [ReactiveFormsModule, MatDialogModule, MatFormFieldModule, MatInputModule, MatSelectModule, MatButtonModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>{{ data.amc ? 'Correct maintenance contract' : 'Add maintenance contract' }}</h2>
    <mat-dialog-content>
      <p class="sub">{{ data.asset.assetTag }} · {{ data.asset.description }}</p>
      <form [formGroup]="form" class="grid" id="amc-form" (ngSubmit)="save()">
        <mat-form-field appearance="outline">
          <mat-label>Vendor (supplier)</mat-label>
          <mat-select formControlName="supplierId">
            <mat-option [value]="null">Not a supplier: type below</mat-option>
            @for (s of data.options.suppliers; track s.id) {
              <mat-option [value]="s.id">{{ s.name }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Vendor name</mat-label>
          <input matInput formControlName="vendorName" maxlength="120" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Contract number</mat-label>
          <input matInput formControlName="contractNo" maxlength="60" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Cost (₹)</mat-label>
          <input matInput inputmode="decimal" formControlName="cost" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>From</mat-label>
          <input matInput type="date" formControlName="startDate" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>To</mat-label>
          <input matInput type="date" formControlName="endDate" />
          @if (form.controls.endDate.hasError('required')) {
            <mat-error>Enter the end date.</mat-error>
          }
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Visits included</mat-label>
          <input matInput type="number" min="0" max="365" formControlName="visitsIncluded" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Covers</mat-label>
          <input matInput formControlName="coverage" maxlength="200" />
        </mat-form-field>
        <mat-form-field appearance="outline" class="wide">
          <mat-label>Remarks</mat-label>
          <input matInput formControlName="remarks" maxlength="300" />
        </mat-form-field>
      </form>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button type="button" mat-dialog-close>Cancel</button>
      <button mat-flat-button type="submit" form="amc-form" [disabled]="saving()">{{ data.amc ? 'Save' : 'Add' }}</button>
    </mat-dialog-actions>
  `,
  styles: `
    .sub {
      margin: 0 0 12px;
      color: var(--mat-sys-on-surface-variant);
    }
    .grid {
      display: grid;
      grid-template-columns: 1fr 1fr;
      column-gap: 12px;
      row-gap: 4px;
    }
    .wide {
      grid-column: 1 / -1;
    }
  `,
})
export class AssetAmcDialog {
  protected readonly data = inject<AmcDialogData>(MAT_DIALOG_DATA);
  private readonly ref = inject(MatDialogRef<AssetAmcDialog, AssetDetail>);
  private readonly api = inject(AssetApi);
  protected readonly saving = signal(false);

  protected readonly form = new FormGroup({
    supplierId: new FormControl<number | null>(null),
    vendorName: new FormControl<string | null>(null),
    contractNo: new FormControl<string | null>(null),
    cost: new FormControl<string | null>(null, MONEY),
    startDate: new FormControl<string | null>(null),
    endDate: new FormControl<string | null>(null, Validators.required),
    visitsIncluded: new FormControl<number | null>(null, [Validators.min(0), Validators.max(365)]),
    coverage: new FormControl<string | null>(null),
    remarks: new FormControl<string | null>(null),
  });

  constructor() {
    const a = this.data.amc;
    if (a) {
      this.form.setValue({
        supplierId: a.supplierId,
        vendorName: a.vendorName,
        contractNo: a.contractNo,
        cost: a.cost,
        startDate: a.startDate,
        endDate: a.endDate,
        visitsIncluded: a.visitsIncluded,
        coverage: a.coverage,
        remarks: a.remarks,
      });
    }
  }

  protected save(): void {
    this.form.markAllAsTouched();
    if (this.form.invalid || this.saving()) return;
    const v = this.form.getRawValue();
    const body = {
      supplierId: v.supplierId,
      vendorName: text(v.vendorName),
      contractNo: text(v.contractNo),
      cost: text(v.cost),
      startDate: v.startDate || null,
      endDate: v.endDate as string,
      visitsIncluded: v.visitsIncluded ?? null,
      coverage: text(v.coverage),
      remarks: text(v.remarks),
    };
    this.saving.set(true);
    (this.data.amc ? this.api.updateAmc(this.data.amc, body) : this.api.addAmc(this.data.asset.id, body))
      .pipe(
        finalize(() => this.saving.set(false)),
        catchError(() => EMPTY),
      )
      .subscribe((saved) => this.ref.close(saved));
  }
}

export interface MaintenanceDialogData {
  asset: AssetDetail;
  options: AssetFormOptions;
  record?: AssetMaintenanceOut;
}

/** Record a service or repair, or correct one. Closes with the asset. */
@Component({
  selector: 'trishul-asset-maintenance-dialog',
  imports: [ReactiveFormsModule, MatDialogModule, MatFormFieldModule, MatInputModule, MatSelectModule, MatButtonModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>{{ data.record ? 'Correct service record' : 'Record a service or repair' }}</h2>
    <mat-dialog-content>
      <p class="sub">{{ data.asset.assetTag }} · {{ data.asset.description }}</p>
      <form [formGroup]="form" class="grid" id="maintenance-form" (ngSubmit)="save()">
        <mat-form-field appearance="outline">
          <mat-label>Date</mat-label>
          <input matInput type="date" formControlName="maintenanceDate" [max]="maxDate" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Kind</mat-label>
          <mat-select formControlName="maintenanceType">
            @for (t of types; track t) {
              <mat-option [value]="t">{{ t }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline" class="wide">
          <mat-label>What was done</mat-label>
          <textarea matInput rows="2" formControlName="description" maxlength="500"></textarea>
          @if (form.controls.description.hasError('required')) {
            <mat-error>Say what was done.</mat-error>
          }
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Vendor (supplier)</mat-label>
          <mat-select formControlName="supplierId">
            <mat-option [value]="null">—</mat-option>
            @for (s of data.options.suppliers; track s.id) {
              <mat-option [value]="s.id">{{ s.name }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Or vendor name</mat-label>
          <input matInput formControlName="vendorName" maxlength="120" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Cost (₹)</mat-label>
          <input matInput inputmode="decimal" formControlName="cost" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Days out of use</mat-label>
          <input matInput type="number" min="0" formControlName="downtimeDays" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Next service due</mat-label>
          <input matInput type="date" formControlName="nextDueDate" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Under contract</mat-label>
          <mat-select formControlName="assetAmcId">
            <mat-option [value]="null">—</mat-option>
            @for (a of data.asset.amcs; track a.id) {
              <mat-option [value]="a.id">{{ a.contractNo ?? a.vendor }} (to {{ a.endDate }})</mat-option>
            }
          </mat-select>
        </mat-form-field>
      </form>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button type="button" mat-dialog-close>Cancel</button>
      <button mat-flat-button type="submit" form="maintenance-form" [disabled]="saving()">{{ data.record ? 'Save' : 'Record' }}</button>
    </mat-dialog-actions>
  `,
  styles: `
    .sub {
      margin: 0 0 12px;
      color: var(--mat-sys-on-surface-variant);
    }
    .grid {
      display: grid;
      grid-template-columns: 1fr 1fr;
      column-gap: 12px;
      row-gap: 4px;
    }
    .wide {
      grid-column: 1 / -1;
    }
  `,
})
export class AssetMaintenanceDialog {
  protected readonly data = inject<MaintenanceDialogData>(MAT_DIALOG_DATA);
  private readonly ref = inject(MatDialogRef<AssetMaintenanceDialog, AssetDetail>);
  private readonly api = inject(AssetApi);
  protected readonly saving = signal(false);
  protected readonly types = MAINTENANCE_TYPES;
  protected readonly maxDate = today();

  protected readonly form = new FormGroup({
    maintenanceDate: new FormControl(today(), { nonNullable: true, validators: [Validators.required] }),
    maintenanceType: new FormControl<MaintenanceType>('Preventive', { nonNullable: true }),
    description: new FormControl('', { nonNullable: true, validators: [Validators.required] }),
    supplierId: new FormControl<number | null>(null),
    vendorName: new FormControl<string | null>(null),
    cost: new FormControl<string | null>(null, MONEY),
    downtimeDays: new FormControl<number | null>(null, Validators.min(0)),
    nextDueDate: new FormControl<string | null>(null),
    assetAmcId: new FormControl<number | null>(null),
  });

  constructor() {
    const r = this.data.record;
    if (r) {
      this.form.setValue({
        maintenanceDate: r.maintenanceDate,
        maintenanceType: r.maintenanceType as MaintenanceType,
        description: r.description,
        supplierId: r.supplierId,
        vendorName: r.vendorName,
        cost: r.cost,
        downtimeDays: r.downtimeDays,
        nextDueDate: r.nextDueDate,
        assetAmcId: r.assetAmcId,
      });
    }
  }

  protected save(): void {
    this.form.markAllAsTouched();
    if (this.form.invalid || this.saving()) return;
    const v = this.form.getRawValue();
    const body = {
      maintenanceDate: v.maintenanceDate,
      maintenanceType: v.maintenanceType,
      description: v.description.trim(),
      supplierId: v.supplierId,
      vendorName: text(v.vendorName),
      cost: text(v.cost),
      downtimeDays: v.downtimeDays ?? null,
      nextDueDate: v.nextDueDate || null,
      assetAmcId: v.assetAmcId,
    };
    this.saving.set(true);
    (this.data.record
      ? this.api.updateMaintenance(this.data.record, body)
      : this.api.addMaintenance(this.data.asset.id, body)
    )
      .pipe(
        finalize(() => this.saving.set(false)),
        catchError(() => EMPTY),
      )
      .subscribe((saved) => this.ref.close(saved));
  }
}

export function openAmcDialog(dialog: MatDialog, data: AmcDialogData): Observable<AssetDetail | undefined> {
  return dialog
    .open<AssetAmcDialog, AmcDialogData, AssetDetail>(AssetAmcDialog, {
      data,
      width: '36rem',
      maxWidth: '95vw',
      autoFocus: 'first-tabbable',
    })
    .afterClosed();
}

export function openMaintenanceDialog(
  dialog: MatDialog,
  data: MaintenanceDialogData,
): Observable<AssetDetail | undefined> {
  return dialog
    .open<AssetMaintenanceDialog, MaintenanceDialogData, AssetDetail>(AssetMaintenanceDialog, {
      data,
      width: '36rem',
      maxWidth: '95vw',
      autoFocus: 'first-tabbable',
    })
    .afterClosed();
}
