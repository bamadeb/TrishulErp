import {
  ChangeDetectionStrategy,
  Component,
  OnInit,
  computed,
  effect,
  inject,
  input,
  signal,
} from '@angular/core';
import { takeUntilDestroyed, toSignal } from '@angular/core/rxjs-interop';
import { debounceTime, distinctUntilChanged, filter, switchMap } from 'rxjs';
import {
  FormControl,
  FormGroup,
  ReactiveFormsModule,
  Validators,
} from '@angular/forms';
import {
  MatAutocomplete,
  MatAutocompleteTrigger,
} from '@angular/material/autocomplete';
import { MatButton } from '@angular/material/button';
import { MatDialog } from '@angular/material/dialog';
import {
  MatError,
  MatFormField,
  MatHint,
  MatLabel,
} from '@angular/material/form-field';
import { MatInput } from '@angular/material/input';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatSnackBar } from '@angular/material/snack-bar';
import { Router, RouterLink } from '@angular/router';
import {
  ApiClient,
  DuplicateMatch,
  LeadCreate,
  LeadCustomerOption,
  LeadWorkloadItem,
  createLead,
  findLeadDuplicates,
  getLead,
  listLeadAssignmentWorkload,
  listLeadCustomers,
  updateLead,
  withRowVersion,
  withoutErrorToast,
} from '@trishul/core-api';
import {
  NO_PRESALES_OPTIONS,
  PRE_LEAD_ASSIGN,
  PresalesLookups,
} from '@trishul/presales-data-access';
import { AuthStore } from '@trishul/core-auth';
import { PageHeader, confirmAction } from '@trishul/shared-ui';
import { currentFix } from './presales.shared';

const PHONE = /^\+?[0-9]{8,14}$/;

