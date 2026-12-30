import { DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  DestroyRef,
  effect,
  inject,
  input,
  NgZone,
  signal,
  untracked,
} from '@angular/core';
import { takeUntilDestroyed, toSignal } from '@angular/core/rxjs-interop';
import {
  AbstractControl,
  AsyncValidatorFn,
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
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatDialog } from '@angular/material/dialog';
import { MatCheckbox } from '@angular/material/checkbox';
import { provideNativeDateAdapter } from '@angular/material/core';
import {
  MatDatepicker,
  MatDatepickerInput,
  MatDatepickerToggle,
} from '@angular/material/datepicker';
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
import { MatSnackBar } from '@angular/material/snack-bar';
import { Router, RouterLink } from '@angular/router';
import {
  EMPTY,
  Observable,
  catchError,
  concatMap,
  debounceTime,
  distinctUntilChanged,
  filter,
  finalize,
  forkJoin,
  from,
  last,
  map,
  of,
  startWith,
  switchMap,
  take,
  tap,
  timer,
} from 'rxjs';
import {
  DesignationChoice,
  EMPLOYEE_MANAGE_PERMISSION,
  EMPLOYEE_TYPES,
  EmployeeDetail,
  EmployeeListItem,
  EmployeeType,
  EmployeesApi,
  HR_STATUSES,
  HrStatus,
} from '@trishul/hr-data-access';
import { AuthStore } from '@trishul/core-auth';
import { APP_CONFIG } from '@trishul/core-config';
import {
  DocumentApi,
  DocumentCategory,
  DocumentOut,
  documentIcon,
} from '@trishul/core-documents';
import { StatusBadge, StatusSeverity } from '@trishul/shared-ui';
import { TrishulValidators } from '@trishul/shared-util';
import { EmployeeActions } from '../employee-actions';
import { EmployeeAssetsPanel } from '../employee-assets.panel';
import { JobDutiesPanel } from '../job-duties.panel';
import { EmployeeHistoryDialog } from '../list/employee-history.dialog';

/** A manager chosen from the picker (not just typed text). */
type ManagerChoice = Pick<
  EmployeeListItem,
  'id' | 'employeeCode' | 'firstName' | 'lastName' | 'designation'
>;
type ManagerValue = ManagerChoice | string;

const NONE = 0; // sentinel for optional number selects (mat-select shows null as blank)
const ACTIVE_SEVERITY: Record<string, StatusSeverity> = {
  Active: 'success',
  Inactive: 'neutral',
};
const STEP_FIELDS: readonly (readonly string[])[] = [
  ['firstName', 'lastName', 'gender', 'dateOfBirth', 'mobile', 'email', 'personalEmail', 'aadhaarNumber', 'panNumber'],
  ['companyId', 'branchId', 'departmentId', 'designationId', 'manager'],
  ['employeeType', 'status', 'dateOfJoining', 'dateOfExit', 'mobilePlatform'],
  ['emergencyPhone'],
];

function orNull(id: number): number | null {
  return id === NONE ? null : id;
}

/** Calendar date from an API date string, without a timezone shift. */
function parseIsoDate(value: string | null): Date | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(value ?? '');
  return match
    ? new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]))
    : null;
}

function formatIsoDate(value: Date | null): string | null {
  if (!value || Number.isNaN(value.getTime())) return null;
  const month = String(value.getMonth() + 1).padStart(2, '0');
  const day = String(value.getDate()).padStart(2, '0');
  return `${value.getFullYear()}-${month}-${day}`;
}

interface PendingDocument {
  key: string;
  file: File;
  category: DocumentCategory;
  previewUrl: string;
}

