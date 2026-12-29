import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  signal,
} from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { FormControl, FormGroup, ReactiveFormsModule, Validators } from '@angular/forms';
import { MatButtonModule } from '@angular/material/button';
import { MatCheckboxModule } from '@angular/material/checkbox';
import { MAT_DIALOG_DATA, MatDialogModule, MatDialogRef } from '@angular/material/dialog';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatInputModule } from '@angular/material/input';
import { MatSelectModule } from '@angular/material/select';
import {
  BRANCH_TYPES,
  BranchType,
  ComplianceApi,
  CompanyDocumentFormOptions,
  DOCUMENT_GROUPS,
  DocumentRequirementOut,
} from '@trishul/compliance-data-access';
import { EMPTY, catchError, finalize, startWith } from 'rxjs';

export interface DocumentRuleDialogData {
  options: CompanyDocumentFormOptions;
  rule?: DocumentRequirementOut;
}

type Tenure = 'Owned' | 'Rented' | 'Leased' | 'Shared';
const TENURES: readonly Tenure[] = ['Owned', 'Rented', 'Leased', 'Shared'];

/** Add or change a document rule: which documents must exist, and where. Closes with the saved rule. */
@Component({
  selector: 'trishul-document-rule-dialog',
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
    <h2 mat-dialog-title>{{ data.rule ? 'Change document rule' : 'Add document rule' }}</h2>
    <mat-dialog-content>
      <form [formGroup]="form" class="grid" id="rule-form" (ngSubmit)="save()">
        <mat-form-field appearance="outline" class="wide">
          <mat-label>Document required</mat-label>
          <mat-select formControlName="documentTypeId">
            @for (g of groups; track g.group) {
              <mat-optgroup [label]="g.group">
                @for (t of g.types; track t.id) {
                  <mat-option [value]="t.id">{{ t.name }}</mat-option>
                }
              </mat-optgroup>
            }
          </mat-select>
          @if (kind(); as k) {
            <mat-hint>{{ hint() }}</mat-hint>
          }
          @if (form.controls.documentTypeId.hasError('required')) {
            <mat-error>Choose the document.</mat-error>
          }
        </mat-form-field>

        @if (kind()?.appliesTo === 'Principal') {
          <mat-form-field appearance="outline">
            <mat-label>Brand</mat-label>
            <mat-select formControlName="principalId">
              <mat-option [value]="null">Every brand dealt in</mat-option>
              @for (p of data.options.principals; track p.id) {
                <mat-option [value]="p.id">{{ p.name }}</mat-option>
              }
            </mat-select>
          </mat-form-field>
          <mat-checkbox formControlName="perOutlet" class="check">One for each outlet</mat-checkbox>
        }

        <mat-form-field appearance="outline">
          <mat-label>Company</mat-label>
          <mat-select formControlName="companyId">
            <mat-option [value]="null">Every company</mat-option>
            @for (c of data.options.companies; track c.id) {
              <mat-option [value]="c.id">{{ c.name }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        @if (kind()?.appliesTo !== 'Company') {
          <mat-form-field appearance="outline">
            <mat-label>Region</mat-label>
            <mat-select formControlName="regionId">
              <mat-option [value]="null">Every region</mat-option>
              @for (r of data.options.regions; track r.id) {
                <mat-option [value]="r.id">{{ r.name }}</mat-option>
              }
            </mat-select>
          </mat-form-field>
        }
        @if (branchFilters()) {
          <mat-form-field appearance="outline">
            <mat-label>Kind of branch</mat-label>
            <mat-select formControlName="branchType">
              <mat-option [value]="null">Every kind</mat-option>
              @for (b of branchTypes; track b) {
                <mat-option [value]="b">{{ b }}</mat-option>
              }
            </mat-select>
          </mat-form-field>
          <mat-form-field appearance="outline">
            <mat-label>Premises</mat-label>
            <mat-select formControlName="premisesTenure">
              <mat-option [value]="null">Whatever the premises</mat-option>
              @for (t of tenures; track t) {
                <mat-option [value]="t">{{ t }}</mat-option>
              }
            </mat-select>
            <mat-hint>E.g. Rented: only branches recorded as rented</mat-hint>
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
          <mat-hint>Gets the missing-document alerts</mat-hint>
        </mat-form-field>
        <mat-form-field appearance="outline" class="wide">
          <mat-label>Notes</mat-label>
          <textarea matInput rows="2" formControlName="notes" maxlength="300"></textarea>
        </mat-form-field>
        @if (data.rule) {
          <mat-checkbox formControlName="isActive" class="wide">In use</mat-checkbox>
        }
      </form>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button type="button" mat-dialog-close>Cancel</button>
      <button mat-flat-button type="submit" form="rule-form" [disabled]="saving()">
        {{ data.rule ? 'Save' : 'Add' }}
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
    .check {
      align-self: center;
    }
  `,
})
export class DocumentRuleDialog {
  protected readonly data = inject<DocumentRuleDialogData>(MAT_DIALOG_DATA);
  private readonly ref = inject(MatDialogRef<DocumentRuleDialog, DocumentRequirementOut>);
  private readonly api = inject(ComplianceApi);

  protected readonly saving = signal(false);
  protected readonly branchTypes = BRANCH_TYPES;
  protected readonly tenures = TENURES;
  /** Asset documents get rules with the asset register. */
  protected readonly groups = DOCUMENT_GROUPS.map((group) => ({
    group,
    types: this.data.options.documentTypes.filter(
      (t) => t.isActive && t.documentGroup === group && t.appliesTo !== 'Asset',
    ),
  })).filter((g) => g.types.length > 0);

  protected readonly form = new FormGroup({
    documentTypeId: new FormControl<number | null>(null, Validators.required),
    companyId: new FormControl<number | null>(null),
    regionId: new FormControl<number | null>(null),
    branchType: new FormControl<BranchType | null>(null),
    premisesTenure: new FormControl<Tenure | null>(null),
    principalId: new FormControl<number | null>(null),
    perOutlet: new FormControl(false, { nonNullable: true }),
    responsibleEmployeeId: new FormControl<number | null>(null),
    notes: new FormControl<string | null>(null),
    isActive: new FormControl(true, { nonNullable: true }),
  });

  private readonly typeId = toSignal(
    this.form.controls.documentTypeId.valueChanges.pipe(startWith(this.form.controls.documentTypeId.value)),
  );
  private readonly perOutlet = toSignal(
    this.form.controls.perOutlet.valueChanges.pipe(startWith(this.form.controls.perOutlet.value)),
  );

  protected readonly kind = computed(() =>
    this.data.options.documentTypes.find((t) => t.id === this.typeId()),
  );
  protected readonly branchFilters = computed(
    () => this.kind()?.appliesTo === 'Branch' || (this.kind()?.appliesTo === 'Principal' && !!this.perOutlet()),
  );
  protected readonly hint = computed(() => {
    const applies = this.kind()?.appliesTo;
    return applies === 'Company'
      ? 'Every company with branches must hold one'
      : applies === 'Region'
        ? 'Every region must hold one'
        : applies === 'Principal'
          ? 'Every brand (or each outlet of it) must hold one'
          : 'Every branch matching the filters below must hold one';
  });

  constructor() {
    const r = this.data.rule;
    if (r) {
      this.form.setValue({
        documentTypeId: r.documentTypeId,
        companyId: r.companyId,
        regionId: r.regionId,
        branchType: r.branchType as BranchType | null,
        premisesTenure: r.premisesTenure as Tenure | null,
        principalId: r.principalId,
        perOutlet: r.perOutlet,
        responsibleEmployeeId: r.responsibleEmployeeId,
        notes: r.notes,
        isActive: r.isActive,
      });
    }
  }

  protected save(): void {
    this.form.markAllAsTouched();
    if (this.form.invalid || this.saving()) return;
    const v = this.form.getRawValue();
    const applies = this.kind()?.appliesTo;
    const branchFilters = this.branchFilters();
    const body = {
      documentTypeId: v.documentTypeId as number,
      companyId: v.companyId,
      regionId: applies === 'Company' ? null : v.regionId,
      branchType: branchFilters ? v.branchType : null,
      premisesTenure: branchFilters ? v.premisesTenure : null,
      principalId: applies === 'Principal' ? v.principalId : null,
      perOutlet: applies === 'Principal' ? v.perOutlet : false,
      responsibleEmployeeId: v.responsibleEmployeeId,
      notes: v.notes?.trim() || null,
      isActive: v.isActive,
    };
    this.saving.set(true);
    const request = this.data.rule ? this.api.updateRule(this.data.rule, body) : this.api.createRule(body);
    request
      .pipe(
        finalize(() => this.saving.set(false)),
        catchError(() => EMPTY),
      )
      .subscribe((saved) => this.ref.close(saved));
  }
}