/** Capture or edit a lead. The same phone number on an open lead asks for confirmation before saving. */
@Component({
  selector: 'trishul-lead-form-page',
  imports: [
    ReactiveFormsModule,
    RouterLink,
    MatButton,
    MatFormField,
    MatLabel,
    MatHint,
    MatError,
    MatInput,
    MatSelect,
    MatOption,
    MatAutocomplete,
    MatAutocompleteTrigger,
    MatProgressBar,
    PageHeader,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: './presales.scss',
  template: `
    <trishul-page-header
      [title]="leadId() ? 'Edit lead' : 'New lead'"
      subtitle="Who is asking, what they want and where the enquiry came from"
    />
    @if (loading()) {
      <mat-progress-bar mode="indeterminate" />
    }
    <form [formGroup]="form" (ngSubmit)="save()">
      <div class="card">
        <h2>Prospect</h2>
        @if (linkedCustomer(); as c) {
          <p class="linked">
            Existing customer: <strong>{{ c }}</strong>
            <button mat-button type="button" (click)="unlinkCustomer()">
              Not this customer
            </button>
          </p>
        } @else {
          <mat-form-field appearance="outline" class="customer-search">
            <mat-label>Existing customer (optional)</mat-label>
            <input
              matInput
              [formControl]="customerSearch"
              [matAutocomplete]="customerAuto"
              placeholder="Search by name, code or phone"
            />
            <mat-hint
              >Pick one if the enquiry is from a customer we have</mat-hint
            >
          </mat-form-field>
          <mat-autocomplete
            #customerAuto="matAutocomplete"
            panelWidth="min(440px, 92vw)"
            (optionSelected)="pickCustomer($event.option.value)"
          >
            @for (c of customerOptions(); track c.id) {
              <mat-option [value]="c" style="line-height: 1.3">
                <div style="padding: 0.4rem 0">
                  <div style="font-weight: 600">{{ c.name }}</div>
                  <div style="font-size: 0.8rem; opacity: 0.7">
                    {{ c.code }}{{ c.phone ? ' · ' + c.phone : '' }}
                  </div>
                </div>
              </mat-option>
            }
          </mat-autocomplete>
        }
        <div class="form-grid">
          <mat-form-field appearance="outline">
            <mat-label>Name</mat-label>
            <input matInput formControlName="prospectName" maxlength="120" />
          </mat-form-field>
          @if (showMore()) {
            <mat-form-field appearance="outline">
              <mat-label>Firm</mat-label>
              <input matInput formControlName="companyName" maxlength="200" />
            </mat-form-field>
          }
          <mat-form-field appearance="outline">
            <mat-label>Phone</mat-label>
            <input
              matInput
              formControlName="phone"
              inputmode="tel"
              maxlength="14"
              (blur)="checkDuplicates()"
            />
            <mat-hint>8 to 14 digits, + allowed</mat-hint>
            @if (form.controls.phone.touched && form.controls.phone.invalid) {
              <mat-error>Enter a valid phone number.</mat-error>
            }
          </mat-form-field>
          @if (showMore()) {
            <mat-form-field appearance="outline">
              <mat-label>Alternate phone</mat-label>
              <input
                matInput
                formControlName="alternatePhone"
                inputmode="tel"
                maxlength="14"
              />
            </mat-form-field>
          }
          @if (showMore()) {
            <mat-form-field appearance="outline">
              <mat-label>Email</mat-label>
              <input
                matInput
                type="email"
                formControlName="email"
                maxlength="120"
              />
            </mat-form-field>
          }
          <mat-form-field appearance="outline">
            <mat-label>Location</mat-label>
            <input
              matInput
              formControlName="locationText"
              maxlength="200"
              placeholder="Town or area"
            />
          </mat-form-field>
          @if (showMore()) {
            <mat-form-field appearance="outline">
              <mat-label>District</mat-label>
              <mat-select formControlName="districtId">
                <mat-option [value]="null">—</mat-option>
                @for (d of options().districts; track d.id) {
                  <mat-option [value]="d.id">{{ d.name }}</mat-option>
                }
              </mat-select>
            </mat-form-field>
          }
        </div>
        @if (duplicates().length) {
          <p class="muted" role="status">
            Already on file with this phone:
            @for (d of duplicates(); track d.kind + d.id; let last = $last) {
              {{ d.kind }} {{ d.name }}{{ d.detail ? ' (' + d.detail + ')' : ''
              }}{{ last ? '' : ',' }}
            }
          </p>
        }
      </div>

      <div class="card">
        <h2>Interest</h2>
        <div class="form-grid">
          @if (showMore()) {
            <mat-form-field appearance="outline">
              <mat-label>Brand</mat-label>
              <mat-select formControlName="principalId">
                <mat-option [value]="null">—</mat-option>
                @for (b of options().brands; track b.id) {
                  <mat-option [value]="b.id">{{ b.name }}</mat-option>
                }
              </mat-select>
            </mat-form-field>
          }
          <mat-form-field appearance="outline">
            <mat-label>Machine model</mat-label>
            <input
              matInput
              type="text"
              autocomplete="off"
              placeholder="Type to search"
              [formControl]="modelText"
              [matAutocomplete]="modelAuto"
              (input)="onModelInput()"
              (blur)="syncModelText()"
            />
            <mat-autocomplete
              #modelAuto="matAutocomplete"
              [displayWith]="modelLabel"
              (optionSelected)="pickModel($event.option.value)"
            >
              @for (m of filteredModels(); track m.id) {
                <mat-option [value]="m.id">{{ m.name }}</mat-option>
              } @empty {
                <mat-option disabled>No model matches</mat-option>
              }
            </mat-autocomplete>
          </mat-form-field>
          @if (showMore()) {
            <mat-form-field appearance="outline">
              <mat-label>Quantity</mat-label>
              <input
                matInput
                type="number"
                min="1"
                max="999"
                formControlName="quantity"
              />
            </mat-form-field>
          }
          @if (showMore()) {
            <mat-form-field appearance="outline">
              <mat-label>Application</mat-label>
              <mat-select formControlName="applicationLookupId">
                <mat-option [value]="null">—</mat-option>
                @for (a of options().applications; track a.id) {
                  <mat-option [value]="a.id">{{ a.label }}</mat-option>
                }
              </mat-select>
            </mat-form-field>
          }
          <mat-form-field appearance="outline">
            <mat-label>Expected purchase month</mat-label>
            <input
              matInput
              type="month"
              formControlName="expectedPurchaseMonth"
            />
          </mat-form-field>
          @if (showMore()) {
            <mat-form-field appearance="outline">
              <mat-label>Expected month, in words</mat-label>
              <input
                matInput
                formControlName="expectedPurchaseNote"
                maxlength="60"
                placeholder="OCT/NOV, after Durga Puja"
              />
            </mat-form-field>
          }
          <mat-form-field appearance="outline">
            <mat-label>Requirement</mat-label>
            <input
              matInput
              formControlName="requirementNote"
              maxlength="300"
              placeholder="Requirement of BHL"
            />
          </mat-form-field>
        </div>
      </div>

      <div class="card">
        <h2>Origin and ownership</h2>
        <div class="form-grid">
          <mat-form-field appearance="outline">
            <mat-label>Lead source</mat-label>
            <mat-select formControlName="leadSourceId">
              @for (s of options().sources; track s.id) {
                <mat-option [value]="s.id">{{ s.name }}</mat-option>
              }
            </mat-select>
          </mat-form-field>
          <mat-form-field appearance="outline">
            <mat-label>Lead date</mat-label>
            <input
              matInput
              type="date"
              formControlName="leadDate"
              [max]="today"
            />
            <mat-hint>The day the enquiry came in</mat-hint>
          </mat-form-field>
          @if (showMore()) {
            <mat-form-field appearance="outline">
              <mat-label>Campaign</mat-label>
              <mat-select formControlName="campaignId">
                <mat-option [value]="null">—</mat-option>
                @for (c of options().campaigns; track c.id) {
                  <mat-option [value]="c.id">{{ c.name }}</mat-option>
                }
              </mat-select>
            </mat-form-field>
          }
          @if (!leadId() && (showMore() || options().branches.length > 1)) {
            <mat-form-field appearance="outline">
              <mat-label>Branch</mat-label>
              <mat-select formControlName="branchId">
                @for (b of options().branches; track b.id) {
                  <mat-option [value]="b.id">{{ b.name }}</mat-option>
                }
              </mat-select>
            </mat-form-field>
          }
          @if (canAssign) {
            <mat-form-field appearance="outline">
              <mat-label>Assigned to</mat-label>
              <mat-select formControlName="assignedToEmployeeId">
                <mat-option [value]="null">{{
                  leadId() ? 'Keep as is' : 'Unassigned'
                }}</mat-option>
                @for (e of options().employees; track e.id) {
                  <mat-option [value]="e.id">{{ employeeLabel(e) }}</mat-option>
                }
              </mat-select>
              <mat-hint>Lightest load is marked</mat-hint>
            </mat-form-field>
          }
        </div>
        @if (!leadId() && showMore()) {
          <button
            mat-button
            type="button"
            style="margin-top: 0.75rem"
            (click)="useMyLocation()"
          >
            {{
              located()
                ? 'Location saved with the lead'
                : 'Save my current location with the lead'
            }}
          </button>
        }
      </div>

      <button mat-button type="button" (click)="showMore.set(!showMore())">
        {{
          showMore()
            ? 'Fewer details'
            : 'More details (firm, brand, quantity, campaign ...)'
        }}
      </button>

      <div class="form-actions">
        <a mat-button routerLink="..">Cancel</a>
        <button
          mat-flat-button
          type="submit"
          [disabled]="saving() || form.invalid"
        >
          {{ leadId() ? 'Save changes' : 'Capture lead' }}
        </button>
      </div>
    </form>
  `,
})
export class LeadFormPage implements OnInit {
  private readonly api = inject(ApiClient);
  private readonly router = inject(Router);
  private readonly snack = inject(MatSnackBar);
  private readonly dialog = inject(MatDialog);
  /** Route parameter `leadId` (edit); absent when capturing a new lead. */
  readonly leadId = input<number | undefined, string | number | undefined>(
    undefined,
    { transform: (v) => (v === undefined ? undefined : Number(v)) },
  );
  protected readonly options = toSignal(inject(PresalesLookups).options(), {
    initialValue: NO_PRESALES_OPTIONS,
  });
  protected readonly loading = signal(false);
  protected readonly saving = signal(false);
  protected readonly located = signal(false);
  /** Only someone who may assign leads picks the owner; a salesperson's own lead is theirs. */
  protected readonly canAssign =
    inject(AuthStore).hasPermission(PRE_LEAD_ASSIGN);
  private readonly workload = signal<Map<number, LeadWorkloadItem>>(new Map());
  /** The quick form shows what a lead needs; the rest opens with "More details" (and when a lead already has it). */
  protected readonly showMore = signal(false);
  protected readonly today = new Date().toISOString().slice(0, 10);
  protected readonly duplicates = signal<DuplicateMatch[]>([]);
  /** The existing customer this enquiry is from, if one was picked (the lead is then linked to them). */
  protected readonly linkedCustomer = signal<string | null>(null);
  protected readonly customerOptions = signal<LeadCustomerOption[]>([]);
  protected readonly customerSearch = new FormControl('', {
    nonNullable: true,
  });
  private rowVersion = '';
  private coords: { latitude: number; longitude: number } | null = null;

  protected readonly form = new FormGroup({
    prospectName: new FormControl('', {
      nonNullable: true,
      validators: [Validators.required, Validators.maxLength(120)],
    }),
    companyName: new FormControl<string | null>(null),
    phone: new FormControl('', {
      nonNullable: true,
      validators: [Validators.required, Validators.pattern(PHONE)],
    }),
    alternatePhone: new FormControl<string | null>(
      null,
      Validators.pattern(PHONE),
    ),
    email: new FormControl<string | null>(null, Validators.email),
    locationText: new FormControl<string | null>(null),
    districtId: new FormControl<number | null>(null),
    principalId: new FormControl<number | null>(null),
    interestedModelId: new FormControl<number | null>(null),
    quantity: new FormControl<number | null>(null, [
      Validators.min(1),
      Validators.max(999),
    ]),
    applicationLookupId: new FormControl<number | null>(null),
    expectedPurchaseMonth: new FormControl<string | null>(null),
    expectedPurchaseNote: new FormControl<string | null>(null),
    requirementNote: new FormControl<string | null>(null),
    leadDate: new FormControl<string | null>(null),
    customerId: new FormControl<number | null>(null),
    leadSourceId: new FormControl<number | null>(null, Validators.required),
    campaignId: new FormControl<number | null>(null),
    branchId: new FormControl<number | null>(null),
    assignedToEmployeeId: new FormControl<number | null>(null),
  });
  private readonly principal = toSignal(
    this.form.controls.principalId.valueChanges,
    {
      initialValue: null,
    },
  );
  /** Models of the chosen brand (all of them until a brand is chosen). */
  protected readonly models = computed(() => {
    const brand = this.principal();
    const all = this.options().models;
    return brand === null ? all : all.filter((m) => m.principalId === brand);
  });
  /** What is typed in the model box; the chosen model is kept in the form as `interestedModelId`. */
  protected readonly modelText = new FormControl('', { nonNullable: true });
  private readonly modelTerm = signal('');
  private readonly modelId = toSignal(
    this.form.controls.interestedModelId.valueChanges,
    { initialValue: null },
  );
  /** The models whose name contains every word typed. */
  protected readonly filteredModels = computed(() => {
    const words = this.modelTerm().toLowerCase().split(/\s+/).filter(Boolean);
    return this.models().filter((m) => {
      const name = m.name.toLowerCase();
      return words.every((w) => name.includes(w));
    });
  });

  constructor() {
    this.customerSearch.valueChanges
      .pipe(
        filter((v) => typeof v === 'string' && v.trim().length >= 2),
        debounceTime(250),
        distinctUntilChanged(),
        switchMap((search) =>
          this.api.call(listLeadCustomers, { search: search.trim() }),
        ),
        takeUntilDestroyed(),
      )
      .subscribe((options) => this.customerOptions.set(options));
    // Show the chosen model's name in the box (when a lead is loaded, or a brand change keeps the model).
    effect(() => {
      const id = this.modelId();
      const model = this.options().models.find((m) => m.id === id);
      if (model && this.modelText.value !== model.name) {
        this.modelText.setValue(model.name, { emitEvent: false });
      }
    });
  }

  /** Link the lead to an existing customer and fill in what we already know about them. */
  protected pickCustomer(c: LeadCustomerOption): void {
    this.form.patchValue({
      customerId: c.id,
      prospectName: c.name,
      phone: c.phone ?? this.form.controls.phone.value,
      email: c.email ?? this.form.controls.email.value,
    });
    this.linkedCustomer.set(`${c.name} (${c.code})`);
    this.customerSearch.setValue('', { emitEvent: false });
    this.customerOptions.set([]);
    this.duplicates.set([]);
  }

  protected unlinkCustomer(): void {
    this.form.controls.customerId.setValue(null);
    this.linkedCustomer.set(null);
  }

  protected onModelInput(): void {
    this.modelTerm.set(this.modelText.value);
    // Typing again unchooses the model until one is picked from the list.
    this.form.controls.interestedModelId.setValue(null);
  }

  protected pickModel(id: number): void {
    this.form.controls.interestedModelId.setValue(id);
    this.modelText.setValue(this.modelLabel(id), { emitEvent: false });
    this.modelTerm.set('');
  }

  /** The box shows a model's name, not its id (the autocomplete hands us the id of the picked option). */
  protected readonly modelLabel = (value: unknown): string =>
    this.options().models.find((m) => m.id === value)?.name ??
    (typeof value === 'string' ? value : '');

  /** Leaving the box: show the chosen model's name, or nothing when none is chosen. */
  protected syncModelText(): void {
    const model = this.options().models.find(
      (m) => m.id === this.form.controls.interestedModelId.value,
    );
    this.modelText.setValue(model?.name ?? '', { emitEvent: false });
    this.modelTerm.set('');
  }

  /** "Asha Das · 12 open", with the lightest load marked, once the workload has arrived. */
  protected employeeLabel(e: { id: number; name: string }): string {
    const w = this.workload().get(e.id);
    return w
      ? `${e.name} · ${w.openLeads} open${w.isLightest ? ' · lightest' : ''}`
      : e.name;
  }

  ngOnInit(): void {
    if (this.canAssign) {
      this.api
        .call(listLeadAssignmentWorkload, {})
        .subscribe((people) =>
          this.workload.set(new Map(people.map((p) => [p.employeeId, p]))),
        );
    }
    const id = this.leadId();
    if (id === undefined) {
      const branches = this.options().branches;
      if (branches.length === 1)
        this.form.patchValue({ branchId: branches[0].id });
      return;
    }
    this.loading.set(true);
    this.api.call(getLead, { leadId: id }).subscribe({
      next: (lead) => {
        this.rowVersion = lead.rowVersion;
        this.showMore.set(
          !!(
            lead.companyName ||
            lead.alternatePhone ||
            lead.email ||
            lead.districtId ||
            lead.principalId ||
            lead.quantity ||
            lead.applicationLookupId ||
            lead.campaignId ||
            lead.expectedPurchaseNote
          ),
        );
        if (lead.customerId) {
          this.linkedCustomer.set(lead.customerName ?? 'Customer');
        }
        this.form.patchValue({
          ...lead,
          expectedPurchaseMonth:
            lead.expectedPurchaseMonth?.slice(0, 7) ?? null,
        });
        this.loading.set(false);
      },
      error: () => this.loading.set(false),
    });
  }

  protected checkDuplicates(): void {
    const phone = this.form.controls.phone;
    // An existing customer's own number is expected; nothing to warn about.
    if (phone.invalid || !phone.value || this.form.controls.customerId.value)
      return;
    this.api
      .call(findLeadDuplicates, {
        phone: phone.value,
        excludeLeadId: this.leadId() ?? null,
      })
      .subscribe((matches) => this.duplicates.set(matches));
  }

  protected useMyLocation(): void {
    currentFix().subscribe({
      next: (fix) => {
        this.coords = { latitude: fix.latitude, longitude: fix.longitude };
        this.located.set(true);
      },
      error: (e: Error) => this.snack.open(e.message, 'OK', { duration: 6000 }),
    });
  }

  protected save(allowDuplicate = false): void {
    if (this.form.invalid) return;
    const v = this.form.getRawValue();
    const body: LeadCreate = {
      prospectName: v.prospectName,
      companyName: v.companyName || null,
      phone: v.phone,
      alternatePhone: v.alternatePhone || null,
      email: v.email || null,
      locationText: v.locationText || null,
      districtId: v.districtId,
      principalId: v.principalId,
      interestedModelId: v.interestedModelId,
      quantity: v.quantity,
      applicationLookupId: v.applicationLookupId,
      expectedPurchaseMonth: v.expectedPurchaseMonth
        ? `${v.expectedPurchaseMonth}-01`
        : null,
      expectedPurchaseNote: v.expectedPurchaseNote || null,
      requirementNote: v.requirementNote || null,
      leadDate: v.leadDate || null,
      customerId: v.customerId,
      leadSourceId: v.leadSourceId as number,
      campaignId: v.campaignId,
      branchId: v.branchId,
      assignedToEmployeeId: v.assignedToEmployeeId,
      capturedLatitude: this.coords?.latitude ?? null,
      capturedLongitude: this.coords?.longitude ?? null,
      allowDuplicate,
    };
    this.saving.set(true);
    const id = this.leadId();
    const request = id
      ? this.api.call(
          updateLead,
          { leadId: id, body },
          withRowVersion(this.rowVersion),
        )
      : this.api.call(createLead, { body }, withoutErrorToast());
    request.subscribe({
      next: (lead) => {
        this.saving.set(false);
        this.snack.open(`Lead ${lead.leadNo} saved`, 'OK', { duration: 4000 });
        void this.router.navigate(['/presales/leads', lead.id]);
      },
      error: (error: { status?: number; error?: { detail?: string } }) => {
        this.saving.set(false);
        const duplicate =
          error.status === 409 &&
          !id &&
          error.error?.detail?.includes('phone number');
        if (!duplicate && !id) {
          this.snack.open(
            error.error?.detail ?? 'The lead could not be saved.',
            'OK',
            {
              duration: 8000,
            },
          );
        }
        if (duplicate) {
          confirmAction(this.dialog, {
            title: 'Same phone number',
            message:
              error.error?.detail ?? 'An open lead has this phone number.',
            confirmText: 'Save anyway',
          }).subscribe((yes) => yes && this.save(true));
        }
      },
    });
  }
}
