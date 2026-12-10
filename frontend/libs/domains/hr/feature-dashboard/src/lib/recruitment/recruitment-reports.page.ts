import { NgTemplateOutlet } from '@angular/common';
import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButton } from '@angular/material/button';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatOption, MatSelect } from '@angular/material/select';
import { AuthStore } from '@trishul/core-auth';
import { RecruitmentApi, RecruitmentFilters } from '@trishul/hr-data-access';

interface ChartRow { label: string; value: number }
interface Option { id: number; name: string }
interface SavedReport { name: string; code: string; columns: string[] }

const CATEGORIES = [
  { key: 'summary', label: 'Recruitment Summary', icon: 'insights', code: 'requisitions' },
  { key: 'department', label: 'Department-wise Hiring', icon: 'apartment', code: 'department' },
  { key: 'branch', label: 'Branch-wise Hiring', icon: 'location_on', code: 'branch' },
  { key: 'vacancies', label: 'Open Vacancies', icon: 'work_outline', code: 'vacancies' },
  { key: 'pipeline', label: 'Candidate Pipeline', icon: 'filter_alt', code: 'applications' },
  { key: 'interviews', label: 'Interview Results', icon: 'event', code: 'interviews' },
  { key: 'offers', label: 'Offer Acceptance', icon: 'description', code: 'offer-acceptance' },
  { key: 'time', label: 'Time to Hire', icon: 'schedule', code: 'time-to-hire' },
  { key: 'sources', label: 'Source Effectiveness', icon: 'campaign', code: 'sources' },
  { key: 'plans', label: 'Manpower Plan vs Actual', icon: 'event_note', code: 'plans' },
] as const;

const REPORT_CODES = [
  'manpower-requests', 'requisitions', 'vacancies', 'applications', 'sources', 'screening',
  'interviews', 'feedback', 'selection', 'offers', 'offer-acceptance', 'prejoining',
  'onboarding', 'joiners', 'recruiters', 'time-to-hire', 'cost', 'department', 'monthly', 'funnel',
];

const STORE = 'trishul.recruitment.saved-reports';

@Component({
  selector: 'trishul-recruitment-reports-page',
  imports: [FormsModule, NgTemplateOutlet, MatButton, MatFormField, MatIcon, MatInput, MatLabel, MatOption, MatProgressBar, MatSelect],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './recruitment-reports.page.html',
  styleUrl: './recruitment.scss',
  host: { class: 'rep-page' },
})
export class RecruitmentReportsPage {
  private readonly api = inject(RecruitmentApi);
  private readonly auth = inject(AuthStore);
  protected readonly categories = CATEGORIES;
  protected readonly reportCodes = REPORT_CODES;
  protected readonly canExport = this.auth.hasPermission('hr.recruitment.export');
  protected readonly tab = signal<'standard' | 'analytics' | 'custom'>('standard');
  protected readonly category = signal<(typeof CATEGORIES)[number]>(CATEGORIES[0]);
  protected readonly loading = signal(true);
  protected readonly error = signal('');
  protected readonly dashboard = signal<Record<string, unknown>>({});
  protected readonly summaries = signal<Record<string, unknown>>({});
  protected readonly rows = signal<Record<string, unknown>[]>([]);
  protected readonly note = signal('');
  protected readonly columns = signal<string[]>([]);
  protected readonly page = signal(1);
  protected readonly pageSize = 5;
  protected readonly departments = signal<Option[]>([]);
  protected readonly branches = signal<Option[]>([]);
  protected readonly designations = signal<Option[]>([]);
  protected readonly departmentId = signal('');
  protected readonly branchId = signal('');
  protected readonly designationId = signal('');
  protected readonly status = signal('');
  protected readonly from = signal('');
  protected readonly to = signal('');
  protected readonly customCode = signal(REPORT_CODES[0]);
  protected readonly picked = signal<string[]>([]);
  protected readonly savedName = signal('');
  protected readonly saved = signal<SavedReport[]>(this.readSaved());

  constructor() {
    this.api.lookups().subscribe({
      next: (data) => {
        this.departments.set(this.options(data['departments']));
        this.branches.set(this.options(data['branches']));
        this.designations.set(this.options(data['designations']));
      },
    });
    this.generate();
  }

