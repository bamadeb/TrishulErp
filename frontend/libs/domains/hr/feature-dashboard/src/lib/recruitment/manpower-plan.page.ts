import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButton, MatIconButton } from '@angular/material/button';
import { provideNativeDateAdapter } from '@angular/material/core';
import { MatDatepicker, MatDatepickerInput, MatDatepickerToggle } from '@angular/material/datepicker';
import { MatFormField, MatHint, MatLabel, MatSuffix } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { AuthStore } from '@trishul/core-auth';
import { RECRUITMENT_SALARY, RecruitmentApi } from '@trishul/hr-data-access';

interface NamedOption {
  id: number;
  name: string;
  code?: string;
  departmentId?: number | null;
}

interface HistoryActor {
  name: string;
  meta: string;
  when: string;
}

interface HistoryCard {
  id: string;
  financialYear: string;
  planCode: string;
  department: string;
  submitter: HistoryActor | null;
  decisionLabel: string;
  decisionIcon: string;
  decisionTone: string;
  decider: HistoryActor | null;
  remarks: string;
  status: string;
}

interface PlanRow {
  id: number;
  financialYear: string;
  departmentId: number;
  departmentName: string;
  designationId: number | null;
  designationName: string | null;
  branchId: number | null;
  branchName: string | null;
  plannedHeadcount: number;
  existingHeadcount: number;
  requiredHeadcount: number;
  salaryBudget: string | number | null;
  priority: string;
  timeline: string | null;
  expectedHiringDate: string | null;
  justification: string | null;
  remarks: string | null;
  status: string;
  pendingWith?: string | null;
  pendingApproverId?: number | null;
  createdByUserId?: number | null;
}

interface PlanDraft {
  id: number | null;
  financialYear: string;
  departmentId: number | null;
  designationId: number | null;
  branchId: number | null;
  plannedHeadcount: number | null;
  existingHeadcount: number | null;
  salaryBudget: number | null;
  priority: string;
  hiringTimeline: string;
  expectedHiringDate: string;
  justification: string;
  remarks: string;
}

const PAGE_SIZE = 5;
const TIMELINES = ['Q1 Apr – Jun', 'Q2 Jul – Sep', 'Q3 Oct – Dec', 'Q4 Jan – Mar'];

function currentFinancialYear(): string {
  const now = new Date();
  const start = now.getMonth() >= 3 ? now.getFullYear() : now.getFullYear() - 1;
  return `FY ${start}-${String(start + 1).slice(-2)}`;
}

function asOptions(value: unknown): NamedOption[] {
  if (!Array.isArray(value)) return [];
  return value
    .filter((row): row is NamedOption => !!row && typeof row === 'object' && typeof (row as NamedOption).id === 'number')
    .map((row) => ({ ...row, name: row.name || row.code || `Record ${row.id}` }));
}

function problem(err: unknown, fallback: string): string {
  const body = (err as { error?: { detail?: string; title?: string } })?.error;
  return body?.detail || body?.title || fallback;
}

function blankDraft(): PlanDraft {
  return {
    id: null,
    financialYear: currentFinancialYear(),
    departmentId: null,
    designationId: null,
    branchId: null,
    plannedHeadcount: 0,
    existingHeadcount: 0,
    salaryBudget: null,
    priority: '',
    hiringTimeline: '',
    expectedHiringDate: '',
    justification: '',
    remarks: '',
  };
}

@Component({
  selector: 'trishul-manpower-plan-page',
  imports: [FormsModule, MatButton, MatDatepicker, MatDatepickerInput, MatDatepickerToggle, MatFormField, MatHint, MatIcon, MatIconButton, MatInput, MatLabel, MatOption, MatProgressBar, MatSelect, MatSuffix],
  providers: [provideNativeDateAdapter()],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './manpower-plan.page.html',
  styleUrl: './recruitment.scss',
  host: { class: 'plan-page', '[class.open]': 'drawer()' },
})
export class ManpowerPlanPage {
  private readonly api = inject(RecruitmentApi);
  private readonly auth = inject(AuthStore);

