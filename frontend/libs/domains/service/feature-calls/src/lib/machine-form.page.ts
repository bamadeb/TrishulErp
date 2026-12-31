import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  signal,
  untracked,
} from '@angular/core';
import { takeUntilDestroyed, toSignal } from '@angular/core/rxjs-interop';
import {
  AbstractControl,
  FormControl,
  NonNullableFormBuilder,
  ReactiveFormsModule,
  ValidationErrors,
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
  MatPrefix,
  MatSuffix,
} from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { Router, RouterLink } from '@angular/router';
import {
  EMPTY,
  Observable,
  catchError,
  debounceTime,
  distinctUntilChanged,
  filter,
  finalize,
  of,
  switchMap,
} from 'rxjs';
import { DatePipe } from '@angular/common';
import {
  ApiClient,
  CustomerSiteOut,
  MachineOwnershipHistoryItem,
  MachineSiteHistoryItem,
  listCustomerSites,
  listMachineOwnershipHistory,
  listMachineSiteHistory,
} from '@trishul/core-api';
import { AuthStore } from '@trishul/core-auth';
import { mapsUrl, openCustomerSiteDialog } from '@trishul/shared-data-access';
import {
  CustomerListItem,
  MACHINE_ADD_PERMISSIONS,
  MACHINE_COVER_PERMISSIONS,
  MACHINE_MANAGE_PERMISSION,
  MACHINE_STATUSES,
  MachineApi,
  MachineDetail,
  MachineStatus,
  ServiceCallApi,
  SCHEDULE_VIEW_PERMISSIONS,
  WARRANTY_TYPES,
  WarrantyType,
} from '@trishul/service-data-access';
import { PageHeader, StatusBadge, StatusSeverity } from '@trishul/shared-ui';
import { MachineActions } from './machine-actions';
import { MachineCoverPanel } from './machine-cover.panel';
import { MachineMaintenancePanel } from './machine-maintenance.panel';
import { planEndDate } from './plan-end-date';
import { PlannedServicePanel } from './planned-service.panel';

type CustomerChoice = Pick<CustomerListItem, 'id' | 'name' | 'code'>;
type CustomerValue = CustomerChoice | string;

const ACTIVE_SEVERITY: Record<string, StatusSeverity> = {
  Active: 'success',
  Inactive: 'neutral',
};

function customerLabel(c: CustomerChoice): string {
  return [c.code, c.name].filter(Boolean).join(' · ');
}

/** The owner must be picked from the customer list, not just typed. */
function pickedCustomer(control: AbstractControl): ValidationErrors | null {
  const v = control.value;
  if (!v) return { required: true };
  return typeof v === 'string' ? { notPicked: true } : null;
}

/** The API refuses a warranty that ends before it starts; this shows it on the field first. */
function endsAfterStart(control: AbstractControl): ValidationErrors | null {
  const start = control.parent?.get('warrantyStartDate')?.value;
  return start && control.value && control.value < start
    ? { beforeStart: true }
    : null;
}

function text(value: string | null): string | null {
  return value?.trim() || null;
}

