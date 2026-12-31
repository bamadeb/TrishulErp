import { ChangeDetectionStrategy, Component, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatFormField, MatLabel, MatPrefix } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatProgressBar } from '@angular/material/progress-bar';
import { RouterLink } from '@angular/router';
import { AuthStore } from '@trishul/core-auth';
import { PerformanceApi } from '@trishul/hr-data-access';
import { PerformancePageHeader } from './performance.ui';

interface Row {
  [key: string]: unknown;
}

const QUARTERS = ['Q1', 'Q2', 'Q3', 'Q4'] as const;
const SCORING_METHODS = [
  { id: 'fixed_slabs', label: 'Fixed scoring slabs' },
  { id: 'percent_slabs', label: 'Percentage-based scoring' },
  { id: 'prorata', label: 'Pro-rata scoring' },
  { id: 'target_achievement', label: 'Target achievement scoring' },
  { id: 'manual', label: 'Manual manager scoring' },
] as const;

/** Dynamic Goal Template Builder. Reuses existing KRA, KPA, KPI, and competency masters. */
@Component({
  selector: 'trishul-goal-template-page',
  imports: [
    FormsModule,
    MatButton,
    MatIconButton,
    MatFormField,
    MatIcon,
    MatInput,
    MatLabel,
    MatOption,
    MatPrefix,
    MatProgressBar,
    MatSelect,
    PerformancePageHeader,
    RouterLink,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './goal-template.page.html',
  styleUrl: './goal-template.page.scss',
})
export class GoalTemplatePage implements OnInit {
  private readonly api = inject(PerformanceApi);
  private readonly auth = inject(AuthStore);

  protected readonly loading = signal(false);
  protected readonly busy = signal(false);
  protected readonly error = signal('');
  protected readonly message = signal('');
  protected readonly schemaReady = signal(true);
  protected readonly rows = signal<Row[]>([]);
  protected readonly departments = signal<Row[]>([]);
  protected readonly designations = signal<Row[]>([]);
  protected readonly employees = signal<Row[]>([]);
  protected readonly financialYears = signal<string[]>([]);
  protected readonly kras = signal<Row[]>([]);
  protected readonly kpas = signal<Row[]>([]);
  protected readonly kpis = signal<Row[]>([]);
  protected readonly competencies = signal<Row[]>([]);
  protected readonly masterMessages = signal<string[]>([]);
  protected readonly masterPaths = signal<Row>({});
  protected readonly allocation = signal<Row>({});
  protected readonly search = signal('');
  protected readonly financialYear = signal(this.currentYear());
  protected readonly departmentId = signal<number | ''>('');
  protected readonly designationId = signal<number | ''>('');
  protected readonly appraisalType = signal('All');
  protected readonly status = signal('');
  protected readonly page = signal(1);
  protected readonly pageSize = signal(10);
  protected readonly selected = signal<Row | null>(null);
  protected readonly detailTab = signal<'details' | 'employees' | 'history'>('details');
  protected readonly editorOpen = signal(false);
  protected readonly viewOnly = signal(false);
  protected readonly wizardStep = signal<1 | 2 | 3 | 4>(1);
  protected readonly editingKpi = signal<Row | null>(null);
  protected readonly selectedEmployeeIds = signal<number[]>([]);
  protected readonly applicableSearch = signal('');
  protected draft: Row = this.blank();
  protected pickerKraId: number | '' = '';
  protected pickerKpaId: number | '' = '';
  protected pickerKpiId: number | '' = '';
  protected readonly canConfigure = this.auth.hasPermission('hr.performance.configure');
  protected readonly quarters = QUARTERS;
  protected readonly scoringMethods = SCORING_METHODS;
  protected readonly measureTypes = ['Percentage', 'Count', 'Hours', 'Score', 'Number', 'Rating'];
  protected readonly directions = ['Higher is Better', 'Lower is Better', 'Exact Target'];

  ngOnInit(): void {
    this.reload();
  }

  protected filteredRows(): Row[] {
    const year = this.financialYear();
    const type = this.appraisalType();
    return this.rows().filter((row) => {
      const yearOk = !year || String(row['financialYear'] || '') === year;
      const typeOk = !type || type === 'All' || String(row['appraisalType'] || 'Quarterly') === type;
      return yearOk && typeOk;
    });
  }

  protected pagedRows(): Row[] {
    const start = (this.page() - 1) * this.pageSize();
    return this.filteredRows().slice(start, start + this.pageSize());
  }

  protected pageCount(): number {
    return Math.max(1, Math.ceil(this.filteredRows().length / this.pageSize()));
  }

  protected pageFrom(): number {
    return this.filteredRows().length ? (this.page() - 1) * this.pageSize() + 1 : 0;
  }

  protected pageTo(): number {
    return Math.min(this.page() * this.pageSize(), this.filteredRows().length);
  }

  protected filterDesignations(): Row[] {
    const departmentId = Number(this.departmentId() || 0);
    return this.designations().filter((item) => {
      const mapped = Number(item['departmentId'] || 0);
      return item['isActive'] !== false && (!mapped || !departmentId || mapped === departmentId);
    });
  }

  protected departmentDesignations(): Row[] {
    const departmentId = Number(this.draft['departmentId'] || 0);
    if (!departmentId) return [];
    const used = new Set(
      this.employees()
        .filter((item) => Number(item['departmentId'] || 0) === departmentId)
        .map((item) => Number(item['designationId'] || 0))
        .filter((id) => id > 0),
    );
    return this.designations().filter((item) => {
      const mapped = Number(item['departmentId'] || 0);
      return item['isActive'] !== false && (used.has(Number(item['id'])) || mapped === departmentId);
    });
  }

  protected departmentEmployees(): Row[] {
    const departmentId = Number(this.draft['departmentId'] || this.selected()?.['departmentId'] || 0);
    const designationId = Number(this.draft['designationId'] || this.selected()?.['designationId'] || 0);
    if (!departmentId) return [];
    return this.employees().filter((item) => {
      const sameDepartment = Number(item['departmentId'] || 0) === departmentId;
      const sameDesignation = !designationId || Number(item['designationId'] || 0) === designationId;
      return sameDepartment && sameDesignation;
    });
  }

  protected applicableEmployees(): Row[] {
    const query = this.applicableSearch().trim().toLowerCase();
    return this.departmentEmployees().filter((item) => {
      if (!query) return true;
      return `${item['employeeCode'] || ''} ${item['name'] || ''} ${item['designationName'] || ''}`.toLowerCase().includes(query);
    });
  }

  protected wizardTitle(): string {
    if (this.viewOnly()) return 'View Goal Template';
    return this.draft['id'] ? 'Edit Goal Template' : 'Create Goal Template';
  }

  protected draftDepartmentName(): string {
    return String(this.departments().find((item) => Number(item['id']) === Number(this.draft['departmentId'] || 0))?.['name'] || '—');
  }

  protected draftDesignationName(): string {
    return String(this.designations().find((item) => Number(item['id']) === Number(this.draft['designationId'] || 0))?.['name'] || '—');
  }

  protected templateKras(): Row[] {
    return (this.draft['kras'] as Row[]) || [];
  }

  protected templateBehaviours(): Row[] {
    return (this.draft['behaviours'] as Row[]) || [];
  }

  protected selectedKras(): Row[] {
    return ((this.selected()?.['kras'] as Row[]) || []);
  }

  protected selectedBehaviours(): Row[] {
    return ((this.selected()?.['behaviours'] as Row[]) || []);
  }

  protected selectedEmployees(): Row[] {
    return ((this.selected()?.['employees'] as Row[]) || []);
  }

  protected selectedVersions(): Row[] {
    return ((this.selected()?.['versions'] as Row[]) || []);
  }

  protected kpasOf(kra: Row): Row[] {
    return (kra['kpas'] as Row[]) || [];
  }

  protected kpisOf(parent: Row): Row[] {
    return (parent['kpis'] as Row[]) || [];
  }

  protected usedKpiIds(): Set<number> {
    return new Set(this.templateKras().flatMap((kra) => [
      ...this.kpisOf(kra).map((kpi) => Number(kpi['libraryKpiId'] || 0)),
      ...this.kpasOf(kra).flatMap((kpa) => this.kpisOf(kpa).map((kpi) => Number(kpi['libraryKpiId'] || 0))),
    ]));
  }

  protected structureRows(kras: Row[]): Array<{ kra: Row; kpa: Row | null; kpi: Row | null; kraIndex: number; kpaIndex: number; kpiIndex: number; showKra: boolean; showKpa: boolean; direct: boolean }> {
    const rows: Array<{ kra: Row; kpa: Row | null; kpi: Row | null; kraIndex: number; kpaIndex: number; kpiIndex: number; showKra: boolean; showKpa: boolean; direct: boolean }> = [];
    kras.forEach((kra, kraIndex) => {
      const direct = this.kpisOf(kra);
      const kpas = this.kpasOf(kra);
      let shownKra = false;
      direct.forEach((kpi, kpiIndex) => {
        rows.push({ kra, kpa: null, kpi, kraIndex, kpaIndex: -1, kpiIndex, showKra: !shownKra, showKpa: true, direct: true });
        shownKra = true;
      });
      if (!kpas.length && !direct.length) {
        rows.push({ kra, kpa: null, kpi: null, kraIndex, kpaIndex: 0, kpiIndex: 0, showKra: true, showKpa: true, direct: true });
        return;
      }
      kpas.forEach((kpa, kpaIndex) => {
        const kpis = this.kpisOf(kpa);
        if (!kpis.length) {
          rows.push({ kra, kpa, kpi: null, kraIndex, kpaIndex, kpiIndex: 0, showKra: !shownKra, showKpa: true, direct: false });
          shownKra = true;
          return;
        }
        kpis.forEach((kpi, kpiIndex) => {
          rows.push({
            kra,
            kpa,
            kpi,
            kraIndex,
            kpaIndex,
            kpiIndex,
            showKra: !shownKra,
            showKpa: kpiIndex === 0,
            direct: false,
          });
          shownKra = true;
        });
      });
    });
    return rows;
  }

  protected kraRowSpan(kra: Row): number {
    const direct = this.kpisOf(kra).length;
    const nested = this.kpasOf(kra).reduce((sum, kpa) => sum + Math.max(1, this.kpisOf(kpa).length), 0);
    return Math.max(1, direct + nested);
  }

  protected kpaRowSpan(kpa: Row): number {
    return Math.max(1, this.kpisOf(kpa).length);
  }

  protected departmentKras(): Row[] {
    const used = new Set(this.templateKras().map((item) => Number(item['kraId'] || 0)));
    return this.kras().filter((item) => item['isActive'] !== false && !used.has(Number(item['id'])));
  }

  protected kpasForSelectedKra(): Row[] {
    const kra = this.templateKras().find((item) => Number(item['kraId']) === Number(this.pickerKraId || 0));
    if (!kra) return [];
    const used = new Set(this.kpasOf(kra).map((item) => Number(item['kpaId'] || 0)));
    return this.kpas().filter((item) => item['isActive'] !== false && Number(item['kraId'] || 0) === Number(kra['kraId'] || 0) && !used.has(Number(item['id'])));
  }

  protected kpisForSelection(): Row[] {
    const used = this.usedKpiIds();
    const kraId = Number(this.pickerKraId || 0);
    const kpaId = Number(this.pickerKpaId || 0);
    return this.kpis().filter((item) => {
      if (item['isActive'] === false || used.has(Number(item['id']))) return false;
      if (kpaId) return Number(item['kpaId'] || 0) === kpaId;
      return Number(item['kraId'] || 0) === kraId && !item['kpaId'];
    });
  }

  protected availableBehaviours(): Row[] {
    const used = new Set(this.templateBehaviours().map((item) => Number(item['competencyId'] || 0)));
    return this.competencies().filter((item) => item['isActive'] !== false && !used.has(Number(item['id'])));
  }

  protected kraWeightTotal(kras = this.templateKras()): number {
    return kras.reduce((sum, item) => sum + Number(item['weight'] || 0), 0);
  }

  protected kpiWeightTotal(kras = this.templateKras()): number {
    return kras.reduce((sum, kra) => sum + this.kpisOf(kra).reduce((kpiSum, kpi) => kpiSum + Number(kpi['weight'] || 0), 0) + this.kpasOf(kra).reduce((kpaSum, kpa) => kpaSum + this.kpisOf(kpa).reduce((kpiSum, kpi) => kpiSum + Number(kpi['weight'] || 0), 0), 0), 0);
  }

  protected behaviourTotal(items = this.templateBehaviours()): number {
    return items.reduce((sum, item) => sum + Number(item['weight'] || 0), 0);
  }

  protected performanceWeight(): number {
    return 80;
  }

  protected behaviourWeight(): number {
    return 20;
  }

  protected overallTotal(): number {
    return this.kraWeightTotal() + this.behaviourTotal();
  }

  protected structureMessages(): string[] {
    if (this.masterMessages().length) return this.masterMessages();
    if (!this.draft['departmentId'] || !this.draft['designationId']) return [];
    const messages: string[] = [];
    if (!this.kras().length) messages.push('No active KRA is available for this department. Configure KRA Master before creating the template.');
    if (!this.kpis().length) messages.push('No active KPI is available under an active KRA for this department. Configure KRA Master and KPI Master before creating the template.');
    if (!this.competencies().length) messages.push('No active behavioural assessment record is available. Configure Behavioural Assessment Master before publishing.');
    return messages;
  }

  protected validationErrors(): string[] {
    const errors = [...this.structureMessages()];
    if (Math.abs(this.kraWeightTotal() - this.performanceWeight()) > 0.01) {
      errors.push(`KRA weightage must equal Employee Performance of ${this.performanceWeight()}. Current total is ${this.kraWeightTotal()}.`);
    }
    if (Math.abs(this.kpiWeightTotal() - this.performanceWeight()) > 0.01) {
      errors.push(`KPI weightage must equal Employee Performance of ${this.performanceWeight()}. Current total is ${this.kpiWeightTotal()}.`);
    }
    if (Math.abs(this.behaviourTotal() - this.behaviourWeight()) > 0.01) {
      errors.push(`Behavioural Assessment must total ${this.behaviourWeight()}. Current total is ${this.behaviourTotal()}.`);
    }
    for (const kra of this.templateKras()) {
      const kpiTotal = this.kpisOf(kra).reduce((sum, kpi) => sum + Number(kpi['weight'] || 0), 0)
        + this.kpasOf(kra).reduce((sum, kpa) => sum + this.kpisOf(kpa).reduce((kpiSum, kpi) => kpiSum + Number(kpi['weight'] || 0), 0), 0);
      if (Math.abs(kpiTotal - Number(kra['weight'] || 0)) > 0.01) {
        errors.push(`KPI weightage under ${kra['kraName']} must equal the KRA weightage of ${kra['weight']}. Current total is ${kpiTotal}.`);
      }
    }
    return errors;
  }

  protected yearLabel(year: unknown): string {
    return String(year || '').replace('-', ' – ');
  }

  protected pillClass(name: unknown): string {
    const text = String(name || '').toLowerCase();
    if (text.includes('service')) return 'pill service';
    if (text.includes('part')) return 'pill parts';
    if (text.includes('sale')) return 'pill sales';
    return 'pill';
  }

  protected statusClass(status: unknown): string {
    if (status === 'Active') return 'state on';
    if (status === 'Draft') return 'state draft';
    return 'state off';
  }

  protected masterPath(key: string, fallback: string): string {
    return String(this.masterPaths()[key] || fallback);
  }

  protected scoringLabel(method: unknown): string {
    return this.scoringMethods.find((item) => item.id === method)?.label || String(method || '—');
  }

  protected slabText(kpi: Row | null): string {
    const slabs = (kpi?.['scoringSlabs'] as Row[]) || [];
    if (!slabs.length) return kpi?.['scoringMethod'] === 'manual' ? 'Manager scoring' : '—';
    return slabs.map((item) => `${item['label'] || ''} = ${item['score'] ?? ''}`).join('; ');
  }

  protected reload(): void {
    this.loading.set(true);
    this.error.set('');
    this.api.get('/dashboard').subscribe({
      next: (data) => {
        this.departments.set((data['departments'] as Row[]) || []);
        this.designations.set((data['designations'] as Row[]) || []);
        const years = (data['financialYears'] as string[]) || [];
        if (years.length && !this.financialYears().length) this.financialYears.set(years);
      },
    });
    this.api.get('/goal-templates', {
      search: this.search(),
      departmentId: this.departmentId(),
      designationId: this.designationId(),
      status: this.status(),
      financialYear: this.financialYear(),
      appraisalType: this.appraisalType(),
    }).subscribe({
      next: (data) => {
        this.schemaReady.set(data['schemaReady'] !== false);
        this.rows.set((data['items'] as Row[]) || []);
        this.employees.set((data['employees'] as Row[]) || []);
        this.financialYears.set((data['financialYears'] as string[]) || this.financialYears());
        if (data['message']) this.message.set(String(data['message']));
        else if (this.schemaReady()) this.message.set('');
        this.page.set(1);
        this.loading.set(false);
        const selectedId = Number(this.selected()?.['id'] || 0);
        if (selectedId) this.openDetails({ id: selectedId });
      },
      error: (err) => {
        this.loading.set(false);
        this.schemaReady.set(false);
        this.error.set(err?.error?.detail || 'Goal Templates could not be loaded.');
      },
    });
  }

  protected applyFilters(): void {
    this.page.set(1);
    this.reload();
  }

  protected setYear(year: string): void {
    this.financialYear.set(year);
    this.applyFilters();
  }

  protected open(row?: Row, view = false): void {
    this.viewOnly.set(view);
    this.draft = row ? { ...row, kras: (row['kras'] as Row[]) || [], behaviours: (row['behaviours'] as Row[]) || [] } : this.blank();
    if (!row) {
      this.draft['financialYear'] = this.financialYear() || this.currentYear();
      this.setYearDates(String(this.draft['financialYear']));
    }
    this.editorOpen.set(true);
    this.wizardStep.set(1);
    this.editingKpi.set(null);
    this.error.set('');
    this.draft['appraisalType'] = this.draft['appraisalType'] || 'Quarterly';
    this.selectedEmployeeIds.set(this.departmentEmployees().map((item) => Number(item['id'])));
    this.loadAllocation();
    if (row?.['id']) {
      this.api.get(`/goal-templates/${row['id']}`).subscribe({
        next: (data) => {
          this.draft = {
            ...data,
            effectiveFrom: String(data['effectiveFrom'] || '').slice(0, 10),
            effectiveTo: String(data['effectiveTo'] || '').slice(0, 10),
            kras: (data['kras'] as Row[]) || [],
            behaviours: (data['behaviours'] as Row[]) || [],
          };
          this.allocation.set((data['allocation'] as Row) || {});
          this.applyMasters((data['allocation'] as Row) || {});
        },
        error: (err) => this.error.set(err?.error?.detail || 'The goal template could not be opened.'),
      });
    }
  }

  protected openDetails(row: Row): void {
    this.detailTab.set('details');
    this.selected.set({ ...row, kras: (row['kras'] as Row[]) || [] });
    if (!row['id']) return;
    this.api.get(`/goal-templates/${row['id']}`).subscribe({
      next: (data) => {
        this.selected.set(data);
        this.selectedEmployeeIds.set(((data['employees'] as Row[]) || []).map((item) => Number(item['id'])));
      },
      error: (err) => this.error.set(err?.error?.detail || 'The goal template could not be opened.'),
    });
  }

  protected backToList(): void {
    this.selected.set(null);
    this.detailTab.set('details');
  }

  protected close(): void {
    this.editorOpen.set(false);
    this.viewOnly.set(false);
    this.wizardStep.set(1);
    this.editingKpi.set(null);
    this.error.set('');
    this.draft = this.blank();
  }

  protected detailsReady(): boolean {
    return Boolean(String(this.draft['name'] || '').trim() && this.draft['financialYear'] && this.draft['departmentId'] && this.draft['designationId']);
  }

  protected goStep(step: number): void {
    const next = (step < 1 ? 1 : step > 4 ? 4 : step) as 1 | 2 | 3 | 4;
    this.openStep(next);
  }

  private openStep(step: 1 | 2 | 3 | 4): void {
    if (step > 1 && !this.detailsReady()) {
      this.error.set('Enter the template name, financial year, department, and designation.');
      this.wizardStep.set(1);
      return;
    }
    this.error.set('');
    this.wizardStep.set(step);
    if (step > 1) this.loadAllocation();
  }

  protected onAppraisalTypeChange(): void {
    this.draft['departmentId'] = '';
    this.draft['designationId'] = '';
    this.draft['kras'] = [];
    this.draft['behaviours'] = [];
    this.loadAllocation();
  }

  protected onScopeChange(): void {
    this.draft['designationId'] = '';
    this.draft['kras'] = [];
    this.draft['behaviours'] = [];
    this.draft['name'] = this.draft['name'] || this.defaultName();
    this.loadAllocation();
  }

  protected onDesignationChange(): void {
    this.draft['kras'] = [];
    this.draft['behaviours'] = [];
    if (!this.draft['name']) this.draft['name'] = this.defaultName();
    this.selectedEmployeeIds.set(this.departmentEmployees().map((item) => Number(item['id'])));
    this.loadAllocation();
  }

  protected onDraftYear(year: string): void {
    this.draft['financialYear'] = year;
    this.setYearDates(year);
  }

  protected addKra(): void {
    const kra = this.kras().find((item) => Number(item['id']) === Number(this.pickerKraId || 0));
    if (!kra) {
      this.error.set(this.kras().length ? 'Choose a KRA from KRA Master.' : 'No active KRA is available for this department. Configure KRA Master before creating the template.');
      return;
    }
    if (this.templateKras().some((item) => Number(item['kraId']) === Number(kra['id']))) {
      this.error.set('This KRA is already on the template.');
      return;
    }
    this.draft['kras'] = [...this.templateKras(), { kraId: kra['id'], kraName: kra['name'], kraCode: kra['code'], weight: kra['weight'] || '', kpas: [], kpis: [] }];
    this.pickerKraId = Number(kra['id']);
    this.error.set('');
  }

  protected addKpa(): void {
    const kra = this.templateKras().find((item) => Number(item['kraId']) === Number(this.pickerKraId || 0));
    const kpa = this.kpas().find((item) => Number(item['id']) === Number(this.pickerKpaId || 0));
    if (!kra) {
      this.error.set('Add the parent KRA before adding a KPA.');
      return;
    }
    if (!kpa) {
      this.error.set('Choose a KPA from KPA Master, or leave KPA blank and add a KPI mapped directly to the KRA.');
      return;
    }
    kra['kpas'] = [...this.kpasOf(kra), { kpaId: kpa['id'], kpaName: kpa['name'], kpaCode: kpa['code'], weight: '', kpis: [] }];
    this.error.set('');
  }

  protected addKpi(): void {
    const kra = this.templateKras().find((item) => Number(item['kraId']) === Number(this.pickerKraId || 0));
    const kpi = this.kpis().find((item) => Number(item['id']) === Number(this.pickerKpiId || 0));
    if (!kra) {
      this.error.set('Add the parent KRA before adding a KPI.');
      return;
    }
    if (!kpi) {
      this.error.set(this.kpis().length ? 'Choose a KPI from KPI Master.' : 'No active KPI is available for this department. Configure KPI Master before creating the template.');
      return;
    }
    if (this.usedKpiIds().has(Number(kpi['id']))) {
      this.error.set('This KPI is already mapped on the template.');
      return;
    }
    const row = this.blankKpi(kpi);
    const kpaId = Number(this.pickerKpaId || 0);
    if (kpaId) {
      const kpa = this.kpasOf(kra).find((item) => Number(item['kpaId']) === kpaId);
      if (!kpa) {
        this.error.set('Add the selected KPA to the template before adding its KPI.');
        return;
      }
      kpa['kpis'] = [...this.kpisOf(kpa), row];
    } else {
      if (kpi['kpaId']) {
        this.error.set('This KPI is mapped to a KPA. Select that KPA or choose a KPI mapped directly to the KRA.');
        return;
      }
      kra['kpis'] = [...this.kpisOf(kra), row];
    }
    this.editingKpi.set(row);
    this.error.set('');
  }

  protected addBehaviour(competencyId: number): void {
    const item = this.competencies().find((row) => Number(row['id']) === Number(competencyId));
    if (!item) return;
    this.draft['behaviours'] = [...this.templateBehaviours(), { competencyId: item['id'], name: item['name'], code: item['code'], weight: item['weight'] || '' }];
  }

  protected removeKra(index: number): void {
    this.draft['kras'] = this.templateKras().filter((_, itemIndex) => itemIndex !== index);
  }

  protected removeKpa(kra: Row, index: number): void {
    kra['kpas'] = this.kpasOf(kra).filter((_, itemIndex) => itemIndex !== index);
  }

  protected removeKpi(parent: Row, index: number): void {
    parent['kpis'] = this.kpisOf(parent).filter((_, itemIndex) => itemIndex !== index);
  }

  protected removeBehaviour(index: number): void {
    this.draft['behaviours'] = this.templateBehaviours().filter((_, itemIndex) => itemIndex !== index);
  }

  protected editKpi(kpi: Row): void {
    if (!Array.isArray(kpi['scoringSlabs'])) kpi['scoringSlabs'] = [];
    if (!kpi['quarterTargets'] || typeof kpi['quarterTargets'] !== 'object') {
      kpi['quarterTargets'] = { Q1: '', Q2: '', Q3: '', Q4: '' };
    }
    this.editingKpi.set(kpi);
  }

  protected addSlab(): void {
    const kpi = this.editingKpi();
    if (!kpi) return;
    kpi['scoringSlabs'] = [...((kpi['scoringSlabs'] as Row[]) || []), { label: '', min: '', max: '', score: '' }];
  }

  protected removeSlab(index: number): void {
    const kpi = this.editingKpi();
    if (!kpi) return;
    kpi['scoringSlabs'] = ((kpi['scoringSlabs'] as Row[]) || []).filter((_, itemIndex) => itemIndex !== index);
  }

  protected exampleSlabs(): void {
    const kpi = this.editingKpi();
    if (!kpi) return;
    kpi['scoringMethod'] = 'fixed_slabs';
    kpi['scoringSlabs'] = [
      { label: 'Above 90%', min: 90.01, max: '', score: 10 },
      { label: '76-90%', min: 76, max: 90, score: 8 },
      { label: '61-75%', min: 61, max: 75, score: 6 },
      { label: '51-60%', min: 51, max: 60, score: 4 },
      { label: 'Up to 50%', min: '', max: 50, score: 0 },
    ];
    kpi['maxScore'] = 10;
  }

  protected exampleQuarters(): void {
    const kpi = this.editingKpi();
    if (!kpi) return;
    kpi['quarterTargets'] = { Q1: 22, Q2: 18, Q3: 25, Q4: 35 };
  }

  protected toggleEmployee(id: number, checked: boolean): void {
    const current = new Set(this.selectedEmployeeIds());
    if (checked) current.add(id);
    else current.delete(id);
    this.selectedEmployeeIds.set([...current]);
  }

  protected employeeChecked(id: unknown): boolean {
    return this.selectedEmployeeIds().includes(Number(id));
  }

  protected save(): void {
    if (!this.canConfigure || this.viewOnly()) return;
    const errors = this.validationErrors();
    if (errors.length) {
      this.error.set(errors[0]);
      this.wizardStep.set(3);
      return;
    }
    if (!this.draft['effectiveFrom']) this.setYearDates(String(this.draft['financialYear'] || ''));
    this.draft['employeeIds'] = this.selectedEmployeeIds();
    this.busy.set(true);
    this.api.post('/goal-templates', this.draft).subscribe({
      next: (data) => {
        this.busy.set(false);
        this.message.set(data['status'] === 'Draft' && this.draft['status'] === 'Active' ? 'A new draft version was created from the active template.' : 'Goal template saved.');
        this.error.set('');
        this.close();
        this.reload();
        if (data['id']) this.openDetails(data);
      },
      error: (err) => {
        this.busy.set(false);
        this.error.set(err?.error?.detail || 'The goal template was not saved.');
      },
    });
  }

  protected setStatus(row: Row, status: string): void {
    if (!this.canConfigure) return;
    this.api.post(`/goal-templates/${row['id']}/status`, { status }).subscribe({
      next: () => {
        this.message.set(status === 'Active' ? 'Goal template activated.' : 'Goal template deactivated.');
        this.error.set('');
        this.reload();
      },
      error: (err) => this.error.set(err?.error?.detail || 'The template status was not changed.'),
    });
  }

  protected duplicate(row: Row): void {
    if (!this.canConfigure) return;
    this.api.post(`/goal-templates/${row['id']}/duplicate`).subscribe({
      next: (data) => {
        this.message.set('Goal template duplicated as a draft.');
        this.error.set('');
        this.reload();
        if (data['id']) this.openDetails(data);
      },
      error: (err) => this.error.set(err?.error?.detail || 'The goal template was not duplicated.'),
    });
  }

  protected removeTemplate(row: Row): void {
    if (!this.canConfigure) return;
    if (!window.confirm('Delete this template? Master KRA, KPA and KPI records and historical appraisals will stay unchanged.')) return;
    this.api.post(`/goal-templates/${row['id']}/delete`).subscribe({
      next: () => {
        this.message.set('Goal template deleted. Master records were preserved.');
        this.error.set('');
        this.selected.set(null);
        this.reload();
      },
      error: (err) => this.error.set(err?.error?.detail || 'The goal template was not deleted.'),
    });
  }

  protected assignSelected(): void {
    const template = this.selected();
    if (!this.canConfigure || !template?.['id']) return;
    if (!this.selectedEmployeeIds().length) {
      this.error.set('Select the employees who should receive this template.');
      return;
    }
    this.busy.set(true);
    this.api.post(`/goal-templates/${template['id']}/assign`, { employeeIds: this.selectedEmployeeIds() }).subscribe({
      next: (data) => {
        this.busy.set(false);
        const assigned = ((data['assigned'] as Row[]) || []).length;
        const skipped = ((data['skipped'] as Row[]) || []).length;
        this.message.set(`Template assigned to ${assigned} employee(s). ${skipped} employee(s) were skipped.`);
        this.error.set('');
      },
      error: (err) => {
        this.busy.set(false);
        this.error.set(err?.error?.detail || 'The template was not assigned.');
      },
    });
  }

  private blankKpi(kpi: Row): Row {
    return {
      libraryKpiId: kpi['id'],
      kpiCode: kpi['code'],
      kpiName: kpi['description'] || kpi['name'],
      weight: kpi['weight'] || '',
      measureType: kpi['measureType'] || 'Percentage',
      direction: kpi['direction'] || 'Higher is Better',
      trackingMechanism: kpi['trackingMechanism'] || '',
      targetDefinition: kpi['defaultTarget'] || '',
      scoringMethod: 'fixed_slabs',
      scoringSlabs: [],
      maxScore: kpi['weight'] || '',
      quarterTargets: { Q1: '', Q2: '', Q3: '', Q4: '' },
      remarks: '',
    };
  }

  private loadAllocation(): void {
    const departmentId = Number(this.draft['departmentId'] || 0);
    const designationId = Number(this.draft['designationId'] || 0);
    if (!departmentId || !designationId) {
      this.allocation.set({});
      this.kras.set([]);
      this.kpas.set([]);
      this.kpis.set([]);
      this.competencies.set([]);
      this.masterMessages.set([]);
      return;
    }
    this.api.get('/goal-templates/allocation', { departmentId, designationId }).subscribe({
      next: (data) => {
        this.allocation.set(data);
        this.applyMasters(data);
      },
      error: () => this.allocation.set({}),
    });
  }

  private applyMasters(data: Row): void {
    const masters = (data['masters'] as Row) || {};
    this.kras.set((masters['kras'] as Row[]) || []);
    this.kpas.set((masters['kpas'] as Row[]) || []);
    this.kpis.set((masters['kpis'] as Row[]) || []);
    this.competencies.set((masters['competencies'] as Row[]) || []);
    this.masterMessages.set((masters['messages'] as string[]) || []);
    this.masterPaths.set(masters);
  }

  private defaultName(): string {
    const designation = this.designations().find((item) => Number(item['id']) === Number(this.draft['designationId'] || 0));
    const type = String(this.draft['appraisalType'] || 'Quarterly');
    return designation ? `${designation['name']} – ${type} Template` : '';
  }

  private setYearDates(year: string): void {
    const start = Number(String(year || '').slice(0, 4));
    if (!start) return;
    this.draft['effectiveFrom'] = `${start}-04-01`;
    this.draft['effectiveTo'] = `${start + 1}-03-31`;
  }

  private currentYear(): string {
    const today = new Date();
    const start = today.getMonth() >= 3 ? today.getFullYear() : today.getFullYear() - 1;
    return `${start}-${String(start + 1).slice(-2)}`;
  }

  private blank(): Row {
    return {
      name: '',
      departmentId: '',
      designationId: '',
      financialYear: this.financialYear() || this.currentYear(),
      effectiveFrom: '',
      effectiveTo: '',
      status: 'Draft',
      description: '',
      appraisalType: 'Quarterly',
      kras: [],
      behaviours: [],
    };
  }
}
