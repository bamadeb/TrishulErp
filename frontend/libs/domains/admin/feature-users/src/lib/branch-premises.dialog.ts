import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import {
  AbstractControl,
  FormControl,
  FormGroup,
  ReactiveFormsModule,
  ValidationErrors,
} from '@angular/forms';
import { MatButtonModule } from '@angular/material/button';
import {
  MAT_DIALOG_DATA,
  MatDialogModule,
  MatDialogRef,
} from '@angular/material/dialog';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatInputModule } from '@angular/material/input';
import { MatSelectModule } from '@angular/material/select';
import {
  PREMISES_TENURES,
  PremisesTenure,
  WarehouseApi,
  WarehouseBranch,
  WarehouseOut,
} from '@trishul/admin-data-access';
import { BranchPremises } from '@trishul/core-api';
import { EMPTY, catchError, finalize, map, startWith } from 'rxjs';

export interface BranchPremisesData {
  site: WarehouseBranch | WarehouseOut;
}

function leaseInOrder(group: AbstractControl): ValidationErrors | null {
  const start = group.get('leaseStart')?.value as string | null;
  const end = group.get('leaseEnd')?.value as string | null;
  return start && end && start > end ? { leaseOutOfOrder: true } : null;
}

/** Whether a warehouse's or branch's premises are owned or rented, and the lease. The compliance checks ask
 * for a rental agreement where the premises are rented. Closes with the saved premises. */
@Component({
  selector: 'trishul-branch-premises-dialog',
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
    <h2 mat-dialog-title>Premises of {{ data.site.name }}</h2>
    <mat-dialog-content>
      <form [formGroup]="form" class="grid" id="premises-form" (ngSubmit)="save()">
        <mat-form-field appearance="outline" class="wide">
          <mat-label>The premises are</mat-label>
          <mat-select formControlName="tenure">
            <mat-option [value]="null">Not recorded</mat-option>
            @for (t of tenures; track t) {
              <mat-option [value]="t">{{ t }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        @if (rented()) {
          <mat-form-field appearance="outline" class="wide">
            <mat-label>Landlord</mat-label>
            <input matInput formControlName="ownerName" maxlength="120" />
          </mat-form-field>
          <mat-form-field appearance="outline">
            <mat-label>Lease from</mat-label>
            <input matInput type="date" formControlName="leaseStart" />
          </mat-form-field>
          <mat-form-field appearance="outline">
            <mat-label>Lease to</mat-label>
            <input matInput type="date" formControlName="leaseEnd" />
          </mat-form-field>
          @if (form.hasError('leaseOutOfOrder')) {
            <p class="error wide">The lease starts after it ends.</p>
          }
        }
      </form>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button type="button" mat-dialog-close>Cancel</button>
      <button mat-flat-button type="submit" form="premises-form" [disabled]="saving()">Save</button>
    </mat-dialog-actions>
  `,
  styles: `
    .grid {
      display: grid;
      grid-template-columns: 1fr 1fr;
      column-gap: 12px;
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
export class BranchPremisesDialog {
  protected readonly data = inject<BranchPremisesData>(MAT_DIALOG_DATA);
  private readonly ref = inject(MatDialogRef<BranchPremisesDialog, BranchPremises>);
  private readonly api = inject(WarehouseApi);

  protected readonly tenures = PREMISES_TENURES;
  protected readonly saving = signal(false);

  protected readonly form = new FormGroup(
    {
      tenure: new FormControl<PremisesTenure | null>(this.data.site.premises.tenure),
      ownerName: new FormControl<string | null>(this.data.site.premises.ownerName),
      leaseStart: new FormControl<string | null>(this.data.site.premises.leaseStart),
      leaseEnd: new FormControl<string | null>(this.data.site.premises.leaseEnd),
    },
    { validators: leaseInOrder },
  );

  protected readonly rented = toSignal(
    this.form.controls.tenure.valueChanges.pipe(
      startWith(this.form.controls.tenure.value),
      map((t) => t === 'Rented' || t === 'Leased'),
    ),
    { initialValue: false },
  );

  protected save(): void {
    if (this.form.invalid || this.saving()) return;
    const v = this.form.getRawValue();
    const rented = v.tenure === 'Rented' || v.tenure === 'Leased';
    this.saving.set(true);
    this.api
      .updatePremises(this.data.site, {
        tenure: v.tenure,
        ownerName: rented ? v.ownerName?.trim() || null : null,
        leaseStart: rented ? v.leaseStart || null : null,
        leaseEnd: rented ? v.leaseEnd || null : null,
      })
      .pipe(
        finalize(() => this.saving.set(false)),
        catchError(() => EMPTY),
      )
      .subscribe((saved) => this.ref.close(saved));
  }
}