  protected kpis(): { label: string; value: unknown; tone: string; icon: string; key: string }[] {
    const kpis = (this.dashboard()['kpis'] as Record<string, unknown>) || {};
    const conducted = this.summaries()['interviewsCompleted'];
    return [
      ['Total Requisitions', kpis['totalRequisitions'], 'kpi-blue', 'assignment', 'summary'],
      ['Open Positions', kpis['approvedVacancies'], 'kpi-amber', 'work', 'vacancies'],
      ['Total Candidates', kpis['candidates'], 'kpi-green', 'groups', 'pipeline'],
      ['Interviews Conducted', conducted ?? 0, 'kpi-lilac', 'event', 'interviews'],
      ['Offers Released', kpis['offersReleased'], 'kpi-rose', 'description', 'offers'],
      ['Hires Completed', kpis['positionsFilled'], 'kpi-violet', 'how_to_reg', 'plans'],
    ].map(([label, value, tone, icon, category]) => ({
      label: String(label), value: value ?? 0, tone: String(tone), icon: String(icon), key: String(category),
    }));
  }

  protected chooseKpi(key: string): void {
    const match = CATEGORIES.find((item) => item.key === key);
    if (!match) return;
    this.tab.set('standard');
    this.pick(match);
  }

  protected pick(item: (typeof CATEGORIES)[number]): void {
    this.category.set(item);
    this.page.set(1);
    this.loadReport();
  }

  protected generate(): void {
    this.loading.set(true);
    this.error.set('');
    this.page.set(1);
    this.api.get('/summaries').subscribe({ next: (data) => this.summaries.set(data) });
    this.api.dashboard(this.filters()).subscribe({
      next: (data) => {
        this.dashboard.set(data);
        this.loading.set(false);
        if (this.category().code === 'branch') this.loadReport();
      },
      error: () => {
        this.error.set('The recruitment figures could not be loaded.');
        this.loading.set(false);
      },
    });
    if (this.tab() === 'custom') this.loadCustom();
    else if (this.category().code !== 'branch') this.loadReport();
  }

  protected clear(): void {
    this.departmentId.set('');
    this.branchId.set('');
    this.designationId.set('');
    this.status.set('');
    this.from.set('');
    this.to.set('');
    this.generate();
  }

  protected series(key: string): ChartRow[] {
    return ((this.dashboard()[key] as ChartRow[]) || []).map((row) => ({
      label: String(row.label ?? '—'),
      value: Number(row.value ?? 0),
    }));
  }

  protected max(rows: ChartRow[]): number {
    return Math.max(1, ...rows.map((row) => row.value));
  }

  protected total(rows: ChartRow[]): number {
    return rows.reduce((sum, row) => sum + row.value, 0);
  }

  protected donut(): string {
    const rows = this.series('funnel');
    const sum = this.total(rows);
    if (!sum) return 'conic-gradient(#e2e8f0 0 100%)';
    const colors = ['#3b82f6', '#22c55e', '#f59e0b', '#8b5cf6', '#ec4899', '#14b8a6', '#64748b'];
    let cursor = 0;
    const stops = rows.map((row, index) => {
      const start = cursor;
      cursor += (row.value / sum) * 100;
      return `${colors[index % colors.length]} ${start}% ${cursor}%`;
    });
    return `conic-gradient(${stops.join(',')})`;
  }

  protected points(): string {
    const rows = this.series('monthlyHiring');
    if (!rows.length) return '';
    const peak = this.max(rows);
    return rows.map((row, index) => {
      const x = rows.length === 1 ? 50 : (index / (rows.length - 1)) * 100;
      const y = 100 - (row.value / peak) * 80;
      return `${x},${y}`;
    }).join(' ');
  }

  protected visibleRows(): Record<string, unknown>[] {
    const term = this.designationName().toLowerCase();
    return this.rows().filter((row) => {
      if (this.status() && String(row['status'] || '') !== this.status()) return false;
      if (term) {
        const text = `${row['jobTitle'] || ''} ${row['designationName'] || ''} ${row['name'] || ''}`.toLowerCase();
        if (!text.includes(term)) return false;
      }
      const date = this.rowDate(row);
      if (this.from() && date && date < this.from()) return false;
      if (this.to() && date && date > this.to()) return false;
      return true;
    });
  }

  protected pageRows(): Record<string, unknown>[] {
    const start = (this.page() - 1) * this.pageSize;
    return this.visibleRows().slice(start, start + this.pageSize);
  }

  protected pages(): number[] {
    return Array.from({ length: Math.max(1, Math.ceil(this.visibleRows().length / this.pageSize)) }, (_, index) => index + 1);
  }

