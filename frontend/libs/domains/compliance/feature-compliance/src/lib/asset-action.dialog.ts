import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormControl, FormGroup, ReactiveFormsModule, Validators } from '@angular/forms';
import { MatButtonModule } from '@angular/material/button';
import { MatCheckboxModule } from '@angular/material/checkbox';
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

export type AssetAction = 'assign' | 'return' | 'transfer' | 'repair' | 'dispose';

export interface AssetActionData {
  action: AssetAction;
  asset: AssetDetail;
  options: AssetFormOptions;
}

const TITLES: Record<AssetAction, string> = {
  assign: 'Give out',
  return: 'Take back',
  transfer: 'Move',
  repair: 'Repair',
  dispose: 'Take out of use',
};

function today(): string {
  const d = new Date();
  return new Date(d.getTime() - d.getTimezoneOffset() * 60_000).toISOString().slice(0, 10);
}

function text(value: string | null | undefined): string | null {
  return value?.trim() || null;
}

/** One action on an asset: give out, take back, move, repair, or take out of use. Closes with the asset. */
@Component({
  selector: 'trishul-asset-action-dialog',
  imports: [
    ReactiveFormsModule,
    MatDialogModule,
    MatFormFieldModule,
    MatInputModule,
    MatSelectModule,
    MatCheckboxModule,
    MatButtonModule,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>{{ title }} {{ data.asset.assetTag }}</h2>
    <mat-dialog-content>
      <p class="sub">{{ data.asset.description }}</p>
      <form [formGroup]="form" class="grid" id="asset-action" (ngSubmit)="save()">
        @switch (data.action) {
          @case ('assign') {
            <mat-form-field appearance="outline" class="wide">
              <mat-label>Give to</mat-label>
              <mat-select formControlName="employeeId">
                @for (e of data.options.employees; track e.id) {
                  <mat-option [value]="e.id">{{ e.name }}</mat-option>
                }
              </mat-select>
            </mat-form-field>
            <mat-form-field appearance="outline">
              <mat-label>On</mat-label>
              <input matInput type="date" formControlName="date" [max]="maxDate" />
            </mat-form-field>
            <mat-form-field appearance="outline">
              <mat-label>Condition when given</mat-label>
              <input matInput formControlName="conditionText" maxlength="200" />
            </mat-form-field>
          }
          @case ('return') {
            <p class="sub wide">Held by {{ data.asset.holderName }}</p>
            <mat-form-field appearance="outline">
              <mat-label>Returned on</mat-label>
              <input matInput type="date" formControlName="date" [max]="maxDate" />
            </mat-form-field>
            <mat-form-field appearance="outline">
              <mat-label>Condition now</mat-label>
              <mat-select formControlName="condition">
                <mat-option [value]="null">Unchanged</mat-option>
                @for (c of conditions; track c) {
                  <mat-option [value]="c">{{ c }}</mat-option>
                }
              </mat-select>
            </mat-form-field>
            <mat-form-field appearance="outline" class="wide">
              <mat-label>Remarks on return</mat-label>
              <input matInput formControlName="conditionText" maxlength="200" />
            </mat-form-field>
            <mat-checkbox formControlName="toRepair" class="wide">Send it for repair</mat-checkbox>
          }
          @case ('transfer') {
            <p class="sub wide">Now at {{ data.asset.branchName }}{{ data.asset.locationText ? ' · ' + data.asset.locationText : '' }}</p>
            <mat-form-field appearance="outline">
              <mat-label>To branch</mat-label>
              <mat-select formControlName="branchId">
                @for (b of data.options.branches; track b.id) {
                  <mat-option [value]="b.id">{{ b.name }}</mat-option>
                }
              </mat-select>
            </mat-form-field>
            <mat-form-field appearance="outline">
              <mat-label>Place in the branch</mat-label>
              <input matInput formControlName="locationText" maxlength="120" />
            </mat-form-field>
            <mat-form-field appearance="outline">
              <mat-label>Department</mat-label>
              <mat-select formControlName="departmentId">
                <mat-option [value]="null">—</mat-option>
                @for (d of data.options.departments; track d.id) {
                  <mat-option [value]="d.id">{{ d.name }}</mat-option>
                }
              </mat-select>
            </mat-form-field>
            <mat-form-field appearance="outline">
              <mat-label>Moved on</mat-label>
              <input matInput type="date" formControlName="date" [max]="maxDate" />
            </mat-form-field>
          }
          @case ('repair') {
            <p class="sub wide">
              {{ data.asset.status === 'Repair' ? 'Bring it back from repair into the store.' : 'Send it for repair.' }}
            </p>
          }
          @case ('dispose') {
            <mat-form-field appearance="outline">
              <mat-label>What happened</mat-label>
              <mat-select formControlName="disposeStatus">
                <mat-option value="Retired">Retired (worn out)</mat-option>
                <mat-option value="Disposed">Disposed (sold or scrapped)</mat-option>
                <mat-option value="Lost">Lost or stolen</mat-option>
              </mat-select>
            </mat-form-field>
            <mat-form-field appearance="outline">
              <mat-label>On</mat-label>
              <input matInput type="date" formControlName="date" [max]="maxDate" />
            </mat-form-field>
            <mat-form-field appearance="outline">
              <mat-label>Sale or scrap value (₹)</mat-label>
              <input matInput inputmode="decimal" formControlName="value" />
            </mat-form-field>
            @if (data.asset.holderName) {
              <p class="sub">It is taken back from {{ data.asset.holderName }} on the same day.</p>
            }
          }
        }
        @if (data.action !== 'assign' && data.action !== 'return') {
          <mat-form-field appearance="outline" class="wide">
            <mat-label>{{ data.action === 'dispose' ? 'Reason' : 'Note' }}</mat-label>
            <input matInput formControlName="reason" maxlength="200" />
            @if (form.controls.reason.hasError('required')) {
              <mat-error>Give the reason.</mat-error>
            }
          </mat-form-field>
        }
        @if (data.action === 'assign') {
          <mat-form-field appearance="outline" class="wide">
            <mat-label>Remarks</mat-label>
            <input matInput formControlName="reason" maxlength="300" />
          </mat-form-field>
        }
      </form>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button type="button" mat-dialog-close>Cancel</button>
      <button mat-flat-button type="submit" form="asset-action" [disabled]="saving()">{{ title }}</button>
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
export class AssetActionDialog {
  protected readonly data = inject<AssetActionData>(MAT_DIALOG_DATA);
  private readonly ref = inject(MatDialogRef<AssetActionDialog, AssetDetail>);
  private readonly api = inject(AssetApi);

  protected readonly saving = signal(false);
  protected readonly conditions = ASSET_CONDITIONS;
  protected readonly maxDate = today();
  protected readonly title =
    this.data.action === 'repair' && this.data.asset.status === 'Repair'
      ? 'Back from repair'
      : TITLES[this.data.action];

  protected readonly form = new FormGroup({
    employeeId: new FormControl<number | null>(null),
    date: new FormControl(today(), { nonNullable: true, validators: [Validators.required] }),
    conditionText: new FormControl<string | null>(null),
    condition: new FormControl<AssetCondition | null>(null),
    toRepair: new FormControl(false, { nonNullable: true }),
    branchId: new FormControl<number | null>(this.data.asset.branchId),
    locationText: new FormControl<string | null>(this.data.asset.locationText),
    departmentId: new FormControl<number | null>(this.data.asset.departmentId),
    disposeStatus: new FormControl<'Retired' | 'Lost' | 'Disposed'>('Retired', { nonNullable: true }),
    value: new FormControl<string | null>(null, Validators.pattern(/^\d{1,16}(\.\d{1,2})?$/)),
    reason: new FormControl<string | null>(null),
  });

  constructor() {
    if (this.data.action === 'assign') this.form.controls.employeeId.setValidators(Validators.required);
    if (this.data.action === 'transfer') this.form.controls.branchId.setValidators(Validators.required);
    if (this.data.action === 'dispose') {
      this.form.controls.reason.setValidators([Validators.required, Validators.minLength(3)]);
    }
  }

  protected save(): void {
    this.form.markAllAsTouched();
    if (this.form.invalid || this.saving()) return;
    this.saving.set(true);
    this.request()
      .pipe(
        finalize(() => this.saving.set(false)),
        catchError(() => EMPTY),
      )
      .subscribe((saved) => this.ref.close(saved));
  }

  private request(): Observable<AssetDetail> {
    const v = this.form.getRawValue();
    const id = this.data.asset.id;
    switch (this.data.action) {
      case 'assign':
        return this.api.assign(id, {
          employeeId: v.employeeId as number,
          assignedOn: v.date,
          conditionOnIssue: text(v.conditionText),
          remarks: text(v.reason),
        });
      case 'return':
        return this.api.takeBack(id, {
          returnedOn: v.date,
          conditionOnReturn: text(v.conditionText),
          condition: v.condition,
          toRepair: v.toRepair,
        });
      case 'transfer':
        return this.api.transfer(id, {
          movedOn: v.date,
          branchId: v.branchId as number,
          locationText: text(v.locationText),
          departmentId: v.departmentId,
          reason: text(v.reason),
        });
      case 'repair':
        return this.api.repair(id, { inRepair: this.data.asset.status !== 'Repair', note: text(v.reason) });
      case 'dispose':
        return this.api.dispose(id, {
          status: v.disposeStatus,
          disposalDate: v.date,
          disposalValue: text(v.value),
          disposalReason: (v.reason ?? '').trim(),
        });
    }
  }
}

export function openAssetAction(dialog: MatDialog, data: AssetActionData): Observable<AssetDetail | undefined> {
  return dialog
    .open<AssetActionDialog, AssetActionData, AssetDetail>(AssetActionDialog, {
      data,
      width: '34rem',
      maxWidth: '95vw',
      autoFocus: 'first-tabbable',
    })
    .afterClosed();
}
