import {
  ChangeDetectionStrategy,
  Component,
  inject,
  signal,
} from '@angular/core';
import {
  AbstractControl,
  FormControl,
  NonNullableFormBuilder,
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
import { ErrorStateMatcher } from '@angular/material/core';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatInputModule } from '@angular/material/input';
import { MatSelectModule } from '@angular/material/select';
import {
  ApiClient,
  CustomerSiteOut,
  addCustomerSite,
  updateCustomerSite,
  withRowVersion,
} from '@trishul/core-api';
import { EMPTY, Observable, catchError, finalize } from 'rxjs';

export type SiteType = CustomerSiteOut['siteType'];
export const SITE_TYPES: readonly SiteType[] = ['Site', 'Project', 'Office'];
export const SITE_TYPE_HINTS: Record<SiteType, string> = {
  Site: 'Mine, quarry, plant or yard',
  Project: 'Road, dam or building project',
  Office: 'Office or billing address',
};

class AfterEditErrors implements ErrorStateMatcher {
  submitted = false;

  isErrorState(control: AbstractControl | null): boolean {
    return !!control?.invalid && (control.dirty || this.submitted);
  }
}

export interface StateChoice {
  id: number;
  name: string;
}

export interface CustomerSiteDialogData {
  customerId: number;
  customerName: string;
  /** Edit this site; omit to add one. */
  site?: CustomerSiteOut;
  /** Shown as a dropdown when given. */
  states?: readonly StateChoice[];
}

const PHONE_PATTERN = /^[0-9+\-() ]{6,15}$/;

/** Google Maps link for a position. */
export function mapsUrl(latitude: number, longitude: number): string {
  return `https://www.google.com/maps?q=${latitude},${longitude}`;
}

/** "20.95123, 85.21345" (as Google Maps copies it) into a pair, or null when blank. Throws on bad input. */
export function parseLocation(
  text: string | null,
): { latitude: number; longitude: number } | null {
  const raw = (text ?? '').trim();
  if (!raw) return null;
  const parts = raw.split(/[,\s]+/).filter(Boolean);
  const [latitude, longitude] = parts.map(Number);
  if (
    parts.length !== 2 ||
    !Number.isFinite(latitude) ||
    !Number.isFinite(longitude) ||
    Math.abs(latitude) > 90 ||
    Math.abs(longitude) > 180
  ) {
    throw new Error('bad location');
  }
  return { latitude, longitude };
}

function locationValidator(
  control: AbstractControl<string>,
): ValidationErrors | null {
  try {
    parseLocation(control.value);
    return null;
  } catch {
    return { location: true };
  }
}

/** Open the add / edit site dialog; emits the saved site, or nothing when cancelled. */
export function openCustomerSiteDialog(
  dialog: MatDialog,
  data: CustomerSiteDialogData,
): Observable<CustomerSiteOut | undefined> {
  return dialog
    .open<CustomerSiteDialog, CustomerSiteDialogData, CustomerSiteOut>(
      CustomerSiteDialog,
      { data, width: '34rem', maxWidth: '95vw', autoFocus: 'first-tabbable' },
    )
    .afterClosed();
}