  protected shownColumns(): string[] {
    if (this.tab() === 'custom' && this.picked().length) {
      return this.picked().filter((column) => this.columns().includes(column));
    }
    return this.columns();
  }

  protected label(column: string): string {
    return column.replace(/([A-Z])/g, ' $1').replace(/^./, (letter) => letter.toUpperCase());
  }

  protected cell(row: Record<string, unknown>, column: string): string {
    const value = row[column];
    return value == null ? '' : String(value);
  }

  protected export(): void {
    const code = this.tab() === 'custom' ? this.customCode() : this.category().code;
    if (code === 'plans' || code === 'branch') return;
    this.api.export(code).subscribe({
      next: (blob) => {
        const link = document.createElement('a');
        link.href = URL.createObjectURL(blob);
        link.download = `${code}.xlsx`;
        link.click();
        URL.revokeObjectURL(link.href);
      },
      error: () => this.error.set('The report could not be exported.'),
    });
  }

  protected toggleColumn(column: string): void {
    const current = this.picked();
    this.picked.set(current.includes(column) ? current.filter((item) => item !== column) : [...current, column]);
  }

  protected runCustom(): void {
    this.loadCustom();
  }

  protected saveCustom(): void {
    const name = this.savedName().trim();
    if (!name) {
      this.error.set('Enter a name for this report.');
      return;
    }
    const next = [...this.saved().filter((item) => item.name !== name), { name, code: this.customCode(), columns: this.picked() }];
    this.saved.set(next);
    localStorage.setItem(STORE, JSON.stringify(next));
    this.savedName.set('');
  }

  protected runSaved(item: SavedReport): void {
    this.customCode.set(item.code);
    this.picked.set(item.columns);
    this.loadCustom();
  }

  private loadReport(): void {
    const code = this.category().code;
    if (code === 'branch') {
      const rows = this.series('vacanciesByBranch').map((row) => ({ branch: row.label, openVacancies: row.value }));
      this.rows.set(rows);
      this.columns.set(rows[0] ? Object.keys(rows[0]) : ['branch', 'openVacancies']);
      this.note.set('Open vacancies grouped by branch from the recruitment dashboard.');
      return;
    }
    if (code === 'plans') {
      this.api.list('/plans', { ...this.filters(), pageSize: 100 }).subscribe({
        next: (data) => this.setRows(data.items || [], 'Planned headcount compared with hires already recorded against matching requisitions.'),
        error: () => this.error.set('The manpower plan report could not be loaded.'),
      });
      return;
    }
    this.api.get(`/reports/${code}`).subscribe({
      next: (data) => this.setRows((data['rows'] as Record<string, unknown>[]) || [], String(data['note'] || '')),
      error: () => this.error.set('The report could not be loaded.'),
    });
  }

  private loadCustom(): void {
    this.api.get(`/reports/${this.customCode()}`).subscribe({
      next: (data) => {
        this.setRows((data['rows'] as Record<string, unknown>[]) || [], String(data['note'] || ''));
        if (!this.picked().length) this.picked.set(this.columns());
      },
      error: () => this.error.set('The custom report could not be loaded.'),
    });
  }

  private setRows(rows: Record<string, unknown>[], note: string): void {
    this.rows.set(rows);
    this.columns.set(rows[0] ? Object.keys(rows[0]).slice(0, 12) : []);
    this.note.set(note);
  }

  private filters(): RecruitmentFilters {
    return {
      departmentId: this.departmentId() || undefined,
      branchId: this.branchId() || undefined,
      status: this.status() || undefined,
    };
  }

  private designationName(): string {
    return this.designations().find((item) => String(item.id) === this.designationId())?.name || '';
  }

  private rowDate(row: Record<string, unknown>): string {
    const value = row['openDate'] || row['appliedOn'] || row['interviewDate'] || row['joiningDate'] || row['requestDate'] || row['createdAt'];
    return value ? String(value).slice(0, 10) : '';
  }

  private options(value: unknown): Option[] {
    return Array.isArray(value) ? value.filter((item) => item && typeof item.id === 'number') : [];
  }

  private readSaved(): SavedReport[] {
    try {
      const parsed = JSON.parse(localStorage.getItem(STORE) || '[]');
      return Array.isArray(parsed) ? parsed : [];
    } catch {
      return [];
    }
  }
}
