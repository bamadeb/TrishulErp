import { DatePipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { FormControl, ReactiveFormsModule } from '@angular/forms';
import { MatButton } from '@angular/material/button';
import { MatCheckbox } from '@angular/material/checkbox';
import { DateAdapter, MAT_DATE_FORMATS, MAT_NATIVE_DATE_FORMATS, NativeDateAdapter } from '@angular/material/core';
import { MatDatepicker, MatDatepickerInput, MatDatepickerToggle } from '@angular/material/datepicker';
import {
  MAT_DIALOG_DATA,
  MatDialog,
  MatDialogActions,
  MatDialogClose,
  MatDialogContent,
  MatDialogRef,
  MatDialogTitle,
} from '@angular/material/dialog';
import { MatFormField, MatLabel, MatSuffix } from '@angular/material/form-field';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatSlideToggle } from '@angular/material/slide-toggle';
import { MatSnackBar } from '@angular/material/snack-bar';
import { SalaryStructureLineItem } from '@trishul/core-api';
import { HasPermission } from '@trishul/core-auth';
import {
  COMPONENT_TYPES,
  ComponentType,
  SALARY_STRUCTURE_MANAGE,
  SalaryStructureHistoryItem,
  SalaryStructureSave,
  SalaryStructureView,
  SalaryStructuresApi,
  SalaryTemplateDetail,
  SalaryTemplateListItem,
  SalaryTemplatesApi,
  SalaryWorkflowAction,
} from '@trishul/hr-data-access';
import { confirmAction } from '@trishul/shared-ui';

export interface SalaryStructureDialogData {
  mode: 'view' | 'edit';
  employeeId: number;
  /** Salary Structure Approvals decides a submitted structure. Employee Salary Structure submits it. */
  review?: boolean;
}

interface LineDraft {
  salaryComponentId: number;
  code: string;
  name: string;
  componentType: ComponentType;
  calculationMethod: SalaryStructureLineItem['calculationMethod'];
  calculationBasis: string | null;
  included: boolean;
  monthlyAmount: string;
  percentage: string;
  formula: string;
  includeInGross: boolean;
  includeInNetPay: boolean;
  editable: boolean;
}

interface StructureForm {
  employeeCode: string;
  fullName: string;
  department: string;
  designation: string;
  designationId: number | null;
  grade: string | null;
  structureId: number | null;
  rowVersion: string | null;
  effectiveFrom: string;
  effectiveTo: string;
  annualCtc: string;
  monthlyGross: string;
  salaryTemplateId: number | null;
  applyTemplate: boolean;
  approvalStatus: string | null;
  displayStatus: string;
  workflowNote: string | null;
  createdBy: string | null;
  createdAt: string | null;
  submittedBy: string | null;
  submittedAt: string | null;
  decidedBy: string | null;
  decidedAt: string | null;
  canDecide: boolean;
  history: SalaryStructureHistoryItem[];
  lines: LineDraft[];
}

const STRUCTURE_DATE_FORMATS = {
  ...MAT_NATIVE_DATE_FORMATS,
  parse: { ...MAT_NATIVE_DATE_FORMATS.parse, dateInput: 'DD-MM-YYYY' },
  display: {
    ...MAT_NATIVE_DATE_FORMATS.display,
    dateInput: { day: '2-digit', month: '2-digit', year: 'numeric' },
  },
};

/** Material calendar that shows and accepts DD-MM-YYYY. Used only on this dialog. */
class SalaryStructureDateAdapter extends NativeDateAdapter {
  override format(date: Date, displayFormat: object): string {
    if (displayFormat === STRUCTURE_DATE_FORMATS.display.dateInput) {
      const day = String(date.getDate()).padStart(2, '0');
      const month = String(date.getMonth() + 1).padStart(2, '0');
      return `${day}-${month}-${date.getFullYear()}`;
    }
    return super.format(date, displayFormat);
  }

  override parse(value: unknown): Date | null {
    if (typeof value !== 'string') return value ? super.parse(value) : null;
    const match = /^(\d{1,2})-(\d{1,2})-(\d{4})$/.exec(value.trim());
    if (!match) return null;
    const day = Number(match[1]);
    const month = Number(match[2]);
    const year = Number(match[3]);
    const date = new Date(year, month - 1, day);
    if (date.getFullYear() !== year || date.getMonth() !== month - 1 || date.getDate() !== day) return null;
    return date;
  }
}

