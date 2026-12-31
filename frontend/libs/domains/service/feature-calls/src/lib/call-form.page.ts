import { DatePipe } from '@angular/common';
import { MatOptgroup } from '@angular/material/core';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  signal,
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
import { MatCheckbox } from '@angular/material/checkbox';
import { MatDialog } from '@angular/material/dialog';
import {
  MatError,
  MatFormField,
  MatHint,
  MatLabel,
  MatPrefix,
} from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatSnackBar } from '@angular/material/snack-bar';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import {
  EMPTY,
  Observable,
  catchError,
  debounceTime,
  distinctUntilChanged,
  filter,
  finalize,
  map,
  of,
  startWith,
  switchMap,
} from 'rxjs';
import {
  CALL_PRIORITIES,
  CallPriority,
  CustomerListItem,
  MACHINE_ADD_PERMISSIONS,
  MachineUnitOption,
  PlannedServiceCallDraft,
  SERVICE_CALL_CREATE_PERMISSION,
  ScheduleApi,
  ServiceCallApi,
  plannedServiceName,
} from '@trishul/service-data-access';
import {
  ApiClient,
  CustomerSiteOut,
  listCustomerSites,
} from '@trishul/core-api';
import { AuthStore, BranchGroupsPipe } from '@trishul/core-auth';
import { openCustomerSiteDialog } from '@trishul/shared-data-access';
import { PageHeader } from '@trishul/shared-ui';
import { AscBadge } from './asc-badge';

type CustomerChoice = Pick<CustomerListItem, 'id' | 'name' | 'code'>;
type CustomerValue = CustomerChoice | string;

const PHONE = /^[0-9+\-() ]{6,15}$/;

function customerLabel(c: CustomerChoice): string {
  return [c.code, c.name].filter(Boolean).join(' · ');
}

function machineLabel(m: MachineUnitOption): string {
  return [m.serialNumber, m.modelName].filter(Boolean).join(' · ');
}

/** A customer must be picked from the list, not just typed. */
function pickedCustomer(control: AbstractControl): ValidationErrors | null {
  return typeof control.value === 'string' ? { notPicked: true } : null;
}

/**
 * Log a new service call (/service/calls/new). With ?plannedService=<id> it is the call of a planned service:
 * filled in from the schedule, for that machine only.
 */
