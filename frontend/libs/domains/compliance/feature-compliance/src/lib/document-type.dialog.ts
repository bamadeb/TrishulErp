import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import {
  FormControl,
  FormGroup,
  ReactiveFormsModule,
  Validators,
} from '@angular/forms';
import { MatButtonModule } from '@angular/material/button';
import { MatCheckboxModule } from '@angular/material/checkbox';
import {
  MAT_DIALOG_DATA,
  MatDialogModule,
  MatDialogRef,
} from '@angular/material/dialog';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatInputModule } from '@angular/material/input';
import { MatSelectModule } from '@angular/material/select';
import {
  CompanyDocumentApi,
  DOCUMENT_APPLIES_TO,
  DOCUMENT_GROUPS,
  DocumentAppliesTo,
  DocumentGroup,
  DocumentTypeOut,
} from '@trishul/compliance-data-access';
import { EMPTY, catchError, finalize, startWith } from 'rxjs';

export interface DocumentTypeDialogData {
  type?: DocumentTypeOut;
}

/** Add or change a kind of company document. Closes with the saved type. */
@Component({
  selector: 'trishul-document-type-dialog',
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
    <h2 mat-dialog-title>{{ data.type ? 'Change document type' : 'Add document type' }}</h2>
    <mat-dialog-content>
      <form [formGroup]="form" class="grid" id="type-form" (ngSubmit)="save()">
        <mat-form-field appearance="outline" class="wide">
          <mat-label>Name</mat-label>
          <input matInput formControlName="name" maxlength="120" />
          @if (form.controls.name.hasError('required')) {
            <mat-error>Enter the name.</mat-error>
          }
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Code</mat-label>
          <input matInput formControlName="code" maxlength="30" />
          <mat-hint>Letters, digits and _</mat-hint>
          @if (form.controls.code.invalid) {
            <mat-error>Letters, digits and _ only.</mat-error>
          }
        </mat-form-field>
        <mat-form-field appearance="outline">
          <mat-label>Group</mat-label>
          <mat-select formControlName="documentGroup">
            @for (g of groups; track g) {
              <mat-option [value]="g">{{ g }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline" class="wide">
          <mat-label>Belongs to</mat-label>
          <mat-select formControlName="appliesTo">
            @for (a of appliesTo; track a.value) {
              <mat-option [value]="a.value">{{ a.label }}</mat-option>
            }
          </mat-select>
          @if (inUse) {
            <mat-hint>Fixed: {{ data.type!.documentCount }} documents use this type</mat-hint>
          }
        </mat-form-field>
        <mat-checkbox formControlName="hasExpiry" class="wide">Documents of this type expire</mat-checkbox>
        @if (hasExpiry()) {
          <mat-form-field appearance="outline">
            <mat-label>Usual validity (months)</mat-label>
            <input matInput type="number" min="1" max="600" formControlName="defaultValidityMonths" />
            <mat-hint>Fills in the expiry date</mat-hint>
          </mat-form-field>
          <mat-form-field appearance="outline">
            <mat-label>Remind before expiry (days)</mat-label>
            <input matInput type="number" min="0" max="365" formControlName="reminderDays" />
            @if (form.controls.reminderDays.invalid) {
              <mat-error>0 to 365 days.</mat-error>
            }
          </mat-form-field>
        }
        <mat-checkbox formControlName="isConfidential" class="wide">
          Confidential by default (bank, title and legal papers)
        </mat-checkbox>
        <mat-form-field appearance="outline" class="wide">
          <mat-label>Description</mat-label>
          <textarea matInput rows="2" formControlName="description" maxlength="300"></textarea>
        </mat-form-field>
        @if (data.type) {
          <mat-checkbox formControlName="isActive" class="wide">In use</mat-checkbox>
        }
      </form>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button type="button" mat-dialog-close>Cancel</button>
      <button mat-flat-button type="submit" form="type-form" [disabled]="saving()">
        {{ data.type ? 'Save' : 'Add' }}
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
  `,
})
export class DocumentTypeDialog {
  protected readonly data = inject<DocumentTypeDialogData>(MAT_DIALOG_DATA);
  private readonly ref = inject(MatDialogRef<DocumentTypeDialog, DocumentTypeOut>);
  private readonly api = inject(CompanyDocumentApi);

  protected readonly groups = DOCUMENT_GROUPS;
  protected readonly appliesTo = DOCUMENT_APPLIES_TO;
  protected readonly saving = signal(false);
  protected readonly inUse = (this.data.type?.documentCount ?? 0) > 0;

  protected readonly form = new FormGroup({
    name: new FormControl('', { nonNullable: true, validators: [Validators.required] }),
    code: new FormControl('', {
      nonNullable: true,
      validators: [Validators.required, Validators.pattern(/^[A-Za-z0-9_]+$/)],
    }),
    documentGroup: new FormControl<DocumentGroup>('Other', { nonNullable: true }),
    appliesTo: new FormControl<DocumentAppliesTo>('Branch', { nonNullable: true }),
    hasExpiry: new FormControl(true, { nonNullable: true }),
    defaultValidityMonths: new FormControl<number | null>(null, [Validators.min(1), Validators.max(600)]),
    reminderDays: new FormControl(30, {
      nonNullable: true,
      validators: [Validators.required, Validators.min(0), Validators.max(365)],
    }),
    isConfidential: new FormControl(false, { nonNullable: true }),
    description: new FormControl<string | null>(null),
    isActive: new FormControl(true, { nonNullable: true }),
  });

  protected readonly hasExpiry = toSignal(
    this.form.controls.hasExpiry.valueChanges.pipe(startWith(this.form.controls.hasExpiry.value)),
    { initialValue: true },
  );

  constructor() {
    const t = this.data.type;
    if (t) {
      this.form.setValue({
        name: t.name,
        code: t.code,
        documentGroup: t.documentGroup,
        appliesTo: t.appliesTo,
        hasExpiry: t.hasExpiry,
        defaultValidityMonths: t.defaultValidityMonths,
        reminderDays: t.reminderDays,
        isConfidential: t.isConfidential,
        description: t.description,
        isActive: t.isActive,
      });
      if (this.inUse) this.form.controls.appliesTo.disable();
    }
    // A code from the name, until someone types their own.
    this.form.controls.name.valueChanges.subscribe((name) => {
      if (!this.data.type && !this.form.controls.code.dirty) {
        this.form.controls.code.setValue(
          name.trim().toUpperCase().replace(/[^A-Z0-9]+/g, '_').replace(/^_|_$/g, '').slice(0, 30),
        );
      }
    });
  }

  protected save(): void {
    this.form.markAllAsTouched();
    if (this.form.invalid || this.saving()) return;
    const v = this.form.getRawValue();
    const body = {
      ...v,
      name: v.name.trim(),
      defaultValidityMonths: v.hasExpiry ? v.defaultValidityMonths || null : null,
      description: v.description?.trim() || null,
    };
    this.saving.set(true);
    const request = this.data.type
      ? this.api.updateType(this.data.type, body)
      : this.api.createType(body);
    request
      .pipe(
        finalize(() => this.saving.set(false)),
        catchError(() => EMPTY),
      )
      .subscribe((saved) => this.ref.close(saved));
  }
}