  protected readonly timelines = TIMELINES;
  protected readonly priorities = ['High', 'Medium', 'Low'];
  protected readonly pageSize = PAGE_SIZE;
  protected readonly loading = signal(true);
  protected readonly saving = signal(false);
  protected readonly error = signal('');
  protected readonly formError = signal('');
  protected readonly search = signal('');
  protected readonly financialYear = signal(currentFinancialYear());
  protected readonly departmentId = signal<number | ''>('');
  protected readonly branchId = signal<number | ''>('');
  protected readonly status = signal('');
  protected readonly tab = signal<'plans' | 'history'>('plans');
  protected readonly page = signal(1);
  protected readonly rows = signal<PlanRow[]>([]);
  protected readonly total = signal(0);
  protected readonly summary = signal<Record<string, unknown>>({});
  protected readonly history = signal<Record<string, unknown>[]>([]);
  protected readonly historyPage = signal(1);
  protected readonly historyPageSize = 10;
  protected readonly years = signal<string[]>([currentFinancialYear()]);
  protected readonly departments = signal<NamedOption[]>([]);
  protected readonly designationList = signal<NamedOption[]>([]);
  protected readonly branches = signal<NamedOption[]>([]);
  protected readonly drawer = signal(false);
  protected readonly decision = signal<{ plan: PlanRow; action: 'Approved' | 'Rejected' } | null>(null);
  protected decisionComment = '';
  protected readonly viewing = signal(false);
  protected readonly viewed = signal<PlanRow | null>(null);
  protected readonly canSalary = this.auth.hasPermission(RECRUITMENT_SALARY);
  protected form: PlanDraft = blankDraft();
  private readonly headcountVersion = signal(0);
  private readonly pickedDates = new Map<string, Date>();

  protected requiredHeadcount(): number {
    this.headcountVersion();
    return Number(this.form.plannedHeadcount ?? 0) - Number(this.form.existingHeadcount ?? 0);
  }

  protected touchHeadcount(): void {
    this.headcountVersion.update((version) => version + 1);
  }

  protected hiringDate(): Date | null {
    const value = this.form.expectedHiringDate;
    if (!value.trim()) return null;
    const day = value.slice(0, 10);
    const cached = this.pickedDates.get(day);
    if (cached) return cached;
    const parsed = new Date(`${day}T00:00:00`);
    if (Number.isNaN(parsed.getTime())) return null;
    this.pickedDates.set(day, parsed);
    return parsed;
  }

  protected setHiringDate(value: Date | null): void {
    if (!value || Number.isNaN(value.getTime())) {
      this.form.expectedHiringDate = '';
      return;
    }
    const month = String(value.getMonth() + 1).padStart(2, '0');
    const day = String(value.getDate()).padStart(2, '0');
    const next = `${value.getFullYear()}-${month}-${day}`;
    this.pickedDates.set(next, value);
    this.form.expectedHiringDate = next;
  }

  constructor() {
    this.api.lookups().subscribe({
      next: (data) => {
        this.departments.set(asOptions(data['departments']));
        this.designationList.set(asOptions(data['designations']));
        this.branches.set(asOptions(data['branches']));
      },
      error: (err) => this.error.set(problem(err, 'Departments, designations and branches could not be loaded.')),
    });
    this.reload();
  }

  protected reload(page = this.page()): void {
    this.page.set(page);
    this.loading.set(true);
    this.error.set('');
    this.api.list('/plans', {
      search: this.search().trim(),
      status: this.status(),
      financialYear: this.financialYear(),
      departmentId: this.departmentId() === '' ? undefined : String(this.departmentId()),
      branchId: this.branchId() === '' ? undefined : String(this.branchId()),
      page,
      pageSize: PAGE_SIZE,
    }).subscribe({
      next: (data) => {
        this.rows.set((data.items || []) as unknown as PlanRow[]);
        this.total.set(data.total ?? data.items?.length ?? 0);
        this.summary.set(data.summary || {});
        this.history.set(data.history || []);
        this.historyPage.set(1);
        const years = data.financialYears?.length ? data.financialYears : [currentFinancialYear()];
        if (!years.includes(this.financialYear())) years.unshift(this.financialYear());
        this.years.set(years);
        this.loading.set(false);
      },
      error: (err) => {
        this.rows.set([]);
        this.error.set(problem(err, 'Manpower plans could not be loaded.'));
        this.loading.set(false);
      },
    });
  }

