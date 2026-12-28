import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  signal,
} from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import {
  AbstractControl,
  FormControl,
  FormGroup,
  ReactiveFormsModule,
  ValidationErrors,
  Validators,
} from '@angular/forms';
import { MatButtonModule } from '@angular/material/button';
import { MatCheckboxModule } from '@angular/material/checkbox';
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
  CompanyDocumentApi,
  CompanyDocumentDetail,
  CompanyDocumentFormOptions,
  DOCUMENT_GROUPS,
  DocumentTypeOut,
} from '@trishul/compliance-data-access';
import { EMPTY, Observable, catchError, finalize, startWith } from 'rxjs';

export type CompanyDocumentFormMode = 'add' | 'edit' | 'renew';

export interface CompanyDocumentFormData {
  mode: CompanyDocumentFormMode;
  options: CompanyDocumentFormOptions;
  /** The document to correct or renew. */
  document?: CompanyDocumentDetail;
  /** Add: start with this type and owner chosen (e.g. from a missing-document line). */
  documentTypeId?: number;
  branchId?: number | null;
  regionId?: number | null;
  principalId?: number | null;
  companyId?: number | null;
  assetId?: number | null;
}

/** yyyy-mm-dd plus whole months, less one day: a 12-month document from 1 Apr runs to 31 Mar. */
export function addMonths(isoDate: string, months: number): string {
  const [y, m, d] = isoDate.split('-').map(Number);
  const end = new Date(Date.UTC(y, m - 1 + months, d));
  end.setUTCDate(end.getUTCDate() - 1);
  return end.toISOString().slice(0, 10);
}

function nextDay(isoDate: string): string {
  const [y, m, d] = isoDate.split('-').map(Number);
  return new Date(Date.UTC(y, m - 1, d + 1)).toISOString().slice(0, 10);
}

/** Valid-from, issue and renewal-due dates not after the expiry date. */
function datesInOrder(group: AbstractControl): ValidationErrors | null {
  const expiry = group.get('expiryDate')?.value as string | null;
  if (!expiry) return null;
  for (const name of ['validFrom', 'issueDate', 'renewalDueDate']) {
    const value = group.get(name)?.value as string | null;
    if (value && value > expiry) return { datesOutOfOrder: name };
  }
  return null;
}

function text(value: string | null | undefined): string | null {
  return value?.trim() || null;
}

