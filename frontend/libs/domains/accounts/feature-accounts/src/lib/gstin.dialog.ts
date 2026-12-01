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
import { MatFormField, MatHint, MatLabel } from '@angular/material/form-field';
import { MatInput } from '@angular/material/input';
import { MatOption, MatSelect } from '@angular/material/select';
import {
  AccCompany,
  ApiClient,
  GstinItem,
  createGstin,
  updateGstin,
  withRowVersion,
} from '@trishul/core-api';
import { finalize } from 'rxjs';

export interface GstinDialogData {
  company: AccCompany;
  /** Editing this registration; empty = a new one. */
  registration?: GstinItem;
}

const GSTIN = /^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/;

/** Register a GSTIN (the state comes from its first two digits) or change its names, type and dates. */
@Component({
  selector: 'trishul-gstin-dialog',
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
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styles: `
    mat-dialog-content {
      display: flex;
      flex-direction: column;
      gap: 4px;
      min-width: min(32rem, 80vw);
    }
    .dates {
      display: flex;
      gap: 12px;
      flex-wrap: wrap;
    }
    .dates mat-form-field {
      flex: 1 1 12rem;
    }
  `,
  template: `
    <h2 mat-dialog-title>
      {{
        data.registration
          ? 'Edit ' + data.registration.gstin
          : 'Add GSTIN · ' + data.company.code
      }}
    </h2>
    <mat-dialog-content>
      @if (!data.registration) {
        <mat-form-field appearance="outline">
          <mat-label>GSTIN</mat-label>
          <input
            matInput
            maxlength="15"
            [value]="gstin()"
            (input)="gstin.set($any($event.target).value.toUpperCase())"
          />
          <mat-hint>{{ gstinHint() }}</mat-hint>
        </mat-form-field>
      }
      <mat-form-field appearance="outline">
        <mat-label>Legal name</mat-label>
        <input
          matInput
          maxlength="200"
          [placeholder]="data.company.legalName"
          [value]="legalName()"
          (input)="legalName.set($any($event.target).value)"
        />
        @if (!data.registration) {
          <mat-hint>Empty = the company's legal name</mat-hint>
        }
      </mat-form-field>
      <mat-form-field appearance="outline">
        <mat-label>Trade name</mat-label>
        <input
          matInput
          maxlength="200"
          [value]="tradeName()"
          (input)="tradeName.set($any($event.target).value)"
        />
      </mat-form-field>
      <mat-form-field appearance="outline">
        <mat-label>Principal place of business</mat-label>
        <textarea
          matInput
          rows="2"
          maxlength="500"
          [value]="address()"
          (input)="address.set($any($event.target).value)"
        ></textarea>
      </mat-form-field>
      <mat-form-field appearance="outline">
        <mat-label>Registration type</mat-label>
        <mat-select [value]="type()" (valueChange)="type.set($event)">
          <mat-option value="Regular">Regular</mat-option>
          <mat-option value="Composition"
            >Composition (bill of supply, no GST charged)</mat-option
          >
          <mat-option value="SEZ">SEZ</mat-option>
        </mat-select>
      </mat-form-field>
      <div class="dates">
        <mat-form-field appearance="outline">
          <mat-label>Registered from</mat-label>
          <input
            matInput
            type="date"
            [value]="effectiveFrom()"
            (input)="effectiveFrom.set($any($event.target).value)"
          />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>E-invoicing from</mat-label>
          <input
            matInput
            type="date"
            [value]="eInvoiceFrom()"
            (input)="eInvoiceFrom.set($any($event.target).value)"
          />
          <mat-hint>Empty = e-invoicing does not apply</mat-hint>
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
export class GstinDialog {
  protected readonly data = inject<GstinDialogData>(MAT_DIALOG_DATA);
  private readonly ref = inject(MatDialogRef<GstinDialog, GstinItem>);
  private readonly api = inject(ApiClient);

  private readonly reg = this.data.registration;
  protected readonly gstin = signal('');
  protected readonly legalName = signal(this.reg?.legalName ?? '');
  protected readonly tradeName = signal(this.reg?.tradeName ?? '');
  protected readonly address = signal(this.reg?.address ?? '');
  protected readonly type = signal<GstinItem['registrationType']>(
    this.reg?.registrationType ?? 'Regular',
  );
  protected readonly effectiveFrom = signal(this.reg?.effectiveFrom ?? '');
  protected readonly eInvoiceFrom = signal(this.reg?.eInvoiceFrom ?? '');
  protected readonly saving = signal(false);

  protected readonly gstinHint = computed(() => {
    const value = this.gstin();
    const pan = this.data.company.pan?.toUpperCase();
    if (value.length === 15 && !GSTIN.test(value)) {
      return 'Not a valid GSTIN pattern.';
    }
    if (pan && value.length >= 12 && value.slice(2, 12) !== pan) {
      return `Characters 3–12 must be the company's PAN (${pan}).`;
    }
    return '15 characters; the state comes from the first two digits';
  });

  protected readonly valid = computed(
    () =>
      (!!this.reg || GSTIN.test(this.gstin())) &&
      (!this.reg || !!this.legalName().trim()),
  );

  protected save(): void {
    if (!this.valid()) {
      return;
    }
    const common = {
      tradeName: this.tradeName().trim() || null,
      address: this.address().trim() || null,
      registrationType: this.type(),
      effectiveFrom: this.effectiveFrom() || null,
      eInvoiceFrom: this.eInvoiceFrom() || null,
    };
    this.saving.set(true);
    const request = this.reg
      ? this.api.call(
          updateGstin,
          {
            gstinId: this.reg.id,
            body: { ...common, legalName: this.legalName().trim() },
          },
          withRowVersion(this.reg.rowVersion),
        )
      : this.api.call(createGstin, {
          body: {
            ...common,
            companyId: this.data.company.id,
            gstin: this.gstin(),
            legalName: this.legalName().trim() || null,
          },
        });
    request
      .pipe(finalize(() => this.saving.set(false)))
      .subscribe((saved) => this.ref.close(saved));
  }
}