  protected clearFilters(): void {
    this.search.set('');
    this.departmentId.set('');
    this.branchId.set('');
    this.status.set('');
    this.reload(1);
  }

  protected pages(): number[] {
    const count = Math.max(1, Math.ceil(this.total() / PAGE_SIZE));
    return Array.from({ length: count }, (_, index) => index + 1);
  }

  protected planCode(row: PlanRow): string {
    const year = (row.financialYear.match(/\d{4}/) || ['0000'])[0];
    return `MPP-${year}-${String(row.id).padStart(3, '0')}`;
  }

  protected money(value: unknown): string {
    if (value == null || value === '') return '—';
    const amount = Number(value);
    if (!Number.isFinite(amount)) return '—';
    if (amount >= 10000000) return `₹ ${(amount / 10000000).toFixed(2)} Cr`;
    if (amount >= 100000) return `₹ ${(amount / 100000).toFixed(2)} L`;
    return new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 }).format(amount);
  }

  protected kpi(key: string): string {
    const value = this.summary()[key];
    return key === 'approvedBudget' ? this.money(value ?? 0) : String(value ?? 0);
  }

  protected chip(status: string): string {
    const key = status.toLowerCase();
    if (key.includes('approv') && !key.includes('pending')) return 'chip chip-approved';
    if (key.includes('pending') || key.includes('return') || key.includes('sent back')) return 'chip chip-pending';
    if (key.includes('submit')) return 'chip chip-submitted';
    if (key.includes('reject')) return 'chip chip-rejected';
    return 'chip chip-draft';
  }

  protected historyCards(): HistoryCard[] {
    const cards = this.allHistoryCards();
    const start = (this.historyPage() - 1) * this.historyPageSize;
    return cards.slice(start, start + this.historyPageSize);
  }

  protected historyCardTotal(): number {
    return this.allHistoryCards().length;
  }

  protected historyPages(): number[] {
    const count = Math.max(1, Math.ceil(this.historyCardTotal() / this.historyPageSize));
    return Array.from({ length: count }, (_, index) => index + 1);
  }

  protected historyStatusIcon(status: string): string {
    const key = status.toLowerCase();
    if (key.includes('approv') && !key.includes('pending')) return 'check';
    if (key.includes('reject')) return 'close';
    if (key.includes('return')) return 'undo';
    return 'schedule';
  }

  private allHistoryCards(): HistoryCard[] {
    const grouped = new Map<string, Record<string, unknown>[]>();
    for (const row of this.history()) {
      const key = String(row['entityId'] ?? row['id']);
      grouped.set(key, [...(grouped.get(key) || []), row]);
    }
    return [...grouped.values()].map((rows) => this.toHistoryCard(rows));
  }

  private toHistoryCard(rows: Record<string, unknown>[]): HistoryCard {
    const first = rows[0];
    const yearText = String(first['financialYear'] || '');
    const year = (yearText.match(/\d{4}/) || ['0000'])[0];
    const actions = rows.map((row) => ({ row, action: this.historyAction(row) }));
    const latest = actions[0]?.action || '';
    const submit = actions.find((item) => item.action === 'Submitted' || item.action === 'Resubmitted');
    const decided = actions.find((item) => ['Approved', 'Rejected', 'Returned', 'On Hold'].includes(item.action));
    const awaiting = !['Approved', 'Rejected', 'Returned', 'On Hold'].includes(latest);
    const outcome = awaiting ? null : decided;
    const remarks = this.historyField(outcome?.row || submit?.row || first, 'remarks');
    const action = outcome?.action || 'Approved';
    return {
      id: String(first['entityId'] ?? first['id']),
      financialYear: yearText || 'Not Available',
      planCode: `MPP-${year}-${String(first['entityId'] ?? '').padStart(3, '0')}`,
      department: this.historyField(first, 'departmentName', 'department_name'),
      submitter: submit ? this.historyActor(submit.row) : null,
      decisionLabel: this.decisionTitle(action),
      decisionIcon: action === 'Rejected' ? 'cancel' : action === 'Returned' ? 'undo' : action === 'On Hold' ? 'pause_circle' : 'check_circle',
      decisionTone: action === 'Rejected' ? 'tone-reject' : action === 'Returned' || action === 'On Hold' ? 'tone-wait' : 'tone-decision',
      decider: outcome ? this.historyActor(outcome.row) : null,
      remarks: remarks === 'Not Available' ? '—' : remarks,
      status: awaiting ? 'Pending' : action,
    };
  }

  private historyActor(row: Record<string, unknown>): HistoryActor {
    const code = this.historyField(row, 'employeeCode', 'employee_code');
    const designation = this.historyField(row, 'designationName', 'designation_name');
    const meta = [code, designation].filter((part) => part !== 'Not Available').join(' · ');
    return {
      name: this.historyField(row, 'employeeName', 'employee_name'),
      meta: meta || 'Not Available',
      when: this.historyWhen(this.historyField(row, 'createdAt', 'created_at')),
    };
  }

  private historyWhen(value: string): string {
    const match = /^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}:\d{2}:\d{2})/.exec(value);
    if (!match) return value;
    const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    return `${match[3]}-${months[Number(match[2]) - 1]}-${match[1]} ${match[4]}`;
  }

  private decisionTitle(action: string): string {
    if (action === 'Rejected') return 'Rejected By';
    if (action === 'Returned') return 'Returned By';
    if (action === 'On Hold') return 'On Hold By';
    return 'Approved By';
  }

  protected historyAction(row: Record<string, unknown>): string {
    const label = String(row['actionLabel'] ?? row['action_label'] ?? '').trim();
    if (label) return label;
    const message = String(row['message'] ?? '').trim();
    if (message.startsWith('Approved')) return 'Approved';
    if (message.startsWith('Rejected')) return 'Rejected';
    if (message.startsWith('Sent Back')) return 'Returned';
    if (message.startsWith('On Hold')) return 'On Hold';
    if (/submitted/i.test(message)) return /again|resubmit/i.test(message) ? 'Resubmitted' : 'Submitted';
    if (/saved/i.test(message)) return 'Saved';
    return 'Not Available';
  }

  protected historyField(row: Record<string, unknown>, ...keys: string[]): string {
    for (const key of keys) {
      const text = row[key] == null ? '' : String(row[key]).trim();
      if (text) return text;
    }
    return 'Not Available';
  }

  protected priorityChip(priority: string): string {
    const key = priority.toLowerCase();
    if (key === 'high') return 'chip chip-high';
    if (key === 'low') return 'chip chip-low';
    return 'chip chip-medium';
  }

  protected designationChoices(): NamedOption[] {
    const departmentId = this.form.departmentId;
    const rows = this.designationList();
    if (!departmentId) return rows;
    const matched = rows.filter((row) => row.departmentId == null || row.departmentId === departmentId);
    return matched.length ? matched : rows;
  }

  protected open(plan?: PlanRow, view = false): void {
    this.viewing.set(view);
    this.viewed.set(plan && view ? plan : null);
    if (!view) this.decision.set(null);
    this.formError.set('');
    const editable = !plan || plan.status === 'Draft' || plan.status === 'Sent Back' || plan.status === 'Pending Approval';
    this.form = plan
      ? {
          id: editable ? plan.id : null,
          financialYear: plan.financialYear,
          departmentId: plan.departmentId,
          designationId: plan.designationId,
          branchId: plan.branchId,
          plannedHeadcount: plan.plannedHeadcount,
          existingHeadcount: plan.existingHeadcount,
          salaryBudget: plan.salaryBudget == null ? null : Number(plan.salaryBudget),
          priority: plan.priority,
          hiringTimeline: plan.timeline || '',
          expectedHiringDate: plan.expectedHiringDate || '',
          justification: plan.justification || '',
          remarks: plan.remarks || '',
        }
      : blankDraft();
    if (plan && !editable) {
      this.form.id = null;
      this.formError.set('Only a draft or a plan waiting for approval can be edited. This copy can be saved as a new draft.');
    }
    this.drawer.set(true);
  }

  protected close(): void {
    if (!this.saving()) {
      this.drawer.set(false);
      this.decision.set(null);
    }
  }

  protected onDepartment(departmentId: number): void {
    this.form.departmentId = departmentId;
    if (!this.designationChoices().some((row) => row.id === this.form.designationId)) this.form.designationId = null;
  }

  protected save(status: 'Draft' | 'Pending Approval'): void {
    const missing = this.missing();
    if (missing) {
      this.formError.set(missing);
      return;
    }
    const body: Record<string, unknown> = {
      financialYear: this.form.financialYear.trim(),
      departmentId: this.form.departmentId,
      designationId: this.form.designationId,
      branchId: this.form.branchId,
      plannedHeadcount: Number(this.form.plannedHeadcount),
      existingHeadcount: Number(this.form.existingHeadcount),
      requiredHeadcount: this.requiredHeadcount(),
      priority: this.form.priority,
      hiringTimeline: this.form.hiringTimeline,
      expectedHiringDate: this.form.expectedHiringDate || null,
      justification: this.form.justification.trim(),
      remarks: this.form.remarks.trim(),
      status,
    };
    if (this.canSalary) body['salaryBudget'] = Number(this.form.salaryBudget);
    this.saving.set(true);
    this.formError.set('');
    this.api.save('/plans', body, this.form.id ?? undefined).subscribe({
      next: () => {
        this.saving.set(false);
        this.drawer.set(false);
        this.reload(1);
      },
      error: (err) => {
        this.saving.set(false);
        this.formError.set(problem(err, 'The manpower plan could not be saved.'));
      },
    });
  }

  protected canEdit(row: PlanRow): boolean {
    const user = this.auth.user();
    return !!user
      && row.createdByUserId === user.id
      && (row.status === 'Draft' || row.status === 'Sent Back' || row.status === 'Pending Approval');
  }

  protected canDecide(row: PlanRow, permission: 'hr.recruitment.approve' | 'hr.recruitment.reject'): boolean {
    const user = this.auth.user();
    return row.status === 'Pending Approval'
      && user?.employeeId != null
      && row.pendingApproverId === user.employeeId
      && row.createdByUserId !== user.id
      && this.auth.hasPermission(permission);
  }

  protected askDecision(plan: PlanRow, action: 'Approved' | 'Rejected'): void {
    this.open(plan, true);
    this.decisionComment = '';
    this.formError.set('');
    this.decision.set({ plan, action });
  }

  protected confirmDecision(): void {
    const current = this.decision();
    if (!current) return;
    if (current.action === 'Rejected' && !this.decisionComment.trim()) {
      this.formError.set('A comment is required to reject.');
      return;
    }
    this.saving.set(true);
    this.formError.set('');
    this.api.post(`/plans/${current.plan.id}/decide`, { action: current.action, comments: this.decisionComment.trim() }).subscribe({
      next: () => {
        this.saving.set(false);
        this.decision.set(null);
        this.drawer.set(false);
        this.reload(this.page());
      },
      error: (err) => {
        this.saving.set(false);
        this.formError.set(problem(err, 'The decision could not be saved.'));
      },
    });
  }

  private missing(): string {
    const form = this.form;
    if (!form.financialYear.trim()) return 'Enter the financial year.';
    if (!form.departmentId) return 'Select a department.';
    if (!form.designationId) return 'Select a designation.';
    if (!form.branchId) return 'Select a branch.';
    if (form.plannedHeadcount == null || Number(form.plannedHeadcount) < 0) return 'Enter the planned headcount.';
    if (form.existingHeadcount == null || Number(form.existingHeadcount) < 0) return 'Enter the existing headcount.';
    if (Number(form.existingHeadcount) > Number(form.plannedHeadcount)) return 'Existing headcount cannot exceed planned headcount.';
    if (this.canSalary && (form.salaryBudget == null || Number(form.salaryBudget) < 0)) return 'Enter the annual salary budget.';
    if (!form.priority) return 'Select a priority.';
    if (!form.hiringTimeline) return 'Select the hiring timeline.';
    if (!form.justification.trim()) return 'Enter the business justification.';
    if (!form.remarks.trim()) return 'Enter remarks.';
    return '';
  }
}