function formatLimit(bytes: number): string {
  const megabytes = bytes / (1024 * 1024);
  return megabytes >= 1
    ? `${Number.isInteger(megabytes) ? megabytes : megabytes.toFixed(1)} MB`
    : `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

function managerLabel(m: ManagerChoice): string {
  const name = [m.firstName, m.lastName].filter(Boolean).join(' ');
  return [m.employeeCode, name, m.designation].filter(Boolean).join(' · ');
}

/** Empty, or a manager picked from the list (not just typed text). */
function pickedOrEmpty(control: AbstractControl): ValidationErrors | null {
  const value = control.value as ManagerValue;
  return typeof value === 'string' && value.trim() ? { notPicked: true } : null;
}

/** Add an employee (/hr/employees/new) or view and edit one (/hr/employees/:employeeId). */
@Component({
  selector: 'trishul-employee-form-page',
  imports: [
    EmployeeAssetsPanel,
    JobDutiesPanel,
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
    MatIconButton,
    MatCheckbox,
    MatDatepicker,
    MatDatepickerInput,
    MatDatepickerToggle,
    MatIcon,
    MatProgressBar,
    StatusBadge,
    DatePipe,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './employee-form.page.html',
  styleUrl: './employee-form.page.scss',
  providers: [provideNativeDateAdapter()],
})
export class EmployeeFormPage {
  private readonly api = inject(EmployeesApi);
  private readonly actions = inject(EmployeeActions);
  private readonly dialog = inject(MatDialog);
  private readonly router = inject(Router);
  private readonly fb = inject(NonNullableFormBuilder);
  private readonly auth = inject(AuthStore);
  private readonly zone = inject(NgZone);
  private readonly documentsApi = inject(DocumentApi);
  private readonly snackBar = inject(MatSnackBar);
  private readonly appConfig = inject(APP_CONFIG);

  readonly employeeId = input<string>();

  protected readonly isNew = computed(() => !this.employeeId());
  /** The employee's id as a number, for the panels that load more about them. */
  protected readonly employeeNumber = computed(() => Number(this.employeeId()) || 0);
  protected readonly canManage = this.auth.hasPermission(
    EMPLOYEE_MANAGE_PERMISSION,
  );
  /** Same code as the user form's route (USER_MANAGE_PERMISSION in admin-data-access). */
  protected readonly canAddLogin = this.auth.hasPermission('core.user.manage');
  protected readonly employee = signal<EmployeeDetail | null>(null);
  protected readonly loading = signal(false);
  protected readonly saving = signal(false);
  protected readonly activeSeverity = ACTIVE_SEVERITY;
  protected readonly employeeTypes = EMPLOYEE_TYPES;
  protected readonly hrStatuses = HR_STATUSES;
  protected readonly NONE = NONE;
  protected readonly managerLabel = managerLabel;
  protected readonly steps = [
    { label: 'Personal Details' },
    { label: 'Organization' },
    { label: 'Employment' },
    { label: 'Additional Details' },
    { label: 'Documents & Onboarding' },
  ];
  protected readonly genders = ['Male', 'Female', 'Other'] as const;
  protected readonly bloodGroups = ['A+', 'A-', 'B+', 'B-', 'O+', 'O-', 'AB+', 'AB-'] as const;
  protected readonly step = signal(0);
  protected readonly sameAddress = signal(true);
  protected readonly photoUrl = signal<string | null>(null);
  protected readonly photoToSave = signal<string | null>(null);
  protected readonly photoError = signal<string | null>(null);
  protected readonly documentCategories: readonly DocumentCategory[] = [
    'Aadhaar',
    'PAN',
    'Photo',
    'Educational',
    'Experience',
    'Other',
  ];
  protected readonly documentCategory = signal<DocumentCategory>('Aadhaar');
  protected readonly savedDocuments = signal<DocumentOut[]>([]);
  protected readonly pendingDocuments = signal<PendingDocument[]>([]);
  protected readonly documentsLoading = signal(false);
  protected readonly documentsFailed = signal(false);
  protected readonly uploadProgress = signal<number | null>(null);
  protected readonly confirmDeleteKey = signal<string | null>(null);
  protected readonly documentCount = computed(
    () => this.savedDocuments().length + this.pendingDocuments().length,
  );
  protected readonly documentMaxBytes =
    this.appConfig.documentMaxBytes && this.appConfig.documentMaxBytes > 0
      ? this.appConfig.documentMaxBytes
      : 10 * 1024 * 1024;
  protected readonly documentSizeHint = `${formatLimit(this.documentMaxBytes)} each`;
  protected readonly today = new Date();
  protected readonly codeLoading = signal(false);
  protected readonly codeError = signal('');

  protected readonly branches = computed(
    () => this.auth.user()?.branches ?? [],
  );
  protected readonly companies = toSignal(
    this.api.companies().pipe(catchError(() => of([]))),
    { initialValue: [] },
  );
  protected readonly departments = toSignal(
    this.api.departments().pipe(catchError(() => of([]))),
    { initialValue: [] },
  );
  protected readonly designations = toSignal(
    this.api.designations().pipe(catchError(() => of([]))),
    { initialValue: [] as DesignationChoice[] },
  );

  protected gradeFor(designationId: number | null): string {
    const rows = this.designations() ?? [];
    return rows.find((row) => row.id === designationId)?.grade || '—';
  }

  protected readonly form = this.fb.group({
    employeeCode: this.fb.control('', [
      Validators.required,
      Validators.maxLength(20),
    ]),
    firstName: this.fb.control('', [
      Validators.required,
      Validators.maxLength(60),
    ]),
    lastName: new FormControl<string | null>(null, Validators.maxLength(60)),
    mobile: new FormControl<string | null>(null, {
      validators: [Validators.required, TrishulValidators.mobile],
      asyncValidators: [this.uniqueField('mobile')],
    }),
    email: new FormControl<string | null>(null, {
      validators: [Validators.required, Validators.email],
      asyncValidators: [this.uniqueField('email')],
    }),
    companyId: new FormControl<number | null>(null, Validators.required),
    branchId: new FormControl<number | null>(null, Validators.required),
    departmentId: this.fb.control<number>(NONE),
    designationId: new FormControl<number | null>(null, Validators.required),
    manager: new FormControl<ManagerValue>('', {
      nonNullable: true,
      validators: pickedOrEmpty,
    }),
    employeeType: this.fb.control<EmployeeType | ''>('', Validators.required),
    status: this.fb.control<HrStatus | ''>('', Validators.required),
    dateOfJoining: new FormControl<Date | null>(null, Validators.required),
    dateOfExit: new FormControl<Date | null>(null),
    mobilePlatform: this.fb.control<string>('', Validators.required),
    gender: this.fb.control('', Validators.required),
    dateOfBirth: new FormControl<Date | null>(null, Validators.required),
    bloodGroup: this.fb.control(''),
    personalEmail: new FormControl<string | null>(null, Validators.email),
    aadhaarNumber: this.fb.control('', {
      validators: [Validators.required, TrishulValidators.aadhaar],
      asyncValidators: [this.uniqueField('aadhaarNumber')],
    }),
    panNumber: this.fb.control('', {
      validators: [Validators.required, TrishulValidators.pan],
      asyncValidators: [this.uniqueField('panNumber')],
    }),
    currentAddress: this.fb.control('', Validators.maxLength(250)),
    permanentAddress: this.fb.control({ value: '', disabled: true }, Validators.maxLength(250)),
    maritalStatus: this.fb.control(''),
    nationality: this.fb.control(''),
    emergencyName: this.fb.control(''),
    emergencyPhone: new FormControl<string | null>(null, TrishulValidators.mobile),
  });

  /** Employees matching the manager search, excluding the employee being edited. */
  protected readonly managerOptions = toSignal(
    this.canManage
      ? this.form.controls.manager.valueChanges.pipe(
          filter((v): v is string => typeof v === 'string'),
          debounceTime(250),
          distinctUntilChanged(),
          switchMap((term): Observable<EmployeeListItem[]> =>
            this.api
              .list({ page: 1, pageSize: 20, status: 'active', search: term })
              .pipe(
                map((page) => page.items),
                catchError(() => of<EmployeeListItem[]>([])),
              ),
          ),
        )
      : of<EmployeeListItem[]>([]),
    { initialValue: [] as EmployeeListItem[] },
  );

  protected readonly managerList = computed(() =>
    (this.managerOptions() ?? []).filter((e) => e.id !== this.employee()?.id),
  );

  constructor() {
    if (!this.canManage) this.form.disable();
    this.form.controls.employeeCode.disable({ emitEvent: false });
    this.watchCompanyCode(inject(DestroyRef));
    this.form.controls.currentAddress.valueChanges.subscribe((value) => {
      if (this.sameAddress()) {
        this.form.controls.permanentAddress.setValue(value, { emitEvent: false });
      }
    });
    effect(() => {
      const id = this.employeeId();
      untracked(() => (id ? this.load(Number(id)) : this.startNew()));
    });
  }

  protected goTo(index: number): void {
    this.step.set(index);
  }

  protected continue(): void {
    const index = this.step();
    this.touchStep(index);
    if (this.stepInvalid(index)) return;
    if (this.stepPending(index)) {
      this.whenStepSettled(index).subscribe((ok) => {
        if (!ok || this.step() !== index) return;
        this.advance();
      });
      return;
    }
    this.advance();
  }

  private advance(): void {
    if (this.step() === this.steps.length - 1) this.save();
    else this.step.update((current) => current + 1);
  }

  protected toggleSameAddress(checked: boolean): void {
    if (!this.canManage) return;
    this.sameAddress.set(checked);
    this.applySameAddress();
  }

  protected onPhoto(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    input.value = '';
    if (!file) return;
    const looksLikeImage =
      file.type.startsWith('image/') || /\.(jpe?g|png|webp|gif|bmp)$/i.test(file.name);
    if (!looksLikeImage) {
      this.photoError.set('Choose a JPG or PNG picture.');
      return;
    }
    if (file.size > 15 * 1024 * 1024) {
      this.photoError.set('That picture is too large. Use one under 15 MB.');
      return;
    }
    this.photoError.set(null);
    const reader = new FileReader();
    reader.onload = () => this.zone.run(() => this.showPhoto(String(reader.result ?? '')));
    reader.onerror = () => this.zone.run(() => this.photoError.set('That picture could not be opened.'));
    reader.readAsDataURL(file);
  }

  private showPhoto(dataUrl: string): void {
    const image = new Image();
    image.onload = () =>
      this.zone.run(() => {
        const max = 480;
        const scale = Math.min(1, max / Math.max(image.width, image.height, 1));
        const canvas = document.createElement('canvas');
        canvas.width = Math.max(1, Math.round(image.width * scale));
        canvas.height = Math.max(1, Math.round(image.height * scale));
        const context = canvas.getContext('2d');
        const saved = context ? this.drawPhoto(context, image, canvas) : dataUrl;
        this.photoUrl.set(saved);
        this.photoToSave.set(saved);
      });
    image.onerror = () => this.zone.run(() => this.photoError.set('That picture could not be opened.'));
    image.src = dataUrl;
  }

  private drawPhoto(context: CanvasRenderingContext2D, image: HTMLImageElement, canvas: HTMLCanvasElement): string {
    context.drawImage(image, 0, 0, canvas.width, canvas.height);
    return canvas.toDataURL('image/jpeg', 0.92);
  }

  protected onDocuments(event: Event): void {
    const input = event.target as HTMLInputElement;
    const files = Array.from(input.files ?? []);
    input.value = '';
    if (!files.length) return;
    const accepted: File[] = [];
    for (const file of files) {
      const problem = this.documentProblem(file);
      if (problem) {
        this.snackBar.open(`${file.name}: ${problem}`, 'OK', { duration: 6000 });
        continue;
      }
      if (this.isDuplicate(file)) {
        this.snackBar.open(`${file.name}: This file is already uploaded.`, 'OK', {
          duration: 6000,
        });
        continue;
      }
      accepted.push(file);
    }
    if (!accepted.length) return;
    this.queueFiles(accepted);
    const employeeId = this.employee()?.id;
    if (employeeId) this.uploadQueued(employeeId);
  }

  protected loadDocuments(): void {
    const employeeId = this.employee()?.id;
    if (!employeeId) return;
    this.documentsLoading.set(true);
    this.documentsFailed.set(false);
    this.documentsApi
      .list('core.employee', employeeId)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (docs) => {
          this.savedDocuments.set(docs);
          this.documentsLoading.set(false);
        },
        error: () => {
          this.documentsFailed.set(true);
          this.documentsLoading.set(false);
        },
      });
  }

  protected viewSaved(doc: DocumentOut): void {
    this.documentsApi.view(doc.id, doc.fileName);
  }

  protected downloadSaved(doc: DocumentOut): void {
    this.documentsApi.download(doc.id, doc.fileName);
  }

  protected viewPending(doc: PendingDocument): void {
    window.open(doc.previewUrl, '_blank');
  }

  protected downloadPending(doc: PendingDocument): void {
    const link = document.createElement('a');
    link.href = doc.previewUrl;
    link.download = doc.file.name;
    link.click();
  }

  protected askDelete(key: string): void {
    this.confirmDeleteKey.set(key);
  }

  protected cancelDelete(): void {
    this.confirmDeleteKey.set(null);
  }

  protected deleteSaved(doc: DocumentOut): void {
    this.documentsApi.remove(doc).subscribe({
      next: () => {
        this.savedDocuments.update((list) => list.filter((item) => item.id !== doc.id));
        this.confirmDeleteKey.set(null);
        this.loadDocuments();
      },
      error: () => this.confirmDeleteKey.set(null),
    });
  }

  protected deletePending(key: string): void {
    this.pendingDocuments.update((list) => {
      const removed = list.find((item) => item.key === key);
      if (removed) URL.revokeObjectURL(removed.previewUrl);
      return list.filter((item) => item.key !== key);
    });
    this.confirmDeleteKey.set(null);
  }

  protected documentIcon(contentType: string | null | undefined): string {
    return documentIcon(contentType);
  }

  protected fileKind(fileName: string, contentType: string | null | undefined): string {
    const extension = fileName.split('.').pop()?.toUpperCase() ?? '';
    if (extension === 'PDF' || contentType === 'application/pdf') return 'PDF';
    if (extension === 'PNG' || contentType === 'image/png') return 'PNG';
    if (extension === 'JPG' || extension === 'JPEG' || contentType === 'image/jpeg') {
      return extension === 'JPEG' ? 'JPEG' : 'JPG';
    }
    return extension || 'File';
  }

  protected fileSize(bytes: number | null | undefined): string {
    if (bytes == null) return '—';
    return bytes >= 1024 * 1024
      ? `${(bytes / 1024 / 1024).toFixed(1)} MB`
      : `${Math.max(1, Math.round(bytes / 1024))} KB`;
  }

  protected documentStatus(status: string | null | undefined): string {
    if (status === 'Pending') return 'Pending Review';
    if (status === 'Verified') return 'Verified';
    if (status === 'Rejected') return 'Rejected';
    return 'Uploaded';
  }

  private readonly destroyRef = inject(DestroyRef);

  private documentProblem(file: File): string | null {
    const extension = file.name.split('.').pop()?.toLowerCase() ?? '';
    if (!['pdf', 'jpg', 'jpeg', 'png'].includes(extension)) {
      return 'Only PDF, JPG, JPEG and PNG files can be uploaded.';
    }
    if (file.size === 0) return 'The file is empty.';
    if (file.size > this.documentMaxBytes) {
      return `The file must be ${formatLimit(this.documentMaxBytes)} or smaller.`;
    }
    return null;
  }

  private isDuplicate(file: File): boolean {
    const name = file.name.toLowerCase();
    return (
      this.savedDocuments().some(
        (doc) => doc.fileName.toLowerCase() === name && doc.fileSizeBytes === file.size,
      ) ||
      this.pendingDocuments().some(
        (doc) => doc.file.name.toLowerCase() === name && doc.file.size === file.size,
      )
    );
  }

  private queueFiles(files: File[]): void {
    const category = this.documentCategory();
    this.pendingDocuments.update((current) => [
      ...current,
      ...files.map((file) => ({
        key: `${file.name}-${file.size}-${file.lastModified}-${crypto.randomUUID()}`,
        file,
        category,
        previewUrl: URL.createObjectURL(file),
      })),
    ]);
  }

  private uploadQueued(employeeId: number): void {
    const queued = this.pendingDocuments();
    if (!queued.length) return;
    this.uploadProgress.set(0);
    from(queued)
      .pipe(
        concatMap((item) =>
          this.documentsApi
            .uploadWithProgress('core.employee', employeeId, item.file, item.category)
            .pipe(
              tap((event) => this.uploadProgress.set(event.progress)),
              filter((event) => !!event.document),
              tap(() => this.deletePending(item.key)),
            ),
        ),
        last(),
        finalize(() => this.uploadProgress.set(null)),
      )
      .subscribe({
        next: () => this.loadDocuments(),
        error: () => this.loadDocuments(),
      });
  }

  private uploadPending(employeeId: number): Observable<unknown> {
    const pending = this.pendingDocuments();
    if (!pending.length) return of(null);
    this.uploadProgress.set(0);
    return from(pending).pipe(
      concatMap((item) =>
        this.documentsApi
          .uploadWithProgress('core.employee', employeeId, item.file, item.category)
          .pipe(
            tap((event) => this.uploadProgress.set(event.progress)),
            filter((event) => !!event.document),
          ),
      ),
      last(),
      catchError(() => {
        this.snackBar.open(
          'The employee was saved, but some documents could not be uploaded.',
          'OK',
          { duration: 6000 },
        );
        return of(null);
      }),
      finalize(() => this.uploadProgress.set(null)),
    );
  }

  protected readonly managerText = (value: ManagerValue | null): string =>
    !value ? '' : typeof value === 'string' ? value : managerLabel(value);

  protected onManagerPicked(_: EmployeeListItem): void {
    // nothing extra; the value is stored by the autocomplete
  }

  protected onAadhaar(event: Event): void {
    const input = event.target as HTMLInputElement;
    const digits = input.value.replace(/\D/g, '').slice(0, 16);
    if (input.value !== digits) input.value = digits;
    const control = this.form.controls.aadhaarNumber;
    if (control.value !== digits) control.setValue(digits);
    else control.updateValueAndValidity();
  }

  protected onPan(event: Event): void {
    const input = event.target as HTMLInputElement;
    const pan = input.value.toUpperCase().replace(/[^A-Z0-9]/g, '').slice(0, 10);
    if (pan !== input.value) {
      input.value = pan;
      this.form.controls.panNumber.setValue(pan);
    }
  }

  protected clearManager(): void {
    this.form.controls.manager.setValue('');
    this.form.markAsDirty();
  }

  protected save(): void {
    this.form.markAllAsTouched();
    if (this.saving() || this.codeLoading()) {
      if (this.codeLoading()) this.codeError.set('Wait for the employee code to finish generating.');
      this.focusInvalidStep();
      return;
    }
    if (this.form.pending) {
      this.form.statusChanges
        .pipe(
          filter((status) => status !== 'PENDING'),
          take(1),
          takeUntilDestroyed(this.destroyRef),
        )
        .subscribe(() => this.save());
      return;
    }
    if (this.form.invalid) {
      this.focusInvalidStep();
      return;
    }
    if (!this.employee() && this.codeError()) {
      this.step.set(0);
      return;
    }
    const v = this.form.getRawValue();
    const managerId = typeof v.manager === 'string' ? null : v.manager.id;
    const gender = v.gender as 'Male' | 'Female' | 'Other';
    const body = {
      employeeCode: v.employeeCode.trim(),
      firstName: v.firstName.trim(),
      lastName: v.lastName?.trim() || null,
      mobile: (v.mobile ?? '').trim(),
      email: (v.email ?? '').trim(),
      companyId: v.companyId as number,
      branchId: v.branchId as number,
      departmentId: orNull(v.departmentId),
      designationId: v.designationId as number,
      reportingManagerId: managerId,
      employeeType: v.employeeType as EmployeeType,
      status: v.status as HrStatus,
      dateOfJoining: formatIsoDate(v.dateOfJoining) as string,
      dateOfExit: formatIsoDate(v.dateOfExit),
      mobilePlatform: v.mobilePlatform as 'Android' | 'iOS',
      dateOfBirth: formatIsoDate(v.dateOfBirth) as string,
      gender,
      personalEmail: v.personalEmail?.trim() || null,
      aadhaarNumber: v.aadhaarNumber.replace(/\D/g, ''),
      panNumber: v.panNumber.trim().toUpperCase(),
      currentAddress: v.currentAddress.trim() || null,
      permanentAddress:
        (this.sameAddress() ? v.currentAddress : v.permanentAddress).trim() || null,
      emergencyContactName: v.emergencyName.trim() || null,
      emergencyContactPhone: v.emergencyPhone || null,
      ...(this.photoToSave() ? { photo: this.photoToSave() } : {}),
    };
    this.saving.set(true);
    const current = this.employee();
    const request = current
      ? this.api.update(current.id, current.rowVersion, body)
      : this.api.create(body);
    request
      .pipe(
        switchMap((saved) =>
          (current ? of(saved) : this.uploadPending(saved.id).pipe(map(() => saved))),
        ),
        finalize(() => this.saving.set(false)),
        catchError((err) => {
          this.applyDuplicateErrors(err);
          const detail = err?.error?.detail;
          if (typeof detail === 'string' && detail) this.codeError.set(detail);
          return EMPTY;
        }),
      )
      .subscribe((saved) => {
        if (!current || !this.remindAccess(current, saved)) {
          this.actions.notify(
            current ? 'Changes saved' : `${saved.fullName} added`,
          );
        }
        if (current) this.show(saved);
        else void this.router.navigate(['/hr/employees', saved.id]);
      });
  }

  /** After a new job title or branch, asks to check the person's login; false when there is nothing to ask. */
  private remindAccess(before: EmployeeDetail, saved: EmployeeDetail): boolean {
    const title = before.designationId !== saved.designationId;
    const branch = before.branchId !== saved.branchId;
    if (!(title || branch) || !saved.hasLogin || !saved.userId) return false;
    const what =
      title && branch ? 'Job title and branch' : title ? 'Job title' : 'Branch';
    if (!this.canAddLogin) {
      this.actions.notify(
        `Changes saved. ${what} changed: ask an administrator to review this person's system access.`,
      );
      return true;
    }
    this.snackBar
      .open(`Changes saved. ${what} changed. Review system access?`, 'Review', {
        duration: 15000,
      })
      .onAction()
      .subscribe(() => void this.router.navigate(['/admin/users', saved.userId]));
    return true;
  }

  protected deactivate(): void {
    const e = this.employee();
    if (e)
      this.actions.deactivate(e).subscribe((updated) => this.show(updated));
  }

  protected activate(): void {
    const e = this.employee();
    if (e) this.actions.activate(e).subscribe((updated) => this.show(updated));
  }

  private startNew(): void {
    this.employee.set(null);
    this.form.reset({
      employeeCode: '',
      firstName: '',
      lastName: null,
      mobile: null,
      email: null,
      companyId: this.companies().length === 1 ? this.companies()[0].id : null,
      branchId: this.auth.branchId() ?? null,
      departmentId: NONE,
      designationId: null,
      manager: '',
      employeeType: '',
      status: '',
      dateOfJoining: null,
      dateOfExit: null,
      mobilePlatform: '',
      gender: '',
      dateOfBirth: null,
      bloodGroup: '',
      personalEmail: null,
      aadhaarNumber: '',
      panNumber: '',
      currentAddress: '',
      permanentAddress: '',
      maritalStatus: '',
      nationality: '',
      emergencyName: '',
      emergencyPhone: null,
    });
    this.form.controls.employeeCode.disable({ emitEvent: false });
    this.sameAddress.set(true);
    this.clearScreenOnly();
    this.finishEditState();
  }

  private load(id: number): void {
    this.loading.set(true);
    this.api
      .get(id)
      .pipe(
        finalize(() => this.loading.set(false)),
        catchError(() => {
          void this.router.navigate(['/hr/employees']);
          return EMPTY;
        }),
      )
      .subscribe((employee) => this.show(employee));
  }

  private show(employee: EmployeeDetail): void {
    this.employee.set(employee);
    this.form.reset({
      employeeCode: employee.employeeCode,
      firstName: employee.firstName,
      lastName: employee.lastName,
      mobile: employee.mobile,
      email: employee.email,
      companyId: employee.companyId,
      branchId: employee.branchId,
      departmentId: employee.departmentId ?? NONE,
      designationId: employee.designationId,
      manager:
        employee.reportingManagerId && employee.reportingManagerName
          ? {
              id: employee.reportingManagerId,
              employeeCode: '',
              firstName: employee.reportingManagerName,
              lastName: null,
              designation: null,
            }
          : '',
      employeeType: employee.employeeType,
      status: employee.status,
      dateOfJoining: parseIsoDate(employee.dateOfJoining),
      dateOfExit: parseIsoDate(employee.dateOfExit),
      mobilePlatform: employee.mobilePlatform ?? '',
      gender: employee.gender ?? '',
      dateOfBirth: parseIsoDate(employee.dateOfBirth),
      bloodGroup: '',
      personalEmail: employee.personalEmail,
      aadhaarNumber: employee.aadhaarNumber ?? employee.aadhaarMasked ?? '',
      panNumber: employee.panNumber ?? employee.panMasked ?? '',
      currentAddress: employee.currentAddress ?? '',
      permanentAddress: employee.permanentAddress ?? '',
      maritalStatus: '',
      nationality: '',
      emergencyName: employee.emergencyContactName ?? '',
      emergencyPhone: employee.emergencyContactPhone,
    });
    this.sameAddress.set((employee.currentAddress ?? '') === (employee.permanentAddress ?? ''));
    this.clearScreenOnly();
    this.photoUrl.set(employee.photo);
    this.photoToSave.set(null);
    this.finishEditState();
    this.loadDocuments();
  }

  protected openConfirmation(): void {
    const current = this.employee();
    const employeeId = Number(this.employeeId());
    if (!current || !employeeId) return;
    this.dialog.open(EmployeeHistoryDialog, {
      data: {
        employeeId,
        fullName: current.fullName,
        employeeCode: current.employeeCode,
        canManage: this.canManage,
      },
      width: '32rem',
    });
  }

  private touchStep(index: number): void {
    for (const name of STEP_FIELDS[index] ?? []) {
      this.form.get(name)?.markAsTouched();
    }
  }

  private stepInvalid(index: number): boolean {
    return (STEP_FIELDS[index] ?? []).some((name) => this.form.get(name)?.invalid);
  }

  private stepPending(index: number): boolean {
    return (STEP_FIELDS[index] ?? []).some((name) => this.form.get(name)?.pending);
  }

  private whenStepSettled(index: number): Observable<boolean> {
    const controls = (STEP_FIELDS[index] ?? [])
      .map((name) => this.form.get(name))
      .filter((control): control is AbstractControl => !!control);
    return forkJoin(
      controls.map((control) =>
        control.pending
          ? control.statusChanges.pipe(
              filter((status) => status !== 'PENDING'),
              take(1),
              map(() => control.valid),
            )
          : of(control.valid),
      ),
    ).pipe(
      map((results) => results.every(Boolean)),
      takeUntilDestroyed(this.destroyRef),
    );
  }

  private uniqueField(
    field: 'mobile' | 'email' | 'aadhaarNumber' | 'panNumber',
  ): AsyncValidatorFn {
    return (control) => {
      const raw = String(control.value ?? '').trim();
      if (!raw || control.invalid) return of(null);
      const digits = raw.replace(/\D/g, '');
      const value =
        field === 'aadhaarNumber'
          ? digits
          : field === 'panNumber'
            ? raw.toUpperCase()
            : field === 'mobile'
              ? digits.length === 12 && digits.startsWith('91')
                ? digits.slice(2)
                : digits.length === 11 && digits.startsWith('0')
                  ? digits.slice(1)
                  : digits
              : raw;
      return timer(300).pipe(
        switchMap(() =>
          this.api.checkUniqueness({
            [field]: value,
            employeeId: this.employee()?.id ?? null,
          }),
        ),
        map((result) => {
          const taken =
            field === 'mobile'
              ? result.mobileTaken
              : field === 'email'
                ? result.emailTaken
                : field === 'aadhaarNumber'
                  ? result.aadhaarTaken
                  : result.panTaken;
          return taken ? { duplicate: true } : null;
        }),
        catchError(() => of(null)),
      );
    };
  }

  private applyDuplicateErrors(err: { error?: { errors?: Record<string, string[]> } }): void {
    const errors = err.error?.errors ?? {};
    for (const field of ['mobile', 'email', 'aadhaarNumber', 'panNumber'] as const) {
      if (errors[field]?.length) {
        const control = this.form.controls[field];
        control.setErrors({ ...(control.errors ?? {}), duplicate: true });
        control.markAsTouched();
      }
    }
    this.focusInvalidStep();
  }

  private focusInvalidStep(): void {
    for (let index = 0; index < STEP_FIELDS.length; index += 1) {
      if (STEP_FIELDS[index].some((name) => this.form.get(name)?.invalid)) {
        this.step.set(index);
        return;
      }
    }
  }

  private applySameAddress(): void {
    const permanent = this.form.controls.permanentAddress;
    if (this.sameAddress()) {
      permanent.setValue(this.form.controls.currentAddress.value, { emitEvent: false });
      permanent.disable({ emitEvent: false });
    } else if (this.canManage) {
      permanent.enable({ emitEvent: false });
    }
  }

  private clearScreenOnly(): void {
    const previous = this.photoUrl();
    if (previous?.startsWith('blob:')) URL.revokeObjectURL(previous);
    this.photoUrl.set(null);
    this.photoToSave.set(null);
    this.photoError.set(null);
    for (const item of this.pendingDocuments()) URL.revokeObjectURL(item.previewUrl);
    this.pendingDocuments.set([]);
    this.savedDocuments.set([]);
    this.confirmDeleteKey.set(null);
    this.uploadProgress.set(null);
    this.step.set(0);
  }

  private watchCompanyCode(destroyRef: DestroyRef): void {
    this.form.controls.companyId.valueChanges
      .pipe(
        startWith(this.form.controls.companyId.value),
        switchMap((companyId) => {
          if (this.employee() || companyId == null) {
            this.codeLoading.set(false);
            if (!this.employee() && companyId == null) {
              this.codeError.set('');
              this.form.controls.employeeCode.setValue('', { emitEvent: false });
            }
            return of(null);
          }
          this.codeLoading.set(true);
          this.codeError.set('');
          return this.api.previewEmployeeCode(companyId).pipe(
            catchError((err) => {
              const detail = err?.error?.detail;
              this.codeError.set(
                typeof detail === 'string' && detail
                  ? detail
                  : 'The employee code could not be generated.',
              );
              return of(null);
            }),
            finalize(() => this.codeLoading.set(false)),
          );
        }),
        takeUntilDestroyed(destroyRef),
      )
      .subscribe((preview) => {
        if (this.employee()) return;
        this.form.controls.employeeCode.setValue(preview?.employeeCode ?? '', { emitEvent: false });
      });
  }

  private finishEditState(): void {
    this.applySameAddress();
    if (!this.canManage) this.form.disable({ emitEvent: false });
    this.form.controls.employeeCode.disable({ emitEvent: false });
    this.form.markAsPristine();
  }
}