/** Add or change one of a customer's sites: offices, operating sites (where machines work) and projects. */
@Component({
  selector: 'trishul-customer-site-dialog',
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
    <h2 mat-dialog-title>
      {{ data.site ? 'Edit ' + data.site.siteName : 'New site' }}
    </h2>
    <mat-dialog-content>
      <p class="sub">{{ data.customerName }}</p>
      <form [formGroup]="form" class="grid" (ngSubmit)="save()" novalidate>
        <mat-form-field
          appearance="outline"
          subscriptSizing="dynamic"
          class="wide"
        >
          <mat-label>Site / project name</mat-label>
          <input
            matInput
            formControlName="siteName"
            [errorStateMatcher]="errors"
            maxlength="120"
          />
          <mat-error>A name is required.</mat-error>
        </mat-form-field>
        <mat-form-field appearance="outline" subscriptSizing="dynamic">
          <mat-label>Type</mat-label>
          <mat-select formControlName="siteType">
            @for (t of siteTypes; track t) {
              <mat-option [value]="t">{{ t }}</mat-option>
            }
          </mat-select>
          <mat-hint>{{ typeHint() }}</mat-hint>
        </mat-form-field>
        @if (data.states?.length) {
          <mat-form-field appearance="outline" subscriptSizing="dynamic">
            <mat-label>State</mat-label>
            <mat-select formControlName="stateId">
              <mat-option [value]="null">—</mat-option>
              @for (s of data.states; track s.id) {
                <mat-option [value]="s.id">{{ s.name }}</mat-option>
              }
            </mat-select>
          </mat-form-field>
        } @else {
          <span></span>
        }
        <mat-form-field
          appearance="outline"
          subscriptSizing="dynamic"
          class="wide"
        >
          <mat-label>Address / how to reach</mat-label>
          <textarea
            matInput
            rows="2"
            formControlName="address"
            [errorStateMatcher]="errors"
            maxlength="500"
            placeholder="Village / town, district"
          ></textarea>
          <mat-error>An address is required.</mat-error>
        </mat-form-field>
        <mat-form-field
          appearance="outline"
          subscriptSizing="dynamic"
          class="wide"
        >
          <mat-label>GPS location</mat-label>
          <input
            matInput
            formControlName="location"
            [errorStateMatcher]="errors"
            placeholder="20.95123, 85.21345"
            autocomplete="off"
          />
          <mat-hint>
            Paste from Google Maps, or the engineer saves it at the site
          </mat-hint>
          <mat-error
            >Enter latitude, longitude — e.g. 20.95123, 85.21345</mat-error
          >
        </mat-form-field>
        <mat-form-field appearance="outline" subscriptSizing="dynamic">
          <mat-label>Person at site</mat-label>
          <input matInput formControlName="siteContactName" maxlength="100" />
        </mat-form-field>
        <mat-form-field appearance="outline" subscriptSizing="dynamic">
          <mat-label>Phone at site</mat-label>
          <input
            matInput
            formControlName="siteContactPhone"
            [errorStateMatcher]="errors"
            inputmode="tel"
          />
          <mat-error>Enter a valid phone number.</mat-error>
        </mat-form-field>
        @if (data.site) {
          <mat-checkbox formControlName="isActive" class="wide">
            Active (untick when the customer no longer works here)
          </mat-checkbox>
        }
      </form>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button mat-dialog-close type="button">Cancel</button>
      <button
        mat-flat-button
        type="button"
        [disabled]="saving() || (data.site && form.pristine)"
        (click)="save()"
      >
        {{ data.site ? 'Save' : 'Add site' }}
      </button>
    </mat-dialog-actions>
  `,
  styles: `
    .sub {
      margin: 0 0 1rem;
      color: var(--mat-sys-on-surface-variant);
    }
    .grid {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 0.75rem;
      padding-top: 0.25rem;
    }
    .wide {
      grid-column: 1 / -1;
    }
    mat-checkbox {
      margin-bottom: 0.5rem;
    }
  `,
})
export class CustomerSiteDialog {
  protected readonly data = inject<CustomerSiteDialogData>(MAT_DIALOG_DATA);
  private readonly ref = inject(
    MatDialogRef<CustomerSiteDialog, CustomerSiteOut>,
  );
  private readonly api = inject(ApiClient);
  private readonly fb = inject(NonNullableFormBuilder);

  protected readonly siteTypes = SITE_TYPES;
  /** Shows a field's error once it was typed in, or after Add / Save was pressed; not just for clicking past it. */
  protected readonly errors = new AfterEditErrors();
  protected readonly saving = signal(false);

  protected readonly form = this.fb.group({
    siteName: this.fb.control(this.data.site?.siteName ?? '', [
      Validators.required,
      Validators.maxLength(120),
    ]),
    siteType: this.fb.control<SiteType>(this.data.site?.siteType ?? 'Site'),
    stateId: new FormControl<number | null>(this.data.site?.stateId ?? null),
    address: this.fb.control(this.data.site?.address ?? '', [
      Validators.required,
      Validators.maxLength(500),
    ]),
    location: this.fb.control(
      this.data.site?.latitude != null && this.data.site?.longitude != null
        ? `${this.data.site.latitude}, ${this.data.site.longitude}`
        : '',
      locationValidator,
    ),
    siteContactName: this.fb.control(this.data.site?.siteContactName ?? ''),
    siteContactPhone: this.fb.control(
      this.data.site?.siteContactPhone ?? '',
      Validators.pattern(PHONE_PATTERN),
    ),
    isActive: this.fb.control(this.data.site?.isActive ?? true),
  });

  protected typeHint(): string {
    return SITE_TYPE_HINTS[this.form.controls.siteType.value];
  }

  protected save(): void {
    this.errors.submitted = true;
    this.form.markAllAsTouched();
    if (this.form.invalid || this.saving()) return;
    const v = this.form.getRawValue();
    const location = parseLocation(v.location);
    const body = {
      siteName: v.siteName.trim(),
      siteType: v.siteType,
      address: v.address.trim(),
      stateId: v.stateId,
      siteContactName: v.siteContactName.trim() || null,
      siteContactPhone: v.siteContactPhone.trim() || null,
    };
    const site = this.data.site;
    this.saving.set(true);
    const request = site
      ? this.api.call(
          updateCustomerSite,
          {
            siteId: site.id,
            body: {
              ...body,
              // Only send the position when it changed, so the record of who saved it stays.
              ...(this.form.controls.location.dirty
                ? {
                    latitude: location?.latitude ?? null,
                    longitude: location?.longitude ?? null,
                  }
                : {}),
              isActive: v.isActive,
            },
          },
          withRowVersion(site.rowVersion),
        )
      : this.api.call(addCustomerSite, {
          customerId: this.data.customerId,
          body: { ...body, ...(location ?? {}) },
        });
    request
      .pipe(
        finalize(() => this.saving.set(false)),
        catchError(() => EMPTY), // the error toast has been shown
      )
      .subscribe((saved) => this.ref.close(saved));
  }
}