@Component({
  selector: 'trishul-salary-structure-dialog',
  imports: [
    DatePipe,
    HasPermission,
    ReactiveFormsModule,
    MatButton,
    MatCheckbox,
    MatIcon,
    MatSlideToggle,
    MatDatepicker,
    MatDatepickerInput,
    MatDatepickerToggle,
    MatDialogActions,
    MatDialogClose,
    MatDialogContent,
    MatDialogTitle,
    MatFormField,
    MatInput,
    MatLabel,
    MatOption,
    MatProgressBar,
    MatSelect,
    MatSuffix,
  ],
  providers: [
    { provide: DateAdapter, useClass: SalaryStructureDateAdapter },
    { provide: MAT_DATE_FORMATS, useValue: STRUCTURE_DATE_FORMATS },
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './salary-structure.dialog.html',
  styleUrl: './salary-structure.dialog.scss',
})
export class SalaryStructureDialog {
  private readonly api = inject(SalaryStructuresApi);
  private readonly templatesApi = inject(SalaryTemplatesApi);
  private readonly snackBar = inject(MatSnackBar);
  private readonly dialogRef = inject(MatDialogRef<SalaryStructureDialog, boolean>);
  private readonly dialogs = inject(MatDialog);
  protected readonly data = inject<SalaryStructureDialogData>(MAT_DIALOG_DATA);
  protected readonly manage = SALARY_STRUCTURE_MANAGE;

  protected readonly loading = signal(true);
  protected readonly saving = signal(false);
  protected readonly error = signal('');
  protected readonly form = signal<StructureForm | null>(null);
  protected readonly effectiveFrom = new FormControl<Date | null>(null);
  protected readonly effectiveTo = new FormControl<Date | null>(null);
  protected readonly fromDate = signal<Date | null>(null);
  protected readonly readOnly = this.data.mode === 'view';
  protected readonly tab = signal<ComponentType | 'summary' | 'history'>('Earning');
  protected readonly historyOpen = signal(false);
  protected readonly note = signal('');
  protected readonly templateMeta = signal<SalaryTemplateDetail | null>(null);
  protected readonly templates = signal<SalaryTemplateListItem[]>([]);
  protected readonly totals = computed(() => calculate(this.form()?.lines ?? []));
  protected readonly storedCtc = computed(() => {
    const saved = Number(this.form()?.annualCtc);
    return Number.isFinite(saved) && this.form()?.annualCtc.trim() ? saved : this.totals().annual;
  });
  protected readonly usableTemplates = computed(() => {
    const form = this.form();
    return this.templates().filter((template) => {
      if (!form) return true;
      const designations = template.designationIds ?? [];
      const grades = template.grades ?? [];
      if (template.approvalStatus !== 'Approved') return false;
      const designationOk = designations.length === 0 || designations.includes(form.designationId ?? -1);
      const gradeOk = grades.length === 0 || grades.includes(form.grade ?? '');
      return designationOk && gradeOk;
    });
  });
  protected readonly componentTabs = COMPONENT_TYPES.filter((type) =>
    ['Earning', 'Employee Deduction', 'Employer Contribution'].includes(type),
  );
  protected readonly visibleLines = computed(() => {
    const form = this.form();
    const tab = this.tab();
    if (!form || tab === 'summary' || tab === 'history') return [];
    return form.lines.filter((line) => line.componentType === tab);
  });

  constructor() {
    this.templatesApi
      .list({
        search: '',
        status: 'active',
        departmentId: null,
        designationId: null,
        grade: null,
        employeeCategory: null,
        page: 1,
        pageSize: 200,
      })
      .subscribe({
        next: (page) => this.templates.set(page.items),
        error: () => undefined,
      });
    this.api.get(this.data.employeeId).subscribe({
      next: (detail) => {
        const savedFrom = parseIso(detail.effectiveFrom);
        const from = savedFrom ?? (detail.structureId == null ? today() : null);
        const to = parseIso(detail.effectiveTo);
        this.effectiveFrom.setValue(from);
        this.effectiveTo.setValue(to);
        this.fromDate.set(from);
        if (this.readOnly) {
          this.effectiveFrom.disable();
          this.effectiveTo.disable();
        }
        this.form.set({
          employeeCode: detail.employeeCode,
          fullName: detail.fullName,
          department: detail.department ?? '',
          designation: detail.designation ?? '',
          designationId: detail.designationId ?? null,
          grade: detail.grade ?? null,
          structureId: detail.structureId,
          rowVersion: detail.rowVersion,
          effectiveFrom: toIso(from),
          effectiveTo: toIso(to),
          annualCtc: detail.annualCtc ?? '',
          monthlyGross: detail.monthlyGross ?? '',
          salaryTemplateId: detail.salaryTemplateId ?? null,
          applyTemplate: false,
          approvalStatus: detail.approvalStatus ?? null,
          displayStatus: detail.displayStatus ?? (detail.structureId ? 'Draft' : 'Not assigned'),
          workflowNote: detail.workflowNote ?? null,
          createdBy: detail.createdBy ?? null,
          createdAt: detail.createdAt ?? null,
          submittedBy: detail.submittedBy ?? null,
          submittedAt: detail.submittedAt ?? null,
          decidedBy: detail.decidedBy ?? null,
          decidedAt: detail.decidedAt ?? null,
          canDecide: detail.canDecide === true,
          history: detail.history ?? [],
          lines: detail.lines.map(toDraft),
        });
        if (detail.salaryTemplateId) this.loadTemplate(detail.salaryTemplateId, false);
        this.loading.set(false);
      },
      error: () => {
        this.error.set('This salary structure could not be loaded.');
        this.loading.set(false);
      },
    });
  }

  protected patch(change: Partial<StructureForm>): void {
    this.form.update((current) => (current ? { ...current, ...change } : current));
  }

  protected onFrom(value: Date | null): void {
    this.fromDate.set(value);
    this.patch({ effectiveFrom: toIso(value) });
  }

  protected onTo(value: Date | null): void {
    this.patch({ effectiveTo: toIso(value) });
  }

  protected nextDay(value: Date | null): Date | null {
    if (!value) return null;
    return new Date(value.getFullYear(), value.getMonth(), value.getDate() + 1);
  }

  protected applyTemplate(templateId: number | null): void {
    this.patch({ salaryTemplateId: templateId, applyTemplate: true });
    this.loadTemplate(templateId, true);
  }

  protected initials(name: string): string {
    const parts = name.split(' ').filter(Boolean);
    return `${parts[0]?.[0] ?? ''}${parts[1]?.[0] ?? ''}`.toUpperCase();
  }

  protected money(value: number): string {
    return value.toLocaleString('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 2 });
  }

  protected shownAmount(line: LineDraft): string {
    const value = lineAmount(line, this.form()?.lines ?? []);
    return value == null ? '' : String(value);
  }

  protected canSubmit(): boolean {
    if (this.data.review) return false;
    const form = this.form();
    if (!form || (this.readOnly && form.structureId == null)) return false;
    const status = form.approvalStatus;
    return (
      status == null ||
      status === 'Draft' ||
      status === 'Returned' ||
      status === 'Returned for Correction' ||
      status === 'Rejected'
    );
  }

  protected setNote(value: string): void {
    this.note.set(value.slice(0, 500));
  }

  protected tabLabel(type: ComponentType | 'summary' | 'history'): string {
    if (type === 'Earning') return 'Earnings';
    if (type === 'Employee Deduction') return 'Deductions';
    if (type === 'Employer Contribution') return 'Employer Contributions';
    if (type === 'summary') return 'Summary';
    return 'History';
  }

  protected tabIcon(type: ComponentType | 'summary' | 'history'): string {
    if (type === 'Earning') return 'account_balance_wallet';
    if (type === 'Employee Deduction') return 'shield';
    if (type === 'Employer Contribution') return 'groups';
    if (type === 'summary') return 'bar_chart';
    return 'history';
  }

  protected patchLine(componentId: number, change: Partial<LineDraft>): void {
    this.form.update((current) => {
      if (!current) return current;
      return {
        ...current,
        lines: current.lines.map((line) => (line.salaryComponentId === componentId ? { ...line, ...change } : line)),
      };
    });
  }

  protected save(submit: boolean): void {
    const form = this.form();
    if (!form) return;
    if (this.effectiveFrom.hasError('matDatepickerParse') || this.effectiveTo.hasError('matDatepickerParse')) {
      this.error.set('Enter the date as DD-MM-YYYY.');
      return;
    }
    const current = {
      ...form,
      effectiveFrom: toIso(this.effectiveFrom.value),
      effectiveTo: toIso(this.effectiveTo.value),
    };
    this.form.set(current);
    const totals = calculate(current.lines);
    current.monthlyGross = totals.gross.toFixed(2);
    current.annualCtc = totals.annual.toFixed(2);
    const message = validate(current, submit);
    if (message) {
      this.error.set(message);
      return;
    }
    this.error.set('');
    this.saving.set(true);
    const body = toWrite(current);
    const request =
      current.structureId == null
        ? this.api.create(this.data.employeeId, body)
        : this.api.update(this.data.employeeId, current.rowVersion ?? '', body);
    request.subscribe({
      next: (saved) => {
        const view = saved as SalaryStructureView;
        if (!submit) {
          this.snackBar.open('Salary draft saved.', 'OK', { duration: 4000 });
          this.dialogRef.close(true);
          return;
        }
        this.api.workflow(this.data.employeeId, view.rowVersion ?? '', { action: 'submit', note: this.note() || null }).subscribe({
          next: () => {
            this.snackBar.open('Salary submitted for approval.', 'OK', { duration: 4000 });
            this.dialogRef.close(true);
          },
          error: (error: { error?: { detail?: string } }) => {
            const detail = error.error?.detail;
            this.error.set(typeof detail === 'string' && detail ? detail : 'The salary could not be submitted.');
            this.saving.set(false);
          },
        });
      },
      error: (error: { error?: { detail?: string } }) => {
        const detail = error.error?.detail;
        this.error.set(typeof detail === 'string' && detail ? detail : 'The salary structure could not be saved.');
        this.saving.set(false);
      },
    });
  }

  protected decide(action: SalaryWorkflowAction): void {
    const form = this.form();
    if (!this.data.review || !form?.rowVersion || form.approvalStatus !== 'Pending Approval' || this.saving()) return;
    if (action === 'reject' && !this.note().trim()) {
      this.error.set('Rejection remarks are required.');
      return;
    }
    if (action === 'return' && !this.note().trim()) {
      this.error.set('Correction remarks are required.');
      return;
    }
    if (action === 'approve') {
      confirmAction(this.dialogs, {
        title: 'Approve salary structure',
        message: `Approve the salary for ${form.fullName}? Monthly gross ${this.money(Number(form.monthlyGross) || 0)}. Annual CTC ${this.money(Number(form.annualCtc) || 0)}. Effective from ${form.effectiveFrom}. Amounts stay unchanged.`,
        confirmText: 'Approve',
      }).subscribe((confirmed) => {
        if (confirmed) this.sendDecision(action);
      });
      return;
    }
    this.sendDecision(action);
  }

  private sendDecision(action: SalaryWorkflowAction): void {
    const form = this.form();
    if (!form?.rowVersion) return;
    this.saving.set(true);
    this.error.set('');
    this.api.workflow(this.data.employeeId, form.rowVersion, { action, note: this.note().trim() || null }).subscribe({
      next: () => {
        const message = action === 'approve' ? 'Salary approved.' : action === 'reject' ? 'Salary rejected.' : 'Salary returned for correction.';
        this.snackBar.open(message, 'OK', { duration: 4000 });
        this.dialogRef.close(true);
      },
      error: (error: { error?: { detail?: string } }) => {
        const detail = error.error?.detail;
        this.error.set(typeof detail === 'string' && detail ? detail : 'The salary decision could not be saved.');
        this.saving.set(false);
      },
    });
  }

  private loadTemplate(templateId: number | null, fill: boolean): void {
    if (templateId == null) {
      this.templateMeta.set(null);
      return;
    }
    this.templatesApi.get(templateId).subscribe({
      next: (template) => {
        this.templateMeta.set(template);
        if (!fill) return;
        const saved = new Map(template.lines.map((line) => [line.salaryComponentId, line]));
        this.form.update((current) => {
          if (!current) return current;
          return {
            ...current,
            lines: current.lines.map((line) => {
              const match = saved.get(line.salaryComponentId);
              if (!match) return { ...line, included: false, monthlyAmount: '', percentage: '', formula: '' };
              return {
                ...line,
                included: true,
                editable: match.calculationMethod === 'Fixed Amount',
                monthlyAmount: match.monthlyAmount ?? '',
                percentage: match.percentage ?? '',
                formula: match.formula ?? '',
              };
            }),
          };
        });
      },
      error: () => this.error.set('The salary template could not be loaded.'),
    });
  }
}

function toDraft(line: SalaryStructureLineItem & { includeInGross?: boolean }): LineDraft {
  return {
    salaryComponentId: line.salaryComponentId,
    code: line.code,
    name: line.name,
    componentType: line.componentType,
    calculationMethod: line.calculationMethod,
    calculationBasis: line.calculationBasis,
    included: line.included,
    monthlyAmount: line.monthlyAmount ?? '',
    percentage: line.percentage ?? '',
    formula: line.formula ?? '',
    includeInGross: line.includeInGross !== false,
    includeInNetPay: line.includeInNetPay,
    editable: line.calculationMethod === 'Fixed Amount' || line.calculationMethod === 'Manual Entry',
  };
}

function validate(form: StructureForm, submit: boolean): string {
  if (!form.effectiveFrom) return 'Effective from is required.';
  if (form.effectiveTo && form.effectiveTo <= form.effectiveFrom) {
    return 'Effective to must be later than effective from.';
  }
  if (submit && form.salaryTemplateId == null) return 'Choose an approved salary template.';
  for (const line of form.lines) {
    if (!line.included) continue;
    if (Number(line.monthlyAmount) < 0 || Number(line.percentage) < 0) return 'Amounts cannot be negative.';
  }
  return '';
}

function lineAmount(line: LineDraft, lines: LineDraft[]): number | null {
  if (!line.included) return null;
  if (line.editable && line.monthlyAmount.trim()) {
    const typed = Number(line.monthlyAmount);
    return Number.isFinite(typed) ? typed : null;
  }
  if (line.calculationMethod === 'Percentage' && line.percentage.trim()) {
    const basic = lines.find((item) => item.included && item.code === 'BASIC');
    const base = basic ? Number(basic.monthlyAmount) : Number.NaN;
    const rate = Number(line.percentage);
    if (line.calculationBasis === 'Basic Salary' && Number.isFinite(base) && Number.isFinite(rate)) {
      return Math.round((base * rate) / 100 * 100) / 100;
    }
  }
  if (line.monthlyAmount.trim()) {
    const typed = Number(line.monthlyAmount);
    return Number.isFinite(typed) ? typed : null;
  }
  return null;
}

function calculate(lines: LineDraft[]) {
  const amount = (line: LineDraft) => lineAmount(line, lines) ?? 0;
  const gross = lines
    .filter((line) => line.included && line.componentType === 'Earning' && line.includeInGross)
    .reduce((total, line) => total + amount(line), 0);
  const deductions = lines
    .filter((line) => line.included && line.componentType === 'Employee Deduction' && line.includeInNetPay)
    .reduce((total, line) => total + amount(line), 0);
  const employer = lines
    .filter((line) => line.included && line.componentType === 'Employer Contribution')
    .reduce((total, line) => total + amount(line), 0);
  return { gross, deductions, employer, net: gross - deductions, annual: gross * 12 };
}

function toWrite(form: StructureForm): SalaryStructureSave {
  return {
    effectiveFrom: form.effectiveFrom,
    effectiveTo: form.effectiveTo || null,
    annualCtc: form.annualCtc.trim(),
    monthlyGross: form.monthlyGross.trim(),
    salaryTemplateId: form.applyTemplate ? form.salaryTemplateId : undefined,
    applyTemplate: form.applyTemplate,
    lines: form.lines.map((line) => ({
      salaryComponentId: line.salaryComponentId,
      included: line.included,
      monthlyAmount: blank(line.monthlyAmount),
      percentage: blank(line.percentage),
      formula: blank(line.formula),
    })),
  };
}

function blank(value: string): string | null {
  const text = value.trim();
  return text || null;
}

function today(): Date {
  const now = new Date();
  return new Date(now.getFullYear(), now.getMonth(), now.getDate());
}

function parseIso(value: string | null): Date | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(value ?? '');
  return match ? new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3])) : null;
}

function toIso(value: Date | null): string {
  if (!value || Number.isNaN(value.getTime())) return '';
  const month = String(value.getMonth() + 1).padStart(2, '0');
  const day = String(value.getDate()).padStart(2, '0');
  return `${value.getFullYear()}-${month}-${day}`;
}