@Component({
  selector: 'trishul-call-form-page',
  imports: [
    DatePipe,
    BranchGroupsPipe,
    MatOptgroup,
    ReactiveFormsModule,
    RouterLink,
    MatFormField,
    MatLabel,
    MatError,
    MatHint,
    MatPrefix,
    MatInput,
    MatSelect,
    MatOption,
    MatAutocomplete,
    MatAutocompleteTrigger,
    MatCheckbox,
    MatButton,
    MatIcon,
    MatProgressBar,
    PageHeader,
    AscBadge,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './call-form.page.html',
  styleUrl: './call-form.page.scss',
})
export class CallFormPage {
  private readonly api = inject(ServiceCallApi);
  private readonly router = inject(Router);
  private readonly fb = inject(NonNullableFormBuilder);
  private readonly snackBar = inject(MatSnackBar);
  private readonly auth = inject(AuthStore);
  private readonly client = inject(ApiClient);
  private readonly dialog = inject(MatDialog);
  private readonly schedule = inject(ScheduleApi);

  /** The planned service this call is for; null for a normal call. */
  protected readonly plannedServiceId =
    Number(
      inject(ActivatedRoute).snapshot.queryParamMap.get('plannedService'),
    ) || null;
  protected readonly backTo = this.plannedServiceId
    ? '/service/planned-services'
    : '/service/calls';
  protected readonly draft = signal<PlannedServiceCallDraft | null>(null);
  protected readonly loadingDraft = signal(false);
  protected readonly plannedServiceName = plannedServiceName;
  protected readonly today = new Date().toLocaleDateString('en-CA');

  protected readonly canCreate = this.auth.hasPermission(
    SERVICE_CALL_CREATE_PERMISSION,
  );
  protected readonly priorities = CALL_PRIORITIES;
  protected readonly branches = computed(
    () => this.auth.user()?.branches ?? [],
  );
  protected readonly principals = computed(
    () => this.auth.user()?.principals ?? [],
  );
  protected readonly customerLabel = customerLabel;
  protected readonly machineLabel = machineLabel;
  protected readonly canAddMachine = this.auth.hasAnyPermission(
    MACHINE_ADD_PERMISSIONS,
  );

  protected readonly callTypes = toSignal(
    this.api.lookups('CALL_TYPE').pipe(catchError(() => of([]))),
    { initialValue: [] },
  );
  protected readonly callSources = toSignal(
    this.api.lookups('CALL_SOURCE').pipe(catchError(() => of([]))),
    { initialValue: [] },
  );

  protected readonly form = this.fb.group({
    principalId: new FormControl<number | null>(this.auth.principalId(), {
      validators: Validators.required,
    }),
    branchId: new FormControl<number | null>(this.auth.branchId(), {
      validators: Validators.required,
    }),
    customer: new FormControl<CustomerValue>('', {
      nonNullable: true,
      validators: pickedCustomer,
    }),
    // One of the picked customer's registered (active) machines; disabled until a customer is picked.
    machineUnitId: new FormControl<number | null>({
      value: null,
      disabled: true,
    }),
    // A site of the picked customer: filled from the machine's site, can be changed or added.
    customerSiteId: new FormControl<number | null>({
      value: null,
      disabled: true,
    }),
    callTypeLookupId: new FormControl<number | null>(null, Validators.required),
    callSourceLookupId: new FormControl<number | null>(
      null,
      Validators.required,
    ),
    priority: this.fb.control<CallPriority>('Normal'),
    callerName: new FormControl<string | null>(null),
    callerPhone: this.fb.control('', [
      Validators.required,
      Validators.pattern(PHONE),
    ]),
    complaintDescription: this.fb.control('', [
      Validators.required,
      Validators.maxLength(2000),
    ]),
    isMachineDown: this.fb.control(false),
    visitDate: new FormControl<string | null>(null),
  });

  protected readonly isSaving = signal(false);

  protected readonly customerOptions = toSignal(
    this.form.controls.customer.valueChanges.pipe(
      filter((v): v is string => typeof v === 'string'),
      debounceTime(250),
      distinctUntilChanged(),
      switchMap((term): Observable<CustomerListItem[]> =>
        term.trim().length < 2
          ? of<CustomerListItem[]>([])
          : this.api.customers(term).pipe(catchError(() => of([]))),
      ),
    ),
    { initialValue: [] as CustomerListItem[] },
  );

  /** The picked customer's id, or null while the customer is still being typed. */
  private readonly customerId$ = this.form.controls.customer.valueChanges.pipe(
    map((v) => (v && typeof v !== 'string' ? v.id : null)),
    distinctUntilChanged(),
  );

  /** The picked customer's active machines (null while loading). */
  protected readonly machineOptions = toSignal(
    this.customerId$.pipe(
      switchMap((customerId): Observable<MachineUnitOption[] | null> =>
        customerId === null
          ? of([])
          : this.api.machineOptions('', customerId).pipe(
              catchError(() => of<MachineUnitOption[]>([])),
              startWith(null),
            ),
      ),
    ),
    { initialValue: [] as MachineUnitOption[] | null },
  );
  protected readonly hasCustomer = signal(false);

  /** The picked customer's sites (null while loading). */
  protected readonly sites = signal<CustomerSiteOut[] | null>([]);

  private readonly machineId = toSignal(
    this.form.controls.machineUnitId.valueChanges,
    { initialValue: null },
  );
  /** The picked machine, for its ASC status. */
  protected readonly selectedMachine = computed(() => {
    const id = this.machineId();
    return id === null
      ? null
      : ((this.machineOptions() ?? []).find((m) => m.id === id) ?? null);
  });

  constructor() {
    if (!this.canCreate) this.form.disable();
    // A machine belongs to one customer: changing the customer clears the machine.
    this.customerId$.pipe(takeUntilDestroyed()).subscribe((customerId) => {
      const machine = this.form.controls.machineUnitId;
      const site = this.form.controls.customerSiteId;
      machine.setValue(null);
      site.setValue(null);
      this.hasCustomer.set(customerId !== null);
      if (customerId !== null && this.canCreate) {
        machine.enable();
        site.enable();
      } else {
        machine.disable();
        site.disable();
      }
      this.loadSites(customerId);
    });
    // The call is for where the picked machine works (when its site is known).
    this.form.controls.machineUnitId.valueChanges
      .pipe(takeUntilDestroyed())
      .subscribe((id) => {
        const m = (this.machineOptions() ?? []).find((o) => o.id === id);
        if (m?.customerSiteId)
          this.form.controls.customerSiteId.setValue(m.customerSiteId);
      });
    if (this.plannedServiceId && this.canCreate)
      this.loadDraft(this.plannedServiceId);
  }

  private loadDraft(serviceId: number): void {
    this.loadingDraft.set(true);
    this.schedule
      .callDraft(serviceId)
      .pipe(
        finalize(() => this.loadingDraft.set(false)),
        catchError(() => {
          // The error toast has said why (already has a call, ASC over, ...).
          void this.router.navigateByUrl(this.backTo);
          return EMPTY;
        }),
      )
      .subscribe((draft) => {
        const c = this.form.controls;
        this.draft.set(draft);
        // The customer first: setting it clears the machine and site.
        c.customer.setValue({
          id: draft.customerId,
          name: draft.customerName,
          code: draft.customerCode,
        });
        this.form.patchValue({
          principalId: draft.principalId,
          branchId: draft.branchId ?? c.branchId.value,
          machineUnitId: draft.machineUnitId,
          customerSiteId: draft.customerSiteId,
          callTypeLookupId: draft.callTypeLookupId,
          callSourceLookupId: draft.callSourceLookupId,
          complaintDescription: draft.complaintDescription,
          callerPhone: draft.callerPhone ?? '',
          visitDate: draft.visitDate,
        });
        for (const fixed of [c.principalId, c.customer, c.machineUnitId])
          fixed.disable();
      });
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
    });
  }

  private loadSites(customerId: number | null): void {
    if (customerId === null) {
      this.sites.set([]);
      return;
    }
    this.sites.set(null);
    this.client
      .call(listCustomerSites, { customerId })
      .pipe(catchError(() => of([] as CustomerSiteOut[])))
      .subscribe((rows) => {
        const current = this.form.controls.customer.value;
        if (current && typeof current !== 'string' && current.id === customerId)
          this.sites.set(rows);
      });
  }

  protected readonly customerText = (v: CustomerValue | null): string =>
    !v ? '' : typeof v === 'string' ? v : customerLabel(v);

  protected save(): void {
    this.form.markAllAsTouched();
    if (this.form.invalid || this.isSaving()) return;
    const v = this.form.getRawValue();
    const customer = v.customer as CustomerChoice; // validator guarantees an object
    const body = {
      customerId: customer.id,
      machineUnitId: v.machineUnitId,
      customerSiteId: v.customerSiteId,
      branchId: v.branchId as number,
      principalId: v.principalId as number,
      callTypeLookupId: v.callTypeLookupId as number,
      callSourceLookupId: v.callSourceLookupId as number,
      priority: v.priority,
      complaintDescription: v.complaintDescription.trim(),
      callerName: v.callerName?.trim() || null,
      callerPhone: v.callerPhone.trim(),
      isMachineDown: v.isMachineDown,
      ...(this.plannedServiceId && {
        plannedServiceId: this.plannedServiceId,
        visitDate: v.visitDate || null,
      }),
    };
    this.isSaving.set(true);
    this.api
      .create(body)
      .pipe(
        finalize(() => this.isSaving.set(false)),
        catchError(() => EMPTY), // the error toast has been shown
      )
      .subscribe((saved) => {
        this.snackBar.open(`Call ${saved.callNo} logged`, 'OK', {
          duration: 5000,
        });
        void this.router.navigateByUrl(this.backTo);
      });
  }
}