/** Add a company document, correct one, or enter its renewal. Closes with the saved document. */
@Component({
  selector: 'trishul-company-document-form-dialog',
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
    <h2 mat-dialog-title>{{ title }}</h2>
    <mat-dialog-content>
      @if (data.document; as d) {
        <p class="sub">
          {{ d.documentTypeName }} · {{ d.ownerLabel }}
          @if (data.mode === 'renew') {
            <br />The current version becomes Superseded; its files stay with
            it.
          }
        </p>
      }
      <form [formGroup]="form" class="grid" id="document-form" (ngSubmit)="save()">
        @if (data.mode === 'add') {
          <mat-form-field appearance="outline" class="wide">
            <mat-label>Document type</mat-label>
            <mat-select formControlName="documentTypeId">
              @for (g of groups(); track g.group) {
                <mat-optgroup [label]="g.group">
                  @for (t of g.types; track t.id) {
                    <mat-option [value]="t.id">{{ t.name }}</mat-option>
                  }
                </mat-optgroup>
              }
            </mat-select>
            @if (kind(); as k) {
              <mat-hint>{{ ownerHint(k) }}</mat-hint>
            }
            @if (form.controls.documentTypeId.hasError('required')) {
              <mat-error>Choose the kind of document.</mat-error>
            }
          </mat-form-field>

          @if (kind(); as k) {
            @if (k.appliesTo === 'Branch' || k.appliesTo === 'Principal') {
              @if (k.appliesTo === 'Principal') {
                <mat-form-field appearance="outline">
                  <mat-label>Brand</mat-label>
                  <mat-select formControlName="principalId">
                    @for (p of data.options.principals; track p.id) {
                      <mat-option [value]="p.id">{{ p.name }}</mat-option>
                    }
                  </mat-select>
                  @if (form.controls.principalId.hasError('required')) {
                    <mat-error>Choose the brand.</mat-error>
                  }
                </mat-form-field>
              }
              <mat-form-field appearance="outline">
                <mat-label>{{
                  k.appliesTo === 'Principal' ? 'Outlet (optional)' : 'Branch or warehouse'
                }}</mat-label>
                <mat-select formControlName="branchId">
                  @if (k.appliesTo === 'Principal') {
                    <mat-option [value]="null">All outlets</mat-option>
                  }
                  @for (b of data.options.branches; track b.id) {
                    <mat-option [value]="b.id"
                      >{{ b.name }} · {{ b.branchType }}</mat-option
                    >
                  }
                </mat-select>
                @if (form.controls.branchId.hasError('required')) {
                  <mat-error>Choose the branch.</mat-error>
                }
              </mat-form-field>
            }
            @if (k.appliesTo === 'Asset') {
              <mat-form-field appearance="outline" class="wide">
                <mat-label>Asset</mat-label>
                <mat-select formControlName="assetId">
                  @for (a of data.options.assets; track a.id) {
                    <mat-option [value]="a.id">{{ a.name }}</mat-option>
                  }
                </mat-select>
                @if (form.controls.assetId.hasError('required')) {
                  <mat-error>Choose the asset (add it to the asset register first).</mat-error>
                }
              </mat-form-field>
            }
            @if (k.appliesTo === 'Region') {
              <mat-form-field appearance="outline">
                <mat-label>Region</mat-label>
                <mat-select formControlName="regionId">
                  @for (r of data.options.regions; track r.id) {
                    <mat-option [value]="r.id">{{ r.name }}</mat-option>
                  }
                </mat-select>
                @if (form.controls.regionId.hasError('required')) {
                  <mat-error>Choose the region.</mat-error>
                }
              </mat-form-field>
            }
            @if (needsCompany()) {
              <mat-form-field appearance="outline">
                <mat-label>Company</mat-label>
                <mat-select formControlName="companyId">
                  @for (c of data.options.companies; track c.id) {
                    <mat-option [value]="c.id">{{ c.name }}</mat-option>
                  }
                </mat-select>
                @if (form.controls.companyId.hasError('required')) {
                  <mat-error>Choose the company.</mat-error>
                }
              </mat-form-field>
            }
          }
        }

        <mat-form-field appearance="outline" class="wide">
          <mat-label>Title</mat-label>
          <input matInput formControlName="title" maxlength="200" />
          @if (form.controls.title.hasError('required')) {
            <mat-error>Give the document a title.</mat-error>
          }
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Document number</mat-label>
          <input matInput formControlName="documentNumber" maxlength="60" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Issued by</mat-label>
          <input matInput formControlName="issuer" maxlength="120" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Issue date</mat-label>
          <input matInput type="date" formControlName="issueDate" />
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Valid from</mat-label>
          <input matInput type="date" formControlName="validFrom" />
          @if (validityMonths(); as months) {
            <mat-hint>Expiry fills in at {{ months }} months</mat-hint>
          }
        </mat-form-field>
        @if (expires()) {
          <mat-form-field appearance="outline">
            <mat-label>Expiry date</mat-label>
            <input matInput type="date" formControlName="expiryDate" />
            @if (form.controls.expiryDate.hasError('required')) {
              <mat-error>This document expires: enter the date.</mat-error>
            }
          </mat-form-field>
          <mat-form-field appearance="outline">
            <mat-label>Renewal due</mat-label>
            <input matInput type="date" formControlName="renewalDueDate" />
            <mat-hint>Blank: {{ reminderDays() }} days before expiry</mat-hint>
          </mat-form-field>
        }
        <mat-form-field appearance="outline" class="wide">
          <mat-label>Responsible person</mat-label>
          <mat-select formControlName="responsibleEmployeeId">
            <mat-option [value]="null">—</mat-option>
            @for (e of data.options.employees; track e.id) {
              <mat-option [value]="e.id">{{ e.name }}</mat-option>
            }
          </mat-select>
          <mat-hint>Gets the renewal reminders</mat-hint>
        </mat-form-field>
        <mat-form-field appearance="outline" class="wide">
          <mat-label>Remarks</mat-label>
          <textarea
            matInput
            rows="2"
            formControlName="remarks"
            maxlength="500"
          ></textarea>
        </mat-form-field>
        @if (data.mode !== 'renew' && data.options.canSeeConfidential) {
          <mat-checkbox formControlName="isConfidential" class="wide">
            Confidential: only people allowed to see confidential documents
          </mat-checkbox>
        }
        @if (blockedConfidential()) {
          <p class="error wide">
            Documents of this type are confidential. Ask someone allowed to see
            confidential documents to add it.
          </p>
        }
        @if (form.hasError('datesOutOfOrder')) {
          <p class="error wide">A date is after the expiry date.</p>
        }
      </form>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button type="button" mat-dialog-close>Cancel</button>
      <button
        mat-flat-button
        type="submit"
        form="document-form"
        [disabled]="saving() || blockedConfidential()"
      >
        {{ saveLabel }}
      </button>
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
    .error {
      margin: 0 0 8px;
      color: var(--mat-sys-error);
    }
  `,
})
export class CompanyDocumentFormDialog {
  protected readonly data = inject<CompanyDocumentFormData>(MAT_DIALOG_DATA);
  private readonly ref = inject(
    MatDialogRef<CompanyDocumentFormDialog, CompanyDocumentDetail>,
  );
  private readonly api = inject(CompanyDocumentApi);

  protected readonly saving = signal(false);
  protected readonly title = {
    add: 'Add company document',
    edit: 'Correct document',
    renew: 'Renew document',
  }[this.data.mode];
  protected readonly saveLabel = {
    add: 'Add',
    edit: 'Save',
    renew: 'Save renewal',
  }[this.data.mode];

  protected readonly form = new FormGroup(
    {
      documentTypeId: new FormControl<number | null>(
        this.data.documentTypeId ?? null,
      ),
      companyId: new FormControl<number | null>(this.data.companyId ?? null),
      regionId: new FormControl<number | null>(this.data.regionId ?? null),
      branchId: new FormControl<number | null>(this.data.branchId ?? null),
      principalId: new FormControl<number | null>(this.data.principalId ?? null),
      assetId: new FormControl<number | null>(this.data.assetId ?? null),
      title: new FormControl('', {
        nonNullable: true,
        validators: [Validators.required, Validators.maxLength(200)],
      }),
      documentNumber: new FormControl<string | null>(null),
      issuer: new FormControl<string | null>(null),
      issueDate: new FormControl<string | null>(null),
      validFrom: new FormControl<string | null>(null),
      expiryDate: new FormControl<string | null>(null),
      renewalDueDate: new FormControl<string | null>(null),
      responsibleEmployeeId: new FormControl<number | null>(null),
      remarks: new FormControl<string | null>(null),
      isConfidential: new FormControl(false, { nonNullable: true }),
    },
    { validators: datesInOrder },
  );

  /** Types a new document can be: the active ones. */
  private readonly addableTypes = this.data.options.documentTypes.filter((t) => t.isActive);

  protected readonly groups = signal(
    DOCUMENT_GROUPS.map((group) => ({
      group,
      types: this.addableTypes.filter((t) => t.documentGroup === group),
    })).filter((g) => g.types.length > 0),
  );

  private readonly typeId = toSignal(
    this.form.controls.documentTypeId.valueChanges.pipe(
      startWith(this.form.controls.documentTypeId.value),
    ),
  );

  /** The document type: chosen in the form when adding, else the document's own. */
  protected readonly kind = computed((): DocumentTypeOut | undefined => {
    const id = this.data.document?.documentTypeId ?? this.typeId();
    return this.data.options.documentTypes.find((t) => t.id === id);
  });

  protected readonly expires = computed(() => this.kind()?.hasExpiry ?? true);
  protected readonly reminderDays = computed(
    () => this.kind()?.reminderDays ?? 30,
  );
  protected readonly validityMonths = computed(() =>
    this.expires() ? (this.kind()?.defaultValidityMonths ?? null) : null,
  );
  protected readonly needsCompany = computed(() => {
    const applies = this.kind()?.appliesTo;
    return applies === 'Company' || applies === 'Region' || applies === 'Principal';
  });
  protected readonly blockedConfidential = computed(
    () =>
      this.data.mode === 'add' &&
      !!this.kind()?.isConfidential &&
      !this.data.options.canSeeConfidential,
  );

  constructor() {
    const d = this.data.document;
    if (d && this.data.mode === 'edit') {
      this.form.patchValue({
        title: d.title,
        documentNumber: d.documentNumber,
        issuer: d.issuer,
        issueDate: d.issueDate,
        validFrom: d.validFrom,
        expiryDate: d.expiryDate,
        renewalDueDate: d.enteredRenewalDueDate,
        responsibleEmployeeId: d.responsibleEmployeeId,
        remarks: d.remarks,
        isConfidential: d.isConfidential,
      });
    }
    if (d && this.data.mode === 'renew') {
      const from = d.expiryDate ? nextDay(d.expiryDate) : null;
      const months = this.kind()?.defaultValidityMonths ?? null;
      this.form.patchValue({
        title: d.title,
        issuer: d.issuer,
        validFrom: from,
        expiryDate: from && months ? addMonths(from, months) : null,
        responsibleEmployeeId: d.responsibleEmployeeId,
      });
    }
    if (this.data.options.companies.length === 1 && !this.data.companyId) {
      this.form.controls.companyId.setValue(this.data.options.companies[0].id);
    }

    this.form.controls.documentTypeId.valueChanges.subscribe(() =>
      this.applyType(),
    );
    this.form.controls.validFrom.valueChanges.subscribe((from) => {
      const months = this.validityMonths();
      if (from && months && !this.form.controls.expiryDate.value) {
        this.form.controls.expiryDate.setValue(addMonths(from, months));
      }
    });
    this.applyType();
  }

  /** Required fields follow the document type: what it belongs to, and whether it expires. */
  private applyType(): void {
    const k = this.kind();
    const c = this.form.controls;
    const required = (control: FormControl, on: boolean): void => {
      control.setValidators(on ? Validators.required : null);
      control.updateValueAndValidity({ emitEvent: false });
    };
    if (this.data.mode === 'add') {
      required(c.documentTypeId, true);
      required(c.branchId, k?.appliesTo === 'Branch');
      required(c.regionId, k?.appliesTo === 'Region');
      required(c.principalId, k?.appliesTo === 'Principal');
      required(c.assetId, k?.appliesTo === 'Asset');
      required(c.companyId, this.needsCompany());
      if (k && this.data.options.canSeeConfidential) {
        c.isConfidential.setValue(k.isConfidential);
      }
      if (k && !c.title.value) c.title.setValue(k.name);
    }
    required(c.expiryDate, this.expires());
    if (!this.expires()) {
      c.expiryDate.setValue(null);
      c.renewalDueDate.setValue(null);
    }
  }

  protected ownerHint(k: DocumentTypeOut): string {
    return {
      Company: 'Belongs to the company',
      Region: 'Belongs to a region',
      Branch: 'Belongs to a branch or warehouse',
      Principal: 'Belongs to a brand, and optionally one outlet',
      Asset: 'Belongs to an asset',
    }[k.appliesTo];
  }

  protected save(): void {
    this.form.markAllAsTouched();
    if (this.form.invalid || this.saving() || this.blockedConfidential()) return;
    this.saving.set(true);
    this.request()
      .pipe(
        finalize(() => this.saving.set(false)),
        catchError(() => EMPTY), // the error toast has been shown
      )
      .subscribe((saved) => this.ref.close(saved));
  }

  private request(): Observable<CompanyDocumentDetail> {
    const v = this.form.getRawValue();
    const common = {
      title: v.title.trim(),
      documentNumber: text(v.documentNumber),
      issuer: text(v.issuer),
      issueDate: v.issueDate || null,
      validFrom: v.validFrom || null,
      expiryDate: v.expiryDate || null,
      renewalDueDate: v.renewalDueDate || null,
      responsibleEmployeeId: v.responsibleEmployeeId,
      remarks: text(v.remarks),
    };
    const d = this.data.document;
    if (this.data.mode === 'edit' && d) {
      return this.api.update(d, {
        ...common,
        isConfidential: this.data.options.canSeeConfidential
          ? v.isConfidential
          : d.isConfidential,
      });
    }
    if (this.data.mode === 'renew' && d) {
      return this.api.renew(d.id, common);
    }
    const k = this.kind();
    const applies = k?.appliesTo;
    return this.api.create({
      ...common,
      documentTypeId: v.documentTypeId as number,
      // An outlet's dealership document takes the outlet's company.
      companyId:
        this.needsCompany() && !(applies === 'Principal' && v.branchId)
          ? v.companyId
          : null,
      regionId: applies === 'Region' ? v.regionId : null,
      branchId:
        applies === 'Branch' || applies === 'Principal' ? v.branchId : null,
      principalId: applies === 'Principal' ? v.principalId : null,
      assetId: applies === 'Asset' ? v.assetId : null,
      isConfidential: this.data.options.canSeeConfidential
        ? v.isConfidential
        : null,
    });
  }
}

export function openCompanyDocumentForm(
  dialog: MatDialog,
  data: CompanyDocumentFormData,
): Observable<CompanyDocumentDetail | undefined> {
  return dialog
    .open<
      CompanyDocumentFormDialog,
      CompanyDocumentFormData,
      CompanyDocumentDetail
    >(CompanyDocumentFormDialog, {
      data,
      width: '40rem',
      maxWidth: '95vw',
      autoFocus: 'first-tabbable',
      disableClose: true,
    })
    .afterClosed();
}