/** Add a machine (/service/machines/new) or view and edit one (/service/machines/:machineId). */
@Component({
  selector: 'trishul-machine-form-page',
  imports: [
    ReactiveFormsModule,
    RouterLink,
    MatFormField,
    MatLabel,
    MatHint,
    MatError,
    MatPrefix,
    MatSuffix,
    MatInput,
    MatSelect,
    MatOption,
    MatAutocomplete,
    MatAutocompleteTrigger,
    MatButton,
    MatIcon,
    MatProgressBar,
    PageHeader,
    StatusBadge,
    DatePipe,
    MachineCoverPanel,
    MachineMaintenancePanel,
    PlannedServicePanel,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './machine-form.page.html',
  styleUrl: './machine-form.page.scss',
})
export class MachineFormPage {
  private readonly api = inject(MachineApi);
  private readonly callApi = inject(ServiceCallApi);
  private readonly actions = inject(MachineActions);
  private readonly router = inject(Router);
  private readonly fb = inject(NonNullableFormBuilder);
  private readonly auth = inject(AuthStore);
  private readonly client = inject(ApiClient);
  private readonly dialog = inject(MatDialog);

  readonly machineId = input<string>();

  protected readonly isNew = computed(() => !this.machineId());
  /** Adding a machine and changing an existing one are separate permissions. */
  protected readonly canManage = computed(() =>
    this.isNew()
      ? this.auth.hasAnyPermission(MACHINE_ADD_PERMISSIONS)
      : this.auth.hasPermission(MACHINE_MANAGE_PERMISSION),
  );
  protected readonly canSeeSchedule = this.auth.hasAnyPermission(
    SCHEDULE_VIEW_PERMISSIONS,
  );
  protected readonly canSeeCover = this.auth.hasAnyPermission(
    MACHINE_COVER_PERMISSIONS,
  );
  protected readonly machine = signal<MachineDetail | null>(null);
  protected readonly loading = signal(false);
  protected readonly saving = signal(false);
  protected readonly activeSeverity = ACTIVE_SEVERITY;
  protected readonly statuses = MACHINE_STATUSES;
  protected readonly warrantyTypes = WARRANTY_TYPES;
  protected readonly customerLabel = customerLabel;
  protected readonly maps = mapsUrl;
  /** Sites of the picked owner; null while none is picked or they are loading. */
  protected readonly sites = signal<CustomerSiteOut[] | null>(null);
  protected readonly siteHistory = signal<MachineSiteHistoryItem[]>([]);
  /** Changes of owner, latest first; the last one is the first owner recorded. */
  protected readonly ownershipHistory = signal<MachineOwnershipHistoryItem[]>(
    [],
  );
  protected readonly pickedSite = computed(() => {
    this.siteValue();
    return (
      this.sites()?.find(
        (s) => s.id === this.form.controls.customerSiteId.value,
      ) ?? null
    );
  });
  private readonly siteValue = signal<number | null>(null);

  private readonly options = toSignal(
    this.api.formOptions().pipe(catchError(() => of(null))),
    { initialValue: null },
  );
  protected readonly models = computed(() => this.options()?.models ?? []);
  protected readonly engineers = computed(
    () => this.options()?.engineers ?? [],
  );
  protected readonly financers = computed(
    () => this.options()?.financers ?? [],
  );
  /** The machine's engineer when not on offer (another branch, or no longer a service engineer). */
  protected readonly missingEngineer = computed(() => {
    const m = this.machine();
    if (!m?.engineerEmployeeId) return null;
    return this.engineers().some((e) => e.id === m.engineerEmployeeId)
      ? null
      : {
          id: m.engineerEmployeeId,
          name: m.engineerName ?? `#${m.engineerEmployeeId}`,
        };
  });

  protected readonly form = this.fb.group({
    serialNumber: this.fb.control('', [
      Validators.required,
      Validators.maxLength(40),
    ]),
    modelId: new FormControl<number | null>(null, Validators.required),
    customer: new FormControl<CustomerValue>('', {
      nonNullable: true,
      validators: pickedCustomer,
    }),
    status: this.fb.control<MachineStatus>('Sold'),
    engineNumber: new FormControl<string | null>(
      null,
      Validators.maxLength(40),
    ),
    registrationNumber: new FormControl<string | null>(
      null,
      Validators.maxLength(20),
    ),
    yearOfManufacture: new FormControl<number | null>(null, [
      Validators.min(1950),
      Validators.max(2100),
    ]),
    saleDate: new FormControl<string | null>(null),
    commissioningDate: new FormControl<string | null>(null),
    warrantyStartDate: new FormControl<string | null>(null),
    warrantyEndDate: new FormControl<string | null>(null, endsAfterStart),
    warrantyHoursLimit: new FormControl<number | null>(null, [
      Validators.min(1),
      Validators.max(1_000_000),
      Validators.pattern(/^\d+$/),
    ]),
    warrantyType: new FormControl<WarrantyType | null>(null),
    oemRegisteredProductId: new FormControl<string | null>(
      null,
      Validators.maxLength(40),
    ),
    engineerEmployeeId: new FormControl<number | null>(null),
    customerSiteId: new FormControl<number | null>(null),
    siteMoveReason: new FormControl<string | null>(
      null,
      Validators.maxLength(200),
    ),
  });

  protected readonly customerOptions = toSignal(
    this.form.controls.customer.valueChanges.pipe(
      filter((v): v is string => typeof v === 'string'),
      debounceTime(250),
      distinctUntilChanged(),
      switchMap((term): Observable<CustomerListItem[]> =>
        term.trim().length < 2
          ? of<CustomerListItem[]>([])
          : this.callApi.customers(term).pipe(catchError(() => of([]))),
      ),
    ),
    { initialValue: [] as CustomerListItem[] },
  );

  constructor() {
    if (!this.canManage()) this.form.disable();
    // A new owner: load their sites, and the machine is at none of them until one is picked.
    this.form.controls.customer.valueChanges
      .pipe(takeUntilDestroyed())
      .subscribe((v) => {
        const id = v && typeof v !== 'string' ? v.id : null;
        if (id !== this.loadedSitesFor) {
          this.form.controls.customerSiteId.setValue(null);
          this.loadSites(id);
        }
      });
    this.form.controls.warrantyStartDate.valueChanges
      .pipe(takeUntilDestroyed())
      .subscribe(() =>
        this.form.controls.warrantyEndDate.updateValueAndValidity(),
      );
    this.form.controls.customerSiteId.valueChanges
      .pipe(takeUntilDestroyed())
      .subscribe((v) => this.siteValue.set(v));
    effect(() => {
      const id = this.machineId();
      untracked(() => (id ? this.load(Number(id)) : this.startNew()));
    });
  }

  protected readonly customerText = (v: CustomerValue | null): string =>
    !v ? '' : typeof v === 'string' ? v : customerLabel(v);

  protected save(): void {
    this.form.markAllAsTouched();
    if (this.form.invalid || this.saving()) return;
    const v = this.form.getRawValue();
    const customer = v.customer as CustomerChoice; // validator guarantees an object
    const body = {
      serialNumber: v.serialNumber.trim(),
      modelId: v.modelId as number,
      customerId: customer.id,
      status: v.status,
      engineNumber: text(v.engineNumber),
      registrationNumber: text(v.registrationNumber),
      yearOfManufacture: v.yearOfManufacture || null,
      saleDate: v.saleDate || null,
      commissioningDate: v.commissioningDate || null,
      warrantyStartDate: v.warrantyStartDate || null,
      warrantyEndDate: v.warrantyEndDate || null,
      warrantyHoursLimit: v.warrantyHoursLimit || null,
      warrantyType: v.warrantyType,
      oemRegisteredProductId: text(v.oemRegisteredProductId),
      engineerEmployeeId: v.engineerEmployeeId,
      // Only a change of site is sent, so an untouched one is not recorded as a move.
      ...(this.isNew() || this.form.controls.customerSiteId.dirty
        ? {
            customerSiteId: v.customerSiteId,
            siteMoveReason: text(v.siteMoveReason),
          }
        : {}),
    };
    this.saving.set(true);
    const current = this.machine();
    const request = current
      ? this.api.update(current.id, current.rowVersion, body)
      : this.api.create(body);
    request
      .pipe(
        finalize(() => this.saving.set(false)),
        catchError(() => EMPTY), // the error toast has been shown
      )
      .subscribe((saved) => {
        this.actions.notify(
          current ? 'Changes saved' : `${saved.serialNumber} added`,
        );
        if (current) this.show(saved);
        else void this.router.navigate(['/service/machines', saved.id]);
      });
  }

  /** Why the model's warranty cannot be used yet, or null when it can. */
  protected noModelWarranty(): string | null {
    const v = this.form.getRawValue();
    if (v.modelId === null) return 'Choose the model first.';
    if (!this.chosenModel()?.defaultWarrantyMonths)
      return 'This model has no standard warranty yet. It is set under Machine models.';
    if (!v.warrantyStartDate && !v.commissioningDate && !v.saleDate)
      return 'Enter the commissioning or sale date first.';
    return null;
  }

  protected modelWarranty(): string {
    const model = this.chosenModel();
    const hours = model?.defaultWarrantyHours;
    return `${model?.defaultWarrantyMonths} months${hours ? ` or ${hours} hours` : ''}`;
  }

  /** Fills only the empty warranty fields; the form still has to be saved. */
  protected useModelWarranty(): void {
    const months = this.chosenModel()?.defaultWarrantyMonths;
    const v = this.form.getRawValue();
    const start = v.warrantyStartDate || v.commissioningDate || v.saleDate;
    if (!months || !start) return;
    this.form.patchValue({
      warrantyStartDate: start,
      warrantyEndDate: planEndDate(start, months),
      warrantyHoursLimit:
        v.warrantyHoursLimit ||
        this.chosenModel()?.defaultWarrantyHours ||
        null,
      warrantyType: v.warrantyType ?? 'Standard',
    });
    this.form.markAsDirty();
  }

  private chosenModel() {
    const id = this.form.controls.modelId.value;
    return this.models().find((m) => m.id === id);
  }

  protected siteChanged(): boolean {
    const m = this.machine();
    return (
      !!m &&
      this.form.controls.customerSiteId.value !== (m.customerSiteId ?? null)
    );
  }

  protected addSite(): void {
    const customer = this.form.controls.customer.value;
    if (!customer || typeof customer === 'string') return;
    openCustomerSiteDialog(this.dialog, {
      customerId: customer.id,
      customerName: customer.name,
    }).subscribe((site) => {
      if (!site) return;
      this.sites.update((list) => [...(list ?? []), site]);
      this.form.controls.customerSiteId.setValue(site.id);
      this.form.controls.customerSiteId.markAsDirty();
    });
  }

  protected deactivate(): void {
    const m = this.machine();
    if (m)
      this.actions.deactivate(m).subscribe((updated) => this.show(updated));
  }

  protected activate(): void {
    const m = this.machine();
    if (m) this.actions.activate(m).subscribe((updated) => this.show(updated));
  }

  private startNew(): void {
    this.machine.set(null);
    this.form.reset({
      serialNumber: '',
      modelId: null,
      customer: '',
      status: 'Sold',
      engineNumber: null,
      registrationNumber: null,
      yearOfManufacture: null,
      saleDate: null,
      commissioningDate: null,
      warrantyStartDate: null,
      warrantyEndDate: null,
      warrantyHoursLimit: null,
      warrantyType: null,
      oemRegisteredProductId: null,
      engineerEmployeeId: null,
      customerSiteId: null,
      siteMoveReason: null,
    });
    this.siteHistory.set([]);
    this.ownershipHistory.set([]);
    this.form.markAsPristine();
  }

  private loadedSitesFor: number | null = null;

  private loadSites(customerId: number | null): void {
    this.loadedSitesFor = customerId;
    this.sites.set(null);
    if (customerId === null) return;
    this.client
      .call(listCustomerSites, { customerId })
      .pipe(catchError(() => of([] as CustomerSiteOut[])))
      .subscribe((rows) => {
        if (this.loadedSitesFor === customerId) this.sites.set(rows);
      });
  }

  private loadHistory(machineId: number): void {
    this.client
      .call(listMachineSiteHistory, { machineId })
      .pipe(catchError(() => of([] as MachineSiteHistoryItem[])))
      .subscribe((rows) => this.siteHistory.set(rows));
    this.client
      .call(listMachineOwnershipHistory, { machineId })
      .pipe(catchError(() => of([] as MachineOwnershipHistoryItem[])))
      .subscribe((rows) => this.ownershipHistory.set(rows));
  }

  private load(id: number): void {
    this.loading.set(true);
    this.api
      .get(id)
      .pipe(
        finalize(() => this.loading.set(false)),
        catchError(() => {
          void this.router.navigate(['/service/machines']);
          return EMPTY;
        }),
      )
      .subscribe((machine) => this.show(machine));
  }

  private show(machine: MachineDetail): void {
    this.machine.set(machine);
    this.form.reset({
      serialNumber: machine.serialNumber,
      modelId: machine.modelId,
      // An existing machine not yet linked shows an empty owner, which must be picked before saving.
      customer:
        machine.customerId !== null
          ? {
              id: machine.customerId,
              code: machine.customerCode ?? '',
              name: machine.customerName ?? '',
            }
          : '',
      status: machine.status,
      engineNumber: machine.engineNumber,
      registrationNumber: machine.registrationNumber,
      yearOfManufacture: machine.yearOfManufacture,
      saleDate: machine.saleDate,
      commissioningDate: machine.commissioningDate,
      warrantyStartDate: machine.warrantyStartDate,
      warrantyEndDate: machine.warrantyEndDate,
      warrantyHoursLimit: machine.warrantyHoursLimit,
      warrantyType: machine.warrantyType,
      oemRegisteredProductId: machine.oemRegisteredProductId,
      engineerEmployeeId: machine.engineerEmployeeId ?? null,
      customerSiteId: machine.customerSiteId ?? null,
      siteMoveReason: null,
    });
    this.siteValue.set(machine.customerSiteId ?? null);
    this.loadHistory(machine.id);
    if (!this.canManage()) this.form.disable();
    this.form.markAsPristine();
  }
}
